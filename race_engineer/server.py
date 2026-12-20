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

from . import __version__, bernie, debuglog, ducking, history, keys, netinfo, results_xml, streamdeck, voice
from .engineer import Engineer
from .model import SourceNotReady, session_kind
from .pitcalls import Call, PitCalls, gaps_figures, gaps_now_words, out_place_words
from .radio import Radio
from .radiolog import RadioLog
from .pitcalls import plans_words as pitcalls_plans_words
from .strategist import Strategist
from .team import Rules
from .traffic import Traffic, save_traffic
from .updater import CLOSE_GAME, EXIT_PORT_BUSY, game_running
from .voice import INFO, Speaker

WEB = Path(__file__).parent / "web"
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
BERNIE_BODY_MAX = 200           # POST /api/bernie: {"action": "ask"} or {"on": false}
CLAUDE_BODY_MAX = 4096          # POST /api/claude: a key is at most 300 characters
RESULTS_BODY_MAX = 1024         # POST /api/results-folder: {"folder": "D:\\..."} or {"folder": null}
UPDATE_BODY_MAX = 1024          # POST /api/update: {"action": ...} and one short value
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
                 allow_hosts=()):
        # Names the pages and the API answer to besides the addresses, localhost and this PC's own
        # name (--allow-host; name_allowed): any other name is refused (DNS rebinding).
        self.allow_hosts = allow_host_names(allow_hosts)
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
        self.traffic_calls = traffic_calls       # faster cars behind and blue flags (traffic.py, --traffic-calls)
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
        # Ask Bernie (bernie.py): the key, the pages' buttons and POST /api/bernie; on by default.
        self.bernie = bernie.AskBernie(on=ask_bernie, strategist=self.strategist)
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
        # Le Mans Ultimate's results file after each race (results_xml.py): the pending list, read by a
        # low-priority thread (App.start) only while no session is live and no game runs.
        self.results = results_xml.Watcher(Path(log_dir) if log_dir else None, settings_path,
                                           gate=lambda: game_running(self.live_game), busy=self.session_live)
        self._over_at: float | None = None       # when the race's flag was first seen (monotonic)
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
        self.engineer = Engineer(strategist=self.strategist, log_dir=self.log_dir, tyre_sets=self.tyre_sets,
                                 team=self.team, tracks_dir=getattr(self, "tracks_dir", None))
        if getattr(self, "bernie", None) is not None:
            self.bernie.reset()                  # nothing asked or on offer from the last session
        for part in (getattr(self, "radio", None), getattr(self, "calls", None)):
            forget = getattr(part, "forget", None)
            if forget is not None:               # the last session's calls still waiting: never said
                forget("session over")
        old = getattr(self, "radio_log", None)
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
        self.speaker.last = self.speaker.last_worded_at = None   # "Last call:" was the last session's; voice on/off stays
        self._session_id = getattr(self.source, "session_id", None)
        self._track_rev = None

    def _publish_track(self, snap) -> None:
        self._track_rev = getattr(self.source, "outline_rev", 0)
        extra = self.source.track_extra() if hasattr(self.source, "track_extra") else {}
        self.track_json = json.dumps({
            "name": snap.track_name, "length_m": round(snap.track_length_m), "rev": self._track_rev,
            "outline": self.source.track_outline(), **extra}).encode()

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

    def _wait(self, message: str) -> None:
        self._queue_results(left=True)           # the game gone (or between sessions): the race waits for its file
        self.waiting, self.error = message, None
        self._live = False
        log = getattr(self, "radio_log", None)
        if log is not None and log.is_live:
            # The game went away: the radio log is closed (nothing is written while the app waits).
            # If the same session comes back, its file goes on with the numbers going on too.
            log.close()
            self.radio_log = RadioLog(first_id=log.last_id)
            for part in (getattr(self, "radio", None), getattr(self, "calls", None)):
                if part is not None:
                    part.log = self.radio_log
        with self.lock:
            # The voice too, so it can be picked and tested on /setup before a game is running.
            self.state_json = json.dumps({"waiting": message, "server_time": time.time(),
                                          "voice": self.speaker.status(),
                                          "claude": self.claude_state(),
                                          "bernie": self.bernie_state()}).encode()

    def run_forever(self) -> None:
        finished_at = None
        while True:
            started = time.monotonic()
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
                state = self.engineer.update(snap)
                if snap.finished:
                    # The flag + RESULTS_AFTER_S: the race goes on the pending list for its results file.
                    self._over_at = self._over_at or started
                    if started - self._over_at > RESULTS_AFTER_S:
                        self._queue_results()
                        self._over_at = float("inf")
                if isinstance(state.get("stops"), dict):
                    state["stops"]["check"] = self.results.summary()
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
                # Faster cars behind and blue flags: their own level, between the pit calls and the gaps.
                # Made first, so an info call does not go in the same update and wait behind one.
                state["traffic"] = self.traffic.update(snap, state, self.engineer.profile)
                # The radio next: it says whether a car is close (state["radio"]["busy"]), and while one
                # is, the info calls wait (the radio's and the pit calls' own). The info calls are handed
                # to the voice only when it is free, so each is said at once with the figures it was
                # worded from (radio.py, pitcalls.py).
                free = self.speaker.free() and not self.traffic.calls
                self.radio.note_laps(snap)
                state["radio"] = self.radio.update(snap, state, self.engineer.lap_log, voice_free=free)
                radio_info = any(c.priority == INFO for c in self.radio.calls)
                pit = self.calls.update(state, voice_free=free and not radio_info, speaker_free=free)
                if any(getattr(w, "urgent", True) for w in pit):
                    # An urgent call goes now: a held radio call handed over this update waits for the
                    # next free moment instead (behind the urgent call it would be dropped as stale).
                    getattr(self.radio, "hold_back", lambda why: False)("a pit call goes first")
                for words in pit:
                    urgent = getattr(words, "urgent", True)
                    self._say(words, src="pit", urgent=urgent, stale_s=getattr(words, "stale_s", None))
                    if not urgent:                     # one info call at a time: the radio's wait for it
                        self.radio.spoke(words)
                for words in self.radio.calls:
                    self._say(words, src="radio", urgent=False, priority=words.priority, stale_s=words.stale_s,
                              tag=words.tag)
                for words in self.traffic.calls:
                    self._say(words, src="traffic", urgent=False, priority=words.priority, stale_s=words.stale_s,
                              tag=words.tag)
                self.speaker.precache(self.traffic.phrases())
                self._bernie_tick()                    # Ask Bernie: the plan worked out, said, lapsed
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
            self.first_pass.set()             # round once: a trial start may now say it is up
            time.sleep(max(0.0, self.period - (time.monotonic() - started)))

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
        """A voice's report on a line: to the radio log (_voice_event), and to the pit calls, which
        count a rejoin as heard only once the voice starts it (PitCalls.voice_event). Called with the
        voice's lock held: nothing here calls back into the voice. The ducker only queues it."""
        ducker = getattr(self, "ducker", None)
        if ducker is not None:
            ducker.voice_event(getattr(line, "id", None), status)
        _voice_event(line, status, info)
        b = getattr(self, "bernie", None)
        if b is not None:
            b.voice_event(getattr(line, "cid", None), status)    # the plan said: the 15 s to lock start
        calls = getattr(self, "calls", None)
        if calls is not None:
            try:
                calls.voice_event(getattr(line, "cid", None), status)
            except Exception:                    # noqa: BLE001 - a report must never stop the voice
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
             repeat: bool = False) -> bool:
        """Hand a call to the voice, with its number for the radio log (made here if the call did not
        come with one: the traffic calls, the keys' reports). `worded_at`: when its figures were read
        (the repeat key: those of the call it repeats, so its data age is honest)."""
        log = self.radio_log
        cid = getattr(words, "cid", None)
        if cid is None:
            cid = log.new_id()
            log.event("made", cid, src=src, tag=tag, priority=priority if priority is not None else 2 if urgent else 0,
                      words=str(words), figures=getattr(words, "figures", None), repeat=repeat or None)
        worded_at = getattr(words, "worded_at", None) or worded_at or time.time()
        ok = self.speaker.say(words, urgent=urgent, even_if_off=even_if_off, priority=priority, stale_s=stale_s,
                              tag=tag, cid=cid, worded_at=worded_at, owner=log)
        if not ok:
            log.event("dropped", cid, why="voice off")
        return ok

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
        """The app stops: the game's volume goes back at once, and the radio log gets its "end" line."""
        ducker = getattr(self, "ducker", None)
        if ducker is not None:
            ducker.close()
        results = getattr(self, "results", None)
        if results is not None:
            results.stop()
        self.radio_log.close()

    def start(self) -> None:
        ducker = getattr(self, "ducker", None)
        if ducker is not None:
            ducker.start()                  # its own thread: puts back a volume left lowered last time
        if self.speaker.on:
            self.speaker.warm()                  # load the Piper voice now, before the first call
        threading.Thread(target=self.run_forever, daemon=True).start()
        self.results.start()                     # the results files: a pass now, then every 10 s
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

    def key_action(self, action: str) -> tuple[bool, str]:
        """A key (or POST /api/key) asked for `action` (keys.ACTIONS). Does it and says so, briefly:
        "Plan B locked. Box lap 32." Returns (done, the words said)."""
        eng = self.engineer
        if action == "ask":
            return self.ask_bernie("key")
        if action == "repeat":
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
                    pid = next((p["id"] for p in plans if p.get("key") == st["guide"].get("key")), None)
                    words = words.replace("Plans ready. ", f"Plan {pid} is locked. " if pid else "A plan is locked. ", 1)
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
            elif (st.get("player") or {}).get("in_pit"):
                # In the pit lane the race order means little: where the car comes out instead.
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
        plan on offer locked. Off: nothing at all. A press while checking is ignored."""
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
        self._say(bernie.CHECKING_WORDS, src="bernie", urgent=True, tag="bernie")
        return True, bernie.CHECKING_WORDS

    def lock_bernie(self, how: str = "key") -> tuple[bool, str]:
        """Lock the plan on offer (a second press of the key, or "Lock this plan"): the usual lock, so
        the pit calls follow it. (False, why) when there is none open."""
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
            self.traffic_calls = self.traffic.calls_on = body["traffic"]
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

        def _send(self, body: bytes, ctype: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, status: int = 200) -> None:
            self._send(json.dumps(obj).encode(), "application/json", status)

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
            self.wfile.write(body)
            return True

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
                                   "ask_bernie": app.bernie.on})
            if path == "/api/claude":                   # the Claude link's status (never the key)
                return self._json(app.claude_info(self.client_address[0]))
            if path == "/api/streamdeck":               # the Stream Deck start key: this PC only
                return self._json(app.streamdeck_info(self.client_address[0]))
            if path == "/api/update":                   # updates: garage only (App.update_info)
                return self._json(app.update_info(self.client_address[0]))
            if path == "/api/results-folder":           # LMU's results folder: found or not, never the path
                return self._json(app.results_info(self.client_address[0]))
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
            if path == "/api/bernie":                   # Ask Bernie's buttons and switch: App.bernie_post has the rules
                status, reply = app.bernie_post(self.headers, self.rfile.read)
                return self._json(reply, status)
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
    if sp.engine == "piper":
        print(f"Voice: Piper {sp.speaker} ({voice.SPEAKERS.get(sp.speaker, 'VCTK speaker')}), speed {sp.speed:g}")
    else:
        print(f"Voice: Windows voice, speed {sp.speed:g}"
              + (f" (Piper voice: {sp.piper.reason})" if sp.piper.state == "missing" else ""))
    print(keys_line(app.keys_status(), app.key_settings))
    print(ducking.words(getattr(app, "ducking_setting", None), dry_run=bool(os.environ.get(voice.DRYRUN_ENV))))
    if app.waiting:
        print(app.waiting)
    # Closing the console window (the usual way to stop the packaged app) never reaches the
    # finally below: Windows ends the process. Put a lowered game back up first.
    if getattr(app, "ducker", None) is not None and not os.environ.get(voice.DRYRUN_ENV):
        app.console_watch = ducking.watch_console_close(app.ducker.close)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.close()
        httpd.server_close()
