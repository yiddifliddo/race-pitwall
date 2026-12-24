"""iRacing: the grid, the end of practice and qualifying, and the white flag (iracing_source.grid_order,
IracingSource._places, _race_clock, lapcount.ClockLap, racelength's white-flag rule; the ideas are
CrewChief V4's, the code our own).

The grid: before the green the places were the car index order (iRacing's CarIdxPosition is 0 then).
Now a race takes its places from the qualifying results (the session text's QualifyResultsInfo:
Position, and ClassPosition within each class) until the leader starts lap 1 (CarIdxLap 1 or more for a
car, once racing; a build without CarIdxLap: the green), then from the road with the grid as the
tie-break.

Practice and qualifying: the chequered flag no longer ends the session while the lap in progress as the
clock ran out still counts. It is over once that lap is done at the line (that update still counts it),
the car is in the pits, or at the cool-down. A race is as it was.

The white flag: a timed iRacing race ends at the leader's first crossing after the white flag, which
can be a lap after the first crossing after the clock. The reader sends the White bit and the leader's
laps at the flag; the race length allows for the extra lap until the white flag is out and never takes
the race as over because the clock ran out; a clock set going again at the white flag or at 0 adds
nothing. Le Mans Ultimate and the simulator are as they were.

Run against the stand-in for iRacing's shared memory (test_iracing_source.FakeIracing): never a real
game, and nothing is played or written (no log folder, a temporary map folder)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from race_engineer import iracing_source as ir  # noqa: E402
from race_engineer import lapcount  # noqa: E402
from race_engineer import lmu_source  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.racelength import WHITE_EXTRA_S, RaceLength, Runner  # noqa: E402

from test_iracing_source import LENGTH, VARS, FakeIracing, driver, session_doc, to_yaml  # noqa: E402

SPEED = 50.0                 # m/s: a 120 s lap of the stand-in's 6 km track


class _Stand(unittest.TestCase):
    """The stand-in: the player's car 7 (GT3), car 3 (GTP), and the cars a test adds."""
    made = 0
    variables = VARS

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        _Stand.made += 1
        self.game = FakeIracing(f"RaceEngineerTest_iRacing_end_{os.getpid()}_{_Stand.made}", self.variables)
        self.addCleanup(self.game.close)
        self.drivers = [driver(0, "Pace Car", 0, cls="", screen="Safety Car", class_id=11, pace=1),
                        driver(7, "Test Driver", 42), driver(3, "A Rival", 8, cls="GTP", screen="Porsche 963",
                                                              class_id=4029)]
        self.grid = None
        self.doc_kw = {}
        self.info()
        self.game.values.update(
            SessionTime=500.0, SessionNum=2, SessionState=4, SessionFlags=0x4, SessionUniqueID=1,
            SessionTimeRemain=3100.0, SessionLapsTotal=32767, SessionLapsRemainEx=32767, PlayerCarIdx=7,
            IsOnTrack=True, FuelLevel=60.0, Speed=SPEED, PlayerTrackSurface=3, PlayerTireCompound=0,
            TireSetsAvailable=255, LFTiresAvailable=255, RFTiresAvailable=255, LRTiresAvailable=255,
            RRTiresAvailable=255, WeekendName="Test weekend")
        for w in ("LF", "RF", "LR", "RR"):
            for s in "LMR":
                self.game.values[f"{w}wear{s}"] = 0.95
        self.place(7, 600.0, 3)
        self.place(3, 900.0, 3)
        self.src = ir.IracingSource(cache_dir=self.tmp.name, map_name=self.game.name)
        self.t = 500.0

    def info(self, grid=None, **kw):
        """The session text; `grid`: the QualifyResultsInfo rows (Position, ClassPosition, CarIdx)."""
        if grid is not None:
            self.grid = grid
        self.doc_kw.update(kw)
        doc = session_doc(self.drivers, **self.doc_kw)
        if self.grid:
            doc["QualifyResultsInfo"] = {"Results": [
                {"Position": p, "ClassPosition": cp, "CarIdx": idx, "FastestLap": 2, "FastestTime": "100.0000"}
                for p, cp, idx in self.grid]}
        self.game.set_info(to_yaml(doc))

    def place(self, idx, dist, laps, pit=False, surface=3, **kw):
        frac = (dist % LENGTH) / LENGTH
        self.game.set_car(idx, laps=laps, pct=frac, surface=surface, pit=pit, **kw)
        if idx == 7:
            self.game.values.update(LapDist=frac * LENGTH, LapDistPct=frac, OnPitRoad=pit)

    def poll(self, t=None, **values):
        self.t = self.t + 1.0 if t is None else t
        self.game.publish(SessionTime=self.t, **values)
        return self.src.poll()

    @staticmethod
    def car(snap, idx):
        return next(c for c in snap.cars if c.id == idx)

    @staticmethod
    def places(snap):
        return [c.id for c in sorted(snap.cars, key=lambda c: c.place)]


