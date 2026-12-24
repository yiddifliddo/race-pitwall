"""Catch or defend at the end (race_engineer/endgap.py, its use in the Engineer and the radio): once a
race, with about 3 laps to go (a timed race only once the app is sure), Bernie projects the gap to the
class car ahead and behind from the closing rate over the last few clean laps and says one short line:
"Car #7 ahead, 2.1 seconds. Closing 0.6 a lap. You'll be on him on the last lap.", "Car #23 behind,
1.5. He's 0.3 a lap quicker. You'll keep it.", "Car #7 ahead, 6 seconds. Not catchable." Only for a
car under 30 s; nothing when neither is; never for a car in the pit lane or about to pit.

No game, no server, no sound: made-up updates."""
from __future__ import annotations

import copy
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from race_engineer import endgap  # noqa: E402
from race_engineer.endgap import EndGap, gap_words, side_words, when_words  # noqa: E402
from race_engineer.model import CarSnap, Snapshot  # noqa: E402
from race_engineer.radio import Radio  # noqa: E402

STEPS = 10                     # updates a lap
LAP_S = 100.0


def side(number, gap, cid=None, in_pit=lambda n: False, stop_due=lambda n: False):
    """One side: `gap(n)` the gap at the line after n laps done."""
    return {"id": cid if cid is not None else int(number), "number": number, "gap": gap,
            "in_pit": in_pit, "stop_due": stop_due}


def run(ahead=None, behind=None, race_laps=12, laps_left=None, clean=lambda n: True, yellow=lambda n: False,
        player_stop=lambda n: False, ok=None, quiet=lambda n: False, eg=None):
    """A race of `race_laps` laps, STEPS updates a lap. `laps_left(done)`: the laps to go as the app is
    sure of them (default: the laps of a lap race). Returns ([(laps done, frac, result)] as each result
    first came, the EndGap)."""
    eg = eg or EndGap()
    out, seen, t = [], set(), 0.0
    for done in range(race_laps):
        for k in range(STEPS):
            frac = k / STEPS
            sides = {}
            for name, spec in (("ahead", ahead), ("behind", behind)):
                if spec is None:
                    sides[name] = None
                    continue
                g = spec["gap"](done)
                prev = spec["gap"](done - 1) if done >= 2 else None
                closing = None if prev is None or g is None else round(prev - g, 2)
                sides[name] = {"id": spec["id"], "number": spec["number"], "gap_s": g, "laps_apart": 0,
                               "closing_s_per_lap": closing, "in_pit": spec["in_pit"](done),
                               "stop_due": spec["stop_due"](done), "their_lap": done}
            left = laps_left(done) if laps_left else race_laps - done
            res = eg.update(t, sides=sides, crossed=k == 0 and done > 0, lap=done, lap_clean=clean(done),
                            yellow=yellow(done) and k == STEPS // 2, laps_left=left, frac=frac, race=True,
                            quiet=quiet(done), player_stop=player_stop(done), rival_lap_ok=ok)
            if res and res["id"] not in seen:
                seen.add(res["id"])
                out.append((done, frac, copy.deepcopy(res)))
            t += LAP_S / STEPS
    return out, eg


def steady(at_end, rate, end_lap=9):
    """A gap of `at_end` after `end_lap` laps, closing `rate` a lap (+: shrinking) all race."""
    return lambda n: round(at_end + rate * (end_lap - n), 2)


