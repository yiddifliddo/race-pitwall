"""Race pace and the gap trend (race_engineer/racepace.py): each car's recent race pace on the timing
rows, for the cars either side, Claude and Ask Bernie; the class pace and "fastest lap in class" on
the lap call; the gap trend to the class car ahead and behind said mid-lap only when steady; and
iRacing's CarIdxEstTime gaps before the lap profile has a lap. No game, no server, no sound."""
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import racepace  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.model import CarSnap, Snapshot  # noqa: E402
from race_engineer.racepace import GapTrend, class_pace, class_pace_words, race_pace, trend_words  # noqa: E402
from race_engineer.radio import Radio, lap_words, pace_report  # noqa: E402

LENGTH = 5000.0


# -- the race pace figures -------------------------------------------------------------------------

class PaceFigureTests(unittest.TestCase):
    def test_race_pace_is_the_middle_of_the_last_five_from_three(self):
        self.assertIsNone(race_pace([]))
        self.assertIsNone(race_pace([100.0, 101.0]))                       # two laps: not yet
        self.assertEqual(race_pace([100.0, 104.0, 101.0]), 101.0)
        # The last five only: an old slow lap no longer counts.
        self.assertEqual(race_pace([130.0, 100.0, 100.4, 100.2, 100.6, 100.8]), 100.4)
        self.assertEqual(race_pace([None, 100.0, float("nan"), 101.0, 102.0]), 101.0)

    def test_the_class_picture(self):
        rows = [{"id": 1, "number": "1", "cls": "GT3", "class_place": 3, "pace_s": 100.3},
                {"id": 2, "number": "2", "cls": "GT3", "class_place": 1, "pace_s": 100.6},
                {"id": 3, "number": "3", "cls": "GT3", "class_place": 2, "pace_s": 100.0},
                {"id": 4, "number": "4", "cls": "GT3", "class_place": 4, "pace_s": None},
                {"id": 5, "number": "5", "cls": "LMP2", "class_place": 1, "pace_s": 95.0}]   # another class
        cp = class_pace(rows, 1)
        self.assertEqual((cp["mine_s"], cp["fastest_s"], cp["fastest_number"], cp["off_s"], cp["setting"]),
                         (100.3, 100.0, "3", 0.3, False))
        self.assertEqual(cp["leader"], {"id": 2, "number": "2", "pace_s": 100.6})
        self.assertEqual(cp["cars"], 3)
        self.assertEqual(class_pace_words(cp), "Class pace: you're 0.3 off the fastest.")
        rows[0]["pace_s"] = 99.8
        cp = class_pace(rows, 1)
        self.assertTrue(cp["setting"])
        self.assertEqual(class_pace_words(cp), "Class pace: you're the fastest, by 0.2.")
        rows[0]["pace_s"] = 100.04
        self.assertEqual(class_pace_words(class_pace(rows, 1)), "Class pace: level with the fastest.")
        # Not until the player and another class car have a pace.
        self.assertIsNone(class_pace([dict(rows[0], pace_s=None), rows[2]], 1))
        self.assertIsNone(class_pace([rows[0], rows[4]], 1))
        self.assertEqual(class_pace_words(None), "")

    def test_trend_words(self):
        self.assertEqual(trend_words("ahead", 0.44, 2.13), "Closing 0.4 a lap on the car ahead, gap 2.1.")
        self.assertEqual(trend_words("ahead", -0.5, 2.1), "The car ahead is pulling away, 0.5 a lap, gap 2.1.")
        self.assertEqual(trend_words("behind", 1.25, 1.8), "The car behind is closing, 1.3 a lap, gap 1.8.")
        self.assertEqual(trend_words("behind", -0.4, None), "Pulling away from the car behind, 0.4 a lap.")


