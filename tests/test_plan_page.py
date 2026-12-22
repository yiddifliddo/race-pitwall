"""The Race plan page and the practice data run's button, as the server gives them
(race_engineer/server.py): the page at /plan, GET /api/plan, GET /api/plan/figures,
POST /api/plan/spreads, POST /api/plan, POST /api/datarun, and "baseline" and "data_run" in
/api/state.

A real server on 127.0.0.1 on a port from RACE_ENGINEER_TEST_PORTS, over the demo race stepped by
the test (never the wall clock), with the voice off (nothing is played) and no plan picker link
(never the network). Every file is written in a temporary folder: never the worktree's logs or
tracks. Other names and LAN addresses are sent in the Host and Origin headers only: nothing is
looked up or reached. Every wait has an end."""
import http.client
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import datarun, raceplan, server  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.model import SourceNotReady  # noqa: E402
from race_engineer.server import App, make_handler  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402
from race_engineer.strategist import Strategist  # noqa: E402
from race_engineer.team import Rules  # noqa: E402
from race_engineer.voice import PiperVoice, Speaker  # noqa: E402

LAN = "192.168.1.50"
TRACK = "Demo Circuit"                     # the demo race's track
CAR, CLS = "Sim Hypercar", "Hypercar"      # ... and its car MODEL and class (made up by the simulator)
SAFETY = {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
          "Content-Security-Policy": "frame-ancestors 'none'"}
# The owner's example: a load of about 30 laps, a race of 94.
TYPED = {"lap_s": 104.0, "fuel_per_lap": 3.24, "capacity_l": 100.0}


class _EndLoop(BaseException):
    """Ends App.run_forever in a test (it only catches Exception)."""


class QuietSpeaker(Speaker):
    """A Speaker whose voice is never started, so these tests never make a sound."""

    def __init__(self):
        class FakeWindows:
            available = True

            def set_speed(self, speed):
                pass

            def close(self):
                pass
        super().__init__(on=False, windows=FakeWindows(), piper=PiperVoice(None))

    def _say_windows(self, line):
        pass


class Source:
    """The demo race, stepped `dt` seconds of the session at each poll. `stop` ends the loop."""

    def __init__(self, sim, extra=None, dt=0.2):
        self.sim, self.extra, self.dt = sim, dict(extra or {}), dt
        self.session_id = 1
        self.stop = False

    def poll(self):
        if self.stop:
            raise _EndLoop
        self.sim.step(self.dt)
        snap = self.sim.snapshot()
        return replace(snap, extra={**snap.extra, **self.extra})

    def track_outline(self):
        return self.sim.track_outline()


class NoGame:
    """A source with no game running."""
    session_id = None

    def poll(self):
        raise SourceNotReady("Waiting for the game")


def free_port():
    first, _, last = os.environ.get("RACE_ENGINEER_TEST_PORTS", "8780-8789").partition("-")
    for port in range(int(first), int(last or first) + 1):
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise unittest.SkipTest("no free port in RACE_ENGINEER_TEST_PORTS")


def folder_now(folder) -> dict:
    """Every file under a folder with its bytes: what a request that changes nothing leaves as it was."""
    return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(Path(folder).rglob("*")) if p.is_file()}


class ServerCase(unittest.TestCase):
    """An App with its log folder in a temporary folder, behind a real server. `live()` starts the
    app's own loop over the demo race; without it the app has polled once and no session is live."""
    team = None
    logs = True

    def make_source(self):
        return Source(Simulator(race_minutes=60, seed=3))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.logs_dir = self.tmp / "logs"
        self.logs_dir.mkdir()
        self.source = self.make_source()
        self.app = App(lambda: self.source, log_dir=str(self.logs_dir) if self.logs else None, use_claude=False,
                       strategist=Strategist(enabled=False), voice=False, hz=200.0, team=self.team)
        self.app.speaker = QuietSpeaker()                            # never a sound
        self.addCleanup(self.app.close)
        self.port = free_port()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), make_handler(self.app))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.loop = None
        # What no answer may carry: this test's folders, the home folder, a drive path.
        self.private = [str(self.tmp), self.tmp.name, str(Path.home()), str(ROOT)]

    def live(self):
        """Start the app's loop on a thread of its own and wait for a session to be live."""
        def run():
            try:
                self.app.run_forever()
            except _EndLoop:
                pass
        self.loop = threading.Thread(target=run, daemon=True)
        self.loop.start()
        self.addCleanup(self.end_loop)
        self.until(self.app.session_live, "a live session")

    def end_loop(self):
        self.source.stop = True
        if self.loop is not None:
            self.loop.join(timeout=10)
            self.assertFalse(self.loop.is_alive(), "the app's loop did not end")

    def until(self, check, what, seconds=10.0):
        """Wait for `check()` to be true: at most `seconds`, then the test fails."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            got = check()
            if got:
                return got
            time.sleep(0.01)
        self.fail(f"waited {seconds} s for {what}")

    def request(self, method, path, body=None, *, raw=None, host=None, origin=None, ctype="application/json"):
        """(status, the JSON answer or the bytes, the headers). Every JSON answer is checked for a
        path or a folder on the way."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        headers = {"Host": host or f"127.0.0.1:{self.port}"}
        if origin:
            headers["Origin"] = origin
        data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
        if data is not None and ctype:
            headers["Content-Type"] = ctype
        conn.request(method, path, body=data, headers=headers)
        resp = conn.getresponse()
        got, head = resp.read(), dict(resp.getheaders())
        if (head.get("Content-Type") or "").startswith("application/json"):
            if path.startswith(("/api/plan", "/api/datarun")):
                self.no_path_in(got)
            return resp.status, json.loads(got), head
        return resp.status, got, head

    def no_path_in(self, raw: bytes):
        text = raw.decode("utf-8")
        for bad in self.private:
            self.assertNotIn(bad.lower(), text.lower())
            self.assertNotIn(json.dumps(bad)[1:-1].lower(), text.lower())
        self.assertNotRegex(text, r"[A-Za-z]:\\\\|[A-Za-z]:/|\\\\")       # a drive path, a backslash

    def state(self):
        return json.loads(self.app.state_json)

    def figures(self, **q):
        status, got, _ = self.request("GET", "/api/plan/figures?" + urlencode(q))
        self.assertEqual(status, 200, got)
        self.assertIs(got["ok"], True)
        return got

    def refused(self, status, got, want: int):
        """A refusal: the status, and {"ok": false, "error": plain words} with nothing else."""
        self.assertEqual(status, want, got)
        self.assertIs(got["ok"], False)
        self.assertIsInstance(got["error"], str)
        self.assertTrue(got["error"].strip())
        self.assertNotIn("Traceback", got["error"])
        self.assertNotIn("Error", got["error"])

    def spread_question(self, **kw):
        return {"game": "sim", "track": TRACK, "car": CAR, "cls": CLS, "kind": "dry", "race": {"laps": 94},
                "typed": dict(TYPED), "tyre_sets": None, "formation_laps": 0, **kw}

    def plan_from(self, question, answer, key="short_first"):
        """The plan the page sends for a spread (plan.html planFrom): numbers and fixed words only."""
        sp = next(s for s in answer["spreads"] if s["key"] == key)
        race = dict(question["race"], formation_laps=question["formation_laps"])
        if question["tyre_sets"]:
            race["tyre_sets"] = question["tyre_sets"]
        return {"game": question["game"], "track": question["track"], "car": question["car"], "cls": question["cls"],
                "race": race, "shape": sp["key"], "stop_laps": sp["stop_laps"], "new_tyres": sp["new_tyres"],
                "start": {k: v for k, v in sp["start"].items() if isinstance(v, (int, float))},
                "fig": {k: f["v"] for k, f in answer["fig"].items() if isinstance(f["v"], (int, float))}}

    def a_plan(self, **kw):
        return {"game": "sim", "track": TRACK, "car": CAR, "cls": CLS, "race": {"minutes": 60},
                "shape": "short_first", "stop_laps": [9, 22], "new_tyres": [False, True],
                "start": {"fuel_l": 36.0, "fuel_laps": 10.0},
                "fig": {"lap_s": 104.0, "fuel_per_lap": 3.6, "capacity_l": 90.0}, **kw}

    def stops(self, laps, **kw):
        """a_plan with these stop laps, one tyre choice a stop."""
        return self.a_plan(stop_laps=list(laps), new_tyres=[False] * len(laps), **kw)

    def plan_file(self):
        return self.logs_dir / raceplan.FILE_NAME


# -- the page ----------------------------------------------------------------------------------------

class ThePageTests(ServerCase):
    def test_the_race_plan_page_is_served_at_plan_with_every_header_the_other_pages_get(self):
        self.assertEqual(server.PAGES["/plan"], "plan.html")
        self.assertNotIn("/plan.html", server.PAGES)
        status, body, head = self.request("GET", "/plan")
        self.assertEqual(status, 200)
        self.assertEqual(body, (ROOT / "race_engineer" / "web" / "plan.html").read_bytes())
        self.assertEqual(head["Content-Type"], "text/html; charset=utf-8")
        self.assertEqual(head["Cache-Control"], "no-store")
        self.assertEqual(head["Content-Length"], str(len(body)))
        for name, value in SAFETY.items():
            self.assertEqual(head[name], value)
        # The same headers as Setup's page, name for name.
        _, _, setup = self.request("GET", "/setup")
        self.assertEqual(sorted(k for k in head if k not in ("Date", "Server", "Content-Length")),
                         sorted(k for k in setup if k not in ("Date", "Server", "Content-Length")))
        self.assertEqual(self.request("GET", "/plan?x=1")[0], 200)      # a query does not hide the page
        for other in ("/plan.html", "/plan/", "/PLAN", "/web/plan.html"):
            self.assertEqual(self.request("GET", other)[0], 404, other)

    def test_every_answer_of_the_race_plan_has_the_safety_headers_and_is_never_kept_by_a_browser(self):
        asks = [("GET", "/api/plan", None), ("GET", "/api/plan/figures", None), ("GET", "/api/plan/figures?game=x", None),
                ("POST", "/api/plan/spreads", self.spread_question()), ("POST", "/api/plan/spreads", {}),
                ("POST", "/api/plan", {"clear": True}), ("POST", "/api/plan", {}), ("POST", "/api/datarun", {"on": False}),
                ("POST", "/api/datarun", {}), ("GET", "/api/datarun", None), ("PUT", "/api/plan", {})]
        for method, path, body in asks:
            with self.subTest(method=method, path=path, body=body):
                _, _, head = self.request(method, path, body)
                self.assertEqual(head["Content-Type"], "application/json")
                self.assertEqual(head["Cache-Control"], "no-store")
                for name, value in SAFETY.items():
                    self.assertEqual(head[name], value)

    def test_a_name_that_is_not_this_pcs_is_refused_on_the_page_and_every_address_of_it(self):
        host = f"rebind.example:{self.port}"
        for method, path, body in (("GET", "/plan", None), ("GET", "/api/plan", None), ("GET", "/api/plan/figures", None),
                                   ("POST", "/api/plan/spreads", self.spread_question()),
                                   ("POST", "/api/plan", {"plan": self.a_plan()}), ("POST", "/api/plan", {"clear": True}),
                                   ("POST", "/api/datarun", {"on": True}), ("PUT", "/api/plan", {})):
            with self.subTest(method=method, path=path):
                status, raw, head = self.request(method, path, body, host=host, origin=f"http://{host}")
                self.assertEqual(status, 403)
                self.assertTrue(head["Content-Type"].startswith("text/plain"))
                self.assertIn(b"rebind.example", raw)
        self.assertFalse(self.plan_file().exists())
        self.assertIsNone(self.app._race_plan)

    def test_each_address_takes_one_method_and_says_which(self):
        for method, path, allow in (("GET", "/api/plan/spreads", "POST"), ("GET", "/api/datarun", "POST"),
                                    ("POST", "/api/plan/figures", "GET"), ("PUT", "/api/plan", "GET, POST"),
                                    ("DELETE", "/api/plan", "GET, POST"), ("PATCH", "/api/plan/spreads", "POST"),
                                    ("PUT", "/api/datarun", "POST"), ("DELETE", "/api/plan/figures", "GET")):
            with self.subTest(method=method, path=path):
                status, got, head = self.request(method, path, {"on": True} if method != "GET" else None)
                self.refused(status, got, 405)
                self.assertEqual(head["Allow"], allow)
        self.assertFalse(self.plan_file().exists())
        self.assertIsNone(self.app._run_now)
        # Elsewhere the standard answers stay as they were.
        self.assertEqual(self.request("PUT", "/api/state", {})[0], 501)
        self.assertEqual(self.request("POST", "/plan", {})[0], 404)


