"""The race engineer's start window: choose the settings, then start, stop or restart the race
engineer, all in one place. Double-click "Race Engineer.pyw" (or "Start race engineer.bat").

The window runs `run.py` as a separate process with the chosen options, shows what it prints,
and checks /api/health every 2 seconds for the status line. Closing the window stops it. In the
download, RaceEngineer.exe started with no options opens this window (run.py run_window), and its
Start runs RaceEngineer.exe --server with the options.

The Race Day Brief button, beside Start and Restart, opens the Race Day Brief (briefwindow.py): the
practice data, the race and its rules, Plans A, B and C, then a plan changed, named and saved. It
works with the race engineer stopped or running.

Settings are kept in settings.json next to run.py, under "launcher". The voice (engine, speaker,
speed) is the same "voice" entry /setup saves, so the window and the page always agree.

Mode, at the top of the right-hand column: "Race engineer" (as always, the default) or "Track guide"
(RUN_MODES). It is saved as "mode" and sent at every Start and Restart as run.py's --mode engineer or
--mode track-guide; changed while the race engineer runs, it is used at the next Restart. While Track
guide is chosen its warning (TRACK_GUIDE_WARNING) shows under the choice, in a label of its own. A race
engineer running in Track Guide Mode says so on the status line (/api/health's "mode"), and the
faster-cars tick is not sent to it live (its traffic calls stay off for that run).

The set-up lives here, not on the Main screen: the voice (with Test voice), the Claude link's key
(add, change, remove, and the "Key loaded" tick, with "API Costs" under it: the last session's Claude
calls and cost, and the total so far, from logs\\api-costs.json, apicost.py), updates and the Stream
Deck key. With the race engineer running, a new voice, speaker or speed and the faster-cars tick go
to it at once (POST /api/voice on this PC, as /setup does); every other setting is used at the next
Start or Restart.

Updates: the same Updater as the race engineer (updater.py), with the same once-a-day check, game
gate and choice, and its buttons: Check now, Not this one and What's new; for a downloaded copy also
Download, Install and restart now, Go back and "Fetch new versions for me". From source a new version
is only told about (a checkout is never changed by the updater). Nothing is checked or put in while
a game runs, and every button is off then and while the race engineer reports a live session. The
window asks its Updater every UPDATE_POLL_S seconds on a worker thread, and Check now and Not this one
are passed on to a running race engineer (POST /api/update), so /setup agrees. A live session is
/api/health's "live" (session_live), never a guess from an empty "waiting".
In the download this window's Updater fetches and installs: the race engineer it starts is told so
(RACE_ENGINEER_START_WINDOW=1), and its Setup page, /setup, then only checks and tells.
Standard library only (tkinter); the pure parts (defaults, checks, the command line, what the update
row shows, the posts to a running race engineer) are separate from the window so the tests can use
them without a screen.
"""
from __future__ import annotations

import http.client
import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

from . import __version__, apicost, bernie, claude_key, ducking, keys, results_xml, streamdeck, updater
from .voice import (DEFAULT_SPEAKER, DEFAULT_SPEED, SPEAKERS, SPEED_MAX, SPEED_MIN, TEST_LINE, Speaker, find_piper,
                    load_settings, save_voice, saved_voice)

PACKAGED = getattr(sys, "frozen", False)
ROOT = Path(sys.executable).parent if PACKAGED else Path(__file__).resolve().parents[1]
SETTINGS = ROOT / "settings.json"
UPDATE_HOME = ROOT              # the updater's folder (update\state.json): tell only, from source
KEY = "launcher"
# The start window's update choice (settings.json "update" "mode"), in /setup's words. From source a new
# version is only ever told about: "Stop the race engineer, then git pull, or download the new source zip."
UPDATE_MODES = {"tell": "Just tell me", "off": "Never check"}
# A downloaded copy may also fetch new versions by itself (the default there).
UPDATE_MODES_PACKAGED = {"auto": "Fetch new versions for me", **UPDATE_MODES}
# The update row's buttons, in order: the Updater's status() "can" key, and the words on the button. Each
# shows only when status() says it can be done now, and none while a game runs.
UPDATE_BUTTONS = (("check", "Check now"), ("skip", "Not this one"), ("download", "Download"),
                  ("install", "Install and restart now"), ("go_back", "Go back"))
UPDATE_GAME_LINE = "A game is running: nothing is checked or put in until it is closed."
UPDATE_LIVE_LINE = "A session is live: nothing is checked or put in until it ends."
UPDATE_POLL_S = 15.0            # how often the window asks its Updater (off the window's thread); and after a press
VOICE_REFUSED = "The running race engineer did not take the voice"

GAMES = {"auto": "Le Mans Ultimate or iRacing (whichever is running)", "lmu": "Le Mans Ultimate",
         "iracing": "iRacing", "sim": "Demo race (simulator)"}
ENGINES = {"auto": "Piper if installed, else Windows", "piper": "Piper (British voice)", "windows": "Windows voice"}
# What the race engineer does for the whole run: the window's "Mode" choice, saved under "mode" and sent
# at every Start and Restart as run.py's --mode with the same word. (Not the update choice above, which
# has its own names.) Code, words on the choice.
ENGINEER, TRACK_GUIDE = "engineer", "track-guide"
RUN_MODES = {ENGINEER: "Race engineer", TRACK_GUIDE: "Track guide"}
MODE_LABEL = "Mode"
# Shown under the choice while Track guide is chosen, in a label of its own (never the note).
TRACK_GUIDE_WARNING = "Track Guide Mode works only in practice or a test day with no other cars on track."
MODE_WARNING_COLOUR = "#c62828"
# The status line's first words while the running race engineer reports the mode (/api/health "mode").
TRACK_GUIDE_STATUS = "Track Guide Mode"

