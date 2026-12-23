"""The engineer's radio (race_engineer/radio.py): over the line, tyres, temperatures, retirements,
stint pace, and quiet while a car is close, "Clear." and the overtake."""
import math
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
from race_engineer.radio import (Radio, Straights, lap_detail, lap_time_words, lap_words, out_words, pace_words, temp_change_words,  # noqa: E402
                                 temp_report_words, temp_limits, temp_warning_words, tyre_report_words, tyre_state)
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
        self.assertEqual(tyre_report_words([72, 70, 80, 78], [88, 97, 85, 86], "LMGT3", "dry"),
                         "Tyre report. Tread: fronts 72 and 70, rears 80 and 78 percent. Temperatures: fronts 88 "
                         "and 97, rears 85 and 86. Front right hot, 97.")
        # Judged on the lap's peak, the figure said the one now.
        self.assertEqual(tyre_report_words(None, [88, 90, 85, 86], "LMGT3", "dry", peak=[88, 100, 85, 86]),
                         "Tyre report. Temperatures: fronts 88 and 90, rears 85 and 86. Front right hot, 90.")
        self.assertTrue(tyre_report_words(None, [80, 80, 80, 80], None, "dry").endswith("All in the window."))
        self.assertEqual(tyre_state([50, 80, 100, 90], "LMGT3", "dry"), ["cold", "ok", "hot", "ok"])
        self.assertEqual(tyre_state([55, 80, 94, 145], "LMGT3", "dry"), ["ok", "ok", "ok", "cooking"])
        self.assertEqual(temp_warning_words([50, 80, 120, 90], ["cold", "ok", "cooking", "ok"]),
                         "Tyre temperatures. Front left cold, 50. Rear left very hot, 120.")
        self.assertEqual(temp_warning_words([80] * 4, ["ok"] * 4), "")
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
        # A car right behind: the lap time is said at the line all the same; the rest is held.
        r.update(snap(101, [me(1), car(2, 0.02 + 0.0003 - 0.001)]), state(101), log)
        self.assertEqual(said(r), ["Lap 1:49.3, best lap."])
        self.assertEqual(r.calls[0].priority, INFO)
        self.assertTrue(r.state["busy"])
        # Gone: the rest, after the usual pause, at the info level.
        heard = []
        for t in range(102, 130):
            r.update(snap(t, [me(t - 100), car(2, 0.5)]), state(t), log)
            heard += [(t, str(c), c.priority) for c in r.calls]
        self.assertEqual([(w, p) for _, w, p in heard], [("7 tenths quicker than last lap.", INFO)])
        self.assertGreaterEqual(heard[0][0], 101 + 6)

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
                                 ("Tyres are in the window. Tread: fronts 90 and 90, rears 90 and 90 percent. "
                                  "Temperatures: fronts 60 and 62, rears 58 and 59.", INFO)])

    def test_report_every_twelve_laps_and_on_the_key(self):
        r = Radio()
        log = []
        r.update(snap(100, [car(1, 0.1)], temps=[88] * 4, optimal=[85] * 4), state(100), log)
        log.append({"lap": 12, "lap_time_s": 110.0, "clean": True, "pitted": False})
        heard = []
        for t in range(101, 130):                     # the lap call first, then (spaced) the report
            r.update(snap(t, [car(1, 0.11 + (t - 101) * 0.01)], temps=[88] * 4, optimal=[85] * 4), state(t), log)
            heard += said(r)
        self.assertEqual(len(heard), 2, heard)
        self.assertTrue(heard[0].startswith("Lap "))
        self.assertEqual(heard[1], "Tyre report. Tread: fronts 90 and 90, rears 90 and 90 percent. "
                                   "Temperatures: fronts 88 and 88, rears 88 and 88. All in the window.")
        self.assertEqual(r.report("tyres"), heard[1])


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
        # The fronts hot (from 95), the rears cold (under 55); then the rears warm but the fronts still
        # hot over this lap (their peak); then, the next lap, all four in the window.
        for i, (temps, laps) in enumerate([([100, 101, 50, 52], 5), ([93, 94, 80, 80], 5), ([90, 91, 80, 80], 6)]):
            r.update(snap(101 + i * 30, [car(1, 0.95 + i * 0.01, laps=laps)], temps=temps, optimal=[85] * 4),
                     state(101 + i * 30), [])
            heard.append([str(c) for c in r.calls])
        self.assertEqual(heard, [["Tyres are cold. Rear left 50 degrees. Take care."], [],
                                 ["Tyres are in the window. Tread: fronts 90 and 90, rears 90 and 90 percent. "
                                  "Temperatures: fronts 90 and 91, rears 80 and 80."]])

    def test_one_entry_a_lap_when_the_lap_time_changes_after_the_line(self):
        r = Radio()
        r.note_laps(snap(0, [car(1, 0.1), car(2, 0.2, laps=19, last=109.0, best=108.9)]))
        r.note_laps(snap(1, [car(1, 0.1), car(2, 0.2, laps=20, last=109.31, best=108.9)]))
        r.note_laps(snap(2, [car(1, 0.1), car(2, 0.2, laps=20, last=109.3127, best=108.9)]))
        self.assertEqual([(x["lap"], x["lap_time_s"]) for x in r.rival_laps.laps(2)], [(20, 109.3127)])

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

    def test_pit_calls_one_info_call_an_update(self):
        pc = PitCalls(sector_calls=True)
        st = state(100)
        st.update(player=dict(st["player"], lap=6), cars=[{"id": 1, "frac": 0.3, "pit_stops": 0}],
                  fastest_sector={"lap": 6, "sector": 2, "time_s": 31.4, "at_s": 99.0}, radio={"busy": False},
                  weather={"raining": True, "episodes": {"rain": 1}})
        first = [str(c) for c in pc.update(st)]
        st["session"] = dict(st["session"], elapsed_s=101)
        second = [str(c) for c in pc.update(st)]
        self.assertEqual((len(first), len(second)), (1, 1))
        self.assertEqual(sorted(first + second), ["Fastest sector 2, 31.40.", "Rain starting."])

    def test_pit_calls_info_waits_while_busy(self):
        pc = PitCalls(sector_calls=True)
        st = state(100)
        st.update(player=dict(st["player"], lap=6), cars=[{"id": 1, "frac": 0.3, "pit_stops": 0}],
                  weather={"raining": True, "episodes": {"rain": 1}}, radio={"busy": True})
        self.assertEqual(pc.update(st), [])
        st["radio"] = {"busy": False}
        st["session"] = dict(st["session"], elapsed_s=101)
        self.assertEqual([str(c) for c in pc.update(st)], ["Rain starting."])

    def test_a_best_sector_goes_as_the_sector_ends_or_not_at_all(self):
        best = {"lap": 6, "sector": 2, "time_s": 31.4, "at_s": 99.0}
        # Off a straight (busy), no traffic: said at once.
        pc, st = PitCalls(sector_calls=True), state(100)
        st.update(player=dict(st["player"], lap=6), cars=[{"id": 1, "frac": 0.3, "pit_stops": 0}],
                  fastest_sector=best, radio={"busy": True, "traffic": False})
        self.assertEqual([str(c) for c in pc.update(st)], ["Fastest sector 2, 31.40."])
        # Traffic as it ends: skipped, and not said once the road is clear.
        pc, st = PitCalls(sector_calls=True), state(100)
        st.update(player=dict(st["player"], lap=6), cars=[{"id": 1, "frac": 0.3, "pit_stops": 0}],
                  fastest_sector=best, radio={"busy": True, "traffic": True})
        self.assertEqual(pc.update(st), [])
        st["radio"] = {"busy": False, "traffic": False}
        st["session"] = dict(st["session"], elapsed_s=101)
        self.assertEqual(pc.update(st), [])
        # Too old (the voice was away): not said.
        pc, st = PitCalls(sector_calls=True), state(120)
        st.update(player=dict(st["player"], lap=6), cars=[{"id": 1, "frac": 0.3, "pit_stops": 0}],
                  fastest_sector=best, radio={"busy": False, "traffic": False})
        self.assertEqual(pc.update(st), [])

    def test_traffic_is_a_car_within_one_and_a_half_seconds(self):
        r = Radio()
        r.update(snap(100, [car(1, 0.3)]), state(100), [])
        self.assertFalse(r.state["traffic"])
        v = 200 / 3.6
        r.update(snap(101, [car(1, 0.3), car(2, 0.3 - 1.2 * v / LENGTH)]), state(101), [])
        self.assertTrue(r.state["traffic"])
        r.update(snap(102, [car(1, 0.3), car(2, 0.3 - 2.5 * v / LENGTH)]), state(102), [])
        self.assertFalse(r.state["traffic"])


