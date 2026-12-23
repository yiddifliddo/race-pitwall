"""Laps the game does not count (lapcount.py: Le Mans Ultimate's mCountLapFlag, the second word on lap
validity beside mLapInvalidated): the watch itself, the Le Mans Ultimate reader, and every place a lap
not counted is kept out of (the engineer's clean laps, lap times and lap log, every car's pace, the
timing table's sector bests, the compound book, the crossover, the stints, the radio's laps against the
car ahead, the traffic's lap time). No game, no server, no sound."""
import math
import os
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer import lmu_source as lmu  # noqa: E402
from race_engineer.compounds import CompoundBook  # noqa: E402
from race_engineer.crossover import Crossover  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.lapcount import CountedLaps, flag_value  # noqa: E402
from race_engineer.model import CarSnap, Snapshot  # noqa: E402
from race_engineer.radio import Radio  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402
from race_engineer.traffic import Traffic  # noqa: E402
from race_engineer.undercut import Stints  # noqa: E402

try:
    from test_lmu_source import FakeGame  # noqa: E402
except ImportError:                                    # run from the project folder
    from tests.test_lmu_source import FakeGame  # noqa: E402


def drive(counter, car_id, steps):
    """Feed (laps, flag, in_pit, last, best) steps; returns each step's (lap_counts, last_lap_counts, best)."""
    return [counter.feed(car_id, *s) for s in steps]