class WordsTests(unittest.TestCase):
    def test_the_three_calls(self):
        self.assertEqual(side_words("ahead", "7", 2.1, 0.6, 0.0, 3),
                         "Car #7 ahead, 2.1 seconds. Closing 0.6 a lap. You'll be on him on the last lap.")
        self.assertEqual(side_words("behind", "23", 1.5, 0.3, 0.0, 3),
                         "Car #23 behind, 1.5. He's 0.3 a lap quicker. You'll keep it.")
        self.assertEqual(side_words("ahead", "7", 6.0, -0.1, 0.0, 3), "Car #7 ahead, 6 seconds. Not catchable.")

    def test_the_other_words(self):
        self.assertEqual(side_words("ahead", "7", 4.0, 0.6, 0.0, 3),
                         "Car #7 ahead, 4 seconds. Closing 0.6 a lap. Not catchable.")
        self.assertEqual(side_words("ahead", "7", 1.2, 0.6, 0.0, 3),
                         "Car #7 ahead, 1.2 seconds. Closing 0.6 a lap. You'll be on him next lap.")
        self.assertEqual(side_words("behind", "23", 1.5, 0.6, 0.0, 3),
                         "Car #23 behind, 1.5. He's 0.6 a lap quicker. He'll be on you next lap.")
        self.assertEqual(side_words("behind", "23", 3.0, -0.3, 0.0, 3),
                         "Car #23 behind, 3. You're 0.3 a lap quicker. You'll keep it.")
        self.assertEqual(side_words("behind", "23", 3.0, 0.02, 0.0, 3), "Car #23 behind, 3. You'll keep it.")
        self.assertEqual([gap_words(x) for x in (0.96, 1.0, 2.14, 9.96, 12.4, 29.6)],
                         ["1", "1", "2.1", "10", "12", "30"])
        self.assertEqual(side_words("ahead", "7", 1.0, 0.0, 0.0, 3), "Car #7 ahead, 1 second. Not catchable.")
        self.assertEqual([when_words(x, 0.0, 3) for x in (0.5, 1.5, 2.5)], ["this lap", "next lap", "on the last lap"])
        self.assertEqual(when_words(1.5, 0.0, 2), "on the last lap")

    def test_within_half_a_second_already(self):
        # On him now, the gap steady: never "Not catchable." for a car half a second up the road.
        self.assertEqual(side_words("ahead", "7", 0.4, 0.0, 0.0, 3), "Car #7 ahead, 0.4 seconds. You're on him.")
        self.assertEqual(endgap.outcome("ahead", 0.4, 0.0, 0.0, 3), "catch")
        self.assertEqual(side_words("ahead", "7", 0.3, 0.3, 0.0, 3),
                         "Car #7 ahead, 0.3 seconds. Closing 0.3 a lap. You're on him.")
        self.assertEqual(side_words("behind", "23", 0.4, 0.04, 0.0, 3), "Car #23 behind, 0.4. He's on you.")
        self.assertEqual(endgap.outcome("behind", 0.4, 0.04, 0.0, 3), "lose")
        # Pulling apart by a tenth a lap or more: the projection says.
        self.assertEqual(side_words("ahead", "7", 0.3, -0.2, 0.0, 3), "Car #7 ahead, 0.3 seconds. Not catchable.")
        self.assertEqual(side_words("behind", "23", 0.3, -0.3, 0.0, 3),
                         "Car #23 behind, 0.3. You're 0.3 a lap quicker. You'll keep it.")