class FeedbackTests(unittest.TestCase):
    """After the first race with the radio: one overtake was called twice, everything came at
    once, nothing in a pack, the straights for the info, three shorter lap calls, the tyres."""

    def test_three_lap_calls_in_turn(self):
        rivals = {"ahead": {"gap_s": 2.43, "laps_apart": 0, "closing_s_per_lap": 0.31}, "behind": None}
        e = {"lap_time_s": 109.34, "clean": True}
        recent = [110.0, 109.8, 110.2, 109.6, 109.34]
        self.assertEqual(lap_words(e, recent, rivals, True, True, 109.75, 109.0, variant="delta"),
                         "Lap 1:49.3, 4 tenths quicker than last lap.")
        self.assertEqual(lap_words(e, recent, rivals, True, True, 109.37, 109.0, variant="delta"),
                         "Lap 1:49.3, the same as last lap.")
        self.assertEqual(lap_words(e, recent, rivals, True, True, 109.75, 109.5, variant="gaps"),
                         "Lap 1:49.3, best lap. Gap ahead 2.4 seconds, gained 3 tenths.")
        self.assertEqual(lap_words(e, recent, rivals, True, True, 109.75, 109.0, variant="average"),
                         "Lap 1:49.3. Last five average 1:49.8.")
        # In turn over the line, one at a time.
        r, heard = Radio(), []
        log = [{"lap": n, "lap_time_s": 110.0 - n * 0.1, "clean": True, "pitted": False} for n in range(1, 5)]
        t = 100.0
        r.update(snap(t, [car(1, 0.1)]), state(t, rivals=rivals), log)
        for lap in range(5, 8):
            log.append({"lap": lap, "lap_time_s": 110.0 - lap * 0.1, "clean": True, "pitted": False})
            for _ in range(30):
                t += 1
                r.update(snap(t, [car(1, 0.1 + (t % 100) / 200)]), state(t, rivals=rivals), log)
                heard += said(r)
        self.assertEqual(heard, ["Lap 1:49.5, best lap.", "1 tenth quicker than last lap.",
                                 "Lap 1:49.4, best lap.", "Gap ahead 2.4 seconds, gained 3 tenths.",
                                 "Lap 1:49.3, best lap.", "Last five average 1:49.5."])
        # The rest of the call on its own.
        self.assertEqual(lap_detail(e, recent, rivals, True, True, 109.75, "delta"), "4 tenths quicker than last lap.")
        self.assertEqual(lap_detail(e, recent, rivals, True, True, 109.37, "delta"), "The same as last lap.")
        self.assertEqual(lap_detail(e, recent, rivals, True, True, 109.1, "delta"), "2 tenths slower than last lap.")
        self.assertEqual(lap_detail(e, recent, rivals, True, True, None, "delta"), "")
        self.assertEqual(lap_detail(e, recent, rivals, False, True, None, "gaps"), "")      # not a race
        self.assertEqual(lap_detail(e, recent[:2], rivals, True, True, None, "average"), "")

    def test_one_call_at_a_time(self):
        r = Radio()
        r.update(snap(100, [car(1, 0.1)]), state(100), [])
        for words, tag in (("Car #7 is out.", None), ("Track temperature down 6 degrees, now 24.", "temps"),
                           ("Tyre report. Tread: fronts 90 and 90, rears 90 and 90 percent.", "tyre_report")):
            r._hold(words, 100, 300, tag)
        when = []
        for t in range(101, 160):
            r.update(snap(t, [car(1, 0.1 + (t - 100) / 100)]), state(t), [])
            when += [(t, str(c)) for c in r.calls]
        self.assertEqual([w for _, w in when], ["Tyre report. Tread: fronts 90 and 90, rears 90 and 90 percent.",
                                                "Car #7 is out.", "Track temperature down 6 degrees, now 24."])
        gaps = [b[0] - a[0] for a, b in zip(when, when[1:])]
        self.assertTrue(all(g >= 7 for g in gaps), when)      # its length and 6 s more

    def test_quiet_in_a_pack(self):
        r = Radio()
        pack = lambda t: [car(1, 0.3), car(2, 0.3 + 60 / LENGTH), car(3, 0.3 - 50 / LENGTH)]   # noqa: E731
        r.update(snap(100, pack(100)), state(100), [])
        r._hold("Car #7 is out.", 100, 180, None)
        r._hold("Front left tread down to 79 percent.", 100, 300, "wear")
        heard = []
        for t in range(101, 220):
            r.update(snap(t, pack(t)), state(t), [])
            heard += [(t, str(c)) for c in r.calls]
            self.assertTrue(r.state["pack"] and r.state["busy"])
        # The tyre call goes after waiting 90 s; the retirement waits on (kept 180 s).
        self.assertEqual(heard, [(190, "Front left tread down to 79 percent.")])

    def test_on_a_long_straight(self):
        s = Straights()
        # A rounded rectangle: two 1,000 m straights and two 300 m bends (laps of 2,600 m roughly).
        pts = []
        for i in range(s.n):
            f = i / s.n
            d = f * 2600 * (1 + 0.0)
            if d < 1000:
                pts.append((d, 0.0))
            elif d < 1300:
                a = math.pi * (d - 1000) / 300
                pts.append((1000 + 95 * math.sin(a), 95 - 95 * math.cos(a)))
            elif d < 2300:
                pts.append((1000 - (d - 1300), 190.0))
            else:
                a = math.pi * (d - 2300) / 300
                pts.append((-95 * math.sin(a), 95 + 95 * math.cos(a)))
        for lap in range(2):
            for i in range(s.n):
                speed = 250.0 if (pts[i][1] in (0.0, 190.0)) else 120.0
                s.note(i / s.n + 0.001, pts[i][0], pts[i][1], speed, 2600.0)
        s.note(0.0005, 0.0, 0.0, 250.0, 2600.0)
        self.assertTrue(s.useful())
        self.assertEqual(len(s.runs), 2)
        self.assertGreater(s.room_s(0.05, 250.0), 6.0)        # near the start of one: room to talk
        self.assertIsNone(s.room_s(0.45, 120.0))              # in a bend
        self.assertLess(s.room_s(0.37, 250.0), 2.0)           # nearly at its end
        # Without positions (iRacing before its map is recorded): the fast parts.
        s2 = Straights()
        for lap in range(2):
            for i in range(s2.n):
                s2.note(i / s2.n + 0.001, 0.0, 0.0, 250.0 if pts[i][1] in (0.0, 190.0) else 120.0, 2600.0)
        s2.note(0.0005, 0.0, 0.0, 250.0, 2600.0)
        self.assertEqual(len(s2.runs), 2)

    def test_tyre_wear(self):
        # The tread from the race that asked for it (Le Mans Ultimate, Watkins Glen, a GT3): laps 1 to
        # 12, and 22. A slide on lap 6 took 10 from the rear left, another on lap 12 6.
        laps = {1: [98.81, 96.24, 95.59, 95.16], 2: [98.07, 95.59, 95.15, 94.74], 3: [97.39, 95.01, 94.67, 94.25],
                4: [96.77, 94.51, 94.26, 93.83], 5: [92.29, 92.65, 87.85, 91.15], 6: [88.8, 90.99, 78.06, 85.13],
                7: [87.97, 90.19, 77.55, 84.65], 8: [87.21, 89.56, 77.06, 84.18], 9: [86.6, 89.0, 76.61, 83.71],
                10: [85.71, 88.21, 76.09, 83.21], 11: [84.91, 87.53, 75.59, 82.7], 12: [82.68, 86.18, 69.83, 79.18],
                22: [72.47, 76.83, 64.25, 73.58]}
        r, heard = Radio(), {}
        for lap, tread in laps.items():
            r._wear(tread, lap * 100, lap)
            heard[lap] = [h[0] for h in r._held if h[3] == "wear"]
            r._held = []
            r._wear_said |= r._wear_pending                  # as when the call is said
        self.assertEqual({k: v for k, v in heard.items() if v}, {
            6: ["Rear left tread 78 percent, lost 10 that lap. Front left 89, front right 91, rear right 85."],
            12: ["Rear left tread 69 percent, lost 6 that lap. Rear right down to 79. Front left 83, front right 86."],
            22: ["Front left tread down to 72 percent. Front right down to 77. Rear left 64, rear right 74."]})
        # (69.83 under 70 is "69"; on lap 22 the rear left's 64 is no new step: the fronts are.)
        r._wear([100, 100, 100, 100], 0)                       # new tyres: the steps start again
        r._wear([79, 85, 84, 86], 0)
        self.assertEqual(r._held[-1][0], "Front left tread down to 79 percent. Front right 85, rear left 84, rear right 86.")

    def test_steady_uneven_wear_is_not_a_slide(self):
        r, tread, heard = Radio(), [100.0, 100.0, 100.0, 100.0], []
        for lap in range(1, 9):
            tread = [tread[0] - 3.2, tread[1] - 1.2, tread[2] - 1.4, tread[3] - 1.0]
            r._wear(tread, lap * 100, lap)
            heard += [h[0] for h in r._held if h[3] == "wear"]
            r._held = []
            r._wear_said |= r._wear_pending
        self.assertEqual(heard, ["Front left tread down to 78 percent. Front right 92, rear left 90, rear right 93."])

    def test_the_new_sets_window_call_stays_over_the_line(self):
        r = Radio()
        r._wear([60, 62, 58, 59], 0, 11, pitted=True, say=False)            # the in-lap, old tread
        r._hold("Tyres are in the window. Tread: fronts 99 and 99, rears 99 and 99 percent.", 100, 300, "tyres")
        r._wear([99, 99, 99, 99], 150, 12, pitted=True, say=False)          # the out-lap: new tread
        self.assertEqual([h[3] for h in r._held], ["tyres"])

    def test_fronts_only_do_not_start_the_rears_again(self):
        r = Radio()
        r._wear([70, 72, 58, 61], 0, 20)
        r._wear_said |= r._wear_pending
        r._held = []
        r._wear([99, 99, 56.5, 60.5], 0, 23)
        self.assertEqual([h for h in r._held if h[3] == "wear"], [])
        r._wear([98.5, 98.6, 55.8, 59.6], 0, 24)              # the rear right under 60: its own step
        self.assertEqual([h[0] for h in r._held if h[3] == "wear"],
                         ["Rear right tread down to 59 percent. Front left 98, front right 99, rear left 56."])
        r._held, r._wear_said = [], r._wear_said | r._wear_pending
        r._wear([79.5, 98.2, 55.2, 59.1], 0, 25)              # the new front left: from 80 again
        self.assertEqual(r._held[-1][0], "Front left tread down to 79 percent. Front right 98, rear left 55, rear right 59.")

    def test_each_tyre_gets_its_own_steps(self):
        # The worst tyre long past 70: another going under 80, then 70, is still said.
        r, heard = Radio(), []
        for lap, tread in enumerate([[85, 86, 65, 84], [81, 85, 64, 83], [79.5, 84.6, 63.5, 82.5],
                                     [74, 84, 63, 82], [69.9, 83.7, 62.6, 81.8]], start=1):
            r._wear(tread, lap * 100, lap)
            heard += [h[0] for h in r._held if h[3] == "wear"]
            r._held, r._wear_said = [], r._wear_said | r._wear_pending
        self.assertEqual(heard, [
            "Rear left tread down to 65 percent. Front left 85, front right 86, rear right 84.",
            "Front left tread down to 79 percent. Front right 85, rear left 64, rear right 82.",
            "Front left tread down to 69 percent. Front right 84, rear left 63, rear right 82."])

    def test_a_tyre_call_made_again_still_goes_in_a_pack(self):
        # 75 s laps in a pack all the while: the wear call goes once it has waited 90 s, though it
        # is made again (fresh figures) at each line.
        r, heard, log, t = Radio(), [], [], 100.0
        pack = lambda f: [car(1, f), car(2, f + 60 / LENGTH), car(3, f - 50 / LENGTH)]   # noqa: E731
        r.update(snap(t, pack(0.1)), state(t), log)
        for lap in range(1, 5):
            log.append({"lap": lap, "lap_time_s": 75.0, "clean": True, "pitted": False,
                        "tread_pct": [79 - lap, 85, 86, 87]})
            for _ in range(75):
                t += 1
                st = state(t)
                st["tyres"]["tread_pct"] = log[-1]["tread_pct"]       # the tread as the car has it now
                r.update(snap(t, pack((t % 75) / 75)), st, log)
                heard += [(t, str(c)) for c in r.calls if c.tag == "wear"]
        self.assertEqual(len(heard), 1, heard)
        self.assertLessEqual(heard[0][0], 176 + 91)

    def test_a_wear_call_dropped_unsaid_is_made_again(self):
        r = Radio()
        r._wear([75, 82, 69.5, 79], 0, 10)
        self.assertEqual(r._held[-1][0], "Rear left tread down to 69 percent. Front left down to 75. Rear right down to 79. Front right 82.")
        r._held = []                                           # dropped: a long yellow, a close fight
        r._wear([74, 81, 68.6, 78], 400, 11)
        self.assertEqual(r._held[-1][0], "Rear left tread down to 69 percent. Front left down to 74. Rear right down to 78. Front right 81.")

    def test_no_loss_call_across_a_stop(self):
        r = Radio()
        r._wear([95, 97, 97.5, 98], 0, 10)
        r._wear([93.5, 96.4, 97.0, 97.6], 0, 11)
        r._wear([92, 95.8, 96.5, 97.2], 0, 12, pitted=True, say=False)     # the in-lap
        r._wear([90.5, 95.2, 96, 96.8], 0, 13, pitted=True, say=False)     # the out-lap
        r._wear([89, 94.6, 95.5, 96.4], 0, 14)
        self.assertEqual([h for h in r._held if h[3] == "wear"], [])

    def test_the_report_moves_past_an_in_lap(self):
        r, log, heard = Radio(), [], []
        r.update(snap(100, [car(1, 0.1)], temps=[88] * 4, optimal=[85] * 4), state(100), log)
        t = 101
        for lap, pitted in ((11, False), (12, True), (13, True), (14, False)):
            log.append({"lap": lap, "lap_time_s": 110.0, "clean": not pitted, "pitted": pitted})
            for _ in range(40):
                r.update(snap(t, [car(1, (t % 100) / 100)], temps=[88] * 4, optimal=[85] * 4), state(t), log)
                heard += said(r)
                t += 1
        self.assertEqual(len([h for h in heard if h.startswith("Tyre report.")]), 1, heard)

    def test_old_tyre_calls_go_at_the_pit_exit(self):
        r = Radio()
        r.update(snap(100, [car(1, 0.1)]), state(100), [])
        r._hold("Tyre report. Tread: fronts 52 and 50, rears 58 and 55 percent.", 100, 300, "tyre_report")
        r._hold("Rear left tread down to 58 percent.", 100, 300, "wear")
        r._busy_until = 1e9                                    # a close fight up to the stop
        r.update(snap(101, [car(1, 0.98, in_pit=True)]), state(101), [])
        r._busy_until = -1
        heard = []
        for t in range(160, 200):
            r.update(snap(t, [car(1, 0.02 + (t - 160) / 200)]), state(t), [])
            heard += said(r)
        self.assertEqual(heard, [])

    def test_the_rest_of_the_lap_call_needs_a_straight_or_a_clear_road(self):
        # The rounded rectangle of test_on_a_long_straight: the line at 0.45 of the lap, in a bend.
        s = Straights()
        pts = []
        for i in range(s.n):
            d = i / s.n * 2600
            if d < 1000:
                pts.append((d, 0.0))
            elif d < 1300:
                a = math.pi * (d - 1000) / 300
                pts.append((1000 + 95 * math.sin(a), 95 - 95 * math.cos(a)))
            elif d < 2300:
                pts.append((1000 - (d - 1300), 190.0))
            else:
                a = math.pi * (d - 2300) / 300
                pts.append((-95 * math.sin(a), 95 + 95 * math.cos(a)))
        for lap in range(2):
            for i in range(s.n):
                s.note(i / s.n + 0.001, pts[i][0], pts[i][1], 250.0 if pts[i][1] in (0.0, 190.0) else 120.0, 2600.0)
        s.note(0.0005, 0.0, 0.0, 250.0, 2600.0)
        self.assertIsNone(s.room_s(0.45, 120.0))
        log = [{"lap": n, "lap_time_s": 110.0, "clean": True, "pitted": False} for n in range(1, 5)]
        for behind_s, first_at in ((None, "bend"), (2.0, "straight")):
            r = Radio()
            r._straights = s
            pos = lambda t: 0.45 + (t - 100) * 0.003                                 # noqa: E731
            cars = lambda t: [car(1, pos(t), speed=120.0)] + (                        # noqa: E731
                [] if behind_s is None else [car(2, pos(t) - behind_s * 120 / 3.6 / LENGTH, speed=120.0)])
            r.update(snap(100, cars(100)), state(100), list(log))
            full = log + [{"lap": 5, "lap_time_s": 109.34, "clean": True, "pitted": False}]
            heard = []
            for t in range(101, 150):
                r.update(snap(t, cars(t)), state(t), full)
                heard += [(t, w) for w in said(r)]
            self.assertEqual([w for _, w in heard], ["Lap 1:49.3, best lap.", "7 tenths quicker than last lap."])
            at = s.room_s(pos(heard[1][0]), 120.0)
            self.assertEqual("straight" if at is not None else "bend", first_at, (behind_s, heard))

    def test_short_straights_still_give_a_moment(self):
        # An oval: two 460 m straights at 290 km/h (under 6 s each) and two half circles.
        straight_m, length = 460.0, 2550.0
        radius = (length - 2 * straight_m) / (2 * math.pi)
        arc = math.pi * radius

        def at(d):
            d %= length
            if d < straight_m:
                return d, 0.0, True
            d -= straight_m
            if d < arc:
                a = d / radius
                return straight_m + radius * math.sin(a), radius - radius * math.cos(a), False
            d -= arc
            if d < straight_m:
                return straight_m - d, 2 * radius, True
            a = (d - straight_m) / radius
            return -radius * math.sin(a), radius + radius * math.cos(a), False

        s = Straights()
        for lap in range(3):
            for i in range(s.n):
                x, y, flat = at((i + 0.5) / s.n * length)
                s.note((i + 0.5) / s.n, x, y, 290.0 if flat else 200.0, length)
        s.note(0.001, 0.0, 0.0, 290.0, length)
        self.assertTrue(s.useful())
        self.assertLess(s.longest_s, 6.0)
        r = Radio()
        r._straights = s
        r.update(snap(100, [car(1, 0.01)]), state(100), [])
        r._hold("Rear left tread down to 65 percent. Front left 82, front right 85, rear right 78.", 100, 300, "wear")
        r.update(snap(101, [car(1, 0.02, speed=290.0)]), state(101), [])
        self.assertEqual(said(r), ["Rear left tread down to 65 percent. Front left 82, front right 85, rear right 78."])

    def test_cold_tyres_that_stay_cold_get_the_report(self):
        r, heard, log = Radio(), [], []
        r.update(snap(100, [car(1, 0.9, in_pit=True)], temps=[35] * 4, optimal=[85] * 4), state(100), log)
        t = 101
        for lap in range(1, 4):
            for _ in range(20):
                r.update(snap(t, [car(1, (t % 100) / 100, laps=lap - 1)], temps=[45, 47, 40, 41], optimal=[85] * 4),
                         state(t), log)
                heard += said(r)
                t += 1
            log.append({"lap": lap, "lap_time_s": 110.0, "clean": True, "pitted": False})
        self.assertEqual(heard[0], "Tyres are cold. Rear left 40 degrees. Take care.")
        report = [h for h in heard if h.startswith("Tyre report.")]
        self.assertEqual(report, ["Tyre report. Tread: fronts 90 and 90, rears 90 and 90 percent. Temperatures: "
                                  "fronts 45 and 47, rears 40 and 41. Front left cold, 45. Front right cold, 47. "
                                  "Rear left cold, 40. Rear right cold, 41."])