# -- the grid ----------------------------------------------------------------------------------------
class GridOrderTests(unittest.TestCase):
    def test_overall_order_and_each_class_in_its_own_order(self):
        classes = {1: "GTP", 2: "GT3", 3: "GTP", 4: "GT3", 5: "GT3"}
        rows = [{"Position": 0, "ClassPosition": 0, "CarIdx": 3}, {"Position": 1, "ClassPosition": 1, "CarIdx": 1},
                {"Position": 2, "ClassPosition": 1, "CarIdx": 2}, {"Position": 3, "ClassPosition": 0, "CarIdx": 4},
                {"Position": 4, "ClassPosition": 2, "CarIdx": 5}]
        grid = ir.grid_order({"QualifyResultsInfo": {"Results": rows}}, classes)
        # Overall slots kept by class (GTP 1-2, GT3 3-5); each class in its ClassPosition order.
        self.assertEqual(grid, {3: 1, 1: 2, 4: 3, 2: 4, 5: 5})

    def test_rows_that_do_not_fit_are_left_out(self):
        classes = {1: "GT3", 2: "GT3"}
        rows = [{"Position": 1, "ClassPosition": 1, "CarIdx": 2}, {"Position": 0, "ClassPosition": 0, "CarIdx": 1},
                {"Position": 2, "CarIdx": 9}, {"Position": "x", "CarIdx": 2}, "junk", {"CarIdx": 1}]
        self.assertEqual(ir.grid_order({"QualifyResultsInfo": {"Results": rows}}, classes), {1: 1, 2: 2})
        self.assertEqual(ir.grid_order({}, classes), {})
        self.assertEqual(ir.grid_order({"QualifyResultsInfo": ""}, classes), {})

    def test_the_session_text_section_is_read(self):
        self.assertIn("QualifyResultsInfo", ir.SECTIONS)
        text = ("---\nQualifyResultsInfo:\n Results:\n - Position: 0\n   ClassPosition: 0\n   CarIdx: 12\n"
                "   FastestTime: 92.3450\n - Position: 1\n   ClassPosition: 1\n   CarIdx: 4\n...\n")
        info = ir.parse_session_info(text, ir.SECTIONS)
        self.assertEqual(ir.grid_order(info, {12: "GT3", 4: "GT3"}), {12: 1, 4: 2})