# -- GET /api/plan and /api/plan/figures -------------------------------------------------------------

class NoSessionTests(ServerCase):
    def make_source(self):
        return NoGame()

    def test_with_no_session_there_is_no_car_no_book_and_no_plan(self):
        status, got, _ = self.request("GET", "/api/plan")
        self.assertEqual((status, got), (200, {"ok": True, "now": None, "book": [], "saved": None, "team": False,
                                               "book_problem": None}))

    def test_the_state_with_no_session_has_baseline_and_data_run_as_null(self):
        status, got, _ = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertIn("waiting", got)
        self.assertIn("baseline", got)
        self.assertIn("data_run", got)
        self.assertIsNone(got["baseline"])
        self.assertIsNone(got["data_run"])

    def test_with_no_session_the_data_run_is_not_started_and_says_why(self):
        status, got, _ = self.request("POST", "/api/datarun", {"on": True})
        self.refused(status, got, 409)
        self.assertEqual(got, {"ok": False, "data_run": None, "error": server.DATARUN_NO_SESSION})
        # Switching it off with nothing on is done, not an error.
        status, got, _ = self.request("POST", "/api/datarun", {"on": False})
        self.assertEqual((status, got), (200, {"ok": True, "data_run": None}))

    def test_the_figures_with_nothing_known_are_the_assumed_ones(self):
        got = self.figures()
        self.assertIs(got["known"], False)
        self.assertEqual(got["fig"], json.loads(json.dumps(raceplan.figures())))
        self.assertEqual(set(got["fig"]), set(raceplan.FIGURES))
        for name, f in got["fig"].items():
            self.assertEqual(set(f), {"v", "from", "n", "at"}, name)
        self.assertEqual(got["fig"]["refuel_l_per_s"]["from"], "assumed")
        self.assertIsNone(got["fig"]["fuel_per_lap"]["v"])


class TeamTests(ServerCase):
    team = Rules(drivers=("A", "B"))

    def test_team_drivers_set_are_said_so_the_page_can_say_solo_cars_for_now(self):
        self.assertIs(self.request("GET", "/api/plan")[1]["team"], True)