DEFAULTS = {
    "source": "auto", "lan": True, "port": 8765,
    # Race engineer (as always) or Track guide (RUN_MODES): only a code from there is ever loaded.
    "mode": ENGINEER,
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
# The Race Day Brief (briefwindow.py): a big button beside Start and Restart. It works with the race
# engineer stopped or running: it only reads the car book and writes the saved plans, in the logs folder.
BRIEF_BUTTON = "Race Day Brief"
LOGS = ROOT / "logs"            # the race engineer's logs folder (run.py --logs, as Start runs it)
# What the Claude calls cost (apicost.py): the record the race engineer and the Race Day Brief's link keep
# there. Shown only here, under the Claude key, as "API Costs"; never on a page the app serves, never spoken.
API_COSTS = LOGS / apicost.FILE_NAME
API_COSTS_LABEL = "API Costs"
API_COSTS_WRAP = 470            # px: the words beside it wrap here rather than widen the settings column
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
    if out["mode"] not in RUN_MODES:                     # anything else saved there: Race engineer
        out["mode"] = DEFAULTS["mode"]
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


def brief_link(on: bool, store=None):
    """The Claude link for the Race Day Brief's "Ask Bernie to check these plans": a Strategist of the
    start window's own (the same model and key as the race engineer's), or None when the "Ask Claude to
    pick between the plans" tick is off (`on`). Made only when the button is pressed, on the dialog's
    worker thread. `store`: the saved key's store (the tests' own; the Windows user's when None)."""
    if not on:
        return None
    from .strategist import Strategist         # (the Claude package is loaded only now)
    # Its calls are counted with the race engineer's (apicost.py): a session of its own in the same record.
    return Strategist(enabled=True, store=store or claude_key.default_store(), costs=apicost.Book(API_COSTS))


def api_costs_words(path: Path | None = None) -> str:
    """The words beside "API Costs": the last session's calls and cost, then the total since the record
    was started (apicost.words), "Last session: 12 calls, $0.41 · Total since 1 Dec 2026: 85 calls, $2.93".
    Read from the record in the logs folder; nothing is written here."""
    last, total = apicost.words(apicost.read(path or API_COSTS))
    return f"{last} \u00b7 {total}" if total else last


def api_costs_stamp(path: Path | None = None):
    """When the record last changed (None: there is none), so the window reads it again only then."""
    try:
        st = (path or API_COSTS).stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size, st.st_ino)


def key_tick_words(h: dict | None, loaded: bool) -> tuple[str, str]:
    """The tick beside "Add or change the key...": (words, state). From a running race engineer's
    /api/health "claude_key" (which also knows a key that is failing), else whether one is loaded."""
    tick = (h or {}).get("claude_key") if h else None
    if isinstance(tick, dict) and tick.get("state") in KEY_TICK_COLOURS:
        return str(tick.get("text") or ""), tick["state"]
    return ("\u2713 Key loaded", "ok") if loaded else ("No key", "none")


# -- updates ---------------------------------------------------------------------------------------

def update_modes(kind: str) -> dict:
    """The update choices for this install (updater.install_kind): "Fetch new versions for me" only
    for a downloaded copy, which is the only one the updater changes."""
    return UPDATE_MODES_PACKAGED if kind == "packaged" else UPDATE_MODES


def update_view(st: dict | None, notes_url=None) -> dict:
    """What the window's update row shows for Updater.status() `st`: the line, the buttons (UPDATE_BUTTONS
    keys, in order), the "Go back to X" words, the one-time card to close with OK ("first_run", "updated",
    "rolled_back" or "went_back"), the release page for What's new and the pre-filled issue for Tell us.
    `notes_url(version)` builds a release page address (the Updater's source). While a game runs there
    are no buttons at all; the updater refuses then too."""
    view = {"line": "", "buttons": [], "go_back": "Go back", "card": None, "notes_url": None, "tell_url": None}
    if not st or st.get("kind") == "copy":
        return view
    can = st.get("can") or {}
    line = str(st.get("line") or "")
    card = None
    rolled = st.get("rolled_back")
    if isinstance(rolled, dict):
        card = "rolled_back"
        v, old = rolled.get("version", "?"), rolled.get("from", "?")
        line = (f"Going back to {v} did not work, so you are still on {old}." if rolled.get("go_back")
                else updater.ROLLED_BACK.format(v=v, old=old))
        url = rolled.get("issue_url")
        if isinstance(url, str) and url.startswith(updater.ISSUES_URL + "?"):
            view["tell_url"] = url
    elif isinstance(st.get("went_back"), dict):
        card, line = "went_back", updater.WENT_BACK.format(v=st["went_back"].get("version", "?"))
    elif isinstance(st.get("updated"), dict):
        card = "updated"
        v = st["updated"].get("version", "")
        notes = [str(n) for n in st["updated"].get("notes") or []]
        line = updater.UPDATED.format(v=v) + (" What's new: " + " ".join(notes) if notes else "")
        if notes_url and updater.valid_version(v, test=True):
            view["notes_url"] = notes_url(v)
    elif st.get("card"):
        card, line = "first_run", str(st.get("card_text") or updater.CARD_TEXT) + " Choose below, or OK to keep it."
    view["card"], view["line"] = card, here_words(line)
    line = view["line"]
    if not view["notes_url"] and st.get("notes") and st.get("notes_url"):
        view["notes_url"] = st["notes_url"]          # the newest version's release page: its notes and the rest
    if st.get("game"):
        view["line"] = (line + " " if card else "") + UPDATE_GAME_LINE
        return view
    view["buttons"] = [k for k, _words in UPDATE_BUTTONS if can.get(k)]
    if st.get("previous"):
        view["go_back"] = f"Go back to {st['previous']}"
    return view


# The Updater's words as this window shows them. Its buttons are right here, so "on the Setup page (/setup)"
# becomes "here". In the download an update goes in when RaceEngineer.exe, this window, next opens: never at
# Start, as the window holds the folder while it is open, so "next time you start" becomes "next time this
# window opens". From source none of these lines is ever said (updates are tell only there).
HERE_WORDS = ((" on the Setup page (/setup)", " here"),
              ("next time you start the race engineer", "next time this window opens"),
              ("used next time you start.", "used next time this window opens."))


def here_words(line) -> str:
    """One of the Updater's lines (or a line from the download's start-up check) for this window."""
    text = str(line)
    for old, new in HERE_WORDS:
        text = text.replace(old, new)
    return text


def window_words(put):
    """The Updater's lines for this window's update row, in this window's words (here_words): "Press
    Download here to fetch it."."""
    return lambda line: put(here_words(line))


def update_do(upd, action: str, *, card: str | None = None, mode: str | None = None) -> tuple[bool, str]:
    """One press in the update row: the Updater does it; (whether it did, what it says). Install and Go
    back hand over to the updater's own program, which closes the window first (the window stops the
    race engineer before it asks, and starts it again if the Updater then refuses). The Updater refuses
    whatever it must while a game runs."""
    if action == "ok":                               # close the one-time card
        if card == "first_run":
            return upd.set_mode(mode or upd.mode())
        if card:
            return upd.dismiss(card)
        return False, ""
    do = {"check": upd.check_now, "skip": upd.skip, "download": upd.download, "install": upd.install_now,
          "go_back": upd.go_back}.get(action)
    if do is None:
        return False, ""
    try:
        ok, words = do()
    except Exception as exc:                         # noqa: BLE001 - the window carries on
        return False, f"Update problem: {type(exc).__name__}"
    return bool(ok), words