class GapTrendTests(unittest.TestCase):
    LAP = 110.0

    def run_gap(self, gap, until=400.0, car=lambda t: "7", source=lambda t: "estimate", step=0.25):
        """Feed `gap(t)` every `step` s; (first time it was steady, its trend then, the trend at the end)."""
        g, t, first = GapTrend(), 0.0, None
        while t < until:
            g.note("ahead", t, car(t), gap(t), source(t))
            tr = g.trend("ahead", t, self.LAP)
            if tr and tr["steady"] and first is None:
                first = (t, tr)
            t += step
        return first, g.trend("ahead", t, self.LAP)

    def test_a_steady_closing_rate_after_a_lap_and_the_hold(self):
        first, end = self.run_gap(lambda t: 4.0 - 0.004 * t)               # 0.44 s a lap
        t, tr = first
        self.assertAlmostEqual(t, self.LAP + racepace.SMOOTH_S + racepace.HOLD_S, delta=1.0)
        self.assertAlmostEqual(tr["closing_s_per_lap"], 0.44, delta=0.01)
        self.assertTrue(end["steady"])
        first, end = self.run_gap(lambda t: 1.5 + 0.004 * t)               # opening: negative
        self.assertLess(first[1]["closing_s_per_lap"], -0.4)

    def test_the_gap_breathing_round_the_lap_is_no_trend(self):
        # Quicker through the slow corners, slower on the straights: 0.3 s either way round each lap.
        first, end = self.run_gap(lambda t: 3.0 + 0.3 * math.sin(2 * math.pi * t / self.LAP))
        self.assertIsNone(first)
        self.assertLess(abs(end["closing_s_per_lap"]), 0.05)
        # ... and a real closing rate on top of it is still found.
        first, _ = self.run_gap(lambda t: 3.0 + 0.3 * math.sin(2 * math.pi * t / self.LAP) - 0.004 * t)
        self.assertIsNotNone(first)
        # Jitter alone, and a rate too small to say, are none.
        self.assertIsNone(self.run_gap(lambda t: 3.0 + 0.05 * math.sin(7.3 * t))[0])
        self.assertIsNone(self.run_gap(lambda t: 3.0 - 0.0015 * t)[0])     # 0.17 s a lap

    def test_a_gap_that_swings_at_a_hairpin_reads_no_closing(self):
        # The car ahead loses 0.6 s in 4 s through a hairpin and takes it back over a 10 s straight,
        # every lap, the gap otherwise steady: both ends of a lap's change cover the same stretch of
        # road, so no point of the lap reads as closing (a window round each point, none after the
        # newest sample, set the ends a second apart: 0.2 s a lap at the hairpin).
        def gap(t):
            ph = (t % self.LAP) / self.LAP
            if 0.30 <= ph < 0.34:
                return 3.0 + 0.6 * (ph - 0.30) / 0.04
            if 0.34 <= ph < 0.44:
                return 3.0 + 0.6 * (1 - (ph - 0.34) / 0.10)
            return 3.0
        g, t, worst = GapTrend(), 0.0, 0.0
        while t < 500.0:
            g.note("ahead", t, "7", round(gap(t), 1), "game")
            tr = g.trend("ahead", t, self.LAP)
            if tr and tr["closing_s_per_lap"] is not None:
                worst = max(worst, abs(tr["closing_s_per_lap"]))
            self.assertFalse(tr["steady"], t)
            t += 0.1
        self.assertLess(worst, 0.1)

    def test_one_lap_change_that_disagrees_breaks_the_hold(self):
        # Closing 0.44 s a lap, but for 10 s one lap ago the gap was 0.3 s smaller (a lift, a moment):
        # the laps ended over it closed little, so the trend is not steady again until 20 s of laps
        # agree, though the rate now and the middle of the 20 s are both over 0.3.
        g, t, seen = GapTrend(), 0.0, {}
        while t <= 260.0:
            g.note("ahead", t, "7", round(4.0 - 0.004 * t - (0.3 if 100 <= t < 110 else 0.0), 1), "estimate")
            seen[round(t, 2)] = g.trend("ahead", t, self.LAP)
            t = round(t + 0.25, 2)
        self.assertTrue(seen[200.0]["steady"])
        self.assertFalse(seen[230.0]["steady"])
        self.assertGreaterEqual(seen[230.0]["closing_s_per_lap"], 0.3)
        self.assertTrue(seen[250.0]["steady"])

    def test_a_rate_that_changes_its_mind_is_not_steady(self):
        # Closing for a lap and a half, then the gap holds: not steady once the laps disagree.
        first, end = self.run_gap(lambda t: 4.0 - 0.004 * min(t, 160.0), until=300.0)
        self.assertIsNotNone(first)
        self.assertFalse(end["steady"])

    def test_the_samples_start_again(self):
        # Another car on that side, the gap's source changing, a jump (a stop) or a pause: a lap again.
        for kw in ({"car": lambda t: "7" if t < 150 else "8"},
                   {"source": lambda t: "estimate" if t < 150 else "game"}):
            first, end = self.run_gap(lambda t: 4.0 - 0.004 * t, until=200.0, **kw)
            self.assertFalse(end["steady"], kw)
            self.assertLess(end["span_s"], 60.0)
        first, end = self.run_gap(lambda t: 4.0 - 0.004 * t + (25.0 if t > 150 else 0.0), until=200.0)
        self.assertLess(end["span_s"], 60.0)
        g = GapTrend()
        g.note("ahead", 0.0, "7", 3.0, "estimate")
        g.note("ahead", 10.0, "7", 3.0, "estimate")                        # 10 s with no sample
        self.assertEqual(g.trend("ahead", 10.0, 100.0)["span_s"], 0.0)
        g.note("ahead", 11.0, "7", None)                                   # none to follow: forgotten
        self.assertIsNone(g.trend("ahead", 11.0, 100.0))


