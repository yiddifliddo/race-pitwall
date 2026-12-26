"""Web server for the second screen. Standard library only, so the rig needs nothing but Python."""
from __future__ import annotations

import collections
import ipaddress
import json
import math
import os
import re
import socket
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import (__version__, apicost, auto_source, bernie, datarun, debuglog, ducking, hazards, history,
               iracing_source, keys, lmu_source, netinfo, pitbook, raceday, raceplan, results_xml, savedplans,
               schedule, streamdeck, trackcorners, trackguide, voice, yellows)
from .engineer import Engineer
from .engineer import _slug as track_slug
from .model import SourceNotReady, session_kind
from .pitcalls import Call, PitCalls, brief_short_words, car_moment, gaps_figures, gaps_now_words, out_place_words
from .pitcalls import SHORT_KINDS, closed_words
from .limiter import OFF_WORDS as LIMITER_OFF_WORDS, ON_WORDS as LIMITER_ON_WORDS
from .radio import SAFETY_TAGS, Radio
from .radiolog import RadioLog
from .pitcalls import plans_words as pitcalls_plans_words
from .strategist import Strategist
from .team import Rules
from .traffic import Traffic, save_traffic
from .updater import CLOSE_GAME, EXIT_PORT_BUSY, game_running
from .voice import INFO, Speaker
from .voice import STALE_S as VOICE_STALE_S
from .weather import compound_category

WEB = Path(__file__).parent / "web"
# (The Race plan page, /plan, is gone: plans are made in the start window's Race Day Brief and
# picked on Main with Execute Race Plan.)
PAGES = {"/": "index.html", "/index.html": "index.html", "/review": "review.html", "/pit": "pit.html",
         "/stops": "stops.html", "/setup": "setup.html"}
# The touch tabs at the top of every page: their look and their script, the same file for all four pages.
STATIC = {"/tabs.css": ("tabs.css", "text/css; charset=utf-8"),
          "/tabs.js": ("tabs.js", "text/javascript; charset=utf-8")}
# Sent with every answer, pages, files, API and refusals alike: never guess another type than the one
# sent (nosniff), and never be shown inside another site's frame (so no other page can lay its own
# buttons over the plan buttons, or later the team link's Approve card).
SAFETY_HEADERS = (("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"),
                  ("Content-Security-Policy", "frame-ancestors 'none'"))
# The race engineer's icon for the pages' tab (tools/make_app_icon.py draws it).
ICONS = {"/favicon.ico": ("favicon.ico", "image/x-icon"), "/favicon.png": ("favicon.png", "image/png"),
         # The ASK BERNIE buttons' icon: a copy of streamdeck/png/bernie.png (tools/make_streamdeck_icons.py).
         "/bernie.png": ("bernie.png", "image/png")}
# The chequered flag the Main and Pit screens play once when the player finishes a race
# (state["chequered"], engineer.py), and its still for the video's poster. GET and HEAD only,
# with byte ranges (send_media): Chrome and Edge ask for a video in pieces to play it reliably.
MEDIA = {"/chequered-flag.mp4": ("chequered-flag.mp4", "video/mp4"),
         "/chequered-flag.jpg": ("chequered-flag.jpg", "image/jpeg")}
BERNIE_BODY_MAX = 200           # POST /api/bernie: {"action": "ask"} or {"on": false}
CLAUDE_BODY_MAX = 4096          # POST /api/claude: a key is at most 300 characters
RESULTS_BODY_MAX = 1024         # POST /api/results-folder: {"folder": "D:\\..."} or {"folder": null}
BACKFILL_BODY_MAX = 256         # POST /api/stops/backfill: {"action": "start"}
BACKFILL_PAUSE_S = 0.05         # Learn from past races rests this long after each file (never the whole disk at once)
UPDATE_BODY_MAX = 1024          # POST /api/update: {"action": ...} and one short value
# The race plan's addresses and the practice data run. The largest body that can be sent was
# measured: a plan with 60 stops, every figure and three names of 80 letters is about 3 KB, a
# spreads question with every figure typed about 2.3 KB.
PLAN_BODY_MAX = 4096            # POST /api/plan: {"use": id}, {"plan": {...}} or {"clear": true}
SPREADS_BODY_MAX = 4096         # POST /api/plan/spreads: the race, the car and what was typed
DATARUN_BODY_MAX = 100          # POST /api/datarun: {"on": true} or {"on": true, "minutes": 90}
# The way out (App.close, App.console_close) waits at most this long for the update loop's pass under
# way, before a data run is ended and written: well inside the few seconds Windows gives a console
# window that is being closed.
CLOSE_WAIT_S = 2.0
PLAN_QUERY_MAX = 4096           # GET /api/plan/figures: the text after the "?"
PLAN_DRAIN_MAX = 65536          # a body refused for its size is still read up to this, so the refusal arrives
PLAN_METHODS = {"/api/plan": "GET, POST", "/api/plan/figures": "GET", "/api/plan/spreads": "POST",
                "/api/datarun": "POST", "/api/plans": "GET"}
PLAN_ID = re.compile(r"^[0-9a-f]{12}$")     # a saved plan's id (savedplans.new_id)
NO_LOGS_PLANS = "Logs are off: there are no saved plans."
# Main's Execute Race Plan button is shown only when there is a plan to pick: state["saved_plans"] is
# how many plans GET /api/plans would list now (App.saved_plans_count). The saved plans file is looked
# at for that at most this often (its time and size only), and read again only when they have changed.
PLANS_LOOK_S = 1.0
PLAN_GONE = "That saved plan is not there any more: pick another."
PLAN_QUERY_FIELDS = ("game", "track", "car", "cls", "kind")
SPREADS_FIELDS = frozenset(PLAN_QUERY_FIELDS + ("race", "typed", "tyre_sets", "formation_laps"))
# What raceplan.clean keeps of a plan: nothing else may be in one that is sent.
PLAN_KEYS = frozenset(("v", "saved", "game", "track", "car", "cls", "race", "shape", "name", "stop_laps",
                       "new_tyres", "start", "fig", "title", "plan_id", "kind", "tyre_name"))
PLAN_MORE = ("title", "plan_id", "kind", "tyre_name")    # (a saved plan's: each kept as sent, or refused)
PLAN_RACE_KEYS = ("laps", "minutes", "tyre_sets", "formation_laps")
PLAN_START_KEYS = ("energy_pct", "energy_laps", "fuel_ratio", "fuel_l", "fuel_laps")
PLAN_NUMBER_MAX = 1e9           # a number in a request larger than this is not a figure of a race
MINUTES_MAX = 6000              # a race is at most this long (raceplan's own range)
TYRE_SETS_MAX = 99
# The pit figures the game itself gives (the source's extra["pit_times"]), by raceplan's names.
PLAN_PIT_FIGURES = ("pit_lane_loss_s", "stationary_s", "refuel_l_per_s", "energy_pct_per_s", "tyre_change_s")
# Where the Engineer's pit lane loss came from (state["pit_times"]["pit_lane_loss_source"]), in the
# words of raceplan.figures: the player's own stops are measured, what other cars' stops and the
# results files say is history. ("game" comes with the game's pit figures; "assumed" is no figure.)
PLAN_LANE_WORDS = {"measured": "measured", "measured once": "measured", "learnt": "history", "seen": "history"}
# The wetness earlier sessions' laps are looked up in (history.seed), for each kind of tyre.
PLAN_BANDS = {"dry": "dry", "inter": "damp", "wet": "wet"}
PLAN_SEED_KEEP_S = 20.0         # ... and how long an answer is kept before the lap logs are read again
PLAN_SEED_KEEP = 32             # ... for at most this many tracks, classes and kinds of tyre
DATARUN_WAIT_S = 1.0            # POST /api/datarun waits this long at most for the loop to take the change up
DATARUN_NO_SESSION = "No session yet: join a practice session in the game, then start the data run."
DATARUN_NOT_HERE = "A data run is for a practice session: it cannot be started in a race or qualifying."
NO_LOGS_PLAN = "Logs are off: the race plan cannot be kept."
NOT_HERE = "Add the key on the PC running the app"
UPDATE_NOT_HERE = "Install on the race PC: updates are only changed on the PC running the race engineer."
# POST /api/update: each action and the Updater method behind it (with the body field it takes, if any).
UPDATE_ACTIONS = {"check": ("check_now", None), "download": ("download", None), "install": ("install_now", None),
                  "skip": ("skip", "version"), "mode": ("set_mode", "mode"), "card": ("card", "choice"),
                  "dismiss": ("dismiss", "card"), "go_back": ("go_back", None)}
# /api/health "update": the short form, for the start window and scripts.
UPDATE_HEALTH = ("version", "kind", "mode", "state", "line", "latest", "ready", "notes_url")
RESULTS_AFTER_S = 60.0          # the flag this long ago: the race goes on the results files' pending list
ERRORS_FILE = "errors.log"      # in the log folder: the details of each error the poll loop caught
ERRORS_MAX_BYTES = 200_000      # ... kept small: past this the older half is dropped
GAPS_FRESH_S = 1.0              # the gaps key says nothing from an update with the car older than this
# The keys whose answer is worked out at the press from the latest update (as the gaps key):
# the pace, the sector times, the consistency and the track limits (radio.Radio.lap_report), and
# their voice tags.
LAP_KEYS = {"pace": "pace_key", "sectors": "sectors_key", "consistency": "consistency_key",
            "limits": "limits_key"}
# What the app does for the whole run (run.py --mode, App's `mode`; /api/health "mode"): the race
# engineer as always, or Track Guide Mode (trackguide.py), where Bernie says a short tip before each
# corner and nothing else. In Track Guide Mode one gate in App._say lets through only the guide's own
# lines (src GUIDE_SRC), the pit limiter's two calls, a puncture, a lost wheel or bodywork and a
# failed tyre in their short words (pitcalls.Call.short: the warning and "Box this lap."), and the
# voice key and the voice test (even_if_off). Every other line is not said: it never reaches the voice
# (so not its "Last call:" either) and the radio log has it as dropped, why GUIDE_BLOCKED.
MODE_ENGINEER, MODE_TRACK_GUIDE = "engineer", "track-guide"
GUIDE_SRC = "guide"
GUIDE_BLOCKED = "track guide mode"
GUIDE_LIMITER = "limiter"                 # pitcalls.Call.kind of "Limiter." and "Limiter off."
# The plain reasons the pages and scripts get for what Track Guide Mode does not do (409).
GUIDE_NO_DATARUN = "Track Guide Mode is on: no practice data run. Pick Race engineer in the start window for one."
GUIDE_NO_PLAN = "Track Guide Mode is on: no race plan. Pick Race engineer in the start window to use one."
GUIDE_NO_BERNIE = "Track Guide Mode is on: Ask Bernie is off."
# The guide's lines made ahead for the Piper voice (Speaker.precache), with the limiter's two: at most
# this many for a layout, the ones heard first (TrackGuide.lines_to_premake), so one layout always fits
# in what the voice helper keeps (voice_helper.CACHE_MAX, never emptied while it runs). A second long
# layout, another class or another voice speed in the same run can fill it: a line past it is made as
# it is said, and dropped if that makes it late. Looked at again every GUIDE_PREMAKE_S.
GUIDE_PREMAKE_MAX = 96
GUIDE_PREMAKE_S = 2.0


def guide_mode(app) -> bool:
    """The app was started in Track Guide Mode (read with getattr: the tests' stand-in Apps have no mode)."""
    return getattr(app, "mode", MODE_ENGINEER) == MODE_TRACK_GUIDE


def guide_pass(words, src: str, even_if_off: bool = False) -> tuple[bool, str | None]:
    """Track Guide Mode's gate for one line on its way to the voice (App._say): (it may be said, the
    words to say in place of its own or None). Through: the guide's own lines, the voice key and the
    voice test (`even_if_off`), the pit limiter's calls, and a puncture, a lost wheel or bodywork and
    a failed tyre, said as the call's short words when it has them (a call iRacing's closed pits
    worded again has none and is said as it is). Everything else is not said."""
    if src == GUIDE_SRC or even_if_off:
        return True, None
    if src != "pit":
        return False, None
    kind = getattr(words, "kind", None)
    if kind == GUIDE_LIMITER or (kind is None and str(words) in (LIMITER_ON_WORDS, LIMITER_OFF_WORDS)):
        return True, None
    if kind in SHORT_KINDS:
        short = getattr(words, "short", None)
        return True, short if isinstance(short, str) and short.strip() and short != str(words) else None
    return False, None


def guide_waiting() -> dict:
    """state["track_guide"] while there is no session (the app waits for a game): the track guide's
    screen stays up, with nothing on it yet."""
    return {"on": True, "status": "waiting", "reason": None,
            "warmup": {"crossings": 0, "label": trackguide.warmup_label(0)},
            "layout": None, "next": None, "last": None, "corners": 0}


def is_loopback(address) -> bool:
    """True for this PC's own addresses (127.0.0.1, ::1, and ::ffff:127.0.0.1 from a dual-stack socket)."""
    try:
        ip = ipaddress.ip_address(str(address).split("%")[0])
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_loopback


RADIO_CALLS = ("lap", "tyre", "temp", "out", "pace", "close", "limits")


def allowed_origins(port: int) -> set[str]:
    return {f"http://localhost:{port}", f"http://127.0.0.1:{port}", f"http://[::1]:{port}"}


# -- Which names the app answers to (DNS rebinding) and which pages may change it (cross-site posts) --------
# A web page on another site cannot read this app's answers, but if its own domain name is made to point
# at this PC (DNS rebinding), the browser thinks the app is part of that site. Every request therefore has
# to name the app by an address or a name an outside web site cannot control: an IP address (rebinding
# needs a domain name), localhost, this PC's own name, or a name given with --allow-host.
PC_NAME_SUFFIXES = ("", ".local", ".lan", ".home", ".localdomain")
SELECT_BODY_MAX = 200           # POST /api/select: {"id": "U", "target": 12, "box_lap": 30}
VOICE_BODY_MAX = 200            # POST /api/voice: {"engine": "piper", "speaker": "p254", "speed": 0.85, ...}
SELECT_FIELDS = {"id", "target", "box_lap"}
HOST_LABEL = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")   # one part of a host name (--allow-host)
_own_names: frozenset[str] | None = None
_own_names_lock = threading.Lock()


def clean_name(name: str) -> str:
    """A host name as compared here: lower case, with no dot at the end."""
    return str(name).strip().lower().rstrip(".")


def own_names() -> frozenset[str]:
    """This PC's own name (socket.gethostname()), alone and with .local, .lan, .home, .localdomain and the
    DNS suffix socket.getfqdn() gives. Worked out once (getfqdn can take a moment), and only when a
    request names something other than an address or localhost."""
    global _own_names
    with _own_names_lock:
        if _own_names is None:
            names = set()
            try:
                base = clean_name(socket.gethostname())
            except OSError:
                base = ""
            if base:
                names.update(base + s for s in PC_NAME_SUFFIXES)
                try:
                    fqdn = clean_name(socket.getfqdn())
                except OSError:
                    fqdn = ""
                if fqdn.startswith(base + ".") and len(fqdn) > len(base) + 1:
                    names.add(fqdn)           # the PC's name with its network's DNS suffix
            _own_names = frozenset(names)
        return _own_names


def split_host(value: str) -> tuple[str | None, int | None]:
    """A Host header ("127.0.0.1:8765", "[::1]:8765", "race-pc") as (name, port). The name is cleaned
    (clean_name), IPv6 without its brackets; the port is None when not given. (None, None) when it
    cannot be read."""
    v = str(value).strip()
    if v.startswith("["):
        end = v.find("]")
        if end < 0:
            return None, None
        name, rest = v[1:end], v[end + 1:]
        if rest and not rest.startswith(":"):
            return None, None
        port = rest[1:] if rest else None
    elif v.count(":") > 1:                   # an IPv6 address with no brackets: no port
        name, port = v, None
    else:
        name, sep, port = v.partition(":")
        port = port if sep else None
    if port is not None:
        if not port.isdigit() or not 0 < int(port) < 65536:
            return None, None
        port = int(port)
    name = clean_name(name)
    return (name or None), (port if name else None)


def is_ip_literal(name: str) -> bool:
    """True only for a real IP address. Nothing is cut off before parsing, so 1.2.3.4%evil.com is not one.
    An IPv6 scope is allowed only as a plain interface number or name (fe80::1%12, fe80::1%eth0)."""
    try:
        ip = ipaddress.ip_address(str(name))
    except ValueError:
        return False
    scope = getattr(ip, "scope_id", None)
    return scope is None or (scope.isascii() and scope.isalnum())


def _loopback_name(name: str) -> bool:
    return name == "localhost" or (is_ip_literal(name) and is_loopback(name))


def name_allowed(name: str | None, extra=()) -> bool:
    """A name the app answers to: localhost, any IP address (v4 or v6), this PC's own name (own_names),
    or one given with --allow-host (`extra`, cleaned names)."""
    if not name:
        return False
    name = clean_name(name)
    if name == "localhost" or is_ip_literal(name) or name in extra:
        return True
    return name in own_names()


def host_refusal(headers, extra=(), port: int = 8765) -> str | None:
    """None when the request's Host header names the app by an allowed name (name_allowed), else the
    plain words for the refusal. No Host header at all (an old HTTP/1.0 tool) is let through: a
    browser always sends one, so a rebinding page cannot leave it out."""
    hosts = headers.get_all("Host") if hasattr(headers, "get_all") else (
        [headers["Host"]] if headers.get("Host") is not None else None)
    if not hosts:
        return None
    name, _port = split_host(hosts[0]) if len(hosts) == 1 else (None, None)
    if name_allowed(name, extra):
        return None
    shown = "".join(ch for ch in str(hosts[0])[:80] if ch.isprintable())
    return (f'The race engineer does not answer to the name "{shown}".\n'
            f"Open it by its address instead: http://localhost:{port} on this PC, or the address the start "
            f"window shows (such as http://192.168.1.50:{port}) from a tablet or another PC.\n"
            "To use another name for this PC, start the race engineer with --allow-host NAME.\n")


def origin_allowed(headers, extra=()) -> bool:
    """A post that changes something: with no Origin header (a script, curl, a Stream Deck plug-in) it
    is let through; with one, it must be one of this app's own pages: http(s) on an allowed name, the
    same name and port the request was sent to (localhost, 127.0.0.1 and ::1 count as one name)."""
    origin = headers.get("Origin")
    if origin is None:
        return True
    try:
        u = urlparse(origin.strip())
        oport = u.port
    except ValueError:
        return False
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password:
        return False
    oname = clean_name(u.hostname)
    oport = oport or (443 if u.scheme == "https" else 80)
    if not name_allowed(oname, extra):
        return False
    host = headers.get("Host")
    if host is None:
        return False                          # a browser always sends Host with Origin
    hname, hport = split_host(host)
    if hname is None:
        return False
    hport = hport or (443 if u.scheme == "https" else 80)
    if oport != hport:
        return False
    return oname == hname or (_loopback_name(oname) and _loopback_name(hname))


def read_json_body(headers, read_body, limit: int):
    """The body of a post as a JSON object, or None: no Content-Length, empty, over `limit` bytes, not
    JSON, or not an object. Never a default: a bad body is refused (400), it never does anything."""
    try:
        length = int(headers.get("Content-Length") or "")
    except ValueError:
        return None
    if not 0 < length <= limit:
        return None
    try:
        body = json.loads(read_body(length))
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


# The unit in any case ("bytes", "Bytes", "BYTES": HTTP says it is not case-sensitive), spaces or
# tabs allowed round "=" and "-"; plain 0-9 digits only.
_RANGE = re.compile(r"bytes[ \t]*=[ \t]*([0-9]{0,15})[ \t]*-[ \t]*([0-9]{0,15})", re.IGNORECASE)


def byte_range(header: str | None, size: int) -> tuple[int, int] | None | bool:
    """The part of a file of `size` bytes a Range header asks for, as (first, last), both counted
    from 0 and both included. None: no Range header, so the whole file (200). False: a range this
    app does not answer (416): not one plain "bytes=a-b", "bytes=a-" or "bytes=-n" (several ranges
    in one header included), or one that starts past the end. A last byte past the end is cut to it."""
    if header is None:
        return None
    m = _RANGE.fullmatch(header.strip())
    if not m or not (m.group(1) or m.group(2)) or size <= 0:
        return False
    if not m.group(1):                                  # "bytes=-n": the last n bytes
        n = int(m.group(2))
        return (max(0, size - n), size - 1) if n > 0 else False
    first = int(m.group(1))
    last = int(m.group(2)) if m.group(2) else size - 1
    if first >= size or last < first:
        return False
    return first, min(last, size - 1)


# -- What may be sent to the race plan's addresses (/api/plan, /api/plans, /api/plan/figures, /api/plan/spreads, /api/datarun)
# The page is open on the driver's tablet too, so these are not this-PC-only: like /api/select they
# take JSON only, of a size the page can send, with the keys they know and every value of the kind
# and in the range it must be. Anything else is refused whole, in plain words, and changes nothing.
# Nothing in a request names a file: a track, a car and a class are short plain names (letters,
# digits, spaces and a few marks), a game is one of three words. The words of a refusal are fixed:
# what was sent is never said back.

