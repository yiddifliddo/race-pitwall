"""A session seen from its very start, with every car in its garage and nobody with a lap time.

The real case: Watkins Glen, 18 December, an online event. Practice ended and the game moved everyone
to qualifying: every car was put in its garage, every lap time was wiped, and the car's tyres read
"Wet" in the garage on a dry track, so no saved lap matched either. The rejoin sum for "the stop
under way" (the car is in the pits) multiplied by a lap time that was not there, every update failed
and the screens showed "Data stopped: TypeError ... 'float' and 'NoneType'" with nothing else until a
car of the class set a lap. These tests feed a real Engineer that moment and want a state every time.
"""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from race_engineer import history, server
from race_engineer.engineer import Engineer
from race_engineer.model import CarSnap, Snapshot, session_kind
from race_engineer.simulator import Simulator
from race_engineer.strategist import Strategist
from race_engineer.weather import Weather

TRACK = "Test Circuit"


def _history(folder: Path) -> None:
    """A practice lap log from an hour before: three clean dry laps on slicks, its first row begun in
    the garage on tyres the game named "Wet", its in-lap with no figures."""
    d = folder / "test-circuit"
    d.mkdir(parents=True, exist_ok=True)
    rows = [{"type": "session", "track": TRACK, "cls": "LMGT3", "started": "2026-12-18 21:44",
             "track_length_m": 5455, "game": "lmu", "race": False, "race_s": 7230}]
    laps = [(1, None, False, None, None, [None] * 4, "Wet", "wet", True),
            (2, 110.637, True, 2.813, 4.261, [1.081, 0.92, 0.826, 0.801], "Medium", "dry", False),
            (3, 109.701, True, 2.824, 4.276, [1.225, 1.0, 0.711, 0.693], "Medium", "dry", False),
            (4, 109.016, True, 2.864, 4.346, [1.094, 0.88, 0.663, 0.657], "Medium", "dry", False),
            (5, None, False, None, None, [None] * 4, "Medium", "dry", True)]
    for lap, t, clean, fuel, energy, wear, name, cat, pitted in laps:
        rows.append({"lap": lap, "lap_time_s": t, "clean": clean, "fuel_used_l": fuel, "energy_used": energy,
                     "tyre_wear": wear, "tyre_set": 1, "compound": name, "compound_cat": cat, "pitted": pitted,
                     "rain": 0.0, "wetness": 0.0, "track_temp_c": 38.5, "air_temp_c": 26.0})
    (d / "20261218-214306.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def _car(i: int, cls: str, *, in_pit: bool = True, best: float | None = None) -> CarSnap:
    out = not in_pit
    return CarSnap(id=i, number=str(i), driver=f"Test Driver {i}", cls=cls, place=i + 1, laps=6 if best else 0,
                   lap_frac=0.1 * (i % 9) if out else 0.04, x=float(i), y=0.0, speed_kph=180.0 if out else 0.0,
                   in_pit=in_pit, last_lap_s=best + 0.4 if best else None, best_lap_s=best,
                   pit_detail={"fuel": 1.0, "pit_state": 0, "garage": in_pit, "penalties": 0,
                               "driver_key": f"k{i}", "control": "player" if i == 0 else "online",
                               "slot": i == 0, "wear": None, "dents": None, "model": None})


def _snapshot(t: float, *, session: int = 5, compound: str | None = "Wet", rival_best: float | None = None,
              me_in_pit: bool = True, rivals_lap: bool = False) -> Snapshot:
    """One update. The player is car 0 (LMGT3). `session`: 1 practice, 5 qualifying, 10 race."""
    classes = ["LMGT3"] * 10 + ["LMP2"] * 5 + ["Hypercar"] * 5
    cars = []
    for i, cls in enumerate(classes):
        if i == 0:
            cars.append(_car(i, cls, in_pit=me_in_pit))
        elif rival_best and cls == "LMGT3" and i < 4:
            cars.append(_car(i, cls, in_pit=False, best=rival_best))
        elif rivals_lap and i % 2 and t > 30.0 + 5.0 * i:
            # Out of its garage and lapping (110 s a lap) while the player sits the session out.
            laps, frac = divmod((t - 30.0 - 5.0 * i) / 110.0, 1.0)
            cars.append(CarSnap(id=i, number=str(i), driver=f"Test Driver {i}", cls=cls, place=i + 1, laps=int(laps),
                                lap_frac=frac, x=float(i), y=frac, speed_kph=180.0, in_pit=False,
                                last_lap_s=110.0 if laps >= 2 else None, best_lap_s=110.0 if laps >= 2 else None,
                                pit_detail={"fuel": 1.0, "pit_state": 0, "garage": False, "penalties": 0,
                                            "driver_key": f"k{i}", "control": "online", "slot": False,
                                            "wear": None, "dents": None, "model": None}))
        else:
            cars.append(_car(i, cls))
    return Snapshot(
        elapsed_s=t, time_left_s=900.0 - t, flag="green", yellow_sectors=[False] * 3, cars=cars, player_id=0,
        fuel_l=72.0, fuel_capacity_l=100.0, energy_pct=100.0, track_name=TRACK, track_length_m=5455.0,
        tyre_tread_pct=[100.0] * 4, tyre_compound=compound,
        extra={"game": "lmu", "session": session, "sector_ends": [0.36, 0.63], "no_racing": False,
               "full_course_yellow": False, "lap_invalid": False, "penalties": 0, "max_laps": None,
               "clock_left_s": 900.0 - t, "player_finished": False, "damage": 0,
               "pit_times": {"refuel_l_per_s": 2.2, "stationary_s": 4.0, "tyre_change_s": 18.0,
                             "energy_pct_per_s": 2.5},
               "new_tyres_left": 16, "stream_events": [], "standings_fields": None,
               "repair_set": None, "fuel_ratio_set": 0.72, "fuel_ratio_max": 1.3, "pit_menu_fuel_item": False},
        weather=Weather(rain=0.0, wetness=0.0, wetness_min=0.0, wetness_max=0.0,
                        track_temp_c=37.3, air_temp_c=26.0, wind_ms=1.0, clouds=0.1, source="lmu"))


class SessionStartInTheGarageTests(unittest.TestCase):
    def _run(self, *, logs: bool = True, updates: int = 25, step_s: float = 0.2, **kw) -> list[dict]:
        """A NEW Engineer (as the server makes at a session change), fed five updates a second. Every
        update must give a state that can be sent to the pages."""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "tracks").mkdir()
            (work / "logs").mkdir()
            if logs:
                _history(work / "logs")
            eng = Engineer(log_dir=work / "logs", tracks_dir=work / "tracks")
            states = []
            for n in range(updates):
                state = eng.update(_snapshot(2.0 + step_s * n, **kw))
                json.dumps(state)
                states.append(state)
            return states

    def test_qualifying_from_its_start_with_wets_named_in_the_garage(self):
        """The crash itself: no lap of anybody's, and no saved lap for the tyres the game named."""
        states = self._run(session=5, compound="Wet")
        self.assertIsNone(states[-1]["player"]["avg_lap_s"])     # no lap time to go by: said so, not guessed

    def test_no_place_is_given_without_a_lap_time(self):
        """In the pits with no lap time: the stop under way has no rejoin place (not a made-up one)."""
        rejoin = self._run(session=5, compound="Wet")[-1].get("pit_rejoin")
        if rejoin is not None:
            self.assertIsNone(rejoin["place"])
            self.assertIsNone(rejoin["class_place"])

    def test_a_track_never_driven_before(self):
        """No saved laps at all, on slicks: the same moment at a new track."""
        self._run(logs=False, session=5, compound="Medium")

    def test_a_race_seen_from_the_garage(self):
        """The sum is not special to qualifying: a race joined in the garage at a new track."""
        self._run(logs=False, session=10, compound="Medium")
        self._run(session=10, compound="Wet")

    def test_the_sessions_that_always_worked_still_do(self):
        self._run(session=1, compound="Wet", rival_best=109.4)      # practice joined part-way
        self._run(session=5, compound="Medium")                     # the saved laps match the tyres
        self._run(session=5, compound="Wet", me_in_pit=False)       # already out of the pits
        self._run(session=5, compound=None)                         # the game names no tyre yet

    def test_a_driver_who_never_leaves_the_garage(self):
        """Some drivers sit a practice or a qualifying out. A whole 15 minutes in the garage, with the
        others lapping and with nobody lapping: a state on every update, to the end."""
        for session in (1, 5):
            for rivals_lap in (False, True):
                states = self._run(session=session, compound="Wet", updates=900, step_s=1.0, rivals_lap=rivals_lap)
                self.assertTrue(states[-1]["player"]["in_pit"])
                self.assertEqual(states[-1]["player"]["laps_done"], 0)