# -- the engineer ----------------------------------------------------------------------------------

def ecar(car_id, place, laps, frac, *, last=None, best=None, cls="LMGT3", in_pit=False, **kw):
    return CarSnap(id=car_id, number=str(car_id), driver=f"Driver {car_id}", cls=cls, place=place, laps=laps,
                   lap_frac=frac, x=0.0, y=0.0, speed_kph=200.0, in_pit=in_pit, last_lap_s=last,
                   best_lap_s=best if best is not None else last, **kw)


def eupdate(eng, et, cars, **extra):
    return eng.update(Snapshot(
        elapsed_s=et, time_left_s=3600.0 - et, flag="green", yellow_sectors=[False] * 3, cars=cars, player_id=1,
        fuel_l=60.0, fuel_capacity_l=100.0, energy_pct=None, track_name="Test Ring", track_length_m=LENGTH,
        extra=extra))


def row(state, car_id):
    return next(c for c in state["cars"] if c["id"] == car_id)


class EngineerPaceTests(unittest.TestCase):
    def drive(self, laps=8, **extra):
        """Four class cars and one of another class, lap after lap: car 2 leads the class on 100.0 s laps,
        the player (1) is second on 100.3, car 3 third on 101.0, car 4 fourth on 102.0."""
        eng, st = Engineer(log_dir=None), None
        paces = {2: 100.0, 1: 100.3, 3: 101.0, 4: 102.0}
        for n in range(3, 3 + laps):
            cars = [ecar(2, 1, n, 0.30, last=paces[2]), ecar(1, 2, n, 0.20, last=paces[1]),
                    ecar(3, 3, n, 0.10, last=paces[3]), ecar(4, 4, n, 0.05, last=paces[4]),
                    ecar(5, 5, n, 0.02, last=95.0, cls="LMP2")]
            st = eupdate(eng, 100.0 * n, cars, **extra)
        return eng, st

    def test_every_row_and_the_cars_either_side_carry_their_race_pace(self):
        eng, st = self.drive()
        self.assertEqual([row(st, i)["pace_s"] for i in (1, 2, 3, 4, 5)], [100.3, 100.0, 101.0, 102.0, 95.0])
        self.assertEqual((st["rivals"]["ahead"]["pace_s"], st["rivals"]["behind"]["pace_s"]), (100.0, 101.0))
        cp = st["class_pace"]
        self.assertEqual((cp["mine_s"], cp["fastest_s"], cp["fastest_number"], cp["off_s"]), (100.3, 100.0, "2", 0.3))
        self.assertEqual(cp["leader"]["number"], "2")
        # Claude's summary: the cars either side with their pace, and the class picture.
        summ = eng.summary(st)
        self.assertEqual(summ["class_rivals"]["ahead"]["pace_s"], 100.0)
        self.assertEqual(summ["class_pace"]["off_s"], 0.3)
        # Ask Bernie: the cars around and the class leader with theirs, and the driver's own.
        pay = eng.ask_payload({"ask": {"box_lap": 12}})
        self.assertEqual({c["number"]: c["pace_s"] for c in pay["cars_around"]},
                         {"1": 100.3, "2": 100.0, "3": 101.0, "4": 102.0})
        self.assertEqual((pay["class_leader"]["number"], pay["class_leader"]["pace_s"]), ("2", 100.0))
        self.assertEqual(pay["class_pace"]["fastest_number"], "2")
        self.assertEqual(pay["class_pace"]["leader_pace_s"], 100.0)
        self.assertEqual(pay["pace"]["race_pace_s"], 100.3)
        self.assertNotIn("Driver", str(pay["class_pace"]))

    def test_no_pace_before_three_laps_and_no_class_picture_outside_a_race(self):
        eng, st = self.drive(laps=3)                     # first sighting and two laps that count
        self.assertIsNone(row(st, 2)["pace_s"])
        self.assertIsNone(st["class_pace"])
        eng, st = self.drive(session=5)                  # qualifying
        self.assertEqual(row(st, 2)["pace_s"], 100.0)
        self.assertIsNone(st["class_pace"])
        self.assertIsNone(eng.summary(st)["class_pace"])

    def test_iracing_est_time_gives_the_gap_until_the_profile_has_a_lap(self):
        # The player 40% round by distance but 35% of the lap's time; the car behind 30% and 20%.
        eng = Engineer(log_dir=None)
        cars = lambda est: [ecar(1, 1, 5, 0.40, last=100.0, est_frac=0.35 if est else None),      # noqa: E731
                            ecar(2, 2, 5, 0.30, last=100.0, est_frac=0.20)]
        self.assertEqual(eng.profile.source, "distance")
        st = eupdate(eng, 500.0, cars(True), game="iracing")
        self.assertAlmostEqual(st["rivals"]["behind"]["gap_s"], 15.0, delta=0.05)
        st = eupdate(eng, 501.0, cars(False), game="iracing")          # one car without: distance for both
        self.assertAlmostEqual(st["rivals"]["behind"]["gap_s"], 10.0, delta=0.05)
        eng.profile._table = [i / eng.profile.bins for i in range(eng.profile.bins + 1)]   # a lap of its own
        self.assertEqual(eng.profile.source, "laps")
        st = eupdate(eng, 502.0, cars(True), game="iracing")
        self.assertAlmostEqual(st["rivals"]["behind"]["gap_s"], 10.0, delta=0.05)

    def test_an_iracing_lap_off_the_track_is_not_clean(self):
        # The reader sends lap_counts False from the off, and last_lap_counts False at the line.
        for game, word in (("iracing", "off_track"), ("lmu", "count_lap_flag")):
            eng = Engineer(log_dir=None)
            eupdate(eng, 100.0, [ecar(1, 1, 3, 0.9, last=100.0)], game=game)
            eupdate(eng, 150.0, [ecar(1, 1, 4, 0.5, last=100.0)], game=game)
            eupdate(eng, 160.0, [ecar(1, 1, 4, 0.6, last=100.0, lap_counts=False)], game=game)
            eupdate(eng, 200.0, [ecar(1, 1, 5, 0.0, last=99.0, last_lap_counts=False)], game=game)
            entry = eng.lap_log[-1]
            self.assertEqual((entry["lap"], entry["clean"], entry.get("invalid"), entry.get("invalid_from")),
                             (5, False, True, [word]), game)
            self.assertEqual("counted" in entry, game == "lmu")            # the game's flag: Le Mans Ultimate only