class EndGapTests(unittest.TestCase):
    def test_catchable(self):
        out, eg = run(ahead=side("7", steady(2.1, 0.6)))
        self.assertEqual(len(out), 1, out)
        done, frac, r = out[0]
        self.assertEqual((done, frac), (9, 0.0))          # at the line, 3 laps to go
        self.assertEqual(r["words"], "Car #7 ahead, 2.1 seconds. Closing 0.6 a lap. You'll be on him on the last lap.")
        self.assertEqual(r["outcomes"], {"ahead": "catch"})
        self.assertEqual(r["sides"], [{"side": "ahead", "id": 7, "number": "7", "rate_s": 0.6}])
        self.assertTrue(eg.made)

    def test_defended(self):
        out, _ = run(behind=side("23", steady(1.5, 0.3)))
        self.assertEqual([r["words"] for _, _, r in out],
                         ["Car #23 behind, 1.5. He's 0.3 a lap quicker. You'll keep it."])
        self.assertEqual(out[0][2]["outcomes"], {"behind": "keep"})
        # Quicker still: he is on the player by the flag.
        out, _ = run(behind=side("23", steady(1.5, 0.7)))
        self.assertEqual([r["outcomes"] for _, _, r in out], [{"behind": "lose"}])
        self.assertIn("He'll be on you", out[0][2]["words"])

    def test_not_catchable(self):
        out, _ = run(ahead=side("7", steady(6.0, 0.0)))
        self.assertEqual([r["words"] for _, _, r in out], ["Car #7 ahead, 6 seconds. Not catchable."])
        self.assertEqual(out[0][2]["outcomes"], {"ahead": "free"})

    def test_both_sides_in_one_call_ahead_first(self):
        out, _ = run(ahead=side("7", steady(2.1, 0.6)), behind=side("23", steady(1.5, 0.3)))
        self.assertEqual([r["words"] for _, _, r in out],
                         ["Car #7 ahead, 2.1 seconds. Closing 0.6 a lap. You'll be on him on the last lap. "
                          "Car #23 behind, 1.5. He's 0.3 a lap quicker. You'll keep it."])

    def test_a_gap_over_thirty_seconds_gives_nothing(self):
        out, eg = run(ahead=side("7", steady(31.0, 0.0)), behind=side("23", steady(30.0, 0.0)))
        self.assertEqual(out, [])
        self.assertTrue(eg.made)
        self.assertEqual(eg.why, "no car under 30 s")
        # One side under 30 s: that side alone.
        out, _ = run(ahead=side("7", steady(35.0, 0.6)), behind=side("23", steady(4.0, -0.2)))
        self.assertEqual([r["words"] for _, _, r in out], ["Car #23 behind, 4. You're 0.2 a lap quicker. You'll keep it."])

    def test_a_timed_race_only_once_the_app_is_sure(self):
        # The laps to go not sure until 9 laps are done... then 2 to go (a lap the clock may or may not
        # give has gone): said then, with 2 to go.
        sure = lambda n: None if n < 10 else 12 - n    # noqa: E731
        out, _ = run(ahead=side("7", steady(2.1, 0.6, end_lap=10)), laps_left=sure)
        self.assertEqual(len(out), 1, out)
        done, _, r = out[0]
        self.assertEqual((done, r["laps_left"]), (10, 2))
        self.assertEqual(r["words"], "Car #7 ahead, 2.1 seconds. Closing 0.6 a lap. Not catchable.")
        # Never sure before the last lap: nothing.
        out, eg = run(ahead=side("7", steady(2.1, 0.6)), laps_left=lambda n: None if n < 11 else 12 - n)
        self.assertEqual(out, [])
        self.assertEqual(eg.why, "too few laps left")
        # Never sure at all: nothing, and nothing made.
        out, eg = run(ahead=side("7", steady(2.1, 0.6)), laps_left=lambda n: None)
        self.assertEqual(out, [])
        self.assertFalse(eg.made)

    def test_said_once_a_race(self):
        out, eg = run(ahead=side("7", steady(2.1, 0.6)), race_laps=12)
        self.assertEqual(len(out), 1)
        self.assertTrue(eg.made)
        # Kept RESULT_KEEP_S at most (made at 900 s, the race run on to 1190 s), never made again.
        self.assertEqual(out[0][2]["at_s"], 900.0)
        self.assertIsNone(eg.result)
        st = eg.state()
        self.assertEqual((st["made"], st["result"], st["rates"]["ahead"], st["clean_laps"]["ahead"]), (True, None, 0.6, 3))

    def test_pit_laps_traffic_and_yellows_are_left_out(self):
        # A gap closing 0.6 a lap, but laps 7 and 8 lost 2.5 s each (traffic, a yellow, the car ahead's
        # slow laps): with those left out the rate is the clean laps' 0.6; taken in, it is -1.9.
        def gap(n):
            return round(2.1 + 0.6 * (9 - n) + (2.5 if n >= 7 else 0.0) + (2.5 if n >= 8 else 0.0), 2)
        for kw in ({"clean": lambda n: n not in (7, 8)}, {"yellow": lambda n: n in (6, 7)},
                   {"ok": lambda cid, lap: lap not in (7, 8)}):
            out, eg = run(ahead=side("7", gap), **kw)
            self.assertEqual(len(out), 1, (kw, out))
            self.assertEqual(out[0][2]["sides"][0]["rate_s"], 0.6, kw)
            self.assertEqual(out[0][2]["words"], "Car #7 ahead, 7.1 seconds. Closing 0.6 a lap. Not catchable.", kw)
        out, _ = run(ahead=side("7", gap))
        self.assertEqual(out[0][2]["sides"][0]["rate_s"], -1.9)
        self.assertEqual(out[0][2]["words"], "Car #7 ahead, 7.1 seconds. Not catchable.")

    def test_fewer_than_two_clean_laps_nothing_on_that_side(self):
        out, eg = run(ahead=side("7", steady(2.1, 0.6)), clean=lambda n: n < 3)
        self.assertEqual(out, [])
        self.assertEqual(eg.why, "no clean laps to go on")

    def test_a_car_in_the_pits_or_about_to_pit_is_left_out(self):
        out, _ = run(ahead=side("7", steady(2.1, 0.6), stop_due=lambda n: True), behind=side("23", steady(1.5, 0.3)))
        self.assertEqual([r["words"] for _, _, r in out], ["Car #23 behind, 1.5. He's 0.3 a lap quicker. You'll keep it."])
        out, _ = run(ahead=side("7", steady(2.1, 0.6), in_pit=lambda n: n >= 9))
        self.assertEqual(out, [])
        # The car goes in after the call is made: the call is dropped.
        out, eg = run(ahead=side("7", steady(2.1, 0.6), in_pit=lambda n: n >= 10))
        self.assertEqual(len(out), 1)
        self.assertIsNone(eg.result)

    def test_never_with_the_player_still_to_stop_or_under_a_full_course_yellow(self):
        out, eg = run(ahead=side("7", steady(2.1, 0.6)), player_stop=lambda n: True)
        self.assertEqual(out, [])
        self.assertEqual(eg.why, "too few laps left")
        # Out of the pits with 2 to go: said then.
        out, _ = run(ahead=side("7", steady(2.1, 0.6, end_lap=10)), player_stop=lambda n: n < 10)
        self.assertEqual([(d, r["laps_left"]) for d, _, r in out], [(10, 2)])
        out, _ = run(ahead=side("7", steady(2.1, 0.6)), quiet=lambda n: True)
        self.assertEqual(out, [])

    def test_another_car_on_that_side_starts_again(self):
        # Car 7 ahead until lap 8, then car 8: with 3 to go (lap 9 done) only one clean lap against car 8
        # (lap 8 was its first line), not enough; the call waits, and with 2 to go it is made.
        def ahead_car(n):
            return 7 if n < 8 else 8
        eg = EndGap()
        out = []
        for done in range(12):
            for k in range(STEPS):
                cid = ahead_car(done)
                g = 2.1 + 0.6 * (9 - done)
                sides = {"ahead": {"id": cid, "number": str(cid), "gap_s": g, "laps_apart": 0,
                                   "closing_s_per_lap": 0.6 if done >= 2 and ahead_car(done - 1) == cid else None,
                                   "in_pit": False, "stop_due": False, "their_lap": done}, "behind": None}
                res = eg.update(done * 100 + k * 10, sides=sides, crossed=k == 0 and done > 0, lap=done,
                                lap_clean=True, yellow=False, laps_left=12 - done, frac=k / STEPS, race=True,
                                quiet=False, player_stop=False)
                if res and not out:
                    out.append((done, res))
        # Car 8's closings: laps 9 and 10 (lap 8 its first line): with 2 to go (lap 10 done) said.
        self.assertEqual([(d, r["sides"][0]["number"]) for d, r in out], [(10, "8")])

    def test_waits_for_the_car_behinds_lap(self):
        # The car behind's lap over the player's is judged once it is done: until then the call waits.
        state = {"done": set()}

        def ok(cid, lap):
            return True if lap in state["done"] else None

        eg = EndGap()
        made_at = None
        for done in range(12):
            for k in range(STEPS):
                if k == 2:
                    state["done"].add(done)       # the car behind over the line a moment after the player
                g = 1.5 + 0.3 * (9 - done)
                sides = {"ahead": None, "behind": {"id": 23, "number": "23", "gap_s": round(g, 2), "laps_apart": 0,
                                                   "closing_s_per_lap": 0.3 if done >= 2 else None,
                                                   "in_pit": False, "stop_due": False, "their_lap": done}}
                res = eg.update(done * 100 + k * 10, sides=sides, crossed=k == 0 and done > 0, lap=done,
                                lap_clean=True, yellow=False, laps_left=12 - done, frac=k / STEPS, race=True,
                                quiet=False, player_stop=False, rival_lap_ok=ok)
                if res and made_at is None:
                    made_at = (done, k, res["sides"][0]["rate_s"], eg.clean_laps("behind")[-1][0])
        self.assertEqual(made_at[:2], (9, 2))
        self.assertEqual(made_at[3], 9)            # with the lap just done in it

    def test_not_outside_a_race(self):
        eg = EndGap()
        for done in range(12):
            for k in range(STEPS):
                eg.update(done * 100 + k * 10, sides={"ahead": {"id": 7, "number": "7", "gap_s": 2.0, "laps_apart": 0,
                                                                "closing_s_per_lap": 0.6, "in_pit": False,
                                                                "stop_due": False, "their_lap": done}, "behind": None},
                          crossed=k == 0 and done > 0, lap=done, lap_clean=True, yellow=False, laps_left=None,
                          frac=k / STEPS, race=False, quiet=False, player_stop=False)
        self.assertIsNone(eg.result)
        self.assertFalse(eg.made)