class ReadTests(ServerCase):
    def put(self, car=CAR, cls=CLS, track=TRACK, kind="dry", at="2026-12-20", **fig):
        fig = fig or {"fuel_per_lap": {"v": 3.21, "n": 14, "from": "measured"},
                      "fuel_ratio_lap": {"v": 0.84, "n": 14, "from": "measured"},
                      "energy_per_lap": {"v": 3.3, "n": 14, "from": "measured"},
                      "capacity_l": {"v": 90.0, "n": None, "from": "game"}}
        # Another CarBook on the same file, as the Engineer's data run writes it.
        self.assertTrue(datarun.CarBook(self.logs_dir).put("sim", track, car, kind, cls, fig, at))

    def test_a_car_measured_in_a_data_run_shows_as_measured_in_the_figures_and_in_the_book(self):
        self.put()
        status, got, _ = self.request("GET", "/api/plan")
        self.assertEqual(status, 200)
        self.assertEqual(len(got["book"]), 1)
        row = got["book"][0]
        self.assertEqual({k: row[k] for k in ("game", "track", "car", "cls", "kind", "at", "runs")},
                         {"game": "sim", "track": TRACK, "car": CAR, "cls": CLS, "kind": "dry", "at": "2026-12-20",
                          "runs": 1})
        self.assertEqual(got["book"], json.loads(json.dumps(datarun.CarBook(self.logs_dir).rows())))
        got = self.figures(game="sim", track=TRACK, car=CAR, cls=CLS, kind="dry")
        self.assertIs(got["known"], True)
        self.assertEqual(got["fig"]["fuel_per_lap"], {"v": 3.21, "from": "measured", "n": 14, "at": "2026-12-20"})
        self.assertEqual(got["fig"]["fuel_ratio_lap"]["from"], "measured")
        self.assertEqual(got["fig"]["capacity_l"], {"v": 90.0, "from": "game", "n": None, "at": "2026-12-20"})
        self.assertEqual(got["fig"]["tyre_change_s"]["from"], "assumed")
        # It is what raceplan.figures makes of the entry, figure for figure.
        entry = datarun.CarBook(self.logs_dir).entry("sim", TRACK, CAR, "dry")
        self.assertEqual(got["fig"], json.loads(json.dumps(raceplan.figures(car_entry=entry))))

    def test_practice_track_data_required_until_practice_data_is_stored_and_then_when_it_was_measured(self):
        q = dict(game="sim", track=TRACK, car=CAR, cls=CLS, kind="dry")
        got = self.figures(**q)
        self.assertEqual((got["practice_required"], got["measured"]), (True, None))
        # A practice session in the lap logs here in this class is practice data: not required.
        folder = self.logs_dir / server.track_slug(TRACK)
        folder.mkdir()
        rows = [{"type": "session", "track": TRACK, "cls": CLS, "game": "sim", "session_kind": "Practice"}]
        rows += [{"lap": n + 1, "clean": True, "lap_time_s": 104.0} for n in range(3)]
        (folder / "20261201-100000.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        with mock.patch.object(server, "PLAN_SEED_KEEP_S", 0.0):
            self.assertEqual(self.figures(**q)["practice_required"], False)
            self.assertEqual(self.figures(**dict(q, cls="LMP2", car="Sim LMP2"))["practice_required"], True)
        # A data run in the car book: not required, and when it was measured with the track's temperature.
        self.assertTrue(datarun.CarBook(self.logs_dir).put(
            "sim", "Other Track", CAR, "wet", CLS, {"fuel_per_lap": {"v": 3.2, "n": 9, "from": "measured"}},
            "2026-12-20", temps={"track_temp_c": 31.0, "air_temp_c": 22.0}))
        got = self.figures(**dict(q, track="Other Track"))
        self.assertEqual((got["practice_required"], got["measured"]), (False, None))      # (on wets only)
        got = self.figures(**dict(q, track="Other Track", kind="wet"))
        self.assertEqual((got["practice_required"], got["measured"]),
                         (False, {"at": "2026-12-20", "runs": 1, "track_temp_c": 31.0, "air_temp_c": 22.0}))
        book = self.request("GET", "/api/plan")[1]["book"]
        self.assertEqual((book[0]["track_temp_c"], book[0]["air_temp_c"]), (31.0, 22.0))

    def test_a_damaged_car_book_is_said_in_plain_words_with_no_path(self):
        self.put()
        self.assertIsNone(self.request("GET", "/api/plan")[1]["book_problem"])
        (self.logs_dir / datarun.BOOK_NAME).write_text('{"v": 1, "cars": [nope', encoding="utf-8")
        status, got, _ = self.request("GET", "/api/plan")       # (every answer is checked for a path)
        self.assertEqual(status, 200)
        self.assertEqual(got["book"], [])
        self.assertIsInstance(got["book_problem"], str)
        self.assertIn("car book", got["book_problem"])
        self.assertIn("damaged", got["book_problem"])
        self.assertNotIn(str(self.logs_dir), got["book_problem"])
        self.assertNotIn("Error", got["book_problem"])
        self.assertTrue((self.logs_dir / datarun.BAD_NAME).exists())     # put aside, not lost
        self.assertIs(self.figures(game="sim", track=TRACK, car=CAR, cls=CLS)["known"], False)

    def test_another_car_another_track_or_another_kind_of_tyre_is_not_that_car(self):
        self.put()
        for q in (dict(game="sim", track=TRACK, car="Sim LMP2", cls="LMP2", kind="dry"),
                  dict(game="sim", track="Other Track", car=CAR, cls=CLS, kind="dry"),
                  dict(game="sim", track=TRACK, car=CAR, cls=CLS, kind="wet"),
                  dict(game="lmu", track=TRACK, car=CAR, cls=CLS, kind="dry")):
            with self.subTest(q=q):
                got = self.figures(**q)
                self.assertIs(got["known"], False)
                self.assertIsNone(got["fig"]["fuel_per_lap"]["v"])

    def test_a_car_whose_model_is_not_known_is_looked_up_by_its_class(self):
        self.put(car=None, cls="LMGT3", fuel_per_lap={"v": 2.9, "n": 9, "from": "measured"})
        for q in (dict(game="sim", track=TRACK, car="", cls="LMGT3", kind="dry"),
                  dict(game="sim", track=TRACK, cls="LMGT3"),                 # no car, no kind: dry
                  dict(game="sim", track=TRACK, car="LMGT3", cls="LMGT3")):
            with self.subTest(q=q):
                got = self.figures(**q)
                self.assertIs(got["known"], True)
                self.assertEqual(got["fig"]["fuel_per_lap"]["v"], 2.9)
        # No car and no class: nothing is refused, nothing is known.
        got = self.figures(game="sim", track=TRACK, car="", cls="")
        self.assertIs(got["known"], False)

    def test_earlier_sessions_in_the_lap_logs_show_as_history(self):
        folder = self.logs_dir / "demo-circuit"
        folder.mkdir()
        rows = [{"type": "session", "track": TRACK, "cls": CLS, "game": "sim"}]
        rows += [{"lap": i + 1, "clean": True, "lap_time_s": 104.2, "fuel_used_l": 3.3, "energy_used": 3.1,
                  "tyre_wear": [0.5, 0.6, 0.4, 0.4]} for i in range(5)]
        (folder / "20261201-120000.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
        got = self.figures(game="sim", track=TRACK, car=CAR, cls=CLS, kind="dry")
        self.assertIs(got["known"], False)
        self.assertEqual(got["fig"]["fuel_per_lap"], {"v": 3.3, "from": "history", "n": 5, "at": None})
        self.assertEqual(got["fig"]["lap_s"]["v"], 104.2)
        self.assertEqual(got["fig"]["wear_per_lap"]["v"], 0.6)       # the wheel that wears fastest
        # Another class, or wets, has no such laps.
        self.assertIsNone(self.figures(game="sim", track=TRACK, car="Sim LMP2", cls="LMP2")["fig"]["fuel_per_lap"]["v"])
        self.assertIsNone(self.figures(game="sim", track=TRACK, car=CAR, cls=CLS, kind="wet")["fig"]["fuel_per_lap"]["v"])
        # The car book comes before them.
        self.put()
        self.assertEqual(self.figures(game="sim", track=TRACK, car=CAR, cls=CLS)["fig"]["fuel_per_lap"]["from"], "measured")

    def test_the_lap_logs_are_not_read_again_at_every_question(self):
        with mock.patch.object(server.history, "seed", return_value=None) as seed:
            for _ in range(5):
                self.figures(game="sim", track=TRACK, car=CAR, cls=CLS)
                self.request("POST", "/api/plan/spreads", self.spread_question())
            self.assertEqual(seed.call_count, 1)
            self.figures(game="sim", track=TRACK, car=CAR, cls=CLS, kind="wet")      # another question
            self.assertEqual(seed.call_count, 2)
            # After PLAN_SEED_KEEP_S they are read again.
            with mock.patch.object(server, "PLAN_SEED_KEEP_S", 0.0):
                self.figures(game="sim", track=TRACK, car=CAR, cls=CLS)
            self.assertEqual(seed.call_count, 3)
        self.assertIs(seed.call_args.args[0], self.app.log_dir)
        self.assertEqual(seed.call_args.args[1:], ("demo-circuit", CLS, "dry", "dry"))

    def test_the_gets_change_nothing(self):
        self.put()
        self.assertEqual(self.request("POST", "/api/plan", {"plan": self.a_plan()})[0], 200)
        before, rev, kept = folder_now(self.tmp), self.app._plan_rev, self.app._race_plan
        for path in ("/plan", "/api/plan", "/api/plan?x=1", "/api/plan/figures",
                     "/api/plan/figures?" + urlencode(dict(game="sim", track=TRACK, car=CAR, cls=CLS, kind="dry")),
                     "/api/plan/figures?" + urlencode(dict(game="sim", track=TRACK, car="", cls="", kind="wet")),
                     "/api/plan/figures?game=nope", "/api/plan/spreads", "/api/datarun", "/api/state"):
            with self.subTest(path=path):
                self.request("GET", path)
        self.assertEqual(folder_now(self.tmp), before)
        self.assertEqual(self.app._plan_rev, rev)
        self.assertIs(self.app._race_plan, kept)
        self.assertEqual(sorted(before), ["logs\\car-book.json", "logs\\race-plan.json"] if os.sep == "\\"
                         else ["logs/car-book.json", "logs/race-plan.json"])

    def test_a_bad_question_for_the_figures_is_refused_in_words_that_never_say_it_back(self):
        marks = "zqzq"                         # in every bad value: it must never come back
        bad = [("game", "rf2" + marks), ("kind", "slick" + marks), ("track", "..\\..\\" + marks),
               ("track", "C:\\logs\\" + marks), ("track", "/etc/" + marks), ("track", "a/b" + marks),
               ("track", ".." + marks), ("car", marks + "x" * 80), ("cls", marks + "\x00"), ("car", marks + ":stream"),
               ("cls", "  " + marks), ("nope", marks)]
        for key, value in bad:
            with self.subTest(key=key, value=value[:20]):
                status, got, _ = self.request("GET", "/api/plan/figures?" + urlencode({key: value}))
                self.refused(status, got, 400)
                self.assertEqual(set(got), {"ok", "error"})
                self.assertNotIn(marks, json.dumps(got))
        for query, want in (("game=sim&game=lmu", 400), ("track", 400), ("track=%ff%fe", 400), ("&&", 400),
                            ("a=1&b=2&c=3&d=4&e=5&f=6", 400), ("track=" + "x" * server.PLAN_QUERY_MAX, 414)):
            with self.subTest(query=query[:30]):
                status, got, _ = self.request("GET", "/api/plan/figures?" + query)
                self.refused(status, got, want)
        self.assertEqual(folder_now(self.tmp), {})


class LiveReadTests(ServerCase):
    def make_source(self):
        return Source(Simulator(race_minutes=60, seed=3), extra={
            "pit_times": {"refuel_l_per_s": 2.2, "tyre_change_s": 21.0, "pit_lane_loss_s": 27.5},
            "fuel_ratio_max": 1.2, "entry": "Team Nobody 94", "driver": "Nobody"})

    def test_the_live_session_is_given_with_the_car_model_and_nothing_of_an_entry(self):
        self.live()
        status, got, _ = self.request("GET", "/api/plan")
        self.assertEqual(status, 200)
        self.assertEqual(got["now"], {"game": "sim", "track": TRACK, "car": CAR, "cls": CLS, "kind": "dry", "live": True,
                                      "sessions": {"60": None, "90": None}})
        self.assertNotIn("Nobody", json.dumps(got))
        self.assertEqual(set(got), {"ok", "now", "book", "saved", "team", "book_problem"})
        self.assertIs(got["team"], False)

    def test_the_practice_sessions_done_are_given_for_the_session_s_car_and_every_book_row(self):
        self.live()
        book = datarun.CarBook(self.logs_dir)
        self.assertTrue(book.put("sim", TRACK, CAR, "dry", CLS, {"capacity_l": 88.0}, "2026-12-20", session="60"))
        got = self.request("GET", "/api/plan")[1]
        self.assertEqual(got["now"]["sessions"], {"60": "2026-12-20", "90": None})
        row = next(r for r in got["book"] if r["car"] == CAR and r["track"] == TRACK)
        self.assertEqual(row["sessions"], {"60": "2026-12-20", "90": None})
        self.assertTrue(book.put("sim", TRACK, CAR, "dry", CLS, {"capacity_l": 88.0}, "2026-12-21", session="90"))
        self.assertTrue(book.put("sim", TRACK, CAR, "dry", CLS, {"capacity_l": 88.0}, "2026-12-22"))   # ended early
        got = self.request("GET", "/api/plan")[1]
        self.assertEqual(got["now"]["sessions"], {"60": "2026-12-20", "90": "2026-12-21"})
        self.assertEqual(next(r for r in got["book"] if r["car"] == CAR)["sessions"], {"60": "2026-12-20", "90": "2026-12-21"})
        # Another tyre kind is its own entry: nothing done there.
        self.assertTrue(book.put("sim", TRACK, CAR, "wet", CLS, {"capacity_l": 88.0}, "2026-12-22"))
        rows = {r["kind"]: r["sessions"] for r in self.request("GET", "/api/plan")[1]["book"] if r["car"] == CAR}
        self.assertEqual(rows["wet"], {"60": None, "90": None})
        # The state carries the same for the session's own car, under its own name.
        self.until(lambda: (self.request("GET", "/api/state")[1].get("data_run_sessions") or {}).get("sessions")
                   == {"60": "2026-12-20", "90": "2026-12-21"}, "the state's sessions", seconds=20.0)
        ses = self.request("GET", "/api/state")[1]["data_run_sessions"]
        self.assertEqual((ses["track"], ses["car"], ses["kind"], ses["missing"], ses["both_done"]),
                         (TRACK, CAR, "dry", [], True))

    def test_a_session_done_on_an_entry_already_there_reaches_the_car_picked_with_no_reload(self):
        # The page's choices (plan.html carKey: where from, game, track, car, class, kind) stay the
        # same when a 90 is done on a car the book already has, so the list is not rebuilt: the
        # car picked must still be taken from the list as just read, or its line keeps "90 minute
        # session still to do" until a reload.
        self.live()
        book = datarun.CarBook(self.logs_dir)
        self.assertTrue(book.put("sim", TRACK, CAR, "dry", CLS, {"capacity_l": 88.0}, "2026-12-20", session="60"))

        def keys_and_sessions():
            got = self.request("GET", "/api/plan")[1]
            rows = [("now", got["now"])] + [("book", r) for r in got["book"]]
            keys = [(src, r["game"], r["track"], r["car"], r["cls"], r.get("kind") or "dry") for src, r in rows]
            return keys, [r["sessions"] for _, r in rows]
        keys, before = keys_and_sessions()
        self.assertTrue(book.put("sim", TRACK, CAR, "dry", CLS, {"capacity_l": 88.0}, "2026-12-21", session="90"))
        keys_after, after = keys_and_sessions()
        self.assertEqual(keys_after, keys)
        self.assertEqual(before, [{"60": "2026-12-20", "90": None}] * 2)
        self.assertEqual(after, [{"60": "2026-12-20", "90": "2026-12-21"}] * 2)
        page = (ROOT / "race_engineer" / "web" / "plan.html").read_text(encoding="utf-8")
        same = page[page.index("if (sel.dataset.keys !== keys) {"):page.index("sel.disabled = !list.length;")]
        self.assertIn("} else {", same)
        self.assertIn("cars = list;\n    const now = pick ? list.find(c => carKey(c) === carKey(pick)) : null;\n"
                      "    if (now) pick = now;\n  }", same)
        self.assertIn("$('p-ses').textContent = c && c.sessions ?", page)     # (drawCarNote, from pick)
        self.assertLess(page.index("if (now) pick = now;"), page.index("  drawCarNote();\n}"))

    def test_with_the_car_not_known_there_are_no_sessions_to_speak_of(self):
        # Main says nothing then (state data_run_sessions is null); the Race plan page neither.
        self.app._now = {"game": "sim", "track": TRACK, "car": None, "cls": None, "kind": "dry", "_eng": None,
                         "_slug": None, "_cls": None, "_stand": {}, "_lane": None}
        got = self.request("GET", "/api/plan")[1]
        self.assertEqual((got["now"]["car"], got["now"]["cls"], got["now"]["sessions"]), (None, None, None))
        for gone in ("game", "track"):
            self.app._now = {**self.app._now, "car": CAR, "cls": CLS, gone: None}
            self.assertIsNone(self.request("GET", "/api/plan")[1]["now"]["sessions"], gone)
        self.app._now = {**self.app._now, "game": "sim", "track": TRACK}
        self.assertEqual(self.request("GET", "/api/plan")[1]["now"]["sessions"], {"60": None, "90": None})

    def test_the_live_sessions_car_gets_the_games_own_pit_figures_tank_and_top_of_the_ratio(self):
        self.live()
        for q in (dict(game="sim", track=TRACK, car=CAR, cls=CLS, kind="dry"), {}):    # (nothing asked: this session's car)
            with self.subTest(q=q):
                fig = self.figures(**q)["fig"]
                self.assertEqual(fig["refuel_l_per_s"], {"v": 2.2, "from": "game", "n": None, "at": None})
                self.assertEqual(fig["tyre_change_s"]["v"], 21.0)
                self.assertEqual(fig["pit_lane_loss_s"], {"v": 27.5, "from": "game", "n": None, "at": None})
                self.assertEqual(fig["capacity_l"], {"v": 90.0, "from": "game", "n": None, "at": None})
                self.assertEqual(fig["fuel_ratio_max"], {"v": 1.2, "from": "game", "n": None, "at": None})
                self.assertEqual(fig["stationary_s"]["from"], "assumed")       # the game did not give it
        # Another car, or another track: the live session's figures are not theirs.
        for q in (dict(game="sim", track=TRACK, car="Sim LMP2", cls="LMP2"), dict(game="sim", track="Other Track", car=CAR, cls=CLS),
                  dict(game="lmu", track=TRACK, car=CAR, cls=CLS)):
            with self.subTest(q=q):
                fig = self.figures(**q)["fig"]
                self.assertEqual(fig["refuel_l_per_s"]["from"], "assumed")
                self.assertIsNone(fig["capacity_l"]["v"])
        # A value typed on the page comes before the game's, the car book's before it too.
        got = self.request("POST", "/api/plan/spreads", self.spread_question(typed={"refuel_l_per_s": 3.0}))[1]
        self.assertEqual(got["fig"]["refuel_l_per_s"]["from"], "typed")
        self.assertTrue(datarun.CarBook(self.logs_dir).put("sim", TRACK, CAR, "dry", CLS, {"capacity_l": 88.0}, "2026-12-20"))
        self.assertEqual(self.figures()["fig"]["capacity_l"]["v"], 88.0)

    def test_the_pit_lane_the_engineer_plans_with_is_given_under_its_own_word(self):
        snap = self.source.sim.snapshot()
        self.app._live = True                    # (no loop in this test: the session is marked live by hand)
        for said, word, n in (("learnt", "history", 6), ("seen", "history", None), ("measured once", "measured", None),
                              ("measured", "measured", None)):
            with self.subTest(said=said):
                self.app._note_session(snap, {"player": {"cls": CLS}, "pit_times": {
                    "pit_lane_loss_source": said, "pit_lane_loss_s": 29.4, "pit_lane_loss_n": n}})
                self.assertEqual(self.figures()["fig"]["pit_lane_loss_s"], {"v": 29.4, "from": word, "n": n, "at": None})
        self.app._note_session(snap, {"player": {"cls": CLS}, "pit_times": {
            "pit_lane_loss_source": "assumed", "pit_lane_loss_s": 32.0}})
        self.assertEqual(self.figures()["fig"]["pit_lane_loss_s"]["from"], "assumed")

    def test_when_the_game_has_gone_the_last_session_is_still_offered_but_not_as_live(self):
        self.live()
        self.until(lambda: self.app._now is not None, "the session noted")
        self.end_loop()
        self.app._wait("Waiting for the game")       # what the loop does when the game goes away
        got = self.request("GET", "/api/plan")[1]
        self.assertEqual(got["now"], {"game": "sim", "track": TRACK, "car": CAR, "cls": CLS, "kind": "dry", "live": False,
                                      "sessions": {"60": None, "90": None}})
        # ... and its figures are no longer the live game's.
        self.assertEqual(self.figures(game="sim", track=TRACK, car=CAR, cls=CLS)["fig"]["refuel_l_per_s"]["from"], "assumed")

    def test_the_state_of_a_live_session_has_baseline_and_data_run(self):
        self.live()
        status, got, _ = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertIn("session", got)
        self.assertIn("baseline", got)
        self.assertIn("data_run", got)
        self.assertIsNone(got["baseline"])           # no plan saved
        self.assertIsNone(got["data_run"])           # no run started


# -- POST /api/plan/spreads --------------------------------------------------------------------------

SPREAD_KEYS = {"key", "name", "idea", "start", "stints", "stops", "stop_laps", "new_tyres", "stop_count",
               "tyre_sets_used", "pit_time_s", "track_time_s", "total_s", "vs_best_s", "warnings"}


class SpreadsTests(ServerCase):
    def ask(self, **kw):
        status, got, _ = self.request("POST", "/api/plan/spreads", self.spread_question(**kw))
        self.assertEqual(status, 200, got)
        self.assertIs(got["ok"], True)
        return got

    def test_the_spreads_for_94_laps_are_the_ones_the_sums_give(self):
        got = self.ask()
        self.assertEqual(set(got), {"ok", "race_laps", "timed", "extra_laps", "fig", "spreads"})
        self.assertEqual((got["race_laps"], got["timed"]), (94, False))
        self.assertEqual(got["extra_laps"], raceplan.EXTRA_LAPS)
        fig = raceplan.figures(typed=TYPED)
        self.assertEqual(got["fig"], json.loads(json.dumps(fig)))
        self.assertEqual(got["fig"]["fuel_per_lap"], {"v": 3.24, "from": "typed", "n": None, "at": None})
        self.assertEqual(got["spreads"], json.loads(json.dumps(raceplan.spreads(race_laps=94, fig=fig))))
        stints = {s["key"]: [x["laps"] for x in s["stints"]] for s in got["spreads"]}
        self.assertEqual(stints["long_first"], [30, 30, 30, 4])          # the owner's example
        self.assertEqual(stints["short_first"], [6, 30, 30, 28])         # (room for two laps more at the finish)
        self.assertEqual(stints["even"], [24, 23, 24, 23])
        for sp in got["spreads"]:
            self.assertEqual(set(sp), SPREAD_KEYS)
        self.assertEqual(got["spreads"][0]["vs_best_s"], 0.0)            # quickest first

    def test_the_spreads_for_60_minutes_are_planned_as_a_race_to_the_clock(self):
        got = self.ask(race={"minutes": 60})
        self.assertEqual((got["race_laps"], got["timed"]), (35, True))   # 3600 s at 104 s a lap, and the lap after
        fig = raceplan.figures(typed=TYPED)
        # Every race plan has room for two laps more (raceplan.EXTRA_LAPS), whether the race was
        # given in minutes or in laps: the same laps given as laps are the same spreads. (A race in
        # laps used to have no room, and one in minutes room for one lap.)
        spreads = json.loads(json.dumps(raceplan.spreads(race_laps=35, fig=fig)))
        self.assertEqual(got["spreads"], spreads)
        self.assertEqual(self.ask(race={"laps": 35})["spreads"], spreads)

    def test_the_room_for_laps_more_the_page_says_is_raceplans_own(self):
        # The plan page builds "Every plan has room for the race to run up to 2 laps longer." from
        # this number, so the words follow raceplan.EXTRA_LAPS when it changes.
        self.assertEqual(self.ask(race={"laps": 35})["extra_laps"], raceplan.EXTRA_LAPS)
        with mock.patch.object(raceplan, "EXTRA_LAPS", 3):
            self.assertEqual(self.ask(race={"minutes": 60})["extra_laps"], 3)

    def test_tyre_sets_null_is_no_limit_and_a_number_is_the_limit(self):
        typed = dict(TYPED, wear_per_lap=1.5)
        fig = raceplan.figures(typed=typed)
        free = json.loads(json.dumps(raceplan.spreads(race_laps=94, fig=fig, tyre_sets=None)))
        two = json.loads(json.dumps(raceplan.spreads(race_laps=94, fig=fig, tyre_sets=2)))
        self.assertNotEqual(free, two)
        self.assertEqual(self.ask(typed=typed, tyre_sets=None)["spreads"], free)
        self.assertEqual(self.ask(typed=typed, tyre_sets=2)["spreads"], two)
        self.assertTrue(any("you have 2" in w for sp in two for w in sp["warnings"]))
        question = self.spread_question(typed=typed)
        del question["tyre_sets"]                                        # not sent at all: no limit
        self.assertEqual(self.request("POST", "/api/plan/spreads", question)[1]["spreads"], free)

    def test_a_formation_lap_is_driven_on_the_start_load(self):
        fig = raceplan.figures(typed=TYPED)
        with_lap = json.loads(json.dumps(raceplan.spreads(race_laps=94, fig=fig, formation_laps=1)))
        self.assertNotEqual(with_lap, json.loads(json.dumps(raceplan.spreads(race_laps=94, fig=fig))))
        self.assertEqual(self.ask(formation_laps=1)["spreads"], with_lap)

    def test_the_figures_used_are_the_cars_with_what_was_typed_on_top(self):
        self.assertTrue(datarun.CarBook(self.logs_dir).put(
            "sim", TRACK, CAR, "dry", CLS, {"fuel_per_lap": {"v": 3.21, "n": 14, "from": "measured"},
                                            "capacity_l": {"v": 90.0, "from": "game"}}, "2026-12-20"))
        got = self.ask(typed={"capacity_l": 100.0})
        self.assertEqual(got["fig"]["fuel_per_lap"]["from"], "measured")
        self.assertEqual(got["fig"]["capacity_l"], {"v": 100.0, "from": "typed", "n": None, "at": None})
        self.assertTrue(got["spreads"])
        # Car, class and track not known (null or empty): the class is not there to fall back on,
        # and nothing is refused.
        got = self.ask(car=None, cls=None, track=None, game=None)
        self.assertTrue(got["spreads"])
        self.assertEqual(self.ask(car="", cls="", track="", game="", kind="")["spreads"], got["spreads"])

    def test_a_typed_figure_outside_what_it_can_be_is_passed_over_not_refused(self):
        got = self.ask(typed=dict(TYPED, fuel_per_lap=999.0, tyre_change_s=-5))
        self.assertIsNone(got["fig"]["fuel_per_lap"]["v"])               # not used: the page says so beside the box
        self.assertEqual(got["fig"]["tyre_change_s"]["from"], "assumed")
        self.assertEqual(got["spreads"], [])

    def test_with_no_fuel_use_to_plan_on_there_are_no_spreads_and_no_error(self):
        got = self.ask(typed={"lap_s": 104.0})
        self.assertEqual((got["race_laps"], got["spreads"]), (94, []))

    def test_a_race_in_minutes_with_no_lap_time_is_refused_in_words(self):
        status, got, _ = self.request("POST", "/api/plan/spreads",
                                      self.spread_question(race={"minutes": 60}, typed={"fuel_per_lap": 3.24}))
        self.refused(status, got, 409)
        self.assertIn("lap time", got["error"])
        status, got, _ = self.request("POST", "/api/plan/spreads",
                                      self.spread_question(race={"minutes": 6000}, typed=dict(TYPED, lap_s=10.0)))
        self.refused(status, got, 409)
        self.assertIn("too long", got["error"])

    def test_asking_for_spreads_changes_nothing_on_disk_or_in_the_app(self):
        self.assertEqual(self.request("POST", "/api/plan", {"plan": self.a_plan()})[0], 200)
        before, rev, kept = folder_now(self.tmp), self.app._plan_rev, self.app._race_plan
        for kw in ({}, {"race": {"minutes": 60}}, {"tyre_sets": 2}, {"typed": {}}):
            self.request("POST", "/api/plan/spreads", self.spread_question(**kw))
        self.assertEqual(folder_now(self.tmp), before)
        self.assertEqual(self.app._plan_rev, rev)
        self.assertIs(self.app._race_plan, kept)

    def test_every_bad_spreads_body_is_refused(self):
        marks = "zqzq"
        digits = "9" * 400

        def body(**kw):
            return json.dumps(self.spread_question(**kw)).encode()

        def with_raw(key, text):                 # a value that json.dumps would not write (NaN, hundreds of digits)
            return body(**{key: "@@"}).replace(b'"@@"', text.encode())

        cases = [
            (b"", 400), (b"not json " + marks.encode(), 400), (b"[]", 400), (b"null", 400), (b'"x"', 400), (b"7", 400),
            (b"\xff\xfe", 400), (b"[" * 3000, 400), (b"{}", 400),
            (body(extra=1), 400), (body(file="logs"), 400),
            (body(race=None), 400), (body(race=94), 400), (body(race={}), 400), (body(race={"laps": 94, "minutes": 60}), 400),
            (body(race={"laps": 94, "x": 1}), 400), (body(race={"laps": 0}), 400), (body(race={"laps": 5001}), 400),
            (body(race={"laps": 94.5}), 400), (body(race={"laps": "94"}), 400), (body(race={"laps": True}), 400),
            (body(race={"laps": None}), 400), (body(race={"laps": [94]}), 400), (body(race={"laps": -3}), 400),
            (body(race={"minutes": 0}), 400), (body(race={"minutes": 6001}), 400), (body(race={"minutes": "60"}), 400),
            (with_raw("race", '{"minutes": NaN}'), 400), (with_raw("race", '{"minutes": Infinity}'), 400),
            (with_raw("race", '{"minutes": 1e999}'), 400), (with_raw("race", '{"laps": %s}' % digits), 400),
            (with_raw("race", '{"minutes": %s}' % digits), 400),
            (body(typed=[]), 400), (body(typed="x"), 400), (body(typed={"nope": 1}), 400), (body(typed={"lap_s": "104"}), 400),
            (body(typed={"lap_s": True}), 400), (body(typed={"lap_s": None}), 400), (body(typed={"lap_s": [1]}), 400),
            (body(typed={"lap_s": 1e12}), 400), (with_raw("typed", '{"lap_s": NaN}'), 400),
            (with_raw("typed", '{"lap_s": %s}' % digits), 400), (with_raw("typed", '{"lap_s": -Infinity}'), 400),
            (body(tyre_sets=0), 400), (body(tyre_sets=100), 400), (body(tyre_sets=2.5), 400), (body(tyre_sets="2"), 400),
            (body(tyre_sets=True), 400), (body(tyre_sets=-1), 400), (with_raw("tyre_sets", digits), 400),
            (body(formation_laps=2), 400), (body(formation_laps=-1), 400), (body(formation_laps=0.5), 400),
            (body(formation_laps="1"), 400), (body(formation_laps=True), 400),
            (body(game="rf2"), 400), (body(game=7), 400), (body(game=["sim"]), 400), (body(kind="slick"), 400),
            (body(kind=1), 400),
            (body(track="..\\..\\" + marks), 400), (body(track="C:\\logs\\" + marks), 400), (body(track="/etc/" + marks), 400),
            (body(track="logs/" + marks), 400), (body(track=".." + marks), 400), (body(track=marks + "x" * 80), 400),
            (body(car=marks + "\n"), 400), (body(car=7), 400), (body(car={"a": 1}), 400), (body(cls=marks + "|x"), 400),
            (body(cls="x" * 81), 400),
            (body() + b" " * (server.SPREADS_BODY_MAX + 1 - len(body())), 413),
            (b"x" * (server.SPREADS_BODY_MAX + 1), 413), (b"x" * 60000, 413),
        ]
        for raw, want in cases:
            with self.subTest(raw=raw[:60]):
                status, got, _ = self.request("POST", "/api/plan/spreads", raw=raw)
                self.refused(status, got, want)
                self.assertEqual(set(got), {"ok", "error"})
                self.assertNotIn(marks, json.dumps(got))             # what was sent is never said back
        # Not sent as JSON, and with no length at all.
        for ctype in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data", None):
            with self.subTest(ctype=ctype):
                status, got, _ = self.request("POST", "/api/plan/spreads", raw=body(), ctype=ctype)
                self.refused(status, got, 415)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        conn.putrequest("POST", "/api/plan/spreads")
        conn.putheader("Content-Type", "application/json")
        conn.endheaders()
        self.assertEqual(conn.getresponse().status, 411)
        self.assertEqual(folder_now(self.tmp), {})

    def test_the_largest_question_the_page_can_ask_fits_and_one_byte_past_the_cap_does_not(self):
        name = "\u00e9" * raceplan.NAME_MAX                       # 80 letters, two bytes each as a browser sends them
        typed = {k: lo + (hi - lo) * 0.012345678901234567 for k, (lo, hi) in raceplan._RANGES.items()}
        question = self.spread_question(track=name, car=name, cls=name, kind="inter", race={"minutes": 5999.123456789012},
                                        typed=dict(typed, lap_s=104.12345678901234), tyre_sets=99, formation_laps=1)
        raw = json.dumps(question, ensure_ascii=False).encode("utf-8")
        self.assertLess(len(raw), server.SPREADS_BODY_MAX)
        self.assertGreater(len(raw), server.SPREADS_BODY_MAX // 4)       # the cap is not far above what is honest
        status, got, _ = self.request("POST", "/api/plan/spreads", raw=raw)
        self.assertEqual(status, 200, got)                           # read and worked out
        self.assertEqual((got["race_laps"], got["timed"]), (3457, True))
        self.assertEqual({f["from"] for f in got["fig"].values()}, {"typed"})
        fits = raw + b" " * (server.SPREADS_BODY_MAX - len(raw))
        self.assertEqual(self.request("POST", "/api/plan/spreads", raw=fits)[0], 200)
        self.refused(*self.request("POST", "/api/plan/spreads", raw=fits + b" ")[:2], 413)


# -- POST /api/plan ----------------------------------------------------------------------------------

class SavePlanTests(ServerCase):
    def test_a_plan_picked_from_a_spread_is_saved_read_back_and_cleared(self):
        question = self.spread_question(tyre_sets=4, formation_laps=1)
        answer = self.request("POST", "/api/plan/spreads", question)[1]
        plan = self.plan_from(question, answer, "short_first")
        self.assertFalse(self.plan_file().exists())
        status, got, _ = self.request("POST", "/api/plan", {"plan": plan})
        self.assertEqual(status, 200, got)
        self.assertEqual(set(got), {"ok", "saved"})
        saved = got["saved"]
        self.assertEqual(saved, json.loads(json.dumps(raceplan.load(self.logs_dir))))
        self.assertEqual(saved, json.loads(self.plan_file().read_text(encoding="utf-8")))
        for key in ("game", "track", "car", "cls", "shape", "stop_laps", "new_tyres", "fig"):
            self.assertEqual(saved[key], plan[key], key)
        self.assertEqual(saved["race"], {"laps": 94, "formation_laps": 1, "tyre_sets": 4})
        self.assertEqual(saved["name"], "Short first")
        self.assertRegex(saved["saved"], r"^\d{4}-\d\d-\d\d \d\d:\d\d$")
        self.assertEqual({k: v for k, v in saved["start"].items() if v is not None}, plan["start"])
        self.assertEqual(self.request("GET", "/api/plan")[1]["saved"], saved)
        self.assertEqual(self.app._race_plan, raceplan.load(self.logs_dir))
        # What is read back can be sent again as it is (a plan kept is a plan the page may send).
        status, again, _ = self.request("POST", "/api/plan", {"plan": saved})
        self.assertEqual(status, 200, again)
        self.assertEqual({k: v for k, v in again["saved"].items() if k != "saved"},
                         {k: v for k, v in saved.items() if k != "saved"})
        # Cleared: gone from the file and from the app.
        status, got, _ = self.request("POST", "/api/plan", {"clear": True})
        self.assertEqual((status, got), (200, {"ok": True, "saved": None}))
        self.assertFalse(self.plan_file().exists())
        self.assertIsNone(self.app._race_plan)
        self.assertIsNone(self.request("GET", "/api/plan")[1]["saved"])
        # Cleared again with nothing there: still done.
        self.assertEqual(self.request("POST", "/api/plan", {"clear": True})[1], {"ok": True, "saved": None})
        self.assertEqual(folder_now(self.tmp), {})

    def test_every_bad_plan_body_is_refused_and_nothing_is_saved(self):
        marks = "zqzq"
        digits = "9" * 400

        def body(**kw):
            return json.dumps({"plan": self.a_plan(**kw)}).encode()

        def with_raw(key, text):
            return body(**{key: "@@"}).replace(b'"@@"', text.encode())

        def without(key):
            plan = self.a_plan()
            del plan[key]
            return json.dumps({"plan": plan}).encode()

        good, rev = self.a_plan(), self.app._plan_rev
        cases = [
            (b"", 400), (b"not json " + marks.encode(), 400), (b"[]", 400), (b"null", 400), (b'"x"', 400), (b"\xff\xfe", 400),
            (b"[" * 3000, 400), (b"{}", 400), (b'{"plan": []}', 400), (b'{"plan": null}', 400), (b'{"plan": "x"}', 400),
            (json.dumps({"plan": good, "extra": 1}).encode(), 400), (json.dumps({"plan": good, "clear": True}).encode(), 400),
            (b'{"clear": false}', 400), (b'{"clear": 1}', 400), (b'{"clear": "true"}', 400), (b'{"clear": null}', 400),
            (b'{"clear": true, "file": "race-plan.json"}', 400), (b'{"save": true}', 400),
            (body(file="logs\\" + marks), 400), (body(path=marks), 400), (body(key="raceplan"), 400), (body(timed=True), 400),
            (body(shape="zigzag"), 400), (body(shape=["even"]), 400), (body(shape=None), 400), (without("shape"), 400),
            (body(stop_laps=[22, 9]), 400), (body(stop_laps=[9, 9]), 400), (body(stop_laps=["9", "22"]), 400),
            (body(stop_laps=[0, 22]), 400), (body(stop_laps=[True, 22]), 400), (body(stop_laps=[9.5, 22]), 400),
            (body(stop_laps=list(range(1, 62))), 400), (body(stop_laps="9,22"), 400), (body(stop_laps=None), 400),
            (body(stop_laps=[9, 10000]), 400), (with_raw("stop_laps", "[9, %s]" % digits), 400), (without("stop_laps"), 400),
            (without("race"), 400), (body(race={}), 400), (body(race=60), 400), (body(race={"laps": 94, "minutes": 60}), 400),
            (body(race={"laps": 0}), 400), (body(race={"laps": 5001}), 400), (body(race={"laps": 94.5}), 400),
            (body(race={"laps": "94"}), 400), (body(race={"laps": True}), 400), (body(race={"minutes": 6001}), 400),
            (body(race={"minutes": 0.5}), 400), (with_raw("race", '{"minutes": NaN}'), 400),
            (with_raw("race", '{"minutes": 1e999}'), 400), (with_raw("race", '{"laps": %s}' % digits), 400),
            (body(race={"minutes": 60, "tyre_sets": 0}), 400), (body(race={"minutes": 60, "tyre_sets": 100}), 400),
            (body(race={"minutes": 60, "tyre_sets": 2.5}), 400), (body(race={"minutes": 60, "formation_laps": 6}), 400),
            (body(race={"minutes": 60, "formation_laps": "1"}), 400), (body(race={"minutes": 60, "pace": 1}), 400),
            (body(track="..\\..\\" + marks), 400), (body(track="C:\\logs\\" + marks), 400), (body(track="/etc/" + marks), 400),
            (body(track=".." + marks), 400), (body(track=marks + "x" * 80), 400), (body(track=7), 400),
            (body(track=None), 400), (body(track=""), 400), (without("track"), 400),
            (body(car="logs/" + marks), 400), (body(car=marks + "\t"), 400), (body(car=["x"]), 400),
            (body(cls=marks + "*"), 400), (body(cls="x" * 81), 400),
            (body(game="rf2"), 400), (body(game=7), 400), (body(game=None), 400), (without("game"), 400),
            (body(new_tyres=["yes", "no"]), 400), (body(new_tyres=[True, False, True]), 400), (body(new_tyres="tt"), 400),
            (body(new_tyres=[1, 0]), 400),
            (body(start={"fuel_l": 36.0, "nope": 1}), 400), (body(start={"energy_pct": 101}), 400),
            (body(start={"fuel_l": "36"}), 400), (body(start={"fuel_l": True}), 400), (body(start=[1]), 400),
            (with_raw("start", '{"fuel_l": NaN}'), 400), (with_raw("start", '{"fuel_l": %s}' % digits), 400),
            (body(fig={"nope": 1}), 400), (body(fig={"fuel_per_lap": 999}), 400), (body(fig={"fuel_per_lap": "3.6"}), 400),
            (body(fig={"fuel_per_lap": None}), 400), (body(fig={"fuel_per_lap": True}), 400), (body(fig="x"), 400),
            (with_raw("fig", '{"lap_s": NaN}'), 400), (with_raw("fig", '{"lap_s": %s}' % digits), 400),
            (with_raw("fig", '{"lap_s": -Infinity}'), 400),
            (body(name="Long first"), 400), (body(name=marks), 400), (body(v=2), 400), (body(v=True), 400),
            (body(saved="yesterday " + marks), 400), (body(saved=7), 400),
            (body() + b" " * (server.PLAN_BODY_MAX + 1 - len(body())), 413), (b"x" * (server.PLAN_BODY_MAX + 1), 413),
            (b"x" * 60000, 413),
        ]
        for raw, want in cases:
            with self.subTest(raw=raw[:70]):
                status, got, _ = self.request("POST", "/api/plan", raw=raw)
                self.refused(status, got, want)
                self.assertEqual(set(got), {"ok", "error"})
                self.assertNotIn(marks, json.dumps(got))
                self.assertFalse(self.plan_file().exists())
                self.assertIsNone(self.app._race_plan)
        for ctype in ("text/plain", "application/x-www-form-urlencoded", None):
            with self.subTest(ctype=ctype):
                self.refused(*self.request("POST", "/api/plan", raw=body(), ctype=ctype)[:2], 415)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        conn.putrequest("POST", "/api/plan")
        conn.putheader("Content-Type", "application/json")
        conn.endheaders()
        self.assertEqual(conn.getresponse().status, 411)
        self.assertEqual(folder_now(self.tmp), {})
        self.assertEqual(self.app._plan_rev, rev)                    # never given a plan, never told to forget one
        # The same plan with nothing wrong in it is kept: the list above refuses for what it says.
        self.assertEqual(self.request("POST", "/api/plan", raw=body())[0], 200)

    def test_a_bad_body_does_not_take_away_the_plan_in_use(self):
        self.assertEqual(self.request("POST", "/api/plan", {"plan": self.a_plan()})[0], 200)
        before, kept = folder_now(self.tmp), self.app._race_plan
        for raw in (b"", b"{}", b'{"clear": false}', b'{"clear": 1}', b'{"plan": null}', b'{"plan": {}}',
                    json.dumps({"plan": self.a_plan(shape="zigzag")}).encode(), b"x" * (server.PLAN_BODY_MAX + 1)):
            with self.subTest(raw=raw[:30]):
                self.assertIn(self.request("POST", "/api/plan", raw=raw)[0], (400, 413))
                self.assertEqual(folder_now(self.tmp), before)
                self.assertIs(self.app._race_plan, kept)

    def test_the_largest_plan_the_page_can_send_fits_and_one_byte_past_the_cap_does_not(self):
        name = "\u00e9" * raceplan.NAME_MAX
        stops = list(range(9000, 9000 + raceplan.MAX_STOPS))
        plan = {"game": "iracing", "track": name, "car": name, "cls": name,
                "race": {"minutes": 5999.123456789012, "formation_laps": 1, "tyre_sets": 99},
                "shape": "short_first", "stop_laps": stops, "new_tyres": [False] * len(stops),
                "start": {"energy_pct": 99.12345678901234, "energy_laps": 123.45678901234567, "fuel_ratio": 0.8400000000000001,
                          "fuel_l": 123.45678901234567, "fuel_laps": 123.45678901234567},
                "fig": {k: lo + (hi - lo) * 0.12345678901234567 for k, (lo, hi) in raceplan._RANGES.items()}}
        raw = json.dumps({"plan": plan}, ensure_ascii=False).encode("utf-8")
        self.assertLess(len(raw), server.PLAN_BODY_MAX)
        self.assertGreater(len(raw), server.PLAN_BODY_MAX // 2)      # the cap is not far above what is honest
        status, got, _ = self.request("POST", "/api/plan", raw=raw)
        self.assertEqual(status, 200, got)
        self.assertEqual(got["saved"]["stop_laps"], stops)
        self.assertEqual(got["saved"]["track"], name)
        self.assertEqual(len(got["saved"]["fig"]), len(raceplan.FIGURES))
        fits = raw + b" " * (server.PLAN_BODY_MAX - len(raw))
        self.assertEqual(self.request("POST", "/api/plan", raw=fits)[0], 200)
        before = folder_now(self.tmp)
        self.refused(*self.request("POST", "/api/plan", raw=fits + b" ")[:2], 413)
        self.assertEqual(folder_now(self.tmp), before)

    def test_a_plan_is_held_to_what_the_plans_page_asks_for_a_formation_lap_and_stops_before_the_end(self):
        """POST /api/plan/spreads takes a formation lap of 0 or 1 and plans every stop before the
        last lap: a plan sent by hand is held to the same, so a race is never handed a stop it can
        never make (lap 40 of a 30-lap race) or a formation it was never planned for."""
        cases = [
            (self.stops([11], race={"laps": 30, "formation_laps": 3}), "The formation lap is 0 or 1"),
            (self.stops([9, 22], race={"minutes": 60, "formation_laps": 2}), "The formation lap is 0 or 1"),
            (self.stops([9, 22], race={"minutes": 60, "formation_laps": 5}), "The formation lap is 0 or 1"),
            (self.stops([11], race={"laps": 30, "formation_laps": 0.5}), "The formation lap is 0 or 1"),
            (self.stops([11, 40], race={"laps": 30}), "Every stop lap must come before the race's last lap"),
            (self.stops([30], race={"laps": 30}), "Every stop lap must come before the race's last lap"),
            (self.stops([11, 30], race={"laps": 30, "formation_laps": 1}), "Every stop lap must come before the race's last lap"),
        ]
        for plan, words in cases:
            with self.subTest(race=plan["race"], stops=plan["stop_laps"]):
                status, got, _ = self.request("POST", "/api/plan", {"plan": plan})
                self.refused(status, got, 400)
                self.assertEqual(got["error"], words)          # refused for this, not for anything else
                self.assertFalse(self.plan_file().exists())
                self.assertIsNone(self.app._race_plan)
        # The last stop a lap before the end, a formation lap, and a race in minutes (its laps are
        # not known, so its stops are not held to them): kept.
        for plan in (self.stops([11, 29], race={"laps": 30}),
                     self.stops([11], race={"laps": 30, "formation_laps": 1}),
                     self.stops([], race={"laps": 30, "formation_laps": 0}),
                     self.stops([9, 22, 80], race={"minutes": 60, "formation_laps": 1})):
            with self.subTest(kept=plan["race"]):
                self.assertEqual(self.request("POST", "/api/plan", {"plan": plan})[0], 200)

    def test_every_spread_the_page_is_given_is_still_kept(self):
        """The rule above never refuses a plan the page builds from a spread: every race length here,
        with and without a formation lap, on a 30-lap load and a short one."""
        n = 0
        for laps in (12, 31, 60, 94, 151):
            for form in (0, 1):
                for typed in (TYPED, dict(TYPED, capacity_l=40.0)):
                    question = self.spread_question(race={"laps": laps}, formation_laps=form, typed=typed)
                    status, answer, _ = self.request("POST", "/api/plan/spreads", question)
                    self.assertEqual(status, 200, answer)
                    for sp in answer["spreads"]:
                        with self.subTest(laps=laps, form=form, spread=sp["key"]):
                            self.assertTrue(not sp["stop_laps"] or sp["stop_laps"][-1] < laps)
                            status, got, _ = self.request("POST", "/api/plan", {"plan": self.plan_from(question, answer, sp["key"])})
                            self.assertEqual(status, 200, got)
                            n += 1
        self.assertGreater(n, 40)

    def post_on_a_thread(self, body, done: list):
        """POST /api/plan on a thread of its own, the status put in `done`. Its own connection."""
        def go():
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            try:
                raw = json.dumps(body).encode()
                conn.request("POST", "/api/plan", body=raw, headers={"Host": f"127.0.0.1:{self.port}",
                                                                    "Content-Type": "application/json"})
                done.append(conn.getresponse().status)
            finally:
                conn.close()
        t = threading.Thread(target=go, daemon=True)
        t.start()
        return t

    def agree(self):
        """The plan file, the plan the app follows and GET /api/plan all say the same."""
        on_disk = raceplan.load(self.logs_dir)
        self.assertEqual(self.app._race_plan, on_disk)
        self.assertEqual(self.request("GET", "/api/plan")[1]["saved"], json.loads(json.dumps(on_disk)))

    def test_a_save_and_a_clear_at_the_same_moment_leave_the_file_and_the_app_agreeing(self):
        """Use pressed on one screen while Clear is pressed on another: the file is written (or
        removed) and the app handed the plan (or none) as one step, so the press that comes second
        is what both end up with. Each step is slowed here so the two are sure to overlap."""
        for slowed, first, second in (("save", {"plan": self.a_plan()}, {"clear": True}),
                                      ("clear", {"clear": True}, {"plan": self.stops([11, 30])})):
            with self.subTest(slowed=slowed):
                self.assertEqual(self.request("POST", "/api/plan", {"plan": self.stops([15], shape="even")})[0], 200)
                real = getattr(raceplan, slowed)
                inside, done = threading.Event(), []

                def slow(*a, real=real, inside=inside):
                    got = real(*a)                   # the file written or removed ...
                    inside.set()
                    time.sleep(0.4)                  # ... and the other press arrives before the app is told
                    return got
                with mock.patch.object(server.raceplan, slowed, side_effect=slow):
                    one = self.post_on_a_thread(first, done)
                    self.assertTrue(inside.wait(10), "the first press never reached the file")
                    two = self.post_on_a_thread(second, done)
                    one.join(10)
                    two.join(10)
                self.assertFalse(one.is_alive() or two.is_alive(), "a press did not end")
                self.assertEqual(done, [200, 200])
                self.agree()
                # The second press is what both say.
                if "clear" in second:
                    self.assertIsNone(self.app._race_plan)
                else:
                    self.assertEqual(self.app._race_plan["stop_laps"], [11, 30])

    def test_a_new_session_reads_the_plan_file_as_a_save_left_it(self):
        """The loop reads the plan file again at each new session (_new_engineer), under the same
        lock as a save: a plan saved while the file is being read is never put back by the older
        plan the read found."""
        self.assertEqual(self.request("POST", "/api/plan", {"plan": self.stops([15], shape="even")})[0], 200)
        real, inside, done = raceplan.load, threading.Event(), []

        def slow(*a):
            got = real(*a)                           # the old plan read ...
            inside.set()
            time.sleep(0.4)                          # ... and a new one saved before the app keeps it
            return got
        with mock.patch.object(server.raceplan, "load", side_effect=slow):
            session = threading.Thread(target=self.app._new_engineer, daemon=True)
            session.start()
            self.assertTrue(inside.wait(10), "the new session never read the plan file")
            press = self.post_on_a_thread({"plan": self.a_plan()}, done)
            session.join(10)
            press.join(10)
        self.assertFalse(session.is_alive() or press.is_alive(), "a step did not end")
        self.assertEqual(done, [200])
        self.agree()
        self.assertEqual(self.app._race_plan["stop_laps"], [9, 22])

    def test_a_plan_that_cannot_be_written_or_removed_says_so_and_changes_nothing(self):
        with mock.patch.object(server.raceplan, "save", return_value=None):
            status, got, _ = self.request("POST", "/api/plan", {"plan": self.a_plan()})
        self.refused(status, got, 500)
        self.assertIsNone(self.app._race_plan)
        self.assertEqual(self.request("POST", "/api/plan", {"plan": self.a_plan()})[0], 200)
        kept, before = self.app._race_plan, folder_now(self.tmp)
        with mock.patch.object(server.raceplan, "clear", return_value=False):
            status, got, _ = self.request("POST", "/api/plan", {"clear": True})
        self.refused(status, got, 500)
        self.assertIs(self.app._race_plan, kept)
        self.assertEqual(folder_now(self.tmp), before)


class NoLogsTests(ServerCase):
    logs = False

    def test_with_logs_off_no_plan_is_kept_and_nothing_is_written(self):
        self.assertIsNone(self.app.car_book)
        status, got, _ = self.request("POST", "/api/plan", {"plan": self.a_plan()})
        self.refused(status, got, 409)
        self.assertEqual(got["error"], server.NO_LOGS_PLAN)
        self.assertEqual(self.request("POST", "/api/plan", {"clear": True})[1], {"ok": True, "saved": None})
        got = self.request("GET", "/api/plan")[1]
        self.assertEqual((got["book"], got["saved"]), ([], None))
        self.assertIs(self.figures(game="sim", track=TRACK, car=CAR, cls=CLS)["known"], False)
        self.assertTrue(self.request("POST", "/api/plan/spreads", self.spread_question())[1]["spreads"])
        self.assertEqual(folder_now(self.tmp), {})

    def test_with_logs_off_a_live_session_has_no_sessions_to_speak_of(self):
        # No car book: nothing can be done or kept, so the Race plan page says nothing about the two
        # sessions, as Main does (state data_run_sessions is null).
        self.live()
        got = self.request("GET", "/api/plan")[1]
        self.assertEqual((got["now"]["car"], got["now"]["sessions"]), (CAR, None))
        self.assertIsNone(self.state().get("data_run_sessions"))


class RaceTakesThePlanTests(ServerCase):
    def baseline(self):
        return self.state().get("baseline")

    def test_the_saved_plan_reaches_the_race_under_way_and_each_new_race_engineer_through_the_app(self):
        self.live()
        self.assertIsNone(self.baseline())
        status, got, _ = self.request("POST", "/api/plan", {"plan": self.a_plan()})
        self.assertEqual(status, 200, got)
        base = self.until(self.baseline, "the race under way to take the plan up")
        self.assertEqual((base["key"], base["name"], base["shape"], base["stop_laps"]),
                         ("raceplan", "Short first", "short_first", [9, 22]))
        # A new session of the same race: a new Engineer, handed the plan by the App.
        first = self.app.engineer
        self.source.session_id = 2
        self.until(lambda: self.app.engineer is not first, "a new Engineer")
        self.until(lambda: self.app._plan_given is not None and self.app._plan_given[0] is self.app.engineer,
                   "the plan offered to the new Engineer")
        base = self.until(self.baseline, "the new Engineer to have the plan")
        self.assertEqual((base["key"], base["stop_laps"], base["n"]), ("raceplan", [9, 22], 1))
        # Cleared: the race under way lets it go.
        self.assertEqual(self.request("POST", "/api/plan", {"clear": True})[1], {"ok": True, "saved": None})
        self.until(lambda: self.baseline() is None, "the plan to be taken away")
        self.assertFalse(self.plan_file().exists())

    def test_a_plan_for_another_track_is_kept_but_not_followed_here(self):
        self.live()
        status, got, _ = self.request("POST", "/api/plan", {"plan": self.a_plan(track="Other Track")})
        self.assertEqual(status, 200, got)
        self.until(lambda: self.app._plan_given is not None and self.app._plan_given[1] == self.app._plan_rev,
                   "the plan looked at by the loop")
        self.assertIsNone(self.baseline())
        self.assertEqual(self.request("GET", "/api/plan")[1]["saved"]["track"], "Other Track")


# -- who may post ------------------------------------------------------------------------------------

class WhoMayPostTests(ServerCase):
    def posts(self):
        return (("/api/plan/spreads", self.spread_question()), ("/api/plan", {"plan": self.a_plan()}),
                ("/api/plan", {"clear": True}), ("/api/datarun", {"on": False}), ("/api/datarun", {"on": True}))

    def test_another_web_sites_page_cannot_use_any_of_the_posts(self):
        self.assertEqual(self.request("POST", "/api/plan", {"plan": self.a_plan(shape="even")})[0], 200)
        before, kept = folder_now(self.tmp), self.app._race_plan
        with mock.patch.object(self.app, "set_data_run", side_effect=AssertionError("reached")):
            for origin in ("http://evil.example", f"http://evil.example:{self.port}", "null",
                           f"http://10.0.0.66:{self.port}", f"http://127.0.0.1:{self.port + 1}"):
                for path, body in self.posts():
                    with self.subTest(origin=origin, path=path):
                        status, got, _ = self.request("POST", path, body, origin=origin)
                        self.assertEqual(status, 403, got)
                        self.assertEqual(got, {"ok": False, "error": "not from another web site"})
        self.assertEqual(folder_now(self.tmp), before)                   # not saved over, not cleared
        self.assertIs(self.app._race_plan, kept)

    def test_the_tablets_own_page_can_use_them_and_so_can_this_pcs(self):
        for host in (f"{LAN}:{self.port}", f"localhost:{self.port}", f"127.0.0.1:{self.port}"):
            origin = f"http://{host}"
            with self.subTest(host=host):
                status, got, _ = self.request("POST", "/api/plan/spreads", self.spread_question(), host=host, origin=origin)
                self.assertEqual(status, 200, got)
                self.assertTrue(got["spreads"])
                status, got, _ = self.request("POST", "/api/plan", {"plan": self.a_plan()}, host=host, origin=origin)
                self.assertEqual(status, 200, got)
                self.assertTrue(self.plan_file().exists())
                status, got, _ = self.request("POST", "/api/plan", {"clear": True}, host=host, origin=origin)
                self.assertEqual((status, got), (200, {"ok": True, "saved": None}))
                status, got, _ = self.request("POST", "/api/datarun", {"on": False}, host=host, origin=origin)
                self.assertEqual((status, got), (200, {"ok": True, "data_run": None}))
                status, got, _ = self.request("POST", "/api/datarun", {"on": True}, host=host, origin=origin)
                self.assertEqual(status, 409, got)                       # let in: refused only for no session being live
                self.assertEqual(self.request("GET", "/api/plan", host=host)[0], 200)
                self.assertEqual(self.request("GET", "/api/plan/figures?game=sim", host=host)[0], 200)
        # A script with no Origin at all (a Stream Deck, the start window).
        self.assertEqual(self.request("POST", "/api/plan/spreads", self.spread_question())[0], 200)


# -- POST /api/datarun -------------------------------------------------------------------------------

class PracticeTests(ServerCase):
    def make_source(self):
        return Source(Simulator(race_minutes=60, seed=3, session=1, in_garage=True))

    def test_the_data_run_is_switched_on_and_off_in_a_practice_session(self):
        self.live()
        self.assertEqual(self.state()["session"]["kind"], "Practice")
        self.assertIsNone(self.state()["data_run"])
        status, got, _ = self.request("POST", "/api/datarun", {"on": True})
        self.assertEqual(status, 200, got)
        self.assertEqual(set(got), {"ok", "data_run"})
        self.assertIs(got["ok"], True)
        # The answer is the run as it now stands, not as it stood before the press.
        self.assertIsInstance(got["data_run"], dict)
        self.assertIsNot(got["data_run"].get("on"), False)
        self.assertIn("phase", got["data_run"])
        shown = self.until(lambda: self.state()["data_run"], "the data run on the screens")
        self.assertEqual(shown["phase"], got["data_run"]["phase"])
        status, got, _ = self.request("POST", "/api/datarun", {"on": False})
        self.assertEqual(status, 200, got)
        self.assertIs(got["ok"], True)
        self.assertFalse(got["data_run"] and got["data_run"].get("on") is not False)
        self.until(lambda: not (self.state()["data_run"] or {}).get("on"), "the data run off the screens")

    def test_every_bad_body_for_the_data_run_is_refused_and_starts_nothing(self):
        self.live()
        with mock.patch.object(self.app, "set_data_run", side_effect=AssertionError("reached")):
            for raw, want in ((b"", 400), (b"{}", 400), (b"[]", 400), (b"null", 400), (b"not json", 400), (b"\xff", 400),
                              (b'{"on": 1}', 400), (b'{"on": 0}', 400), (b'{"on": "true"}', 400), (b'{"on": null}', 400),
                              (b'{"on": [true]}', 400), (b'{"on": true, "x": 1}', 400), (b'{"off": true}', 400),
                              (b'{"on": true, "car": "..\\\\..\\\\x"}', 400),
                              (b'{"on": true}' + b" " * server.DATARUN_BODY_MAX, 413), (b"x" * 5000, 413)):
                with self.subTest(raw=raw[:30]):
                    status, got, _ = self.request("POST", "/api/datarun", raw=raw)
                    self.refused(status, got, want)
                    self.assertEqual(set(got), {"ok", "data_run", "error"})
                    self.assertIsNone(got["data_run"])
            self.refused(*self.request("POST", "/api/datarun", raw=b'{"on": true}', ctype="text/plain")[:2], 415)
        self.assertIsNone(self.state()["data_run"])

    def test_the_minutes_main_sends_are_taken_and_kept_by_the_run(self):
        # Main's Practice Session button: {"on": true, "minutes": 60 or 90}, the run's planned session length.
        self.live()
        for minutes in (60, 90):
            with self.subTest(minutes=minutes):
                status, got, _ = self.request("POST", "/api/datarun", {"on": True, "minutes": minutes})
                self.assertEqual(status, 200, got)
                self.assertIs(got["ok"], True)
                run = self.until(lambda: self.app.engineer._run, "the data run under way")
                self.assertEqual(run.run_s, minutes * 60.0)
                status, got, _ = self.request("POST", "/api/datarun", {"on": False})
                self.assertEqual(status, 200, got)
                self.until(lambda: self.app.engineer._run is None, "the data run off")
        # The Race plan page's button sends no minutes: planned on the game's clock as ever.
        self.assertEqual(self.request("POST", "/api/datarun", {"on": True})[0], 200)
        self.assertIsNone(self.until(lambda: self.app.engineer._run, "the data run under way").run_s)

    def test_minutes_other_than_60_or_90_are_refused_and_start_nothing(self):
        self.live()
        with mock.patch.object(self.app, "set_data_run", side_effect=AssertionError("reached")):
            for raw in (b'{"on": true, "minutes": 45}', b'{"on": true, "minutes": "60"}', b'{"on": true, "minutes": true}',
                        b'{"on": true, "minutes": 60.5}', b'{"on": true, "minutes": 60.0}', b'{"on": true, "minutes": null}',
                        b'{"on": true, "minutes": [60]}', b'{"on": true, "minutes": 0}', b'{"on": true, "minutes": -60}',
                        b'{"on": true, "minutes": 120}', b'{"on": true, "minutes": 60, "x": 1}',
                        b'{"on": true, "minutes": 90, "car": "GT3"}', b'{"minutes": 60}', b'{"on": "true", "minutes": 60}'):
                with self.subTest(raw=raw):
                    status, got, _ = self.request("POST", "/api/datarun", raw=raw)
                    self.refused(status, got, 400)
                    self.assertEqual(set(got), {"ok", "data_run", "error"})
                    self.assertIsNone(got["data_run"])
            # Too big, not JSON, from another web site: refused as every other body is.
            self.refused(*self.request("POST", "/api/datarun", raw=b'{"on": true, "minutes": 60}' + b" " * server.DATARUN_BODY_MAX)[:2], 413)
            self.refused(*self.request("POST", "/api/datarun", raw=b'{"on": true, "minutes": 60}', ctype="text/plain")[:2], 415)
            status, got, _ = self.request("POST", "/api/datarun", {"on": True, "minutes": 60}, origin="http://evil.example")
            self.assertEqual((status, got), (403, {"ok": False, "error": "not from another web site"}))
        self.assertIsNone(self.state()["data_run"])
        self.assertIsNone(self.app.engineer._run)


class RaceRefusesTheRunTests(ServerCase):
    def test_the_data_run_is_refused_in_a_race_in_plain_words(self):
        self.live()
        self.assertEqual(self.state()["session"]["kind"], "Race")
        status, got, _ = self.request("POST", "/api/datarun", {"on": True})
        self.refused(status, got, 409)
        self.assertEqual(got, {"ok": False, "data_run": None, "error": server.DATARUN_NOT_HERE})
        self.assertIn("practice", got["error"])
        time.sleep(0.1)                          # a few updates of the loop later: still none
        self.assertIsNone(self.state()["data_run"])
        # Off is still an answer, not an error.
        self.assertEqual(self.request("POST", "/api/datarun", {"on": False})[1], {"ok": True, "data_run": None})


class DataRunWiringTests(ServerCase):
    def test_the_app_asks_the_live_engineer_and_says_what_it_said(self):
        self.app._live = True                    # (no loop: the session is marked live by hand)
        for on, taken, want in ((True, True, (True, "Data run on.")), (True, False, (False, server.DATARUN_NOT_HERE)),
                                (False, True, (True, "Data run off.")), (False, False, (True, "Data run off."))):
            with self.subTest(on=on, taken=taken), \
                    mock.patch.object(Engineer, "data_run", autospec=True, return_value=taken) as asked:
                self.assertEqual(self.app.set_data_run(on), want)
                asked.assert_called_once_with(self.app.engineer, on)
        # The minutes Main sends go on to the Engineer with the wish; none, and it is asked as ever.
        for minutes in (60, 90):
            with self.subTest(minutes=minutes), \
                    mock.patch.object(Engineer, "data_run", autospec=True, return_value=True) as asked:
                self.assertEqual(self.app.set_data_run(True, minutes), (True, "Data run on."))
                asked.assert_called_once_with(self.app.engineer, True, minutes)
        self.app._live = False
        with mock.patch.object(Engineer, "data_run", autospec=True, return_value=True) as asked:
            self.assertEqual(self.app.set_data_run(True), (False, server.DATARUN_NO_SESSION))
            self.assertEqual(self.app.set_data_run(True, 90), (False, server.DATARUN_NO_SESSION))
            asked.assert_not_called()

    def test_a_run_the_loop_never_takes_up_does_not_hold_the_answer_for_ever(self):
        self.app._live = True
        with mock.patch.object(Engineer, "data_run", autospec=True, return_value=True), \
                mock.patch.object(server, "DATARUN_WAIT_S", 0.2):
            started = time.monotonic()
            status, got, _ = self.request("POST", "/api/datarun", {"on": True})
        self.assertLess(time.monotonic() - started, 5.0)
        self.assertEqual((status, got), (200, {"ok": True, "data_run": None}))

    def test_a_fault_in_the_engineer_is_said_in_words_not_a_broken_line(self):
        with mock.patch.object(Engineer, "data_run", autospec=True, side_effect=RuntimeError("C:\\somewhere\\x")):
            status, got, _ = self.request("POST", "/api/datarun", {"on": False})
        self.assertEqual(status, 500)
        self.assertEqual(got, {"ok": False, "data_run": None, "error": "Something went wrong (RuntimeError)"})


class CarBookWiringTests(unittest.TestCase):
    def app(self, log_dir, given):
        with mock.patch.object(Engineer, "set_car_book", lambda eng, book: given.append((eng, book))):
            app = App(lambda: Source(Simulator(race_minutes=60, seed=3)), log_dir=log_dir, use_claude=False,
                      strategist=Strategist(enabled=False), voice=False)
            self.addCleanup(app.close)
            first = app.engineer
            app._new_engineer()                  # a new session
            return app, first

    def test_each_new_engineer_is_given_the_apps_one_car_book(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            given = []
            app, first = self.app(tmp, given)
            self.assertIsInstance(app.car_book, datarun.CarBook)
            self.assertEqual(app.car_book.folder, Path(tmp))
            self.assertEqual(len(given), 2)
            self.assertIs(given[0][0], first)
            self.assertIs(given[1][0], app.engineer)
            self.assertIsNot(first, app.engineer)
            self.assertIs(given[0][1], app.car_book)
            self.assertIs(given[1][1], app.car_book)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), [])    # nothing written by looking

    def test_with_no_log_folder_there_is_no_car_book_and_the_engineer_is_told_so(self):
        given = []
        app, _first = self.app(None, given)
        self.assertIsNone(app.car_book)
        self.assertEqual([book for _eng, book in given], [None, None])

    def test_an_engineer_done_with_is_closed_so_its_data_run_reaches_the_car_book(self):
        closed = []
        with mock.patch.object(Engineer, "close", lambda eng: closed.append(eng)):
            app = App(lambda: Source(Simulator(race_minutes=60, seed=3)), log_dir=None, use_claude=False,
                      strategist=Strategist(enabled=False), voice=False)
            first = app.engineer
            self.assertEqual(closed, [])                             # none before the first
            app._new_engineer()                                      # a new session takes its place
            self.assertEqual(closed, [first])
            second = app.engineer
            app.close()                                              # the app stops
            self.assertEqual(closed, [first, second])
        # A fault in it never stops a new session or the way out.
        with mock.patch.object(Engineer, "close", mock.Mock(side_effect=RuntimeError("x"))), \
                mock.patch.object(server.traceback, "print_exc"):
            app._new_engineer()
            app.close()


# -- nothing outside the temporary folder ------------------------------------------------------------

def _worktree_data() -> dict:
    """The worktree's own logs and tracks folders as they are (their files' sizes and times)."""
    out = {}
    for name in ("logs", "tracks"):
        folder = ROOT / name
        out[name] = sorted((str(p.relative_to(folder)), p.stat().st_size, p.stat().st_mtime_ns)
                           for p in folder.rglob("*") if p.is_file()) if folder.is_dir() else None
    return out


_before: dict = {}


def setUpModule():
    _before.update(_worktree_data())


def tearDownModule():
    # Every server and every file of these tests was in a temporary folder: the worktree's logs and
    # tracks are as they were (a folder that was not there is still not there).
    after = _worktree_data()
    assert after == _before, "these tests wrote into the worktree's logs or tracks"


if __name__ == "__main__":
    unittest.main()
