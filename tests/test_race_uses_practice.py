"""A race plans from what a practice data run measured, by itself (engineer.py, the car book).

The car book (datarun.CarBook) keeps what a practice data run measured for a car at a track. The
Engineer reads this car's entry once a session and uses it from lap 1 wherever it would otherwise
use earlier sessions' figures or assumed ones: fuel and energy per lap, the lap time, the tyre wear,
the pit lane, the stand, the fuel ratio, the lap time per litre, the fade and the cold out-lap. Its
own measurements take over as soon as the session has them. With no entry for the car the race is
run exactly as before. With no practice data stored at all, state["practice"]["required"] says so
(the pages show "Practice Track Data Required").

Driven with the simulator through the real Engineer and PitCalls (tests.test_baseline.drive). The car
book and the lap logs live in temporary folders only.
"""
import json
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import datarun, engineer, history, plans  # noqa: E402
from race_engineer import undercut as uc  # noqa: E402
from race_engineer.engineer import Engineer, _slug  # noqa: E402
from race_engineer.pitcalls import ratio_words  # noqa: E402
from race_engineer.simulator import CAR_MODELS, DRY_COMPOUND, Simulator  # noqa: E402
from race_engineer.strategist import Strategist  # noqa: E402
from race_engineer.track import Track  # noqa: E402
from tests.test_baseline import box_calls, drive  # noqa: E402

DAY = "2026-12-20"
TRACK = Track().name                       # the simulator's track
CAR, CLS = CAR_MODELS["Hypercar"], "Hypercar"
MENU_RATIO = 0.45                          # the pit menu's ratio in the simulated race (the game's, cautious)
# What a data run measured for the simulated Hypercar (it really burns 3.6 L and 7.4% a lap, laps in
# about 104 s): set apart from the truth, so a figure taken from the book is known for one. The ratio
# 0.62 is well above what the burn and the reserve make (3.7 / 7.5 and the margin: 0.52), so it is
# the book's lap ratio that decides every ratio the plans and the calls give.
LAP_RATIO = 0.62
MEASURED = {"fuel_per_lap": 3.7, "energy_per_lap": 7.5, "fuel_ratio_lap": LAP_RATIO, "lap_s": 105.5,
            "pit_lane_loss_s": 27.0, "wear_per_lap": 2.2, "cold_tyre_s": 3.5, "fuel_s_per_l": 0.035,
            "fade_s_per_lap": 0.04, "tyre_change_s": 15.0}
FROM_GAME = {"stationary_s": 8.0, "capacity_l": 90.0, "fuel_ratio_max": 1.2}


def book_with(folder, *, track=TRACK, car=CAR, kind="dry", **more):
    """A car book in `folder` with one data run for the simulated Hypercar (MEASURED, FROM_GAME)."""
    book = datarun.CarBook(folder)
    fig = {k: {"v": v, "n": None, "from": "game"} for k, v in FROM_GAME.items()}
    fig.update({k: {"v": v, "n": 12, "from": "measured"} for k, v in {**MEASURED, **more}.items()})
    assert book.put("sim", track, car, kind, CLS, fig, DAY, temps={"track_temp_c": 31.0, "air_temp_c": 22.0})
    return book


def low_start(energy=12.0):
    """tune(): the car starts on so little energy that it must box at the end of lap 1."""
    done = []

    def tune(sim):
        if not done:
            done.append(1)
            sim.player.energy = energy
            sim.player.fuel = energy * MENU_RATIO
    return tune


def firsts():
    """each(): keeps the state of the first update, and of every update in the list."""
    seen = []

    def each(eng, state):
        seen.append(state)
    return seen, each


def ride(book, prepare=None, **kw):
    """drive() with this car book given to the engineer (None: no car book at all)."""
    seen, each = firsts()

    def ready(eng):
        eng.set_car_book(book)
        if prepare is not None:
            prepare(eng)
    got = drive(fuel_ratio=MENU_RATIO, each=each, prepare=ready, **kw)
    got["states"] = seen
    return got