# -- the radio ------------------------------------------------------------------------------------

def rcar(i, frac, laps=9, in_pit=False):
    return CarSnap(id=i, number=str(i), driver="", cls="GT3", place=i, laps=laps, lap_frac=frac % 1.0,
                   x=0.0, y=0.0, speed_kph=200.0, in_pit=in_pit)


def rsnap(t, cars):
    return Snapshot(elapsed_s=t, time_left_s=3600, flag="green", yellow_sectors=[False] * 3, cars=cars,
                    player_id=1, fuel_l=50, fuel_capacity_l=100, energy_pct=None, track_name="Test",
                    track_length_m=5000.0, tyre_tread_pct=[90] * 4, tyre_compound="Medium", extra={})


def rstate(t, result, in_pit=False, race=True):
    return {"session": {"elapsed_s": t, "race": race, "finished": False},
            "player": {"id": 1, "lap": 10, "laps_done": 9, "place": 2, "class_place": 2, "race_laps": 12,
                       "race_laps_most": 12, "in_pit": in_pit, "finished": False, "avg_lap_s": 110.0},
            "tyres": {"tread_pct": [90] * 4}, "rivals": {}, "cars": [],
            "end_gap": {"result": result, "rates": {}, "clean_laps": {}, "made": True, "why": None}}


