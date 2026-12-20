"""What the app keeps for finding a fault afterwards (race_engineer/debuglog.py).

app.log: every line the app prints, with the time. On 18 December 2026 the only copy of an error was
in a window that had been closed. error-data-<time>.json: the game's data for the last updates up to
an error, with nobody named in it, and tools/replay_error.py to run it again.
"""
import contextlib
import importlib.util
import inspect
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from race_engineer import debuglog, server
from race_engineer.engineer import Engineer
from race_engineer.model import CarSnap, Snapshot
from race_engineer.simulator import Simulator
from race_engineer.strategist import Strategist
from race_engineer.weather import Weather

ROOT = Path(__file__).resolve().parent.parent
NAMES = ("Alex Example", "Sam Sample", "Med", "Team Rocket", "Rocket Porsche 963 #7", "k3y-0f-th3-dr1ver")


def _snap(t: float = 10.0) -> Snapshot:
    """A qualifying session with people, a team and cars named in every place a source can put them."""
    cars = []
    for i, who in enumerate(("Alex Example", "Sam Sample", "Med")):
        cars.append(CarSnap(id=i, number=str(7 + i), driver=who, cls="LMGT3", place=i + 1, laps=2, lap_frac=0.1 * i,
                            x=float(i), y=0.0, speed_kph=150.0, in_pit=i == 0, last_lap_s=110.5, best_lap_s=109.9,
                            last_sectors=(30.0, 40.0, 40.5), cur_sectors=(30.1,), compound="Medium",
                            pit_detail={"fuel": 0.5, "garage": i == 0, "penalties": 0, "control": "online",
                                        "driver_key": "k3y-0f-th3-dr1ver", "model": "Rocket Porsche 963 #7",
                                        "wear": [0.9, 0.9, 0.9, 0.9], "dents": 0}))
    return Snapshot(elapsed_s=t, time_left_s=900.0 - t, flag="green", yellow_sectors=[False] * 3, cars=cars,
                    player_id=0, fuel_l=40.0, fuel_capacity_l=100.0, energy_pct=80.0, track_name="Test Circuit",
                    track_length_m=5455.0, tyre_tread_pct=[98.0] * 4, tyre_compound="Medium",
                    weather=Weather(rain=0.0, wetness=0.0, track_temp_c=25.0, air_temp_c=18.0, source="lmu"),
                    extra={"session": 5, "game": "lmu", "driver_changes": 2, "team_name": "Team Rocket",
                           "team": [{"name": "Alex Example", "laps": 12}], "drivers": ["Sam Sample"],
                           "message": "Alex Example is in the pits on Medium tyres",
                           "stints": {"Sam Sample": 3}, "compounds_available": ["Medium", "Wet"]})


class ConsoleLogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    @contextlib.contextmanager
    def _console(self, stdout, folder=None, version="9.9.9"):
        with mock.patch.object(sys, "stdout", stdout), mock.patch.object(sys, "stderr", io.StringIO()):
            log = debuglog.start_console(folder or self.tmp, version)
            try:
                yield log
            finally:
                if log:
                    log.stop()

    def _text(self) -> str:
        return (self.tmp / debuglog.APP_LOG).read_text(encoding="utf-8")

    def test_what_is_printed_is_kept_with_the_time_and_still_shown(self):
        window = io.StringIO()
        with self._console(window):
            print("Race engineer is running.")
            print("first\nsecond")
            sys.stderr.write("Traceback (most recent call last):\n")
            self.assertIsNot(sys.stdout, window)
        text = self._text()
        self.assertIn("race engineer 9.9.9 started", text)
        for line in ("Race engineer is running.", "first", "second", r"Traceback \(most recent call last\):"):
            self.assertRegex(text, rf"(?m)^\d\d:\d\d:\d\d {line}$")
        self.assertIn("Race engineer is running.\nfirst\nsecond\n", window.getvalue())      # the window too

    def test_stdout_and_stderr_are_given_back(self):
        window = io.StringIO()
        with mock.patch.object(sys, "stdout", window), mock.patch.object(sys, "stderr", io.StringIO()) as err:
            log = debuglog.start_console(self.tmp)
            log.stop()
            self.assertIs(sys.stdout, window)
            self.assertIs(sys.stderr, err)

    def test_a_line_printed_in_pieces_gets_one_time(self):
        with self._console(io.StringIO()):
            sys.stdout.write("Box ")
            sys.stdout.write("this lap\n")
        self.assertRegex(self._text(), r"(?m)^\d\d:\d\d:\d\d Box this lap$")

    def test_with_no_window_at_all(self):
        """Started with pythonw there is no stdout: the lines are still kept."""
        with self._console(None):
            print("Waiting for Le Mans Ultimate.")
            sys.stdout.flush()
            self.assertFalse(sys.stdout.isatty())
        self.assertIn("Waiting for Le Mans Ultimate.", self._text())

    def test_the_real_stream_keeps_its_own_ways(self):
        class Window(io.StringIO):
            encoding = "utf-8"
            configured = None

            def reconfigure(self, **kw):
                Window.configured = kw
        with self._console(Window()):
            self.assertEqual(sys.stdout.encoding, "utf-8")
            sys.stdout.reconfigure(line_buffering=True)
        self.assertEqual(Window.configured, {"line_buffering": True})

    def test_a_window_that_has_gone_never_stops_the_app(self):
        class Gone(io.StringIO):
            def write(self, text):
                raise OSError("the window was closed")
        with self._console(Gone()):
            print("still here")
        self.assertIn("still here", self._text())

    def test_a_folder_that_goes_away_never_stops_the_app(self):
        folder = self.tmp / "logs"
        with self._console(io.StringIO(), folder=folder):
            print("one")
            shutil.rmtree(folder)
            print("two")                                   # nowhere to write it: passed over

    def test_no_folder_no_log(self):
        before = sys.stdout
        self.assertIsNone(debuglog.start_console(None))
        self.assertIsNone(debuglog.start_console(""))
        self.assertIs(sys.stdout, before)

    def test_a_folder_that_cannot_be_made_changes_nothing(self):
        blocker = self.tmp / "file"
        blocker.write_text("x", encoding="utf-8")
        before = sys.stdout
        self.assertIsNone(debuglog.start_console(blocker / "logs"))
        self.assertIs(sys.stdout, before)

    def test_an_old_big_file_keeps_its_newer_half(self):
        lines = "".join(f"12:00:00 line {n:06d}\n" for n in range(4000))
        (self.tmp / debuglog.APP_LOG).write_text(lines, encoding="utf-8")
        with mock.patch.object(debuglog, "APP_LOG_MAX_BYTES", 20_000), self._console(io.StringIO()):
            print("new run")
        text = self._text()
        self.assertLess(len(text), 60_000)
        self.assertNotIn("line 000000", text)
        self.assertIn("line 003999", text)
        self.assertTrue(text.startswith("12:00:00 line "))  # cut at a line start
        self.assertIn("new run", text)

    def test_one_run_cannot_fill_the_disk(self):
        with mock.patch.object(debuglog, "APP_LOG_RUN_BYTES", 2_000), self._console(io.StringIO()):
            for n in range(500):
                print(f"the same error again {n}")
        text = self._text()
        self.assertLess(len(text), 4_000)
        self.assertEqual(text.count("(app.log is full for this run)"), 1)

    def test_where_the_user_is_stays_out_of_it(self):
        """Addresses on the home network, the user's own folder and the computer's name: left out,
        so the file can be sent as it is. 127.0.0.1 says nothing and stays."""
        mask = debuglog._masker(home=r"C:\Users\Alex Example", computer="ALEXPC")
        log = debuglog.ConsoleLog(self.tmp, "9.9.9", mask=mask)
        with mock.patch.object(sys, "stdout", io.StringIO()) as window, mock.patch.object(sys, "stderr", io.StringIO()):
            self.assertTrue(log.start())
            try:
                print("  From another PC:  http://192.168.1.50:8765")
                print("  On this PC:       http://127.0.0.1:8765  version 10.0.26300.1")
                print(r'  File "C:\Users\Alex Example\RaceEngineer\race_engineer\engineer.py", line 12, in update')
                print("  File 'c:/users/alex example/RaceEngineer/run.py'")
                print("Also answers to: alexpc, alexpc.lan (--allow-host)")
            finally:
                log.stop()
            self.assertIn("http://192.168.1.50:8765", window.getvalue())       # the window shows it all
        text = self._text()
        self.assertNotIn("192.168.1.50", text)
        self.assertNotRegex(text, r"(?i)alex")
        self.assertIn("http://(address):8765", text)
        self.assertIn("http://127.0.0.1:8765  version 10.0.26300.1", text)       # not an address
        self.assertIn(r'File "(home)\RaceEngineer\race_engineer\engineer.py", line 12, in update', text)
        self.assertIn("File '(home)/RaceEngineer/run.py'", text)
        self.assertIn("Also answers to: (this PC), (this PC).lan", text)

    def test_only_run_py_asks_for_it(self):
        """The tests start servers too: none of them may take over stdout or write app.log."""
        self.assertIs(inspect.signature(server.serve).parameters["console_log"].default, False)
        self.assertIn("console_log=True)", (ROOT / "run.py").read_text(encoding="utf-8"))


class ErrorDataTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_nobody_is_named_in_it(self):
        name = debuglog.save_error_data(self.tmp, [_snap(10.0), _snap(10.2)], "TypeError: x", "9.9.9")
        self.assertRegex(name, r"^error-data-\d{8}-\d{6}\.json$")
        text = (self.tmp / name).read_text(encoding="utf-8")
        for who in NAMES:
            if who != "Med":
                self.assertNotIn(who, text)
        self.assertNotRegex(text, r"\bMed\b")
        body = json.loads(text)
        self.assertEqual((body["type"], body["version"], body["error"]), ("error-data", "9.9.9", "TypeError: x"))
        snap = body["snapshots"][1]
        self.assertEqual([c["driver"] for c in snap["cars"]], ["Driver 0", "Driver 1", "Driver 2"])
        self.assertEqual(snap["cars"][0]["pit_detail"]["driver_key"], debuglog.REMOVED)
        self.assertEqual(snap["cars"][0]["pit_detail"]["model"], debuglog.REMOVED)
        self.assertEqual(snap["extra"]["team"], debuglog.REMOVED)
        self.assertEqual(snap["extra"]["drivers"], debuglog.REMOVED)
        self.assertEqual(snap["extra"]["message"], "(name) is in the pits on Medium tyres")   # "Med" left "Medium" alone
        self.assertEqual(snap["extra"]["stints"], {"(name)": 3})                               # a name used as a key

    def test_what_the_fault_needs_is_kept(self):
        body = json.loads((self.tmp / debuglog.save_error_data(self.tmp, [_snap()], "e")).read_text(encoding="utf-8"))
        snap = body["snapshots"][0]
        self.assertEqual(snap["track_name"], "Test Circuit")
        self.assertEqual(snap["extra"]["session"], 5)
        self.assertEqual(snap["extra"]["driver_changes"], 2)          # a number names nobody
        self.assertEqual(snap["extra"]["compounds_available"], ["Medium", "Wet"])
        car = snap["cars"][0]
        self.assertEqual((car["number"], car["cls"], car["compound"], car["in_pit"]), ("7", "LMGT3", "Medium", True))
        self.assertEqual(car["pit_detail"]["garage"], True)
        self.assertEqual(snap["weather"]["track_temp_c"], 25.0)

    def test_it_reads_back_as_snapshots_the_engineer_takes(self):
        name = debuglog.save_error_data(self.tmp, [_snap(10.0), _snap(10.2), _snap(10.4)], "e", "9.9.9")
        header, snaps = debuglog.load_error_data(self.tmp / name)
        self.assertEqual(header["version"], "9.9.9")
        self.assertEqual([round(s.elapsed_s, 1) for s in snaps], [10.0, 10.2, 10.4])
        first = snaps[0]
        self.assertIsInstance(first.cars[0], CarSnap)
        self.assertIsInstance(first.weather, Weather)
        self.assertEqual(first.cars[0].last_sectors, (30.0, 40.0, 40.5))
        self.assertEqual(first.cars[0].cur_sectors, (30.1,))
        eng = Engineer(log_dir=None, tracks_dir=self.tmp / "tracks")
        for s in snaps:
            self.assertIn("session", eng.update(s))

    def test_a_field_from_a_later_version_is_passed_over(self):
        name = debuglog.save_error_data(self.tmp, [_snap()], "e")
        body = json.loads((self.tmp / name).read_text(encoding="utf-8"))
        body["snapshots"][0]["not_yet_invented"] = 1
        body["snapshots"][0]["cars"][0]["nor_this"] = 2
        (self.tmp / name).write_text(json.dumps(body), encoding="utf-8")
        self.assertEqual(len(debuglog.load_error_data(self.tmp / name)[1]), 1)

    def test_the_newest_few_are_kept(self):
        stamps = iter(f"202612{20 + n // 60:02d}-2130{n % 60:02d}" for n in range(100))

        def clock(fmt):
            return next(stamps) if fmt == "%Y%m%d-%H%M%S" else "2026-12-20 21:30:00"
        made = [debuglog.save_error_data(self.tmp, [_snap()], "e", clock=clock) for _ in range(debuglog.ERROR_DATA_KEEP + 4)]
        left = sorted(p.name for p in self.tmp.glob("error-data-*.json"))
        self.assertEqual(len(left), debuglog.ERROR_DATA_KEEP)
        self.assertIn(made[-1], left)

    def test_two_in_the_same_second_are_two_files(self):
        clock = lambda fmt: "20261220-213000" if fmt == "%Y%m%d-%H%M%S" else "2026-12-20 21:30:00"   # noqa: E731
        a = debuglog.save_error_data(self.tmp, [_snap()], "e", clock=clock)
        b = debuglog.save_error_data(self.tmp, [_snap()], "e", clock=clock)
        self.assertEqual((a, b), ("error-data-20261220-213000.json", "error-data-20261220-213000-2.json"))

    def test_nothing_to_save_or_nowhere_to_save_it(self):
        self.assertIsNone(debuglog.save_error_data(self.tmp, [], "e"))
        self.assertIsNone(debuglog.save_error_data(self.tmp, [None], "e"))
        self.assertIsNone(debuglog.save_error_data(None, [_snap()], "e"))
        blocker = self.tmp / "file"
        blocker.write_text("x", encoding="utf-8")
        self.assertIsNone(debuglog.save_error_data(blocker / "logs", [_snap()], "e"))
        self.assertIsNone(debuglog.save_error_data(self.tmp, [object()], "e"))     # not a snapshot
        self.assertEqual(list(self.tmp.glob("error-data-*.json")), [])

    def test_odd_values_never_stop_it(self):
        snap = _snap()
        snap.extra.update({"when": float("nan"), "far": float("inf"), "raw": b"\x00\x01", "pair": (1, 2), "set": {3}})
        name = debuglog.save_error_data(self.tmp, [snap], "e")
        extra = json.loads((self.tmp / name).read_text(encoding="utf-8"))["snapshots"][0]["extra"]
        self.assertEqual((extra["when"], extra["far"], extra["pair"], extra["set"]), (None, None, [1, 2], [3]))