def with_wet_entry(folder):
    """A car book with the dry entry (book_with) and a run on wets for the same car here."""
    book = book_with(folder)
    fig = {k: {"v": v, "n": 9, "from": "measured"} for k, v in WET.items()}
    assert book.put("sim", TRACK, CAR, "wet", CLS, fig, DAY)
    return datarun.CarBook(folder)


WET = {"fuel_per_lap": 4.2, "energy_per_lap": 8.4, "lap_s": 121.0, "wear_per_lap": 3.1}


def slicks(sim):
    """tune(): the player stays on slicks whatever the track is."""
    sim.player.compound = DRY_COMPOUND


class StandBook:
    """The stand book (pitbook.PitBook) as far as the engineer uses it: what it is seeded with."""

    def __init__(self):
        self.rev, self.seeded = 0, []

    def view(self, game, track):
        return None

    def seed(self, game, cls, shown):
        self.seeded.append(shown)
        return True


class TheRaceUsesTheBookTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def folder(self, name):
        path = self.tmp / name
        path.mkdir()
        return path

    def test_from_lap_1_the_plans_take_the_books_burn_lap_time_pit_lane_wear_and_ratio(self):
        got = ride(book_with(self.folder("book")), until_lap=2)
        st = got["states"][0]                                    # the very first update
        p = st["player"]
        self.assertEqual((p["burn_from"], p["fuel_per_lap"], p["energy_per_lap"]), ("book", 3.7, 7.5))
        self.assertEqual((p["avg_lap_from"], p["avg_lap_s"]), ("book", 105.5))
        pt = st["pit_times"]
        self.assertEqual((pt["pit_lane_loss_s"], pt["pit_lane_loss_source"]), (27.0, "book"))
        self.assertEqual((pt["source"], pt["tyre_change_s"], pt["stationary_s"]), ("book", 15.0, 8.0))
        self.assertEqual((st["tyres"]["wear_from"], max(st["tyres"]["wear_per_lap"])), ("book", 2.2))
        self.assertEqual(st["practice"], {"book": True, "at": DAY, "track_temp_c": 31.0, "air_temp_c": 22.0,
                                          "required": False})
        # The plans and the pit window are there from the first update, every fill on the book's ratio
        # with the margin the ratio calls carry (not the pit menu's 0.45).
        self.assertTrue(st["plans"])
        self.assertIsNotNone(st["pit_window"])
        for plan in st["plans"]:
            for stop in plan["stops"]:
                want = plans.stint_ratio(energy_to_pct=stop["energy_to_pct"], fuel_per_lap=3.7, energy_per_lap=7.5,
                                         lap_ratio=LAP_RATIO, capacity_l=90.0, ratio_max=1.2)[0]
                bare = plans.stint_ratio(energy_to_pct=stop["energy_to_pct"], fuel_per_lap=3.7, energy_per_lap=7.5,
                                         lap_ratio=None, capacity_l=90.0, ratio_max=1.2)[0]
                self.assertGreater(want, bare)                  # (the book's lap ratio is what decides)
                self.assertEqual(stop["fuel_ratio"], want, (plan["key"], stop))
        # The pit menu's 0.45 is below the measured ratio: "low" from the first update, not after laps.
        self.assertEqual((p["ratio_measured"], p["ratio_recommended"], p["ratio_status"]),
                         (LAP_RATIO, LAP_RATIO, "low"))

    def test_the_books_pit_lane_is_what_each_stop_is_costed_at(self):
        # Two books that differ only in the pit lane: every stop of the first plans differs by that.
        near = ride(book_with(self.folder("near")), until_lap=1)["states"][0]
        far = ride(book_with(self.folder("far"), pit_lane_loss_s=37.0), until_lap=1)["states"][0]
        a = [s["est_stop_s"] for p in near["plans"] for s in p["stops"]]
        b = [s["est_stop_s"] for p in far["plans"] for s in p["stops"]]
        self.assertTrue(a)
        self.assertEqual([y - x for x, y in zip(a, b)], [10] * len(a))

    def test_the_first_box_call_states_the_books_fuel_ratio(self):
        got = ride(book_with(self.folder("book")), until_lap=2, tune=low_start())
        calls = box_calls(got["said"])
        self.assertTrue(calls, got["said"])
        lap, words = calls[0]
        want = plans.stint_ratio(energy_to_pct=100, fuel_per_lap=3.7, energy_per_lap=7.5, lap_ratio=LAP_RATIO,
                                 capacity_l=90.0, ratio_max=1.2)[0]
        self.assertEqual(want, LAP_RATIO)
        self.assertEqual(lap, 1)
        self.assertIn(f"Fuel ratio {ratio_words(want)}.", words)
        self.assertIn("Energy to 100 percent.", words)
        # The pit menu's ratio is lower than the measured one: said once, before the box call.
        self.assertIn((1, f"Fuel ratio too low. Set {ratio_words(want)}."), got["said"])

    def test_without_an_entry_for_this_car_the_race_is_run_exactly_as_with_no_car_book(self):
        # No car book; a car book with nothing in it; one with this car at another track only; one
        # with another car here only. Every call said, every stop and every plan the same.
        other_track = book_with(self.folder("track"), track="Another Circuit")
        other_car = book_with(self.folder("car"), car="Sim LMP2")
        runs = [ride(b, until_lap=16) for b in (None, datarun.CarBook(self.folder("empty")), other_track, other_car)]

        def seen(run):
            return (run["said"], [{k: v for k, v in s.items() if k != "t"} for s in run["stops"]],
                    [json.dumps(r["plans"]) + json.dumps(r["next_stop"], sort_keys=True) for r in run["rows"]])
        first = seen(runs[0])
        self.assertTrue(box_calls(first[0]))                    # (a stop was called and made in it)
        for run in runs[1:]:
            self.assertEqual(seen(run), first)
        for run in runs:
            p = run["states"][0]["player"]
            self.assertEqual((p["burn_from"], p["avg_lap_from"]), (None, None))
            self.assertIs(run["states"][0]["practice"]["required"], True)
            self.assertEqual(run["states"][0]["pit_times"]["pit_lane_loss_source"], "assumed")

    def test_the_sessions_own_figures_take_over_once_it_has_them(self):
        got = ride(book_with(self.folder("book")), until_lap=6)
        last = got["states"][-1]
        p = last["player"]
        self.assertEqual(p["burn_from"], "laps")
        self.assertAlmostEqual(p["fuel_per_lap"], 3.6, delta=0.1)     # the car's own burn, not the book's 3.7
        self.assertAlmostEqual(p["energy_per_lap"], 7.4, delta=0.2)
        self.assertEqual(p["avg_lap_from"], "laps")
        self.assertEqual(last["tyres"]["wear_from"], "laps")
        self.assertNotEqual(p["ratio_measured"], LAP_RATIO)
        # Until then the book's: the hand-over is at the first counted lap, as for earlier sessions.
        froms = [s["player"]["burn_from"] for s in got["states"]]
        self.assertEqual(froms[0], "book")
        self.assertEqual(froms[froms.index("laps"):], ["laps"] * (len(froms) - froms.index("laps")))
        # The pit lane has no stop of its own yet: still the book's.
        self.assertEqual(last["pit_times"]["pit_lane_loss_source"], "book")

    def test_the_fuel_effect_the_fade_and_the_cold_out_lap_come_from_the_book(self):
        seen = []

        def look(eng):                           # each update's state, the fade's context and the out-lap
            real = eng.update

            def update(snap):
                st = real(snap)
                seen.append((st, eng._fctx and eng._fctx["class_fade"], eng._cold_or()))
                return st
            eng.update = update
        ride(book_with(self.folder("book")), prepare=look, until_lap=2)
        st, class_fade, cold = next(x for x in seen if x[0]["undercut"])
        fade = st["undercut"]["fade"]
        self.assertEqual((fade["fuel_from"], fade["fuel_s_per_l"]), ("book", 0.035))
        self.assertEqual((fade["cold_from"], fade["cold_tyre_s"]), ("book", 3.5))
        self.assertEqual((class_fade, cold), (0.04, 3.5))
        # Without the book: the assumed figures, as before.
        seen.clear()
        ride(None, prepare=look, until_lap=2)
        st, class_fade, cold = next(x for x in seen if x[0]["undercut"])
        fade = st["undercut"]["fade"]
        self.assertEqual((fade["fuel_from"], fade["cold_from"]), ("assumed", "assumed"))
        self.assertEqual((class_fade, cold), (None, uc.COLD_TYRE_S))

    def test_the_books_fade_stands_in_only_until_the_session_has_a_fade_of_its_own(self):
        engs = []
        ride(book_with(self.folder("book")), prepare=engs.append, until_lap=1)
        eng = engs[0]
        snap, player, _pit = eng._stop_ctx
        self.assertEqual(eng._fade_ctx(player, [player], 3.7)["class_fade"], 0.04)
        eng._fade_own = True                     # a fade measured on an earlier set this session
        self.assertIsNone(eng._fade_ctx(player, [player], 3.7)["class_fade"])

    def test_on_a_wet_track_on_slicks_the_dry_runs_lap_and_burn_are_not_used(self):
        # A run on slicks was made on a dry track: on a wet one its lap time, burn, ratio and wear do
        # not hold (earlier sessions in this wetness speak for them). Its pit lane and stand still do.
        st = ride(book_with(self.folder("book")), until_lap=1, tune=slicks,
                  sim_kw={"weather": "start-wet:0.6"})["states"][0]
        p = st["player"]
        self.assertEqual(st["weather"]["band"], "wet")
        self.assertEqual((p["burn_from"], p["avg_lap_from"]), (None, None))
        self.assertNotEqual(st["tyres"]["wear_from"], "book")
        self.assertEqual(st["pit_times"]["pit_lane_loss_source"], "book")
        self.assertEqual(st["practice"]["book"], True)

    def test_a_change_to_wets_is_planned_on_a_run_on_wets(self):
        engs, laps = [], []

        def look(eng):
            engs.append(eng)
            real = eng.crossover.expected_lap

            def expected_lap(now, **kw):
                laps.append((kw["to"], kw["history_lap"]))
                return real(now, **kw)
            eng.crossover.expected_lap = expected_lap
        ride(with_wet_entry(self.folder("book")), prepare=look, until_lap=4, tune=slicks,
             sim_kw={"weather": "start-wet:0.6"})
        eng = engs[0]
        snap, player, _pit = eng._stop_ctx
        self.assertEqual(eng._new_kind_burn(snap, player, "wet"), (4.2, 8.4))
        self.assertEqual(eng._rate_for("wet", snap, player), 3.1)
        self.assertEqual(eng._dry_reference(snap, player), 105.5)    # the dry run's lap, whatever the track
        self.assertTrue(laps)
        self.assertEqual({h for to, h in laps if to == "wet"}, {121.0})
        # On a dry track the run on wets does not hold for a change to wets.
        engs.clear()
        ride(with_wet_entry(self.folder("dry")), prepare=engs.append, until_lap=1)
        snap, player, _pit = engs[0]._stop_ctx
        self.assertEqual(engs[0]._new_kind_burn(snap, player, "wet"), (None, None))
        self.assertIsNone(engs[0]._rate_for("wet", snap, player))

    def test_a_stand_the_run_measured_takes_the_place_of_the_games_but_the_stand_book_gets_the_games(self):
        game = {"stationary_s": 30.0, "refuel_l_per_s": 2.0, "energy_pct_per_s": 2.0, "tyre_change_s": 20.0}
        stand, engs = StandBook(), []

        def look(eng):
            eng.book = stand
            engs.append(eng)

        def see(snap):
            return replace(snap, extra={**snap.extra, "game": "sim", "pit_times": dict(game)})
        st = ride(book_with(self.folder("book"), stationary_s=11.0), prepare=look, see=see,
                  until_lap=1)["states"][0]
        pt = st["pit_times"]
        self.assertEqual((pt["source"], pt["stationary_s"], pt["tyre_change_s"]), ("book", 11.0, 15.0))
        self.assertEqual((pt["refuel_l_per_s"], pt["energy_pct_per_s"]), (2.0, 2.0))   # the game's: the run has none
        # The stand book is seeded once, with the game's own figures as given.
        self.assertEqual(len(stand.seeded), 1)
        self.assertEqual((stand.seeded[0]["base_s"], stand.seeded[0]["tyres4_s"], stand.seeded[0]["from"]),
                         (30.0, 20.0, "game"))
        model = engs[0]._stop_model(CLS)
        self.assertEqual((model.source, model.base_s, model.tyres4_s), ("book", 11.0, 15.0))
        # With the game's figures alone (no measured stand), the game's stay and the seed is as today.
        stand.seeded.clear()
        st = ride(book_with(self.folder("game")), prepare=look, see=see, until_lap=1)["states"][0]
        pt = st["pit_times"]
        self.assertEqual((pt["source"], pt["stationary_s"], pt["tyre_change_s"]), ("book", 30.0, 15.0))
        self.assertEqual(stand.seeded[0]["base_s"], 30.0)
        stand.seeded.clear()
        st = ride(None, prepare=look, see=see, until_lap=1)["states"][0]
        self.assertEqual((st["pit_times"]["source"], st["pit_times"]["stationary_s"]), ("game", 30.0))
        self.assertEqual((stand.seeded[0]["base_s"], stand.seeded[0]["from"]), (30.0, "game"))

    def test_the_top_of_the_ratio_menu_is_the_books_when_the_game_gives_none(self):
        def see(snap):
            return replace(snap, extra={k: v for k, v in snap.extra.items() if k != "fuel_ratio_max"})
        st = ride(book_with(self.folder("book"), fuel_ratio_max=0.55), see=see, until_lap=1)["states"][0]
        self.assertTrue(st["plans"])
        for plan in st["plans"]:
            for stop in plan["stops"]:
                want = plans.stint_ratio(energy_to_pct=stop["energy_to_pct"], fuel_per_lap=3.7, energy_per_lap=7.5,
                                         lap_ratio=LAP_RATIO, capacity_l=90.0, ratio_max=0.55)
                self.assertEqual((stop["fuel_ratio"], want), (0.55, (0.55, True)), (plan["key"], stop))

    def test_the_entry_is_read_once_a_session_never_at_every_update(self):
        book = book_with(self.folder("book"))
        reads = []
        real = book.entry

        def entry(*a, **kw):
            reads.append(a)
            return real(*a, **kw)
        book.entry = entry
        got = ride(book, until_lap=3)
        self.assertGreater(len(got["states"]), 300)
        self.assertEqual(len(reads), len(set(reads)))           # each (game, track, car, kind) once
        self.assertLessEqual(len(reads), 3)

    def test_a_damaged_car_book_is_no_book(self):
        folder = self.folder("bad")
        (folder / datarun.BOOK_NAME).write_text('{"v": 1, "cars": [nope', encoding="utf-8")
        st = ride(datarun.CarBook(folder), until_lap=1)["states"][0]
        self.assertEqual((st["player"]["burn_from"], st["practice"]["book"], st["practice"]["required"]),
                         (None, False, True))


