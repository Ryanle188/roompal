"""RoomPal dashboard: the settings file, the CSV log, the terminal dashboard and typed commands."""
import csv
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = os.path.join(HERE, "roompal_settings.json")
LOG_FILE = os.path.join(HERE, "roompal_log.csv")
LOG_HEADER = ["time", "temp_f", "light", "pressure_hpa", "mood", "at_desk"]

# Starting values. Change them while RoomPal runs with 'set' commands; they are saved
# to roompal_settings.json, so the code never needs editing.
DEFAULTS = {
    "min_temp": 66.0,          # coolest comfy temperature, degrees F
    "max_temp": 78.0,          # warmest comfy temperature, degrees F
    "min_light": 200,          # light reading below this is "too dark"
    "temp_offset": 0.0,        # added to the temperature reading to calibrate it, degrees F
    "distance_sensor": False,  # turn on once a working HC-SR04 is plugged in
    "presence_cm": 100,        # closer than this counts as "someone at the desk"
    "away_seconds": 60,        # nobody that close for this long = away: RoomPal sleeps
    "slider": False,           # turn on to set max_temp with the slide pot
    "nonstop": True,           # temp AND light bad: beep until fixed, reset or muted (off = 3 beeps)
}

# name typed in a 'set' command -> (settings key, type of value)
SETTABLE = {
    "maxtemp": ("max_temp", float),
    "mintemp": ("min_temp", float),
    "minlight": ("min_light", int),
    "offset": ("temp_offset", float),
    "distance": ("distance_sensor", bool),
    "presence": ("presence_cm", int),
    "away": ("away_seconds", int),
    "slider": ("slider", bool),
    "nonstop": ("nonstop", bool),
}

HELP = """Commands (type one, then press Enter):
  set maxtemp 76       warmest comfy temperature (F)
  set mintemp 66       coolest comfy temperature (F)
  set minlight 200     light reading below this is too dark
  set offset -1.5      correct the temperature reading (F)
  set distance on      use the distance sensor (off = always 'at desk')
  set presence 100     how close counts as 'at desk' (cm)
  set away 60          seconds with nobody there before RoomPal sleeps
  set slider on        set maxtemp with the slide pot (65-85 F)
  set nonstop on       temp AND light bad: beep until fixed, reset or muted
                       (off = 3 beeps, again every 10 min)
  show                 current settings
  history              last 10 rows of the log
  reset                stop the beeping now (it alarms again next time both go bad)
  mute / unmute        silence the alarm for 30 min / turn it back on
  screen               next LCD screen (same as a short button press)
  quit                 stop RoomPal"""


