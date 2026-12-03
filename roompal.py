"""RoomPal: a desk environment monitor with a mood.

It reads the room's temperature and light, picks a mood (:) comfy, :| one reading off,
:( both off), lights the LEDs green / yellow / red, beeps when the room turns
uncomfortable, and shows everything on the LCD and on a terminal dashboard.

Run on the Pi:   python3 roompal.py      (or open it in Thonny and press Run)
Over SSH:        ssh hle6@raspberrypi.local, then  cd ~/roompal && python3 roompal.py
While it runs, type 'help' and press Enter to see the commands. Ctrl+C or 'quit' stops it.
"""
import os
import queue
import sys
import threading
import time
from collections import deque
from datetime import date, datetime

from gpiozero import RGBLED, Button, PWMOutputDevice

import dashboard
import hardware

# ---- Pins: these match the RoomPal Wiring Guide ----
LED_RED, LED_GREEN, LED_BLUE = 13, 27, 22   # red moved off GPIO17, which is damaged on our Pi
BUZZER_PIN = 18
BUTTON_PIN = 25
TRIG_PIN, ECHO_PIN = 23, 24
LCD_ADDRESS = 0x3F                          # from i2cdetect; some backpacks use 0x27

# ---- Timing, in seconds ----
READ_EVERY = 2          # read the sensors
DASHBOARD_EVERY = 10    # redraw the terminal dashboard
LOG_EVERY = 60          # add a row to roompal_log.csv
REMIND_EVERY = 600      # beep again if the room stays :(
SILENCE_MINUTES = 30    # how long a mute lasts (hold the button, or type mute)
HOLD_SECONDS = 2        # hold the button this long to mute / unmute
SLIDER_EVERY = 0.2      # read the slide pot this often while it is on
SLIDER_SHOW = 3         # LCD shows the slider's temperature this long after it stops moving
ALARM_ON = 0.2          # nonstop alarm: beep this long...
ALARM_OFF = 0.2         # ...then quiet this long, over and over (0 = one solid tone)

FACES = {2: ":)", 1: ":|", 0: ":("}
WORDS = {2: "Comfy", 1: "So-so", 0: "Uncomfy"}
COLORS = {2: (0, 1, 0), 1: (1, 1, 0), 0: (1, 0, 0)}   # green, red+green (yellow), red
SCREENS = ["Mood", "Readings", "High/low", "Alarm"]