RESULT = {"id": "end-900.0", "at_s": 900.0, "laps_left": 3,
          "sides": [{"side": "ahead", "id": 7, "number": "7", "rate_s": 0.6}], "gaps": {"ahead": 2.1},
          "outcomes": {"ahead": "catch"},
          "words": "Car #7 ahead, 2.1 seconds. Closing 0.6 a lap. You'll be on him on the last lap."}


class RadioTests(unittest.TestCase):
    def run_radio(self, result, until=60.0, radio=None, in_pit=lambda t: False, race=True):
        r = radio or Radio()
        heard, t = [], 100.0
        while t < 100.0 + until:
            rel = t - 100.0
            res = result(rel) if callable(result) else result
            r.update(rsnap(t, [rcar(1, rel / 110.0, in_pit=in_pit(rel)), rcar(7, rel / 110.0 + 0.3)]),
                     rstate(t, res, in_pit=in_pit(rel), race=race), [])
            heard += [(rel, str(c), c.tag) for c in r.calls]
            t += 0.5
        return r, heard

    def test_said_once_worded_as_it_is_said(self):
        later = dict(RESULT, gaps={"ahead": 2.0},
                     words="Car #7 ahead, 2 seconds. Closing 0.6 a lap. You'll be on him on the last lap.")
        _, heard = self.run_radio(lambda t: RESULT if t < 3 else later)
        self.assertEqual(len(heard), 1, heard)
        self.assertEqual(heard[0][2], "endgap")
        self.assertIn(heard[0][1], (RESULT["words"], later["words"]))

    def test_dropped_when_gone_never_in_the_pit_lane(self):
        _, heard = self.run_radio(lambda t: RESULT if t < 10 else None, in_pit=lambda t: True)
        self.assertEqual(heard, [])
        _, heard = self.run_radio(RESULT, in_pit=lambda t: t < 20)
        self.assertEqual(len(heard), 1)
        self.assertGreaterEqual(heard[0][0], 20.0)

    def test_the_gap_calls_setting_covers_it_and_only_in_a_race(self):
        _, heard = self.run_radio(RESULT, radio=Radio(gap_calls=False))
        self.assertEqual(heard, [])
        _, heard = self.run_radio(RESULT, race=False)
        self.assertEqual(heard, [])


# -- the Engineer ---------------------------------------------------------------------------------