# -- the radio -------------------------------------------------------------------------------------

def rcar(i, frac, laps=5, cls="GT3", in_pit=False):
    return CarSnap(id=i, number=str(i), driver="", cls=cls, place=i, laps=laps, lap_frac=frac % 1.0,
                   x=0.0, y=0.0, speed_kph=200.0, in_pit=in_pit)


def rsnap(t, cars):
    return Snapshot(elapsed_s=t, time_left_s=3600, flag="green", yellow_sectors=[False] * 3, cars=cars,
                    player_id=1, fuel_l=50, fuel_capacity_l=100, energy_pct=None, track_name="Test",
                    track_length_m=LENGTH, tyre_tread_pct=[90] * 4, tyre_compound="Medium", extra={})


def rstate(t, race=True, rivals=None, cars=(), class_pace=None, laps=5):
    return {"session": {"elapsed_s": t, "race": race, "finished": False},
            "player": {"id": 1, "lap": laps + 1, "laps_done": laps, "place": 2, "class_place": 2,
                       "in_pit": False, "finished": False, "avg_lap_s": 110.0},
            "tyres": {"tread_pct": [90] * 4}, "rivals": rivals or {}, "cars": list(cars),
            "class_pace": class_pace}


class ClassPaceCallTests(unittest.TestCase):
    def laps(self, radio, n, off=lambda lap: 0.3, race=True):
        """`n` clean laps of 110 s; the class pace off by `off(lap)`. Every call heard, with its lap."""
        log, heard, t = [], [], 100.0
        radio.update(rsnap(t, [rcar(1, 0.0, laps=0), rcar(2, 0.5, laps=0)]), rstate(t, race, laps=0), log)
        for lap in range(1, n + 1):
            log.append({"lap": lap, "lap_time_s": 110.0, "clean": True, "pitted": False})
            cp = {"off_s": off(lap), "fastest_number": "2"}
            for k in range(0, 100, 2):
                t += 2.0
                radio.update(rsnap(t, [rcar(1, k / 100, laps=lap), rcar(2, k / 100 + 0.5, laps=lap)]),
                             rstate(t, race, class_pace=cp, laps=lap), log)
                heard += [(lap, str(c)) for c in radio.calls]
        return [(lap, w) for lap, w in heard if w.startswith("Class pace")]

    def test_every_five_laps_at_most_and_the_same_words_after_ten(self):
        self.assertEqual(self.laps(Radio(), 15),
                         [(4, "Class pace: you're 0.3 off the fastest."), (14, "Class pace: you're 0.3 off the fastest.")])
        # New words every five laps (never on a stint pace call's line: laps 5, 10, 15 of the stint).
        heard = self.laps(Radio(), 15, off=lambda lap: 0.1 * lap)
        self.assertEqual([lap for lap, _ in heard], [4, 9, 14])
        self.assertEqual(heard[1][1], "Class pace: you're 0.9 off the fastest.")

    def test_never_on_a_stint_pace_lap(self):
        # The class picture only from lap 5, the stint's fifth lap (the stint pace call's): lap 6.
        heard = self.laps(Radio(), 7, off=lambda lap: 0.3 if lap >= 5 else None)
        self.assertEqual([lap for lap, _ in heard], [6])

    def test_not_outside_a_race_nor_with_the_pace_calls_off(self):
        self.assertEqual(self.laps(Radio(), 10, race=False), [])
        self.assertEqual(self.laps(Radio(pace_calls=False), 10), [])

    def test_the_pace_key_says_it(self):
        log = [{"lap": n, "lap_time_s": 110.0, "clean": True, "pitted": False} for n in range(1, 6)]
        words, figs = pace_report(log, race=True, class_pace={"off_s": -0.24, "fastest_number": "2"})
        self.assertTrue(words.endswith("Class pace: you're the fastest, by 0.2."), words)
        self.assertEqual(figs["class_pace"]["off_s"], -0.24)
        self.assertNotIn("Class pace", pace_report(log, race=False, class_pace={"off_s": 0.3})[0])