class CrewChiefTyreTempTests(unittest.TestCase):
    """Tyre temperatures judged as CrewChief judges them: each tyre's peak over the lap against the
    class's lines (GT3, GTE, LMP2 and Hypercar: cold under 55, hot from 95, very hot from 140), never
    the game's optimal. REAL: Le Mans Ultimate's own Tyres screen at Interlagos, 22 December 2026,
    LMGT3 at race pace (all four green), with the game's optimal 92."""
    REAL, OPT = [84.3, 88.9, 72.7, 75.6], [92.0] * 4

    def drive(self, laps, cls="LMGT3", optimal=None, pit_lap=None):
        """Laps of 30 updates a second apart, each lap's tyres from `laps` (a list of temperatures, or
        a function of the update's place in the lap), the line logged; `pit_lap` ends in the pit
        lane. All that was said, by lap ended."""
        r, log, heard, t = Radio(), [], {}, 100
        for n, temps in enumerate(laps, start=1):
            for k in range(30):
                tp = temps(k) if callable(temps) else temps
                in_pit = n == pit_lap and k >= 25
                r.update(snap(t, [car(1, k / 30, cls=cls, laps=n - 1, in_pit=in_pit)], temps=tp, optimal=optimal),
                         state(t), log)
                heard.setdefault(n - 1, []).extend(said(r))
                t += 1
            log.append({"lap": n, "lap_time_s": 110.0, "clean": True, "pitted": n == pit_lap})
        r.update(snap(t, [car(1, 0.0, cls=cls, laps=len(laps), in_pit=pit_lap == len(laps))], temps=tp,
                      optimal=optimal), state(t), log)
        heard.setdefault(len(laps), []).extend(said(r))
        for k in range(1, 30):              # time for a call made at the last line to be said
            t += 1
            r.update(snap(t, [car(1, k / 30, cls=cls, laps=len(laps))], temps=tp, optimal=optimal), state(t), log)
            heard[len(laps)].extend(said(r))
        return r, heard

    def test_the_real_figures_are_all_in_the_window_with_no_warning(self):
        for cls in ("LMGT3", "GT3", "GTE", "LMP2", "Hypercar", "GTP", "LMP3", "Unknown"):
            self.assertEqual(tyre_state(self.REAL, cls, "dry"), ["ok"] * 4, cls)
        self.assertEqual(tyre_report_words([80, 80, 80, 80], self.REAL, "LMGT3", "dry"),
                         "Tyre report. Tread: fronts 80 and 80, rears 80 and 80 percent. Temperatures: fronts 84 "
                         "and 89, rears 73 and 76. All in the window.")
        r, heard = self.drive([self.REAL] * 14, optimal=self.OPT)
        words = [w for lap in heard.values() for w in lap]
        self.assertFalse([w for w in words if "cold" in w or "hot" in w or w.startswith("Tyre temperatures")], words)
        self.assertEqual([w for w in words if w.startswith("Tyre report.")],
                         ["Tyre report. Tread: fronts 90 and 90, rears 90 and 90 percent. Temperatures: fronts 84 "
                          "and 89, rears 73 and 76. All in the window."])     # the twelfth lap's report
        self.assertTrue(r.report("tyres").endswith("All in the window."), r.report("tyres"))
        tyres = r.state["tyres"]                                         # the screens: no "cold"
        self.assertEqual((tyres["temps_c"], tyres["states"]), (self.REAL, ["ok"] * 4))
        self.assertEqual((tyres["window_c"], tyres["cooking_c"], tyres["limits_from"]),
                         ([[55.0, 95.0]] * 4, 140.0, "class"))

    def test_the_class_lines_never_the_optimal(self):
        for cls in ("LMGT3", "GT3", "GTE", "LMP2", "Hypercar", "GTP"):
            for cat in ("dry", "inter", "wet"):
                self.assertEqual(temp_limits(cls, cat), (55.0, 95.0, 140.0), (cls, cat))
        self.assertEqual(tyre_state([50, 54.9, 55, 94.9], "LMGT3", "dry"), ["cold", "cold", "ok", "ok"])
        self.assertEqual(tyre_state([95, 100, 139.9, 140], "LMGT3", "dry"), ["hot", "hot", "hot", "cooking"])
        # Another class: the same lines on dry tyres, the compound's on wets and inters.
        self.assertEqual(temp_limits("LMP3", "dry"), (55.0, 95.0, 140.0))
        self.assertEqual(temp_limits(None, "wet"), (40.0, 80.0, 105.0))
        self.assertEqual(temp_limits("GT4", "inter"), (60.0, 95.0, 110.0))
        # The game's optimal far off (120): still judged on the class's lines.
        r, heard = self.drive([self.REAL] * 4, optimal=[120.0] * 4)
        self.assertEqual(r.state["tyres"]["states"], ["ok"] * 4)
        self.assertFalse([w for lap in heard.values() for w in lap if "cold" in w])

    def test_judged_on_the_laps_peak_the_figure_said_is_now(self):
        r = Radio()
        for t, (temps, laps) in enumerate([([90, 90, 90, 90], 5), ([100, 90, 90, 90], 5), ([86, 90, 90, 90], 5)]):
            r.update(snap(100 + t, [car(1, 0.1 + t * 0.01, laps=laps)], temps=temps), state(100 + t), [])
        self.assertEqual(r.state["tyres"]["states"], ["hot", "ok", "ok", "ok"])      # the peak, 100
        self.assertEqual(r.state["tyres"]["temps_c"], [86, 90, 90, 90])             # the figure now
        self.assertEqual(r.state["tyres"]["peak_c"], [100, 90, 90, 90])
        self.assertTrue(r.report("tyres").endswith("Front left hot, 86."), r.report("tyres"))
        # A new lap: the peak starts again, the lap before's still counting over the first half of
        # the lap (a report just after the line judges a whole lap), then no more.
        r.update(snap(104, [car(1, 0.02, laps=6)], temps=[86, 90, 90, 90]), state(104), [])
        self.assertEqual(r.state["tyres"]["states"], ["hot", "ok", "ok", "ok"])
        r.update(snap(105, [car(1, 0.5, laps=6)], temps=[86, 90, 90, 90]), state(105), [])
        self.assertEqual((r.state["tyres"]["states"], r.state["tyres"]["peak_c"]), (["ok"] * 4, [86, 90, 90, 90]))

    def test_a_report_at_the_line_judges_the_whole_lap(self):
        """The rears 58 over the lap (in the window) but 52 as the car crosses the line after the main
        straight: the twelfth lap's report and the screens judge the whole lap, so no "cold"."""
        cool = lambda k: [80, 80, 58, 58] if 5 <= k < 25 else [80, 80, 52, 52]     # noqa: E731
        r, heard = self.drive([[80, 80, 58, 58]] + [cool] * 12)      # (the report: lap 12's line)
        words = [w for lap in heard.values() for w in lap]
        self.assertFalse([w for w in words if "cold" in w or w.startswith("Tyre temperatures")], words)
        reports = [w for w in words if w.startswith("Tyre report.")]
        self.assertEqual(len(reports), 1, words)
        self.assertTrue(reports[0].endswith("All in the window."), reports)

    def test_the_lap_before_is_not_carried_out_of_the_pits(self):
        """Hot tyres on the in-lap, new ones fitted: out of the pit lane the old set's peak is gone."""
        r = Radio()
        for t, (temps, laps, frac, pit) in enumerate([([100, 90, 90, 90], 4, 0.6, False),
                                                      ([100, 90, 90, 90], 5, 0.05, False),
                                                      ([70, 70, 70, 70], 5, 0.1, True),
                                                      ([70, 70, 70, 70], 5, 0.3, False)]):
            r.update(snap(100 + t, [car(1, frac, laps=laps, in_pit=pit)], temps=temps), state(100 + t), [])
        self.assertEqual((r.state["tyres"]["states"], r.state["tyres"]["peak_c"]), (["ok"] * 4, [70] * 4))

    def test_hot_from_the_third_lap_once_and_again_only_when_it_changes(self):
        hot = [90, 100, 90, 90]
        r, heard = self.drive([hot, hot, hot, hot, self.REAL, hot])
        warn = {lap: [w for w in said if w.startswith("Tyre temperatures")] for lap, said in heard.items()}
        self.assertEqual(warn[1] + warn[2], [])           # not before a lap begun with two laps done
        self.assertEqual(warn[3], ["Tyre temperatures. Front right hot, 100."])
        self.assertEqual(warn[4] + warn[5], [])           # the same again: not said; then all in the window
        self.assertEqual(warn[6], ["Tyre temperatures. Front right hot, 100."])     # out of it again: said
        words = [w for lap in heard.values() for w in lap]
        self.assertFalse([w for w in words if "cold" in w], words)

    def test_very_hot_and_the_figure_now(self):
        cooking = lambda k: [90, 145, 90, 90] if k < 10 else [90, 120, 90, 90]     # noqa: E731
        r, heard = self.drive([[90] * 4, [90] * 4, cooking])
        self.assertIn("Tyre temperatures. Front right very hot, 120.", heard[3])

    def test_no_warning_in_the_pit_lane(self):
        hot = [90, 100, 90, 90]
        r, heard = self.drive([[90] * 4, [90] * 4, hot], pit_lap=3)
        self.assertFalse([w for lap in heard.values() for w in lap if w.startswith("Tyre temperatures")], heard)

    def test_the_out_lap_cold_call_only_out_of_the_pit_lane_and_under_55(self):
        r, heard = Radio(), []
        for t in range(100, 110):                 # in the pit lane on cold new tyres: nothing
            r.update(snap(t, [car(1, 0.9, in_pit=True)], temps=[40] * 4, optimal=self.OPT), state(t), [])
            heard += said(r)
        self.assertEqual(heard, [])
        r.update(snap(110, [car(1, 0.95)], temps=[84.3, 88.9, 55.0, 75.6], optimal=self.OPT), state(110), [])
        self.assertEqual(said(r), [])             # 55 is not under 55: not cold
        # Out with no temperatures yet, then back in the pit lane on cold readings: still nothing
        # there; said once out of it.
        r, heard = Radio(), []
        r.update(snap(100, [car(1, 0.9, in_pit=True)]), state(100), [])
        r.update(snap(101, [car(1, 0.95)]), state(101), [])
        for t in range(102, 110):
            r.update(snap(t, [car(1, 0.96, in_pit=True)], temps=[40] * 4), state(t), [])
            heard += said(r)
        self.assertEqual(heard, [])
        r.update(snap(110, [car(1, 0.97)], temps=[45] * 4), state(110), [])
        self.assertEqual(said(r), ["Tyres are cold. Front left 45 degrees. Take care."])
        r = Radio()
        r.update(snap(100, [car(1, 0.9, in_pit=True)], temps=[40] * 4), state(100), [])
        r.update(snap(101, [car(1, 0.95)], temps=[84.3, 88.9, 50.0, 75.6]), state(101), [])
        self.assertEqual(said(r), ["Tyres are cold. Rear left 50 degrees. Take care."])
        heard = []
        for t in range(102, 130):                 # still cold: once a stint at most
            r.update(snap(t, [car(1, 0.95 + (t - 101) * 0.001)], temps=[84.3, 88.9, 50.0, 75.6]), state(t), [])
            heard += said(r)
        self.assertFalse([w for w in heard if "cold" in w], heard)


