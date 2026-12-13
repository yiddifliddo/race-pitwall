"""Checks for rain in the simulator, and the weather and tyres all the way through the Engineer:
its state, the lap log, earlier sessions matched by conditions, and the start-up options."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer import simulator as simmod
from race_engineer.engineer import Engineer, _slug
from race_engineer.simulator import Simulator, parse_weather


def positions(sim):
    return [(c.id, round(c.laps + c.lap_frac, 9), c.pit_stops, c.compound) for c in sim.snapshot().cars]


def run_to(sim, t_s, step=0.5, each=None):
    while sim.t < t_s and not sim.finished:
        sim.step(step)
        if each:
            each(sim)


class ParseWeatherTests(unittest.TestCase):
    def test_good_specs(self):
        self.assertEqual(parse_weather("rain-at:20,dry-at:45"), [(1200.0, "rain", 0.6), (2700.0, "dry", 0.0)])
        self.assertEqual(parse_weather("rain-at:5:0.9"), [(300.0, "rain", 0.9)])
        self.assertEqual(parse_weather(" start-wet:0.5 , dry-at:1 "), [(0.0, "start_wet", 0.5), (60.0, "dry", 0.0)])

    def test_bad_specs_name_the_part(self):
        for bad in ("", "rain", "rain-at:x", "rain-at:5:2", "rain-at:-1", "dry-at", "snow-at:5", "start-wet:3",
                    "rain-at:20,dry-at:10", "rain-at:nan", "rain-at:1:2:3"):
            with self.assertRaises(ValueError, msg=bad):
                parse_weather(bad)
        with self.assertRaisesRegex(ValueError, "snow-at:5"):
            parse_weather("rain-at:1,snow-at:5")
        with self.assertRaises(ValueError):
            Simulator(race_minutes=10, seed=1, weather="rain-at:oops")

    def test_the_lap_time_model_crosses_near_0_29(self):
        self.assertEqual(simmod.slick_loss(0.0), 0.0)
        self.assertGreater(simmod.wet_loss(0.0), 0.04)               # wets are slow on a dry track
        self.assertLess(simmod.slick_loss(0.25), simmod.wet_loss(0.25))
        self.assertGreater(simmod.slick_loss(0.35), simmod.wet_loss(0.35))


class SimulatorRainTests(unittest.TestCase):
    def test_no_rain_in_the_race_is_the_same_race(self):
        plain, rainless = Simulator(race_minutes=20, seed=5), Simulator(race_minutes=20, seed=5, weather="rain-at:999")
        for _ in range(4):
            run_to(plain, plain.t + 240)
            run_to(rainless, rainless.t + 240)
            self.assertEqual(positions(plain), positions(rainless))
        self.assertIsNone(plain.snapshot().weather)
        w = rainless.snapshot().weather
        self.assertEqual((w.rain, w.wetness, w.source), (0.0, 0.0, "sim"))
        self.assertEqual(plain.snapshot().extra["compounds_available"], ["Medium", "Wet"])
        self.assertEqual(plain.snapshot().extra["game"], "sim")
        self.assertNotIn("wetness", plain.snapshot().extra)

    def test_rain_wets_the_track_and_the_field_changes_tyres_on_different_laps_both_ways(self):
        sim = Simulator(race_minutes=40, seed=3, weather="rain-at:3:0.8,dry-at:15")
        to_wet, to_dry, laps_dry, laps_wet = {}, {}, [], []

        def watch(s):
            for c in s.cars:
                if c.is_player:
                    continue
                if c.compound == "Wet" and c.id not in to_wet:
                    to_wet[c.id] = c.laps
                if c.id in to_wet and c.compound == "Medium" and c.id not in to_dry:
                    to_dry[c.id] = c.laps

        run_to(sim, 120, each=watch)
        snap = sim.snapshot()
        self.assertEqual(snap.weather.wetness, 0.0)
        me = sim.player
        laps_dry.append(me.last_lap)
        run_to(sim, 14 * 60, each=watch)
        w = sim.snapshot().weather
        self.assertGreater(w.rain, 0.7)
        self.assertGreater(w.wetness, 0.5)
        self.assertLessEqual(w.wetness_min, w.wetness)
        self.assertLessEqual(w.wetness, w.wetness_max)
        self.assertEqual(sim.snapshot().extra["raining"], w.rain)
        laps_wet.append(me.last_lap)
        self.assertGreater(len(to_wet), len(sim.cars) // 2)
        self.assertGreater(len(set(to_wet.values())), 1)          # not all on the same lap
        self.assertEqual(me.compound, "Medium")                    # the player fits only what it is told to
        self.assertGreater(laps_wet[0], laps_dry[0] * 1.15)       # slicks in the wet are slow
        run_to(sim, 40 * 60, each=watch)
        self.assertEqual(sim.snapshot().weather.rain, 0.0)
        self.assertGreater(len(to_dry), len(to_wet) // 2)
        self.assertGreater(len(set(to_dry.values())), 1)
        by_id = {c.id: c for c in sim.snapshot().cars}
        self.assertEqual({by_id[i].compound_from for i in to_wet}, {"game"})

    def test_drying_track_has_a_dry_line(self):
        sim = Simulator(race_minutes=10, seed=2, weather="start-wet:0.25")
        self.assertTrue(all(c.compound == "Wet" for c in sim.cars))
        self.assertEqual(sim.snapshot().tyre_compound, "Wet")
        w = sim.snapshot().weather
        self.assertLess(w.wetness_min, 0.10)
        self.assertGreaterEqual(w.wetness_max - w.wetness_min, 0.30)

    def test_compound_stops_send_a_rival_in_for_another_compound(self):
        sim = Simulator(race_minutes=20, seed=4, weather="rain-at:999", compound_stops={9: {2: "Wet"}})
        after = []

        def watch(s):
            c = next(c for c in s.cars if c.id == 9)
            if c.pit_stops == 1 and not c.in_pit and not after:
                after.append((c.laps, c.compound))
        run_to(sim, 400, each=watch)
        self.assertEqual(after, [(2, "Wet")])
        # Wets on a dry track with no rain: it goes back to slicks at its next chance, as a team would.
        car9 = next(c for c in sim.cars if c.id == 9)
        self.assertEqual(car9.pit_stops, 2)

    def test_the_player_fits_the_takes_compound(self):
        sim = Simulator(race_minutes=20, seed=4, weather="rain-at:0:0.9")
        sim.follow({"stop_lap": 2, "take": {"add_l": 5.0, "compound_name": "Wet", "new_tyres": True},
                    "fuel_target": None})
        run_to(sim, 400, each=lambda s: s.follow(None) if s.player.pit_stops else None)
        self.assertEqual(sim.player.compound, "Wet")
        self.assertEqual(sim.snapshot().tyre_compound, "Wet")
        self.assertEqual(sim.player.pit_stops, 1)

    def test_follow_calls_boxes_when_the_screen_says_box(self):
        take = {"add_l": 0.0, "compound_name": "Wet", "new_tyres": True}
        for follow, want in ((True, "Wet"), (False, "Medium")):
            sim = Simulator(race_minutes=20, seed=4, weather="rain-at:0:0.9", follow_calls=follow)
            run_to(sim, 30, each=lambda s: s.advise({"take": take}, crossover={"call": "box"}))
            run_to(sim, 300)
            self.assertEqual(sim.player.compound, want, follow)
        sim = Simulator(race_minutes=20, seed=4, follow_calls=True)
        sim.advise({"take": take}, crossover=None)
        self.assertFalse(sim._xo_box)
        sim.advise({"take": take}, crossover={"call": "watch"})
        self.assertFalse(sim._xo_box)


class EngineerWeatherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def race(self, sim, eng, until_s):
        state = None
        while sim.t < until_s and not sim.finished:
            sim.step(0.5)
            state = eng.update(sim.snapshot())
            sim.follow(eng.orders)
            sim.advise(state.get("next_stop"), crossover=state.get("crossover"))
        return state

    def log_rows(self, eng):
        rows = [json.loads(line) for line in eng._log_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        return rows[0], rows[1:]

    def test_rain_all_the_way_through(self):
        sim = Simulator(race_minutes=25, seed=3, weather="rain-at:2:0.8")
        eng = Engineer(log_dir=self.tmp.name)
        state = self.race(sim, eng, 16 * 60)
        xo = state["crossover"]                                    # the rivals on wets are quicker ...
        self.assertEqual((xo["to"], xo["evidence"], xo["thin"]), ("wet", "rivals", False))
        self.assertGreater(xo["gain_s_per_lap"], 3.0)
        self.assertGreaterEqual(xo["sectors"], 3)
        self.assertIn(xo["status"], ("watch", "next_stop", "box"))
        self.assertTrue(xo["text"].startswith("Wets "))
        w = state["weather"]
        self.assertEqual((w["source"], w["raining"], w["trend"]), ("sim", True, "wetter"))
        self.assertEqual(w["episodes"]["rain"], 1)
        self.assertIn(w["band"], ("wet", "very wet"))
        self.assertEqual(state["compounds"]["available"], ["Medium", "Wet"])
        self.assertEqual(state["compounds"]["player"], {"name": "Medium", "cat": "dry"})
        for row in state["cars"]:
            self.assertIn(row["compound"], ("dry", "wet"))
            self.assertEqual(row["compound_from"], "game")
            self.assertIn("compound_name", row)
            self.assertIn("compound_since_lap", row)
        self.assertIn("wet", [r["compound"] for r in state["cars"]])
        self.assertIn("burn_from", state["player"])
        self.assertTrue(any(k.endswith("-wet") for k in state["tyres"]["wear_by_condition"]))
        self.assertEqual(state["tyres"]["wear_key"], "dry-wet")
        header, laps = self.log_rows(eng)
        self.assertEqual((header["game"], header["weather"]), ("sim", True))
        for key in ("rain", "wetness", "wetness_min", "wetness_max", "track_temp_c", "air_temp_c", "compound_cat"):
            self.assertIn(key, laps[-1])
        self.assertEqual(laps[0]["wetness"], 0.0)
        self.assertGreater(laps[-1]["wetness"], 0.4)
        self.assertGreater(laps[-1]["rain"], 0.5)
        self.assertEqual(laps[-1]["compound_cat"], "dry")
        self.assertLess(laps[-1]["track_temp_c"], laps[0]["track_temp_c"])

    def test_no_weather_changes_nothing_but_says_so(self):
        sim = Simulator(race_minutes=10, seed=3)
        eng = Engineer(log_dir=self.tmp.name)
        state = self.race(sim, eng, 4 * 60)
        self.assertIsNone(state["weather"])
        self.assertEqual((state["crossover"]["status"], state["crossover"]["call"]), ("none", None))
        self.assertEqual(state["tyres"]["wear_key"], "dry-dry")
        header, laps = self.log_rows(eng)
        self.assertEqual((header["game"], header["weather"]), ("sim", False))
        self.assertIsNone(laps[-1]["wetness"])
        self.assertEqual(laps[-1]["compound_cat"], "dry")

    def test_earlier_sessions_in_these_conditions_seed_the_burn(self):
        sim = Simulator(race_minutes=10, seed=3)
        snap = sim.snapshot()
        me = next(c for c in snap.cars if c.id == snap.player_id)
        folder = Path(self.tmp.name) / _slug(snap.track_name)
        folder.mkdir(parents=True)
        laps = [{"lap": i, "lap_time_s": 104.0, "clean": True, "fuel_used_l": 2.5, "energy_used": 6.0,
                 "tyre_wear": [1.5, 1.5, 1.0, 1.0], "compound": "Medium", "wetness": 0.0, "rain": 0.0,
                 "compound_cat": "dry", "track_temp_c": 30.0} for i in range(1, 6)]
        wet = [dict(l, fuel_used_l=1.0, wetness=0.6, compound_cat="wet", compound="Wet") for l in laps]
        (folder / "20200101-120000.jsonl").write_text("\n".join(json.dumps(r) for r in
            [{"type": "session", "track": snap.track_name, "cls": me.cls, "game": "sim"}] + laps + wet) + "\n",
            encoding="utf-8")
        eng = Engineer(log_dir=self.tmp.name)
        state = eng.update(snap)
        self.assertEqual((state["player"]["burn_from"], state["player"]["fuel_per_lap"]), ("history", 2.5))
        self.assertEqual(state["player"]["avg_lap_from"], "history")
        self.assertEqual(state["player"]["avg_lap_s"], 104.0)
        state = self.race(sim, eng, 5 * 60)
        self.assertEqual(state["player"]["burn_from"], "laps")
        self.assertNotEqual(state["player"]["fuel_per_lap"], 2.5)


class RunOptionTests(unittest.TestCase):
    def run_main(self, *argv):
        import run
        seen = {}

        class FakeApp:
            def __init__(self, make_source, **kw):
                seen["source"] = make_source()

        class Out(io.StringIO):
            def reconfigure(self, **kw):
                pass

        old = (run.App, run.serve, sys.argv)
        run.App, run.serve = FakeApp, lambda *a, **k: None      # nothing is started, no port is opened
        try:
            sys.argv = ["run.py", "--no-claude", "--voice", "off", *argv]
            with contextlib.redirect_stdout(Out()), contextlib.redirect_stderr(io.StringIO()):
                run.main()
        finally:
            run.App, run.serve, sys.argv = old
        return seen.get("source")

    def test_weather_and_follow_calls(self):
        sim = self.run_main("--source", "sim", "--weather", "rain-at:5,dry-at:20")
        self.assertEqual(sim._weather, [(300.0, "rain", 0.6), (1200.0, "dry", 0.0)])
        self.assertTrue(sim.follow_calls)                         # on with --weather
        sim = self.run_main("--source", "sim", "--weather", "rain-at:5", "--no-follow-calls")
        self.assertFalse(sim.follow_calls)
        sim = self.run_main("--source", "sim")
        self.assertIsNone(sim._weather)
        self.assertFalse(sim.follow_calls)

    def test_bad_or_misplaced_options_are_refused_at_start_up(self):
        for argv in (("--source", "sim", "--weather", "snow-at:5"), ("--source", "lmu", "--weather", "rain-at:5"),
                     ("--source", "iracing", "--follow-calls")):
            with self.assertRaises(SystemExit) as cm:
                self.run_main(*argv)
            self.assertEqual(cm.exception.code, 2, argv)


if __name__ == "__main__":
    unittest.main()