class SessionNameTests(unittest.TestCase):
    """Each session is named on the screens and in the logs: practice, qualifying, warm-up or race."""

    def test_the_word_for_each_session_number(self):
        want = {0: "Test day", 1: "Practice", 4: "Practice", 5: "Qualifying", 8: "Qualifying", 9: "Warm-up",
                10: "Race", 13: "Race"}
        for n, word in want.items():
            self.assertEqual(session_kind({"session": n}), word)
        self.assertEqual(session_kind({}), "Race")              # the simulator does not say: its race
        self.assertEqual(session_kind(None), "Race")
        self.assertEqual(session_kind({"session": None}), "Race")

    def test_the_state_and_the_lap_log_say_which_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "tracks").mkdir()
            (work / "logs").mkdir()
            eng = Engineer(log_dir=work / "logs", tracks_dir=work / "tracks")
            state = eng.update(_snapshot(2.0, session=5, compound="Medium"))
            self.assertEqual(state["session"]["kind"], "Qualifying")
            self.assertFalse(state["session"]["race"])
            state = Engineer(log_dir=None, tracks_dir=work / "tracks").update(_snapshot(2.0, session=10))
            self.assertEqual(state["session"]["kind"], "Race")

    def test_the_review_page_names_old_and_new_logs(self):
        self.assertEqual(history.session_word({"session_kind": "Qualifying", "race": False}), "Qualifying")
        self.assertEqual(history.session_word({"race": True}), "Race")          # a log from before the word
        self.assertEqual(history.session_word({"race": False}), "Not a race")
        self.assertIsNone(history.session_word({}))

    def test_the_pages_show_it_and_hide_it_between_sessions(self):
        web = Path(server.__file__).parent / "web"
        main = (web / "index.html").read_text(encoding="utf-8")
        pit = (web / "pit.html").read_text(encoding="utf-8")
        review = (web / "review.html").read_text(encoding="utf-8")
        for page in (main, pit):
            self.assertIn('id="h-kind"', page)
            self.assertIn(".kind || ''", page)
        self.assertIn("if (!live) $('h-kind').style.display = 'none'", main)
        self.assertIn("if (s.waiting) $('h-kind').style.display = 'none'", pit)
        self.assertIn('<th class="l">Session</th>', review)
        self.assertIn("x.kind || ''", review)