class LoopTests(unittest.TestCase):
    """The poll loop keeps the last few snapshots and saves them, names removed, when it catches an error."""

    def _app(self, log_dir):
        app = server.App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=log_dir, use_claude=False,
                         strategist=Strategist(enabled=False), voice=False)
        show = app._show_error

        def quiet(exc):
            with contextlib.redirect_stderr(io.StringIO()):
                show(exc)
        app._show_error = quiet
        return app

    def _error(self):
        try:
            return 2.0 * None
        except TypeError as exc:
            return exc

    def test_the_data_is_saved_beside_the_error_and_named_in_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = self._app(tmp)
            self.assertEqual(len(app._recent), 1)                  # the snapshot the session started on
            for _ in range(5):
                app._recent.append(app.source.poll())
            self.assertEqual(len(app._recent), debuglog.ERROR_DATA_SNAPS)
            drivers = {c.driver for c in app._recent[-1].cars}
            app._show_error(self._error())
            errors = (Path(tmp) / server.ERRORS_FILE).read_text(encoding="utf-8")
            found = re.search(r"(?m)^  data: (error-data-\d{8}-\d{6}\.json)$", errors)
            self.assertTrue(found, errors)
            text = (Path(tmp) / found.group(1)).read_text(encoding="utf-8")
            for who in drivers:
                self.assertNotIn(who, text)
            self.assertNotIn(str(Path(tmp)), text)
            header, snaps = debuglog.load_error_data(Path(tmp) / found.group(1))
            self.assertEqual(len(snaps), debuglog.ERROR_DATA_SNAPS)
            self.assertIn("TypeError", header["error"])

    def test_the_same_error_again_saves_nothing_more(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = self._app(tmp)
            for _ in range(30):
                app._show_error(self._error())
            self.assertEqual(len(list(Path(tmp).glob("error-data-*.json"))), 1)

    def test_no_log_folder_saves_nothing_and_stops_nothing(self):
        app = self._app(None)
        app._show_error(self._error())
        self.assertIn("TypeError", app.error)


class ReplayToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        spec = importlib.util.spec_from_file_location("replay_error", ROOT / "tools" / "replay_error.py")
        self.tool = importlib.util.module_from_spec(spec)
        with mock.patch.object(sys, "path", list(sys.path)):
            spec.loader.exec_module(self.tool)

    def _run(self, path):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = self.tool.replay(path)
        return code, out.getvalue()

    def test_data_that_no_longer_fails(self):
        name = debuglog.save_error_data(self.tmp, [_snap(10.0), _snap(10.2)], "TypeError: then", "9.9.9")
        code, out = self._run(self.tmp / name)
        self.assertEqual(code, 0)
        self.assertIn("The error then: TypeError: then", out)
        self.assertIn("No error in these 2 updates", out)

    def test_data_that_fails_again_says_where(self):
        name = debuglog.save_error_data(self.tmp, [_snap()], "TypeError: then")

        def broken(self, snap):
            return 2.0 * None
        with mock.patch.object(Engineer, "update", broken):
            code, out = self._run(self.tmp / name)
        self.assertEqual(code, 1)
        self.assertIn("Update 1 of 1 fails: TypeError", out)
        self.assertIn("test_debuglog.py:", out)
        self.assertNotIn(str(ROOT), out)                           # file names only

    def test_a_file_that_is_not_one(self):
        bad = self.tmp / "error-data-x.json"
        bad.write_text("not json", encoding="utf-8")
        code, out = self._run(bad)
        self.assertEqual(code, 2)
        self.assertIn("Cannot read error-data-x.json", out)


if __name__ == "__main__":
    unittest.main()