class GridPlacesTests(_Stand):
    def setUp(self):
        super().setUp()
        self.drivers.append(driver(5, "Third Car", 55))
        # Car 5 on pole, the player second, the GTP third: CarIdx order would be 3, 5, 7.
        self.info(grid=[(0, 0, 5), (1, 1, 7), (2, 0, 3)])
        for idx, dist in ((5, LENGTH - 30.0), (7, LENGTH - 60.0), (3, LENGTH - 90.0)):
            self.place(idx, dist, 0, pos=0, lap=0)

    def test_before_the_green_the_places_are_the_grid(self):
        s = self.poll(30.0, SessionState=3, SessionTimeRemain=-1.0)
        self.assertEqual(self.places(s), [5, 7, 3])
        self.assertTrue(s.extra["grid_order"])
        st = Engineer(log_dir=None).update(s)
        self.assertEqual((st["player"]["place"], st["player"]["class_place"]), (2, 2))

    def test_the_grid_holds_until_the_leader_starts_lap_1_then_the_road(self):
        self.poll(30.0, SessionState=3, SessionTimeRemain=-1.0)
        # The green: the cars set off, the GTP fastest away, still before the line.
        self.place(3, LENGTH - 20.0, 0, lap=0)
        s = self.poll(40.0, SessionState=4, SessionTimeRemain=3600.0)
        self.assertEqual(self.places(s), [5, 7, 3])              # nobody has started lap 1 yet
        self.place(3, 40.0, 0, lap=1)                            # the GTP over the line: lap 1 begun
        self.place(5, 20.0, 0, lap=1)
        self.place(7, LENGTH - 10.0, 0, lap=0)
        s = self.poll(42.0)
        self.assertFalse(s.extra["grid_order"])
        self.assertEqual(self.places(s), [3, 5, 7])              # from the road from here
        self.place(3, LENGTH - 5.0, 0, lap=1)                    # (and never back to the grid)
        self.assertFalse(self.poll(43.0).extra["grid_order"])

    def test_level_on_the_road_the_grid_breaks_the_tie(self):
        self.poll(30.0, SessionState=3, SessionTimeRemain=-1.0)
        self.game.values["CarIdxLap"][5] = 1                     # lap 1 begun, places from the road
        for idx in (5, 7, 3):                                    # all held at the line: level
            self.place(idx, LENGTH - 10.0, 0, pos=0)
        s = self.poll(40.0, SessionState=4, SessionTimeRemain=3600.0)
        self.assertFalse(s.extra["grid_order"])
        self.assertEqual(self.places(s), [5, 7, 3])

    def test_a_car_with_no_qualifying_row_goes_after_the_grid(self):
        self.drivers.append(driver(9, "Late Entry", 99))
        self.info()
        self.place(9, LENGTH - 10.0, 0, pos=0, lap=0)
        s = self.poll(30.0, SessionState=3, SessionTimeRemain=-1.0)
        self.assertEqual(self.places(s), [5, 7, 3, 9])

    def test_no_grid_outside_a_race_and_with_no_results(self):
        self.info(session_type="Practice")
        self.game.set_car(7, pos=1)
        self.game.set_car(3, pos=2)
        self.game.set_car(5, pos=3)
        s = self.poll(30.0)
        self.assertEqual(self.places(s), [7, 3, 5])              # iRacing's own (best-lap) order, as before
        self.assertFalse(s.extra["grid_order"])
        self.grid = []
        self.info(session_type="Race")
        src = ir.IracingSource(cache_dir=None, map_name=self.game.name)
        self.game.publish(SessionTime=31.0, SessionState=3, SessionTimeRemain=-1.0)
        s = src.poll()
        self.assertFalse(s.extra["grid_order"])
        self.assertEqual(self.places(s), [7, 3, 5])              # no grid: CarIdxPosition, as before


class GridWithoutCarIdxLapTests(_Stand):
    """A build that does not publish CarIdxLap: the grid holds until the green."""
    variables = [v for v in VARS if v[0] != "CarIdxLap"]

    def test_the_grid_until_the_green(self):
        self.drivers.append(driver(5, "Third Car", 55))
        self.info(grid=[(0, 0, 5), (1, 1, 7), (2, 0, 3)])
        for idx, dist in ((5, LENGTH - 30.0), (7, LENGTH - 60.0), (3, LENGTH - 90.0)):
            self.place(idx, dist, 0, pos=0)
        self.assertEqual(self.places(self.poll(30.0, SessionState=3, SessionTimeRemain=-1.0)), [5, 7, 3])
        self.place(3, 50.0, 0)                                   # the GTP over the line at the green
        s = self.poll(40.0, SessionState=4, SessionTimeRemain=3600.0)
        self.assertFalse(s.extra["grid_order"])
        self.assertEqual(self.places(s)[0], 3)


# -- the end of practice and qualifying ----------------------------------------------------------------
CLOCK_AT = 1000.0            # the session clock runs out here