class Refusal(Exception):
    """A request refused: the status to answer with, and why in plain words."""

    def __init__(self, status: int, words: str):
        super().__init__(words)
        self.status, self.words = status, words


def plan_body(headers, read_body, limit: int) -> dict:
    """The body of a post to the race plan's addresses, as a JSON object. Refusal: not sent as JSON (415),
    no Content-Length (411), more than `limit` bytes (413), or not a JSON object (400: empty, not
    JSON, not text, nested too deep to read, a list or a number). Never a default."""
    ctype = (headers.get("Content-Type") or "").split(";")[0].strip().lower()
    if ctype != "application/json":
        raise Refusal(415, "Send JSON (Content-Type: application/json)")
    try:
        length = int(headers.get("Content-Length") or "")
    except ValueError:
        raise Refusal(411, "Content-Length needed") from None
    if length > limit:
        if length <= PLAN_DRAIN_MAX:
            read_body(length)                    # read and dropped, so the page gets the refusal and not a broken line
        raise Refusal(413, "Too much data")
    body = None
    if length > 0:
        try:
            body = json.loads(read_body(length))
        except (ValueError, RecursionError):     # (bytes that are not text are a ValueError too)
            body = None
    if not isinstance(body, dict):
        raise Refusal(400, "Send a JSON object")
    return body