def update_action(upd, action: str, *, card: str | None = None, mode: str | None = None) -> str:
    """update_do's words only."""
    return update_do(upd, action, card=card, mode=mode)[1]


def update_relay(action: str, st: dict | None) -> dict | None:
    """What a running race engineer's own Updater is sent (POST /api/update) after Check now or Not this
    one in the window, so the two agree: from source each keeps its check in memory only, so a skip here
    would otherwise not reach /setup until the next Start. None: nothing to send."""
    if action == "check":
        return {"action": "check"}
    if action == "skip":
        v = (st or {}).get("latest") or (st or {}).get("ready")
        return {"action": "skip", "version": v} if updater.valid_version(v, test=True) else {"action": "skip"}
    return None


# -- the running race engineer's API (this PC only) -----------------------------------------------

def api_post(port: int, path: str, body: dict, *, urlopen=None, timeout: float = 3.0) -> dict | None:
    """POST `body` as JSON to the race engineer running on this PC (127.0.0.1). No Origin header: the
    server takes a post with none from a program on this PC, as from /setup's own buttons. Its answer
    (an error answer too), or None when it does not answer."""
    req = urllib.request.Request(f"http://127.0.0.1:{int(port)}{path}", data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with (urlopen or urllib.request.urlopen)(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            answer = json.loads(exc.read().decode("utf-8"))
        except (OSError, ValueError, http.client.HTTPException):
            answer = None
        return answer if isinstance(answer, dict) else {"error": f"HTTP {exc.code}"}
    except (OSError, ValueError, http.client.HTTPException):   # IncompleteRead, BadStatusLine: no answer
        return None


def api_get(port: int, path: str, *, urlopen=None, timeout: float = 3.0) -> dict | None:
    """GET `path` from the race engineer running on this PC (127.0.0.1): its JSON answer, or None
    when it does not answer (or answers an error)."""
    try:
        with (urlopen or urllib.request.urlopen)(f"http://127.0.0.1:{int(port)}{path}", timeout=timeout) as r:
            answer = json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError, http.client.HTTPException):
        return None
    return answer if isinstance(answer, dict) else None


def piper_ready() -> bool:
    """The Piper voice is installed for this copy ("auto" then means Piper, as at Start)."""
    return find_piper(ROOT, PACKAGED)[0] is not None


def voice_news(saved: dict, seen: dict) -> dict:
    """What of the saved voice was picked somewhere else (the Setup page) since the window last saw it:
    {"engine", "speaker", "speed"}, only those that changed."""
    return {k: saved[k] for k in ("engine", "speaker", "speed") if k in saved and saved[k] != seen.get(k)}


def live_voice_body(now: dict, before: dict, *, piper: bool) -> dict:
    """What a running race engineer needs (POST /api/voice) to use the window's voice choice now: only
    what changed since `before`. `now` and `before`: {"engine", "speaker", "speed", "traffic"}. "auto"
    goes as the voice it means here (`piper`: the Piper voice is installed), as it does at Start."""
    body = {}
    if now.get("engine") != before.get("engine"):
        engine = now.get("engine", "auto")
        body["engine"] = ("piper" if piper else "windows") if engine == "auto" else engine
    for key in ("speaker", "speed", "traffic"):
        if key in now and now[key] != before.get(key):
            body[key] = now[key]
    return body


def say_test(choice: dict, *, home: Path | None = None, packaged: bool | None = None, make_speaker=None,
             ready_s: float = 15.0, said_s: float = 20.0, clock=time.monotonic, sleep=time.sleep) -> str:
    """Test voice with the race engineer stopped: the chosen voice (choice: engine, speaker, speed) says
    TEST_LINE on this PC through the voice's own code (voice.Speaker: the Piper helper, or Windows' own
    voice), and never the other one. It waits for Piper to load first, then for the line to be said,
    then closes the voice. RACE_ENGINEER_VOICE_DRYRUN is honoured
    as everywhere: nothing is played then. Runs on its own thread; returns the words to show, and never
    raises (a voice that cannot be made says so in the words), so the button always comes back."""
    speaker = None
    try:
        command, why = find_piper(ROOT if home is None else home, PACKAGED if packaged is None else packaged)
        engine = choice.get("engine", "auto")
        if engine == "piper" and command is None:
            return f"The Piper voice is not here ({why})."
        speaker = (make_speaker or Speaker)(on=True, engine=engine, speaker=choice.get("speaker", DEFAULT_SPEAKER),
                                            speed=choice.get("speed", DEFAULT_SPEED), piper_command=command,
                                            piper_reason=why)
        if not speaker.available:
            return "No voice on this PC to test."
        if speaker.engine == "piper":
            speaker.warm()
            deadline = clock() + ready_s
            while speaker.piper.state not in ("ready", "failed", "missing") and clock() < deadline:
                sleep(0.1)
            if speaker.piper.state != "ready":
                return "The Piper voice did not load in time."
        heard: list[str] = []
        speaker.on_event = lambda line, status, info: heard.append(status)
        if not speaker.say(TEST_LINE, urgent=True):
            return "The voice did not take the line."
        deadline = clock() + said_s
        while not speaker.free() and clock() < deadline:
            sleep(0.1)
        if "dropped" in heard or heard[-1:] == ["error"] or not speaker.free():
            return "The voice did not say the line."
    except Exception as exc:                         # noqa: BLE001 - the window carries on
        return f"Test voice failed: {type(exc).__name__}"
    finally:
        if speaker is not None:
            try:
                speaker.close()
            except Exception:                        # noqa: BLE001 - closing a broken voice
                pass
    return "Voice tested."


def remove_key(port: int | None = None, *, environ=None, store=None, post=None) -> str:
    """The window's "Remove key": the Windows user's saved Claude key goes. Through the running race
    engineer when there is one (it stops using the key at once, as /setup's button), else straight from
    the store. A copy this window inherited at log-in goes from its environment too, or the next Start
    would hand it on. Only ever compared, never shown or kept."""
    env = os.environ if environ is None else environ
    store = store or claude_key.default_store()
    try:
        saved = store.read()
    except Exception:                                # noqa: BLE001 - no registry: nothing saved
        saved = None
    words = None
    if port:
        answer = (post or api_post)(port, "/api/claude", {"remove": True})
        if isinstance(answer, dict) and answer.get("message"):
            words = str(answer["message"])
    if words is None:
        try:
            removed = store.remove()
        except claude_key.NotSupported as exc:
            return str(exc)
        except OSError:
            return "Could not remove the saved key (Windows refused) - try again"
        words = "Saved key removed" if removed else "There was no saved key"
    if saved and (env.get(claude_key.ENV_NAME) or "").strip() == saved:
        env.pop(claude_key.ENV_NAME, None)
    return words + "."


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


RESULTS_HOW = {"setting": "set here", "game": "from the running game", "steam": "from Steam"}


def find_results(setting: str | None):
    """Le Mans Ultimate's results folder (results_xml.find_folder: the setting, the running game, Steam's
    libraries; the registry only read). Its own name so the tests can stand in for it."""
    return results_xml.find_folder(setting)


def results_words(setting: str | None, finder=None) -> str:
    """The start window's words for Le Mans Ultimate's results folder (results_xml.py): found or not,
    and how. The box beside them holds the folder set by hand (kept in settings.json)."""
    if setting and results_xml.check_dir(setting) is None:
        return "That folder is not there: empty the box to find it automatically"
    try:
        found, how = (finder or find_results)(setting)
    except Exception:                            # noqa: BLE001 - only words for the window
        found, how = None, None
    if found is None:
        return "Not found: start the game once, or set the folder here"
    return f"Found ({RESULTS_HOW.get(how, how)})"


RESULTS_HINT = "Found automatically, nothing to set"


def results_hint(setting: str | None, words: str, words_for: str | None = None) -> str:
    """The grey hint in the start window's EMPTY results folder box: the folder was found without one
    being set, so there is nothing to do ("" with a folder typed, or with none found). `words` is
    results_words' line and `words_for` the folder it was worked out for (None or "": none set):
    words about a folder set by hand say nothing of whether the game's folder is found without it,
    so the box emptied after them shows no hint until the words are worked out again. It is laid
    over the box and is never the box's own text, so it can never be saved as a folder."""
    return RESULTS_HINT if not (setting or "").strip() and not (words_for or "").strip() \
        and (words or "").startswith("Found") else ""


LEARN_NOT_RUNNING = "Start the race engineer first: it reads the past races (with no game running)"
LEARN_READING = "Reading past races in the background"
LEARN_POLL_S = 2.0              # while past races are read, the start window asks how far it has got this often
LEARN_FOLLOW_S = 900.0          # ... and for no longer than this after one press


def learn_words(answer: dict | None) -> str:
    """The start window's words for Learn from past races, from the running race engineer's answer
    (POST or GET /api/stops/backfill): what it said, and the stand book in short. No answer: said so.
    While a pass is under way, how far it has got, once the files are counted. The answer to the
    press itself comes before that ("ok": the pass has only just begun, and any count in it is not
    this pass's): shown as a count it read "Reading past races: 0 of 0", as if nothing was found."""
    if not isinstance(answer, dict):
        return LEARN_NOT_RUNNING
    words = str(answer.get("message") or answer.get("words") or "").strip()
    book = answer.get("book") if isinstance(answer.get("book"), dict) else {}
    if answer.get("running"):
        total = int(answer.get("files") or 0)
        if total and not answer.get("ok"):
            done = int(answer.get("read") or 0) + int(answer.get("skipped") or 0)
            words = f"Reading past races: {done} of {total}"
        else:
            words = words or LEARN_READING
    elif book.get("stops"):
        words = (words + ". " if words else "") + f"The book holds {book['stops']} stops from {book.get('files') or 0} races"
    return words or "Nothing learnt yet"


def learn_past_races(port: int | None, post=None) -> str:
    """Learn from past races, asked of the race engineer running on this PC (it reads the game's
    results files, read only, in the background, only with no game running). The words to show."""
    if port is None:
        return LEARN_NOT_RUNNING
    return learn_words((post or api_post)(port, "/api/stops/backfill", {"action": "start"}))


def learn_follow(port: int | None, say, *, post=None, get=None, sleep=time.sleep, going=None,
                 poll_s: float = LEARN_POLL_S, max_s: float = LEARN_FOLLOW_S) -> None:
    """Learn from past races from the press to the end of the pass, for a worker thread (never the
    window's own): the race engineer is asked to start (POST), and while it says a pass is under way
    it is asked how far that has got every `poll_s` seconds (GET). `say(words)` gets the words of the
    first answer and then each change, so the window's line is right at once, is corrected as the
    count arrives and ends on what was learnt. It stops when the pass does, when the race engineer
    no longer answers, when `going()` says no (another press, the window closing), or after `max_s`."""
    if port is None:
        say(LEARN_NOT_RUNNING)
        return
    answer = (post or api_post)(port, "/api/stops/backfill", {"action": "start"})
    said = learn_words(answer)
    say(said)
    waited = 0.0
    while isinstance(answer, dict) and answer.get("running") and waited < max_s:
        sleep(poll_s)
        waited += poll_s
        if going is not None and not going():
            return
        answer = (get or api_get)(port, "/api/stops/backfill")
        words = learn_words(answer)
        if words != said:
            said = words
            say(words)


def results_problem(text: str) -> str | None:
    """A results folder typed in the start window that is not there (empty is fine: found automatically)."""
    if text and text.strip() and results_xml.check_dir(text) is None:
        return "LMU results folder: that folder was not found (leave it empty to find it automatically)."
    return None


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
            "--tyre-sets", str(int(s["tyre_sets"])),
            # Always sent, so the race engineer never has to guess: Track guide only when it is chosen.
            "--mode", TRACK_GUIDE if s.get("mode") == TRACK_GUIDE else ENGINEER]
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
    """The race engineer to start: run.py from source; in the download RaceEngineer.exe itself with
    --server (started with no options it would open another start window)."""
    if PACKAGED:
        return [sys.executable, "--server", *arguments(s)]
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


