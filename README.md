# RoomPal: a desk environment monitor with a mood

ECEGR 2000 final project. Ryan Le and Lisa.

RoomPal sits on your desk, measures the room's **temperature** and **light**, and gives the room a mood:

| Mood | Meaning | LEDs | LCD |
|---|---|---|---|
| :) Comfy | temperature and light both in range | green | `:) Comfy` |
| :\| So-so | one of them out of range | red + green (yellow), 3 beeps | `:\| So-so` |
| :( Uncomfy | both out of range | red, beeps until fixed, reset or muted | `:( Uncomfy` |

You can watch a live dashboard over SSH, type commands to change the comfort limits, and press the button to flip through the LCD screens (hold it to mute). Every minute RoomPal adds a row to `roompal_log.csv`.

## Hardware

| Part | Connection | Pi pin |
|---|---|---|
| Raspberry Pi + red GPIO extension board + breadboard | ribbon cable, board in rows 1-20 | |
| Pimoroni Enviro pHAT (temperature, pressure, light, analog inputs) | I2C, off the Pi on jumper wires | 3V3, 5V, SDA1, SCL1, GND |
| 16x2 LCD with PCF8574AT I2C backpack | I2C, address 0x3f, powered from 3.3 V | 3V3, SDA1, SCL1, GND |
| Red / green / blue LEDs, each with a 330 Ω resistor | GPIO outputs | GPIO13 / GPIO27 / GPIO22 |
| Murata PKM22EPP-40 piezo sounder | 4 kHz PWM tone | GPIO18 |
| Push button | built-in pull-up, pressed = GND | GPIO25 |
| HC-SR04 distance sensor (optional) | Trig direct; Echo through a 1k/1k/1k divider (5 V to 3.3 V) | GPIO23 Trig, GPIO24 Echo |
| Slide potentiometer (optional) | Enviro pHAT analog input 0, powered from 3.3 V | |

Not used: GPIO4 and GPIO17, which are damaged on our Pi.

The wiring is in the **RoomPal Wiring Guide**, which lists every wire with its exact breadboard holes.

## Software setup

Tested on Raspberry Pi OS (Bookworm) with Python 3. **No extra packages are needed**: RoomPal uses only `gpiozero` and `smbus`, which come with Raspberry Pi OS. The sensor and LCD drivers are written in `hardware.py`.

1. Turn on I2C (once):
   ```
   sudo raspi-config nonint do_i2c 0
   ```
2. Check that the Pi sees the I2C chips:
   ```
   i2cdetect -y 1
   ```
   Expect `1d`, `29`, `3f` (or `27`), `49` and `77`. If `i2cdetect` is missing: `sudo apt install -y i2c-tools`.
3. Get the code:
   ```
   git clone <this repository's URL> ~/roompal
   ```

## Running it

On the Pi, open `roompal.py` in Thonny and press **Run**, or in a terminal:
```
cd ~/roompal
python3 roompal.py
```
From a laptop on the same Wi-Fi, over SSH:
```
ssh hle6@raspberrypi.local
cd ~/roompal && python3 roompal.py
```
Stop it with `quit` or Ctrl+C. The LEDs turn off and the LCD shows "RoomPal stopped".

## Using RoomPal

**Button**: a short press moves to the next LCD screen (while the alarm is beeping, the first press resets it instead):
1. **Mood**: face, temperature and light
2. **Readings**: temperature (OK / HOT / COLD) and light (OK / DARK)
3. **High/low**: today's highest and lowest temperature, and the light range
4. **Alarm**: whether the alarm is on, reset or muted

**Alarm**:
- **One thing is off** (temperature *or* light, :| So-so): 3 beeps, then quiet.
- **Both are off** (temperature *and* light, :( Uncomfy): the buzzer keeps beeping until one of these:
  - the room gets better (it stops by itself)
  - **reset**: press the button while it beeps, or type `reset`. Quiet now; it alarms again the next time both go bad
  - **mute**: hold the button for 2 seconds, or type `mute`. No beeps at all for 30 minutes; hold again (or `unmute`) to turn it back on

Flipping through the screens never mutes it. Getting better (:( to :|) never beeps. `set nonstop off` makes the both-bad alarm 3 beeps, repeated every 10 minutes, instead of nonstop. For one solid tone instead of pulses, set `ALARM_OFF = 0` near the top of `roompal.py`. Pressure is shown on the dashboard but doesn't affect the mood or the alarm.

**Commands**: type one in the terminal and press Enter. Settings are saved in `roompal_settings.json`, so they survive a restart.

| Command | What it does |
|---|---|
| `set maxtemp 76` / `set mintemp 66` | Comfy temperature range, °F |
| `set minlight 200` | Light reading below this counts as too dark |
| `set offset -1.5` | Correct the temperature reading, °F |
| `set distance on` / `off` | Use the distance sensor (see below) |
| `set presence 100` | How close counts as "at the desk", in cm |
| `set away 60` | Seconds with nobody there before RoomPal sleeps |
| `set slider on` / `off` | Set maxtemp with the slide pot (65-85 °F). While you slide, the LCD shows `Max comfy 75.5°F` and the room temperature with OK / HOT / COLD, then goes back to the normal screen 3 s after you stop |
| `set nonstop on` / `off` | When temp and light are both bad: beep until fixed, reset or muted / 3 beeps every 10 min |
| `show` | Current settings |
| `history` | Last 10 log rows |
| `reset` | Stop the beeping now (it alarms again next time both go bad) |
| `mute` / `unmute` | Silence the alarm for 30 minutes / turn it back on |
| `screen` | Next LCD screen, same as the button |
| `quit` | Stop RoomPal |

**Calibrating**: the light reading depends on the room. Watch the dashboard's light number with the lights on, then cover the sensor, and set `minlight` between the two. If the temperature reads high or low compared with a thermometer, use `set offset`.

### Distance sensor on/off

The distance sensor starts **off**. RoomPal then assumes someone is always at the desk, and everything else works normally.

Once a working HC-SR04 is plugged in, type `set distance on`; there's no code to change. RoomPal then:
- beeps only when someone is within `presence` cm,
- turns the LEDs and LCD backlight off after `away` seconds with nobody there (60 by default; `set away 10` for a quick demo), and wakes up when you come back.

If the sensor stops answering, RoomPal counts you as present instead of hanging, and says so on the dashboard.

## Files

| File | What it holds |
|---|---|
| `roompal.py` | Main program: mood, LEDs, buzzer, button, LCD screens, main loop |
| `hardware.py` | Drivers: LCD (PCF8574 to HD44780), BMP280, TCS3472, ADS1015, HC-SR04 |
| `dashboard.py` | Settings file, CSV log, terminal dashboard, typed commands |
| `tools/wiring_test.py` | Checks the LEDs, buzzer, button and distance sensor |
| `tools/echo_check.py` | Checks whether the HC-SR04's echo reaches GPIO24 |
| `tools/signal_check.py` | Holds and pulses Trig so a multimeter can follow the signals |
| `roompal_settings.json`, `roompal_log.csv` | Created when RoomPal runs (not in git) |

## Troubleshooting

| Problem | Fix |
|---|---|
| `GPIO busy` | Stop the other program (Thonny's Stop button), or `sudo pkill -f python` |
| Dashboard says a sensor or the LCD is not found | Run `i2cdetect -y 1` and check that chip's 4 wires |
| LCD backlight on but no text | Turn the blue contrast dial on the backpack |
| Distance shows "no echo" | Our HC-SR04 is faulty (5 V and the trigger reach its pins, but no echo); leave `distance off` until it's replaced |

## Team

| Member | Parts |
|---|---|
| Ryan Le | |
| Lisa | |
