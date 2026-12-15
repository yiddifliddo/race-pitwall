"""The engineer's radio (race_engineer/radio.py): over the line, tyres, temperatures, retirements,
stint pace, and quiet while a car is close, "Clear." and the overtake."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import iracing_source, lmu_source  # noqa: E402
from race_engineer.model import CarSnap, Snapshot  # noqa: E402
from race_engineer.pitcalls import PitCalls  # noqa: E402
from race_engineer.radio import (Radio, lap_time_words, lap_words, out_words, pace_words, temp_change_words,  # noqa: E402
                                 temp_report_words, tyre_report_words, tyre_state)
from race_engineer.voice import INFO, TRAFFIC, spoken  # noqa: E402

LENGTH = 5000.0


def car(i, frac, cls="GT3", place=None, laps=5, speed=200.0, in_pit=False, out=None, last=None, best=None,
        sectors=None):
    return CarSnap(id=i, number=str(i), driver="", cls=cls, place=place or i, laps=laps, lap_frac=frac % 1.0,
                   x=0.0, y=0.0, speed_kph=speed, in_pit=in_pit, last_lap_s=last, best_lap_s=best,
                   last_sectors=sectors, out=out)


def snap(t, cars, temps=None, optimal=None, track=None, air=None, tread=(90, 90, 90, 90), **extra):
    w = None if track is None else SimpleNamespace(track_temp_c=track, air_temp_c=air)
    return Snapshot(elapsed_s=t, time_left_s=3600, flag="green", yellow_sectors=[False] * 3, cars=cars,
                    player_id=1, fuel_l=50, fuel_capacity_l=100, energy_pct=None, track_name="Test",
                    track_length_m=LENGTH, tyre_tread_pct=list(tread), tyre_compound="Medium", weather=w,
                    extra=dict(extra, tyre_temps_c=temps, tyre_optimal_c=optimal))


def state(t, place=3, class_place=None, race=True, rivals=None, cars=()):
    return {"session": {"elapsed_s": t, "race": race, "finished": False},
            "player": {"id": 1, "lap": 6, "laps_done": 5, "place": place, "class_place": class_place or place,
                       "in_pit": False, "finished": False},
            "tyres": {"tread_pct": [90, 90, 90, 90]}, "rivals": rivals or {}, "cars": list(cars)}


def said(radio):
    return [str(c) for c in radio.calls]


class WordsTests(unittest.TestCase):
    def test_words(self):
        self.assertEqual(lap_time_words(109.34), "1:49.3")
        self.assertEqual(lap_time_words(65.25), "1:05.3")
        self.assertEqual(spoken("Lap 1:49.3. Lap 1:05.2."), "Lap one forty-nine point three. Lap one oh five point two.")
        self.assertEqual(spoken("Lap 2:00.4."), "Lap two oh oh point four.")
        self.assertEqual(spoken("Lap 2:00.0."), "Lap two oh oh point nought.")
        self.assertNotIn("one fifty-nine", spoken("Time left 1:59:53."))             # a clock: not a lap time
        rivals = {"ahead": {"gap_s": 2.43, "laps_apart": 0, "closing_s_per_lap": 0.31},
                  "behind": {"gap_s": 1.8, "laps_apart": 0, "closing_s_per_lap": 0.2}}
        self.assertEqual(lap_words({"lap_time_s": 109.34}, [110.0, 109.8, 110.2, 109.6, 109.34], rivals, True, True),
                         "Lap 1:49.3. Last five average 1:49.8. Gap ahead 2.4 seconds, gained 3 tenths. "
                         "Gap behind 1.8 seconds, lost 2 tenths.")
        self.assertEqual(lap_words({"lap_time_s": 109.34}, [110.0, 109.34], rivals, False, True), "Lap 1:49.3.")
        clean = {"lap_time_s": 109.34, "clean": True}
        self.assertEqual(lap_words(clean, [], None, False, True, prev_s=109.75), "Lap 1:49.3, 4 tenths quicker.")
        self.assertEqual(lap_words(clean, [], None, False, True, prev_s=109.1), "Lap 1:49.3, 2 tenths slower.")
        self.assertEqual(lap_words(clean, [], None, False, True, prev_s=109.37), "Lap 1:49.3, the same.")
        self.assertEqual(lap_words(clean, [], None, False, True, prev_s=110.6, best_before_s=109.5),
                         "Lap 1:49.3, best lap, 1.3 seconds quicker.")
        self.assertEqual(lap_words({"lap_time_s": 109.34, "clean": False}, [], None, False, True, prev_s=110.6),
                         "Lap 1:49.3.")                     # not a clean lap: no comparison
        close = {"ahead": {"gap_s": 0.8, "laps_apart": 0}, "behind": {"gap_s": 3.0, "laps_apart": 1}}
        self.assertEqual(lap_words({"lap_time_s": 109.3}, [109.3, 109.0, 109.6], close, True, True),
                         "Lap 1:49.3. Last three average 1:49.3.")
        self.assertEqual(tyre_report_words([72, 70, 80, 78], [88, 104, 85, 86], [85] * 4, "dry"),
                         "Tyre report. Tread: fronts 72 and 70, rears 80 and 78 percent. Temperatures: fronts 88 "
                         "and 104, rears 85 and 86. Front right hot, 104.")
        self.assertTrue(tyre_report_words(None, [80, 80, 80, 80], None, "dry").endswith("All in the window."))
        self.assertEqual(tyre_state([60, 80, 105, 90], None, "dry"), ["cold", "ok", "hot", "ok"])
        self.assertEqual(temp_change_words(24.2, 30.4, 18.0, 21.0), "Track temperature down 6 degrees, now 24. Air 18, down 3.")
        self.assertEqual(temp_report_words(24, 18, 30, 18), "Track 24 degrees. Air 18. Since the start: track down 6, air unchanged.")
        self.assertEqual(out_words("7", "dnf", 3, True), "Car #7 is out, from P3 in class.")
        self.assertEqual(out_words("7", "dq", None, False), "Car #7 disqualified.")

    def test_pace_words(self):
        mine = [{"lap_time_s": 110.0, "sectors_s": [30.0, 40.3, 39.7]} for _ in range(5)]
        theirs = [{"lap_time_s": 109.5, "sectors_s": [30.0, 39.9, 39.6]} for _ in range(5)]
        self.assertEqual(pace_words(mine, theirs, "7"),
                         "Car #7 ahead is 5 tenths a lap quicker this stint, most in sector 2, 4 tenths.")
        wobbly = [{"lap_time_s": 110.0, "sectors_s": [30.0, 40.0 + d, 40.0]} for d in (0, 0.6, -0.3, 0.5, -0.4)]
        self.assertIn("Sector 2 is inconsistent", pace_words(wobbly, [], None))
        self.assertEqual(pace_words(mine, mine, "7"), "")


class LapCallTests(unittest.TestCase):
    def test_said_after_the_line_and_held_while_a_car_is_close(self):
        r = Radio()
        log = [{"lap": n, "lap_time_s": 110.0, "clean": True, "pitted": False} for n in range(1, 5)]
        me = lambda t: car(1, 0.02 + t * 0.0003)                                     # noqa: E731
        r.update(snap(100, [me(0), car(2, 0.5)]), state(100), log)
        log.append({"lap": 5, "lap_time_s": 109.34, "clean": True, "pitted": False})
        # A car right behind: held.
        r.update(snap(101, [me(1), car(2, 0.02 + 0.0003 - 0.001)]), state(101), log)
        self.assertEqual(said(r), [])
        self.assertTrue(r.state["busy"])
        # Gone: said, at the info level.
        for t in range(102, 106):
            r.update(snap(t, [me(t - 100), car(2, 0.5)]), state(t), log)
            if r.calls:
                break
        self.assertEqual(said(r), ["Lap 1:49.3, best lap, 7 tenths quicker. Last five average 1:49.9."])
        self.assertEqual(r.calls[0].priority, INFO)

    def test_not_on_the_laps_before_a_stop(self):
        for stop in ({"phase": "run", "laps_until": 1}, {"phase": "box", "laps_until": 0}):
            r, log = Radio(), []
            r.update(snap(100, [car(1, 0.1)]), state(100), log)
            log.append({"lap": 1, "lap_time_s": 110.0, "clean": True, "pitted": False})
            st = dict(state(101), next_stop=stop)
            r.update(snap(101, [car(1, 0.11)]), st, log)
            self.assertEqual(said(r), [])

    def test_no_call_for_a_lap_through_the_pits_or_when_off(self):
        for log_entry, radio in (({"lap": 1, "lap_time_s": 140.0, "clean": False, "pitted": True}, Radio()),
                                 ({"lap": 1, "lap_time_s": 110.0, "clean": True, "pitted": False}, Radio(lap_calls=False))):
            log = []
            radio.update(snap(100, [car(1, 0.1)]), state(100), log)
            log.append(log_entry)
            radio.update(snap(101, [car(1, 0.11)]), state(101), log)
            self.assertEqual(said(radio), [])


class TyreTests(unittest.TestCase):
    def test_cold_then_in_the_window_after_a_stop(self):
        r = Radio()
        heard = []
        r.update(snap(100, [car(1, 0.9, in_pit=True)], temps=[35] * 4, optimal=[85] * 4), state(100), [])
        for i, temps in enumerate([[40, 41, 38, 39], [60, 62, 58, 59], [74, 75, 73, 74], [80, 81, 79, 80]]):
            r.update(snap(101 + i * 30, [car(1, 0.95 + i * 0.01)], temps=temps, optimal=[85] * 4), state(101 + i * 30), [])
            heard += [(str(c), c.priority) for c in r.calls]
        self.assertEqual(heard, [("Tyres are cold. Rear left 38 degrees. Take care.", TRAFFIC),
                                 ("Tyres are in the window.", INFO)])

    def test_report_every_twelve_laps_and_on_the_key(self):
        r = Radio()
        log = []
        r.update(snap(100, [car(1, 0.1)], temps=[88] * 4, optimal=[85] * 4), state(100), log)
        log.append({"lap": 12, "lap_time_s": 110.0, "clean": True, "pitted": False})
        r.update(snap(101, [car(1, 0.11)], temps=[88] * 4, optimal=[85] * 4), state(101), log)
        self.assertEqual(said(r)[1], "Tyre report. Tread: fronts 90 and 90, rears 90 and 90 percent. "
                                     "Temperatures: fronts 88 and 88, rears 88 and 88. All in the window.")
        self.assertEqual(r.report("tyres"), said(r)[1])


class TempTests(unittest.TestCase):
    def test_more_than_five_degrees(self):
        r = Radio()
        heard = []
        for i, (track, air) in enumerate([(30, 21), (27, 20), (25.0, 19), (24.9, 18), (19.5, 17), (19, 16)]):
            r.update(snap(100 + i * 60, [car(1, 0.1 + i * 0.1)], track=track, air=air), state(100 + i * 60), [])
            heard += said(r)
        self.assertEqual(heard, ["Track temperature down 5 degrees, now 25. Air 18, down 3.",
                                 "Track temperature down 5 degrees, now 20. Air 17, down 1."])
        self.assertEqual(r.report("temps"), "Track 19 degrees. Air 16. Since the start: track down 11, air down 5.")


class OutTests(unittest.TestCase):
    def test_own_class_said_other_class_listed(self):
        r = Radio()
        cars = lambda o2, o3: [car(1, 0.1, place=3), car(2, 0.5, place=1, out=o2),          # noqa: E731
                               car(3, 0.6, cls="LMP2", place=2, out=o3), car(4, 0.7, place=4)]
        r.update(snap(100, cars(None, None)), state(100), [])
        r.update(snap(101, cars("dnf", "dnf")), state(101), [])
        self.assertEqual(said(r), ["Car #2 is out, from P1 in class."])
        self.assertEqual([(o["number"], o["mine"]) for o in r.state["out"]], [("2", True), ("3", False)])

    def test_a_car_that_leaves_the_race(self):
        r = Radio()
        for t in range(100, 200, 5):
            cars = [car(1, 0.1, place=2)] + ([car(2, 0.5, place=1)] if t < 170 else [])
            r.update(snap(t, cars), state(t, place=2), [])
            if r.calls:
                break
        self.assertEqual(said(r), ["Car #2 is out, from P1."])

    def test_not_in_practice(self):
        r = Radio()
        r.update(snap(100, [car(1, 0.1), car(2, 0.5)]), state(100, race=False), [])
        r.update(snap(101, [car(1, 0.1), car(2, 0.5, out="dnf")]), state(101, race=False), [])
        self.assertEqual(said(r), [])


class ReviewFixTests(unittest.TestCase):
    def test_cars_already_out_when_first_seen_are_listed_not_said(self):
        r = Radio()
        r.update(snap(3000, [car(1, 0.1), car(2, 0.5, out="dnf"), car(3, 0.6, out="Disconnected")]), state(3000), [])
        r.update(snap(3001, [car(1, 0.11), car(2, 0.5, out="dnf"), car(3, 0.6, out="Disconnected")]), state(3001), [])
        self.assertEqual(said(r), [])
        self.assertEqual([o["number"] for o in r.state["out"]], ["2", "3"])

    def test_a_small_step_back_of_the_clock_says_no_old_laps(self):
        r = Radio()
        log = [{"lap": n, "lap_time_s": 110.0, "clean": True, "pitted": False} for n in range(1, 13)]
        r.update(snap(2000, [car(1, 0.1)]), state(2000), log)
        heard = []
        for t in (2001, 1999, 2000, 1990, 1991):              # back 2 s, then a restart (back 10 s)
            r.update(snap(t, [car(1, 0.12)]), state(t), log)
            heard += said(r)
        self.assertEqual(heard, [])

    def test_in_the_window_only_with_all_four_in_it(self):
        r, heard = Radio(), []
        r.update(snap(100, [car(1, 0.9, in_pit=True)], temps=[35] * 4, optimal=[85] * 4), state(100), [])
        for i, temps in enumerate([[100, 101, 60, 62], [100, 101, 80, 80], [95, 96, 80, 80]]):
            r.update(snap(101 + i * 30, [car(1, 0.95 + i * 0.01)], temps=temps, optimal=[85] * 4), state(101 + i * 30), [])
            heard.append([str(c) for c in r.calls])
        self.assertEqual(heard, [["Tyres are cold. Rear left 60 degrees. Take care."], [], ["Tyres are in the window."]])

    def test_one_entry_a_lap_when_the_lap_time_changes_after_the_line(self):
        r = Radio()
        r.note_laps(snap(0, [car(1, 0.1), car(2, 0.2, laps=19, last=109.0, best=108.9)]))
        r.note_laps(snap(1, [car(1, 0.1), car(2, 0.2, laps=20, last=109.31, best=108.9)]))
        r.note_laps(snap(2, [car(1, 0.1), car(2, 0.2, laps=20, last=109.3127, best=108.9)]))
        self.assertEqual([(x["lap"], x["lap_time_s"]) for x in r._car_laps[2]], [(20, 109.3127)])

    def test_a_temperature_change_waits_out_a_long_stop(self):
        r = Radio()
        r.update(snap(100, [car(1, 0.1)], track=30, air=20), state(100), [])
        heard = []
        for t in range(101, 300, 10):                         # in the pits for over 60 s while it cools
            r.update(snap(t, [car(1, 0.9, in_pit=True)], track=23, air=19), state(t), [])
            heard += said(r)
        for t in range(300, 340, 10):
            r.update(snap(t, [car(1, 0.1 + (t - 300) / 1000)], track=23, air=19), state(t), [])
            heard += said(r)
        self.assertEqual(heard, ["Track temperature down 7 degrees, now 23. Air 19, down 1."])


class CloseTests(unittest.TestCase):
    def run_pass(self, follow_s, place_after, other_cls="GT3"):
        """The player (on 0.5 of the lap) follows car 2 just ahead, then passes it."""
        r, heard, t = Radio(), [], 100.0
        d = 0.0004                                         # car 2 ahead by 2 m... set below
        offset = 25.0 / LENGTH                             # 25 m ahead: 0.45 s at 200 km/h
        steps = int(follow_s / 0.1)
        for _ in range(steps):
            r.update(snap(t, [car(1, 0.5, place=4), car(2, 0.5 + offset, cls=other_cls, place=3)]), state(t, place=4), [])
            heard += said(r)
            t += 0.1
        for k in range(60):                                # 1 m a step: alongside, then past
            gap = offset - k / LENGTH
            place = 4 if gap > -12 / LENGTH else place_after
            r.update(snap(t, [car(1, 0.5, place=place), car(2, 0.5 + gap, cls=other_cls, place=7 - place)]),
                     state(t, place=place), [])
            heard += [(str(c), c.priority) for c in r.calls]
            t += 0.1
        for _ in range(60):
            r.update(snap(t, [car(1, 0.5, place=place_after), car(2, 0.5 - 60 / LENGTH, cls=other_cls)]),
                     state(t, place=place_after), [])
            heard += [(str(c), c.priority) for c in r.calls]
            t += 0.1
        return heard

    def test_overtake(self):
        self.assertEqual(self.run_pass(20, 3), [("Clear. Nice move, that's P3.", TRAFFIC)])

    def test_a_pass_without_a_fight_is_only_clear(self):
        self.assertEqual(self.run_pass(2, 3), [("Clear.", TRAFFIC)])

    def test_lapping_a_car_of_the_class_is_only_clear(self):
        self.assertEqual(self.run_pass(20, 4), [("Clear.", TRAFFIC)])

    def test_passing_a_slower_class_says_nothing(self):
        self.assertEqual(self.run_pass(20, 3, other_cls="GT4"), [])

    def test_pit_calls_info_waits_while_busy(self):
        pc = PitCalls(sector_calls=True)
        st = state(100)
        st.update(player=dict(st["player"], lap=6), cars=[{"id": 1, "frac": 0.3, "pit_stops": 0}],
                  fastest_sector={"lap": 6, "sector": 2, "time_s": 31.4, "at_s": 99.0}, radio={"busy": True})
        self.assertEqual(pc.update(st), [])
        st["radio"] = {"busy": False}
        st["session"] = dict(st["session"], elapsed_s=101)
        self.assertEqual([str(c) for c in pc.update(st)], ["Fastest sector 2, 31.40."])


class GameTests(unittest.TestCase):
    def test_lmu_tyre_temps(self):
        W = lambda surf, carc, opt: SimpleNamespace(mTemperature=[surf + 273.15] * 3,     # noqa: E731
                                                    mTireCarcassTemperature=carc + 273.15, mOptimalTemp=opt)
        got = lmu_source.tyre_temps([W(80, 70, 358.15), W(82, 71, 358.15), W(78, 69, 358.15), W(79, 70, 358.15)])
        self.assertEqual(got["tyre_temps_c"], [80.0, 82.0, 78.0, 79.0])
        self.assertEqual(got["tyre_optimal_c"], [85.0] * 4)
        none = lmu_source.tyre_temps([W(-273.15, -273.15, 0)] * 4)
        self.assertEqual((none["tyre_temps_c"], none["tyre_optimal_c"]), (None, None))

    def test_iracing(self):
        class V:
            def get(self, name):
                return {"LF": 80, "RF": 82, "LR": 70, "RR": 72}[name[:2]]
        self.assertEqual(iracing_source.tyre_temps(V()), [80.0, 82.0, 70.0, 72.0])
        sess = {"ResultsPositions": [{"CarIdx": 3, "ReasonOutId": 0, "ReasonOutStr": "Running"},
                                     {"CarIdx": 5, "ReasonOutId": 32, "ReasonOutStr": "Disconnected"}]}
        self.assertEqual(iracing_source.out_reasons(sess), {5: "Disconnected"})


class ServerTests(unittest.TestCase):
    def test_keys_and_the_demo(self):
        from race_engineer.server import App
        from race_engineer.simulator import Simulator
        from race_engineer.strategist import Strategist
        d = Path(tempfile.mkdtemp())
        app = App(lambda: Simulator(race_minutes=20, speed=1000), log_dir=str(d), use_claude=False,
                  strategist=Strategist(enabled=False), settings_path=d / "settings.json")
        self.assertFalse(app.calls.gap_calls)                # the lap call carries the gaps
        heard = []
        for _ in range(4000):
            snap_ = app.source.poll()
            st = app.engineer.update(snap_)
            app.radio.note_laps(snap_)
            st["radio"] = app.radio.update(snap_, st, app.engineer.lap_log)
            heard += [str(c) for c in app.radio.calls]
            if any(h.startswith("Lap ") for h in heard):
                break
        # The demo starts in a pack: "Tyres are in the window." comes while cars are close, so it waits
        # and is dropped when too old (TyreTests has it said).
        self.assertTrue(any(h.startswith("Tyres are cold.") for h in heard), heard)
        self.assertTrue(any(h.startswith("Lap ") for h in heard), heard)
        done, words = app.key_action("tyres")
        self.assertTrue(done)
        self.assertTrue(words.startswith("Tyre report."))
        self.assertEqual(app.key_action("temps")[1], "No temperatures from the game.")   # the demo: no weather
        app2 = App(lambda: Simulator(race_minutes=20, speed=1000), log_dir=str(d), use_claude=False,
                   strategist=Strategist(enabled=False), radio_calls={"lap": False})
        self.assertTrue(app2.calls.gap_calls)               # no lap call: the gap call of its own


if __name__ == "__main__":
    unittest.main()