def load_settings():
    settings = dict(DEFAULTS)
    try:
        with open(SETTINGS_FILE) as f:
            saved = json.load(f)
        settings.update({k: v for k, v in saved.items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass                       # no file yet, or it is damaged: use the defaults
    return settings


def save_settings(settings):
    with open(SETTINGS_FILE, "w") as f:
        json.dump(settings, f, indent=2)


def append_log(row):
    """Add one row (a dict with the LOG_HEADER keys) to roompal_log.csv."""
    new_file = not os.path.exists(LOG_FILE)
    with open(LOG_FILE, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=LOG_HEADER)
        if new_file:
            writer.writeheader()
        writer.writerow(row)


def read_log(count=10):
    """Return the last `count` rows of the log, oldest first."""
    try:
        with open(LOG_FILE, newline="") as f:
            return list(csv.DictReader(f))[-count:]
    except OSError:
        return []


def history_lines(rows):
    if not rows:
        return ["    (no log rows yet; the first is written a minute after starting)"]
    return [f"    {r['time'][5:16]}  {r['temp_f']:>5} F  light {r['light']:>5}  {r['mood']}"
            for r in rows]


def show_settings(settings):
    s = settings
    return "\n".join([
        f"  Comfy temperature  {s['min_temp']:g} to {s['max_temp']:g} F"
        + ("  (max set by slider)" if s["slider"] else ""),
        f"  Minimum light      {s['min_light']}",
        f"  Temperature offset {s['temp_offset']:+g} F",
        f"  Distance sensor    {'on' if s['distance_sensor'] else 'off'}"
        f" (at desk = closer than {s['presence_cm']} cm, asleep after {s['away_seconds']} s away)",
        f"  Slide pot          {'on' if s['slider'] else 'off'}",
        f"  Alarm              temp OR light bad: 3 beeps; temp AND light bad: "
        + ("nonstop until fixed, reset or muted" if s['nonstop'] else "3 beeps, again every 10 min"),
    ])


def _parse_value(text, kind):
    if kind is bool:
        if text in ("on", "yes", "true", "1"):
            return True
        if text in ("off", "no", "false", "0"):
            return False
        raise ValueError("use on or off")
    return kind(text)


def handle_command(text, settings):
    """Carry out one typed command.

    Returns (reply, action). reply is text to print. action tells the main program what
    else to do: None, "mute", "unmute", "reset", "screen", "quit", or ("set", key) after a change.
    """
    words = text.strip().lower().split()
    if not words:
        return "", None
    cmd = words[0]
    if cmd in ("help", "?"):
        return HELP, None
    if cmd == "show":
        return show_settings(settings), None
    if cmd in ("history", "log"):
        return "\n".join(["  Last log rows:"] + history_lines(read_log(10))), None
    if cmd in ("mute", "unmute", "reset", "screen"):
        return "", cmd
    if cmd in ("quit", "exit", "stop"):
        return "Stopping RoomPal...", "quit"
    if cmd == "set":
        if len(words) != 3 or words[1] not in SETTABLE:
            return "Use: set <name> <value>, where name is one of: " + ", ".join(SETTABLE), None
        key, kind = SETTABLE[words[1]]
        try:
            value = _parse_value(words[2], kind)
        except ValueError:
            return f"'{words[2]}' is not a valid value for {words[1]}.", None
        changed = dict(settings, **{key: value})
        if changed["min_temp"] >= changed["max_temp"]:
            return "mintemp has to be lower than maxtemp.", None
        if key in ("min_light", "presence_cm", "away_seconds") and value < 0:
            return f"{words[1]} can't be negative.", None
        settings.update(changed)
        save_settings(settings)
        shown = ("on" if value else "off") if kind is bool else words[2]
        return f"{words[1]} is now {shown} (saved).", ("set", key)
    return f"Unknown command '{cmd}'. Type 'help' for the list.", None


def _fmt(value, pattern, missing="--"):
    return missing if value is None else pattern.format(value)


def render(status, settings, history, warnings):
    """Build the dashboard text from a status dict made by RoomPal.status()."""
    s = status
    hi_lo = s["hi_lo"]
    temp_range = (f"{hi_lo['temp'][0]:.1f}-{hi_lo['temp'][1]:.1f} F" if "temp" in hi_lo else "--")
    light_range = (f"{hi_lo['light'][0]}-{hi_lo['light'][1]}" if "light" in hi_lo else "--")
    lines = [
        f"RoomPal {s['face']}  {s['word']}".ljust(44) + s["clock"],
        "",
        f"  Temperature  {_fmt(s['temp_f'], '{:.1f} F'):>10}   comfy {settings['min_temp']:g}-"
        f"{settings['max_temp']:g} F{' (slider)' if settings['slider'] else ''}   {s['temp_tag']}",
        f"  Light        {_fmt(s['light'], '{}'):>10}   at least {settings['min_light']}"
        f"   {s['light_tag']}",
        f"  Pressure     {_fmt(s['pressure'], '{:.0f} hPa'):>10}",
        f"  At desk      {'yes' if s['at_desk'] else 'no'} ({s['distance_note']})",
        f"  Today        temp {temp_range}, light {light_range}",
        f"  LCD screen   {s['screen']}    Alarm: {s['alarm']}",
        "",
        "  Recent log:",
        *history_lines(history),
    ]
    lines += ["  ! " + w for w in warnings]
    lines.append("Type a command and press Enter ('help' for the list):")
    return "\n".join(lines)