class Race:
    """A race for an Engineer: the player (car 1, 100 s laps) and class cars at their own lap times,
    each `start` seconds ahead (+) or behind (-) of the player at the start, twenty updates a lap.
    `race_s`: a timed race of that length, else a lap race of `laps` laps."""

    def __init__(self, others: dict, laps=12, race_s=None, lap_s=100.0):
        from race_engineer.engineer import Engineer
        self.eng = Engineer(log_dir=None)
        self.others, self.laps, self.race_s, self.lap_s = others, laps, race_s, lap_s
        self.results, self.state = [], None
        self.fuel0 = 90.0            # litres at the start, 2 a lap

    def car(self, cid, number, t, lap_s, start):
        x = (t + start) / lap_s
        laps, frac = int(x), x - int(x)
        last = lap_s if laps >= 1 else None
        return CarSnap(id=cid, number=number, driver="", cls="LMGT3", place=0, laps=laps, lap_frac=frac,
                       x=0.0, y=0.0, speed_kph=200.0, in_pit=False, last_lap_s=last, best_lap_s=last,
                       lap_start_s=t - frac * lap_s,
                       last_sectors=None if last is None else (last * 0.3, last * 0.3, last * 0.4))

    def run(self, until_laps=None):
        t, step = 0.0, self.lap_s / 20
        end = (until_laps or self.laps) * self.lap_s
        while t < end:
            cars = [self.car(1, "94", t, self.lap_s, 0.0)] + [
                self.car(cid, num, t, ls, st) for cid, (num, ls, st) in self.others.items()]
            cars.sort(key=lambda c: -(c.laps + c.lap_frac))
            cars = [replace(c, place=i + 1) for i, c in enumerate(cars)]
            left = (self.race_s - t) if self.race_s else 7200.0 - t
            extra = {} if self.race_s else {"max_laps": self.laps}
            snap = Snapshot(elapsed_s=t, time_left_s=max(0.0, left), flag="green", yellow_sectors=[False] * 3,
                            cars=cars, player_id=1, fuel_l=max(0.5, self.fuel0 - 2.0 * t / self.lap_s), fuel_capacity_l=100.0,
                            energy_pct=None, track_name="Test Ring", track_length_m=5000.0,
                            tyre_tread_pct=[100.0 - t / self.lap_s] * 4, extra=extra)
            self.state = self.eng.update(snap)
            res = (self.state.get("end_gap") or {}).get("result")
            if res and all(res["id"] != x["id"] for x in self.results):
                self.results.append(copy.deepcopy(res))
            t += step
        return self


