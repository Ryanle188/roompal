"""RoomPal hardware drivers: the 16x2 LCD, the Enviro pHAT sensors and the distance sensor.

Uses only gpiozero and smbus, which come with Raspberry Pi OS, so there is nothing to install.
I2C chips on bus 1 (check with: i2cdetect -y 1)
    0x3f  LCD backpack (PCF8574AT; some backpacks use 0x27)
    0x77  BMP280 temperature and pressure  (Enviro pHAT)
    0x29  TCS3472 light and colour          (Enviro pHAT)
    0x49  ADS1015 analog inputs             (Enviro pHAT, used for the slide pot)
"""
import struct
import time

try:
    from smbus2 import SMBus
except ImportError:          # Raspberry Pi OS always has the older 'smbus'
    from smbus import SMBus

from gpiozero import DigitalInputDevice, DigitalOutputDevice

I2C_BUS = 1


def open_bus():
    """Open the Pi's I2C bus (pins SDA1 and SCL1)."""
    return SMBus(I2C_BUS)


class LCD:
    """16x2 character LCD driven through a PCF8574 I2C backpack, in 4-bit mode."""
    RS = 0x01          # backpack pin P0: 0 = command, 1 = character
    EN = 0x04          # backpack pin P2: pulse high to latch 4 bits
    BACKLIGHT = 0x08   # backpack pin P3
    ROW_START = (0x00, 0x40)

    def __init__(self, bus, address=0x3F):
        self.bus = bus
        self.address = address
        self.backlight = self.BACKLIGHT
        self.lines = ["", ""]
        time.sleep(0.05)
        for _ in range(3):              # the start-up routine from the HD44780 datasheet
            self._write4(0x30)
            time.sleep(0.005)
        self._write4(0x20)              # switch to 4-bit mode
        for cmd in (0x28, 0x0C, 0x06):  # 2 lines; display on, no cursor; write left to right
            self._command(cmd)
        self.clear()

    def _write_byte(self, value):
        self.bus.write_byte(self.address, value | self.backlight)

    def _write4(self, value):
        self._write_byte(value)
        self._write_byte(value | self.EN)
        time.sleep(0.0005)
        self._write_byte(value & ~self.EN)
        time.sleep(0.0001)

    def _send(self, value, mode):
        self._write4((value & 0xF0) | mode)          # high 4 bits first
        self._write4(((value << 4) & 0xF0) | mode)   # then low 4 bits

    def _command(self, value):
        self._send(value, 0)

    def clear(self):
        self._command(0x01)
        time.sleep(0.002)
        self.lines = ["", ""]

    def show(self, line1, line2=""):
        """Show two lines of up to 16 characters. Only rewrites a line that changed."""
        for row, text in enumerate((line1, line2)):
            text = text[:16].ljust(16)
            if text != self.lines[row]:
                self._command(0x80 | self.ROW_START[row])
                for ch in text:
                    code = ord(ch)
                    self._send(code if code < 256 else ord("?"), self.RS)
                self.lines[row] = text

    def set_backlight(self, on):
        wanted = self.BACKLIGHT if on else 0
        if wanted != self.backlight:
            self.backlight = wanted
            self._write_byte(0)