class ErrorsFileTests(unittest.TestCase):
    """An error the poll loop catches is written to errors.log in the log folder, so its details are
    never again only in a window that has been closed (the 18 December crash had to be hunted for)."""

    def _app(self, log_dir):
        app = server.App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=log_dir, use_claude=False,
                         strategist=Strategist(enabled=False), voice=False)
        show = app._show_error

        def quiet(exc):                          # the console copy is not wanted in the test output
            with contextlib.redirect_stderr(io.StringIO()):
                show(exc)
        app._show_error = quiet
        return app

    def _raise(self):
        try:
            return 2.0 * None
        except TypeError as exc:
            return exc

    def test_the_details_go_to_a_file_and_the_page_is_told(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = self._app(tmp)
            app._show_error(self._raise())
            text = (Path(tmp) / server.ERRORS_FILE).read_text(encoding="utf-8")
            self.assertIn("TypeError: unsupported operand type(s) for *: 'float' and 'NoneType'", text)
            self.assertIn("test_session_start.py:", text)            # where it was raised, by file name
            self.assertIn("in _raise: return 2.0 * None", text)
            self.assertIn("version ", text)
            self.assertNotIn(str(Path(__file__).parent), text)       # never a whole path (a user's folder)
            state = json.loads(app.state_json)
            self.assertEqual(state["error_log"], server.ERRORS_FILE)
            self.assertIn("TypeError", state["error"])

    def test_the_same_error_is_written_once_not_five_times_a_second(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = self._app(tmp)
            exc = self._raise()
            for _ in range(50):
                app._show_error(exc)
            text = (Path(tmp) / server.ERRORS_FILE).read_text(encoding="utf-8")
            self.assertEqual(text.count("--- "), 1)

    def test_the_file_stays_small(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = self._app(tmp)
            path = Path(tmp) / server.ERRORS_FILE
            old = "".join(f"--- old error {n}\n  line\n" for n in range(server.ERRORS_MAX_BYTES // 20))
            path.write_text(old, encoding="utf-8")
            app._show_error(self._raise())
            text = path.read_text(encoding="utf-8")
            self.assertLess(len(text), len(old))
            self.assertTrue(text.startswith("--- "))                 # cut at a whole entry
            self.assertIn("in _raise", text)                         # the new one is there

    def test_no_log_folder_or_one_that_cannot_be_written_never_stops_the_loop(self):
        app = self._app(None)
        app._show_error(self._raise())                               # nothing written, nothing raised
        self.assertIsNone(json.loads(app.state_json).get("error_log"))
        with tempfile.TemporaryDirectory() as tmp:
            blocked = Path(tmp) / "a-file-not-a-folder"
            blocked.write_text("x", encoding="utf-8")
            app = self._app(str(blocked))
            app._show_error(self._raise())
            self.assertIn("TypeError", json.loads(app.state_json)["error"])


if __name__ == "__main__":
    unittest.main()