class EngineerTests(unittest.TestCase):
    def test_a_lap_race_catch_and_keep(self):
        # Car 7 starts 7.5 s up the road at 100.6 s a lap: 0.6 a lap to the player. Car 23 starts 3 s
        # back at 99.8: 0.2 a lap quicker.
        race = Race({7: ("7", 100.6, 7.5), 23: ("23", 99.8, -3.0)}, laps=12)
        try:
            race.run()
            self.assertEqual(len(race.results), 1, race.results)
            r = race.results[0]
            self.assertEqual(r["laps_left"], 3)
            self.assertEqual([s["number"] for s in r["sides"]], ["7", "23"])
            self.assertAlmostEqual(r["sides"][0]["rate_s"], 0.6, delta=0.05)
            self.assertAlmostEqual(r["sides"][1]["rate_s"], 0.2, delta=0.05)
            self.assertRegex(r["words"], r"^Car #7 ahead, \d\.\d seconds\. Closing 0\.6 a lap\. You'll be on him "
                                         r"(on the last lap|next lap|this lap)\. Car #23 behind, \d(\.\d)?\. "
                                         r"He's 0\.2 a lap quicker\. You'll keep it\.$")
            self.assertEqual(r["outcomes"], {"ahead": "catch", "behind": "keep"})
            self.assertNotIn("driver", str(r))
        finally:
            race.eng.close()

    def test_a_timed_race_only_once_sure(self):
        # The player leads; car 23 5 s back at the same pace, car 31 45 s back. 1050 s at 100 s a lap:
        # 11 laps, sure from the start, the call at the line with 3 to go (8 laps done, 800 s), after
        # the car behind's lap is judged. 1091 s: the clock runs out 9 s before the line, so a 12th lap
        # stays possible until well into lap 9: the call only once it is not.
        at = {}
        for race_s in (1050.0, 1091.0):
            race = Race({23: ("23", 100.0, -5.0), 31: ("31", 100.0, -45.0)}, race_s=race_s)
            try:
                race.run(until_laps=11)
                self.assertEqual(len(race.results), 1, race.results)
                r = race.results[0]
                self.assertEqual(r["laps_left"], 3)
                self.assertEqual([s["number"] for s in r["sides"]], ["23"])
                self.assertRegex(r["words"], r"^Car #23 behind, 5(\.\d)?\. You'll keep it\.$")
                at[race_s] = r["at_s"]
            finally:
                race.eng.close()
        self.assertLess(at[1050.0], 800.0 + endgap.SETTLE_S)
        self.assertGreater(at[1091.0], 800.0 + endgap.SETTLE_S)
        self.assertLess(at[1091.0], 900.0)

    def test_an_off_pace_lap_ahead_is_not_waited_for(self):
        # Car 7's lap just before the player's line with 3 to go was 15 s slow (not one of its pace laps):
        # that lap is left out at once and the call made at the line on the laps before, not held back
        # SETTLE_S for a lap that will never count.
        class Slow(Race):
            def car(self, cid, number, t, lap_s, start):
                c = super().car(cid, number, t, lap_s, start)
                return replace(c, last_lap_s=115.0) if cid == 7 and c.laps == 9 else c
        race = Slow({7: ("7", 100.6, 7.5)}, laps=12)
        try:
            race.run()
            self.assertEqual(len(race.results), 1, race.results)
            r = race.results[0]
            self.assertEqual(r["laps_left"], 3)
            self.assertLess(r["at_s"], 900.0 + 10.0)
            self.assertAlmostEqual(r["sides"][0]["rate_s"], 0.6, delta=0.05)
        finally:
            race.eng.close()

    def _clean_laps_against_7(self, race_cls=None, spoiled=(), fuel0=None):
        """Car 7 ahead at 100.6 s a lap (0.6 a lap to the player): run to 9.9 laps (the call made at the
        line with 3 to go) and give the player's laps counted against it and the results."""
        race = (race_cls or Race)({7: ("7", 100.6, 7.5)}, laps=12)
        race.eng._spoiled_laps.update(spoiled)
        if fuel0 is not None:
            race.fuel0 = fuel0
        try:
            race.run(until_laps=9.9)
            return [x[0] for x in race.eng.end_gap.clean_laps("ahead")], race.results
        finally:
            race.eng.close()

    def test_the_engineer_leaves_out_traffic_hit_and_off_pace_laps(self):
        laps, results = self._clean_laps_against_7()
        self.assertEqual(laps, [7, 8, 9])
        self.assertEqual(len(results), 1)

        # The player's lap 8 2% off the player's pace (traffic): not counted.
        class Traffic(Race):
            def car(self, cid, number, t, lap_s, start):
                c = super().car(cid, number, t, lap_s, start)
                return replace(c, last_lap_s=102.0) if cid == 1 and c.laps == 8 else c
        laps, results = self._clean_laps_against_7(Traffic)
        self.assertNotIn(8, laps)
        self.assertEqual(laps, [6, 7, 9])
        self.assertEqual(len(results), 1)

        # Car 7's lap over the player's lap 8 1.8% off its pace (still one of its pace laps by the 7% rule,
        # but traffic for the closing rate): not counted.
        class Held(Race):
            def car(self, cid, number, t, lap_s, start):
                c = super().car(cid, number, t, lap_s, start)
                return replace(c, last_lap_s=102.4) if cid == 7 and c.laps == 8 else c
        laps, _ = self._clean_laps_against_7(Held)
        self.assertEqual(laps, [6, 7, 9])

        # A hit, a spin or an off in the player's lap 8 (engineer._spoiled_laps): not counted.
        laps, _ = self._clean_laps_against_7(spoiled={8})
        self.assertEqual(laps, [6, 7, 9])

    def test_the_engineer_says_nothing_with_the_player_still_to_stop(self):
        # 22 litres at 2 a lap for 12 laps: a stop still to make as the last laps begin, so no call.
        _, results = self._clean_laps_against_7(fuel0=22.0)
        self.assertEqual(results, [])

    def test_both_cars_over_thirty_seconds_nothing(self):
        race = Race({7: ("7", 100.0, 40.0), 23: ("23", 100.0, -45.0)}, laps=12)
        try:
            race.run()
            self.assertEqual(race.results, [])
            self.assertTrue(race.state["end_gap"]["made"])
            self.assertEqual(race.state["end_gap"]["why"], "no car under 30 s")
        finally:
            race.eng.close()


if __name__ == "__main__":
    unittest.main()