class ClockLapTests(_Stand):
    def drive(self, session_type, until, step=2.0, on_update=None):
        """The player at SPEED from 600 m into lap 4 at t=500, the clock running out at CLOCK_AT (the
        chequered flag, SessionState 5); car 3 half a lap away. Every update: (t, snap, state)."""
        self.info(session_type=session_type)
        eng, out = Engineer(log_dir=None), []
        t = 500.0
        while t <= until:
            dist = 600.0 + 3 * LENGTH + SPEED * (t - 500.0)
            laps = int(dist // LENGTH)
            self.place(7, dist, laps, last=120.0 if laps > 3 else -1.0, best=120.0 if laps > 3 else -1.0)
            self.place(3, dist + LENGTH / 2, int((dist + LENGTH / 2) // LENGTH))
            over = t >= CLOCK_AT
            values = {"SessionState": 5 if over else 4, "SessionFlags": ir.FLAG_CHECKERED if over else 0x4,
                      "SessionTimeRemain": CLOCK_AT - t}
            if on_update:
                values.update(on_update(t) or {})
            s = self.poll(t, **values)
            out.append((t, s, eng.update(s)))
            t += step
        return eng, out

    def test_the_lap_after_the_clock_counts_then_the_session_is_over(self):
        # Lap 8 ends at 600 + 3*6000 + 50*(t-500) = 8*6000: t = 1088; the clock ran out at 1000.
        for kind in ("Practice", "Open Qualify", "Lone Qualify", "Warmup"):
            with self.subTest(kind=kind):
                self.setUp()
                eng, out = self.drive(kind, 1100.0)
                during = [(s, st) for t, s, st in out if CLOCK_AT <= t < 1088.0]
                self.assertTrue(during)
                for s, st in during:
                    self.assertFalse(s.finished)
                    self.assertEqual(s.flag, "green")
                    self.assertTrue(s.extra["clock_lap"])
                    self.assertFalse(s.extra["player_finished"])
                    self.assertFalse(st["session"]["finished"])
                line = next((s, st) for t, s, st in out if t >= 1088.0)
                self.assertFalse(line[0].finished)              # the update over the line still counts it
                self.assertTrue(line[0].extra["clock_lap_done"])
                self.assertTrue(line[0].extra["player_finished"])
                self.assertEqual(eng.lap_log[-1]["lap"], 8)     # the lap logged
                for t, s, st in out:
                    if t > 1089.0:
                        self.assertTrue(s.finished)
                        self.assertEqual(s.flag, "finish")
                        self.assertTrue(st["session"]["finished"])

    def test_in_the_pits_as_the_clock_runs_out_it_is_over_at_once(self):
        self.drive("Practice", 990.0)
        self.place(7, 300.0, 9, pit=True)
        s = self.poll(1000.0, SessionState=5, SessionFlags=ir.FLAG_CHECKERED, SessionTimeRemain=0.0)
        self.assertTrue(s.finished)
        self.assertFalse(s.extra["player_finished"])

    def test_into_the_pits_on_that_lap_ends_it(self):
        def pits(t):
            if t >= 1040.0:
                self.game.values["OnPitRoad"] = True
                self.game.values["CarIdxOnPitRoad"][7] = True
        _eng, out = self.drive("Practice", 1050.0, on_update=pits)
        over = [s.finished for t, s, _ in out if t >= CLOCK_AT]
        self.assertFalse(any(over[:5]))
        self.assertTrue(over[-1])

    def test_the_cool_down_ends_it_at_once(self):
        self.drive("Open Qualify", 1010.0)
        s = self.poll(1012.0, SessionState=ir.STATE_COOLDOWN)
        self.assertTrue(s.finished)
        self.assertTrue(s.extra["player_finished"])
        self.assertFalse(s.extra["clock_lap"])

    def test_a_race_is_as_it_was(self):
        _eng, out = self.drive("Race", 1010.0)
        for t, s, _st in out:
            self.assertEqual(s.finished, t >= CLOCK_AT)
            self.assertFalse(s.extra["clock_lap"])
            self.assertFalse(s.extra["clock_lap_done"])

    def test_the_rule_is_shared_with_le_mans_ultimate(self):
        self.assertIs(lmu_source.ClockLap, lapcount.ClockLap)
        self.assertEqual(lmu_source.CLOCK_LAP_MAX_S, lapcount.CLOCK_LAP_MAX_S)
        # line_ends: a crossing on the very update the session ends is that lap's end (iRacing).
        cl = lapcount.ClockLap()
        cl.update(ended=False, laps=5, finish_status=0, in_pit=False, live=True, et=10.0)
        self.assertEqual(cl.update(ended=True, laps=6, finish_status=0, in_pit=False, live=True, et=11.0,
                                   line_ends=True), (False, "done"))
        self.assertEqual(cl.update(ended=True, laps=6, finish_status=0, in_pit=False, live=True, et=12.0), (True, "done"))
        # Without it (Le Mans Ultimate with no finish status) the lap begun there is driven.
        cl = lapcount.ClockLap()
        cl.update(ended=False, laps=5, finish_status=0, in_pit=False, live=True, et=10.0)
        self.assertEqual(cl.update(ended=True, laps=6, finish_status=0, in_pit=False, live=True, et=11.0),
                         (False, "lap"))
        # A finish status other than 0 or 1 (iRacing's cool-down): over at once.
        self.assertEqual(lapcount.ClockLap().update(ended=True, laps=6, finish_status=2, in_pit=False, live=True,
                                                    et=11.0), (True, None))


# -- the white flag ---------------------------------------------------------------------------------
def me(to_line_s, laps=23, lap_s=111.0):
    return Runner(laps, to_line_s, lap_s)


class WhiteRuleTests(unittest.TestCase):
    """racelength with iRacing's white-flag rule (white_rule, end_laps)."""

    def test_a_little_after_the_line_is_the_extra_lap_held_up(self):
        # The line comes up 15 s after the clock runs out: 7 s past the 8 s band, inside it with 10 s more.
        plain = RaceLength()
        self.assertEqual(plain.update(time_left_s=1035.0, me=Runner(5, 50.0, 100.0)), 16)
        white = RaceLength()
        self.assertEqual(white.update(time_left_s=1035.0, me=Runner(5, 50.0, 100.0), white_rule=True), 17)
        self.assertEqual(white.plain, 16)                         # the forecast with no doubt: as before
        self.assertEqual(WHITE_EXTRA_S, 10.0)

    def test_no_white_flag_yet_a_lap_follows_the_one_the_leader_is_on(self):
        # 60 s left, 90 s to the line: by the clock alone this lap is the last.
        self.assertEqual(RaceLength().update(time_left_s=60.0, me=me(90.0)), 24)
        self.assertEqual(RaceLength().update(time_left_s=60.0, me=me(90.0), white_rule=True), 25)
        # The white flag out on this lap: the leader's laps at the flag are a fact.
        self.assertEqual(RaceLength().update(time_left_s=60.0, me=me(90.0), white_rule=True, end_laps=24), 24)

    def test_the_clock_run_out_is_never_the_finish_by_the_white_flag_rule(self):
        old, white = RaceLength(), RaceLength()
        for r, kw in ((old, {}), (white, {"white_rule": True})):
            r.update(time_left_s=0.0, me=me(5.0, laps=23), **kw)
            r.update(time_left_s=0.0, me=me(110.0, laps=24), **kw)   # over the line after the clock
        self.assertTrue(old.flag_out)
        self.assertEqual(old.total, 24)                               # done, by the clock
        self.assertFalse(white.flag_out)                              # iRacing: the white flag lap first
        self.assertEqual(white.total, 26)
        # The white flag shown at that crossing: one more lap, then the finish.
        self.assertEqual(white.update(time_left_s=0.0, me=me(109.0, laps=24), white_rule=True, end_laps=25,
                                      now_s=10.0), 25)               # a lower count taken at once
        self.assertFalse(white.flag_out)
        self.assertEqual(white.update(time_left_s=0.0, me=me(110.0, laps=25), white_rule=True, end_laps=25), 25)
        self.assertTrue(white.flag_out)

    def test_once_the_white_flag_is_out_the_clock_no_longer_counts(self):
        r = RaceLength()
        # iRacing set the clock going again at the white flag (300 s): no laps added.
        self.assertEqual(r.update(time_left_s=300.0, me=me(100.0, laps=24), white_rule=True, end_laps=25), 25)
        self.assertEqual(r.most, 25)
        self.assertFalse(r.clock_binds)

    def test_the_player_behind_the_leader_finishes_at_the_next_crossing_after_the_flag(self):
        r = RaceLength()
        lead = Runner(24, 30.0, 100.0)                           # on the last lap, 30 s to the flag
        self.assertEqual(r.update(time_left_s=0.0, me=Runner(23, 50.0, 100.0), leader=lead, leader_id=3,
                                  white_rule=True, end_laps=25), 24)

    def test_without_the_rule_as_before(self):
        # A source with no white flag (Le Mans Ultimate, the simulator): end_laps alone is not taken.
        r = RaceLength()
        self.assertEqual(r.update(time_left_s=60.0, me=me(90.0), end_laps=30), 24)


class WhiteFlagReaderTests(_Stand):
    def test_the_white_flag_and_the_leaders_laps_at_it(self):
        s = self.poll(3500.0, SessionTimeRemain=100.0)
        self.assertEqual((s.extra["white_flag"], s.extra["race_end_laps"]), (False, None))
        self.place(3, 30.0, 4)                                   # the leader (car 3) over the line, white out
        s = self.poll(3501.0, SessionFlags=0x4 | ir.FLAG_WHITE, SessionTimeRemain=99.0)
        self.assertEqual((s.extra["white_flag"], s.extra["race_end_laps"]), (True, 5))
        self.place(3, 300.0, 4)
        s = self.poll(3505.0, SessionFlags=0x4, SessionTimeRemain=95.0)
        self.assertEqual(s.extra["race_end_laps"], 5)            # kept once seen

    def test_a_leader_waiting_at_the_line_is_on_the_lap_after(self):
        self.place(3, LENGTH - 30.0, 3)
        self.poll(3500.0, SessionTimeRemain=100.0)
        self.place(3, 20.0, 3)                                   # over the line, the count not up yet
        s = self.poll(3501.0, SessionFlags=0x4 | ir.FLAG_WHITE, SessionTimeRemain=99.0)
        self.assertEqual(self.car(s, 3).laps, 3)
        self.assertEqual(s.extra["race_end_laps"], 5)

    def test_a_leader_in_the_last_tenth_of_the_lap_is_on_the_lap_after(self):
        # The white flag first seen a moment before the leader's lap distance wraps (it is shown at the
        # line): its laps then plus two, never one lap short (that would end the race a lap early).
        self.place(3, LENGTH - 100.0, 3)
        self.poll(3500.0, SessionTimeRemain=100.0)
        self.place(3, LENGTH - 10.0, 3)
        s = self.poll(3501.0, SessionFlags=0x4 | ir.FLAG_WHITE, SessionTimeRemain=99.0)
        self.assertEqual(s.extra["race_end_laps"], 5)
        self.place(3, 20.0, 4)                                   # over the line: kept as seen
        self.assertEqual(self.poll(3502.0, SessionFlags=0x4 | ir.FLAG_WHITE, SessionTimeRemain=98.0)
                         .extra["race_end_laps"], 5)

    def test_outside_a_race_no_white_flag_rule(self):
        self.info(session_type="Practice")
        s = self.poll(3500.0, SessionFlags=0x4 | ir.FLAG_WHITE)
        self.assertEqual((s.extra["white_flag"], s.extra["race_end_laps"]), (False, None))

    def test_a_clock_set_going_again_at_the_white_flag_is_held(self):
        self.poll(3500.0, SessionTimeRemain=60.0)
        s = self.poll(3501.0, SessionFlags=0x4 | ir.FLAG_WHITE, SessionTimeRemain=59.0)
        self.assertEqual(s.extra["clock_left_s"], 59.0)
        s = self.poll(3502.0, SessionFlags=0x4 | ir.FLAG_WHITE, SessionTimeRemain=600.0)   # set going again
        self.assertAlmostEqual(s.extra["clock_left_s"], 58.0)
        self.assertAlmostEqual(s.time_left_s, 58.0)
        s = self.poll(3600.0, SessionFlags=0x4 | ir.FLAG_WHITE, SessionTimeRemain=500.0)
        self.assertIsNone(s.extra["clock_left_s"])                # run out: none left
        self.assertEqual(s.time_left_s, 0.0)

    def test_a_clock_set_going_again_as_the_white_flag_comes_out_is_held(self):
        # The clock set going again on the very update the white flag is first seen: held to when it
        # was to run out as last read before (3560), not to the new clock.
        self.poll(3500.0, SessionTimeRemain=60.0)
        s = self.poll(3501.0, SessionFlags=0x4 | ir.FLAG_WHITE, SessionTimeRemain=600.0)
        self.assertAlmostEqual(s.extra["clock_left_s"], 59.0)
        s = self.poll(3530.0, SessionFlags=0x4 | ir.FLAG_WHITE, SessionTimeRemain=571.0)
        self.assertAlmostEqual(s.time_left_s, 30.0)

    def test_a_clock_set_going_again_after_it_ran_out_is_held_at_none(self):
        self.poll(3500.0, SessionTimeRemain=5.0)
        self.poll(3506.0, SessionTimeRemain=-1.0)
        s = self.poll(3507.0, SessionTimeRemain=300.0)
        self.assertEqual(s.time_left_s, 0.0)

    def test_the_minus_one_at_the_green_is_not_the_clock_run_out(self):
        s = self.poll(40.0, SessionState=3, SessionTimeRemain=-1.0)
        self.assertEqual(s.time_left_s, 3600.0)                  # the whole session to come
        self.poll(41.0, SessionState=4, SessionTimeRemain=-1.0)   # a moment at -1 as it goes green
        s = self.poll(42.0, SessionTimeRemain=3598.0)
        self.assertEqual(s.time_left_s, 3598.0)

    def test_the_engineer_waits_for_the_white_flag_lap(self):
        # The player leads a timed race. The clock runs out mid-lap without the white flag (iRacing's
        # predicted lap said there was time for another): the next crossing is the white flag, not the
        # finish, so the race is not over there and the fuel goes on to one more lap.
        eng = Engineer(log_dir=None)
        self.place(3, 900.0, 22)                                 # the rival a lap down
        t = 3000.0
        for lap in range(20, 24):                                # clean laps for a pace: 120 s each
            for k in range(0, 120, 2):
                self.place(7, k * SPEED, lap)
                self.game.set_car(7, last=120.0 if lap > 20 else -1.0, best=120.0 if lap > 20 else -1.0)
                eng.update(self.poll(t, SessionTimeRemain=3540.0 - t, FuelLevel=60.0 - 0.02 * (t - 3000.0)))
                t += 2.0
        # The player's lap 25 (24 done): the clock runs out on it, at 3540 (the lap ends at 3600).
        for k in range(0, 120, 2):
            self.place(7, k * SPEED, 24)
            st = eng.update(self.poll(t, SessionTimeRemain=3540.0 - t, FuelLevel=60.0 - 0.02 * (t - 3000.0)))
            t += 2.0
        self.assertEqual(st["player"]["race_laps"], 26)          # no white flag yet: this lap, then one more
        # Over the line after the clock: iRacing shows the white flag there, the last lap. Not over at
        # the line (by the clock alone it was).
        self.place(7, 30.0, 25)
        st = eng.update(self.poll(t, SessionTimeRemain=3540.0 - t, SessionFlags=0x4 | ir.FLAG_WHITE))
        self.assertFalse(st["session"]["finished"])
        self.assertFalse(st["player"]["finished"])
        self.assertEqual(st["player"]["race_laps"], 26)
        self.assertIsNone(eng._final)
        self.assertGreater(st["player"]["laps_to_finish"], 0.9)    # the white flag lap still to drive


if __name__ == "__main__":
    unittest.main()
