"""Web server for the second screen. Standard library only, so the rig needs nothing but Python."""
from __future__ import annotations

import json
import socket
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import history, netinfo
from .engineer import Engineer
from .model import SourceNotReady
from .pitcalls import PitCalls, Speaker
from .strategist import Strategist
from .team import Rules

WEB = Path(__file__).parent / "web"
PAGES = {"/": "index.html", "/index.html": "index.html", "/review": "review.html", "/pit": "pit.html"}


class App:
    """Polls the telemetry source, keeps the latest state, restarts the demo race when it ends."""

    def __init__(self, make_source, *, log_dir: str = "logs", tyre_sets: int | None = None,
                 use_claude: bool = True, restart_after_finish: bool = False, hz: float = 10.0,
                 voice: bool = False, team: Rules | None = None, gap_calls: bool = True,
                 sector_calls: bool = True):
        self.speaker = Speaker(on=voice)         # spoken pit calls on this PC; the pit page can switch it
        # The once-a-lap gaps and the new best sectors, spoken with the pit calls (--gap-calls, --sector-calls).
        self.gap_calls, self.sector_calls = gap_calls, sector_calls
        self.make_source = make_source
        self.log_dir = log_dir
        self.tyre_sets = tyre_sets
        self.team = team                         # the race's driver rules (team races), from the command line
        self.restart = restart_after_finish
        self.period = 1.0 / hz
        self.strategist = Strategist(enabled=use_claude)
        self.lock = threading.Lock()
        self.state_json = b"{}"
        self.summary_json = b"{}"
        self.track_json = b"{}"
        self.laps_json = b"[]"
        self.error: str | None = None
        self._last_printed: str | None = None     # the last error written to the console
        self.waiting: str | None = None
        self.lan, self.port, self.addresses = False, None, []   # filled in by serve()
        self._start_session()

    def _start_session(self) -> None:
        self.source = self.make_source()
        try:
            snap = self.source.poll()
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
        """Fresh fuel, tyre and lap records: at start-up and whenever the source says the session changed."""
        self.engineer = Engineer(strategist=self.strategist, log_dir=self.log_dir, tyre_sets=self.tyre_sets,
                                 team=self.team)
        self.calls = PitCalls(gap_calls=self.gap_calls, sector_calls=self.sector_calls)
        self.speaker.last = None                 # "Last call:" was the last session's; voice on/off stays
        self._session_id = getattr(self.source, "session_id", None)
        self._track_rev = None

    def _publish_track(self, snap) -> None:
        self._track_rev = getattr(self.source, "outline_rev", 0)
        extra = self.source.track_extra() if hasattr(self.source, "track_extra") else {}
        self.track_json = json.dumps({
            "name": snap.track_name, "length_m": round(snap.track_length_m), "rev": self._track_rev,
            "outline": self.source.track_outline(), **extra}).encode()

    def _wait(self, message: str) -> None:
        self.waiting, self.error = message, None
        with self.lock:
            self.state_json = json.dumps({"waiting": message, "server_time": time.time()}).encode()

    def run_forever(self) -> None:
        finished_at = None
        while True:
            started = time.monotonic()
            try:
                snap = self.source.poll()
                if getattr(self.source, "session_id", None) != self._session_id:
                    self._new_engineer()               # new track, session or car in the live game
                if getattr(self.source, "outline_rev", 0) != self._track_rev:
                    self._publish_track(snap)          # a live source records the map as cars go round
                state = self.engineer.update(snap)
                if hasattr(self.source, "follow"):     # the simulated driver obeys the locked plan
                    self.source.follow(self.engineer.orders)
                if hasattr(self.source, "advise"):     # ... and, in a team race, the recommended stop
                    self.source.advise(state.get("next_stop"))
                state["session"]["track_rev"] = self._track_rev
                state["server_time"] = time.time()
                for words in self.calls.update(state):
                    self.speaker.say(words)
                state["voice"] = self.speaker.status()
                with self.lock:
                    self.state_json = json.dumps(state).encode()
                    self.summary_json = json.dumps(
                        {"race": self.engineer.summary(state), "plans": state["plans"], "call": state["call"]},
                        default=str).encode()
                    self.laps_json = json.dumps(self.engineer.lap_log).encode()
                self.error = self.waiting = None
                if snap.finished and self.restart:
                    finished_at = finished_at or started
                    if started - finished_at > 20:
                        finished_at = None
                        self._start_session()
            except SourceNotReady as exc:
                self._wait(str(exc))
            except Exception as exc:          # keep serving the last good state, marked as stopped
                self._show_error(exc)
            time.sleep(max(0.0, self.period - (time.monotonic() - started)))

    def _show_error(self, exc: Exception) -> None:
        error = f"{type(exc).__name__}: {exc}"
        if error != self._last_printed:       # once per distinct error, so the console is not flooded
            self._last_printed = error
            traceback.print_exc()
        self.error = error
        with self.lock:
            try:
                last = json.loads(self.state_json)
                last["error"] = error         # the pages show "Data stopped" while this is set
                self.state_json = json.dumps(last).encode()
            except ValueError:
                pass

    def start(self) -> None:
        threading.Thread(target=self.run_forever, daemon=True).start()


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):          # stay quiet; the console is for the driver
            pass

        def _send(self, body: bytes, ctype: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, status: int = 200) -> None:
            self._send(json.dumps(obj).encode(), "application/json", status)

        def do_GET(self):
            url = urlparse(self.path)
            path = url.path
            if path in PAGES:
                return self._send((WEB / PAGES[path]).read_bytes(), "text/html; charset=utf-8")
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
                                   "claude": app.strategist.status})
            self._json({"error": "not found"}, 404)

        def do_POST(self):
            path = urlparse(self.path).path
            if path not in ("/api/select", "/api/voice"):
                return self._json({"error": "not found"}, 404)
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if 0 < length <= 200 else {}
            except (ValueError, UnicodeDecodeError):
                body = None
            if path == "/api/voice":                   # {"on": true/false} and/or {"test": true}
                if not isinstance(body, dict) or not isinstance(body.get("on", True), bool):
                    return self._json({"error": "send on: true or false, or test: true"}, 400)
                if "on" in body:
                    app.speaker.on = body["on"]
                if body.get("test") is True:
                    app.speaker.say("Race engineer voice check. Box this lap.", even_if_off=True)
                return self._json({"ok": True, **app.speaker.status()})
            plan_id = body.get("id") if isinstance(body, dict) else "?"
            if plan_id not in ("A", "B", "C", "U", "D", None):     # U, D: the undercut and the cover
                return self._json({"error": "id must be A, B, C, U, D or null"}, 400)
            app.engineer.select_plan(plan_id)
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


def serve(app: App, host: str, port: int) -> None:
    try:
        httpd = _Server((host, port), make_handler(app))
    except OSError as exc:
        print(f"Cannot open port {port}: {exc.strerror or exc}.")
        print(f"Is the race engineer already running? Close it, or start this one with --port {port + 2}.")
        raise SystemExit(1)
    httpd.daemon_threads = True
    app.lan = host != "127.0.0.1"
    app.port = port
    app.addresses = netinfo.lan_addresses() if app.lan else []
    app.start()
    for line in netinfo.startup_lines(host, port, app.addresses, frozen=getattr(sys, "frozen", False)):
        print(line)
    print(f"Claude link: {app.strategist.status}")
    print(f"Pit screen for driving: /pit   Spoken pit calls: {'on' if app.speaker.on else 'off'}")
    if app.waiting:
        print(app.waiting)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