class OvertakeFeedbackTests(unittest.TestCase):
    def follow_and_pass(self, r, t, place_from, place_to, laps=5, others=()):
        """Follow car 2 for 20 s, then pass it; returns (t, what was said)."""
        heard, offset = [], 25.0 / LENGTH
        for _ in range(200):
            r.update(snap(t, [car(1, 0.5, place=place_from, laps=laps), car(2, 0.5 + offset, place=place_from - 1),
                              *others]), state(t, place=place_from), [])
            heard += said(r)
            t += 0.1
        for k in range(60):
            gap = offset - k / LENGTH
            place = place_from if gap > -12 / LENGTH else place_to
            r.update(snap(t, [car(1, 0.5, place=place, laps=laps), car(2, 0.5 + gap, place=place + 1), *others]),
                     state(t, place=place), [])
            heard += said(r)
            t += 0.1
        for _ in range(80):
            r.update(snap(t, [car(1, 0.5, place=place_to, laps=laps), car(2, 0.5 - 60 / LENGTH), *others]),
                     state(t, place=place_to), [])
            heard += said(r)
            t += 0.1
        return t, heard

    def test_not_on_the_opening_laps(self):
        self.assertEqual(self.follow_and_pass(Radio(), 100.0, 4, 3, laps=1)[1], [])
        self.assertEqual(self.follow_and_pass(Radio(), 100.0, 4, 3, laps=2)[1], ["Clear. Nice move, that's P3."])

    def test_the_same_place_once(self):
        r = Radio()
        t, first = self.follow_and_pass(r, 100.0, 4, 3)
        t, again = self.follow_and_pass(r, t + 60, 4, 3)        # lost it, and took it back
        self.assertEqual((first, again), (["Clear. Nice move, that's P3."], ["Clear."]))

    def test_nothing_with_another_car_near(self):
        other = car(5, 0.5 - 30 / LENGTH, place=9)            # one more right behind, all the while
        self.assertEqual(self.follow_and_pass(Radio(), 100.0, 4, 3, others=(other,))[1], [])