class WatchTests(unittest.TestCase):
    def test_a_lap_at_count_all_the_way_counts(self):
        got = drive(CountedLaps(), 1, [(3, 2, False, 100.0, 99.0), (3, 2, False, 100.0, 99.0),
                                      (4, 2, False, 99.5, 99.0)])
        # The first lap seen is not seen from its start: it is never known to count.
        self.assertEqual([g[:2] for g in got], [(True, None), (True, None), (True, None)])
        got = drive(CountedLaps(), 1, [(3, 2, False, 100.0, 99.0), (4, 2, False, 99.5, 99.0),
                                      (4, 2, False, 99.5, 99.0), (5, 2, False, 99.8, 99.0)])
        self.assertEqual([g[:2] for g in got], [(True, None), (True, None), (True, None), (True, True)])

    def test_the_flag_dropping_on_the_lap_marks_it_to_the_line(self):
        got = drive(CountedLaps(), 1, [(3, 2, False, 100.0, 99.0), (4, 2, False, 99.5, 99.0),
                                      (4, 0, False, 99.5, 99.0), (4, 2, False, 99.5, 99.0),   # stays marked
                                      (5, 2, False, 98.0, 99.0), (5, 2, False, 98.0, 99.0),
                                      (6, 2, False, 99.1, 99.0)])
        self.assertEqual([g[:2] for g in got],
                         [(True, None), (True, None), (False, None), (False, None),
                          (True, False), (True, False), (True, True)])
        # "Count the lap but not the time" (1) does not count for pace either.
        got = drive(CountedLaps(), 1, [(3, 2, False, 100.0, 99.0), (4, 2, False, 99.5, 99.0),
                                      (4, 1, False, 99.5, 99.0), (5, 1, False, 98.0, 99.0)])
        self.assertEqual(got[-1][1], False)

    def test_a_flag_carried_over_the_line_belongs_to_the_lap_before(self):
        # Lap 5 is marked; the first update of lap 6 still shows the flag down, then it is back at 2.
        got = drive(CountedLaps(), 1, [(4, 2, False, 100.0, 99.0), (4, 0, False, 100.0, 99.0),
                                      (5, 0, False, 98.0, 99.0), (5, 2, False, 98.0, 99.0),
                                      (6, 2, False, 99.4, 99.0)])
        self.assertEqual([g[:2] for g in got],
                         [(True, None), (False, None), (None, False), (True, False), (True, True)])

    def test_out_laps_and_in_laps_are_left_aside(self):
        # The out-lap: it began in the pit lane, the flag down then up then down on it.
        got = drive(CountedLaps(), 1, [(3, 2, False, 100.0, 99.0), (4, 0, True, 140.0, 99.0),
                                      (4, 0, False, 140.0, 99.0), (4, 2, False, 140.0, 99.0),
                                      (4, 0, False, 140.0, 99.0), (5, 2, False, 120.0, 99.0)])
        self.assertEqual([g[:2] for g in got[1:]], [(None, None)] * 4 + [(True, None)])
        # The in-lap: at 2, the flag down, then into the pit lane before the line.
        got = drive(CountedLaps(), 1, [(3, 2, False, 100.0, 99.0), (4, 2, False, 100.0, 99.0),
                                      (4, 0, False, 100.0, 99.0), (4, 0, True, 100.0, 99.0),
                                      (5, 0, True, 130.0, 99.0)])
        self.assertEqual([g[:2] for g in got[1:]], [(True, None), (False, None), (None, None), (None, None)])

    def test_never_at_count_or_laps_missed_is_not_known(self):
        got = drive(CountedLaps(), 1, [(3, 2, False, 100.0, 99.0), (4, 1, False, 100.0, 99.0),
                                      (5, 1, False, 100.0, 99.0)])
        self.assertEqual([g[:2] for g in got[1:]], [(None, None), (None, None)])
        got = drive(CountedLaps(), 1, [(3, 2, False, 100.0, 99.0), (4, 2, False, 100.0, 99.0),
                                      (4, 0, False, 100.0, 99.0), (6, 2, False, 100.0, 99.0)])
        self.assertEqual(got[-1][1], None)              # two laps at once: which one was cut is not known
        # The first lap seen, marked after being seen at 2: known not to count.
        got = drive(CountedLaps(), 1, [(3, 2, False, 100.0, 99.0), (3, 0, False, 100.0, 99.0),
                                      (4, 2, False, 98.0, 99.0)])
        self.assertEqual(got[-1][1], False)

    def test_flag_values(self):
        self.assertEqual([flag_value(v) for v in (0, 1, 2, 3, 255, None, True, "x", 2.0)],
                         [0, 1, 2, None, None, None, None, None, 2])
        # A value the game does not give says nothing: the lap stays as it was.
        got = drive(CountedLaps(), 1, [(3, 2, False, 100.0, 99.0), (4, 2, False, 100.0, 99.0),
                                      (4, 200, False, 100.0, 99.0), (5, 2, False, 99.0, 99.0)])
        self.assertEqual(got[-1][1], True)

    def test_a_best_lap_the_game_did_not_count_is_left_out(self):
        c = CountedLaps()
        drive(c, 1, [(3, 2, False, 100.0, 99.0), (4, 2, False, 99.5, 99.0), (5, 2, False, 98.8, 98.8)])
        # Lap 6 cut, 97.1 s, and the game's best taken to it: the best is 98.8 (the counted one before).
        got = drive(c, 1, [(5, 0, False, 98.8, 98.8), (6, 2, False, 97.1, 97.1), (6, 2, False, 97.1, 97.1)])
        self.assertEqual([g[2] for g in got], [98.8, 98.8, 98.8])
        # A quicker counted lap after it: the game's best again.
        got = drive(c, 1, [(7, 2, False, 96.9, 96.9)])
        self.assertEqual(got[-1][2], 96.9)
        # With no counted lap and no best before it, there is none.
        c = CountedLaps()
        got = drive(c, 2, [(1, 2, False, None, None), (1, 0, False, None, None), (2, 2, False, 97.0, 97.0)])
        self.assertEqual(got[-1][2], None)
        # A best the game kept that is not the cut lap is the game's, untouched.
        c = CountedLaps()
        got = drive(c, 3, [(3, 2, False, 100.0, 99.0), (3, 0, False, 100.0, 99.0), (4, 2, False, 97.0, 99.0)])
        self.assertEqual(got[-1][1:], (False, 99.0))

    def test_the_laps_seen_counted_stand_in_when_the_game_gave_no_best_before(self):
        # No best from the game while two laps counted (98.0, 98.4), then a cut lap of 97.0 that the
        # game takes as its best: the best used is the quickest lap seen counted.
        c = CountedLaps()
        drive(c, 1, [(3, 2, False, 100.0, None), (4, 2, False, 99.0, None), (5, 2, False, 98.0, None),
                     (6, 2, False, 98.4, None), (6, 0, False, 98.4, None)])
        got = c.feed(1, 7, 2, False, 97.0, 97.0)
        self.assertEqual(got, (True, False, 98.0))

    def test_reset(self):
        c = CountedLaps()
        drive(c, 1, [(3, 2, False, 100.0, 99.0), (3, 0, False, 100.0, 99.0)])
        c.reset()
        self.assertEqual(c.feed(1, 4, 2, False, 98.0, 98.0), (True, None, 98.0))


class LmuReaderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.game = FakeGame(f"RaceEngineerCountTest_{os.getpid()}_{id(self)}")
        self.addCleanup(self.game.close)
        self.me, self.tele = self.game.add_car(7, b"Test Driver", b"McLaren Custom Team 2025 #397", b"GT3", 2,
                                               player=True)
        self.other, _ = self.game.add_car(3, b"A Rival", b"Toyota Gazoo Racing 2025 #8:LM", b"Hyper", 1)
        self.tele.mFuel, self.tele.mFuelCapacity, self.tele.mVirtualEnergy = 60.0, 100.0, 0.80
        self.tele.mFrontTireCompoundName = self.tele.mRearTireCompoundName = b"Medium"
        self.game.place_car(self.me, 600.0, 3)
        self.game.place_car(self.other, 900.0, 3)
        self.src = lmu.LmuSource(cache_dir=self.tmp.name, map_name=self.game.name, web_api_port=None)

    def poll(self, et):
        self.game.publish(et)
        s = self.src.poll()
        return s, {c.id: c for c in s.cars}

    def test_every_cars_count_lap_flag_and_best_lap(self):
        for v in (self.me, self.other):
            v.mCountLapFlag, v.mLastLapTime, v.mBestLapTime = 2, 100.0, 99.0
        _, cars = self.poll(500.0)
        self.assertEqual((cars[7].lap_counts, cars[7].last_lap_counts), (True, None))
        self.game.place_car(self.other, 50.0, 4)       # a whole lap seen from here
        _, cars = self.poll(501.0)
        self.other.mCountLapFlag = 0                    # cut on lap 5
        self.me.mCountLapFlag = 1                       # the player's lap: counted, its time not
        s, cars = self.poll(502.0)
        self.assertEqual((cars[3].lap_counts, cars[7].lap_counts), (False, False))
        self.assertFalse(s.extra["lap_invalid"])        # mLapInvalidated is its own flag, kept as it was
        # The line: the rival's lap 5, 97.0 s, not counted, and the game's best taken to it.
        self.game.place_car(self.other, 30.0, 5)
        self.other.mCountLapFlag, self.other.mLastLapTime, self.other.mBestLapTime = 2, 97.0, 97.0
        _, cars = self.poll(503.0)
        self.assertEqual((cars[3].lap_counts, cars[3].last_lap_counts, cars[3].best_lap_s), (True, False, 99.0))
        self.assertEqual(cars[3].last_lap_s, 97.0)      # its time stays on the screens: the game drove it
        # A new session: nothing carried over.
        self.game.data.scoring.scoringInfo.mSession = 1
        _, cars = self.poll(504.0)
        self.assertEqual((cars[3].last_lap_counts, cars[3].best_lap_s), (None, 97.0))

    def test_the_pit_lane_leaves_the_flag_aside(self):
        self.me.mCountLapFlag = 0
        self.me.mInPits = True
        _, cars = self.poll(500.0)
        self.assertIsNone(cars[7].lap_counts)


def car(car_id, place, laps, frac, *, last=None, best=None, cls="LMGT3", in_pit=False, speed=200.0, **kw):
    return CarSnap(id=car_id, number=str(car_id), driver="", cls=cls, place=place, laps=laps, lap_frac=frac,
                   x=0.0, y=0.0, speed_kph=speed, in_pit=in_pit, last_lap_s=last,
                   best_lap_s=best if best is not None else last, **kw)


def update(eng, et, cars, **extra):
    return eng.update(Snapshot(
        elapsed_s=et, time_left_s=3600.0 - et, flag="green", yellow_sectors=[False] * 3, cars=cars, player_id=1,
        fuel_l=60.0, fuel_capacity_l=100.0, energy_pct=None, track_name="Test Ring", track_length_m=5000.0,
        extra=extra))