def session_live(h: dict | None) -> bool:
    """Whether the running race engineer has a session on its screens, from /api/health's "live" (the
    app's own check). Not guessed from "waiting": that is still empty before its first round, which
    once hid the update buttons for a moment after every Start. An error with "live" still true (a
    round that failed mid-session) is still live: the app keeps its updates hidden then too."""
    return bool(h and h.get("live") is True)


def status_words(h: dict | None) -> str:
    """The status line for a running race engineer, from /api/health. While it reports Track Guide Mode
    (its "mode": run.py's word "track-guide", and "track_guide" is read as the same; a race engineer
    that says nothing of a mode is the race engineer as always) the line says so first."""
    if h is None:
        return "Starting..."
    if h.get("error"):
        words = f"Problem: {h['error']}"
    elif h.get("waiting"):
        words = str(h["waiting"])
    else:
        words = "Connected: reading the game"
    mode = h.get("mode")
    guide = isinstance(mode, str) and mode.replace("_", "-") == TRACK_GUIDE
    return f"{TRACK_GUIDE_STATUS}   {words}" if guide else words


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
        # Never a one-run marker of the updater's (a trial start, a held update); and it is told that
        # this window looks after updates (in the download its /setup then only checks and tells).
        env = updater.child_env(PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1", **{updater.WINDOW_ENV: "1"})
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


def main(first_lines=(), started=None) -> None:
    """The start window. `first_lines`: what the download's start-up check said (its console has
    gone), shown first. `started`: called once the window is built (the download marks a new
    version's trial start as up with it)."""
    import tkinter as tk
    from tkinter import ttk

    s = load()
    ks = load_keys()
    voice = saved_voice(SETTINGS)  # read at call time, so the tests can point SETTINGS elsewhere
    engine = Engine()
    # Updates: the same once-a-day check, game gate and choice as the race engineer itself; its line and
    # buttons go under the page buttons. From source a new version is only told about. Install and Go
    # back (a downloaded copy only) close this window once the updater's own program has started.
    upd_lines: queue.Queue[str] = queue.Queue()
    closing = threading.Event()
    upd = updater.Updater(UPDATE_HOME, __version__, frozen=PACKAGED, settings_path=SETTINGS,
                          say=window_words(upd_lines.put), argv=sys.argv[1:], exit_app=closing.set)
    # Answers from the running race engineer and the voice test, handed to the window's own thread.
    answers: queue.Queue = queue.Queue()
    piper = piper_ready()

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
    last_cmd: list[str] = []                     # the command the running race engineer was started with

    voice_seen, voice_out = dict(voice), {"n": 0}   # the saved voice as last read; how many choices are on their way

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
    # Le Mans Ultimate's results folder (results_xml.py): empty = found automatically; the words say how.
    r_dir = tk.StringVar(value=results_xml.saved_dir(SETTINGS) or "")
    rrow = ttk.Frame(g)
    rrow.columnconfigure(0, weight=1)
    r_entry = ttk.Entry(rrow, textvariable=r_dir)
    r_entry.grid(row=0, column=0, sticky="ew")
    r_words = ttk.Label(rrow, foreground="#666", font=("Segoe UI", 9))
    r_words.grid(row=1, column=0, sticky="w")
    row(g, 4, "LMU results folder", rrow)
    # The grey hint in the empty box when the folder was found (results_hint): a label laid over the
    # box, never the box's own text (r_dir), so Start and closing the window never save it as a folder.
    r_hint = ttk.Label(rrow, text=RESULTS_HINT, foreground="#888", cursor="xterm",
                       background=ttk.Style().lookup("TEntry", "fieldbackground") or "white")
    r_typing = {"on": False}                             # the box has the keyboard: the hint is out of the way
    r_for = {"dir": None}                                # the folder r_words was worked out for (None: none set)

    def show_hint(*_) -> None:
        if not r_typing["on"] and results_hint(r_dir.get(), r_words.cget("text"), r_for["dir"]):
            r_hint.place(in_=r_entry, x=5, rely=0.5, anchor="w")
        else:
            r_hint.place_forget()

    def r_focus(on: bool) -> None:
        r_typing["on"] = on
        if not on and (r_dir.get().strip() or None) != r_for["dir"]:
            show_results()                               # the box was changed: the words for what is in it now
        else:
            show_hint()
    r_entry.bind("<FocusIn>", lambda _e: r_focus(True))
    r_entry.bind("<FocusOut>", lambda _e: r_focus(False))
    r_hint.bind("<Button-1>", lambda _e: r_entry.focus_set())    # a click on the hint is a click in the box
    r_dir.trace_add("write", show_hint)

    def show_results() -> None:
        r_for["dir"] = r_dir.get().strip() or None
        r_words.config(text=results_words(r_for["dir"]))
        show_hint()
    show_results()
    # Learn from past races (pitbook.py): the running race engineer reads the results files already
    # on this PC into its stand book, in the background, only with no game running.
    lrow = ttk.Frame(g)
    lrow.columnconfigure(1, weight=1)
    l_words = ttk.Label(lrow, foreground="#666", font=("Segoe UI", 9), wraplength=330, justify="left")

    learn_run = {"n": 0}                                 # the press being followed: a later one takes over

    def learn() -> None:
        port = running_port()
        l_words.config(text="Asking the race engineer…" if port is not None else LEARN_NOT_RUNNING)
        if port is not None:
            # Asked, and then followed until the pass ends, off the window's thread (learn_follow):
            # each answer's words come back through `answers`, as the other answers do.
            learn_run["n"] += 1
            n = learn_run["n"]
            threading.Thread(target=lambda: learn_follow(
                port, lambda words: answers.put(("learn", words, None)),
                going=lambda: learn_run["n"] == n and not closing.is_set()), daemon=True).start()
    ttk.Button(lrow, text="Learn from past races", command=learn).grid(row=0, column=0, sticky="w")
    l_words.grid(row=0, column=1, sticky="w", padx=(8, 0))
    row(g, 5, "Pit times", lrow)

    vf = frame("Voice")
    tick(vf, 0, "Speak the calls", v["speak"])
    tick(vf, 1, "Gaps to the cars ahead and behind, once a lap", v["gap_calls"])
    tick(vf, 2, "New best sectors", v["sector_calls"])
    tick(vf, 3, "Read the plans out when ready, and ask which one", v["plan_calls"])
    tick(vf, 4, "Faster cars behind (5, 3, 1 seconds), slower classes ahead and blue flags", v["traffic_calls"])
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
    # Test voice, on the speed row (no taller window): the running race engineer says it, else this window.
    test_btn = ttk.Button(sp, text="Test voice")
    test_btn.pack(side="left", padx=(8, 0))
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
    remove_btn = ttk.Button(kr, text="Remove key")
    remove_btn.pack(side="left", padx=(6, 0))
    # Whether a key is loaded (never the key): green "✓ Key loaded", grey "No key", red when failing.
    key_label = ttk.Label(kr, text="", font=("Segoe UI", 10, "bold"))
    key_label.pack(side="left", padx=(10, 0))
    loaded = {"key": key_loaded()}

    def show_key_tick(h: dict | None) -> None:
        words, state = key_tick_words(h, loaded["key"])
        key_label.config(text=words, foreground=KEY_TICK_COLOURS[state])
    show_key_tick(None)
    # API Costs, right under the key: the last session and the total so far (apicost.py). Only here: never
    # on Main, the Pit screen or any page the app serves, and never spoken.
    # One line, so the window is no taller than before (a long one wraps rather than widening the column).
    ac = ttk.Frame(cf)
    ac.grid(row=3, column=0, columnspan=2, sticky="w", pady=(2, 0))
    ttk.Label(ac, text=API_COSTS_LABEL, font=("Segoe UI", 10, "bold")).pack(side="left", anchor="n")
    cost_words = ttk.Label(ac, text="", font=("Segoe UI", 10), wraplength=API_COSTS_WRAP)
    cost_words.pack(side="left", anchor="n", padx=(8, 0))
    costs_seen = {"stamp": False}

    def show_costs() -> None:
        """Read the record again only when it has changed (a stat every poll; the file is small)."""
        stamp = api_costs_stamp()
        if stamp == costs_seen["stamp"]:
            return
        costs_seen["stamp"] = stamp
        cost_words.config(text=api_costs_words())
    show_costs()
    ttk.Checkbutton(left, text="Start the race engineer when this window opens",
                    variable=v["autostart"]).pack(anchor="w")

    # right: the mode, status, buttons, pages, output
    # The mode (RUN_MODES), first in this column: used at the next Start or Restart, as the other
    # settings are. Its warning has a label of its own (never the note: Start clears that one and
    # "Settings changed" fills it), and its line is always kept, empty for Race engineer, so nothing
    # moves and the window is no taller when it shows. Both rows are paid for by a shorter output box
    # (7 lines, not 10) and 2 px less under the note: the column is exactly as tall as it was.
    mode_row = ttk.Frame(right)
    mode_row.pack(anchor="w")
    ttk.Label(mode_row, text=MODE_LABEL, font=("Segoe UI", 11, "bold")).pack(side="left", padx=(0, 10))
    for code, words in RUN_MODES.items():
        ttk.Radiobutton(mode_row, text=words, value=code, variable=v["mode"]).pack(side="left", padx=(0, 12))
    mode_warn = ttk.Label(right, text="", foreground=MODE_WARNING_COLOUR, font=("Segoe UI", 10, "bold"))
    mode_warn.pack(anchor="w")

    def show_mode_warning(*_) -> None:
        """The warning's words while Track guide is chosen, none otherwise. Never saves anything."""
        mode_warn.config(text=TRACK_GUIDE_WARNING if v["mode"].get() == TRACK_GUIDE else "")
    v["mode"].trace_add("write", show_mode_warning)
    show_mode_warning()
    status = ttk.Label(right, text="Stopped", style="Status.TLabel")
    status.pack(anchor="w")
    note = ttk.Label(right, text="", foreground="#b35c00")
    note.pack(anchor="w", pady=(2, 4))               # (2 px less under it than before: the mode rows above)
    buttons = ttk.Frame(right)
    buttons.pack(anchor="w", pady=(0, 8))
    start_btn = ttk.Button(buttons, text="Start", style="Big.TButton")
    start_btn.pack(side="left")
    restart_btn = ttk.Button(buttons, text="Restart", style="Big.TButton")
    restart_btn.pack(side="left", padx=8)
    # The Race Day Brief, in the same row (no taller window): on whether the race engineer runs or not.
    brief_btn = ttk.Button(buttons, text=BRIEF_BUTTON, style="Big.TButton")
    brief_btn.pack(side="left")
    brief = {"top": None}

    def open_brief() -> None:
        """Open the Race Day Brief, or bring it to the front when it is open already."""
        top = brief["top"]
        try:
            if top is not None and top.winfo_exists():
                top.deiconify()
                top.lift()
                top.focus_force()
                return
        except tk.TclError:
            pass
        from . import briefwindow
        # Ask Bernie to check these plans: the "Ask Claude to pick between the plans" tick as it is when
        # the dialog is opened (brief_link: off, no link and no API call).
        claude_on = bool(v["claude"].get())
        brief["top"] = briefwindow.open_dialog(root, folder=LOGS, tyre_sets=lambda: v["tyre_sets"].get(),
                                               claude=(lambda: brief_link(True)) if claude_on else None)
    brief_btn.config(command=open_brief)
    pages = ttk.Frame(right)
    pages.pack(anchor="w", pady=(0, 8))
    page_btns = []
    for text, path in PAGE_BUTTONS:
        b = ttk.Button(pages, text=text,
                       command=lambda p=path: webbrowser.open(f"http://localhost:{int(started_with.get('port', 8765))}{p}"))
        b.pack(side="left", padx=(0, 6))
        page_btns.append(b)
    # Updates: the choice, then only the buttons that can be used now (update_view), then its line.
    uf = ttk.Frame(right)
    uf.pack(anchor="w", pady=(0, 4))
    ttk.Label(uf, text="Updates").pack(side="left")
    modes = update_modes(upd.kind)
    upd_mode = tk.StringVar(value=modes.get(upd.mode(), modes["tell"]))
    ttk.Combobox(uf, textvariable=upd_mode, values=list(modes.values()), state="readonly",
                 width=26).pack(side="left", padx=(6, 8))

    def mode_code() -> str:
        return next((code for code, label in modes.items() if label == upd_mode.get()), "tell")
    upd_mode.trace_add("write", lambda *_: upd.set_mode(mode_code()))
    upd_btns = {key: ttk.Button(uf, text=words) for key, words in UPDATE_BUTTONS}
    whats_new = ttk.Button(uf, text="What's new")                # shown once a new version is out
    tell_btn = ttk.Button(uf, text="Tell us")                    # a version that did not start: a pre-filled issue
    ok_btn = ttk.Button(uf, text="OK")                           # closes a one-time card
    upd_text = ttk.Label(right, text="", foreground="#1f5f99", wraplength=640, justify="left")
    upd_text.pack(anchor="w", pady=(0, 6))
    upd_view: dict = {"view": update_view(None), "shown": None, "said_at": 0.0, "status": None}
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
    # Two rows, paid for by a shorter output box (it still grows with the window): with the keys box's
    # Ask Bernie row too, the window is no taller than before (about 1,165 px at 100%).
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
    # 7 lines (10 before the mode rows at the top of this column, which took the other three's room).
    out = tk.Text(right, height=7, wrap="word", font=("Consolas", 10), state="disabled", background="#f7f7f7")
    out.pack(fill="both", expand=True)

    def show(line: str) -> None:
        out.config(state="normal")
        out.insert("end", line + "\n")
        lines = int(out.index("end-1c").split(".")[0])
        if lines > 2000:
            out.delete("1.0", f"{lines - 2000}.0")
        out.see("end")
        out.config(state="disabled")

    def follow_voice() -> None:
        """A voice picked on the Setup page is this window's choice too: shown here, and never put back
        to the old one by a Start, a Restart or closing the window. Not while a choice made here is on
        its way to the race engineer: that one is the newest."""
        if timers.get("voice") or voice_out["n"]:
            return
        for key, val in voice_news(saved_voice(SETTINGS), voice_seen).items():
            voice_seen[key] = val
            if started_with:
                started_with["voice"] = {**started_with.get("voice", {}), key: val}
            if key == "engine":
                v_engine.set(ENGINES[val])
            elif key == "speaker":
                v_speaker.set(f"{val} {SPEAKERS.get(val, '')}".strip())
            else:
                v_speed.set(val)
                speed_label.config(text=f"{val:.2f}")

    def save_all() -> list[str]:
        follow_voice()
        cur = current()
        problems = check(cur) + keys.problems(chosen_keys()["bind"])
        bad = results_problem(r_dir.get())
        if bad:
            problems.append(bad)
        if not problems:
            save(cur)
            save_voice(SETTINGS, **chosen_voice())
            voice_seen.update(chosen_voice())
            save_keys(chosen_keys())
            if (r_dir.get().strip() or None) != results_xml.saved_dir(SETTINGS):
                results_xml.save_dir(SETTINGS, r_dir.get().strip() or None)
            show_results()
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
        last_cmd[:] = cmd
        started_with.clear()
        started_with.update(cur, voice=chosen_voice(), keys=chosen_keys())
        note.config(text="")
        refresh()

    def start_again(cmd: list[str], was: dict) -> None:
        """The race engineer back as it was (the same command and settings), after an Install or Go back
        the Updater refused once it had been stopped."""
        engine.start(cmd)
        last_cmd[:] = cmd
        started_with.clear()
        started_with.update(was)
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

    def running_port() -> int | None:
        return int(started_with["port"]) if engine.running and started_with else None

    # -- the voice: live in a running race engineer, and Test voice --------------------------------
    def guide_running() -> bool:
        """The race engineer was started in Track Guide Mode (its mode never changes while it runs)."""
        return started_with.get("mode") == TRACK_GUIDE

    def voice_now() -> dict:
        # In Track Guide Mode the faster-cars tick is never sent live: those calls are off there for
        # the whole run, and the post would switch them back on. It is used at the next Start instead.
        now = chosen_voice()
        if not guide_running():
            now["traffic"] = bool(v["traffic_calls"].get())
        return now

    def voice_sent() -> dict:
        return {**started_with.get("voice", {}), "traffic": bool(started_with.get("traffic_calls"))}

    def send_voice(then_test: bool = False) -> None:
        """A new voice, speaker or speed, or the faster-cars tick, to the running race engineer now (as
        /setup does); with then_test, Test voice after it. Off the window's thread."""
        port, now = running_port(), voice_now()
        if port is None:
            return
        body = live_voice_body(now, voice_sent(), piper=piper)
        voice_out["n"] += 1

        def work():
            tested_words = "The race engineer did not answer the voice test."
            try:
                answer = None
                try:
                    answer = api_post(port, "/api/voice", body) if body else {"ok": True}
                finally:
                    answers.put(("voice", {**now, "sent": body}, answer))
                if then_test:
                    tested = api_post(port, "/api/voice", {"test": True})
                    if isinstance(tested, dict) and tested.get("ok"):
                        tested_words = "" if tested.get("available", True) else \
                            "The voice chosen is not here. The Setup page says why."
            except Exception as exc:                    # noqa: BLE001 - Test voice must always come back
                tested_words = f"Test voice failed: {type(exc).__name__}"
            finally:
                if then_test:
                    answers.put(("tested", tested_words, None))
        threading.Thread(target=work, daemon=True).start()

    def voice_changed(*_) -> None:
        if timers.get("voice"):
            root.after_cancel(timers.pop("voice"))
        if running_port() is not None:                  # the speed slider moves in steps: once it rests
            timers["voice"] = root.after(500, lambda: (timers.pop("voice", None), send_voice()))
    for var in (v_engine, v_speaker, v_speed, v["traffic_calls"]):
        var.trace_add("write", voice_changed)

    def tell(words: str) -> None:
        """A short answer in the note at the top, gone after 8 seconds unless something else replaced it."""
        note.config(text=words)
        if timers.get("note"):
            root.after_cancel(timers.pop("note"))
        timers["note"] = root.after(8000, lambda: (timers.pop("note", None),
                                                   note.cget("text") == words and note.config(text="")))

    def test_voice() -> None:
        test_btn.config(text="Testing...")
        test_btn.state(["disabled"])
        if running_port() is not None:                  # the running race engineer says it, in its voice
            if timers.get("voice"):
                root.after_cancel(timers.pop("voice"))
            send_voice(then_test=True)
            return
        choice = chosen_voice()

        def work():
            try:
                words = say_test(choice)
            except Exception as exc:                    # noqa: BLE001 - say_test never should; the button comes back
                words = f"Test voice failed: {type(exc).__name__}"
            answers.put(("tested", words, None))
        threading.Thread(target=work, daemon=True).start()

    def remove_saved_key() -> None:
        from tkinter import messagebox
        if not messagebox.askyesno("Remove the Claude key", "Remove the saved Claude key from this PC?",
                                   parent=root):
            return
        port = running_port()
        threading.Thread(target=lambda: answers.put(("removed", remove_key(port), None)), daemon=True).start()

    # -- updates: the row's buttons -----------------------------------------------------------------
    def say_update(words: str) -> None:
        if words:
            upd_text.config(text=here_words(words))
            upd_view["said_at"] = time.monotonic()

    def update_press(action: str) -> None:
        from tkinter import messagebox
        view = upd_view["view"]
        was = None
        if action in ("install", "go_back"):
            # Asked again now, not from the last poll: never stop the race engineer for nothing (a game
            # running, nothing ready any more, the updater busy).
            try:
                st = upd.status() or {}
            except Exception:                            # noqa: BLE001 - the window carries on
                st = {}
            if st.get("game"):
                say_update(updater.CLOSE_GAME)
                return
            if not (st.get("can") or {}).get(action):
                say_update(str(st.get("line") or "") or "Nothing to do now.")
                poll_update(now=True)
                return
            target = st.get("ready") if action == "install" else st.get("previous")
            what = f"Install {target} now?" if action == "install" else f"Go back to {target}?"
            if not messagebox.askokcancel("Updates", what + " The race engineer stops and this window closes; "
                                          "the updater then opens this window again by itself.", parent=root):
                return
            if engine.running:
                was = (list(last_cmd), dict(started_with))
                stop()
        ok, words = update_do(upd, action, card=view.get("card"), mode=mode_code())
        if not ok and was is not None and was[0]:        # refused after all: the race engineer back as it was
            start_again(*was)
        port = running_port()
        relay = update_relay(action, upd_view.get("status")) if ok else None
        if relay and port is not None:                   # its own Updater agrees (/setup)
            threading.Thread(target=lambda: api_post(port, "/api/update", relay), daemon=True).start()
        say_update(words)
        poll_update(now=True)

    for key, b in upd_btns.items():
        b.config(command=lambda k=key: update_press(k))
    ok_btn.config(command=lambda: update_press("ok"))

    def open_link(key: str) -> None:
        url = upd_view["view"].get(key)
        if url:
            webbrowser.open(url)
    whats_new.config(command=lambda: open_link("notes_url"))
    tell_btn.config(command=lambda: open_link("tell_url"))

    def show_update(view: dict) -> None:
        """Pack the row's buttons for this view, in order, only when the set changes."""
        want = [upd_btns[k] for k in view["buttons"]] + ([whats_new] if view.get("notes_url") else []) \
            + ([tell_btn] if view.get("tell_url") else []) + ([ok_btn] if view.get("card") else [])
        upd_btns["go_back"].config(text=view["go_back"])
        if upd_view["shown"] != want:
            for b in [*upd_btns.values(), whats_new, tell_btn, ok_btn]:
                b.pack_forget()
            for b in want:
                b.pack(side="left", padx=(0, 6))
            upd_view["shown"] = want
        if time.monotonic() - upd_view["said_at"] > 8:     # a button's answer stays a few seconds
            upd_text.config(text=view["line"])

    upd_poll = {"at": None, "busy": False}

    def poll_update(now: bool = False) -> None:
        """Ask the Updater for its status on a worker thread (it looks for a running game), every
        UPDATE_POLL_S and straight after a press; the answer comes back through `answers`. Not at all
        while the race engineer reports a live session: the buttons go and its line says why."""
        live = bool(engine.running and session_live(last["health"]))
        if live != (upd_view["view"].get("line") == UPDATE_LIVE_LINE):
            now = True                                     # a session began or ended: the row follows at once
        if upd_poll["busy"] or (not now and upd_poll["at"] is not None
                                and time.monotonic() - upd_poll["at"] < UPDATE_POLL_S):
            return
        upd_poll["at"] = time.monotonic()
        if live:
            upd_view["status"] = None
            upd_view["view"] = {**update_view(None), "line": UPDATE_LIVE_LINE}
            show_update(upd_view["view"])
            return
        upd_poll["busy"] = True

        def work():
            try:
                st = upd.status()
            except Exception:                              # noqa: BLE001 - the window carries on
                st = None
            answers.put(("update", st, None))
        threading.Thread(target=work, daemon=True).start()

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
    remove_btn.config(command=remove_saved_key)
    test_btn.config(command=test_voice)

    last = {"health": None}
    timers: dict = {}

    def poll_health() -> None:
        if engine.running and started_with:
            port = started_with["port"]
            threading.Thread(target=lambda: last.__setitem__("health", health(port)), daemon=True).start()
        else:
            last["health"] = None
            loaded["key"] = key_loaded()          # a key added with "Set up Claude link.bat" shows at once
        show_costs()                              # API Costs: a call just counted shows within 2 s
        poll_update()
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
            upd_text.config(text=line)                   # the updater's own line ("X is out ...")
            upd_view["said_at"] = time.monotonic()
        while True:
            try:
                kind, what, answer = answers.get_nowait()
            except queue.Empty:
                break
            if kind == "voice":                          # sent live: no Restart needed for it
                voice_out["n"] = max(0, voice_out["n"] - 1)
                if isinstance(answer, dict) and answer.get("ok"):   # the race engineer has saved it
                    voice_seen.update({k: x for k, x in what["sent"].items() if k in ("engine", "speaker", "speed")})
                if isinstance(answer, dict) and answer.get("ok") and started_with:
                    started_with["voice"] = {k: what[k] for k in ("engine", "speaker", "speed")}
                    if "traffic" in what:                # (not sent in Track Guide Mode: voice_now)
                        started_with["traffic_calls"] = what["traffic"]
                    if note.cget("text").startswith(VOICE_REFUSED):
                        note.config(text="")
                elif answer is not None and started_with:
                    # Kept (not replaced by "Settings changed") until the voice is taken or it restarts.
                    note.config(text=f"{VOICE_REFUSED}: {answer.get('error') or 'no answer'}. "
                                     "It is used at Restart.")
            elif kind == "update":                       # the Updater's status, from poll_update's thread
                upd_poll["busy"] = False
                upd_view["status"] = what
                upd_view["view"] = update_view(what, upd.source.notes_url)
                show_update(upd_view["view"])
            elif kind == "tested":
                test_btn.config(text="Test voice")
                test_btn.state(["!disabled"])
                if what and what != "Voice tested.":
                    tell(what)
            elif kind == "removed":
                loaded["key"] = key_loaded()
                tell(what)
            elif kind == "learn":                        # Learn from past races: what the race engineer said
                l_words.config(text=what)
        if closing.is_set():                             # Install or Go back: the updater's program has it now
            on_close()
            return
        if time.monotonic() - upd_view.get("voice_at", -9.0) > 1.5:
            upd_view["voice_at"] = time.monotonic()
            follow_voice()
        running = engine.running
        start_btn.config(text="Stop" if running else "Start")
        restart_btn.state(["!disabled"] if running else ["disabled"])
        for b in page_btns:                          # (the Race Day Brief is never off)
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
            if changed and not note.cget("text").startswith(("Something", VOICE_REFUSED)):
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
        top = brief["top"]
        if top is not None and getattr(top, "race_day_brief", None) is not None:
            top.race_day_brief.close()           # its own timer and workers end with it
        engine.stop()
        upd.stop()
        for t in timers.values():
            root.after_cancel(t)
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    show(f"Race engineer {__version__}. Choose the settings, then press Start. Closing this window stops it.")
    for line in first_lines:
        show(here_words(line))
    if started is not None:
        try:
            started()
        except Exception:                        # noqa: BLE001 - the window opens all the same
            pass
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