class FastestInClassTests(unittest.TestCase):
    def line(self, others_best, race=True, lap_s=109.34):
        r = Radio()
        log = [{"lap": n, "lap_time_s": 110.0, "clean": True, "pitted": False} for n in range(1, 4)]
        cars = [{"id": 1, "cls": "GT3", "best_lap_s": 109.34}, {"id": 3, "cls": "LMP2", "best_lap_s": 100.0}] + \
            [{"id": 2 + 10 * k, "cls": "GT3", "best_lap_s": b} for k, b in enumerate(others_best)]
        r.update(rsnap(100, [rcar(1, 0.98), rcar(2, 0.5)]), rstate(100, race, cars=cars), log)
        log.append({"lap": 4, "lap_time_s": lap_s, "clean": True, "pitted": False})
        r.update(rsnap(101, [rcar(1, 0.01), rcar(2, 0.51)]), rstate(101, race, cars=cars), log)
        return [str(c) for c in r.calls if c.tag == "lap_time"]

    def test_a_lap_quicker_than_every_other_class_car(self):
        self.assertEqual(self.line([109.6, 110.2]), ["Lap 1:49.3, fastest lap in class."])
        self.assertEqual(self.line([109.6, 109.2]), ["Lap 1:49.3, best lap."])      # car 12 has been quicker
        self.assertEqual(self.line([109.6], race=False), ["Lap 1:49.3, best lap."])  # a race only
        self.assertEqual(self.line([]), ["Lap 1:49.3, best lap."])                  # nobody else with a lap
        self.assertEqual(self.line([109.6], lap_s=110.4), ["Lap 1:50.4."])          # not even the player's best
        # Quicker than every other class car's best, but not than the player's own laps before it.
        self.assertEqual(self.line([111.0], lap_s=110.4), ["Lap 1:50.4."])

    def test_the_words(self):
        clean = {"lap_time_s": 109.34, "clean": True}
        self.assertEqual(lap_words(clean, [], None, False, False, None, 110.0, variant="average",
                                   fastest_in_class=True), "Lap 1:49.3, fastest lap in class.")
        self.assertEqual(lap_words(dict(clean, clean=False), [], None, False, False, None, 110.0,
                                   variant="average", fastest_in_class=True), "Lap 1:49.3.")