class RoomPal:
    def __init__(self):
        self.settings = dashboard.load_settings()
        self.warnings = []

        # GPIO parts
        self.led = RGBLED(red=LED_RED, green=LED_GREEN, blue=LED_BLUE)
        self.buzzer = PWMOutputDevice(BUZZER_PIN, frequency=4000)  # piezo needs a 4 kHz tone
        self.beep_lock = threading.Lock()          # one beep pattern at a time
        # Button: a short press flips the LCD screen, holding it 2 s mutes / unmutes.
        # The screen flips on release, so a hold never flips the screen too.
        self.button_event = threading.Event()      # short press
        self.hold_event = threading.Event()        # held for HOLD_SECONDS
        self.was_held = False
        self.button = Button(BUTTON_PIN, bounce_time=0.05, hold_time=HOLD_SECONDS)
        self.button.when_held = self._button_held
        self.button.when_released = self._button_released
        self.sonar = None          # made when the distance sensor is switched on

        # I2C parts: RoomPal keeps running if one is missing, and says so on the dashboard
        self.bus = hardware.open_bus()
        self.lcd = self._start("LCD", lambda: hardware.LCD(self.bus, LCD_ADDRESS))
        self.thermo = self._start("temperature sensor (BMP280)", lambda: hardware.BMP280(self.bus))
        self.light_sensor = self._start("light sensor (TCS3472)", lambda: hardware.LightSensor(self.bus))
        self.analog = hardware.AnalogIn(self.bus)

        # what RoomPal knows
        self.temps = deque(maxlen=3)      # last 3 readings, averaged so the mood doesn't flicker
        self.lights = deque(maxlen=3)
        self.temp_f = self.light = self.pressure = None
        self.temp_ok = self.light_ok = True
        self.mood = 2
        self.screen = 0
        self.muted_until = 0.0
        self.last_alert = 0.0
        self.alarm_reset = False          # True after 'reset': quiet until the room improves
        self.slider_fresh = True          # next slider reading always counts (just switched on)
        self.slider_show_until = 0.0      # LCD shows "Max comfy ..." until this time
        self.slider_moved_at = None       # redraw the dashboard once the slider settles
        self.at_desk = True
        self.last_seen = time.monotonic()
        self.distance_note = "distance sensor off"
        self.day = date.today()
        self.hi_lo = {}
        self.history = deque(dashboard.read_log(5), maxlen=5)
        self.commands = queue.Queue()
        self.running = True

    def _start(self, name, make):
        try:
            return make()
        except OSError as err:
            self.warn(f"{name} not found ({err}). Check its wires.")
            return None

    def warn(self, text):
        if text not in self.warnings:
            self.warnings.append(text)

    # ---------- reading the room ----------
    def read_sensors(self):
        s = self.settings
        if self.thermo:
            try:
                temp_c, self.pressure = self.thermo.read()
                self.temps.append(temp_c * 9 / 5 + 32 + s["temp_offset"])
            except OSError:
                self.warn("Temperature sensor stopped answering. Check the Enviro pHAT wires.")
        if self.light_sensor:
            try:
                self.lights.append(self.light_sensor.read())
            except OSError:
                self.warn("Light sensor stopped answering. Check the Enviro pHAT wires.")
        self.temp_f = sum(self.temps) / len(self.temps) if self.temps else None
        self.light = round(sum(self.lights) / len(self.lights)) if self.lights else None

        self.check_desk()

    def read_slider(self):
        """Slide pot on analog input 0: 0 V = 65 F ... 3.3 V = 85 F, in 0.5 F steps.
        Read 5 times a second so the LCD can follow it while you slide."""
        s = self.settings
        try:
            volts = max(0.0, min(self.analog.read_volts(0), 3.3))
        except OSError:
            self.warn("Slide pot (analog input) not answering.")
            return
        exact = 65 + volts / 3.3 * 20
        new = max(round(exact * 2) / 2, s["min_temp"] + 1)
        # only move when the slider is clearly past the halfway point between two steps,
        # so a tiny bit of electrical noise can't make the number flicker
        if not self.slider_fresh and (new == s["max_temp"] or abs(exact - s["max_temp"]) < 0.35):
            return
        self.slider_fresh = False
        s["max_temp"] = new
        now = time.monotonic()
        self.slider_show_until = now + SLIDER_SHOW
        self.slider_moved_at = now
        old = self.update_mood()               # react right away: LED, alarm and LCD
        self.check_alarm(old)
        self.update_led()
        self.draw_lcd()

    def check_desk(self):
        """Is someone at the desk? Always 'yes' while the distance sensor is switched off."""
        if not self.settings["distance_sensor"]:
            self.at_desk = True
            self.distance_note = "distance sensor off"
            return
        if self.sonar is None:
            self.sonar = hardware.Sonar(TRIG_PIN, ECHO_PIN)
        now = time.monotonic()
        cm = self.sonar.read_cm()
        if cm is None:             # faulty or missing sensor: don't let it put RoomPal to sleep
            self.at_desk, self.last_seen = True, now
            self.distance_note = "no echo from the sensor, counting you as here"
            return
        if cm < self.settings["presence_cm"]:
            self.last_seen = now
        self.at_desk = now - self.last_seen < self.settings["away_seconds"]
        self.distance_note = f"{cm:.0f} cm away"

    def update_mood(self):
        s = self.settings
        self.temp_ok = self.temp_f is None or s["min_temp"] <= self.temp_f <= s["max_temp"]
        self.light_ok = self.light is None or self.light >= s["min_light"]
        old = self.mood
        self.mood = int(self.temp_ok) + int(self.light_ok)   # 2 = :)  1 = :|  0 = :(
        return old

    def track_hi_lo(self):
        if date.today() != self.day:       # new day: start the high/low over
            self.day, self.hi_lo = date.today(), {}
        for key, value in (("temp", self.temp_f), ("light", self.light)):
            if value is not None:
                low, high = self.hi_lo.get(key, (value, value))
                self.hi_lo[key] = (min(low, value), max(high, value))

    # ---------- button (these run in gpiozero's thread, so they only set flags) ----------
    def _button_held(self):
        self.was_held = True
        self.hold_event.set()

    def _button_released(self):
        if self.was_held:
            self.was_held = False                  # end of a hold, not a short press
        else:
            self.button_event.set()

    # ---------- outputs ----------
    def muted(self):
        return time.monotonic() < self.muted_until

    def mute(self, minutes=SILENCE_MINUTES):
        self.muted_until = time.monotonic() + minutes * 60
        self.buzzer.off()

    def unmute(self):
        self.muted_until = 0.0
        self.alarm_reset = False
        self.last_alert = float("-inf")            # room still :( ? beep at the next reading

    def toggle_mute(self):
        """Holding the button: mute if the alarm is on, unmute if it is muted."""
        if self.muted():
            self.unmute()
        else:
            self.mute()
        self.beep(1, length=0.05)                  # short click: the hold worked
        self.screen = SCREENS.index("Alarm")       # show the result on the LCD
        self.draw_lcd()

    def beep(self, times=3, length=0.15):
        def run():
            with self.beep_lock:
                if not self.running:
                    return
                for _ in range(times):
                    self.buzzer.value = 0.5    # 50% duty cycle = a 4 kHz square wave
                    time.sleep(length)
                    self.buzzer.off()
                    time.sleep(0.15)
        threading.Thread(target=run, daemon=True).start()

    def alarm_should_sound(self):
        """Both temperature and light are bad, someone is here, and nobody muted or reset it."""
        return self.mood == 0 and self.at_desk and not self.muted() and not self.alarm_reset

    def nonstop_beeping(self):
        return self.settings["nonstop"] and self.alarm_should_sound()

    def reset_alarm(self):
        """Stop the beeping now. It alarms again the next time the room turns :( ."""
        self.alarm_reset = True
        self.draw_lcd()

    def alarm_loop(self):
        """Own thread, nonstop mode: pulse the buzzer while the room is :( and not muted."""
        while self.running:
            if not self.nonstop_beeping():
                time.sleep(0.05)
                continue
            with self.beep_lock:
                if not self.running:
                    break
                self.buzzer.value = 0.5
                time.sleep(ALARM_ON)
                self.buzzer.off()
            time.sleep(ALARM_OFF)

    def check_alarm(self, old_mood):
        """Called after every mood update.
        :) -> :|  one thing is bad: 3 beeps, then quiet.
        :(        both are bad: alarm_loop beeps nonstop (or, with nonstop off,
                  3 beeps now and 3 more every REMIND_EVERY while it stays :( )."""
        now = time.monotonic()
        if self.mood != 0:
            self.alarm_reset = False               # room got better: the next :( alarms again
        if not self.at_desk or self.muted():
            return
        if self.mood == 1 and old_mood == 2:       # only getting worse beeps, not getting better
            self.beep(3)
            return
        if self.settings["nonstop"] or not self.alarm_should_sound():
            return
        if old_mood != 0 or now - self.last_alert >= REMIND_EVERY:
            self.beep()
            self.last_alert = now

    def update_led(self):
        if self.at_desk:
            self.led.color = COLORS[self.mood]
        else:
            self.led.off()                     # nobody here: save power

    def lcd_lines(self):
        temp = "--.-" if self.temp_f is None else f"{self.temp_f:4.1f}"
        light = "--" if self.light is None else str(self.light)
        if not self.at_desk:
            return "RoomPal  Zzz...", "Come back soon"
        if time.monotonic() < self.slider_show_until:      # slider just moved: show its value
            if self.temp_ok:
                tag = "OK"
            else:
                tag = "HOT" if self.temp_f > self.settings["max_temp"] else "COLD"
            return f"Max comfy {self.settings['max_temp']:4.1f}\xdfF", f"Room {temp}\xdfF {tag}"
        name = SCREENS[self.screen]
        if name == "Mood":
            note = " MUTE" if self.muted() else (" RESET" if self.alarm_reset else "")
            return (f"{FACES[self.mood]} {WORDS[self.mood]}" + note,
                    f"{temp}\xdfF  Lt {light}")          # \xdf is the LCD's degree sign
        if name == "Readings":
            if self.temp_ok:
                tag = "OK"
            else:
                tag = "HOT" if self.temp_f > self.settings["max_temp"] else "COLD"
            return f"Temp {temp}\xdfF {tag}", f"Light {light:>5} {'OK' if self.light_ok else 'DARK'}"
        if name == "High/low":
            if "temp" not in self.hi_lo:
                return "High/low today", "no readings yet"
            low, high = self.hi_lo["temp"]
            line2 = "Light {}-{}".format(*self.hi_lo["light"]) if "light" in self.hi_lo else "Light --"
            return f"Hi {high:4.1f} Lo {low:4.1f}", line2
        if self.muted():
            minutes = int((self.muted_until - time.monotonic()) // 60) + 1
            return f"Alarm off {minutes} min", "Hold 2s: turn on"
        if self.alarm_reset:
            return "Alarm reset", "Hold 2s: mute"
        return "Alarm is on", "Hold 2s: mute"

    def draw_lcd(self):
        if self.lcd:
            try:
                self.lcd.set_backlight(self.at_desk)
                self.lcd.show(*self.lcd_lines())
            except OSError:
                self.warn("LCD stopped answering. Check its 4 wires.")

    def next_screen(self):
        self.screen = (self.screen + 1) % len(SCREENS)
        self.draw_lcd()

    # ---------- dashboard, log and commands ----------
    def status(self):
        if self.muted():
            alarm = f"silenced for {int((self.muted_until - time.monotonic()) // 60) + 1} more min"
        elif self.nonstop_beeping():
            alarm = "BEEPING - press the button to reset, hold 2 s to mute"
        elif self.alarm_reset:
            alarm = "reset (quiet until the room improves)"
        else:
            alarm = "on (nonstop)" if self.settings["nonstop"] else "on (3 beeps)"
        hot = self.temp_f is not None and self.temp_f > self.settings["max_temp"]
        return {
            "face": FACES[self.mood], "word": WORDS[self.mood],
            "clock": datetime.now().strftime("%a %H:%M:%S"),
            "temp_f": self.temp_f, "light": self.light, "pressure": self.pressure,
            "temp_tag": "OK" if self.temp_ok else ("TOO HOT" if hot else "TOO COLD"),
            "light_tag": "OK" if self.light_ok else "TOO DARK",
            "at_desk": self.at_desk, "distance_note": self.distance_note,
            "hi_lo": self.hi_lo, "screen": SCREENS[self.screen], "alarm": alarm,
        }

    def print_dashboard(self):
        if sys.stdout.isatty():                    # a real terminal (SSH): redraw in place
            print("\033[2J\033[H", end="")
        else:                                      # Thonny's shell: just print a new block
            print("\n" + "-" * 60)
        print(dashboard.render(self.status(), self.settings, self.history, self.warnings), flush=True)

    def write_log(self):
        if self.temp_f is None and self.light is None:
            return
        row = {
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "temp_f": "" if self.temp_f is None else f"{self.temp_f:.1f}",
            "light": "" if self.light is None else self.light,
            "pressure_hpa": "" if self.pressure is None else f"{self.pressure:.1f}",
            "mood": FACES[self.mood],
            "at_desk": "yes" if self.at_desk else "no",
        }
        try:
            dashboard.append_log(row)
        except OSError as err:
            self.warn(f"Can't write the log file ({err}).")
        self.history.append(row)

    def read_keyboard(self):
        """Runs in the background, passing each typed line to the main loop."""
        while True:
            try:
                line = input()
            except (EOFError, OSError):            # no keyboard attached: commands are off
                return
            self.commands.put(line)

    def run_command(self, text):
        reply, action = dashboard.handle_command(text, self.settings)
        if action == "mute":
            self.mute()
            reply = f"Alarm silenced for {SILENCE_MINUTES} min."
        elif action == "unmute":
            self.unmute()
            reply = "Alarm is back on."
        elif action == "reset":
            if self.mood == 0:
                self.reset_alarm()
                reply = "Alarm reset: quiet until the room improves, then it alarms again next time."
            else:
                reply = "Nothing to reset: the alarm only keeps going when temp AND light are bad."
        elif action == "screen":
            self.next_screen()
            reply = f"LCD screen: {SCREENS[self.screen]}"
        elif action == "quit":
            self.running = False
        elif action == ("set", "slider"):
            self.slider_fresh = True               # show the slider's value straight away
        elif action == ("set", "distance_sensor") and not self.settings["distance_sensor"]:
            if self.sonar:                         # switched off: free GPIO23 and GPIO24
                self.sonar.close()
                self.sonar = None
        if reply:
            print(reply, flush=True)
        if action and action != "quit":
            self.update()

    # ---------- main loop ----------
    def update(self):
        self.read_sensors()
        old = self.update_mood()
        self.track_hi_lo()
        self.check_alarm(old)
        self.update_led()
        self.draw_lcd()

    def run(self):
        print("RoomPal starting...", flush=True)
        self.led.color = (0, 0, 1)                 # blue = starting up
        if self.lcd:
            self.lcd.show("RoomPal", "Starting up...")
        self.beep(1)
        time.sleep(1)
        threading.Thread(target=self.read_keyboard, daemon=True).start()
        threading.Thread(target=self.alarm_loop, daemon=True).start()

        now = time.monotonic()
        next_read, next_dash, next_log = now, now + 3, now + LOG_EVERY
        next_slider = now
        lcd_showing_slider = False
        try:
            while self.running:
                now = time.monotonic()
                if self.button_event.is_set():
                    self.button_event.clear()
                    if self.nonstop_beeping():
                        self.reset_alarm()             # press while beeping = reset, not next screen
                    else:
                        self.next_screen()
                if self.hold_event.is_set():
                    self.hold_event.clear()
                    self.toggle_mute()
                while not self.commands.empty():
                    self.run_command(self.commands.get())
                if self.settings["slider"] and now >= next_slider:
                    self.read_slider()
                    next_slider = now + SLIDER_EVERY
                if now < self.slider_show_until:
                    lcd_showing_slider = True
                elif lcd_showing_slider:               # slider stopped 3 s ago: normal screen
                    lcd_showing_slider = False
                    self.draw_lcd()
                if self.slider_moved_at and now - self.slider_moved_at > 1:
                    self.slider_moved_at = None        # slider settled: show the new range
                    next_dash = now
                if now >= next_read:
                    self.update()
                    next_read = now + READ_EVERY
                if now >= next_dash:
                    self.print_dashboard()
                    next_dash = now + DASHBOARD_EVERY
                if now >= next_log:
                    self.write_log()
                    next_log = now + LOG_EVERY
                time.sleep(0.05)
        except KeyboardInterrupt:
            pass
        finally:
            self.shutdown()

    def shutdown(self):
        self.running = False                       # stops the alarm thread too
        with self.beep_lock:                       # wait for any beep to finish, then close
            self.buzzer.off()
            self.buzzer.close()
        self.led.off()
        if self.lcd:
            try:
                self.lcd.show("RoomPal stopped", "")
                self.lcd.set_backlight(False)
            except OSError:
                pass
        for part in (self.led, self.button, self.sonar):
            if part:
                part.close()
        print("RoomPal stopped.", flush=True)


if __name__ == "__main__":
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    RoomPal().run()