class GameTests(unittest.TestCase):
    def test_lmu_tyre_temps(self):
        W = lambda surf, carc, opt, inner=-273.15: SimpleNamespace(  # noqa: E731
            mTemperature=[surf + 273.15] * 3, mTireCarcassTemperature=carc + 273.15,
            mTireInnerLayerTemperature=[inner + 273.15] * 3, mOptimalTemp=opt)
        got = lmu_source.tyre_temps([W(80, 70, 358.15), W(82, 71, 358.15), W(78, 69, 358.15), W(79, 70, 358.15)])
        self.assertEqual(got["tyre_temps_c"], [80.0, 82.0, 78.0, 79.0])     # no inner layer: the surface
        self.assertEqual(got["tyre_temps_from"], "surface")
        self.assertEqual(got["tyre_optimal_c"], [85.0] * 4)                 # kept, as data
        none = lmu_source.tyre_temps([W(-273.15, -273.15, 0)] * 4)
        self.assertEqual((none["tyre_temps_c"], none["tyre_optimal_c"]), (None, None))

    def test_lmu_inner_layer_with_the_carcass_else_the_surface(self):
        """As CrewChief reads Le Mans Ultimate: at each of a tyre's three points the inner layer
        averaged with the carcass, else (either not given) that point's surface; the three averaged.
        As read live at Interlagos (22 December 2026, LMGT3, race pace): the surface far under what the
        game's Tyres screen shows, the inner layer and carcass close to it."""
        def wheel(surf, carc, inner, opt=365.15):
            return SimpleNamespace(mTemperature=[k + 273.15 for k in surf], mTireCarcassTemperature=carc + 273.15,
                                   mTireInnerLayerTemperature=[k + 273.15 for k in inner], mOptimalTemp=opt)
        surf = [[68, 70, 72], [66, 68, 70], [50, 52, 54], [52, 54, 56]]
        inner = [[76, 78, 80], [74, 76, 78], [70, 72, 74], [72, 74, 76]]
        got = lmu_source.tyre_temps([wheel(s, c, i) for s, c, i in zip(surf, [80, 78, 74, 76], inner)])
        # FL: (76+80)/2, (78+80)/2, (80+80)/2 -> 78, 79, 80 -> 79.
        self.assertEqual((got["tyre_temps_c"], got["tyre_temps_from"]), ([79.0, 77.0, 73.0, 75.0], "inner_carcass"))
        self.assertEqual(got["tyre_inner_c"], [78.0, 76.0, 72.0, 74.0])          # each layer kept, as data
        self.assertEqual(got["tyre_carcass_c"], [80.0, 78.0, 74.0, 76.0])
        self.assertEqual(got["tyre_surface_c"], [70.0, 68.0, 52.0, 54.0])
        self.assertEqual(got["tyre_optimal_c"], [92.0] * 4)
        # One point's inner layer not given (0): that point is the surface, the others inner + carcass.
        part = [[76 + 273.15, 78 + 273.15, 0.0]] + [[k + 273.15 for k in i] for i in inner[1:]]
        got = lmu_source.tyre_temps([SimpleNamespace(mTemperature=[k + 273.15 for k in s], mTireCarcassTemperature=c + 273.15,
                                                     mTireInnerLayerTemperature=p, mOptimalTemp=365.15)
                                     for s, c, p in zip(surf, [80, 78, 74, 76], part)])
        # FL: 78, 79 and the surface 72 -> 76.3.
        self.assertEqual((got["tyre_temps_c"], got["tyre_temps_from"]), ([76.3, 77.0, 73.0, 75.0], "mixed"))
        # NaN and infinite points are not given either.
        odd = [[float("nan"), float("inf"), 350.15]] + [[k + 273.15 for k in i] for i in inner[1:]]
        got = lmu_source.tyre_temps([SimpleNamespace(mTemperature=[k + 273.15 for k in s], mTireCarcassTemperature=c + 273.15,
                                                     mTireInnerLayerTemperature=p, mOptimalTemp=365.15)
                                     for s, c, p in zip(surf, [80, 78, 74, 76], odd)])
        self.assertEqual(got["tyre_temps_c"][0], round((68 + 70 + (77 + 80) / 2) / 3, 1))
        # No carcass: the surface for every point.
        got = lmu_source.tyre_temps([wheel(s, -273.15, i) for s, i in zip(surf, inner)])
        self.assertEqual((got["tyre_temps_c"], got["tyre_temps_from"]), ([70.0, 68.0, 52.0, 54.0], "surface"))
        # A build without the inner layer at all: the surface.
        old = [SimpleNamespace(mTemperature=[343.15] * 3, mTireCarcassTemperature=350.15, mOptimalTemp=365.15)] * 4
        got = lmu_source.tyre_temps(old)
        self.assertEqual((got["tyre_temps_c"], got["tyre_temps_from"]), ([70.0] * 4, "surface"))

    def test_lmu_shared_memory_to_the_radio(self):
        """The whole way, through the game's own wheel layout (lmu_source._Wheel): the Interlagos
        tyres (surface 50 to 70, inner layer 73 to 77, carcass 76, optimal 92) are in the window, with
        no cold call out of the pits and none on the screens, and the figure is inner + carcass."""
        wheels = (lmu_source._Wheel * 4)()
        for w, s, i in zip(wheels, [69, 68, 52, 54], [77, 76, 73, 74]):
            w.mTemperature[:] = [s + 273.15] * 3
            w.mTireCarcassTemperature = 76 + 273.15
            w.mTireInnerLayerTemperature[:] = [i + 273.15] * 3
            w.mOptimalTemp = 92 + 273.15
        got = lmu_source.tyre_temps(wheels)
        self.assertEqual((got["tyre_temps_c"], got["tyre_temps_from"]), ([76.5, 76.0, 74.5, 75.0], "inner_carcass"))
        r, heard = Radio(), []
        r.update(snap(100, [car(1, 0.9, cls="LMGT3", in_pit=True)], temps=[40] * 4, optimal=got["tyre_optimal_c"]),
                 state(100), [])
        fields = {k: v for k, v in got.items() if k not in ("tyre_temps_c", "tyre_optimal_c")}
        for i in range(4):
            r.update(snap(101 + i * 30, [car(1, 0.95 + i * 0.01, cls="LMGT3")], temps=got["tyre_temps_c"],
                          optimal=got["tyre_optimal_c"], **fields), state(101 + i * 30), [])
            heard += said(r)
        self.assertFalse([h for h in heard if "cold" in h.lower()], heard)
        self.assertEqual((r.state["tyres"]["states"], r.state["tyres"]["from"]), (["ok"] * 4, "inner_carcass"))
        self.assertTrue(r.report("tyres").endswith("All in the window."), r.report("tyres"))

    def test_iracing(self):
        class V:
            def get(self, name):
                return {"LF": 80, "RF": 82, "LR": 70, "RR": 72}[name[:2]]
        self.assertEqual(iracing_source.tyre_temps(V()), [80.0, 82.0, 70.0, 72.0])
        fields = iracing_source._tyre_temp_fields([80.0, 82.0, 70.0, 72.0])     # read as they are
        self.assertEqual((fields["tyre_temps_c"], fields["tyre_temps_from"]), ([80.0, 82.0, 70.0, 72.0], "carcass"))
        # The same class lines as Le Mans Ultimate's (iRacing's names: GT3, GTE, LMP2, GTP).
        for cls in ("GT3", "GTE", "LMP2", "GTP"):
            self.assertEqual(tyre_state(fields["tyre_temps_c"], cls, "dry"), ["ok"] * 4)
            self.assertEqual(tyre_state([50.0, 82.0, 100.0, 72.0], cls, "dry"), ["cold", "ok", "hot", "ok"])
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
