"""The race engineer's start window: choose the settings, then start, stop or restart the race
engineer, all in one place. Double-click "Race Engineer.pyw" (or "Start race engineer.bat").

The window runs `run.py` as a separate process with the chosen options, shows what it prints,
and checks /api/health every 2 seconds for the status line. Closing the window stops it.

Settings are kept in settings.json next to run.py, under "launcher". The voice (engine, speaker,
speed) is the same "voice" entry the main page saves, so the window and the page always agree.
New versions are only told about here ("X is out", with What's new), once a day at most and never
while a game runs (updater.py, tell only: a checkout is never changed by the updater).
Standard library only (tkinter); the pure parts (defaults, checks, the command line) are
separate from the window so the tests can use them without a screen.
"""
from __future__ import annotations

import json
import os
import queue
import socket
import subprocess
import sys
import threading
import urllib.request
import webbrowser
from pathlib import Path

from . import __version__, bernie, claude_key, ducking, keys, streamdeck, updater
from .voice import (DEFAULT_SPEAKER, DEFAULT_SPEED, SPEAKERS, SPEED_MAX, SPEED_MIN, load_settings, save_voice,
                    saved_voice)

PACKAGED = getattr(sys, "frozen", False)
ROOT = Path(sys.executable).parent if PACKAGED else Path(__file__).resolve().parents[1]
SETTINGS = ROOT / "settings.json"
UPDATE_HOME = ROOT              # the updater's folder (update\state.json): tell only, from source
KEY = "launcher"
# The start window's update choice (settings.json "update" "mode"). From source a new version is only
# ever told about: "Stop the race engineer, then git pull, or download the new source zip."
UPDATE_MODES = {"tell": "Just tell me", "off": "Never check"}    # the words the main page uses

GAMES = {"auto": "Le Mans Ultimate or iRacing (whichever is running)", "lmu": "Le Mans Ultimate",
         "iracing": "iRacing", "sim": "Demo race (simulator)"}
ENGINES = {"auto": "Piper if installed, else Windows", "piper": "Piper (British voice)", "windows": "Windows voice"}

DEFAULTS = {
    "source": "auto", "lan": True, "port": 8765,
    "speak": True, "gap_calls": True, "sector_calls": True, "plan_calls": True, "traffic_calls": True,
    # The radio's calls (radio.py), each with its run.py option (RADIO_OPTIONS).
    "lap_calls": True, "tyre_calls": True, "temp_calls": True, "out_calls": True, "pace_calls": True,
    "close_calls": True, "limits_calls": True,
    "claude": True, "web_api": True, "tyre_sets": 4,
    # Ask Bernie (bernie.py): the backtick key works out one plan for boxing next lap. The main page's
    # switch keeps the same "ask_bernie" (bernie.save_ask).
    "ask_bernie": True,
    "drivers": "", "max_stint_min": "", "min_drive_min": "", "share": "",
    "sim_speed": 20.0, "sim_minutes": 120.0, "sim_weather": "", "sim_spin": "",
    "autostart": False,
    # The game quieter while the engineer speaks (ducking.py): on, and by how much (0 to 60%).
    "duck_game": True, "duck_percent": ducking.DEFAULT_PERCENT,
}
# The radio's ticks: settings key, run.py option, what the tick says.
RADIO_OPTIONS = (
    ("lap_calls", "--lap-calls", "Over the line: lap time, last-5 average, gaps gained or lost"),
    ("tyre_calls", "--tyre-calls", "Tyres: cold after a stop, in the window, report every 12 laps"),
    ("temp_calls", "--temp-calls", "Track temperature up or down more than 5 C, with the air"),
    ("out_calls", "--out-calls", "A car of your class out of the race"),
    ("pace_calls", "--pace-calls", "Stint pace to the car ahead, inconsistent sectors"),
    ("close_calls", "--close-calls", "Quiet while a car is close; clear and overtake calls"),
    ("limits_calls", "--limits-calls", "Track limits points going up (Le Mans Ultimate)"),
)
CREATE_NO_WINDOW = 0x08000000
# The start window's screen buttons: the same four screens, in the same order, as the touch tabs at the
# top of every page (web/tabs.css). Words on the button, the page's address.
PAGE_BUTTONS = (("Main screen", "/"), ("Pit screen", "/pit"), ("Stops", "/stops"), ("Review", "/review"))
# The race engineer's own icon (tools/make_app_icon.py draws it), next to the pages that use it too.
ICON_DIR = Path(__file__).resolve().parent / "web"


# -- settings ------------------------------------------------------------------------------------