def plan_number(v) -> float | None:
    """A number in a request as a float; None for what is not one: a bool, text, NaN or infinity, a
    whole number of hundreds of digits, or anything past PLAN_NUMBER_MAX."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        x = float(v)
    except OverflowError:
        return None
    return x if math.isfinite(x) and abs(x) <= PLAN_NUMBER_MAX else None


def plan_whole(v, lo: int, hi: int) -> int | None:
    """A whole number from `lo` to `hi` in a request (94 or 94.0); None for anything else."""
    x = plan_number(v)
    return int(x) if x is not None and x == int(x) and lo <= x <= hi else None


def plan_name(v, what: str) -> str | None:
    """A track, car or class name in a request: None for none given (null or ""). Refused (400)
    when it is not a short plain name as the plan and the car book keep one (raceplan.short_name:
    letters, digits, spaces and - _ . ' & ( ) only, at most raceplan.NAME_MAX long), or has ".." in
    it: nothing here can be read as a path."""
    if v is None or v == "":
        return None
    if not isinstance(v, str) or len(v) > raceplan.NAME_MAX or ".." in v or raceplan.short_name(v) != v:
        raise Refusal(400, f"The {what} must be a short plain name: letters, digits, spaces and - _ . ' & ( ) only")
    return v


def plan_car(got: dict) -> tuple:
    """(game, track, car, cls, kind) of a question about a car at a track (the figures' query, the
    spreads' body). Each of the first four may be None: not known (the car falls back to the class).
    The kind of tyre is "dry" when not given. Refusal (400) for a game or kind that is not one of
    the known words, or a name that is not a short plain one (plan_name)."""
    game, kind = got.get("game"), got.get("kind")
    if game is not None and game != "" and (not isinstance(game, str) or game not in raceplan.GAMES):
        raise Refusal(400, "The game must be one of " + ", ".join(raceplan.GAMES))
    if kind is not None and kind != "" and (not isinstance(kind, str) or kind not in datarun.KINDS):
        raise Refusal(400, "The kind of tyre must be one of " + ", ".join(datarun.KINDS))
    return (game or None, plan_name(got.get("track"), "track"), plan_name(got.get("car"), "car"),
            plan_name(got.get("cls"), "class"), kind or "dry")


def plan_query(query: str) -> dict:
    """The query of GET /api/plan/figures as {name: text}: only game, track, car, cls and kind, each
    once. Refusal for anything else: too long (414), a name it does not know, one given twice, or
    text that cannot be read (400)."""
    if len(query) > PLAN_QUERY_MAX:
        raise Refusal(414, "The question is too long")
    try:
        got = parse_qs(query, keep_blank_values=True, strict_parsing=True, errors="strict",
                       max_num_fields=len(PLAN_QUERY_FIELDS))
    except ValueError:                           # (text that is not UTF-8 is a ValueError too)
        raise Refusal(400, "Ask with game, track, car, cls and kind only, each once") from None
    if set(got) - set(PLAN_QUERY_FIELDS) or any(len(v) != 1 for v in got.values()):
        raise Refusal(400, "Ask with game, track, car, cls and kind only, each once")
    return {k: v[0] for k, v in got.items()}


def spreads_question(body: dict) -> dict:
    """The body of POST /api/plan/spreads, checked: {"car": (game, track, car, cls, kind), "laps" or
    "minutes", "typed": {name: number}, "tyre_sets": whole number or None (not limited),
    "formation_laps": 0 or 1}. Refusal (400) for an unknown key, no race length or two, a length
    out of range (1 to raceplan.MAX_RACE_LAPS whole laps, 1 to MINUTES_MAX minutes), a typed figure
    that is not one of raceplan.FIGURES or not a number, tyre sets that are not 1 to TYRE_SETS_MAX
    (null: no limit; never 0, which raceplan.spreads would take as one set), a formation lap that
    is not 0 or 1. A typed number outside its figure's range is not refused: raceplan.figures
    passes it over and the page says so beside the box."""
    if set(body) - SPREADS_FIELDS:
        raise Refusal(400, "Unknown field: send game, track, car, cls, kind, race, typed, tyre_sets, formation_laps")
    out: dict = {"car": plan_car(body)}
    race = body.get("race")
    if not isinstance(race, dict) or set(race) not in ({"laps"}, {"minutes"}):
        raise Refusal(400, 'Give the race length as "race": {"laps": 94} or {"minutes": 60}')
    if "laps" in race:
        out["laps"] = plan_whole(race["laps"], 1, raceplan.MAX_RACE_LAPS)
        if out["laps"] is None:
            raise Refusal(400, f"The race length is a whole number of laps, 1 to {raceplan.MAX_RACE_LAPS}")
    else:
        out["minutes"] = plan_number(race["minutes"])
        if out["minutes"] is None or not 1 <= out["minutes"] <= MINUTES_MAX:
            raise Refusal(400, f"The race length is 1 to {MINUTES_MAX} minutes")
    typed = body.get("typed")
    if typed is None:
        typed = {}
    if not isinstance(typed, dict) or set(typed) - set(raceplan.FIGURES):
        raise Refusal(400, "The typed figures must be numbers by the names of the figures")
    out["typed"] = {}
    for name, v in typed.items():
        out["typed"][name] = plan_number(v)
        if out["typed"][name] is None:
            raise Refusal(400, "A typed figure is not a number")
    sets = body.get("tyre_sets")
    out["tyre_sets"] = None if sets is None else plan_whole(sets, 1, TYRE_SETS_MAX)
    if sets is not None and out["tyre_sets"] is None:
        raise Refusal(400, f"Tyre sets: a whole number from 1 to {TYRE_SETS_MAX}, or null for no limit")
    form = body.get("formation_laps")
    out["formation_laps"] = 0 if form is None else plan_whole(form, 0, 1)
    if out["formation_laps"] is None:
        raise Refusal(400, "The formation lap is 0 or 1")
    return out


def plan_checked(plan) -> dict:
    """A plan sent to POST /api/plan as it is kept (raceplan.clean). raceplan.clean drops what it
    does not know without a word (the file it reads can be edited by hand); what a page sends is
    held to more: nothing in it may be dropped. Refusal (400) for a plan that is not an object, a
    key that is not a plan's, no known shape, stop laps that are not whole laps in order, a race
    length that is not one (or two of them), a name that is not a short plain one (the track, car,
    class and a saved plan's own "title" and "tyre_name"), a "plan_id" that is not one, a "kind"
    that is not "dry" or "wet", a number that is
    not a number in its range (a bool, text, NaN, hundreds of digits), a tyre choice that is not
    true, false or null, or no game or track (a plan that no race could ever be matched to)."""
    if not isinstance(plan, dict):
        raise Refusal(400, 'Send {"plan": {...}} or {"clear": true}')
    if set(plan) - PLAN_KEYS:
        raise Refusal(400, "Unknown field in the plan")
    kept = raceplan.clean(plan)
    if kept is None:
        raise Refusal(400, "That is not a race plan: it needs a known shape, a race length, and stop laps in order")
    if plan.get("game") not in (None, "") and kept["game"] != plan["game"]:
        raise Refusal(400, "The game must be one of " + ", ".join(raceplan.GAMES))
    for key, what in (("track", "track"), ("car", "car"), ("cls", "class")):
        plan_name(plan.get(key), what)
    if isinstance(plan.get("v"), bool) or plan.get("v", raceplan.FILE_VERSION) != raceplan.FILE_VERSION:
        raise Refusal(400, "The plan is from another version")
    if plan.get("saved") is not None and plan["saved"] != kept["saved"]:
        raise Refusal(400, "The plan's saved time is not a time")
    if plan.get("name") is not None and plan["name"] != kept["name"]:
        raise Refusal(400, "The plan's name is not its shape's name")
    for key in PLAN_MORE:
        if plan.get(key) is not None and plan[key] != kept.get(key):
            raise Refusal(400, f"The plan's {key} is not one it can keep")
    race = plan.get("race")
    if set(race) != set(kept["race"]) or any(plan_number(v) is None or kept["race"][k] != v for k, v in race.items()):
        raise Refusal(400, "The race must be laps or minutes (one of them), tyre sets and formation laps, each in range")
    if any(plan_whole(race[k], 1, raceplan.MAX_RACE_LAPS) is None for k in ("laps", "tyre_sets") if k in race):
        raise Refusal(400, "The race's laps and tyre sets must be whole numbers")
    # As POST /api/plan/spreads asks (spreads_question): a formation lap is 0 or 1, and in a race
    # given in laps every stop comes before the last lap (a stop there is never made).
    if "formation_laps" in race and plan_whole(race["formation_laps"], 0, 1) is None:
        raise Refusal(400, "The formation lap is 0 or 1")
    if "laps" in race and kept["stop_laps"] and kept["stop_laps"][-1] >= kept["race"]["laps"]:
        raise Refusal(400, "Every stop lap must come before the race's last lap")
    tyres = plan.get("new_tyres")
    if tyres is not None and (not isinstance(tyres, list) or len(tyres) > len(kept["stop_laps"])
                              or any(t is not None and not isinstance(t, bool) for t in tyres)):
        raise Refusal(400, "The tyre choices must be true, false or null, one a stop")
    for key, names in (("start", PLAN_START_KEYS), ("fig", raceplan.FIGURES)):
        block = plan.get(key)
        if block is None:
            continue
        if not isinstance(block, dict) or set(block) - set(names):
            raise Refusal(400, f"Unknown field in the plan's {key}")
        for name, v in block.items():
            if v is None and key == "start":      # (a start load with no energy: a car that runs on litres)
                continue
            if plan_number(v) is None or kept[key].get(name) != v:
                raise Refusal(400, f"A number in the plan's {key} is not a number in its range")
    if not kept["game"] or not kept["track"]:
        raise Refusal(400, "A race plan needs the game and the track it is for: join a session in the game first")
    return kept


def game_gone(message) -> bool:
    """A wait (SourceNotReady's words) that means the session is over for good: the game closed or
    not running (either game's, or the auto reader's with neither), or LMU back in its menus with no
    session loaded (leaving an iRacing session closes the sim). App._wait ends a practice data run
    on these only: a replay, iRacing's data stalling, a car not in the session yet or a reader's
    read error are short waits after which the same session comes back, and the run goes on."""
    if not isinstance(message, str):
        return False
    return (message in (auto_source.WAITING, iracing_source.WAITING, lmu_source.NO_SESSION)
            or message.startswith(lmu_source.GONE_HEAD))


def engineer_done(engineer) -> None:
    """An Engineer is done with (a new session's takes its place, or the app stops): Engineer.close
    ends a practice data run still under way and writes what it measured to the car book. Nothing
    to do before the first Engineer; a fault in it never stops what called it."""
    done = getattr(engineer, "close", None)
    if done is None:
        return
    try:
        done()
    except Exception:                            # noqa: BLE001 - a new session, or the way out, goes on
        traceback.print_exc()


def allow_host_names(names) -> frozenset[str]:
    """--allow-host NAME, as compared (clean_name). ValueError for something that is not a host name."""
    out = set()
    for raw in names or ():
        name = clean_name(raw)
        if not name or len(name) > 253 or not all(
                HOST_LABEL.fullmatch(part) for part in name.split(".")):
            # ASCII only: a browser sends a non-ASCII name in its xn-- form, so café.lan could never match
            raise ValueError(f"{raw!r} is not a host name (letters a-z, digits, dashes and dots, such as "
                             "race-pc.lan; give a non-ASCII name in its xn-- form)")
        out.add(name)
    return frozenset(out)


def _voice_event(line, status: str, info: dict) -> None:
    """A voice's report on a line: to the radio log of the session that made it (Line.owner)."""
    owner = getattr(line, "owner", None)
    if isinstance(owner, RadioLog):
        owner.voice_event(line, status, info)


def live_class(cls) -> str:
    """A results file's class under the name the live game shows (lmu_source.class_name: the file's
    "Hyper" and "GT3" are the screens' "Hypercar" and "LMGT3"). "" for no class."""
    text = str(cls or "").strip()
    return lmu_source.class_name(text) if text else ""


def live_classes(ex: dict | None, sm: dict | None) -> tuple[dict, dict]:
    """A results file's cars (results_xml.extract) and its samples per class (results_xml.samples)
    with every class named as the live game names it (live_class), for the stand book and the
    track's pit lane: what is learnt from the file is then filed under the class the Engineer asks
    with. Copies: the file's own account is left as it was read (it goes into the race's results
    record afterwards). Two of the file's classes that are one class on the screens are put together."""
    ex = ex or {}
    cars = [{**c, "cls": live_class(c.get("cls"))} if isinstance(c, dict) else c for c in ex.get("cars") or []]
    out: dict = {}
    for cls, lists in (sm or {}).items():
        into = out.setdefault(live_class(cls), {})
        for kind, rows in (lists or {}).items():
            into[kind] = into.get(kind, []) + list(rows or [])
    return {**ex, "cars": cars}, out


class App:
    """Polls the telemetry source, keeps the latest state, restarts the demo race when it ends."""

    def __init__(self, make_source, *, log_dir: str = "logs", tyre_sets: int | None = None,
                 use_claude: bool = True, restart_after_finish: bool = False, hz: float = 10.0,
                 voice: bool = False, team: Rules | None = None, gap_calls: bool = True,
                 sector_calls: bool = True, voice_engine: str = "windows",
                 voice_speaker: str = voice.DEFAULT_SPEAKER, voice_speed: float = voice.DEFAULT_SPEED,
                 piper_command: list[str] | None = None, piper_reason: str = "",
                 settings_path: Path | None = None, strategist: Strategist | None = None,
                 key_settings: dict | None = None, plan_calls: bool = True, traffic_calls: bool = True,
                 radio_calls: dict | None = None, tracks_dir: str | Path | None = None,
                 ducking_setting: dict | None = None, ducker=None, ask_bernie: bool = True,
                 allow_hosts=(), mode: str = MODE_ENGINEER):
        # Names the pages and the API answer to besides the addresses, localhost and this PC's own
        # name (--allow-host; name_allowed): any other name is refused (DNS rebinding).
        self.allow_hosts = allow_host_names(allow_hosts)
        # What the app does for the whole run (run.py --mode): MODE_ENGINEER, the race engineer as
        # always, or MODE_TRACK_GUIDE ("track_guide" is read as the same word; anything else is the
        # race engineer). Kept before the first session is started, which builds the mode's parts
        # (_new_engineer). `track_guide`: this session's trackguide.TrackGuide (None in race engineer
        # mode); `_guide_lines`: its lines of this update still to hand to the voice (_speak);
        # `_guide_said`: the last of its lines that went to the voice (the repeat key);
        # `_guide_shown`: state["track_guide"] as last published.
        self.mode = MODE_TRACK_GUIDE if isinstance(mode, str) and mode.strip().lower().replace("_", "-") \
            == MODE_TRACK_GUIDE else MODE_ENGINEER
        self.track_guide: trackguide.TrackGuide | None = None
        self._guide_lines: list = []
        self._guide_said: str | None = None
        self._guide_shown: dict | None = None
        self._guide_premade: tuple = (float("-inf"), ())
        # Spoken pit calls on this PC; the pit page can switch them on and off, the start window (and /setup) picks
        # the voice. Piper runs in its own helper process (voice.py); the choice made on the page
        # is kept in `settings_path` (settings.json) for the next start.
        # Keys that pick the plan (the suggested Shift+[, Shift+- and Shift+B, a Stream Deck's Hotkey
        # buttons) and the other key actions: keys.py. None = off.
        self.key_settings = key_settings
        self.speaker = Speaker(on=voice, engine=voice_engine, speaker=voice_speaker, speed=voice_speed,
                               piper_command=piper_command, piper_reason=piper_reason)
        self.settings_path = settings_path
        # The radio log (radiolog.py): what each call was made from and when it was said, one file a
        # session next to the lap log. Each voice event goes to the log of the session that made
        # the line (a line left over from the last session is not written into the new one).
        self.radio_log = RadioLog()
        self.speaker.on_event = self._voice_event
        # The game a little quieter while a call is said (ducking.py): {"on", "percent"} from
        # run.py (None: off). Its state file sits next to settings.json. `ducker` is for tests.
        self.ducking_setting = ducking_setting
        state = Path(settings_path).with_name(ducking.STATE_NAME) if settings_path is not None else None
        self.ducker = ducker if ducker is not None else ducking.make(ducking_setting, state_path=state,
                                                                     note=self._duck_note)
        # The once-a-lap gaps and the new best sectors, spoken with the pit calls (--gap-calls, --sector-calls).
        self.gap_calls, self.sector_calls = gap_calls, sector_calls
        self.plan_calls = plan_calls             # read the plans out once they are ready (--plan-calls)
        self.traffic_calls = traffic_calls       # faster cars behind, slower classes ahead, a car of the class lapping, blue flags (traffic.py, --traffic-calls)
        # The radio's calls (radio.py): {"lap", "tyre", "temp", "out", "pace", "close", "limits"} on or off
        # (all on when not given). The lap call carries the gaps, so with it on PitCalls makes no gap call
        # of its own.
        self.radio_calls = {k: True for k in RADIO_CALLS} | dict(radio_calls or {})
        self.make_source = make_source
        self.log_dir = log_dir
        # The track files (the live game's maps), where each track's pit lane is kept too (stoptime.py).
        self.tracks_dir = tracks_dir
        self.tyre_sets = tyre_sets
        self.team = team                         # the race's driver rules (team races), from the command line
        self.restart = restart_after_finish
        self.period = 1.0 / hz
        self.strategist = strategist or Strategist(enabled=use_claude)
        # What the Claude calls cost (apicost.py): counted into logs\api-costs.json for the start window's
        # "API Costs" only; never in the state the pages read, never spoken. A link handed in counts its own.
        if strategist is None and use_claude and log_dir and self.strategist.costs is None:
            self.strategist.costs = apicost.Book(Path(log_dir) / apicost.FILE_NAME)
        # Ask Bernie (bernie.py): the key, the pages' buttons and POST /api/bernie; on by default.
        # (Off for the whole run in Track Guide Mode, whatever is saved, and nothing is saved by that.)
        self.bernie = bernie.AskBernie(on=ask_bernie and not guide_mode(self), strategist=self.strategist)
        # While it works its plan out, the routine calls wait (_speak): since when (its clock), and the
        # lap time at the line held here meanwhile (_hold_quiet).
        self._quiet_since: float | None = None
        self._quiet_held: list[dict] = []
        self.lock = threading.Lock()
        self.state_json = b"{}"
        self.summary_json = b"{}"
        self.track_json = b"{}"
        self.laps_json = b"[]"
        self.error: str | None = None
        self._last_printed: str | None = None     # the last error written to the console
        self._error_kept: str | None = None       # ... and the file its details went to (errors.log), if any
        self.waiting: str | None = None
        self.lan, self.port, self.addresses = False, None, []   # filled in by serve()
        self.keys: keys.KeyWatcher | None = None
        # Updates (updater.py): the Updater serve() is given, for /api/update. None: no updates here.
        self.updater = None
        # Set once the poll loop has been round once (a good update or "waiting for a game"): a new
        # version on its trial start says it is up only then (updater.mark_started, via serve()).
        self.first_pass = threading.Event()
        self._live = False                       # the last poll had a session (False while waiting)
        # Held by the update loop for each pass, and by the way out (close, console_close) while a
        # data run is ended and written, so the Engineer is never worked on by two threads at once.
        # Once `_closing` is set the loop makes no more passes.
        self._loop_lock = threading.Lock()
        self._closing = False
        # Le Mans Ultimate's results file after each race (results_xml.py): the pending list, read by a
        # low-priority thread (App.start) only while no session is live and no game runs.
        # The stand book (pitbook.py): what pit stops take, learnt from those files. One Book for the
        # app (the only writer of logs\stand-book.json); the Engineer reads a frozen copy of it. Past
        # races are read by Backfill (POST /api/stops/backfill, and once by itself for a new book).
        self.book = pitbook.Book(Path(log_dir) / pitbook.BOOK_NAME) if log_dir else None
        self._lane_inbox: list = []              # pit lane samples from a checked race, for the track's LaneBook
        self.results = results_xml.Watcher(Path(log_dir) if log_dir else None, settings_path,
                                           gate=lambda: game_running(self.live_game), busy=self.session_live,
                                           learn=self._learn_race if self.book is not None else None)
        self.backfill = None if self.book is None else pitbook.Backfill(
            self.book, lambda: self.results.folder()[0], gate=lambda: game_running(self.live_game),
            busy=self.session_live, pause_s=BACKFILL_PAUSE_S)
        self._over_at: float | None = None       # when the race's flag was first seen (monotonic)
        # The saved race plan (raceplan.py; logs\race-plan.json): read at each new Engineer, or given
        # by set_race_plan after a save or a clear, and handed to the Engineer of a race at the plan's
        # game and track (_offer_plan). `_plan_rev` counts each time it was read or given; `_plan_given`
        # is (the Engineer, the count, whether it was handed the plan) as last settled.
        self._race_plan: dict | None = None
        self._plan_rev = 0
        self._plan_given: tuple | None = None
        # Held across a change to the plan file and the plan kept in the app (plan_post: the save or
        # clear and set_race_plan; _new_engineer: the read and the keep), so two at once can never
        # leave the file saying one plan and the app following another. The loop takes it only at a
        # new session, for one read of the file; never over the plan sums. Taken before self.lock.
        self._plan_file_lock = threading.Lock()
        # The race brief (raceday.brief) of the race plan in use, for Main's RACE BRIEF card and
        # Bernie's brief in practice, qualifying and warm-up: (the plan as kept, its brief, the key
        # it was worked out for), set with the plan (_brief_for). And Execute Race Plan's presses this
        # session: (the Engineer, how many), so each press says the brief again and a new session
        # starts from none.
        self._brief_kept: tuple = (None, None, None)
        self._brief_asked: tuple = (None, 0)
        # The car book (datarun.py; logs\car-book.json): what practice data runs measured, per car
        # and track. One for the app (None with no log folder); each new Engineer is given it
        # (Engineer.set_car_book) and writes a finished run's figures into it, the race plan's addresses
        # read it (GET /api/plan, /api/plan/figures).
        self.car_book = datarun.CarBook(Path(log_dir)) if log_dir else None
        # The session under way as the race plan's addresses ask about it (_note_session), and the data
        # run's state as last published (a copy of state["data_run"]): both set by the update loop
        # and only read by a request's thread.
        self._now: dict | None = None
        self._run_now: dict | None = None
        # The saved plans as last read for state["saved_plans"] (saved_plans_count): (when the file was
        # last looked at, its time and size then, its plans), and the last count: (those plans, the
        # session it was for, how many). Only the update loop's thread uses them.
        self._plans_kept: tuple | None = None
        self._plans_counted: tuple | None = None
        # Earlier sessions' figures as last looked up for /api/plan/figures (_plan_seed).
        self._seed_kept: dict[tuple, tuple] = {}
        self._seed_lock = threading.Lock()
        # The last few snapshots the source gave: saved, names removed, beside errors.log when the
        # loop catches an error, so the fault can be run again (debuglog.save_error_data).
        self._recent: collections.deque = collections.deque(maxlen=debuglog.ERROR_DATA_SNAPS)
        self._start_session()

    def _start_session(self) -> None:
        self.source = self.make_source()
        try:
            snap = self.source.poll()
            self._recent.append(snap)
        except SourceNotReady as exc:              # live game not running yet: keep waiting
            snap = None
            self._wait(str(exc))
        except Exception as exc:                   # shown as the loop shows it; the loop tries again
            snap = None
            self._show_error(exc)
        self._new_engineer()
        if snap is not None:
            self._publish_track(snap)

    def _new_engineer(self) -> None:
        """Fresh fuel, tyre and lap records: at start-up and whenever the source says the session changed.
        The Claude link is kept, but forgets the last session's re-check, answer and incident numbers."""
        self._queue_results(left=True)           # a move away from the race: it waits for its results file
        self._over_at = None
        new_session = getattr(self.strategist, "new_session", None)
        if new_session is not None:
            new_session()
        engineer_done(getattr(self, "engineer", None))   # the last session's: its data run's figures are kept
        # Track Guide Mode: this session's engineer gets a link that is switched off, so its plan picker
        # and its rain check never ask Claude (and nothing is paid) for plans nobody sees or hears in the
        # mode, a race it is disabled in too. The app's own link stays as it is: the key, its tick.
        link = Strategist(enabled=False) if guide_mode(self) else self.strategist
        self.engineer = Engineer(strategist=link, log_dir=self.log_dir, tyre_sets=self.tyre_sets,
                                 team=self.team, tracks_dir=getattr(self, "tracks_dir", None),
                                 book=getattr(self, "book", None))
        # The car book: the Engineer's data run reads the car's entry from it and writes a finished
        # run into it (Engineer.set_car_book; None with no log folder: nothing is kept).
        give_book = getattr(self.engineer, "set_car_book", None)
        if give_book is not None:
            give_book(getattr(self, "car_book", None))
        if self.log_dir:
            # The race plan as saved: the new Engineer is handed it at its first update, when the
            # session is a race at the plan's game and track (_offer_plan).
            with self._plan_file_lock:
                plan = raceplan.load(self.log_dir)
                with self.lock:
                    self._race_plan, self._plan_rev = plan, getattr(self, "_plan_rev", 0) + 1
                self._brief_for(plan)            # (worked out again only when the plan is another)
        if getattr(self, "bernie", None) is not None:
            self.bernie.reset()                  # nothing asked or on offer from the last session
        for part in (getattr(self, "radio", None), getattr(self, "calls", None)):
            forget = getattr(part, "forget", None)
            if forget is not None:               # the last session's calls still waiting: never said
                forget("session over")
        clear = getattr(getattr(self, "speaker", None), "clear", None)
        if clear is not None:                    # ... nor those already in the voice's queue (a line
            clear("session over")                # being said is let finish)
        old = getattr(self, "radio_log", None)
        for h in getattr(self, "_quiet_held", None) or ():   # held for Ask Bernie's plan: never said now
            if old is not None:
                old.event("dropped", getattr(h["call"], "cid", None), why="session over")
        self._quiet_held, self._quiet_since = [], None
        if old is not None:
            old.close()
        self.radio_log = RadioLog()              # a new session: a new radio log, opened at its first call
        r = self.radio_calls
        self.radio = Radio(lap_calls=r["lap"], gap_calls=self.gap_calls, tyre_calls=r["tyre"], temp_calls=r["temp"],
                           out_calls=r["out"], pace_calls=r["pace"], close_calls=r["close"], log=self.radio_log,
                           limits_calls=r["limits"])
        self.calls = PitCalls(gap_calls=self.gap_calls and not r["lap"], sector_calls=self.sector_calls,
                              plan_calls=self.plan_calls, choose_keys=self.choose_keys(), log=self.radio_log)
        self.traffic = Traffic(calls_on=self.traffic_calls)
        if guide_mode(self):
            self._new_guide()                    # Track Guide Mode: its own parts in place of those three
        else:
            self.track_guide = None              # (the race engineer: everything above as it always was)
        self.traffic.log = self.radio_log        # a lost warning said again, or not: in the radio log
        self.speaker.last = self.speaker.last_worded_at = None   # "Last call:" was the last session's; voice on/off stays
        self._session_id = getattr(self.source, "session_id", None)
        self._track_rev = None

    def _new_guide(self) -> None:
        """Track Guide Mode's parts for a new session (_new_engineer): the call makers that have a
        switch are off for it, whatever the start window's ticks say, and nothing is saved by that
        (the radio's lap, tyre, temperature, retirement, pace and track limits calls, the pit calls'
        gaps, sectors and plans, the traffic calls, Ask Bernie); the radio still knows a car alongside
        as the driver ticked it, so the limiter's and the damage calls still wait for it. The calls
        with no switch are stopped at the one gate (_say). And a new TrackGuide, which finds the
        layout's corners itself (trackcorners.lookup; a track it has none for goes to the console,
        once, so it is in app.log and can be added)."""
        r = self.radio_calls
        self.radio = Radio(lap_calls=False, gap_calls=False, tyre_calls=False, temp_calls=False, out_calls=False,
                           pace_calls=False, close_calls=r["close"], log=self.radio_log, limits_calls=False)
        self.calls = PitCalls(gap_calls=False, sector_calls=False, plan_calls=False, choose_keys=self.choose_keys(),
                              log=self.radio_log)
        self.traffic = Traffic(calls_on=False)
        self.bernie.set_on(False)
        self.track_guide = trackguide.TrackGuide(
            True, lookup=lambda name, length_m: trackcorners.lookup(name, length_m, log=print))
        self._guide_lines, self._guide_said = [], None
        self._guide_shown = guide_waiting()
        self._guide_premade = (float("-inf"), ())

    def _guide_tick(self, snap, state: dict) -> None:
        """Once an update, after the engineer's: Track Guide Mode's own update. state["track_guide"]
        is what its screens show (None in race engineer mode), and its lines for this update wait for
        _speak. A fault in it never stops the loop: the screens keep what they last showed and
        nothing is said."""
        guide = getattr(self, "track_guide", None)
        if guide is None:
            state["track_guide"] = None
            return
        try:
            shown, lines = guide.update(snap, state)
            if shown is not None:
                self._guide_shown = shown
            self._guide_lines = list(lines)
        except Exception:                        # noqa: BLE001 - no tip rather than a stopped loop
            self._guide_lines = []
        state["track_guide"] = self._guide_shown

    def _guide_speak(self) -> None:
        """Track Guide Mode's lines of this update, handed to the voice after the pit calls (the
        limiter's and the damage calls are urgent and go first; a tip that would be late then is
        dropped in the voice's queue by its `until` and `stale_s`, never said late). Info level, one
        tag: a newer guide line takes the place of one still waiting, so two never queue up."""
        lines, self._guide_lines = getattr(self, "_guide_lines", None) or [], []
        for line in lines:
            self._say(line, src=GUIDE_SRC, urgent=False, priority=INFO, stale_s=getattr(line, "stale_s", None),
                      tag=getattr(line, "tag", None) or trackguide.TAG, until=getattr(line, "until", None))

    def _guide_phrases(self) -> tuple:
        """The lines to make ahead for the Piper voice in Track Guide Mode: the limiter's two and the
        layout's guide lines for the car's class, the ones heard first, GUIDE_PREMAKE_MAX at most
        in all. Worked out again every GUIDE_PREMAKE_S (the layout and the class are known a little
        after the session starts)."""
        at, kept = getattr(self, "_guide_premade", (float("-inf"), ()))
        now = time.monotonic()
        if now - at >= GUIDE_PREMAKE_S:
            fixed = (LIMITER_ON_WORDS, LIMITER_OFF_WORDS)
            try:
                lines = tuple(self.track_guide.lines_to_premake(GUIDE_PREMAKE_MAX - len(fixed)))
            except Exception:                    # noqa: BLE001 - nothing made ahead rather than a fault
                lines = ()
            kept = fixed + lines
            self._guide_premade = (now, kept)
        return kept

    def _publish_track(self, snap) -> None:
        self._track_rev = getattr(self.source, "outline_rev", 0)
        extra = self.source.track_extra() if hasattr(self.source, "track_extra") else {}
        self.track_json = json.dumps({
            "name": snap.track_name, "length_m": round(snap.track_length_m), "rev": self._track_rev,
            "outline": self.source.track_outline(), **extra}).encode()

    def set_race_plan(self, plan: dict | None) -> dict | None:
        """The race plan was saved (`plan`: as raceplan.save returned it) or cleared (None): kept for
        every Engineer from here on, and the Engineer of the session under way is handed it, or has
        it taken away, at the next update of the loop (_offer_plan), when the session is a race at
        the plan's game and track. Returns the plan as kept (raceplan.clean); what is not a plan
        counts as none. Nothing is written here. Safe to call from another thread."""
        kept = raceplan.clean(plan) if plan is not None else None
        with self.lock:
            self._race_plan, self._plan_rev = kept, self._plan_rev + 1
        self._brief_for(kept)
        return kept

    def _brief_for(self, plan: dict | None) -> dict | None:
        """The race brief of the race plan `plan` (as kept): worked out from the saved plan it came
        from (its "plan_id" in the saved plans, when that plan is still there and the same), else
        from the plan alone (raceday.from_executed: the corners each stop changes as the plan keeps
        them, else all four tyres or none; each corner's wear when it keeps them, else the worst tyre's).
        Kept with the plan; worked out again only when the plan is another. Reads the saved plans
        file (never writes it). Never raises."""
        kept = getattr(self, "_brief_kept", (None, None, None))
        if plan is None:
            self._brief_kept = (None, None, None)
            return None
        key = json.dumps(plan, sort_keys=True)
        if key == kept[2]:
            self._brief_kept = (plan, kept[1], key)
            return kept[1]
        card = None
        try:
            src = None
            if self.log_dir and plan.get("plan_id"):
                got = savedplans.get(self.log_dir, plan["plan_id"])
                same = raceday.executed(got) if got is not None else None
                if same is not None and same["stop_laps"] == plan["stop_laps"] \
                        and same["new_tyres"] == plan["new_tyres"] \
                        and same.get("tyre_corners") == plan.get("tyre_corners"):
                    src = got
            card = raceday.brief(src or raceday.from_executed(plan))
        except Exception:                        # noqa: BLE001 - no brief rather than a stopped loop
            traceback.print_exc()
        self._brief_kept = (plan, card, key)
        return card

    def _brief_state(self, snap, state: dict) -> dict | None:
        """state["race_brief"]: the race plan in use as Main's RACE BRIEF card and Bernie's brief
        show and say it, in practice, qualifying and warm-up only (never a test day or a race).
        {"status": "ok", the brief (raceday.brief, with the game's race forecast when it gives one:
        raceday.brief_forecast's "forecast" and each stint's "rain"), "session": the game's session number, "asked":
        Execute Race Plan's presses this session, "car_words": the same class in another car, or
        None}; {"status": "wrong_track" or "wrong_class", "title", "words": the one line}; None with
        no plan, another game's, or in another kind of session."""
        n = snap.extra.get("session", 10)
        if isinstance(n, bool) or not isinstance(n, int) or n not in raceday.BRIEF_SESSIONS:
            return None
        with self.lock:
            plan = self._race_plan
        kept = self._brief_kept
        if plan is None or kept[0] is not plan or kept[1] is None:
            return None
        card = kept[1]
        game = snap.extra.get("game")
        if card.get("game") and game and card["game"] != game:
            return None
        title = card.get("title") or "Race plan"
        if card.get("track") and schedule._fold(card["track"]) != schedule._fold(snap.track_name):
            return {"status": "wrong_track", "title": title,
                    "words": f"Race plan {title} is for {card['track']}, not this track."}
        live_cls = next((c.cls for c in snap.cars if c.id == snap.player_id), None)
        if card.get("cls") and live_cls and schedule.class_key(card["cls"]) != schedule.class_key(live_cls):
            return {"status": "wrong_class", "title": title,
                    "words": f"Race plan {title} is for {card['cls']}, not this class."}
        car = raceplan.short_name(snap.extra.get("car"))
        car_words = None
        if card.get("car") and car and schedule._fold(card["car"]) != schedule._fold(car):
            car_words = f"Plan made in the {card['car']}; you're in the {car}: fuel figures may differ."
        eng, asked = self._brief_asked
        # The game's forecast for the race (Le Mans Ultimate's, read in this practice or qualifying):
        # the stints it marks and its one line for Bernie's brief (raceday.brief_forecast); none with no
        # forecast. Placed from the race's own start, never from this session's clock.
        given = snap.extra.get("forecast")
        card = raceday.brief_forecast(card, given.get("race") if isinstance(given, dict) else None)
        return dict(card, status="ok", session=n, asked=asked if eng is self.engineer else 0, car_words=car_words)

    def _offer_plan(self, snap) -> None:
        """Once for each Engineer and each plan read or given (the update loop's thread, before the
        update): the saved race plan goes to the Engineer (Engineer.set_baseline, as its "raceplan")
        when the session is a race at the plan's game and track; an Engineer handed one before is told
        when the plan has gone or is another race's. The track is compared as the plan keeps it
        (raceplan.short_name), the game by its word ("lmu", "iracing")."""
        with self.lock:
            plan, rev = self._race_plan, self._plan_rev
        eng, was = self.engineer, self._plan_given
        if was is not None and was[0] is eng and was[1] == rev:
            return
        fits = bool(plan and snap.extra.get("session", 10) >= 10 and plan.get("game")
                    and plan["game"] == snap.extra.get("game") and plan.get("track")
                    and plan["track"] == raceplan.short_name(snap.track_name))
        if fits and plan.get("cls"):
            # A plan for another class at this track is not followed (a GT3's plan in a Hypercar).
            live_cls = next((c.cls for c in snap.cars if c.id == snap.player_id), None)
            fits = not live_cls or schedule.class_key(plan["cls"]) == schedule.class_key(live_cls)
        if fits:
            # "timed": the race was given in minutes. Kept and passed on, but every plan, laps or
            # minutes, has room for the race to run up to raceplan.EXTRA_LAPS laps longer, and a plan
            # spread again with a stop still to make keeps that room (raceplan.respread).
            # A saved plan picked with Execute Race Plan is called by its own name ("title").
            # Its "kind" (the conditions practised: "dry" or "wet") too: a plan made dry on a wet
            # start says so, and after a change of tyre kind it is spread on the new kind's figures.
            race = plan.get("race")
            given = {"key": "raceplan", "name": plan.get("title") or plan["name"], "shape": plan["shape"],
                     "stop_laps": plan["stop_laps"], "new_tyres": plan["new_tyres"],
                     "start": plan.get("start"), "fig": plan.get("fig"),
                     "timed": isinstance(race, dict) and "minutes" in race}
            if plan.get("kind") in ("dry", "wet"):
                given["kind"] = plan["kind"]
            # The corners each stop changes ("Front Mediums. Keep Rears."), so every call and Main's
            # stop box say the tyres the brief said, and each corner's wear for re-working them.
            for k in ("tyre_corners", "corner_wear"):
                if plan.get(k) is not None:
                    given[k] = plan[k]
            eng.set_baseline(given)
        elif was is not None and was[0] is eng and was[2]:
            eng.set_baseline(None)
        self._plan_given = (eng, rev, fits)

    def _queue_results(self, left: bool = False) -> None:
        """The race just run (a Le Mans Ultimate race with laps logged) onto the pending list of
        results files (results_xml.Watcher). The same race again only updates its laps. Called on
        every pass while the app waits: the entry is built only when the race has new laps since it
        was last queued, or once more when the player leaves it (`left`: a new session, or the game
        gone), so the leaving's time is saved even with no new laps: LMU can write the file then, long
        after the flag. The Watcher never adds a race back once it is checked or given up on."""
        eng, watcher = getattr(self, "engineer", None), getattr(self, "results", None)
        if eng is None or watcher is None:
            return
        key = (id(eng), getattr(eng, "_log_stamp", None), len(getattr(eng, "lap_log", None) or ()), left)
        if key == getattr(self, "_queued_key", None):
            return
        self._queued_key = key
        try:
            watcher.add(eng.results_entry(), touch=left)
        except Exception:                        # noqa: BLE001 - never stop the app over it
            traceback.print_exc()

    def _learn_race(self, e: dict, name: str, size, parsed: dict, ex: dict, sm: dict, checked, live) -> None:
        """A race's results file read and checked (results_xml.Watcher, its own thread, never while a
        session is live): the stand book learns from it (its stops, and the stands this app timed in
        it), and its pit lane samples wait for the update loop to give them to the track's LaneBook
        (Engineer.learn_lanes: one thread writes a track file's pit lane)."""
        book = self.book
        if book is None:
            return
        # Under the class names the live game shows (live_classes): the Engineer asks the book and
        # the track's LaneBook with those, and a file's "Hyper" was never found by a "Hypercar".
        ex, sm = live_classes(ex, sm)
        stands = pitbook.live_samples(live or [], checked, ex, bool(parsed.get("fuel_visible")))
        book.learn(name, size, parsed, ex, sm=sm, stands=stands, live=True, game="lmu")
        book.save()
        rows = []
        for cls, lists in (sm or {}).items():
            rows += [(cls, "results", x.get("lane_s"), pitbook.SRC_WORDS.get(pitbook.SRC.get(x.get("control")), "unknown"))
                     for x in lists.get("lane") or []]
            rows += [(cls, "drive_through", x.get("loss_s"),
                      pitbook.SRC_WORDS.get(pitbook.SRC.get(x.get("control")), "unknown"))
                     for x in lists.get("drive_through") or []]
        if rows:
            with self.lock:
                self._lane_inbox.append((e.get("track"), "lmu", rows))

    def _book_tick(self) -> None:
        """Once a pass of the update loop (its thread): a checked race's pit lane samples to the
        track's LaneBook, and the stand book saved when the game's own figures changed it."""
        if self._lane_inbox:
            with self.lock:
                inbox, self._lane_inbox = self._lane_inbox, []
            for track, game, rows in inbox:
                try:
                    self.engineer.learn_lanes(track, game, rows)
                except Exception:                # noqa: BLE001 - never stop the app over it
                    traceback.print_exc()
        book = self.book
        if book is not None and book.dirty and not self._live and not (self.backfill and self.backfill.status()["running"]):
            book.save()                          # (never while a session is live: nothing is written under a race)

    def stops_learnt(self) -> dict | None:
        """The stand book in short and Learn from past races, for the pages with no race on: files read,
        stops kept per class, the pass under way or the last one. None with no logs (no book)."""
        return None if self.backfill is None else self.backfill.status()

    def _wait(self, message: str) -> None:
        before = getattr(self, "waiting", None)
        self._queue_results(left=True)           # the game gone (or between sessions): the race waits for its file
        self.waiting, self.error = message, None
        self._live = False
        if game_gone(message) and not game_gone(before):
            # The game went away or its session ended: a practice data run still on is ended with what
            # it has and written to the car book, as at a new session (Engineer.close). Once, as the
            # game goes: not again on every pass while the app waits. A short wait (a replay, iRacing
            # stalling, the car not in the session yet) leaves the run on: the same session comes
            # back and its laps go on being counted (its figures are in the book up to its last lap).
            engineer_done(getattr(self, "engineer", None))
        self._run_now = None                     # no session: no data run on the screens
        log = getattr(self, "radio_log", None)
        if log is not None and log.is_live:
            # The game went away: the radio log is closed (nothing is written while the app waits).
            # If the same session comes back, its file goes on with the numbers going on too.
            log.close()
            self.radio_log = RadioLog(first_id=log.last_id)
            for part in (getattr(self, "radio", None), getattr(self, "calls", None), getattr(self, "traffic", None)):
                if part is not None:
                    part.log = self.radio_log
        with self.lock:
            # The voice too, so it can be picked and tested on /setup before a game is running.
            self.state_json = json.dumps({"waiting": message, "server_time": time.time(),
                                          "voice": self.speaker.status(),
                                          "claude": self.claude_state(),
                                          "bernie": self.bernie_state(),
                                          # No session: no race plan followed, no data run, no brief.
                                          "baseline": None, "data_run": None, "race_brief": None,
                                          "data_run_sessions": None, "rain_check": None,
                                          # Execute Race Plan on Main: every saved plan counts.
                                          "saved_plans": self._plans_shown(),
                                          # Track Guide Mode's screen stays up while the app waits
                                          # (in race engineer mode there is no "track_guide" here).
                                          **({"track_guide": guide_waiting()} if guide_mode(self) else {})}
                                         ).encode()

    def run_forever(self) -> None:
        finished_at = None
        while True:
            started = time.monotonic()
            with self._loop_lock:                # (the way out waits for this pass: _close_run)
                if self._closing:
                    return                       # the app is closing: no more passes
                try:
                    snap = self.source.poll()
                    self._recent.append(snap)
                    qk = getattr(self, "_queued_key", None)
                    if qk and qk[3]:                       # back in the session: the next leaving counts again
                        self._queued_key = qk[:3] + (False,)
                    if getattr(self.source, "session_id", None) != self._session_id:
                        self._new_engineer()               # new track, session or car in the live game
                    if getattr(self.source, "outline_rev", 0) != self._track_rev:
                        self._publish_track(snap)          # a live source records the map as cars go round
                    self._offer_plan(snap)                 # the saved race plan, to a race at its game and track
                    state = self.engineer.update(snap)
                    # The race plan followed and the practice data run, for every page: always there,
                    # null when there is none (the Engineer puts them in its state).
                    state.setdefault("baseline", None)
                    state.setdefault("data_run", None)
                    state.setdefault("data_run_sessions", None)
                    state.setdefault("rain_check", None)
                    self._note_session(snap, state)        # the car and track, for the race plan's addresses
                    # The race plan's brief in practice, qualifying and warm-up (Main's card, Bernie's brief).
                    try:
                        state["race_brief"] = self._brief_state(snap, state)
                    except Exception:                      # noqa: BLE001 - no brief rather than a stopped loop
                        state["race_brief"] = None
                    # Track Guide Mode's own update (state["track_guide"]: None in race engineer mode).
                    try:
                        self._guide_tick(snap, state)
                    except Exception:                      # noqa: BLE001 - no guide rather than a stopped loop
                        state["track_guide"] = getattr(self, "_guide_shown", None)
                    # How many saved plans Execute Race Plan would list now: Main hides its button at 0.
                    state["saved_plans"] = self._plans_shown(in_pass=True)
                    if snap.finished:
                        # The flag + RESULTS_AFTER_S: the race goes on the pending list for its results file.
                        self._over_at = self._over_at or started
                        if started - self._over_at > RESULTS_AFTER_S:
                            self._queue_results()
                            self._over_at = float("inf")
                    if isinstance(state.get("stops"), dict):
                        state["stops"]["check"] = self.results.summary()
                        if self.backfill is not None:      # Learn from past races: the pass under way or the last
                            learnt = state["stops"].get("learnt")
                            state["stops"]["learnt"] = {**(learnt or {}), "backfill": self.backfill.status()}
                    if hasattr(self.source, "follow"):     # the simulated driver obeys the locked plan
                        self.source.follow(self.engineer.orders)
                    if hasattr(self.source, "advise"):     # ... and, in a team race, the recommended stop
                        # (and with --follow-calls, the crossover's change of tyres: see Simulator.advise)
                        self.source.advise(state.get("next_stop"), crossover=state.get("crossover"))
                    state["session"]["track_rev"] = self._track_rev
                    state["server_time"] = time.time()
                    self._log_where(snap, state)
                    # The stop's own moments for the radio log: the game's estimate at the pit entry and at
                    # each change in the pit lane, the rejoin at each point, the place at the pit exit.
                    for ev in self.engineer.pit_events:
                        self.radio_log.event("pit", None, **ev)
                    self.engineer.pit_events.clear()
                    self._log_limits()
                    # Ask Bernie first: the plan worked out, said, lapsed. A plan handed to the voice now
                    # is ahead of this update's calls, and while it is still worked out the routine calls
                    # wait for it (_speak), so none starts that the plan would cut off.
                    self._bernie_tick()
                    self._speak(snap, state)
                    state["voice"] = self.speaker.status()
                    state["claude"] = self.claude_state()
                    state["bernie"] = self.bernie_state()
                    with self.lock:
                        self.state_json = json.dumps(state).encode()
                        self.summary_json = json.dumps(
                            {"race": self.engineer.summary(state), "plans": state["plans"], "call": state["call"]},
                            default=str).encode()
                        self.laps_json = json.dumps(self.engineer.lap_log).encode()
                    self.error = self.waiting = None
                    self._live = True
                    if snap.finished and self.restart:
                        finished_at = finished_at or started
                        if started - finished_at > 20:
                            finished_at = None
                            self._start_session()
                except SourceNotReady as exc:
                    self._wait(str(exc))
                except Exception as exc:          # keep serving the last good state, marked as stopped
                    self._show_error(exc)
                try:
                    self._book_tick()             # the stand book: lane samples handed on, saved when not live
                except Exception:                 # noqa: BLE001 - never stop the app over it
                    traceback.print_exc()
            self.first_pass.set()             # round once: a trial start may now say it is up
            time.sleep(max(0.0, self.period - (time.monotonic() - started)))

    def _speak(self, snap, state: dict) -> None:
        """Once an update, after the engineer's: every call of this update handed to the voice, in
        order (traffic, the radio, the pit calls), with the voice told where the car is. While Ask
        Bernie works its plan out (bernie.AskBernie.answering, at most CLAUDE_WAIT_S), the routine calls
        wait (QUIET_WHY): the radio's held calls and the pit calls' info lines wait where they are, the
        lap time at the line here (_hold_quiet); the safety calls go as ever. Once the plan is said,
        each held call goes if still true and fresh, else it is dropped (never said late)."""
        hold = self._quiet_now()
        # Where the car is, for the voice: a box call still waiting once the car has reached
        # the pit entry it was for, or a countdown line once its lap is over, is dropped
        # unsaid (voice.over(), pitcalls.call_until).
        set_moment = getattr(self.speaker, "set_moment", None)
        if set_moment is not None:
            set_moment(car_moment(state))
        # Faster cars behind and blue flags: their own level, between the pit calls and the gaps.
        # Made first, so an info call does not go in the same update and wait behind one.
        # While an urgent line is being said or waits, they are held (a call made then would
        # wait behind it and be dropped as stale): made after it, if still true.
        # The slower classes ahead are at the info level, made only with the voice free and
        # the radio's pause after its last info call over (Radio.spacing).
        spaced = getattr(self.radio, "spacing", lambda now=None: False)(snap.elapsed_s)
        urgent_busy = getattr(self.speaker, "urgent_busy", lambda: False)()
        state["traffic"] = self.traffic.update(snap, state, self.engineer.profile,
                                               voice_free=self.speaker.free(), info_spaced=spaced,
                                               urgent_busy=urgent_busy)
        # The calls held while Ask Bernie answered: said now the voice is free, if still fresh.
        released = self._release_quiet(hold, free=self.speaker.free() and not self.traffic.calls)
        # The radio next: it says whether a car is close (state["radio"]["busy"]), and while one
        # is, the info calls wait (the radio's and the pit calls' own). The info calls are handed
        # to the voice only when it is free, so each is said at once with the figures it was
        # worded from (radio.py, pitcalls.py).
        free = self.speaker.free() and not self.traffic.calls and not released
        self.radio.note_laps(snap)
        held = {"hold_why": hold} if hold else {}    # (only then: the parts the tests stand in for take no more)
        state["radio"] = self.radio.update(snap, state, self.engineer.lap_log, voice_free=free, **held)
        radio_info = any(c.priority == INFO and not self._quiet_holds(c, hold) for c in self.radio.calls)
        pit = self.calls.update(state, voice_free=free and not radio_info, speaker_free=free, **held)
        if any(getattr(w, "urgent", True) for w in pit):
            # An urgent call goes now: a held radio call handed over this update waits for the
            # next free moment instead (behind the urgent call it would be dropped as stale).
            getattr(self.radio, "hold_back", lambda why: False)("a pit call goes first")
            getattr(self.traffic, "hold_back", lambda why: False)("pit")   # ... the slower cars too
        guide = guide_mode(self)               # Track Guide Mode: most of these are stopped at _say's gate
        for words in pit:
            urgent = getattr(words, "urgent", True)
            ok = self._say(words, src="pit", urgent=urgent, stale_s=getattr(words, "stale_s", None),
                           until=getattr(words, "until", None))
            if not urgent and (ok or not guide):   # one info call at a time: the radio's wait for it
                self.radio.spoke(words)            # (never for a line Track Guide Mode did not say)
        for words in self.radio.calls:
            if self._quiet_holds(words, hold):     # the lap time at the line: after Bernie's plan
                self._hold_quiet(words, src="radio")
                continue
            self._say(words, src="radio", urgent=False, priority=words.priority, stale_s=words.stale_s,
                      tag=words.tag)
        for words in self.traffic.calls:
            ok = self._say(words, src="traffic", urgent=False, priority=words.priority, stale_s=words.stale_s,
                           tag=words.tag)
            if words.priority == INFO and (ok or not guide):   # the slower cars ahead: the radio's next info
                self.radio.spoke(words)        # call waits for it, as for a pit call's info line
        if guide:
            # Track Guide Mode: its own lines after the pit calls, and its lines made ahead for the
            # Piper voice in place of the traffic and hazard lines, which are never said in it.
            self._guide_speak()
            self.speaker.precache(self._guide_phrases())
            return
        # (and the stopped or slow car ahead: said at once or not at all, hazards.py; iRacing's car off the
        # track ahead, yellows.py, only where it can be said: state["off_ahead"] None in Le Mans Ultimate)
        off_ahead = yellows.off_phrases() if state.get("off_ahead") is not None else ()
        self.speaker.precache(tuple(self.traffic.phrases()) + hazards.phrases() + off_ahead)

    def _quiet_now(self) -> str | None:
        """QUIET_WHY while Ask Bernie works its plan out (bernie.AskBernie.answering), else None. When
        it ends, a "bernie" line in the radio log: "quiet" with how long the routine calls waited
        ("held_s") and why it ended ("ended": "plan said", the plan or the app's own handed to the voice;
        "20 s up", still checking at CLAUDE_WAIT_S; "no plan", nothing to offer, switched off or reset)."""
        b = self.bernie
        on = bool(getattr(b, "answering", lambda: False)())
        now = getattr(b, "clock", time.monotonic)()
        since = self._quiet_since
        if on and since is None:
            self._quiet_since = now
        elif not on and since is not None:
            self._quiet_since = None
            phase = getattr(b, "phase", None)
            ended = "20 s up" if phase == "checking" else "plan said" if phase == "offered" else "no plan"
            self._bernie_log("quiet", held_s=round(now - since, 1), ended=ended)
        return bernie.QUIET_WHY if on else None

    @staticmethod
    def _quiet_holds(call, hold: str | None) -> bool:
        """A radio call made as it is said (the lap time at the line) that waits for Ask Bernie's plan:
        an info call while it is worked out, but for an incident's or the track limits'."""
        return bool(hold) and getattr(call, "priority", None) == INFO and getattr(call, "tag", None) not in SAFETY_TAGS

    def _hold_quiet(self, call, *, src: str) -> None:
        """Keep `call` until Ask Bernie's plan has been said: it goes then if it is still within its
        freshness (its stale_s, else the voice's STALE_S, from now), else it is dropped."""
        fresh = call.stale_s if getattr(call, "stale_s", None) is not None else VOICE_STALE_S
        self._quiet_held.append({"call": call, "src": src, "at": self.bernie.clock(), "fresh_s": float(fresh)})
        cid = getattr(call, "cid", None)
        if cid is not None:
            self.radio_log.event("held", cid, why=bernie.QUIET_WHY)

    def _release_quiet(self, hold: str | None, free: bool) -> bool:
        """The calls held while Ask Bernie answered (_hold_quiet): one too old is dropped (while it
        still answers too); once it has answered and the voice is free (the plan said), the rest go,
        each with only what is left of its freshness to wait in the voice's queue. True when any went."""
        if not self._quiet_held:
            return False
        now = self.bernie.clock()
        keep, went = [], False
        for h in self._quiet_held:
            left = h["fresh_s"] - (now - h["at"])
            if left <= 0:
                self.radio_log.event("dropped", getattr(h["call"], "cid", None),
                                     why="too old after Ask Bernie" if not hold else "too old: Ask Bernie answering")
                continue
            if hold or not free:
                keep.append(h)
                continue
            c = h["call"]
            if self._say(c, src=h["src"], urgent=False, priority=c.priority, stale_s=left, tag=c.tag):
                went = True
                spoke = getattr(self.radio, "spoke", None)
                if spoke is not None:
                    spoke(c)                    # the radio's next info call waits for it
        self._quiet_held = keep
        return went

    def session_live(self) -> bool:
        """A session is on the screens (a game's, or the demo race): the update cards and panel
        (/setup) and the start window's update buttons stay hidden, and /api/update says only that it is
        hidden. /api/health "live"."""
        return self._live and self.waiting is None

    def live_game(self) -> bool:
        """Connected to a live game (not the demo race): part of the updater's game gate, so nothing
        is checked, fetched or installed during it."""
        return self.session_live() and not type(self.source).__module__.endswith("simulator")

    def exit_app(self) -> None:
        """Close this race engineer straight away (Install now and Go back hand over to the updater,
        which waits for this process to end). The game's volume goes back and the radio log closes."""
        try:
            self.close()
        finally:
            os._exit(0)

    def update_hidden(self) -> bool:
        """Updates are garage-only: hidden while a session is live or a game runs."""
        if self.session_live():
            return True
        try:
            return bool(self.updater.gate())
        except Exception:                        # noqa: BLE001 - unknown: hide
            return True

    def update_info(self, client_ip) -> dict:
        """GET /api/update: the Updater's status, and whether this client may press its buttons
        (this PC only). While a session is live or a game runs: only {"hidden": true}."""
        can = is_loopback(client_ip)
        if self.updater is None:
            return {"hidden": True, "kind": "none", "can_act": can}
        if self.update_hidden():
            return {"hidden": True, "can_act": can}
        return {**self.updater.status(), "hidden": False, "can_act": can}

    def update_health(self) -> dict | None:
        """/api/health "update": the short status, or None while hidden or with no updater."""
        if self.updater is None or self.update_hidden():
            return None
        st = self.updater.status()
        return {k: st.get(k) for k in UPDATE_HEALTH}

    def update_post(self, client_ip, headers, read_body, port: int) -> tuple[int, dict]:
        """POST /api/update {"action": "check" | "download" | "install" | "skip" | "mode" | "card" |
        "dismiss" | "go_back", plus "mode", "choice", "card" or "version" where the action takes one}.
        The same rules as the Claude key: this PC only, JSON only, from this app's own page only, at
        most 1 KB. Refused while a session is live or a game runs."""
        def reply(status: int, message: str, ok: bool = False) -> tuple[int, dict]:
            return status, {"ok": ok, "message": message, "update": self.update_info(client_ip)}

        if not is_loopback(client_ip):
            return reply(403, UPDATE_NOT_HERE)
        ctype = (headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            return reply(415, "Send JSON (Content-Type: application/json)")
        origin = headers.get("Origin")
        if origin is not None and origin not in allowed_origins(port):
            return reply(403, "Updates are only changed from the race engineer's own page")
        try:
            length = int(headers.get("Content-Length") or "")
        except ValueError:
            return reply(411, "Content-Length needed")
        if length < 0 or length > UPDATE_BODY_MAX:
            return reply(413, "Too much data")
        try:
            body = json.loads(read_body(length))
        except (ValueError, UnicodeDecodeError):
            body = None
        action = body.get("action") if isinstance(body, dict) else None
        if action not in UPDATE_ACTIONS:
            return reply(400, "action must be one of " + ", ".join(UPDATE_ACTIONS))
        method, field = UPDATE_ACTIONS[action]
        extra = set(body) - {"action"} - ({field} if field else set())
        if extra:
            return reply(400, f"unknown field {sorted(extra)[0]}")
        value = body.get(field) if field else None
        if field and field != "version" and not isinstance(value, str):
            return reply(400, f"{action} needs {field}")
        if field == "version" and value is not None and not isinstance(value, str):
            return reply(400, "version must be text")
        if self.updater is None:
            return reply(404, "Updates are not available here")
        if self.update_hidden():
            return reply(409, CLOSE_GAME)
        try:
            ok, message = getattr(self.updater, method)(*([value] if field else []))
        except Exception as exc:                 # noqa: BLE001 - the updater must never stop the app
            return reply(500, f"Something went wrong ({type(exc).__name__})")
        return reply(200 if ok else 409, message, ok=ok)

    def _log_limits(self) -> None:
        """The game's raw track limits figures, each time one changes (limits.py), as "limits" lines
        in the radio log: the first live session shows what Le Mans Ultimate really sends. They do not
        open the log (it still opens at its first call, so a session spent in the menus leaves none):
        until then the changes wait in limits.py, and the first line written has the figures as they
        are when the log opens (the changes before it are not written: they would carry its time)."""
        limits = getattr(self.engineer, "limits", None)
        log = self.radio_log
        if limits is None or log.path is None:
            return
        events = limits.take_events()
        if getattr(self, "_limits_log", None) is not log:
            events = events[-1:]                  # the first in this log: the figures as they are now
            self._limits_log = log
        for ev in events:
            log.event("limits", None, **ev)

    def _voice_event(self, line, status: str, info: dict) -> None:
        """A voice's report on a line: to the radio log (_voice_event), to the pit calls, which
        count a rejoin as heard only once the voice starts it and say a call the voice lost (cut off
        or dropped unsaid: voice.lost_line) again once if still true (PitCalls.voice_event), to the
        radio, which does the same for its own calls (Radio.voice_event), and to the traffic calls,
        for which a call dropped unsaid is due again, once (Traffic.voice_event). Called
        with the voice's lock held: nothing here calls back into the voice. The ducker only queues it."""
        ducker = getattr(self, "ducker", None)
        if ducker is not None:
            ducker.voice_event(getattr(line, "id", None), status)
        _voice_event(line, status, info)
        b = getattr(self, "bernie", None)
        if b is not None:
            b.voice_event(getattr(line, "cid", None), status)    # the plan said: the 15 s to lock start
        # Only a line of this session's radio log: the Piper helper reports the last session's lines
        # dropped for the new one a moment later, and their numbers could be this session's.
        mine = getattr(line, "owner", None) is getattr(self, "radio_log", None)
        why = (info or {}).get("why")
        calls = getattr(self, "calls", None)
        if calls is not None:
            try:                                 # (lost: said again once if still true, this session's only)
                calls.voice_event(getattr(line, "cid", None), status, why, ours=mine)
            except Exception:                    # noqa: BLE001 - a report must never stop the voice
                pass
        radio = getattr(self, "radio", None)
        if radio is not None and mine and hasattr(radio, "voice_event"):
            try:                                 # a radio call cut off or dropped: said again once if still true
                radio.voice_event(getattr(line, "cid", None), status, why)
            except Exception:                    # noqa: BLE001
                pass
        traffic = getattr(self, "traffic", None)
        if traffic is not None and status == "dropped" and mine:
            try:                                 # a traffic call dropped unsaid: its step is due again
                traffic.voice_event(getattr(line, "cid", None), status, why)
            except Exception:                    # noqa: BLE001
                pass

    def _log_where(self, snap, state: dict) -> None:
        """The session is live: the radio log may be written (from its first call, next to the lap
        log, with the same stamp), and where the session is now goes on each of its lines."""
        eng, track = self.engineer, snap.track_name

        def opener():
            path = eng.session_file(track, "-radio")
            if path is None:
                return None, None
            return path, {"track": track, "game": (snap.extra or {}).get("game"),
                          "session_kind": session_kind(snap.extra),
                          "lap_log": path.name.replace("-radio", ""), "started": time.strftime("%Y-%m-%d %H:%M:%S")}
        self.radio_log.live(opener)
        me = next((c for c in snap.cars if c.id == snap.player_id), None)
        self.radio_log.at(snap.elapsed_s, (state.get("player") or {}).get("lap"), me.lap_frac if me else None)

    def _say(self, words, *, src: str, urgent: bool, even_if_off: bool = False, priority: int | None = None,
             stale_s: float | None = None, tag: str | None = None, worded_at: float | None = None,
             repeat: bool = False, until: dict | None = None) -> bool:
        """Hand a call to the voice, with its number for the radio log (made here if the call did not
        come with one: the traffic calls, the keys' reports; a traffic call keeps it, so it hears when
        the voice drops it: Traffic.voice_event). `worded_at`: when its figures were read (the repeat
        key: those of the call it repeats, so its data age is honest). `until`: the moment the call
        stops being true in the voice's queue (pitcalls.call_until).
        With iRacing's pits closed under a caution, Ask Bernie's answer and the keys' words never say
        "box" (pitcalls.closed_words: "Pits closed. Stop when they open."); the pit calls hold their
        own (pitcalls.PitCalls._pits_closed).
        Track Guide Mode's one gate is here (guide_pass): only the guide's own lines, the limiter's,
        the damage warnings in their short words, the voice key and the voice test are said. Any
        other line stops here, after it has its number: the radio log has it as made and dropped
        (why GUIDE_BLOCKED), the voice never sees it (so no "Last call:", no voice report and nothing
        said again), and False is returned."""
        if src in ("bernie", "key") and self._pits_closed_now():
            text = closed_words(words)
            if text != str(words):
                if getattr(words, "cid", None) is not None:      # made with its box words: the log says so
                    self.radio_log.event("reworded", words.cid, words=text, why="pits closed")
                words = Call(text, urgent=words.urgent, stale_s=words.stale_s, cid=words.cid,
                             worded_at=words.worded_at, figures=words.figures, until=words.until,
                             kind=getattr(words, "kind", None), short=getattr(words, "short", None)) \
                    if isinstance(words, Call) else text
        log = self.radio_log
        cid = getattr(words, "cid", None)
        if cid is None:
            cid = log.new_id()
            log.event("made", cid, src=src, tag=tag, priority=priority if priority is not None else 2 if urgent else 0,
                      words=str(words), figures=getattr(words, "figures", None), repeat=repeat or None)
            if src == "traffic" and hasattr(words, "__dict__"):
                words.cid = cid
        if guide_mode(self):
            through, short = guide_pass(words, src, even_if_off)
            if not through:
                log.event("dropped", cid, why=GUIDE_BLOCKED)
                return False
            if short is not None:
                # A puncture, a lost part or a failed tyre: the warning and "Box this lap." alone.
                log.event("reworded", cid, words=short, why=GUIDE_BLOCKED)
                words = Call(short, urgent=getattr(words, "urgent", urgent), stale_s=getattr(words, "stale_s", None),
                             cid=cid, worded_at=getattr(words, "worded_at", None),
                             figures=getattr(words, "figures", None), until=getattr(words, "until", None),
                             kind=getattr(words, "kind", None), short=short)
        worded_at = getattr(words, "worded_at", None) or worded_at or time.time()
        kw = {"until": until} if until is not None else {}
        ok = self.speaker.say(words, urgent=urgent, even_if_off=even_if_off, priority=priority, stale_s=stale_s,
                              tag=tag, cid=cid, worded_at=worded_at, owner=log, **kw)
        if not ok:
            log.event("dropped", cid, why="voice off")
        elif src == GUIDE_SRC and not repeat:
            self._guide_said = str(words)        # the repeat key's line in Track Guide Mode
        return ok

    def _pits_closed_now(self) -> bool:
        """The latest update has iRacing's pits closed under a caution (state["session"]["pits_closed"])."""
        st = getattr(getattr(self, "engineer", None), "_last_state", None) or {}
        return (st.get("session") or {}).get("pits_closed") is True

    def _show_error(self, exc: Exception) -> None:
        error = f"{type(exc).__name__}: {exc}"
        if error != self._last_printed:       # once per distinct error, so the console is not flooded
            self._last_printed = error
            traceback.print_exc()
            self._error_kept = self._keep_error(exc)
        self.error = error
        with self.lock:
            try:
                last = json.loads(self.state_json)
                last["error"] = error         # the pages show "Data stopped" while this is set
                last["error_log"] = getattr(self, "_error_kept", None)   # ... and where its details are
                self.state_json = json.dumps(last).encode()
            except ValueError:
                pass

    def _keep_error(self, exc: Exception) -> str | None:
        """An error the poll loop caught, written to errors.log in the log folder: the time, the
        version, the track and session, and where in the code it was raised. Returns the file's name
        for the pages, None when nothing was written (no log folder, or it could not be written).

        Why: on 18 December the app went dark for a whole qualifying session and the only copy of
        the details was in a window that had been closed, so the fault had to be hunted for by hand.
        File names only, never whole paths (a path would name the user's folder), and nothing from
        the game's data: no driver or team is ever written here. Kept small: past ERRORS_MAX_BYTES
        the older half is dropped."""
        if not self.log_dir:
            return None
        try:
            sid = getattr(getattr(self, "source", None), "session_id", None)
            key = sid[0] if isinstance(sid, tuple) and sid and isinstance(sid[0], tuple) else ()
            track = key[0] if len(key) > 0 and isinstance(key[0], str) else "?"
            session = f"{key[1]} ({session_kind({'session': key[1]})})" if len(key) > 1 and isinstance(key[1], int) else "?"
            lines = [f"--- {time.strftime('%Y-%m-%d %H:%M:%S')}  version {__version__}  "
                     f"source {type(getattr(self, 'source', None)).__name__}  track {track}  session {session}",
                     f"{type(exc).__name__}: {exc}"]
            for f in traceback.extract_tb(exc.__traceback__):
                lines.append(f"  {Path(f.filename).name}:{f.lineno} in {f.name}: {f.line}")
            folder = Path(self.log_dir)
            folder.mkdir(parents=True, exist_ok=True)
            # The game's data for the last few updates, names removed, so the fault can be run again.
            data = debuglog.save_error_data(folder, list(getattr(self, "_recent", ())), lines[1], __version__)
            if data:
                lines.append(f"  data: {data}")
            path = folder / ERRORS_FILE
            old = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
            if len(old.encode("utf-8")) > ERRORS_MAX_BYTES:
                old = old[len(old) // 2:]
                old = old[old.find("\n--- ") + 1:] if "\n--- " in old else ""
            path.write_text(old + "\n".join(lines) + "\n", encoding="utf-8")
            return ERRORS_FILE
        except Exception:                        # noqa: BLE001 - keeping the note must never stop the loop
            return None

    def _duck_note(self, what: str, **fields) -> None:
        """The ducker's news (its own thread): to the radio log, as a line with no call
        ("event": "duck"), and to the console when it matters to the driver."""
        self.radio_log.event("duck", None, what=what, **fields)
        if what == "off":
            print(f"Game volume during calls: off for this run (Windows said no: {fields.get('why')})")
        elif what == "restored":
            print("Game volume: put back to where it was (the last run stopped part way through a call)")

    def close(self) -> None:
        """The app stops: the game's volume goes back at once, a data run still on is ended and
        written to the car book (_close_run), and the radio log gets its "end" line."""
        self._closing = True
        ducker = getattr(self, "ducker", None)
        if ducker is not None:
            ducker.close()
        results = getattr(self, "results", None)
        if results is not None:
            results.stop()
        backfill, book = getattr(self, "backfill", None), getattr(self, "book", None)
        if backfill is not None:
            backfill.stop()
        if book is not None:
            book.save_if_dirty()
        self._close_run()                        # a data run still on: what it measured goes to the car book
        self.radio_log.close()

    def _close_run(self, wait_s: float | None = None) -> None:
        """On the way out: the Engineer done with (engineer_done: a data run still on is ended and
        its figures written to the car book), with the update loop held so it is not in the middle
        of an update (it waits at most `wait_s`, CLOSE_WAIT_S when None, for the pass under way,
        then goes on all the same: the way out never hangs). Never raises."""
        lock = getattr(self, "_loop_lock", None)
        held = False
        try:
            wait = CLOSE_WAIT_S if wait_s is None else wait_s
            held = bool(lock.acquire(timeout=max(0.0, wait))) if lock is not None else False
        except Exception:                        # noqa: BLE001 - the save goes on without the loop held
            held = False
        try:
            engineer_done(getattr(self, "engineer", None))
        finally:
            if held:
                lock.release()

    def console_close(self) -> None:
        """The console window is being closed (or Windows logs off or shuts down): called by
        ducking.watch_console_close on a thread of Windows' own, and Windows ends the process a few
        seconds later (closing the window is the usual way to stop the packaged app, and never
        reaches close()). What matters, in order, each step never stopping the next: the game's
        volume back first, then a data run still on ended and written to the car book (_close_run,
        the update loop held and stopped), then the radio log closed. The results reader and Learn
        from past races are left: Windows ends them with the process."""
        self._closing = True
        ducker = getattr(self, "ducker", None)
        steps = ((ducker.close if ducker is not None else None), self._close_run,
                 getattr(getattr(self, "radio_log", None), "close", None))
        for step in steps:
            if step is None:
                continue
            try:
                step()
            except Exception:                    # noqa: BLE001 - the window is closing whatever happens
                traceback.print_exc()

    def start(self) -> None:
        ducker = getattr(self, "ducker", None)
        if ducker is not None:
            ducker.start()                  # its own thread: puts back a volume left lowered last time
        if self.speaker.on:
            self.speaker.warm()                  # load the Piper voice now, before the first call
        threading.Thread(target=self.run_forever, daemon=True).start()
        self.results.start()                     # the results files: a pass now, then every 10 s
        if self.backfill is not None and not type(self.source).__module__.endswith("simulator"):
            # A new book: past races read once by itself, when no game runs (never for the demo race).
            self.backfill.start_first_run()
        ks = self.key_settings
        if ks and ks.get("on"):
            self.keys = keys.KeyWatcher(ks["bind"], self.key_action, game_only=ks.get("game_only", True))
            self.keys.start()

    def choose_keys(self) -> dict:
        """{"A": "Shift+[", ...}: the keys that lock each plan, for the spoken question. Empty when off."""
        ks = self.key_settings
        if not ks or not ks.get("on") or sys.platform != "win32":
            return {}
        return {pid: ks["bind"][a] for a, pid in keys.PLAN_IDS.items() if ks["bind"].get(a)}

    def keys_status(self) -> dict:
        if self.keys is None:
            return {"on": False, "problem": None if not self.key_settings or not self.key_settings.get("on")
                    else "not started", "keys": {}}
        return self.keys.status()

    def stop_words(self) -> str:
        """The current stop instructions, for the repeat key: while a stop is coming within 5 laps or
        the car is in the pits for it, the countdown call for now (state["next_stop"]["countdown"]:
        "Box in 3 laps. Energy to 100 percent, 30 laps. Fuel ratio 0.82. 82 litres. All New
        Mediums.", "In the pits. ..."); in a practice data run's garage, the run's garage line (what
        to set; "That was the garage, not a pit stop." alone gets the load to set added). "" otherwise,
        or with no fresh update (then the last thing said is repeated). In a data run's first stint,
        until the countdown takes over (5 laps before the stop): the latest of its out-lap check ("The
        car reads virtual energy 100 percent. Fuel ratio 0.60. 60 litres. ...", with the lap to box
        on when that was said after it: "... The fuel runs out first. Box at the end of lap 14.") and
        its ratio line
        ("This car needs fuel ratio 0.82. You are on 0.60: ... Set 0.82 at the stop. All New
        Mediums."). Otherwise, in practice, qualifying or warm-up with a race plan for this track
        and class (state["race_brief"]): the short brief, "Race plan: ELMS Super 60 Spa. Race start:
        virtual energy 100 percent, 19 laps. Fuel ratio 0.92. You should see 92 litres. Box lap 17."."""
        st = self.engineer._last_state or {}
        if self.waiting or not st or not self._fresh():
            return ""
        card = (st.get("next_stop") or {}).get("countdown") or {}
        if card.get("words"):
            return card["words"]
        run = st.get("data_run") or {}
        if run.get("phase") == "garage" and (st.get("player") or {}).get("in_pit"):
            lines = [x for x in ((st.get("data_run_calls") or {}).get("lines") or [])
                     if str(x.get("key") or "").startswith(("datarun_start", "datarun_garage")) and x.get("text")]
            if lines:
                said = lines[-1]["text"]
                # "That was the garage, not a pit stop." alone (the load had not changed since the
                # start line): the load still to set goes with it, so the key always says what to set.
                if said.strip() == datarun.GARAGE_WORDS:
                    said = f"{said.strip()} {datarun.load_words(run.get('start') or {})}".strip()
                return said
        if run.get("phase") in ("run1", "box"):
            # The out-lap check (what the car reads), then the ratio line once it is said, until the
            # stop's countdown (above) takes over. A stop brought forward ("datarun_moved") is the
            # newest box lap, so the key says that, never the out-lap check's older lap.
            lines = [x for x in ((st.get("data_run_calls") or {}).get("lines") or [])
                     if (x.get("key") == "datarun_ratio"
                         or str(x.get("key") or "").startswith(("datarun_seen", "datarun_plan", "datarun_moved")))
                     and x.get("text")]
            if lines:
                said = lines[-1]["text"]
                if str(lines[-1].get("key")).startswith("datarun_plan") and len(lines) > 1 \
                        and str(lines[-2].get("key")).startswith("datarun_seen"):
                    # The lap to box on, said after the out-lap check: the two together.
                    said = f"{lines[-2]['text']} {said}"
                return said
        # Practice, qualifying and warm-up with a race plan for here: the short brief, the start
        # load and the box laps (pitcalls.brief_short_words).
        return brief_short_words(st.get("race_brief"))

    def key_action(self, action: str) -> tuple[bool, str]:
        """A key (or POST /api/key) asked for `action` (keys.ACTIONS). Does it and says so, briefly:
        "Plan B locked. Box lap 32." Returns (done, the words said).
        In Track Guide Mode only two keys do anything: the voice key as ever, and the repeat key,
        which says the guide's last line again (nothing when she has said none yet). Every other
        key says nothing, locks nothing and asks Claude nothing: (False, "")."""
        if guide_mode(self) and action != "voice":
            if action != "repeat":
                return False, ""
            last = getattr(self, "_guide_said", None)
            if not last:
                return False, ""
            # (Never the voice's own last line: that may be the limiter's or a damage call.)
            self._say(last, src=GUIDE_SRC, urgent=False, priority=INFO, tag=trackguide.TAG, repeat=True)
            return True, last
        eng = self.engineer
        if action == "ask":
            return self.ask_bernie("key")
        if action == "repeat":
            # While a stop is coming (5 laps out to the pit exit), a practice data run waits in the
            # garage or has said its ratio line in the first stint: what to do now (stop_words).
            # Otherwise the last thing said.
            now_words = self.stop_words()
            if now_words:
                self._say(now_words, src="key", urgent=True)
                return True, now_words
            last, at = self.speaker.last, self.speaker.last_worded_at
            words = last or "Nothing said yet."
            # The data age of a repeat is that of the call it repeats (its figures are as old).
            self._say(words, src="key", urgent=True, worded_at=at if last else None, repeat=bool(last))
            return bool(last), words
        if action == "voice":
            self.speaker.on = not self.speaker.on
            words = "Voice on." if self.speaker.on else "Voice off."
            if self.speaker.on:
                self.speaker.warm()
            elif getattr(self, "ducker", None) is not None:
                self.ducker.release()            # the game back up now ("Voice off." lowers it once more)
            self._say(words, src="key", urgent=True, even_if_off=True)
            return True, words
        if action == "plans":
            st = eng._last_state or {}
            plans = st.get("plans") or []
            if self.waiting or not plans:
                words = "No plans yet."
            else:
                lap = (st.get("player") or {}).get("lap", 0)
                words = pitcalls_plans_words(plans, st.get("call"), lap, self.choose_keys())
                if st.get("guide"):
                    gkey = st["guide"].get("key")
                    pid = next((p["id"] for p in plans if p.get("key") == gkey), None)
                    # The race plan (or the data run's) followed with nothing locked is not a lock.
                    head = "Race plan followed. " if gkey == "raceplan" else "Data run. " if gkey == "datarun" else \
                        f"Plan {pid} is locked. " if pid else "A plan is locked. "
                    words = words.replace("Plans ready. ", head, 1)
            self._say(words, src="key", urgent=True)
            return bool(plans), words
        if action in ("tyres", "temps"):         # the tyre report, the track and air temperatures (radio.py)
            words = self.radio.report(action) if not self.waiting else "No data yet."
            self._say(words, src="key", urgent=True)
            return not self.waiting, words
        if action in LAP_KEYS:                   # the pace, sectors, consistency, track limits: as they are now
            st = eng._last_state or {}
            figs = None
            if self.waiting or not st or not self._fresh():
                words = "No data yet."           # never the figures of an old update
            else:
                words, figs = self.radio.lap_report(action, st, list(eng.lap_log))
            # As the gaps key: its own level, dropped rather than said more than LIVE_STALE_S late.
            self._say(Call(words, urgent=False, stale_s=voice.LIVE_STALE_S, figures=figs, worded_at=time.time()),
                      src="key", urgent=False, priority=voice.TRAFFIC, stale_s=voice.LIVE_STALE_S,
                      tag=LAP_KEYS[action])
            return words != "No data yet.", words
        if action == "gaps":                     # the gaps ahead and behind in the class, as they are now
            st = eng._last_state or {}
            figs = None
            if self.waiting or not st or not self._fresh():
                # No update with the car just now (between sessions, the car not in the data): the
                # gaps are not known, and old ones are never said as if they were.
                words = "No data yet."
            elif (st.get("player") or {}).get("in_pit") and (st.get("session") or {}).get("race", True):
                # In the pit lane the race order means little: where the car comes out instead. (Not
                # outside a race, where the gaps are best-lap differences, the same in the pits.)
                multi = len({c.get("cls") for c in st.get("cars") or []}) > 1
                pr = st.get("pit_rejoin") or {}
                out = out_place_words(pr, multi) if pr.get("place") is not None else ""
                words = f"In the pits. {out}" if out else "In the pits. Gaps not known until the pit exit."
                figs = {"pit_rejoin": {k: pr.get(k) for k in ("place", "class_place", "t_s", "phase")}}
            else:
                multi = len({c.get("cls") for c in st.get("cars") or []}) > 1
                rivals = eng._rivals                 # worked out afresh on the latest update
                words, figs = gaps_now_words(rivals, multi), {"gaps": gaps_figures(rivals), "lap": (st.get("player") or {}).get("lap")}
            # Its own level, between the pit calls and the info calls (voice.TRAFFIC): it never waits
            # behind a lap or tyre call and never holds up a box or rejoin call. LIVE_STALE_S: dropped
            # rather than said with old figures if it has to wait (the radio log says so).
            self._say(Call(words, urgent=False, stale_s=voice.LIVE_STALE_S, figures=figs, worded_at=time.time()),
                      src="key", urgent=False, priority=voice.TRAFFIC, stale_s=voice.LIVE_STALE_S, tag="gaps")
            return words != "No data yet.", words
        if action == "unlock":
            locked = eng._locked is not None
            eng.select_plan(None)
            words = "Plan unlocked." if locked else "No plan locked."
            self._say(words, src="key", urgent=True)
            return locked, words
        plan_id = keys.PLAN_IDS.get(action)
        if plan_id is None:
            return False, "unknown action"
        name = {"U": "Undercut", "D": "Cover"}.get(plan_id, f"Plan {plan_id}")
        on_offer = list(eng._shown_plans) + list(eng._shown_offers)
        chosen = next((p for p in on_offer if p.get("id") == plan_id), None)
        if self.waiting or not on_offer:
            words, done = "No plans yet.", False
        elif chosen is None:
            words, done = f"No {name} right now.", False
        else:
            stops = chosen.get("stops") or []
            stop = f"Box lap {stops[0]['lap']}." if stops and stops[0].get("lap") else "No stop."
            lk = eng._locked
            already = lk is not None and lk.get("key") == chosen.get("key")
            if already and chosen.get("key") in ("undercut", "cover"):
                # The same kind of plan on another car or another lap is a new lock, not "already".
                already = ((lk.get("target") or {}).get("id") == (chosen.get("target") or {}).get("id")
                           and lk.get("stop_lap") == (stops[0].get("lap") if stops else None))
            if not already:
                eng.select_plan(plan_id, chosen)      # the very plan said here, not one worked out after
            words, done = (f"{name} is locked already. {stop}" if already else f"{name} locked. {stop}"), True
        self._say(words, src="key", urgent=True)
        return done, words

    # -- Ask Bernie (bernie.py) ------------------------------------------------------------------------
    def claude_state(self) -> dict:
        """The state's "claude": the link's status (strategist.info) and its "Key loaded" tick. Never the key."""
        info = self.strategist.info()
        return dict(info, tick=bernie.key_tick(info))

    def bernie_state(self) -> dict:
        """The state's "bernie": the switch, the phase, the plan on offer and its countdown, whether
        Claude will answer, and the key's tick."""
        return dict(self.bernie.state(self._ask_lap()), key=bernie.key_tick(self.strategist.info()))

    def _ask_lap(self) -> int | None:
        """The lap in progress (Engineer.ask_lap): Ask Bernie's box words are said against it."""
        try:
            return self.engineer.ask_lap()
        except Exception:                            # noqa: BLE001 - no engineer yet, or no update
            return None

    def _bernie_log(self, what: str, **fields) -> None:
        self.radio_log.event("bernie", None, what=what, **fields)

    def ask_bernie(self, how: str = "key") -> tuple[bool, str]:
        """The Ask Bernie key (or the page's big button): "We are checking." and a new check, or the
        plan on offer locked. Off: nothing at all. A press while checking is ignored. In Track Guide
        Mode: nothing at all either (no word, no check, no call to Claude)."""
        if guide_mode(self):
            return False, ""
        b = self.bernie
        if not b.on:
            return False, bernie.OFF_WORDS                # off: the key does nothing, not even a word
        if b.offered() is None and (self.waiting or not self._fresh()):
            words = "No data yet."
            self._say(words, src="bernie", urgent=True, tag="bernie")
            return False, words
        got = b.press()
        for ev in b.take_events():                   # an offer that ran out before this press
            self._bernie_log(**ev)
        if got == "lock":
            return self.lock_bernie(how)
        if got == "ignored":
            self._bernie_log("ignored", how=how)
            return False, "Checking already."
        if got != "ask":
            return False, bernie.OFF_WORDS
        self._bernie_log("ask", how=how, claude=b.claude_ready())
        # While it is wet, the race plan followed is checked again by Claude too (claudecheck.RainCheck:
        # only with the link up and the plan followed; the engineer decides at its next update).
        rain = getattr(self.engineer, "rain", None)
        if rain is not None:
            rain.press()
        self._say(bernie.CHECKING_WORDS, src="bernie", urgent=True, tag="bernie")
        return True, bernie.CHECKING_WORDS

    def lock_bernie(self, how: str = "key") -> tuple[bool, str]:
        """Lock the plan on offer (a second press of the key, or "Lock this plan"): the usual lock, so
        the pit calls follow it. (False, why) when there is none open."""
        if guide_mode(self):
            return False, ""                     # Track Guide Mode: nothing is locked and nothing said
        plan = self.bernie.lock(how, self._ask_lap())
        missed = False
        for ev in self.bernie.take_events():
            self._bernie_log(**ev)
            missed = missed or ev.get("what") == "missed"
        if plan is None:
            if missed:                                   # its box lap went by: nothing locked
                self._say(bernie.MISSED_WORDS, src="bernie", urgent=True, tag="bernie")
                return False, bernie.MISSED_WORDS
            return False, "No plan on offer."
        self.engineer.select_plan(bernie.PLAN_ID, plan)
        a = plan["ask"]
        words = f"{bernie.LOCKED_WORDS} {a['box_words']}."      # as it stands now: "Box this lap" past the line
        self._bernie_log("lock", how=how, source=a.get("source"), box_lap=a.get("box_lap"))
        self._say(words, src="bernie", urgent=True, tag="bernie")
        return True, words

    def _bernie_tick(self) -> None:
        """Once an update: Ask Bernie's plan worked out (Claude's, or the app's own), said once, and an
        offer not locked in time lapsed without a word. All of it goes in the radio log."""
        got = self.bernie.tick(self.engineer)
        for ev in self.bernie.take_events():
            self._bernie_log(**ev)
        rain = getattr(self.engineer, "rain", None)
        for ev in (rain.take_events() if rain is not None else ()):     # the rain check: asked, kept, changed ...
            self._bernie_log(**ev)
        if not got:
            return
        plan = got.get("plan")
        log = self.radio_log
        if plan is None:
            self._bernie_log("answer", source="none", why=got.get("why"))
            self._say(got["words"], src="bernie", urgent=True, tag="bernie")
            return
        a = plan["ask"]
        figures = {k: a.get(k) for k in ("box_lap", "fuel_l", "fuel_ratio", "energy_to_pct", "corners", "repair",
                                         "repair_s", "stop_s", "lane_s", "stand_s", "stops_after", "next_stop_lap")}
        figures["rejoin"] = (a.get("rejoin") or {}).get("place")
        # The range of the place as the app works it out (never collapsed to one place), and Claude's
        # short reason for its choices (never said: only the headline is).
        figures["rejoin_lo"], figures["rejoin_hi"] = (a.get("rejoin") or {}).get("lo"), (a.get("rejoin") or {}).get("hi")
        figures["reason"] = a.get("reason")
        figures["vs_s"] = (a.get("compare") or {}).get("delta_s")
        self._bernie_log("answer", source=got["source"], why=got.get("why"), **figures)
        cid = log.new_id()
        now = time.time()
        log.event("made", cid, src="bernie", tag="bernie_plan", priority=2, words=got["words"], figures=figures,
                  worded_at=now)
        self.bernie.said(cid, True)               # before the voice can report it done
        if not self._say(Call(got["words"], urgent=True, cid=cid, worded_at=now), src="bernie", urgent=True,
                         tag="bernie_plan"):
            self.bernie.said(cid, False)          # not said (the voice is off): the 15 s start now

    def bernie_post(self, headers, read_body) -> tuple[int, dict]:
        """POST /api/bernie: {"action": "ask"} (the big button: as the key), {"action": "lock"} (Lock this
        plan) or {"on": true|false} (the switch, kept for the next start). From any page of this app (a
        pit screen on a tablet too), never from another web site: an Origin header must name this
        app's own address. At most 200 bytes."""
        origin = headers.get("Origin")
        if origin is not None and urlparse(origin).netloc.lower() != (headers.get("Host") or "").lower():
            return 403, {"ok": False, "error": "not from another web site"}
        try:
            length = int(headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 < length <= BERNIE_BODY_MAX:
            return 400, {"ok": False, "error": 'send {"action": "ask"}, {"action": "lock"} or {"on": true}'}
        try:
            body = json.loads(read_body(length))
        except (ValueError, UnicodeDecodeError):
            body = None
        if guide_mode(self):
            # Track Guide Mode: no check, no lock, and the switch stays off (nothing is saved).
            return 409, {"ok": False, "error": GUIDE_NO_BERNIE, "bernie": self.bernie_state()}
        if isinstance(body, dict) and set(body) == {"on"} and isinstance(body["on"], bool):
            self.bernie.set_on(body["on"])
            self._bernie_log("switch", on=body["on"])
            try:
                bernie.save_ask(self.settings_path, body["on"])
            except OSError as exc:
                print(f"Could not save the Ask Bernie choice in {self.settings_path}: {exc}")
            return 200, {"ok": True, "bernie": self.bernie_state()}
        action = body.get("action") if isinstance(body, dict) and set(body) == {"action"} else None
        if action not in ("ask", "lock"):
            return 400, {"ok": False, "error": 'send {"action": "ask"}, {"action": "lock"} or {"on": true}'}
        if not self.bernie.on:
            return 409, {"ok": False, "error": "Ask Bernie is off", "bernie": self.bernie_state()}
        if action == "lock":
            done, words = self.lock_bernie("button")
            if not done:
                error = "that stop has gone by" if words == bernie.MISSED_WORDS else "no plan on offer"
                return 409, {"ok": False, "error": error, "said": words, "bernie": self.bernie_state()}
        else:
            done, words = self.ask_bernie("button")
        return 200, {"ok": True, "done": done, "said": words, "bernie": self.bernie_state()}

    def _fresh(self) -> bool:
        """An update had the player's car just now (within GAPS_FRESH_S, or three updates): the keys
        that say live figures say nothing from an older one."""
        seen = getattr(self.engineer, "car_seen_at", None)
        return seen is not None and time.monotonic() - seen <= max(GAPS_FRESH_S, 3 * self.period)

    def set_voice(self, body: dict) -> tuple[int, dict]:
        """POST /api/voice: {"on": bool}, {"test": true}, {"engine": "piper"|"windows",
        "speaker": "p254", "speed": 0.85}, any of them together. Every value is checked first and
        nothing changes if one is wrong (400)."""
        if not isinstance(body, dict) or not body:
            return 400, {"error": "send on, test, engine, speaker or speed"}
        unknown = set(body) - {"on", "test", "engine", "speaker", "speed", "traffic"}
        if unknown:
            return 400, {"error": f"unknown field {sorted(unknown)[0]}"}
        if "on" in body and not isinstance(body["on"], bool):
            return 400, {"error": "on must be true or false"}
        if "traffic" in body and not isinstance(body["traffic"], bool):
            return 400, {"error": "traffic must be true or false"}
        if "test" in body and body["test"] is not True:
            return 400, {"error": "test must be true"}
        # A field that is sent must hold a value of the right kind: null, a list or an object is
        # refused like any other unknown value.
        chosen: dict = {}
        if "engine" in body:
            engine = body["engine"]
            if not isinstance(engine, str) or engine not in voice.ENGINES:
                return 400, {"error": "engine must be piper or windows"}
            if engine == "piper" and "piper" not in self.speaker.engines():
                return 400, {"error": f"Piper voice not available: {self.speaker.piper.reason}"}
            chosen["engine"] = engine
        if "speaker" in body:
            speaker = body["speaker"]
            if not isinstance(speaker, str) or (speaker not in voice.SPEAKERS and speaker != self.speaker.speaker):
                return 400, {"error": "speaker must be one of " + ", ".join(voice.SPEAKERS)}
            chosen["speaker"] = speaker
        if "speed" in body:
            speed = body["speed"]
            if isinstance(speed, bool) or not isinstance(speed, (int, float)) or not math.isfinite(speed) \
                    or not voice.SPEED_MIN <= speed <= voice.SPEED_MAX:
                return 400, {"error": f"speed must be a number from {voice.SPEED_MIN} to {voice.SPEED_MAX}"}
            chosen["speed"] = round(float(speed), 2)
        if "on" in body:
            self.speaker.on = body["on"]
            if not body["on"] and getattr(self, "ducker", None) is not None:
                self.ducker.release()            # voice off: the game back up now
        if "traffic" in body:                     # the traffic calls, kept for the next start
            self.traffic_calls = body["traffic"]
            # (Track Guide Mode: the choice is kept as ever, but this run's traffic calls stay off.)
            self.traffic.calls_on = body["traffic"] and not guide_mode(self)
            try:
                save_traffic(self.settings_path, body["traffic"])
            except OSError as exc:
                print(f"Could not save the traffic calls choice in {self.settings_path}: {exc}")
        if chosen:
            self.speaker.configure(**chosen)
            try:
                # Only what was chosen here is kept, on top of what was kept before: an engine or
                # speaker given on the command line is not saved as if it had been picked here.
                voice.save_voice(self.settings_path, **chosen)
            except OSError as exc:
                print(f"Could not save the voice choice in {self.settings_path}: {exc}")
        elif body.get("on"):
            self.speaker.warm()
        if body.get("test") is True:
            self._say(voice.TEST_LINE, src="voice test", urgent=True, even_if_off=True)
        return 200, {"ok": True, **self.speaker.status(), "traffic": self.traffic_calls}

    def key_post(self, client_ip, headers, read_body, port: int) -> tuple[int, dict]:
        """POST /api/key {"action": "plan_a"}: the same as pressing that key. Only from this PC, and
        not from another web site's page (an Origin header must be this app's own), at most 200 bytes."""
        if not is_loopback(client_ip):
            return 403, {"ok": False, "error": "keys only from the PC running the app"}
        origin = headers.get("Origin")
        if origin is not None and origin not in allowed_origins(port):
            return 403, {"ok": False, "error": "not from another web site"}
        try:
            length = int(headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 < length <= 200:
            return 400, {"ok": False, "error": 'send {"action": "plan_a"}'}
        try:
            body = json.loads(read_body(length))
        except (ValueError, UnicodeDecodeError):
            body = None
        action = body.get("action") if isinstance(body, dict) else None
        if action not in keys.ACTIONS:
            return 400, {"ok": False, "error": "action must be one of " + ", ".join(keys.ACTIONS)}
        done, words = self.key_action(action)
        return 200, {"ok": True, "done": done, "said": words}

    def streamdeck_info(self, client_ip) -> dict:
        """GET /api/streamdeck: for the Setup page's Stream Deck panel, what a "System > Open" key should
        run (RaceEngineer.exe, or "Start race engineer.bat" from source) and where the key icons are.
        Only to this PC: a tablet or another PC gets {"local": false} and no path (a folder path can
        carry the Windows user name)."""
        if not is_loopback(client_ip):
            return {"local": False}
        return {"local": True, **streamdeck.info()}

    def claude_info(self, client_ip) -> dict:
        """GET /api/claude: the Claude link's status, and whether this client may add a key. Never the key."""
        return {**self.strategist.info(), "can_set_key": is_loopback(client_ip)}

    def results_info(self, client_ip) -> dict:
        """GET /api/results-folder: Le Mans Ultimate's results folder found or not, and how (the start
        window or the Setup page set it by hand, the running game, or Steam), the races still waiting
        for their file, the latest check. Never the path. `can_set`: this PC only."""
        return {**self.results.status(), "check": self.results.summary()["last"], "can_set": is_loopback(client_ip)}

    def results_post(self, client_ip, headers, read_body, port: int) -> tuple[int, dict]:
        """POST /api/results-folder: {"folder": "D:\\...\\Results"} sets the folder by hand (the
        Results folder, or the game's own folder); {"folder": null} (or "") clears it, so it is found
        automatically again. This PC only, JSON only, from this app's own page only, at most 1 KB. The
        path is kept in settings.json only: the answer says found or not, never the path."""
        def reply(status: int, message: str, ok: bool = False) -> tuple[int, dict]:
            return status, {"ok": ok, "message": message, **self.results_info(client_ip)}

        if not is_loopback(client_ip):
            return reply(403, "Set the folder on the PC running the race engineer")
        ctype = (headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            return reply(415, "Send JSON (Content-Type: application/json)")
        origin = headers.get("Origin")
        if origin is not None and origin not in allowed_origins(port):
            return reply(403, "The folder is only set from the race engineer's own page")
        try:
            length = int(headers.get("Content-Length") or "")
        except ValueError:
            return reply(411, "Content-Length needed")
        if length < 0 or length > RESULTS_BODY_MAX:
            return reply(413, "Too much data")
        try:
            body = json.loads(read_body(length))
        except (ValueError, UnicodeDecodeError):
            body = None
        if not isinstance(body, dict) or set(body) != {"folder"} or not (body["folder"] is None
                                                                          or isinstance(body["folder"], str)):
            return reply(400, 'Send {"folder": "the Results folder"} or {"folder": null}')
        text = (body["folder"] or "").strip()
        if text and results_xml.check_dir(text) is None:
            return reply(400, "That folder was not found: nothing changed")
        try:
            results_xml.save_dir(self.settings_path, text or None)
        except OSError as exc:
            return reply(500, f"Could not save it ({type(exc).__name__})")
        return reply(200, "Folder set" if text else "Cleared: the folder is found automatically", ok=True)

    def backfill_info(self, client_ip) -> dict:
        """GET /api/stops/backfill: Learn from past races: the pass under way or the last one (files to
        read, read, already learnt from, stops learnt), and the stand book in short (files, stops per
        class). Never a path or a file's name. `can_start`: this PC only."""
        got = self.stops_learnt()
        if got is None:
            return {"on": False, "state": "off", "words": "Logs are off: nothing is learnt", "can_start": False}
        return {"on": True, **got, "can_start": is_loopback(client_ip)}

    def backfill_post(self, client_ip, headers, read_body, port: int) -> tuple[int, dict]:
        """POST /api/stops/backfill: {"action": "start"} reads the results files of past races into the
        stand book, in the background at low priority. The rules of the update buttons: this PC only,
        JSON only, from this app's own page only, at most 256 bytes. Refused (409) while a game runs,
        a session is live or a pass is under way. Idempotent: a file learnt from is never read again."""
        def reply(status: int, message: str, ok: bool = False) -> tuple[int, dict]:
            return status, {"ok": ok, "message": message, **self.backfill_info(client_ip)}

        if not is_loopback(client_ip):
            return reply(403, "Learn from past races on the PC running the race engineer")
        ctype = (headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            return reply(415, "Send JSON (Content-Type: application/json)")
        origin = headers.get("Origin")
        if origin is not None and origin not in allowed_origins(port):
            return reply(403, "Past races are only read from the race engineer's own page")
        try:
            length = int(headers.get("Content-Length") or "")
        except ValueError:
            return reply(411, "Content-Length needed")
        if length < 0 or length > BACKFILL_BODY_MAX:
            return reply(413, "Too much data")
        try:
            body = json.loads(read_body(length))
        except (ValueError, UnicodeDecodeError):
            body = None
        if not isinstance(body, dict) or body != {"action": "start"}:
            return reply(400, 'Send {"action": "start"}')
        if self.backfill is None:
            return reply(409, "Logs are off: nothing is learnt")
        ok, words = self.backfill.start()
        return reply(200 if ok else 409, words, ok=ok)

    def claude_post(self, client_ip, headers, read_body, port: int) -> tuple[int, dict]:
        """POST /api/claude: {"key": "..."} checks, saves and uses a key; {"remove": true} deletes
        the saved one. Only from this PC (the app may be open to the network with --lan), only as
        JSON, only from this app's own page (another web site cannot post a key here), at most
        4 KB. The key is never put in a reply or a log line."""
        def reply(status: int, message: str, ok: bool = False) -> tuple[int, dict]:
            return status, {"ok": ok, "message": message, **self.claude_info(client_ip)}

        if not is_loopback(client_ip):
            return reply(403, NOT_HERE)
        ctype = (headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            return reply(415, "Send the key as JSON (Content-Type: application/json)")
        origin = headers.get("Origin")
        if origin is not None and origin not in allowed_origins(port):
            return reply(403, "Keys are only taken from the race engineer's own page")
        try:
            length = int(headers.get("Content-Length") or "")
        except ValueError:
            return reply(411, "Content-Length needed")
        if length < 0 or length > CLAUDE_BODY_MAX:
            return reply(413, "Too much data")
        try:
            body = json.loads(read_body(length))
        except (ValueError, UnicodeDecodeError):
            return reply(400, "Send JSON: {\"key\": \"...\"} or {\"remove\": true}")
        if not isinstance(body, dict) or set(body) not in ({"key"}, {"remove"}):
            return reply(400, "Send JSON: {\"key\": \"...\"} or {\"remove\": true}")
        try:
            if "remove" in body:
                if body["remove"] is not True:
                    return reply(400, "remove must be true")
                status, message = self.strategist.remove_key()
            else:
                status, message = self.strategist.save_key(body["key"])
        except Exception as exc:                 # no traceback: nothing about the key may reach the console
            return reply(500, f"Something went wrong ({type(exc).__name__})")
        return reply(status, message, ok=status == 200)

    # -- The race plan (raceplan.py, savedplans.py) and the practice data run (datarun.py) --------------
    # All of it runs on the thread of the request, never on the update loop's, and the app's lock is
    # held only to pick up a reference: no file is read or written and no sum is worked under it.
    # No answer carries a path, a folder or a person's name: the names in them are the track, the
    # car MODEL and the class, as raceplan.short_name keeps them.
    def _note_session(self, snap, state: dict) -> None:
        """Once a pass of the update loop (its thread): the session under way as the race plan's
        addresses and Execute Race Plan ask about it. The game's word, the track, the car MODEL (the
        source's extra["car"]: never an entry's name, which holds a team's), the class and the kind of tyre fitted, with what goes
        into this car's figures while the session is live: the game's own pit figures, tank and top
        of the fuel ratio, and the pit lane's loss as the Engineer plans with it. Also a copy of the
        data run's state, for POST /api/datarun's answer. Nothing is read from a file here."""
        try:
            extra = snap.extra if isinstance(snap.extra, dict) else {}
            player = state.get("player") or {}
            cls = player.get("cls") if isinstance(player.get("cls"), str) else None
            given = extra.get("pit_times") if isinstance(extra.get("pit_times"), dict) else {}
            stand = {k: given[k] for k in PLAN_PIT_FIGURES if k in given}
            stand["capacity_l"] = snap.fuel_capacity_l
            stand["fuel_ratio_max"] = extra.get("fuel_ratio_max")
            pit = state.get("pit_times") or {}
            word = PLAN_LANE_WORDS.get(pit.get("pit_lane_loss_source"))
            lane = None
            if word is not None:
                n = pit.get("pit_lane_loss_n")
                if word == "measured":               # the player's own stops here that the figure rests on
                    by_class = getattr(getattr(self.engineer, "lanes", None), "by_class", None) or {}
                    n = len((by_class.get(cls or "") or {}).get("loss_s") or []) or None
                lane = {"v": pit.get("pit_lane_loss_s"), "from": word, "n": n}
            kind = compound_category(snap.tyre_compound)
            self._now = {"game": extra.get("game") if extra.get("game") in raceplan.GAMES else None,
                         "track": raceplan.short_name(snap.track_name), "car": raceplan.short_name(extra.get("car")),
                         "cls": raceplan.short_name(cls), "kind": kind if kind in datarun.KINDS else "dry",
                         # Not for the page: whose session it is, the folder name of the track's logs
                         # and the class as the logs have it (history.seed), and the figures above.
                         "_eng": self.engineer, "_slug": track_slug(snap.track_name), "_cls": cls,
                         "_stand": stand, "_lane": lane,
                         # The game's session settings (the multipliers the car book's figures
                         # are scaled to for this session: datarun.at_rules), or None.
                         "_rules": extra.get("session_rules") if isinstance(extra.get("session_rules"), dict) else None}
            run = state.get("data_run")
            self._run_now = json.loads(json.dumps(run)) if isinstance(run, dict) else None
        except Exception:                        # noqa: BLE001 - never stop the loop over it
            if not getattr(self, "_note_failed", False):
                self._note_failed = True         # said once, not ten times a second
                traceback.print_exc()

    def _now_live(self, now: dict | None) -> bool:
        """Whether `now` (_note_session) is the session on the screens at this moment."""
        return now is not None and now["_eng"] is self.engineer and self.session_live()

    def plan_info(self) -> dict:
        """GET /api/plan: {"ok", "now": {"game", "track", "car", "cls", "kind", "live", "sessions":
        {"60": "YYYY-MM-DD" or null, "90": ...}: the practice sessions the car book has completed for
        this car here, or null with no car book or when the game, track or car is not known} (the
        session under way; when the game has gone, the last one seen, with "live" false; null before
        any), "book": the cars measured in practice data runs, newest
        first (datarun.CarBook.rows, each with its "sessions" the same way), "saved":
        the race plan in use or null, "team": team drivers are set (the plans are for one driver for
        now), "book_problem": plain words when the car book's file was damaged or cannot be read
        (datarun.CarBook.problem: no path, only the name of the file put aside), else null}. It
        reads; it changes nothing."""
        now = self._now
        with self.lock:
            saved = self._race_plan
        book = self.car_book
        rows = book.rows() if book is not None else []
        problem = book.problem if book is not None else None     # (after rows: the file as just read)
        sessions = None                          # (no car book, or the game, track or car not known: nothing to say)
        if now is not None and book is not None and now["game"] and now["track"] and (now["car"] or now["cls"]):
            sessions = datarun.sessions_of(book.entry(now["game"], now["track"], now["car"] or now["cls"], now["kind"]))
        return {"ok": True,
                "now": None if now is None else {**{k: now[k] for k in PLAN_QUERY_FIELDS},
                                                 "live": self._now_live(now),
                                                 "sessions": sessions},
                "book": rows,
                "saved": None if saved is None else json.loads(json.dumps(saved)),
                "team": bool(getattr(self.team, "drivers", None)),
                "book_problem": problem if isinstance(problem, str) and problem.strip() else None}

    def plan_figures_for(self, game, track, car, cls, kind: str = "dry", typed: dict | None = None) -> tuple[dict, bool]:
        """(the figures a race is planned on for this car at this track, whether the car book has the
        car there). Layered by raceplan.figures, best first: what was typed; the car book's entry
        (the class stands in for a car MODEL that is not known), its burn and wear (kept at 1x) at the
        live session's fuel use and tyre wear multipliers for the live session's car, else as they
        were driven (datarun.at_rules); when the car and track are those of
        the live session, the game's own pit figures, tank and top of the fuel ratio, and the pit
        lane as the Engineer plans with it; earlier sessions at this track in this class on this
        kind of tyre (history.seed); else assumed. With nothing asked for at all, the live session's
        car. Reads the car book and the lap logs: the caller holds no lock."""
        now = self._now
        live = self._now_live(now)
        if live and not (game or track or car or cls):
            game, track, car, cls = (now[k] for k in ("game", "track", "car", "cls"))

        def same(a, b) -> bool:
            return bool(a) and bool(b) and a.lower() == b.lower()

        ours = live and game == now["game"] and same(track, now["track"]) \
            and same(car or cls, now["car"] or now["cls"])
        book = self.car_book
        entry = book.entry(game, track, car or cls, kind) if book is not None and game and track and (car or cls) else None
        stand = lane = None
        slug, seed_cls = (track_slug(track) if track else None), cls
        if ours:
            stand, lane, slug, seed_cls = now["_stand"], now["_lane"], now["_slug"], now["_cls"] or cls
        # The book keeps the burn and the wear at 1x: at the live session's multipliers for its own
        # car, else as each figure was driven (datarun.at_rules).
        entry = datarun.at_rules(entry, now.get("_rules") if ours else None)
        seed = self._plan_seed(slug, seed_cls, kind, game) if self.log_dir and slug and seed_cls else None
        return raceplan.figures(car_entry=entry, seed=seed, lane=lane, stand=stand, typed=typed), entry is not None

    def _plan_seed(self, slug: str, cls: str, kind: str, game) -> dict | None:
        """Earlier sessions at this track in this class on this kind of tyre (history.seed), kept for
        PLAN_SEED_KEEP_S: the page asks again at every change of a box, and the lap logs are not
        read from the disk each time. The lock is held to look the answer up and to keep it, never
        while the logs are read."""
        key, now = (slug, cls, kind, game), time.monotonic()
        with self._seed_lock:
            got = self._seed_kept.get(key)
        if got is not None and now - got[0] < PLAN_SEED_KEEP_S:
            return got[1]
        try:
            seed = history.seed(self.log_dir, slug, cls, kind, PLAN_BANDS[kind], game=game)
        except (OSError, ValueError, TypeError, KeyError):   # a log that cannot be read: no earlier laps
            seed = None
        with self._seed_lock:
            if len(self._seed_kept) >= PLAN_SEED_KEEP:
                self._seed_kept.clear()
            self._seed_kept[key] = (now, seed)
        return seed

    def plan_figures(self, query: str) -> tuple[int, dict]:
        """GET /api/plan/figures?game=&track=&car=&cls=&kind=: {"ok", "fig": {name: {"v", "from", "n",
        "at"}} for every one of raceplan.FIGURES, "known": the car book has this car at this track,
        "measured": the car book's entry in short ({"at", "runs", "track_temp_c", "air_temp_c"}) or
        null, "practice_required": no practice data is stored for this car at this track at all (no
        car book entry on any kind of tyre, and no practice session in the lap logs here in this
        class): the page says "Practice Track Data Required"}. A value left empty is not known (the
        car falls back to its class; with no class either the figures are the assumed ones). It
        reads; it changes nothing."""
        try:
            car = plan_car(plan_query(query))
        except Refusal as no:
            return no.status, {"ok": False, "error": no.words}
        fig, known = self.plan_figures_for(*car)
        return 200, {"ok": True, "fig": fig, "known": known, **self.plan_practice(*car)}

    def plan_practice(self, game, track, car, cls, kind: str = "dry") -> dict:
        """{"measured": the car book's entry for this car here on this kind of tyre in short ({"at",
        "runs", "track_temp_c", "air_temp_c"}) or None, "practice_required": no practice data is
        stored for this car at this track: no car book entry on any kind of tyre, and no practice
        session in the lap logs here in this class (history.has_practice)}. With nothing asked for,
        the live session's car (as plan_figures_for). Reads the car book and the lap logs (the logs
        kept for PLAN_SEED_KEEP_S, as _plan_seed's); the caller holds no lock."""
        now = self._now
        live = self._now_live(now)
        if live and not (game or track or car or cls):
            game, track, car, cls = (now[k] for k in ("game", "track", "car", "cls"))

        def same(a, b) -> bool:
            return bool(a) and bool(b) and a.lower() == b.lower()

        book = self.car_book
        entry = newest = None
        if book is not None and game and track and (car or cls):
            entry = book.entry(game, track, car or cls, kind)
            newest = entry or book.newest(game, track, car or cls)
        measured = None if entry is None else {k: entry.get(k) for k in ("at", "runs", "track_temp_c", "air_temp_c")}
        stored = newest is not None
        slug, log_cls = (track_slug(track) if track else None), cls
        if live and game == now["game"] and same(track, now["track"]) and same(car or cls, now["car"] or now["cls"]):
            slug, log_cls = now["_slug"], now["_cls"] or cls      # (the folder and class as the logs have them)
        if not stored and self.log_dir and slug and log_cls:
            stored = self._plan_logs_practice(slug, log_cls, game)
        return {"measured": measured, "practice_required": not stored}

    def _plan_logs_practice(self, slug: str, cls: str, game) -> bool:
        """Whether the lap logs hold a practice session at this track in this class
        (history.has_practice), kept for PLAN_SEED_KEEP_S like _plan_seed's answers."""
        key, now = ("practice", slug, cls, game), time.monotonic()
        with self._seed_lock:
            got = self._seed_kept.get(key)
        if got is not None and now - got[0] < PLAN_SEED_KEEP_S:
            return got[1]
        try:
            found = history.has_practice(self.log_dir, slug, cls, game=game)
        except (OSError, ValueError, TypeError):  # a log that cannot be read: no earlier laps
            found = False
        with self._seed_lock:
            if len(self._seed_kept) >= PLAN_SEED_KEEP:
                self._seed_kept.clear()
            self._seed_kept[key] = (now, found)
        return found

    def spreads_post(self, headers, read_body) -> tuple[int, dict]:
        """POST /api/plan/spreads {"game", "track", "car", "cls", "kind", "race": {"laps": n} or
        {"minutes": n}, "typed": {name: number}, "tyre_sets": whole number or null (no limit),
        "formation_laps": 0 or 1}: {"ok", "race_laps", "timed" (given in minutes: planned as the laps
        a car alone does in the time), "extra_laps" (raceplan.EXTRA_LAPS: every spread, laps or
        minutes, also fits the race up to this many laps longer, its last stint taking them), "fig":
        the figures used, "spreads": raceplan.spreads' list, quickest first (empty when there is no
        fuel use or tank size to plan on)}. It works the sums out and changes nothing, on disk or in the
        app. Refused in plain words: a bad body (spreads_question), or a race in minutes with no lap
        time to turn them into laps (409)."""
        try:
            q = spreads_question(plan_body(headers, read_body, SPREADS_BODY_MAX))
        except Refusal as no:
            return no.status, {"ok": False, "error": no.words}
        fig, _known = self.plan_figures_for(*q["car"], typed=q["typed"])
        race = raceplan.race_laps(laps=q.get("laps"), minutes=q.get("minutes"), lap_s=fig["lap_s"]["v"])
        if race is None:
            words = "That race is too long to plan" if fig["lap_s"]["v"] is not None else \
                "A race in minutes needs a lap time: type one in, or do a practice data run"
            return 409, {"ok": False, "error": words}
        timed = race["from"] == "minutes"
        spreads = raceplan.spreads(race_laps=race["laps"], fig=fig, tyre_sets=q["tyre_sets"],
                                   formation_laps=q["formation_laps"], timed=timed)
        return 200, {"ok": True, "race_laps": race["laps"], "timed": timed, "extra_laps": raceplan.EXTRA_LAPS,
                     "fig": fig, "spreads": spreads}

    def plan_post(self, headers, read_body) -> tuple[int, dict]:
        """POST /api/plan: {"plan": {...}} keeps the plan as the race plan (the plan is what
        raceplan.clean keeps: game, track, car, cls, race, shape, stop_laps, new_tyres, start, fig),
        in logs\\race-plan.json and for the race under way (set_race_plan: a race at the plan's game
        and track takes it up at the next update); {"clear": true} forgets it in both. The answer is
        {"ok": true, "saved": the plan as kept, or null}. Refused in plain words, with nothing
        changed: a bad body (plan_body, plan_checked: 400 and the like), logs off (409), or a file
        that could not be written or removed (500). In Track Guide Mode every one of them is refused
        (409, GUIDE_NO_PLAN): no plan is kept, picked or cleared."""
        def no(status: int, words: str) -> tuple[int, dict]:
            return status, {"ok": False, "error": words}

        try:
            body = plan_body(headers, read_body, PLAN_BODY_MAX)
            if guide_mode(self):                 # Track Guide Mode: no plan is kept, picked or cleared
                raise Refusal(409, GUIDE_NO_PLAN)    # (once the body is read, so the page gets the reason)
            if set(body) == {"use"}:
                return self.plan_use(body["use"])
            if set(body) == {"clear"}:
                if body["clear"] is not True:
                    raise Refusal(400, "clear must be true")
                kept = None
            elif set(body) == {"plan"}:
                kept = plan_checked(body["plan"])
            else:
                raise Refusal(400, 'Send {"use": "<saved plan id>"}, {"plan": {...}} or {"clear": true}')
        except Refusal as refused:
            return no(refused.status, refused.words)
        if kept is not None and not self.log_dir:
            return no(409, NO_LOGS_PLAN)
        # The file and the plan the app follows change as one step (_plan_file_lock): a save and a
        # clear pressed at once on two screens end with both saying the one pressed last.
        with self._plan_file_lock:
            if kept is None:
                # (A file there that is not a plan this version reads is left as it is: it is not in use.)
                if self.log_dir and not raceplan.clear(self.log_dir) \
                        and raceplan.read(self.log_dir)[1] in ("ok", "unreadable"):
                    return no(500, "The race plan could not be cleared: nothing changed")
                self.set_race_plan(None)
                return 200, {"ok": True, "saved": None}
            saved = raceplan.save(self.log_dir, kept)
            if saved is None:
                return no(500, "The race plan could not be saved: nothing changed")
            return 200, {"ok": True, "saved": self.set_race_plan(saved)}

    # -- Execute Race Plan on Main: the saved plans (savedplans.py), one picked as the race plan -----
    def _plans_now(self, in_pass: bool = False) -> dict | None:
        """The session the picker lists plans for: {"game", "track", "cls" (None while the class is
        not known: every class's plans)} while a session is live and the game and track are known;
        None otherwise (every saved plan is listed). `in_pass`: asked by the update loop in a pass
        that has a session (it is marked live only at the end of the pass)."""
        now = self._now
        live = (now is not None and now["_eng"] is self.engineer) if in_pass else self._now_live(now)
        if not live or not now["game"] or not now["track"]:
            return None
        return {"game": now["game"], "track": now["track"], "cls": now["_cls"] or now["cls"] or None}

    def saved_plans_count(self, now: dict | None) -> int:
        """state["saved_plans"]: how many plans GET /api/plans would list for `now` (_plans_now: the
        session's game, track and class; None: every saved plan), so Main shows Execute Race Plan
        only when there is a plan to pick. 0 with logs off or a saved plans file that cannot be
        read. Cheap enough for every update: the file is looked at (its time and size) at most
        once in PLANS_LOOK_S and read again only when they have changed (the start window's Race
        Day Brief saved or deleted a plan), and the plans are sorted out again only when they or
        the session have changed. This runs on the update loop, so the read never pauses: a file
        another program holds for the moment is not waited for (savedplans.read's `wait` False),
        the plans last read are kept (the button does not go for it) and it is tried at the next
        look."""
        if not self.log_dir:
            return 0
        at, kept = time.monotonic(), self._plans_kept
        if kept is None or not 0 <= at - kept[0] < PLANS_LOOK_S:
            try:
                st = (Path(self.log_dir) / savedplans.FILE_NAME).stat()
                mark = (st.st_mtime_ns, st.st_size)
            except (OSError, TypeError):
                mark = None                          # no saved plans file (or it cannot be looked at)
            if kept is not None and mark == kept[1]:
                kept = (at, mark, kept[2])           # as it was: nothing is read
            elif mark is None:
                kept = (at, None, [])
            else:
                plans, was = savedplans.read(self.log_dir, wait=False)
                if was == "unreadable":              # held by another program: as last read, and again
                    kept = (at, False, kept[2] if kept is not None else [])
                else:
                    kept = (at, mark, plans)
            self._plans_kept = kept
        plans = kept[2]
        key = (now["game"], now["track"], now["cls"]) if now is not None else None
        counted = self._plans_counted
        if counted is None or counted[0] is not plans or counted[1] != key:
            n = len(plans) if now is None else len(
                savedplans.matching(plans, game=now["game"], track=now["track"], cls=now["cls"]))
            self._plans_counted = counted = (plans, key, n)
        return counted[2]

    def _plans_shown(self, in_pass: bool = False) -> int:
        """saved_plans_count for the state being published (the update loop, or _wait with no
        session). A fault in it never stops the loop: 0, and the button is hidden."""
        try:
            return self.saved_plans_count(self._plans_now(in_pass))
        except Exception:                        # noqa: BLE001 - no button rather than a stopped loop
            return 0

    def plans_info(self) -> dict:
        """GET /api/plans: Execute Race Plan's picker. {"ok", "now": {"game", "track", "cls"} or null
        (no session: every saved plan is listed), "plans": the saved plans for this game, track and
        class, newest saved first, each {"id", "name", "summary" (savedplans.summary), "game",
        "track", "car", "cls", "saved", "stop_laps", "in_use"}, "in_use": the id of the plan in use
        or null, "problem": plain words when the saved plans file cannot be read (or logs are off),
        else null}. Reads the saved plans file; changes nothing."""
        with self.lock:
            plan = self._race_plan
        in_use = plan.get("plan_id") if isinstance(plan, dict) else None
        now = self._plans_now()
        if not self.log_dir:
            return {"ok": True, "now": now, "plans": [], "in_use": None, "problem": NO_LOGS_PLANS}
        plans, was = savedplans.read(self.log_dir)
        if now is not None:
            plans = savedplans.matching(plans, game=now["game"], track=now["track"], cls=now["cls"])
        rows = [{"id": p["id"], "name": p["name"], "summary": savedplans.summary(p), "game": p.get("game"),
                 "track": p.get("track"), "car": p.get("car"), "cls": p.get("cls"), "saved": p.get("saved"),
                 "stop_laps": list((p.get("plan") or {}).get("stop_laps") or []), "in_use": p["id"] == in_use}
                for p in plans]
        problem = savedplans.STATUS_WORDS.get(was) if was not in ("ok", "none") else None
        return {"ok": True, "now": now, "plans": rows, "in_use": in_use, "problem": problem}

    def plan_use(self, plan_id) -> tuple[int, dict]:
        """POST /api/plan {"use": id}: the saved plan with this id (Execute Race Plan's picker)
        becomes the race plan: written to logs\\race-plan.json as the race follows it
        (raceday.executed), followed in a race at its track in its class (set_race_plan), and its
        brief shown and said in practice, qualifying and warm-up (each press says it again). The
        answer is {"ok": true, "saved": the plan as kept, "brief": its brief or null}. Refused in
        plain words with nothing changed: not an id (400), logs off (409), no such plan (404), the
        saved plans file not readable (409), a plan for another game, track or class than the
        session under way (409), a file that could not be written (500)."""
        def no(status: int, words: str) -> tuple[int, dict]:
            return status, {"ok": False, "error": words}

        if not isinstance(plan_id, str) or not PLAN_ID.match(plan_id):
            return no(400, 'Send {"use": "<saved plan id>"}: the id is 12 letters and digits')
        if not self.log_dir:
            return no(409, NO_LOGS_PLAN)
        plans, was = savedplans.read(self.log_dir)
        if was not in ("ok", "none"):
            return no(409, savedplans.STATUS_WORDS[was])
        saved = next((p for p in plans if p["id"] == plan_id), None)
        if saved is None:
            return no(404, PLAN_GONE)
        now = self._plans_now()
        if now is not None and not savedplans.matching([saved], game=now["game"], track=now["track"], cls=now["cls"]):
            if saved.get("game") not in (None, now["game"]):
                where = "another game"
            elif schedule._fold(saved.get("track")) != schedule._fold(now["track"]):
                where = saved.get("track") or "another track"
            else:
                where = saved.get("cls") or "another class"
            return no(409, f"This plan is for {where}, not this session.")
        plan = raceday.executed(saved)
        if plan is None:
            return no(400, "That saved plan cannot be followed: open it in the Race Day Brief and save it again.")
        with self._plan_file_lock:
            kept = raceplan.save(self.log_dir, plan)
            if kept is None:
                return no(500, "The race plan could not be saved: nothing changed")
            kept = self.set_race_plan(kept)
        eng, asked = self._brief_asked
        self._brief_asked = (self.engineer, (asked if eng is self.engineer else 0) + 1)
        card = self._brief_kept[1] if self._brief_kept[0] is kept else None
        return 200, {"ok": True, "saved": kept, "brief": card}

    def set_data_run(self, on: bool, minutes: int | None = None) -> tuple[bool, str]:
        """Start (True) or stop (False) the practice data run in the session under way
        (Engineer.data_run: handed over to the loop's next update, like a plan that is locked).
        (done, plain words). Not started with no session on the screens, or in a race or qualifying
        (the Engineer says no). Stopping is always done: with no run on there is nothing to stop.
        `minutes`: the session length chosen for the run (60 or 90, Main's Practice Session button),
        or None (a script that gives no length): planned on the game's clock as ever.
        Safe to call from another thread."""
        eng = self.engineer
        if not on:
            eng.data_run(False)
            return True, "Data run off."
        if not self.session_live():
            return False, DATARUN_NO_SESSION
        if not (eng.data_run(True) if minutes is None else eng.data_run(True, minutes)):
            return False, DATARUN_NOT_HERE
        return True, "Data run on."

    def _data_run_shown(self, on: bool) -> dict | None:
        """state["data_run"] once the loop has taken a change up (on or off), waited for at most
        DATARUN_WAIT_S: the page that asked draws its answer, so it should be the run as it now
        stands, not as it stood a moment before."""
        end = time.monotonic() + DATARUN_WAIT_S
        while True:
            run = self._run_now
            if (isinstance(run, dict) and run.get("on") is not False) == on or time.monotonic() >= end:
                return run
            time.sleep(0.02)

    def datarun_post(self, headers, read_body) -> tuple[int, dict]:
        """POST /api/datarun {"on": true or false}: starts or stops the practice data run, with an
        optional "minutes": 60 or 90, the session length chosen for the run (Main's Practice Session
        button; a script may send none). {"ok", "data_run": state["data_run"] as it now
        stands (null when off), and "error" in plain words when it was not done (409: no session,
        or a race or qualifying)}. A bad body is refused (plan_body; 400 for anything but exactly
        {"on": true} or {"on": false}, with or without "minutes" as a whole number 60 or 90).
        In Track Guide Mode it is refused (409, GUIDE_NO_DATARUN) and nothing starts or stops."""
        try:
            body = plan_body(headers, read_body, DATARUN_BODY_MAX)
            if guide_mode(self):                 # (once the body is read, so the page gets the reason)
                raise Refusal(409, GUIDE_NO_DATARUN)
            if set(body) - {"minutes"} != {"on"} or not isinstance(body["on"], bool):
                raise Refusal(400, 'Send {"on": true} or {"on": false}')
            minutes = body.get("minutes")
            if "minutes" in body and not (type(minutes) is int and minutes in datarun.RUN_MINUTES):
                raise Refusal(400, "The minutes must be 60 or 90")
        except Refusal as refused:
            return refused.status, {"ok": False, "data_run": self._run_now, "error": refused.words}
        try:
            ok, words = self.set_data_run(body["on"], minutes)
        except Exception as exc:                 # noqa: BLE001 - said in words, never a broken line
            return 500, {"ok": False, "data_run": self._run_now, "error": f"Something went wrong ({type(exc).__name__})"}
        if not ok:
            return 409, {"ok": False, "data_run": self._run_now, "error": words}
        return 200, {"ok": True, "data_run": self._data_run_shown(body["on"])}


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        # A client that never finishes its request (a Content-Length longer than the body it sends, or a
        # request line that never ends) has its connection closed after this many seconds instead of
        # holding a thread for ever. Pages and tools send a whole request at once, so this never bites them.
        timeout = 10

        def log_message(self, *args):          # stay quiet; the console is for the driver
            pass

        def end_headers(self) -> None:
            # Every answer ends its headers here (_send, the host refusal, and the standard error
            # pages alike), so the safety headers can never be left off one.
            for name, value in SAFETY_HEADERS:
                self.send_header(name, value)
            super().end_headers()

        def _send(self, body: bytes, ctype: str, status: int = 200, allow: str | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if allow:                            # with a 405: the method this address does take
                self.send_header("Allow", allow)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, status: int = 200, allow: str | None = None) -> None:
            self._send(json.dumps(obj).encode(), "application/json", status, allow)

        def _wrong_method(self, allow: str) -> None:
            """The race plan's addresses each take one method: the other is refused in words (405)."""
            self._json({"ok": False, "error": f"Use {allow.replace(', ', ' or ')} for this address"}, 405, allow)

        def _refused_host(self) -> bool:
            """Every request, pages and API alike: the Host header must name this app by an allowed
            name (host_refusal), else 403 with plain words saying how to open it instead."""
            port = app.port or self.server.server_address[1]
            why = host_refusal(self.headers, getattr(app, "allow_hosts", ()), port)
            if why is None:
                return False
            body = why.encode("utf-8")
            self.send_response(403)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()                   # with the safety headers (end_headers)
            if self.command != "HEAD":           # (a HEAD answer has no body)
                self.wfile.write(body)
            return True

        def _send_media(self, path: str) -> None:
            """The chequered flag's video or still (MEDIA): the whole file (200), or the one byte
            range asked for (206 with Content-Range; byte_range), or 416 for a range not answered.
            HEAD gets the same headers and no body. Never cached, like the other files."""
            name, ctype = MEDIA[path]
            try:
                with open(WEB / name, "rb") as f:
                    size = os.fstat(f.fileno()).st_size
                    want = byte_range(self.headers.get("Range"), size)
                    if want is False:
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{size}")
                        self.send_header("Content-Length", "0")
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        return
                    first, last = want if want else (0, size - 1)
                    f.seek(first)
                    body = f.read(last - first + 1) if self.command != "HEAD" else b""
            except OSError:
                return self._json({"error": "not found"}, 404)
            self.send_response(206 if want else 200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(last - first + 1))
            self.send_header("Accept-Ranges", "bytes")
            if want:
                self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if body:
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass                         # the browser had what it wanted and let go: normal for video

        def do_HEAD(self):
            """HEAD: the chequered flag's files only (MEDIA); anything else as before (501)."""
            if self._refused_host():
                return
            path = urlparse(self.path).path
            if path in MEDIA:
                return self._send_media(path)
            self.send_error(501, "Unsupported method (%r)" % self.command)

        def do_GET(self):
            if self._refused_host():
                return
            url = urlparse(self.path)
            path = url.path
            if path in PAGES:
                return self._send((WEB / PAGES[path]).read_bytes(), "text/html; charset=utf-8")
            if path in ICONS or path in STATIC:
                name, ctype = ICONS.get(path) or STATIC[path]
                try:
                    return self._send((WEB / name).read_bytes(), ctype)
                except OSError:
                    return self._json({"error": "not found"}, 404)
            if path in MEDIA:
                return self._send_media(path)
            if path == "/api/state":
                with app.lock:
                    return self._send(app.state_json, "application/json")
            if path == "/api/track":
                return self._send(app.track_json, "application/json")
            if path == "/api/summary":
                with app.lock:
                    return self._send(app.summary_json, "application/json")
            if path == "/api/laps":
                with app.lock:
                    return self._send(app.laps_json, "application/json")
            if path == "/api/history":
                return self._json(history.overview(app.log_dir))
            if path == "/api/history/session":
                q = parse_qs(url.query)
                data = history.session(app.log_dir, q.get("track", [""])[0], q.get("file", [""])[0])
                return self._json(data, 200) if data else self._json({"error": "not found"}, 404)
            if path == "/api/info":                     # where other PCs can open the app
                port = app.port or self.server.server_address[1]
                return self._json({"lan": app.lan, "port": port,
                                   "urls": [f"http://{a}:{port}" for a in app.addresses]})
            if path == "/api/health":
                return self._json({"ok": app.error is None, "error": app.error, "waiting": app.waiting,
                                   # A session on the screens (App.session_live): the start window's
                                   # update row goes by this, not by "waiting" (empty before the first round).
                                   "live": app.session_live(),
                                   "claude": app.strategist.status, "keys": app.keys_status(),
                                   "update": app.update_health(),
                                   # The start window's "Key loaded" tick and Ask Bernie's switch (never the key).
                                   "claude_key": bernie.key_tick(app.strategist.info()),
                                   "ask_bernie": app.bernie.on,
                                   # What the app was started as (run.py --mode): "engineer" or
                                   # "track-guide". The start window's status line says the second.
                                   "mode": getattr(app, "mode", MODE_ENGINEER)})
            if path == "/api/claude":                   # the Claude link's status (never the key)
                return self._json(app.claude_info(self.client_address[0]))
            if path == "/api/streamdeck":               # the Stream Deck start key: this PC only
                return self._json(app.streamdeck_info(self.client_address[0]))
            if path == "/api/update":                   # updates: garage only (App.update_info)
                return self._json(app.update_info(self.client_address[0]))
            if path == "/api/results-folder":           # LMU's results folder: found or not, never the path
                return self._json(app.results_info(self.client_address[0]))
            if path == "/api/stops/backfill":           # Learn from past races: progress and the book in short
                return self._json(app.backfill_info(self.client_address[0]))
            if path == "/api/plan":                     # this session's car, the car book, the plan in use
                return self._json(app.plan_info())
            if path == "/api/plan/figures":             # ... and the figures a race is planned on for a car at a track
                status, reply = app.plan_figures(url.query)
                return self._json(reply, status)
            if path == "/api/plans":                    # Execute Race Plan: the saved plans for this session
                return self._json(app.plans_info())
            if path in ("/api/plan/spreads", "/api/datarun"):
                return self._wrong_method("POST")
            self._json({"error": "not found"}, 404)

        def do_POST(self):
            if self._refused_host():
                return
            path = urlparse(self.path).path
            # Every post changes something: one rule for all of them first (origin_allowed). The key,
            # Claude and update posts then keep their own stricter rules (this PC only, own page only).
            if not origin_allowed(self.headers, getattr(app, "allow_hosts", ())):
                return self._json({"ok": False, "error": "not from another web site"}, 403)
            if path == "/api/claude":                   # add or remove the key: App.claude_post has the rules
                status, reply = app.claude_post(self.client_address[0], self.headers, self.rfile.read,
                                                self.server.server_address[1])
                return self._json(reply, status)
            if path == "/api/key":                      # a Stream Deck or a script: App.key_post has the rules
                status, reply = app.key_post(self.client_address[0], self.headers, self.rfile.read,
                                             self.server.server_address[1])
                return self._json(reply, status)
            if path == "/api/update":                   # /setup's Updates buttons: App.update_post has the rules
                status, reply = app.update_post(self.client_address[0], self.headers, self.rfile.read,
                                                self.server.server_address[1])
                return self._json(reply, status)
            if path == "/api/results-folder":           # /setup's results folder box: App.results_post has the rules
                status, reply = app.results_post(self.client_address[0], self.headers, self.rfile.read,
                                                 self.server.server_address[1])
                return self._json(reply, status)
            if path == "/api/stops/backfill":           # Learn from past races: App.backfill_post has the rules
                status, reply = app.backfill_post(self.client_address[0], self.headers, self.rfile.read,
                                                  self.server.server_address[1])
                return self._json(reply, status)
            if path == "/api/bernie":                   # Ask Bernie's buttons and switch: App.bernie_post has the rules
                status, reply = app.bernie_post(self.headers, self.rfile.read)
                return self._json(reply, status)
            # Execute Race Plan and the data run button, from any page of this app (a tablet's too,
            # like /api/select): the rules are plan_body's and each method's own.
            if path == "/api/plan/spreads":             # the pit spreads for a race: works them out, changes nothing
                status, reply = app.spreads_post(self.headers, self.rfile.read)
                return self._json(reply, status)
            if path == "/api/plan":                     # keep a race plan, or clear it
                status, reply = app.plan_post(self.headers, self.rfile.read)
                return self._json(reply, status)
            if path == "/api/datarun":                  # start or stop the practice data run
                status, reply = app.datarun_post(self.headers, self.rfile.read)
                return self._json(reply, status)
            if path in ("/api/plan/figures", "/api/plans"):
                return self._wrong_method("GET")
            if path in MEDIA:                           # the chequered flag's files: GET and HEAD only
                return self._wrong_method("GET, HEAD")
            if path not in ("/api/select", "/api/voice"):
                return self._json({"error": "not found"}, 404)
            # An empty, oversize, non-JSON or non-object body is refused (400) and changes nothing: it is
            # never read as {} (which once unlocked the plan).
            if path == "/api/voice":                   # on/off, test, and which voice (App.set_voice)
                status, reply = app.set_voice(read_json_body(self.headers, self.rfile.read, VOICE_BODY_MAX))
                return self._json(reply, status)
            body = read_json_body(self.headers, self.rfile.read, SELECT_BODY_MAX)
            if body is None or "id" not in body:       # unlocking takes an explicit {"id": null}
                return self._json({"ok": False, "error": 'send {"id": "A"} to lock a plan, or {"id": null} to unlock'},
                                  400)
            unknown = set(body) - SELECT_FIELDS
            if unknown:
                return self._json({"ok": False, "error": f"unknown field {sorted(unknown)[0]}"}, 400)
            plan_id = body["id"]
            if plan_id not in ("A", "B", "C", "U", "D", None):     # U, D: the undercut and the cover
                return self._json({"error": "id must be A, B, C, U, D or null"}, 400)
            for field in ("target", "box_lap"):
                v = body.get(field)
                if v is not None and (isinstance(v, bool) or not isinstance(v, int)):
                    return self._json({"ok": False, "error": f"{field} must be a whole number or null"}, 400)
            # The reply says what happened: a plan that is not on offer is not locked (409), and
            # nothing changes; null unlocks. The undercut and the cover can name the car and the box
            # lap the page showed ("target": car id, "box_lap"): when the offer has moved on to
            # another car or lap since, nothing is locked (409) -- never a car the driver did not see.
            chosen = None
            if plan_id in ("U", "D") and \
                    (body.get("target") is not None or body.get("box_lap") is not None):
                chosen = app.engineer.shown_plan(plan_id)
                if chosen is not None:
                    t_id = (chosen.get("target") or {}).get("id")
                    lap = chosen["stops"][0]["lap"] if chosen.get("stops") else None
                    if (body.get("target") is not None and body.get("target") != t_id) or \
                            (body.get("box_lap") is not None and body.get("box_lap") != lap):
                        number = (chosen.get("target") or {}).get("number")
                        return self._json({"ok": False, "locked": None,
                                           "error": f"plan {plan_id} has changed: now #{number}, box lap {lap}"}, 409)
            got = app.engineer.select_plan(plan_id, chosen)
            if plan_id is not None and got is None:
                return self._json({"ok": False, "locked": None, "error": f"plan {plan_id} is not on offer"}, 409)
            self._json({"ok": True, "locked": plan_id})

        def _other_method(self):
            """PUT, DELETE and PATCH: the race plan's addresses say which method they take (405);
            everywhere else the standard answer, as before (501)."""
            if self._refused_host():
                return
            path = urlparse(self.path).path
            allow = PLAN_METHODS.get(path) or ("GET, HEAD" if path in MEDIA else None)
            if allow:
                return self._wrong_method(allow)
            self.send_error(501, "Unsupported method (%r)" % self.command)

        do_PUT = do_DELETE = do_PATCH = _other_method

    return Handler


class _Server(ThreadingHTTPServer):
    """On Windows the standard server's address reuse lets a second copy take the same port silently,
    so two copies would answer at random. Ask for the port exclusively there instead."""
    daemon_threads = True
    allow_reuse_address = sys.platform != "win32"

    def server_bind(self):
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def keys_line(status: dict, settings: dict | None) -> str:
    """The start-up line about the plan keys: "Keys: Plan A Shift+[, ... (only while the game is in front)"."""
    if not settings or not settings.get("on"):
        return "Keys: off"
    if not status.get("on"):
        return f"Keys: not working ({status.get('problem') or 'unknown'})"
    shown = ", ".join(f"{keys.ACTIONS[a]} {status['keys'][a]}" for a in keys.ACTIONS if a in status["keys"])
    return f"Keys: {shown}" + (" (only while the game is in front)" if status.get("game_only") else "")


def when_ready(app: App, callback, timeout: float | None = None) -> threading.Thread:
    """Call `callback` once the app's poll loop has been round once (App.first_pass), in a thread of
    its own so the server is never held up. serve() uses it for updater.mark_started."""
    def wait() -> None:
        if app.first_pass.wait(timeout):
            try:
                callback()
            except Exception:                    # noqa: BLE001 - never stop the app over it
                traceback.print_exc()
    t = threading.Thread(target=wait, name="first-pass", daemon=True)
    t.start()
    return t


def serve(app: App, host: str, port: int, *, updater=None, started=None, console_log: bool = False) -> None:
    """Open the port and serve the pages. A port already in use exits with code 3 (EXIT_PORT_BUSY):
    the updater's trial start tells that apart from a new version that does not start.
    `updater`: the Updater for /api/update, started once the app is. `started`: called once the port
    is bound, App.start() has run and the poll loop has been round once (updater.mark_started).
    `console_log`: also save every line printed from here on to app.log in the log folder
    (debuglog.py); run.py asks for it, the tests do not."""
    if console_log:
        debuglog.start_console(getattr(app, "log_dir", None), __version__)
    try:
        httpd = _Server((host, port), make_handler(app))
    except OSError as exc:
        print(f"Cannot open port {port}: {exc.strerror or exc}.")
        print(f"Is the race engineer already running? Close it, or start this one with --port {port + 2}.")
        raise SystemExit(EXIT_PORT_BUSY)
    httpd.daemon_threads = True
    app.lan = host != "127.0.0.1"
    app.port = port
    app.addresses = netinfo.lan_addresses() if app.lan else []
    app.updater = updater
    # This PC's own names, looked up now in the background (getfqdn can take a moment), not at a request.
    threading.Thread(target=own_names, name="own-names", daemon=True).start()
    app.start()
    if started is not None:
        when_ready(app, started)
    if updater is not None:
        updater.start()
    for line in netinfo.startup_lines(host, port, app.addresses, frozen=getattr(sys, "frozen", False)):
        print(line)
    if getattr(app, "allow_hosts", None):
        print("Also answers to: " + ", ".join(sorted(app.allow_hosts)) + " (--allow-host)")
    print(f"Claude link: {app.strategist.startup_text()}")
    print(f"Pit screen for driving: /pit   Spoken pit calls: {'on' if app.speaker.on else 'off'}")
    sp = app.speaker
    if sp.engine == "piper" and sp.piper.command is None:
        print(f"Voice: none. The Piper voice is chosen and not here ({sp.piper.reason})")
    elif sp.engine == "piper":
        print(f"Voice: Piper {sp.speaker} ({voice.SPEAKERS.get(sp.speaker, 'VCTK speaker')}), speed {sp.speed:g}")
    else:
        print(f"Voice: Windows voice, speed {sp.speed:g}"
              + (f" (Piper voice: {sp.piper.reason})" if sp.piper.state == "missing" else ""))
    print(keys_line(app.keys_status(), app.key_settings))
    print(ducking.words(getattr(app, "ducking_setting", None), dry_run=bool(os.environ.get(voice.DRYRUN_ENV))))
    if app.waiting:
        print(app.waiting)
    # Closing the console window (the usual way to stop the packaged app) never reaches the
    # finally below: Windows ends the process. In the seconds it gives first: a lowered game put
    # back up, a data run still on written to the car book, the radio log closed (console_close).
    # (Never in a dry run: the tests never hand Windows a handler.)
    if not os.environ.get(voice.DRYRUN_ENV):
        app.console_watch = ducking.watch_console_close(app.console_close)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.close()
        httpd.server_close()