class EngineerTests(unittest.TestCase):
    def test_the_players_laps_by_either_flag(self):
        """Lap 3 cut (the count-lap flag down half way round), lap 5 with the lap-invalid flag set half
        way round: neither is a clean lap, a lap time or a lap the keys count; the lap log says which
        flag said so, side by side."""
        sim = Simulator(race_minutes=20, seed=3)
        eng = Engineer(log_dir=None)
        counter = CountedLaps()
        while not sim.finished and len(eng.lap_log) < 7:
            sim.step(0.25)
            snap = sim.snapshot()
            cars = []
            for c in snap.cars:
                flag = 0 if c.id == snap.player_id and c.laps == 2 and c.lap_frac > 0.5 else 2
                now, last, best = counter.feed(c.id, c.laps, flag, c.in_pit, c.last_lap_s, c.best_lap_s)
                cars.append(replace(c, lap_counts=now, last_lap_counts=last, best_lap_s=best))
            me = next(c for c in cars if c.id == snap.player_id)
            invalid = me.laps == 4 and 0.4 < me.lap_frac < 0.6
            eng.update(replace(snap, cars=cars, extra={**snap.extra, "lap_invalid": invalid}))
        rows = {e["lap"]: e for e in eng.lap_log}
        marks = lambda r: (r.get("invalid"), r.get("invalid_from"), r["clean"], r["counted"])
        self.assertEqual(marks(rows[3]), (True, ["count_lap_flag"], False, False))
        self.assertEqual(marks(rows[5]), (True, ["lap_invalidated"], False, True))
        for n in (4, 6):
            self.assertEqual((rows[n].get("invalid"), rows[n]["counted"]), (None, True), n)
        self.assertNotIn("counted", rows[1])            # the first lap seen: not known
        clean = [e["lap_time_s"] for e in eng.lap_log if e["clean"]]
        self.assertEqual([round(t, 3) for t in eng.lap_times], clean)
        self.assertNotIn(rows[3]["lap_time_s"], [round(t, 3) for t in eng.lap_times])
        self.assertNotIn(rows[5]["lap_time_s"], [round(t, 3) for t in eng.lap_times])
        # The cut lap is no lap to measure the pit lane against, and its sector 3 (after the cut) is
        # no sector best; the counted lap after it gives its sector 3.
        self.assertIn(3, eng._spoiled_laps)
        self.assertNotIn(rows[3]["sectors_s"][2], [round(t, 3) for t in eng.sectors.times[2]])
        self.assertIn(rows[4]["sectors_s"][2], [round(t, 3) for t in eng.sectors.times[2]])

    def test_a_lap_not_counted_is_no_clean_lap_even_flagged_only_at_the_line(self):
        eng = Engineer(log_dir=None)
        for et, laps, frac, last, counts in ((0.0, 2, 0.9, 100.0, None), (10.0, 3, 0.0, 100.0, None),
                                             (60.0, 3, 0.5, 100.0, None), (110.0, 4, 0.0, 99.0, False)):
            update(eng, et, [car(1, 1, laps, frac, last=last, last_lap_counts=counts),
                             car(2, 2, laps, 0.1, last=101.0)])
        row = eng.lap_log[-1]
        self.assertEqual((row["lap"], row["invalid_from"], row["clean"], row["counted"]),
                         (4, ["count_lap_flag"], False, False))

    def test_a_cut_before_the_pit_entry_stays_on_the_in_lap(self):
        """The count-lap flag down on the lap, then into the pit lane: the watch has no verdict for an
        in-lap, but the lap log keeps what was seen on it (as CrewChief keeps a lap marked)."""
        eng = Engineer(log_dir=None)
        for et, laps, frac, counts, pit in ((0.0, 2, 0.9, None, False), (10.0, 3, 0.0, None, False),
                                            (40.0, 3, 0.3, True, False), (60.0, 3, 0.5, False, False),
                                            (95.0, 3, 0.95, None, True), (110.0, 4, 0.0, None, True)):
            update(eng, et, [car(1, 1, laps, frac, last=100.0, in_pit=pit, lap_counts=counts),
                             car(2, 2, laps, 0.1, last=101.0)])
        row = eng.lap_log[-1]
        self.assertEqual((row["lap"], row["invalid_from"], row["clean"], row["pitted"]),
                         (4, ["count_lap_flag"], False, True))
        self.assertNotIn("counted", row)

    def test_another_cars_lap_not_counted_is_not_its_pace(self):
        eng = Engineer(log_dir=None)
        update(eng, 0.0, [car(1, 1, 4, 0.0, last=100.0), car(2, 2, 3, 0.9, last=106.0, best=104.6)])
        update(eng, 105.0, [car(1, 1, 5, 0.0, last=100.0), car(2, 2, 4, 0.9, last=105.0, best=104.6)])
        update(eng, 205.0, [car(1, 1, 6, 0.0, last=100.0),
                            car(2, 2, 5, 0.9, last=101.0, best=104.6, last_lap_counts=False)])
        state = update(eng, 310.0, [car(1, 1, 7, 0.0, last=100.0), car(2, 2, 6, 0.9, last=105.4, best=104.6)])
        self.assertEqual(eng.rival_laps.times(2), [105.0, 105.4])
        row = next(c for c in state["cars"] if c["id"] == 2)
        self.assertIs(row["last_lap_counts"], None)

    def test_no_sector_best_from_a_lap_not_counted(self):
        eng = Engineer(log_dir=None)
        even = (30.0, 35.0, 35.0)
        s = update(eng, 0.0, [car(1, 1, 4, 0.1, last=100.0), car(2, 2, 4, 0.1, last=100.0, last_sectors=even)])
        self.assertEqual(next(c for c in s["cars"] if c["id"] == 2)["sector_flags"], ["best", "best", "best"])
        s = update(eng, 100.0, [car(1, 1, 5, 0.1, last=100.0),
                                car(2, 2, 5, 0.1, last=97.0, last_sectors=(30.0, 32.0, 35.0), last_lap_counts=False)])
        row = next(c for c in s["cars"] if c["id"] == 2)
        self.assertEqual((row["sector_flags"], row["last_lap_counts"]), (None, False))
        self.assertEqual(eng._best_sectors[2], [30.0, 35.0, 35.0])
        # A car whose only lap was not counted has no bests at all.
        s = update(eng, 101.0, [car(1, 1, 5, 0.1, last=100.0), car(2, 2, 5, 0.1, last=100.0, last_sectors=even),
                                car(3, 3, 5, 0.1, last=96.0, last_sectors=(29.0, 32.0, 35.0), last_lap_counts=False)])
        self.assertNotIn(3, eng._best_sectors)
        self.assertEqual(next(c for c in s["cars"] if c["id"] == 2)["sector_flags"], ["best", "best", "best"])
        # A car with bests of its own, in a class with bests, on a lap not counted: no colours either.
        s = update(eng, 102.0, [car(1, 1, 5, 0.1, last=100.0), car(2, 2, 5, 0.1, last=100.0, last_sectors=even),
                                car(4, 4, 5, 0.1, last=101.0, last_sectors=(31.0, 35.0, 35.0))])
        self.assertEqual(next(c for c in s["cars"] if c["id"] == 4)["sector_flags"], ["pb", "best", "best"])
        s = update(eng, 103.0, [car(1, 1, 5, 0.1, last=100.0), car(2, 2, 5, 0.1, last=100.0, last_sectors=even),
                                car(4, 4, 6, 0.1, last=99.0, last_sectors=(29.0, 35.0, 35.0), last_lap_counts=False)])
        self.assertIsNone(next(c for c in s["cars"] if c["id"] == 4)["sector_flags"])
        self.assertEqual(eng._best_sectors[4], [31.0, 35.0, 35.0])