def load(path: Path | None = None) -> dict:
    """The saved launcher settings on top of the defaults; anything of the wrong kind is ignored."""
    saved = load_settings(path or SETTINGS).get(KEY)
    out = dict(DEFAULTS)
    if isinstance(saved, dict):
        for k, default in DEFAULTS.items():
            v = saved.get(k)
            if v is None:
                continue
            if isinstance(default, bool):
                if isinstance(v, bool):
                    out[k] = v
            elif isinstance(default, (int, float)):
                if isinstance(v, str):           # the window keeps its boxes as text ("8765", "35.0")
                    try:
                        v = float(v.strip())
                    except ValueError:
                        continue
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    if v != v or v in (float("inf"), float("-inf")) \
                            or (isinstance(default, int) and not float(v).is_integer()):
                        continue                 # not a number, or a whole number was wanted ("12.5")
                    out[k] = type(default)(v)
            elif isinstance(v, (str, int, float)) and not isinstance(v, bool):
                out[k] = str(v)
    if out["source"] not in GAMES:
        out["source"] = DEFAULTS["source"]
    return out


def save(settings: dict, path: Path | None = None) -> None:
    """Write the launcher's settings; every other entry in settings.json (the voice) is kept."""
    path = Path(path or SETTINGS)
    data = load_settings(path)
    data[KEY] = {k: settings[k] for k in DEFAULTS if k in settings}
    tmp = path.with_suffix(".launcher.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def load_keys(path: Path | None = None) -> dict:
    """The plan keys (keys.py) as saved: {"on": True, "game_only": True, "bind": {"plan_a": "Shift+[", ...}}."""
    return keys.load(load_settings(path or SETTINGS))


def save_keys(chosen: dict, path: Path | None = None) -> None:
    """Write the plan keys under "keys"; every other entry in settings.json is kept."""
    path = Path(path or SETTINGS)
    data = load_settings(path)
    data["keys"] = {"on": bool(chosen["on"]), "game_only": bool(chosen["game_only"]),
                    "bind": {a: keys.normal(chosen["bind"].get(a, "")) for a in keys.ACTIONS}}
    tmp = path.with_suffix(".launcher.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


# Shown beside the "Suggested keys" button: why those keys.
SUGGESTED_NOTE = "Free in Le Mans Ultimate, which ignores Shift, Ctrl and Alt"
# The whole hint beside the button: the note, then how to write a key.
KEYS_HINT = (f"{SUGGESTED_NOTE}. Keys like Shift+B, Ctrl+Alt+F5, NumPad1, Up, - or {{; empty for none. "
             "The keys still reach the game.")


def fill_suggested(bind_vars: dict) -> None:
    """The "Suggested keys" button: every key box gets its suggested key (keys.suggested()). Nothing is
    saved here; the keys are saved on Start or when the window closes, as any change is."""
    for action, combo in keys.suggested().items():
        if action in bind_vars:
            bind_vars[action].set(combo)


def start_key_path() -> str:
    """The Stream Deck box's path: what a "System > Open" key should run on this install (RaceEngineer.exe
    in the download, "Start race engineer.bat" from source), or "" when it is not there."""
    path = streamdeck.start_path(PACKAGED, root=ROOT)
    return str(path) if path else ""


def start_key_words() -> str:
    """The Stream Deck box's numbered steps, one line (the window wraps it)."""
    return streamdeck.steps_line(PACKAGED)


def copy_path(widget, text: str) -> str:
    """The "Copy path" button: `text` onto the clipboard (Tk's own). Returns the words to show."""
    if not text:
        return f"{streamdeck.START_BAT} is not in this folder."
    widget.clipboard_clear()
    widget.clipboard_append(text)
    return "Copied: paste it into App/File."


def open_icons(startfile=None) -> str:
    """The "Open icons folder" button: streamdeck\\png in Explorer. Returns "" or what went wrong."""
    return streamdeck.open_folder(streamdeck.icons_folder(root=ROOT), startfile)


# The Claude box's "Key loaded" tick: its words and colour for each state (bernie.key_tick).
KEY_TICK_COLOURS = {"ok": "#1a7f37", "failing": "#c62828", "none": "#777777", "off": "#777777"}


def key_loaded(environ=None, store=None) -> bool:
    """A Claude key is there for the race engineer: in this window's environment or saved for the
    Windows user. Only whether there is one: the key itself is never shown or kept here."""
    env = os.environ if environ is None else environ
    if (env.get(claude_key.ENV_NAME) or "").strip():
        return True
    try:
        return bool((store or claude_key.default_store()).read())
    except Exception:                            # noqa: BLE001 - no registry, no key
        return False


def key_tick_words(h: dict | None, loaded: bool) -> tuple[str, str]:
    """The tick beside "Add or change the key...": (words, state). From a running race engineer's
    /api/health "claude_key" (which also knows a key that is failing), else whether one is loaded."""
    tick = (h or {}).get("claude_key") if h else None
    if isinstance(tick, dict) and tick.get("state") in KEY_TICK_COLOURS:
        return str(tick.get("text") or ""), tick["state"]
    return ("\u2713 Key loaded", "ok") if loaded else ("No key", "none")


def keys_words(k: dict | None) -> str:
    """The start window's line about the keys, from /api/health's "keys"."""
    if not k:
        return ""
    if not k.get("on"):
        return f"Keys not working: {k['problem']}" if k.get("problem") else "Keys off"
    return "Keys working: " + ", ".join(f"{keys.ACTIONS[a]} {k['keys'][a]}" for a in keys.ACTIONS if a in k["keys"])


def _number(text, kind=float):
    text = str(text).strip()
    if text == "":
        return None
    return kind(text)


def check(s: dict) -> list[str]:
    """Plain-words problems with the settings; empty when they are fine to start with."""
    problems = []
    try:
        port = int(s["port"])
        if not 1024 <= port <= 65535:
            problems.append("Port must be from 1024 to 65535.")
    except (TypeError, ValueError):
        problems.append("Port must be a whole number, such as 8765.")
    try:
        sets = int(s["tyre_sets"])
        if sets < 0:
            problems.append("Tyre sets must be 0 (no limit) or more.")
    except (TypeError, ValueError):
        problems.append("Tyre sets must be a whole number (0 = no limit).")
    for key, label in (("max_stint_min", "Longest stint"), ("min_drive_min", "Least driving")):
        try:
            v = _number(s.get(key, ""))
            if v is not None and v <= 0:
                problems.append(f"{label} must be more than 0 minutes, or empty.")
        except ValueError:
            problems.append(f"{label} must be a number of minutes, or empty.")
    try:
        ducking.check_percent(s.get("duck_percent", ducking.DEFAULT_PERCENT))
    except ValueError as exc:
        problems.append(f"Game quieter during calls {exc}.")
    if s["source"] == "sim":
        for key, label, low in (("sim_speed", "Demo speed", 0.1), ("sim_minutes", "Demo race length", 1)):
            try:
                if float(s[key]) < low:
                    problems.append(f"{label} must be at least {low:g}.")
            except (TypeError, ValueError):
                problems.append(f"{label} must be a number.")
        if str(s.get("sim_spin", "")).strip():
            from .simulator import parse_spins     # only here: the window does not load the simulator otherwise
            try:
                parse_spins(str(s["sim_spin"]).strip())
            except ValueError:
                problems.append("Spin on lap must be lap numbers from 1, such as 12 or 12,30, or empty.")
    return problems


def arguments(s: dict) -> list[str]:
    """The run.py command-line options for these settings (check() them first)."""
    args = ["--source", s["source"], "--port", str(int(s["port"])), "--lan" if s["lan"] else "--no-lan",
            "--voice", "on" if s["speak"] else "off",
            "--gap-calls", "on" if s["gap_calls"] else "off",
            "--sector-calls", "on" if s["sector_calls"] else "off",
            "--plan-calls", "on" if s["plan_calls"] else "off",
            "--traffic-calls", "on" if s["traffic_calls"] else "off",
            "--ask-bernie", "on" if s["ask_bernie"] else "off",
            "--duck-game", "on" if s["duck_game"] else "off",
            "--duck-percent", str(ducking.check_percent(s["duck_percent"])),
            *[x for key, opt, _text in RADIO_OPTIONS for x in (opt, "on" if s[key] else "off")],
            "--tyre-sets", str(int(s["tyre_sets"]))]
    if not s["claude"]:
        args.append("--no-claude")
    if not s["web_api"] and s["source"] in ("auto", "lmu"):
        args.append("--no-web-api")
    if s.get("drivers", "").strip():
        args += ["--drivers", s["drivers"].strip()]
    if s.get("share", "").strip():
        args += ["--share", s["share"].strip()]
    for key, opt in (("max_stint_min", "--max-stint-min"), ("min_drive_min", "--min-drive-min")):
        v = _number(s.get(key, ""))
        if v is not None:
            args += [opt, f"{v:g}"]
    if s["source"] == "sim":
        args += ["--speed", f"{float(s['sim_speed']):g}", "--race-minutes", f"{float(s['sim_minutes']):g}"]
        if s.get("sim_weather", "").strip():
            args += ["--weather", s["sim_weather"].strip()]
        if str(s.get("sim_spin", "")).strip():
            args += ["--demo-spin", str(s["sim_spin"]).strip()]
    return args


def python_for_child() -> str:
    """python.exe (with a console stream to read), even when this window runs under pythonw.exe."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").exists():
        return str(exe.parent / "python.exe")
    return str(exe)


def command(s: dict) -> list[str]:
    if PACKAGED:
        return [sys.executable, *arguments(s)]
    return [python_for_child(), "-u", str(ROOT / "run.py"), *arguments(s)]


def port_busy(port: int) -> bool:
    """Something already answers on this port on this PC (another race engineer, usually)."""
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=0.5):
            return True
    except OSError:
        return False


def health(port: int) -> dict | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{int(port)}/api/health", timeout=1.5) as r:
            return json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError):
        return None


def status_words(h: dict | None) -> str:
    """The status line for a running race engineer, from /api/health."""
    if h is None:
        return "Starting..."
    if h.get("error"):
        return f"Problem: {h['error']}"
    if h.get("waiting"):
        return str(h["waiting"])
    return "Connected: reading the game"


# -- the running race engineer -------------------------------------------------------------------

class Engine:
    """One run.py process: start, stop (with the voice helper it started), and its output lines.
    `state_path`: where the race engineer notes a game volume it has lowered (ducking.py)."""

    def __init__(self, state_path: Path | None = None):
        self.proc: subprocess.Popen | None = None
        self.lines: queue.Queue[str] = queue.Queue()
        self.state_path = state_path if state_path is not None else ROOT / ducking.STATE_NAME

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, cmd: list[str], cwd: Path = ROOT) -> None:
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        flags = CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self.proc = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                     encoding="utf-8", errors="replace", creationflags=flags)
        threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()

    def _read(self, proc: subprocess.Popen) -> None:
        try:
            for line in proc.stdout:
                self.lines.put(line.rstrip("\n"))
        finally:
            proc.stdout.close()
        code = proc.wait()
        self.lines.put(f"(The race engineer stopped, code {code}.)" if code else "(The race engineer stopped.)")

    def stop(self, wait_s: float = 5.0) -> None:
        """Stop it and everything it started (the Piper voice helper too)."""
        proc, self.proc = self.proc, None
        if proc is None or proc.poll() is not None:
            return
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                           creationflags=CREATE_NO_WINDOW)
        else:
            proc.terminate()
        try:
            proc.wait(wait_s)
        except subprocess.TimeoutExpired:
            proc.kill()
        # Ended at once, perhaps part way through a call with the game lowered: put it back now,
        # as the next start would (only when it left its note; never in a dry run).
        if ducking.restore_after_stop(self.state_path):
            self.lines.put("(The game's volume was put back.)")


# -- the window ----------------------------------------------------------------------------------

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_END = b"IEND\xaeB`\x82"     # the IEND chunk with its CRC: the last 8 bytes of every whole PNG


def ico_ok(data: bytes) -> bool:
    """A whole .ico file: the header, at least one entry, every entry inside the file, and each
    picture a whole PNG (signature to IEND) or a bitmap (a 40-byte BITMAPINFOHEADER). Tk takes any
    file without a word and shows a blank icon, so the launcher looks at all of it first."""
    import struct
    if len(data) < 6:
        return False
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    if reserved != 0 or kind != 1 or count == 0 or len(data) < 6 + 16 * count:
        return False
    for i in range(count):
        size, offset = struct.unpack("<II", data[14 + 16 * i:22 + 16 * i])
        if size == 0 or offset < 6 + 16 * count or offset + size > len(data):
            return False
        blob = data[offset:offset + size]
        if blob.startswith(PNG_SIGNATURE):
            if size < 8 + 25 + 12 or blob[12:16] != b"IHDR" or not blob.endswith(PNG_END):
                return False
        elif size < 40 or struct.unpack("<I", blob[:4])[0] != 40:
            return False
    return True


def set_icon(root, folder: Path | None = None) -> bool:
    """The window's icon in its title bar and on the taskbar: favicon.ico on Windows (every size in
    it, so Windows picks the one it needs), else favicon.png. A missing, cut short or unreadable
    file leaves Tk's own icon (or, for the .ico, the PNG): the window opens all the same. True when
    the race engineer's icon was set."""
    import tkinter as tk
    folder = Path(folder or ICON_DIR)
    ico, png = folder / "favicon.ico", folder / "favicon.png"
    if sys.platform == "win32" and ico.is_file():
        try:
            # Tk takes any file without a word (and shows a blank icon), so look at all of it first.
            if not ico_ok(ico.read_bytes()):
                raise OSError("not a whole icon file")
            root.iconbitmap(default=str(ico))
            return True
        except (tk.TclError, OSError):
            pass                                 # unreadable: try the PNG
    if png.is_file():
        try:
            picture = tk.PhotoImage(master=root, file=str(png))
            root.iconphoto(True, picture)
            root.race_engineer_icon = picture    # held, or Tk forgets the picture
            return True
        except (tk.TclError, OSError):
            pass
    return False


def main() -> None:
    import tkinter as tk
    from tkinter import ttk

    s = load()
    ks = load_keys()
    voice = saved_voice(SETTINGS)  # read at call time, so the tests can point SETTINGS elsewhere
    engine = Engine()
    # New versions: told only (a checkout is never changed by the updater). The same once-a-day
    # check, game gate and choice as the race engineer itself; its line goes under the page buttons.
    upd_lines: queue.Queue[str] = queue.Queue()
    upd = updater.Updater(UPDATE_HOME, __version__, frozen=PACKAGED, settings_path=SETTINGS, say=upd_lines.put)

    root = tk.Tk()
    set_icon(root)
    root.title(f"Race engineer {__version__}")
    root.minsize(980, 680)
    style = ttk.Style(root)
    if "vista" in style.theme_names():
        style.theme_use("vista")
    base = ("Segoe UI", 11)
    root.option_add("*Font", base)
    style.configure(".", font=base)
    style.configure("Big.TButton", font=("Segoe UI", 14, "bold"), padding=(18, 10))
    style.configure("Status.TLabel", font=("Segoe UI", 13, "bold"))
    style.configure("Head.TLabelframe.Label", font=("Segoe UI", 11, "bold"))

    v = {k: (tk.BooleanVar(value=val) if isinstance(val, bool)
             else tk.StringVar(value=f"{val:g}" if isinstance(val, float) else str(val)))
         for k, val in s.items()}
    v["source"] = tk.StringVar(value=GAMES[s["source"]])
    v_engine = tk.StringVar(value=ENGINES[voice.get("engine", "auto")])
    v_speaker = tk.StringVar(value=f"{voice.get('speaker', DEFAULT_SPEAKER)} "
                                   f"{SPEAKERS.get(voice.get('speaker', DEFAULT_SPEAKER), '')}".strip())
    v_speed = tk.DoubleVar(value=voice.get("speed", DEFAULT_SPEED))
    started_with: dict = {}

    def current() -> dict:
        out = {}
        for k in DEFAULTS:
            out[k] = v[k].get()
        out["source"] = next(code for code, label in GAMES.items() if label == v["source"].get())
        return out

    k_on = tk.BooleanVar(value=ks["on"])
    k_game = tk.BooleanVar(value=ks["game_only"])
    k_bind = {a: tk.StringVar(value=ks["bind"].get(a, "")) for a in keys.ACTIONS}

    def chosen_keys() -> dict:
        return {"on": k_on.get(), "game_only": k_game.get(), "bind": {a: k_bind[a].get().strip() for a in keys.ACTIONS}}

    def chosen_voice() -> dict:
        return {"engine": next(code for code, label in ENGINES.items() if label == v_engine.get()),
                "speaker": v_speaker.get().split()[0], "speed": round(float(v_speed.get()), 2)}

    # layout: settings on the left, controls and output on the right
    left = ttk.Frame(root, padding=10)
    left.grid(row=0, column=0, sticky="nsw")
    right = ttk.Frame(root, padding=10)
    right.grid(row=0, column=1, sticky="nsew")
    root.columnconfigure(1, weight=1)
    root.rowconfigure(0, weight=1)

    def frame(title):
        f = ttk.LabelFrame(left, text=title, padding=(10, 6), style="Head.TLabelframe")
        f.pack(fill="x", pady=(0, 8))
        f.columnconfigure(1, weight=1)
        return f

    def row(f, r, label, widget):
        ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", padx=(0, 8), pady=2)
        widget.grid(row=r, column=1, sticky="ew", pady=2)

    def tick(f, r, text, var, col=0):
        ttk.Checkbutton(f, text=text, variable=var).grid(row=r, column=col, columnspan=2, sticky="w", pady=1)

    g = frame("Game")
    row(g, 0, "Game", ttk.Combobox(g, textvariable=v["source"], values=list(GAMES.values()), state="readonly", width=44))
    tick(g, 1, "Other PCs and tablets can connect (pit screen on a tablet)", v["lan"])
    row(g, 2, "Port", ttk.Entry(g, textvariable=v["port"], width=8))
    tick(g, 3, "Le Mans Ultimate: read the game's web API (tyre counts, pit times)", v["web_api"])

    vf = frame("Voice")
    tick(vf, 0, "Speak the calls", v["speak"])
    tick(vf, 1, "Gaps to the cars ahead and behind, once a lap", v["gap_calls"])
    tick(vf, 2, "New best sectors", v["sector_calls"])
    tick(vf, 3, "Read the plans out when ready, and ask which one", v["plan_calls"])
    tick(vf, 4, "Faster cars behind (5, 3, 1 seconds) and blue flags", v["traffic_calls"])
    # One row, as the window is already about as tall as a 1080-pixel screen.
    duck = ttk.Frame(vf)
    duck.grid(row=8, column=0, columnspan=2, sticky="w", pady=1)
    ttk.Checkbutton(duck, text="Game quieter while the engineer speaks, by", variable=v["duck_game"]).pack(side="left")
    ttk.Spinbox(duck, from_=0, to=ducking.MAX_PERCENT, increment=5, width=4,
                textvariable=v["duck_percent"]).pack(side="left", padx=(4, 2))
    ttk.Label(duck, text="% (0 to 60)").pack(side="left")
    row(vf, 5, "Voice", ttk.Combobox(vf, textvariable=v_engine, values=list(ENGINES.values()), state="readonly"))
    row(vf, 6, "Speaker", ttk.Combobox(vf, textvariable=v_speaker, state="readonly",
                                       values=[f"{k} {n}" for k, n in SPEAKERS.items()]))
    sp = ttk.Frame(vf)
    speed_label = ttk.Label(sp, width=5)
    ttk.Scale(sp, from_=SPEED_MIN, to=SPEED_MAX, variable=v_speed,
              command=lambda _=None: speed_label.config(text=f"{v_speed.get():.2f}")).pack(side="left", fill="x",
                                                                                         expand=True)
    speed_label.pack(side="left", padx=(6, 0))
    speed_label.config(text=f"{v_speed.get():.2f}")
    row(vf, 7, "Speed", sp)

    rf = frame("Race")
    row(rf, 0, "Tyre sets (0 = no limit)", ttk.Entry(rf, textvariable=v["tyre_sets"], width=6))
    row(rf, 1, "Team drivers (A,B,C)", ttk.Entry(rf, textvariable=v["drivers"]))
    row(rf, 2, "Longest stint (min)", ttk.Entry(rf, textvariable=v["max_stint_min"], width=6))
    row(rf, 3, "Least driving each (min)", ttk.Entry(rf, textvariable=v["min_drive_min"], width=6))
    row(rf, 4, "Driving share (2,1,1)", ttk.Entry(rf, textvariable=v["share"], width=12))

    df = frame("Demo race (simulator only)")
    row(df, 0, "Speed (x real time)", ttk.Entry(df, textvariable=v["sim_speed"], width=6))
    row(df, 1, "Length (min)", ttk.Entry(df, textvariable=v["sim_minutes"], width=6))
    row(df, 2, "Weather", ttk.Entry(df, textvariable=v["sim_weather"]))
    ttk.Label(df, text='e.g. rain-at:10,dry-at:30', foreground="#666").grid(row=3, column=1, sticky="w")
    row(df, 4, "Spin on lap", ttk.Entry(df, textvariable=v["sim_spin"], width=10))
    ttk.Label(df, text="e.g. 12 or 12,30: your car spins, losing tread and taking damage",
              foreground="#666").grid(row=5, column=1, sticky="w")

    cf = frame("Claude link")
    tick(cf, 0, "Ask Claude to pick between the plans (needs a key)", v["claude"])
    tick(cf, 1, "Ask Bernie: the ` key works out one plan for boxing next lap", v["ask_bernie"])
    kr = ttk.Frame(cf)
    kr.grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))
    claude_btn = ttk.Button(kr, text="Add or change the key...")
    claude_btn.pack(side="left")
    # Whether a key is loaded (never the key): green "✓ Key loaded", grey "No key", red when failing.
    key_label = ttk.Label(kr, text="", font=("Segoe UI", 10, "bold"))
    key_label.pack(side="left", padx=(10, 0))
    loaded = {"key": key_loaded()}

    def show_key_tick(h: dict | None) -> None:
        words, state = key_tick_words(h, loaded["key"])
        key_label.config(text=words, foreground=KEY_TICK_COLOURS[state])
    show_key_tick(None)
    ttk.Checkbutton(left, text="Start the race engineer when this window opens",
                    variable=v["autostart"]).pack(anchor="w")

    # right: status, buttons, pages, output
    status = ttk.Label(right, text="Stopped", style="Status.TLabel")
    status.pack(anchor="w")
    note = ttk.Label(right, text="", foreground="#b35c00")
    note.pack(anchor="w", pady=(2, 6))
    buttons = ttk.Frame(right)
    buttons.pack(anchor="w", pady=(0, 8))
    start_btn = ttk.Button(buttons, text="Start", style="Big.TButton")
    start_btn.pack(side="left")
    restart_btn = ttk.Button(buttons, text="Restart", style="Big.TButton")
    restart_btn.pack(side="left", padx=8)
    pages = ttk.Frame(right)
    pages.pack(anchor="w", pady=(0, 8))
    page_btns = []
    for text, path in PAGE_BUTTONS:
        b = ttk.Button(pages, text=text,
                       command=lambda p=path: webbrowser.open(f"http://localhost:{int(started_with.get('port', 8765))}{p}"))
        b.pack(side="left", padx=(0, 6))
        page_btns.append(b)
    uf = ttk.Frame(right)
    uf.pack(anchor="w", pady=(0, 4))
    ttk.Label(uf, text="Updates").pack(side="left")
    upd_mode = tk.StringVar(value=UPDATE_MODES["off" if upd.mode() == "off" else "tell"])
    ttk.Combobox(uf, textvariable=upd_mode, values=list(UPDATE_MODES.values()), state="readonly",
                 width=34).pack(side="left", padx=(6, 8))
    upd_mode.trace_add("write", lambda *_: upd.set_mode(
        next(code for code, label in UPDATE_MODES.items() if label == upd_mode.get())))
    whats_new = ttk.Button(uf, text="What's new")                # shown once a new version is out
    upd_text = ttk.Label(right, text="", foreground="#1f5f99", wraplength=640, justify="left")
    upd_text.pack(anchor="w", pady=(0, 6))
    ef = ttk.LabelFrame(right, text="Engineer calls (spoken when the voice is on)", padding=(10, 6),
                        style="Head.TLabelframe")
    ef.pack(fill="x", pady=(0, 8))
    for i, (key, _opt, text) in enumerate(RADIO_OPTIONS):
        ttk.Checkbutton(ef, text=text, variable=v[key]).grid(row=i, column=0, sticky="w", pady=1)
    kf = ttk.LabelFrame(right, text="Keys and Stream Deck", padding=(10, 6), style="Head.TLabelframe")
    kf.pack(fill="x", pady=(0, 8))
    ttk.Checkbutton(kf, text="Keys lock a plan while driving (a Stream Deck Hotkey button can send them)",
                    variable=k_on).grid(row=0, column=0, columnspan=4, sticky="w")
    ttk.Checkbutton(kf, text="Only while Le Mans Ultimate or iRacing is the window in front",
                    variable=k_game).grid(row=1, column=0, columnspan=4, sticky="w")
    per = (len(keys.ACTIONS) + 1) // 2                     # two columns
    for i, (a, label) in enumerate(keys.ACTIONS.items()):
        r, c = 2 + i % per, (i // per) * 2
        ttk.Label(kf, text=label).grid(row=r, column=c, sticky="w", padx=(0 if c == 0 else 16, 6), pady=1)
        ttk.Entry(kf, textvariable=k_bind[a], width=14).grid(row=r, column=c + 1, sticky="w", pady=1)
    # Below the keys, however many there are: the button with the hint wrapped beside it in one row,
    # not a row each, as the window is already about as tall as a 1080-pixel screen.
    sf = ttk.Frame(kf)
    sf.grid(row=2 + per, column=0, columnspan=4, sticky="w", pady=(4, 0))
    ttk.Button(sf, text="Suggested keys", command=lambda: fill_suggested(k_bind)).pack(side="left", anchor="n")
    ttk.Label(sf, text=KEYS_HINT, foreground="#666", wraplength=550,
              justify="left").pack(side="left", padx=(8, 0))
    # Wrapped: with every key set, "Keys working: ..." is longer than the window is wide.
    keys_state = ttk.Label(kf, text="", wraplength=520, justify="left")
    keys_state.grid(row=3 + per, column=0, columnspan=4, sticky="w")
    # One Stream Deck key that starts everything (streamdeck.py): the path, Copy, the icons, the steps.
    # Two rows, paid for by a shorter output box (10 lines; it still grows with the window): with the
    # keys box's Ask Bernie row too, the window is no taller than before (about 1,165 px at 100%).
    # "Copied" shows on the button itself; a problem goes in the note at the top.
    sd = ttk.LabelFrame(right, text="Stream Deck: one key to start the race engineer", padding=(10, 2),
                        style="Head.TLabelframe")
    sd.pack(fill="x", pady=(0, 6))
    sd.columnconfigure(0, weight=1)
    sd_path = tk.StringVar(value=start_key_path() or f"{streamdeck.START_BAT} is not in this folder")
    ttk.Entry(sd, textvariable=sd_path, state="readonly").grid(row=0, column=0, sticky="ew")
    copy_btn = ttk.Button(sd, text="Copy path", width=11)
    copy_btn.grid(row=0, column=1, padx=(6, 0))
    ttk.Button(sd, text="Open icons folder", command=lambda: note.config(text=open_icons())).grid(
        row=0, column=2, padx=(6, 0))
    ttk.Label(sd, text=start_key_words(), foreground="#666", font=("Segoe UI", 9), wraplength=640,
              justify="left").grid(row=1, column=0, columnspan=3, sticky="w", pady=(1, 0))

    def copy_start_path() -> None:
        words = copy_path(root, start_key_path())
        if words.startswith("Copied"):
            copy_btn.config(text="Copied")
            timers["copied"] = root.after(2000, lambda: copy_btn.config(text="Copy path"))
        else:
            note.config(text=words)
    copy_btn.config(command=copy_start_path)
    out = tk.Text(right, height=10, wrap="word", font=("Consolas", 10), state="disabled", background="#f7f7f7")
    out.pack(fill="both", expand=True)

    def show(line: str) -> None:
        out.config(state="normal")
        out.insert("end", line + "\n")
        lines = int(out.index("end-1c").split(".")[0])
        if lines > 2000:
            out.delete("1.0", f"{lines - 2000}.0")
        out.see("end")
        out.config(state="disabled")

    def save_all() -> list[str]:
        cur = current()
        problems = check(cur) + keys.problems(chosen_keys()["bind"])
        if not problems:
            save(cur)
            save_voice(SETTINGS, **chosen_voice())
            save_keys(chosen_keys())
        return problems

    def start() -> None:
        problems = save_all()
        if problems:
            note.config(text=" ".join(problems))
            return
        cur = current()
        if port_busy(cur["port"]):
            note.config(text=f"Something on this PC already uses port {cur['port']}: probably a race engineer "
                             "started another way. Close that one first, or choose another port.")
            return
        cmd = command(cur)
        show("> " + " ".join(f'"{a}"' if " " in a else a for a in cmd[1:]))
        engine.start(cmd)
        started_with.clear()
        started_with.update(cur, voice=chosen_voice(), keys=chosen_keys())
        note.config(text="")
        refresh()

    def stop() -> None:
        engine.stop()
        started_with.clear()
        refresh()

    def restart() -> None:
        engine.stop()
        start()

    def toggle() -> None:
        stop() if engine.running else start()

    def add_key() -> None:
        bat = ROOT / "Set up Claude link.bat"
        if bat.exists() and sys.platform == "win32":
            os.startfile(str(bat))
        else:
            note.config(text=f"Run {'RaceEngineer.exe --setup-claude' if PACKAGED else 'python run.py --setup-claude'} "
                             "in a terminal. A running race engineer picks the key up by itself.")

    start_btn.config(command=toggle)
    restart_btn.config(command=restart)
    claude_btn.config(command=add_key)

    last = {"health": None}
    timers: dict = {}

    def poll_health() -> None:
        if engine.running and started_with:
            port = started_with["port"]
            threading.Thread(target=lambda: last.__setitem__("health", health(port)), daemon=True).start()
        else:
            last["health"] = None
            loaded["key"] = key_loaded()          # a key added with "Set up Claude link.bat" shows at once
        timers["health"] = root.after(2000, poll_health)

    def refresh() -> None:
        while True:
            try:
                show(engine.lines.get_nowait())
            except queue.Empty:
                break
        while True:
            try:
                line = upd_lines.get_nowait()
            except queue.Empty:
                break
            upd_text.config(text=line)
            url = upd.source.notes_url(upd.latest() or "")
            if url:
                whats_new.config(command=lambda u=url: webbrowser.open(u))
                whats_new.pack(side="left")
        running = engine.running
        start_btn.config(text="Stop" if running else "Start")
        restart_btn.state(["!disabled"] if running else ["disabled"])
        for b in page_btns:
            b.state(["!disabled"] if running else ["disabled"])
        if running:
            h = last["health"]
            claude = f"   Claude link: {h['claude']}" if h and h.get("claude") else ""
            status.config(text=status_words(h) + claude)
            keys_state.config(text=keys_words(h.get("keys")) if h else "")
            show_key_tick(h)
            changed = started_with and ({k: started_with.get(k) for k in DEFAULTS if k != "autostart"} !=
                                        {k: v2 for k, v2 in current().items() if k != "autostart"}
                                        or started_with.get("voice") != chosen_voice()
                                        or started_with.get("keys") != chosen_keys())
            if changed and not note.cget("text").startswith("Something"):
                note.config(text="Settings changed: press Restart to use them.")
            elif not changed and note.cget("text").startswith("Settings changed"):
                note.config(text="")
        else:
            status.config(text="Stopped")
            keys_state.config(text="")
            show_key_tick(None)
            if note.cget("text").startswith("Settings changed"):
                note.config(text="")
        timers["refresh"] = root.after(300, refresh)

    def on_close() -> None:
        save_all()                               # saves only when every setting is fine
        engine.stop()
        upd.stop()
        for t in timers.values():
            root.after_cancel(t)
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    show(f"Race engineer {__version__}. Choose the settings, then press Start. Closing this window stops it.")
    refresh()
    poll_health()
    if s["autostart"]:
        root.after(300, start)
    upd.start()
    try:
        root.mainloop()
    finally:
        upd.stop()                               # the check thread never outlives the window


if __name__ == "__main__":
    main()