class PracticeRequiredTests(unittest.TestCase):
    """state["practice"]["required"]: no practice data stored for this car at this track."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.logs = self.tmp / "logs"
        self.logs.mkdir()

    def write_log(self, kind, cls=CLS, game="sim", clean=3, name="20261201-100000.jsonl"):
        """An earlier session's lap log at the simulator's track (a temporary folder)."""
        folder = self.logs / _slug(TRACK)
        folder.mkdir(exist_ok=True)
        rows = [{"type": "session", "track": TRACK, "cls": cls, "game": game, "session_kind": kind}]
        rows += [{"lap": n + 1, "clean": True, "lap_time_s": 104.0} for n in range(clean)]
        (folder / name).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    def required(self, *, laps=1, session=None, book=None):
        """state["practice"]["required"] at each update of a simulated session over `laps` laps."""
        sim = Simulator(race_minutes=60, seed=3, session=session)
        eng = Engineer(log_dir=self.logs, strategist=Strategist(enabled=False))
        eng.set_car_book(book)
        out = []
        while True:
            sim.step(0.5)
            st = eng.update(sim.snapshot())
            out.append((st["player"]["lap"], st["practice"]["required"]))
            if st["player"]["lap"] > laps:
                return out

    def test_with_no_practice_data_at_all_it_is_required_and_says_so_all_race(self):
        self.write_log("Race")                                  # a race here is not practice
        self.write_log("Practice", cls="LMP2", name="20261202-100000.jsonl")    # another class's practice
        self.write_log("Practice", game="lmu", name="20261203-100000.jsonl")    # another game's practice
        self.write_log("Practice", clean=2, name="20261204-100000.jsonl")       # too few clean laps
        self.assertEqual({r for _, r in self.required(laps=2)}, {True})

    def test_an_earlier_practice_session_here_in_this_class_is_practice_data(self):
        self.write_log("Practice")
        self.assertEqual({r for _, r in self.required()}, {False})

    def test_a_test_day_and_an_older_log_that_only_says_not_a_race_count_too(self):
        for kind in ("Test day", None):
            with self.subTest(kind=kind):
                for p in self.logs.rglob("*.jsonl"):
                    p.unlink()
                if kind is None:                                # an older log: {"race": false}, no kind
                    folder = self.logs / _slug(TRACK)
                    folder.mkdir(exist_ok=True)
                    rows = [{"type": "session", "track": TRACK, "cls": CLS, "game": "sim", "race": False}]
                    rows += [{"lap": n + 1, "clean": True} for n in range(3)]
                    (folder / "20261201-100000.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows),
                                                                  encoding="utf-8")
                else:
                    self.write_log(kind)
                self.assertTrue(history.has_practice(self.logs, _slug(TRACK), CLS, game="sim"))

    def test_a_session_another_copy_of_the_app_writes_mid_session_takes_the_warning_away_with_it(self):
        # The sessions done are read from the book every DATARUN_SESSIONS_READ_S, the practice data
        # once a session: once the book is seen to hold a session for this car, "Practice Track Data
        # Required" goes in the same update, never shown above "90 minute session done".
        folder = self.tmp / "book"
        sim = Simulator(race_minutes=60, seed=3)
        eng = Engineer(log_dir=self.logs, strategist=Strategist(enabled=False))
        eng.set_car_book(datarun.CarBook(folder))
        with mock.patch.object(engineer, "DATARUN_SESSIONS_READ_S", 0.0):
            for _ in range(5):
                sim.step(0.5)
                st = eng.update(sim.snapshot())
            self.assertIs(st["practice"]["required"], True)
            self.assertEqual(st["data_run_sessions"]["missing"], ["60", "90"])
            fig = {k: {"v": v, "n": 12, "from": "measured"} for k, v in MEASURED.items()}
            self.assertTrue(datarun.CarBook(folder).put("sim", TRACK, CAR, "dry", CLS, fig, DAY, session="90"))
            sim.step(0.5)
            st = eng.update(sim.snapshot())
        self.assertEqual(st["data_run_sessions"]["missing"], ["60"])
        # Main's two lines: the 90 done (big, green), and only the 60 still to do (yellow).
        self.assertEqual((st["data_run_sessions"]["done_words"], st["data_run_sessions"]["todo_words"]),
                         ("90 minute session done", "60 minute session still to do"))
        self.assertIs(st["practice"]["required"], False)

    def test_a_car_book_entry_on_any_kind_of_tyre_is_practice_data(self):
        book = book_with(self.tmp / "book", kind="wet")
        got = self.required(book=book)
        self.assertEqual({r for _, r in got}, {False})

    def test_in_practice_it_goes_as_soon_as_the_session_has_practice_laps_of_its_own(self):
        got = self.required(laps=6, session=1)
        self.assertIs(got[0][1], True)
        self.assertIs(got[-1][1], False)
        flips = [i for i in range(1, len(got)) if got[i][1] != got[i - 1][1]]
        self.assertEqual(len(flips), 1)                         # shown, then gone for good

    def test_the_pages_show_the_words(self):
        main = (ROOT / "race_engineer" / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="f-practice">Practice Track Data Required<', main)
        self.assertIn("pr && pr.required", main)
        # (The Race plan page that said it too is gone: the start window's Race Day Brief says it.)
        self.assertFalse((ROOT / "race_engineer" / "web" / "plan.html").exists())
        manual = (ROOT / "docs" / "USER-MANUAL.md").read_text(encoding="utf-8")
        self.assertIn("and with no practice data at all the main screen\nand the Race Day Brief say **Practice Track Data Required**.",
                      manual)

    def test_main_shows_a_session_done_big_and_green_and_only_what_is_still_to_do_in_yellow(self):
        main = (ROOT / "race_engineer" / "web" / "index.html").read_text(encoding="utf-8")
        # A green line for what is done, the yellow one only for what is still to do; each hidden empty.
        self.assertIn('<div class="practice-done" id="f-practice-done"></div>', main)
        self.assertIn('<div class="practice-ses" id="f-practice-ses"></div>', main)
        self.assertIn(".practice-done{margin:0 0 6px;font-size:22px;font-weight:750;color:var(--good)}", main)
        self.assertIn(".practice-done:empty{display:none}", main)
        self.assertIn(".practice-ses:empty{display:none}", main)   # nothing still to do: no yellow line
        self.assertIn("drawFuel(s.player, s.practice, s.data_run_sessions);", main)
        self.assertIn("const sesNow = p.finished ? ['', ''] : sesLines(ses);", main)
        self.assertIn("$('f-practice-done').textContent = sesNow[0];", main)
        self.assertIn("$('f-practice-ses').textContent = sesNow[1];", main)
        # The app's own words, else the same words worked from "missing".
        self.assertIn("return [ses.done_words, ses.todo_words];", main)
        self.assertIn("'60 and 90 minute sessions ' + tail : ms[0] + ' minute session ' + tail;", main)
        self.assertIn("return [say(done, 'done'), say(left, 'still to do')];", main)
        self.assertNotIn("sesWords", main)                          # (the one line saying both is gone)
        # The Practice Session button once the run completed its session: "Practice Session: 60 done".
        self.assertIn("go.textContent = done ? 'Practice Session: ' + psRun.session + ' done'", main)
        self.assertIn("#ps-go.done{border-color:var(--good);color:var(--good)}", main)
        lines = datarun.sessions_lines
        self.assertEqual(lines({"60": "2026-12-21", "90": None}), ("60 minute session done", "90 minute session still to do"))
        self.assertEqual(lines({"60": "2026-12-21", "90": "2026-12-22"}), ("60 and 90 minute sessions done", ""))
        self.assertEqual(lines({"60": None, "90": None}), ("", "60 and 90 minute sessions still to do"))
        # The end line says it the same way (datarun.sessions_words).
        words = datarun.sessions_words
        self.assertEqual(words({"60": "2026-12-21", "90": None}), "60 minute session done. 90 minute session still to do.")
        self.assertEqual(words({"60": None, "90": None}), "60 and 90 minute sessions still to do.")

    def test_a_data_run_that_completes_its_60_shows_it_done_at_once(self):
        # The run's own session counts in the state as soon as it is done, before the book is read again.
        folder = self.tmp / "book"
        sim = Simulator(race_minutes=60, seed=3)
        eng = Engineer(log_dir=self.logs, strategist=Strategist(enabled=False))
        eng.set_car_book(datarun.CarBook(folder))
        sim.step(0.5)
        st = eng.update(sim.snapshot())
        self.assertEqual(st["data_run_sessions"]["todo_words"], "60 and 90 minute sessions still to do")

        class Done:
            phase, session_done, session, kind = "done", True, "60", "dry"
            game, track = "sim", TRACK
            car = st["data_run_sessions"]["car"]

            def state(self):
                return {"sessions": {"60": DAY, "90": None}}

        eng._run = Done()
        snap = sim.snapshot()
        got = eng._sessions_state(snap, next(c for c in snap.cars if c.id == snap.player_id))
        self.assertEqual((got["sessions"]["60"], got["missing"], got["done_words"], got["todo_words"]),
                         (DAY, ["90"], "60 minute session done", "90 minute session still to do"))
        eng._run = None


if __name__ == "__main__":
    unittest.main()