class PaceKeeperTests(unittest.TestCase):
    def test_the_compound_book(self):
        book = CompoundBook()
        book._note_lap(0.0, car(2, 2, 2, 0.9, last=100.0), False, 10.0)
        book._note_lap(50.0, car(2, 2, 3, 0.0, last=100.0), False, 10.0)     # (the first lap seen: not whole)
        book._note_lap(100.0, car(2, 2, 4, 0.0, last=100.5), False, 10.0)
        book._note_lap(200.0, car(2, 2, 5, 0.0, last=98.0, last_lap_counts=False), False, 10.0)
        book._note_lap(300.0, car(2, 2, 6, 0.0, last=100.2), False, 10.0)
        self.assertEqual([t for _, t, _ in book._recent[2]], [100.5, 100.2])

    def test_the_stints(self):
        st = Stints()
        for laps, last, counts in ((2, 100.0, None), (3, 100.0, None), (4, 100.0, True), (4, 100.0, True),
                                   (5, 97.0, False), (6, 100.3, True)):
            st.update([car(2, 2, laps, 0.0, last=last, last_lap_counts=counts)], False, 10.0, now_s=laps * 100.0)
        self.assertEqual([t for _, t in st.cars[2].clean], [100.0, 100.3])

    def test_the_radio_laps_against_the_car_ahead(self):
        r = Radio()
        cars = lambda laps, last, counts: Snapshot(
            elapsed_s=laps * 100.0, time_left_s=3600, flag="green", yellow_sectors=[False] * 3,
            cars=[car(1, 1, 5, 0.1), car(2, 2, laps, 0.2, last=last, best=99.0, last_lap_counts=counts)],
            player_id=1, fuel_l=50, fuel_capacity_l=100, energy_pct=None, track_name="Test", track_length_m=5000.0)
        for laps, last, counts in ((19, 100.0, None), (20, 100.0, True), (21, 97.0, False), (22, 100.2, True)):
            r.note_laps(cars(laps, last, counts))
        self.assertEqual([(x["lap"], x["lap_time_s"]) for x in r.rival_laps.laps(2)], [(20, 100.0), (22, 100.2)])

    def test_the_traffic_lap_time(self):
        self.assertEqual(Traffic._lap_s(car(2, 2, 5, 0.0, last=100.0, best=101.0), {}, {}), 100.0)
        cut = car(2, 2, 5, 0.0, last=100.0, best=101.0, last_lap_counts=False)
        self.assertEqual(Traffic._lap_s(cut, {}, {}), 101.0)

    def test_the_crossover(self):
        book = {2: SimpleNamespace(cat="dry", src="game")}
        me = car(1, 1, 5, 0.0)

        def run(cut: bool, verdict: bool = True):
            x = Crossover()
            steps = [(2, 0.95, None, None, None), (3, 0.01, None, None, None), (3, 0.40, (30.0,), None, None),
                     # The cut seen on the update sector 2 is done: that sector is not taken either.
                     (3, 0.50, (30.0,), None, True), (3, 0.80, (30.0, 35.0), None, False if cut else True),
                     (4, 0.01, None, (30.0, 35.0, 35.0), None)]
            for i, (laps, frac, cur, last_sec, counts) in enumerate(steps):
                last_counts = ((False if cut else True) if verdict else None) if laps == 4 else None
                c = car(2, 2, laps, frac, last=100.0, cur_sectors=cur, last_sectors=last_sec,
                        lap_counts=counts, last_lap_counts=last_counts)
                x.note(float(i), [me, c], me, book=book)
            return sorted(s.kind for s in x.samples if s.car == 2)

        self.assertEqual(run(False), ["lap", "s1", "s2", "s3"])
        self.assertEqual(run(True), ["s1"])             # sector 1 was done before the cut
        # The cut seen on the lap with no verdict at the line (not known): the rest of the lap is still
        # not taken.
        self.assertEqual(run(True, verdict=False), ["s1"])

        # Not counted by the verdict at the line alone: neither the lap nor its last sector is taken.
        x = Crossover()
        for i, (laps, frac, cur, last_sec, last_counts) in enumerate(
                [(2, 0.95, None, None, None), (3, 0.01, None, None, None), (3, 0.40, (30.0,), None, None),
                 (3, 0.80, (30.0, 35.0), None, None), (4, 0.01, None, (30.0, 35.0, 35.0), False)]):
            x.note(float(i), [me, car(2, 2, laps, frac, last=100.0, cur_sectors=cur, last_sectors=last_sec,
                                      lap_counts=True, last_lap_counts=last_counts)], me, book=book)
        self.assertEqual(sorted(s.kind for s in x.samples if s.car == 2), ["s1", "s2"])


if __name__ == "__main__":
    unittest.main()
