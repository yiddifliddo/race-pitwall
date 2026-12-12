"""The app's first real race, replayed through the Engineer.

11 December 2026, Watkins Glen, 45 minutes, rolling start, 30 GT3 cars: the player started
30th and won after 24 laps with no pit stop. The raw data the app read matched the game's
results file; what it worked out from them did not, in the ways these tests pin down.
The numbers they are checked against are the game's own (see "truth" in the data file).

The data file holds the app's state as a watcher sampled it every 5 seconds, so this
replay is coarser than the ten updates a second of a live race.
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer.engineer import Engineer
from race_engineer.model import CarSnap, Snapshot
from race_engineer.pitcalls import PitCalls

DATA = json.loads((Path(__file__).parent / "data" / "watkins_glen_race.json").read_text(encoding="utf-8"))
TRUTH = DATA["truth"]


def _on_lap(table, et, shape=None):
    """(laps completed, how far round the current lap) at session time `et`, from a table of lap
    starts. Without a `shape` the car covers the lap at one steady speed."""
    done = sum(1 for start, time_s, *_ in table if start + time_s <= et)
    if done >= len(table):
        return done, 0.0
    start, time_s = table[done][:2]
    share = min(0.9999, max(0.0, (et - start) / time_s))
    if shape:
        (t0, f0), (t1, f1) = next(pair for pair in zip(shape, shape[1:]) if share <= pair[1][0])
        share = f0 + (f1 - f0) * (share - t0) / (t1 - t0)
    return done, min(0.9999, share)


def lap_shape(bins=40):
    """How far round the lap the player was at each share of the lap time, from the watched rows
    of lap 3 on: rising (share of time, share of distance) points. A rival placed with it goes
    round the way a real car does, slow through the slow parts, instead of at one steady speed."""
    mine = DATA["player_laps"]
    seen = [[] for _ in range(bins)]
    for row in DATA["rows"]:
        r = dict(zip(DATA["cols"], row))
        if not r["fin"] and 2 <= r["laps"] < len(mine):
            start, time_s = mine[r["laps"]][:2]
            share = (r["et"] - start) / time_s
            if 0.0 <= share < 1.0:
                seen[int(share * bins)].append(r["frac"])
    points, top = [(0.0, 0.0)], 0.0
    for i, fracs in enumerate(seen):
        if fracs:
            top = max(top, sum(fracs) / len(fracs))
            points.append(((i + 0.5) / bins, top))
    return points + [(1.0, 1.0)]


def snapshots(shape=None):
    """Every watched row as the Snapshot the game reader would have produced, with one rival: the
    car that led from pole until the player passed it. `shape` (see lap_shape) places the rival
    on its lap as a real car would be; without it the rival laps at a steady speed."""
    mine, lead = DATA["player_laps"], DATA["leader_laps"]
    for row in DATA["rows"]:
        r = dict(zip(DATA["cols"], row))
        laps, et = r["laps"], r["et"]
        done = mine[:laps]
        last = done[-1] if done else None
        player = CarSnap(
            id=7, number="397", driver="You", cls=DATA["cls"], place=r["place"], laps=laps, lap_frac=r["frac"],
            x=0.0, y=0.0, speed_kph=0.0 if r["in_pit"] else 200.0, in_pit=bool(r["in_pit"]),
            last_lap_s=last[1] if last else None, best_lap_s=min(l[1] for l in done) if done else None,
            last_sectors=tuple(last[2:5]) if last else None,
            lap_start_s=mine[laps][0] if laps < len(mine) else mine[-1][0] + mine[-1][1])
        r_laps, r_frac = _on_lap(lead, et, shape)
        r_done = lead[:r_laps]
        rival = CarSnap(
            id=3, number="1", driver="Pole", cls=DATA["cls"], place=1 if r["place"] > 1 else 2, laps=r_laps,
            lap_frac=r_frac, x=0.0, y=0.0, speed_kph=200.0, in_pit=False,
            last_lap_s=r_done[-1][1] if r_done else None, best_lap_s=min(l[1] for l in r_done) if r_done else None,
            lap_start_s=lead[r_laps][0] if r_laps < len(lead) else None)
        yield r, Snapshot(
            elapsed_s=et, time_left_s=r["left"], flag="finish" if r["fin"] else "green",
            yellow_sectors=[False] * 3, cars=[player, rival], player_id=7, fuel_l=r["fuel"],
            fuel_capacity_l=DATA["capacity_l"], energy_pct=r["energy"], track_name=DATA["track"],
            track_length_m=DATA["track_length_m"], finished=bool(r["fin"]),
            tyre_tread_pct=[r["fl"], r["fr"], r["rl"], r["rr"]], tyre_compound="Medium",
            extra={"sector_ends": DATA["sector_ends"], "session": 10, "new_tyres_left": 2,
                   "player_finished": bool(r["fin"])})


def replay(shape=None):
    """Run the whole race once: [(row, state, things said)] for every watched row."""
    eng, calls, out = Engineer(log_dir=None), PitCalls(), []
    for row, snap in snapshots(shape):
        state = eng.update(snap)
        out.append((row, state, calls.update(state)))
    return eng, out


class RealRaceReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.seen = replay()
        cls.racing = [(r, s, said) for r, s, said in cls.seen if not r["fin"]]

    # -- A1: the opening lap sets no rates -------------------------------------
    def test_fuel_and_energy_rates_are_right_from_the_first_figure_shown(self):
        shown = [(r["laps"] + 1, s["player"]["fuel_per_lap"], s["player"]["energy_per_lap"])
                 for r, s, _ in self.racing if not s["player"]["burn_provisional"]]
        self.assertEqual(shown[0][0], 3, "the first measured rate comes from lap 2, the first representative lap")
        for lap, fuel, energy in shown:
            self.assertAlmostEqual(fuel, TRUTH["fuel_per_lap"], delta=0.03 * TRUTH["fuel_per_lap"], msg=f"lap {lap}")
            self.assertAlmostEqual(energy, TRUTH["energy_per_lap"], delta=0.03 * TRUTH["energy_per_lap"], msg=f"lap {lap}")

    def test_the_first_lap_crash_never_reads_as_tyre_wear(self):
        for r, s, _ in self.racing:
            t, lap = s["tyres"], r["laps"] + 1
            if lap <= 3:                 # not yet two representative laps: no rate, no laps left
                self.assertEqual(t["wear_per_lap"], [None] * 4, f"lap {lap}")
                self.assertIsNone(t["laps_left"])
            else:
                self.assertLessEqual(t["wear_per_lap"][3], 1.5, f"rear right on lap {lap}")
                self.assertGreater(t["laps_left"], 30.0)
            self.assertFalse(any(p["tyre_risk"] for p in s["plans"]), f"lap {lap}")
        low, high = TRUTH["rear_right_wear_per_lap"]
        last = self.racing[-1][1]["tyres"]["wear_per_lap"][3]
        self.assertTrue(low <= last <= high, last)

    def test_nothing_is_said_in_a_race_with_no_stop_and_no_tyre_trouble(self):
        # No pit call. (The gaps once a lap and the new best sectors are said: checked below.)
        info = ("Gap ahead", "Gap behind", "Fastest sector")
        self.assertEqual([words for _, _, said in self.seen for words in said if not words.startswith(info)], [])

    def test_the_gaps_are_said_once_a_lap_from_lap_2(self):
        gaps = [(r["laps"] + 1, words) for r, _, said in self.seen for words in said if words.startswith("Gap")]
        laps = [lap for lap, _ in gaps]
        self.assertEqual(len(laps), len(set(laps)))                   # never twice in a lap
        self.assertGreaterEqual(min(laps), 2)                          # not on the opening lap
        self.assertGreaterEqual(len(laps), 20)                         # 24 laps: nearly every one
        self.assertIn((2, "Gap ahead 16.4 seconds."), gaps)

    # -- A2: race length ---------------------------------------------------------
    def test_lap_two_no_longer_plans_on_the_opening_lap(self):
        lap2 = [s["player"] for r, s, _ in self.racing if r["laps"] == 1]
        for p in lap2:
            self.assertEqual(p["avg_lap_from"], "class")          # the pole car's opening lap, not the player's
            self.assertLess(p["avg_lap_s"], 125.0)
            self.assertLessEqual(abs(p["race_laps"] - TRUTH["race_laps"]), 1)

    def test_race_length_is_steady_from_lap_three(self):
        totals = [(r["laps"] + 1, s["player"]["race_laps"]) for r, s, _ in self.racing if r["laps"] >= 2]
        self.assertTrue(all(t in (24, 25) for _, t in totals), sorted({t for _, t in totals}))
        changes = [(lap, a, b) for (_, a), (lap, b) in zip(totals, totals[1:]) if a != b]
        self.assertLessEqual(len(changes), 2, changes)
        self.assertEqual(len({(a, b) for _, a, b in changes}), len(changes), f"flipped back and forth: {changes}")
        # The last lap: nothing goes up, and the call is the right one.
        last_lap = [t for lap, t in totals if lap == 24]
        self.assertEqual(last_lap, sorted(last_lap, reverse=True))
        self.assertEqual(last_lap[-1], TRUTH["race_laps"])

    def test_laps_to_finish_follows_the_held_race_length(self):
        for r, s, _ in self.racing:
            p = s["player"]
            if p["race_laps"] is not None and p["laps_to_finish"] is not None:
                self.assertAlmostEqual(p["laps_to_finish"], p["race_laps"] - r["laps"] - r["frac"], delta=0.006)

    def test_time_to_the_line_is_true_to_the_clock(self):
        # On the last lap the old sum (distance taken as time) had the car at the line 5 s early.
        finish = TRUTH["player_finish_s"]
        errors = []
        for r, s, _ in self.racing:
            if r["laps"] == 23:
                to_line = self.eng.profile.seconds_to_line(r["frac"], s["player"]["avg_lap_s"])
                errors.append(r["et"] + to_line - finish)
        self.assertEqual(self.eng.profile.source, "laps")
        self.assertLess(max(abs(e) for e in errors), 2.5, errors)

    # -- A3: the finish ----------------------------------------------------------
    def test_numbers_freeze_as_the_car_crosses_the_line(self):
        done = [(r, s) for r, s, _ in self.seen if r["fin"]]
        self.assertTrue(done)
        at_line, in_garage = done[0], done[-1]
        self.assertEqual(in_garage[0]["fuel"], 96.0, "the data should end with the car reset in the garage")
        for r, s in done:
            p = s["player"]
            self.assertTrue(p["finished"])
            self.assertEqual((p["lap"], p["laps_done"], p["race_laps"]), (24, 24, 24))
            self.assertEqual(p["laps_to_finish"], 0.0)
            self.assertEqual(p["status"], "finished")
            self.assertEqual(p["fuel_l"], round(at_line[0]["fuel"], 1))
            self.assertEqual(p["energy_pct"], round(at_line[0]["energy"], 1))
            self.assertEqual(p["laps_left"], at_line[1]["player"]["laps_left"])
            self.assertEqual(s["tyres"], at_line[1]["tyres"])
            self.assertEqual(s["plans"], [])
            self.assertEqual(s["next_stop"]["phase"], "none")
        self.assertAlmostEqual(at_line[1]["tyres"]["tread_pct"][3], 79.5, delta=0.11)
        self.assertEqual(at_line[1]["tyres"]["sets_used"], 1)

    def test_lap_log_stops_at_the_last_race_lap_and_carries_sectors(self):
        log = self.eng.lap_log
        self.assertEqual([e["lap"] for e in log], list(range(1, 25)))
        self.assertEqual([e["clean"] for e in log], [False] + [True] * 23)  # the opening lap never counts
        self.assertIsNone(log[0]["fuel_used_l"])                            # the watch began part-way round it
        for entry, (_, time_s, s1, s2, s3) in zip(log, DATA["player_laps"]):
            self.assertEqual(entry["sectors_s"], [s1, s2, s3])
            self.assertAlmostEqual(sum(entry["sectors_s"]), time_s, delta=0.01)
        for entry in log[1:]:
            self.assertAlmostEqual(entry["fuel_used_l"], TRUTH["fuel_per_lap"], delta=0.07)


def _line(table, lap):
    """Session time at which a car finished lap `lap` (1 = the first), from the game's results."""
    start, time_s = table[lap - 1][:2]
    return start + time_s