class TrendCallTests(unittest.TestCase):
    def run_radio(self, gap, until=300.0, side="ahead", number=lambda t: "2", close=lambda t: False,
                  radio=None, in_pit=lambda t: False, start=100.0, laps=5, more=None):
        """Every half second for `until` s: the gap on `side` is `gap(t)`; `number`, `close` (a car
        alongside) and `in_pit` (the rival in the pit lane) by the same time t from the start. Every
        call heard: (t, words, tag)."""
        r = radio or Radio()
        heard, t = [], start
        while t < start + until:
            rel = t - start
            frac = (rel / 110.0) % 1.0
            them = frac + (0.0005 if close(rel) else 0.5)
            riv = {side: {"number": number(rel), "gap_s": round(gap(rel), 1), "laps_apart": 0,
                          "gap_from": "estimate", "in_pit": in_pit(rel), "closing_s_per_lap": None}}
            st = rstate(t, rivals=riv, laps=laps)
            if more:
                st.update(more(rel))
            r.update(rsnap(t, [rcar(1, frac, laps=laps), rcar(2, them, laps=laps)]), st, [])
            heard += [(t - start, str(c), c.tag) for c in r.calls]
            t += 0.5
        return r, heard

    def test_said_once_when_steady_and_not_again_for_a_while(self):
        r, heard = self.run_radio(lambda t: 4.0 - 0.004 * t)                # 0.44 s a lap
        self.assertEqual(len(heard), 1, heard)                              # (not again for 3 minutes)
        at, words, tag = heard[0]
        self.assertEqual(tag, "trend")
        self.assertRegex(words, r"^Closing 0\.4 a lap on the car ahead, gap 3\.\d\.$")
        self.assertGreaterEqual(at, 110.0 + racepace.SMOOTH_S + racepace.HOLD_S - 1)
        self.assertTrue(r.state["trend"]["ahead"]["steady"])
        self.assertAlmostEqual(r.state["trend"]["ahead"]["closing_s_per_lap"], 0.44, delta=0.06)   # (gaps in tenths)
        # ... and again after them, with the figures of then.
        _, heard = self.run_radio(lambda t: 4.0 - 0.004 * t, until=330.0)
        self.assertEqual(len(heard), 2, heard)
        self.assertGreaterEqual(heard[1][0] - heard[0][0], 180.0)
        # Behind, dropping back.
        _, heard = self.run_radio(lambda t: 1.5 + 0.004 * t, side="behind")
        self.assertEqual([w for _, w, _ in heard], ["Pulling away from the car behind, 0.4 a lap, gap 2.0."])

    def test_not_for_a_gap_that_only_breathes_nor_out_of_reach(self):
        _, heard = self.run_radio(lambda t: 3.0 + 0.3 * math.sin(2 * math.pi * t / 110.0))
        self.assertEqual(heard, [])
        _, heard = self.run_radio(lambda t: 12.0 - 0.004 * t)               # over 10 s ahead
        self.assertEqual(heard, [])
        _, heard = self.run_radio(lambda t: 7.0 - 0.004 * t, side="behind")  # over 5 s behind
        self.assertEqual(heard, [])
        _, heard = self.run_radio(lambda t: 4.0 - 0.004 * t, radio=Radio(gap_calls=False))
        self.assertEqual(heard, [])
        _, heard = self.run_radio(lambda t: 4.0 - 0.004 * t, in_pit=lambda t: 120 < t < 130)
        self.assertEqual(len(heard), 1, heard)              # the pit lane starts it again: a lap and the hold more
        self.assertGreaterEqual(heard[0][0], 130.0 + 110.0 + racepace.SMOOTH_S + racepace.HOLD_S - 1)

    def test_not_early_in_the_race_with_a_stop_near_or_after_the_gaps(self):
        closing = lambda t: 4.0 - 0.004 * t                                 # noqa: E731
        _, heard = self.run_radio(closing, laps=0)                          # the race's opening laps
        self.assertEqual(heard, [])
        _, heard = self.run_radio(closing, more=lambda t: {"next_stop": {"phase": "run", "laps_until": 1}})
        self.assertEqual(heard, [])                                         # "Box next lap." is due
        # The lap call has just said the gaps: not within 30 s of it.
        r = Radio()
        r._gaps_said_at = 100.0 + 125.0
        _, heard = self.run_radio(closing, radio=r)
        self.assertEqual(len(heard), 1, heard)
        self.assertGreaterEqual(heard[0][0], 125.0 + 30.0)

    def test_it_waits_for_a_car_close_and_goes_with_another_car(self):
        # A car alongside when it is due: held, said once the road clears.
        _, heard = self.run_radio(lambda t: 4.0 - 0.004 * t, close=lambda t: 128 < t < 140)
        self.assertEqual(len(heard), 1, heard)
        self.assertGreaterEqual(heard[0][0], 140.0)
        # Another car on that side: a lap of its own first.
        _, heard = self.run_radio(lambda t: 4.0 - 0.004 * t, number=lambda t: "2" if t < 200 else "9")
        self.assertEqual([round(a) for a, _, _ in heard], [round(110.0 + racepace.SMOOTH_S + racepace.HOLD_S)])
        # ... and a call held for a car close is dropped when another car takes that side meanwhile.
        _, heard = self.run_radio(lambda t: 4.0 - 0.004 * t, close=lambda t: 125 < t < 150,
                                  number=lambda t: "2" if t < 140 else "9", until=265.0)
        self.assertEqual(heard, [])                                         # (car 9's own comes at 274)


class PageTests(unittest.TestCase):
    def test_main_shows_the_race_pace_the_class_pace_and_a_steady_trend(self):
        main = (ROOT / "race_engineer" / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn(">Pace</th>", main)
        self.assertIn("lapTime(c.pace_s)", main)
        self.assertIn("r[k].pace_s == null ? ''", main)
        self.assertIn("const cp = s.class_pace;", main)
        self.assertIn("trend[k] && trend[k].steady", main)


if __name__ == "__main__":
    unittest.main()