class BMP280:
    """Temperature and pressure sensor on the Enviro pHAT."""

    def __init__(self, bus, address=0x77):
        self.bus = bus
        self.address = address
        cal = bytes(bus.read_i2c_block_data(address, 0x88, 24))   # factory calibration
        (self.t1, self.t2, self.t3, self.p1, self.p2, self.p3, self.p4,
         self.p5, self.p6, self.p7, self.p8, self.p9) = struct.unpack("<HhhHhhhhhhhh", cal)
        bus.write_byte_data(address, 0xF5, 0xA0)   # measure every second, no filter
        bus.write_byte_data(address, 0xF4, 0x57)   # temperature x2, pressure x16, normal mode
        time.sleep(0.1)

    def read(self):
        """Return (temperature in degrees C, pressure in hPa). Formulas from the BMP280 datasheet."""
        d = self.bus.read_i2c_block_data(self.address, 0xF7, 6)
        adc_p = (d[0] << 12) | (d[1] << 4) | (d[2] >> 4)
        adc_t = (d[3] << 12) | (d[4] << 4) | (d[5] >> 4)

        v1 = (adc_t / 16384.0 - self.t1 / 1024.0) * self.t2
        v2 = (adc_t / 131072.0 - self.t1 / 8192.0) ** 2 * self.t3
        t_fine = v1 + v2
        temp_c = t_fine / 5120.0

        v1 = t_fine / 2.0 - 64000.0
        v2 = v1 * v1 * self.p6 / 32768.0
        v2 = v2 + v1 * self.p5 * 2.0
        v2 = v2 / 4.0 + self.p4 * 65536.0
        v1 = (self.p3 * v1 * v1 / 524288.0 + self.p2 * v1) / 524288.0
        v1 = (1.0 + v1 / 32768.0) * self.p1
        if v1 == 0:
            return temp_c, 0.0
        p = 1048576.0 - adc_p
        p = (p - v2 / 4096.0) * 6250.0 / v1
        v1 = self.p9 * p * p / 2147483648.0
        v2 = p * self.p8 / 32768.0
        p = p + (v1 + v2 + self.p7) / 16.0
        return temp_c, p / 100.0


class LightSensor:
    """TCS3472 light and colour sensor on the Enviro pHAT."""
    CMD = 0x80

    def __init__(self, bus, address=0x29):
        self.bus = bus
        self.address = address
        bus.write_byte_data(address, self.CMD | 0x01, 0xC0)   # 154 ms per reading
        bus.write_byte_data(address, self.CMD | 0x0F, 0x01)   # gain x4
        bus.write_byte_data(address, self.CMD | 0x00, 0x01)   # power on
        time.sleep(0.003)
        bus.write_byte_data(address, self.CMD | 0x00, 0x03)   # power on and start measuring
        time.sleep(0.2)

    def read(self):
        """Return the 'clear' channel: all visible light. Near 0 in the dark, thousands in bright light."""
        lo, hi = self.bus.read_i2c_block_data(self.address, self.CMD | 0x20 | 0x14, 2)
        return lo | (hi << 8)


class AnalogIn:
    """ADS1015 analog inputs on the Enviro pHAT (header pins 0-3). Keep inputs at or below 3.3 V."""

    def __init__(self, bus, address=0x49):
        self.bus = bus
        self.address = address

    def read_volts(self, channel=0):
        # start one reading: input `channel` vs ground, +/-4.096 V range, 1600 readings/s
        config = 0x8000 | ((4 + channel) << 12) | 0x0200 | 0x0100 | 0x0080 | 0x0003
        self.bus.write_i2c_block_data(self.address, 0x01, [config >> 8, config & 0xFF])
        time.sleep(0.003)
        hi, lo = self.bus.read_i2c_block_data(self.address, 0x00, 2)
        raw = ((hi << 8) | lo) >> 4
        if raw > 2047:
            raw -= 4096
        return raw * 4.096 / 2048


class Sonar:
    """HC-SR04 distance sensor. read_cm() never hangs: it returns None if no echo comes back."""

    def __init__(self, trigger=23, echo=24):
        self.trig = DigitalOutputDevice(trigger)
        self.echo = DigitalInputDevice(echo)

    def read_cm(self, timeout=0.04):
        self.trig.on()
        time.sleep(0.00001)                  # 10 microsecond trigger pulse
        self.trig.off()
        start = time.perf_counter()
        while self.echo.value == 0:          # wait for the echo to start
            if time.perf_counter() - start > timeout:
                return None
        rise = time.perf_counter()
        while self.echo.value == 1:          # time how long the echo lasts
            if time.perf_counter() - rise > timeout:
                return None
        return (time.perf_counter() - rise) * 17150   # half the speed of sound, in cm/s

    def close(self):
        self.trig.close()
        self.echo.close()