class RealRaceGapTests(unittest.TestCase):
    """Gaps and the cars named ahead and behind, against the game's own timing at the line.

    One rival, the pole car. The player caught it over laps 1 to 7, passed it on lap 8 and
    pulled away to win by 91 s. In the race the app showed 0.0 behind the leader all
    through lap 1, a gap to the leader that swung between 9.4 and 18.2 s within one lap,
    the pole car "0.3 s ahead" for most of the lap after it had been passed, and a gap
    behind that was 10 s short by lap 20 (66.4 s for 76.2 s).

    The rival is placed on its lap with the player's own lap shape (lap_shape), because a
    car put round at one steady speed is not where a real car would be.
    """

    @classmethod
    def setUpClass(cls):
        cls.eng, seen = replay(lap_shape())
        cls.racing = [(r, s) for r, s, _ in seen if not r["fin"]]
        cls.mine, cls.pole = DATA["player_laps"], DATA["leader_laps"]

    def at_line(self, lap):
        """The first watched row after the player finished lap `lap` (always within 1 s of it)."""
        t = _line(self.mine, lap)
        row, state = next((r, s) for r, s in self.racing if r["et"] >= t)
        self.assertLess(row["et"] - t, 1.5)
        return row, state

    @staticmethod
    def my_row(state):
        return next(c for c in state["cars"] if c["id"] == 7)

    # -- B3: no made-up 0.0 --------------------------------------------------------
    def test_first_lap_gap_is_a_dash_until_there_is_a_lap_time_then_a_real_figure(self):
        lap1 = [self.my_row(s)["gap_s"] for r, s in self.racing if r["laps"] == 0]
        self.assertIsNone(lap1[0])                           # nobody has finished a lap: not known
        self.assertNotIn(0.0, lap1)                          # 27th to 30th at the time: never level with the leader
        shown = [g for g in lap1 if g is not None]
        self.assertTrue(shown, "a figure should appear once the leader has finished lap 1")
        truth = _line(self.mine, 1) - _line(self.pole, 1)    # 16.8 s at the end of the lap
        for g in shown:
            self.assertAlmostEqual(g, truth, delta=4.0)      # on the field's opening lap: rough, but real

    # -- B1: seconds, not distance -------------------------------------------------
    def test_gap_to_the_leader_matches_the_game_at_the_line(self):
        for lap in range(2, 7):
            row, state = self.at_line(lap)
            truth = _line(self.mine, lap) - _line(self.pole, lap)
            self.assertAlmostEqual(self.my_row(state)["gap_s"], truth, delta=1.5, msg=f"end of lap {lap}")
            self.assertEqual(state["rivals"]["ahead"]["gap_s"], self.my_row(state)["gap_s"])

    def test_gap_to_the_leader_does_not_swing_within_a_lap(self):
        for lap in range(3, 8):                              # the lap in progress
            ends = [_line(self.mine, n) - _line(self.pole, n) for n in (lap - 1, lap)]
            shown = [self.my_row(s)["gap_s"] for r, s in self.racing if r["laps"] == lap - 1]
            self.assertGreaterEqual(min(shown), max(0.0, min(ends) - 2.5), f"lap {lap}: {shown}")
            self.assertLessEqual(max(shown), max(ends) + 2.5, f"lap {lap}: {shown}")

    def test_gap_to_the_car_behind_matches_the_game_all_race(self):
        for lap in range(8, 24):
            row, state = self.at_line(lap)
            truth = _line(self.pole, lap) - _line(self.mine, lap)
            behind = state["rivals"]["behind"]
            self.assertAlmostEqual(behind["gap_s"], truth, delta=1.5, msg=f"end of lap {lap}")
        self.assertAlmostEqual(truth, 91.4, delta=0.1)       # the last one checked: the winning margin a lap out

    # -- B2: who is ahead and behind -------------------------------------------------
    def test_the_cars_named_are_the_ones_there_now(self):
        for r, s in self.racing:
            ahead, behind = s["rivals"]["ahead"], s["rivals"]["behind"]
            if r["place"] == 1:                              # leading: nobody ahead, the pole car behind
                self.assertIsNone(ahead, f"at {r['et']} s")
                self.assertEqual(behind["driver"], "Pole")
            else:
                self.assertEqual(ahead["driver"], "Pole")
                self.assertIsNone(behind)
        # The pass was made part-way round lap 8: the names changed there, not at the next line.
        first_leading = next(r for r, _ in self.racing if r["place"] == 1)
        self.assertEqual(first_leading["laps"], 7)
        self.assertGreater(first_leading["frac"], 0.1)

    def test_closing_rate_waits_for_two_crossings_against_the_same_car(self):
        on_lap = lambda n: [s["rivals"] for r, s in self.racing if r["laps"] == n - 1]
        # Behind the pole car: no rate on laps 1 and 2 (one crossing at most), then a rate.
        self.assertEqual({r["ahead"]["closing_s_per_lap"] for r in on_lap(1) + on_lap(2)}, {None})
        # Caught 3 s on lap 2. (Shown as nearer 6: the gap at the end of lap 1 is a rough one.)
        self.assertGreater(on_lap(3)[0]["ahead"]["closing_s_per_lap"], 2.0)
        # Past it on lap 8: the rate against it as the car ahead is not shown for it as the car behind,
        # and there is none until it has been behind at two crossings of the line.
        after_pass = [r["behind"]["closing_s_per_lap"] for r in on_lap(8) + on_lap(9) if r["behind"]]
        self.assertEqual(set(after_pass), {None})
        prev = None
        for lap in range(9, 24):
            row, state = self.at_line(lap)
            truth = _line(self.pole, lap) - _line(self.mine, lap)
            if prev is not None:
                rate = state["rivals"]["behind"]["closing_s_per_lap"]
                self.assertLess(rate, 0.0, f"end of lap {lap}")                 # pulling away every lap
                self.assertAlmostEqual(rate, prev - truth, delta=2.0, msg=f"end of lap {lap}")
            prev = truth


if __name__ == "__main__":
    unittest.main()
