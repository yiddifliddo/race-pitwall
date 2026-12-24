"""iRacing: the cars not on the track with you, and the player not driving (iracing_source.result_rows,
IracingSource._away, model.NOT_IN_CAR; the ideas are CrewChief V4's, the code our own).

Lone Qualify: the other cars in the telemetry are on their own track, so no call is made about any of
them (a faster car behind, slower classes ahead, the blue flag, "Clear.", a stopped car, an incident
logged); the standings keep them, as do practice and qualifying for a car in the garage since before
the app began (its place from CarIdxPosition, else the session's results; its laps and best lap from
the results when the live arrays lag). In a race a car never on the track is left out, as before.

The player not driving: a replay playing at live time ("replay") or the car in the world with IsOnTrack
false ("team-mate" in a team race, else "not in car"). The standings go on; the fuel, the tread and the
repair are held at their last readings, no lap, fuel, tyre or practice figure is taken from the car,
no call is made (in the pit lane too) and Main says why. Le Mans Ultimate is as it was.

Run against the stand-in for iRacing's shared memory (test_iracing_source.FakeIracing): never a real
game, and nothing is played (the voice's say() is replaced) or written (no log folder, a temporary map
folder)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from race_engineer import iracing_source as ir  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.incidents import IncidentDetector  # noqa: E402
from race_engineer.model import NOT_IN_CAR, CarSnap, Snapshot, not_driven  # noqa: E402
from race_engineer.pitcalls import PitCalls, next_stop  # noqa: E402
from race_engineer.radio import Radio  # noqa: E402
from race_engineer.server import App  # noqa: E402
from race_engineer.strategist import Strategist  # noqa: E402
from race_engineer.traffic import Traffic  # noqa: E402

from test_iracing_source import LENGTH, VARS, FakeIracing, driver, session_doc, to_yaml  # noqa: E402

STEP_M = 60.0                # 50 m/s, a sample every 1.2 s: 100 a lap


class _EndLoop(BaseException):
    """Ends App.run_forever in a test (it only catches Exception)."""


class _Stand(unittest.TestCase):
    """The iRacing stand-in: the player's car 7 (GT3), car 3 (GTP), and the cars a test adds."""
    made = 0
    more_vars: list = []                                      # variables a test class adds to the stand-in's

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        _Stand.made += 1                                      # a new stand-in each time
        self.game = FakeIracing(f"RaceEngineerTest_iRacing_away_{os.getpid()}_{_Stand.made}",
                                VARS + self.more_vars)
        self.addCleanup(self.game.close)
        self.drivers = [driver(0, "Pace Car", 0, cls="", screen="Safety Car", class_id=11, pace=1),
                        driver(7, "Test Driver", 42), driver(3, "A Rival", 8, cls="GTP", screen="Porsche 963",
                                                              class_id=4029)]
        self.results = None
        self.doc_kw = {}
        self.info()
        self.game.values.update(
            SessionTime=500.0, SessionNum=2, SessionState=4, SessionFlags=0x4, SessionUniqueID=1,
            SessionTimeRemain=3100.0, SessionLapsTotal=32767, SessionLapsRemainEx=32767, PlayerCarIdx=7,
            IsOnTrack=True, FuelLevel=60.0, Speed=50.0, PlayerTrackSurface=3, PlayerTireCompound=0,
            TireSetsAvailable=255, LFTiresAvailable=255, RFTiresAvailable=255, LRTiresAvailable=255,
            RRTiresAvailable=255, WeekendName="Test weekend")
        self.wear(0.95)
        self.place(7, 600.0, 3)
        self.place(3, 900.0, 3)
        self.src = ir.IracingSource(cache_dir=self.tmp.name, map_name=self.game.name)
        self.t = 500.0

    def info(self, results=None, **kw):
        """The session text; `results`: the session's ResultsPositions rows."""
        if results is not None:
            self.results = results
        self.doc_kw.update(kw)
        doc = session_doc(self.drivers, **self.doc_kw)
        doc["SessionInfo"]["Sessions"][1]["ResultsPositions"] = self.results
        self.game.set_info(to_yaml(doc))

    def wear(self, left):
        for w in ("LF", "RF", "LR", "RR"):
            for s in "LMR":
                self.game.values[f"{w}wear{s}"] = left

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


# -- Lone Qualify, and cars never on the track with you ----------------------------------------------
class StandingsTests(_Stand):
    def test_lone_qualify_keeps_the_other_cars_from_their_place_and_says_so(self):
        self.drivers.append(driver(5, "On Their Own Track", 55))
        self.info(session_type="Lone Qualify")
        # Car 5 is never in the player's world: no lap distance, no surface, only its place and best lap.
        self.game.set_car(5, laps=-1, pct=-1.0, surface=-1, pos=1, best=108.5)
        self.game.set_car(7, pos=2, best=109.2)
        self.game.set_car(3, laps=-1, pct=-1.0, surface=-1, pos=0)   # no time yet, no results row: not shown
        s = self.poll()
        self.assertTrue(s.extra["lone_qualify"])
        self.assertEqual(s.extra["session"], 5)                       # still qualifying
        self.assertEqual(sorted(c.id for c in s.cars), [5, 7])
        alone = self.car(s, 5)
        self.assertEqual((alone.place, alone.best_lap_s, alone.in_pit, alone.speed_kph), (1, 108.5, True, 0.0))
        self.assertEqual(self.car(s, 7).place, 2)

    def test_a_car_in_the_garage_since_before_the_app_is_kept_from_the_results(self):
        self.drivers.append(driver(5, "In The Garage", 55))
        self.info(session_type="Practice", results=[
            {"Position": 1, "ClassPosition": 0, "CarIdx": 5, "LapsComplete": 12, "FastestTime": "107.9000",
             "LastTime": "110.2000", "ReasonOutId": 0, "ReasonOutStr": "Running"},
            {"Position": 2, "ClassPosition": 1, "CarIdx": 7, "LapsComplete": 3, "FastestTime": "109.0000",
             "LastTime": "109.0000", "ReasonOutId": 0, "ReasonOutStr": "Running"}])
        self.game.set_car(5, laps=-1, pct=-1.0, surface=-1, pos=0, best=-1.0)   # the live arrays have nothing
        self.game.set_car(7, pos=0)
        s = self.poll()
        self.assertEqual(s.extra["session"], 1)
        garage = self.car(s, 5)
        self.assertEqual((garage.place, garage.laps, garage.best_lap_s, garage.last_lap_s, garage.in_pit),
                         (1, 12, 107.9, 110.2, True))
        self.assertTrue(garage.pit_detail["garage"])
        self.assertEqual(self.car(s, 7).place, 2)
        self.assertFalse(s.extra["lone_qualify"])

    def test_the_results_laps_when_the_live_count_lags(self):
        self.drivers.append(driver(5, "Back To The Garage", 55))
        self.info(session_type="Practice")
        self.place(5, 300.0, 4)
        self.poll()                                                   # seen on the track: 4 laps
        self.game.set_car(5, laps=-1, pct=-1.0, surface=-1)          # in the garage
        self.info(results=[{"Position": 1, "CarIdx": 5, "LapsComplete": 6, "FastestTime": "107.0000"}])
        s = self.poll()
        self.assertEqual(self.car(s, 5).laps, 6)                     # the results' count, ahead of the live one
        self.assertEqual(self.car(s, 5).best_lap_s, 107.0)

    def test_a_race_still_leaves_out_a_car_never_on_the_track(self):
        self.drivers.append(driver(5, "Never Started", 55))
        self.info(results=[{"Position": 3, "CarIdx": 5, "LapsComplete": 0, "FastestTime": "-1.0000"}])
        self.game.set_car(5, laps=-1, pct=-1.0, surface=-1, pos=3, best=107.0)
        s = self.poll()
        self.assertEqual(sorted(c.id for c in s.cars), [3, 7])
        self.assertFalse(s.extra["lone_qualify"])

    def test_a_race_takes_nothing_from_the_results(self):
        # In a race the live arrays alone, as before: a car gone to the garage keeps its own laps.
        self.drivers.append(driver(5, "Into The Garage", 55))
        self.info()
        self.place(5, 300.0, 4)
        self.poll()
        self.game.set_car(5, laps=-1, pct=-1.0, surface=-1)
        self.info(results=[{"Position": 1, "CarIdx": 5, "LapsComplete": 9, "FastestTime": "100.0000",
                            "LastTime": "101.0000"}])
        s = self.poll()
        gone = self.car(s, 5)
        self.assertEqual((gone.laps, gone.best_lap_s, gone.in_pit), (4, None, True))

    def test_result_rows(self):
        rows = ir.result_rows({"ResultsPositions": [
            {"Position": 2, "CarIdx": 4, "LapsComplete": 7, "FastestTime": "101.5000", "LastTime": "-1.0000"},
            {"Position": 0, "CarIdx": "x"}, "junk", {"CarIdx": 9}]})
        self.assertEqual(rows, {4: {"pos": 2, "laps": 7, "best": 101.5, "last": None},
                                9: {"pos": 0, "laps": 0, "best": None, "last": None}})
        self.assertEqual(ir.result_rows({}), {})
        self.assertEqual(ir.result_rows({"ResultsPositions": None}), {})


def tcar(i, cls, frac, best, number=None, laps=5, speed=200.0, in_pit=False):
    return CarSnap(id=i, number=number or str(i), driver="", cls=cls, place=i, laps=laps, lap_frac=frac % 1.0,
                   x=0.0, y=0.0, speed_kph=speed, in_pit=in_pit, last_lap_s=best, best_lap_s=best)


def tsnap(t, cars, length=5000.0, **extra):
    return Snapshot(elapsed_s=t, time_left_s=3600, flag="green", yellow_sectors=[False] * 3, cars=cars,
                    player_id=1, fuel_l=50, fuel_capacity_l=100, energy_pct=None, track_name="Test",
                    track_length_m=length, tyre_tread_pct=[90] * 4, tyre_compound="Medium", extra=extra)


class LoneQualifyCallTests(unittest.TestCase):
    def test_no_faster_car_behind_and_nothing_shown(self):
        import test_traffic as tt
        self.assertTrue(tt.chase(Traffic(), 7.0, 0.3, session=5))          # qualifying: the calls as ever
        tr = Traffic()
        self.assertEqual(tt.chase(tr, 7.0, 0.3, session=5, lone_qualify=True), [])
        st = tr.update(tt.snap(200.0, [tt.car(1, "GT3", 0.5, 120.0), tt.car(2, "Hypercar", 0.49, 100.0)],
                               session=5, lone_qualify=True))
        self.assertEqual((st["quiet"], st["cars"], st["nearest"]), ("lone qualify", [], None))

    def test_no_slower_class_ahead_and_no_blue_flag(self):
        import test_traffic as tt
        self.assertTrue(tt.catch(Traffic(), [(2, 5.0, {})], session=5))   # qualifying: the call as ever
        tr = Traffic()
        self.assertEqual(tt.catch(tr, [(2, 5.0, {})], session=5, lone_qualify=True), [])
        self.assertEqual(tr.update(tt.snap(300.0, [tt.car(1, "Hypercar", 0.2, 100.0),
                                                   tt.car(2, "GT3", 0.22, 120.0)],
                                           session=5, lone_qualify=True))["ahead"], [])
        blue = Traffic()
        for i in range(10):
            blue.update(tt.snap(100.0 + i, [tt.car(1, "GT3", 0.5, 120.0)], session=5, lone_qualify=True,
                                blue_flag=True))
            self.assertEqual(blue.calls, [])

    def test_no_clear_after_a_pass_and_no_pack(self):
        import test_radio as tr

        def run_pass(**extra):
            r, heard, t = Radio(), [], 100.0
            offset = 25.0 / tr.LENGTH
            for k in range(140):                          # alongside, then past by 60 m
                gap = offset - min(k, 85) / tr.LENGTH
                r.update(tr.snap(t, [tr.car(1, 0.5, place=4), tr.car(2, 0.5 + gap, place=3)], **extra),
                         tr.state(t, place=4, race=False), [])
                heard += tr.said(r)
                t += 0.1
            return heard, r

        heard, _r = run_pass(session=5)
        self.assertEqual(heard, ["Clear."])                                   # qualifying: as ever
        heard, r = run_pass(session=5, lone_qualify=True)
        self.assertEqual(heard, [])
        self.assertEqual((r._pack, r._near), (0, {}))     # no car near: nothing waits for a fight

    def test_no_incident_logged(self):
        det = IncidentDetector()
        for i in range(20):
            cars = [tcar(1, "GT3", 0.3, 120.0), tcar(2, "GT3", 0.6, 120.0, speed=2.0),
                    tcar(3, "GT3", 0.1, 120.0), tcar(4, "GT3", 0.8, 120.0)]
            det.update(tsnap(100.0 + i, cars, session=5, lone_qualify=True))
        self.assertEqual(det.incidents, [])
        for i in range(20):                                # the same in an ordinary qualifying session
            cars = [tcar(1, "GT3", 0.3, 120.0), tcar(2, "GT3", 0.6, 120.0, speed=2.0),
                    tcar(3, "GT3", 0.1, 120.0), tcar(4, "GT3", 0.8, 120.0)]
            det.update(tsnap(200.0 + i, cars, session=5, lone_qualify=False))
        self.assertEqual([i["car_id"] for i in det.incidents], [2])


# -- the player not driving -------------------------------------------------------------------------
class AwayReaderTests(_Stand):
    def test_the_words_for_each_case(self):
        class Snap:
            def __init__(self, **extra):
                self.extra = extra

        self.assertEqual(NOT_IN_CAR, ("replay", "team-mate", "not in car"))
        for why in NOT_IN_CAR:
            self.assertEqual(not_driven(Snap(not_driving=why, in_realtime=False)), why)
        self.assertIsNone(not_driven(Snap(not_driving=None)))
        # Le Mans Ultimate's as they were (its source never sends not_driving).
        self.assertEqual(not_driven(Snap(in_realtime=False, player_control="ai")), "monitor")
        self.assertEqual(not_driven(Snap(in_realtime=True, player_control="ai")), "ai")

    def test_driving_is_as_before(self):
        s = self.poll()
        self.assertIsNone(s.extra["not_driving"])
        self.assertNotIn("in_realtime", s.extra)
        self.assertEqual(s.fuel_l, 60.0)

    def test_a_replay_at_live_time_keeps_the_standings_and_holds_the_car(self):
        self.poll()
        s = self.poll(IsReplayPlaying=True, IsOnTrack=False, FuelLevel=0.0)
        self.assertEqual((s.extra["not_driving"], s.extra["in_realtime"]), ("replay", False))
        self.assertEqual(sorted(c.id for c in s.cars), [3, 7])       # the standings go on
        self.assertEqual(s.fuel_l, 60.0)                              # the last fuel read with the player driving
        s = self.poll(IsReplayPlaying=False, IsOnTrack=True, FuelLevel=58.0)
        self.assertIsNone(s.extra["not_driving"])
        self.assertEqual(s.fuel_l, 58.0)

    def test_the_app_started_during_a_replay(self):
        s = self.poll(IsReplayPlaying=True, IsOnTrack=False)
        self.assertEqual(s.extra["not_driving"], "replay")
        # A replay gone back in time is still a wait, as before.
        with self.assertRaises(ir.SourceNotReady) as cm:
            self.poll(t=300.0, IsReplayPlaying=True)
        self.assertEqual(str(cm.exception), ir.REPLAY)

    def test_a_team_mate_driving_holds_the_fuel_tread_and_repair(self):
        self.info(team=1)
        s = self.poll()
        self.assertEqual([round(x, 1) for x in s.tyre_tread_pct], [95.0] * 4)
        # IsOnTrack false with the car on the track: a moment's mismatch first (getting in), then a team-mate.
        s = self.poll(IsOnTrack=False, FuelLevel=0.0, Speed=0.0)
        self.assertIsNone(s.extra["not_driving"])
        self.assertEqual(s.fuel_l, 60.0)                              # held from the first moment all the same
        self.wear(0.0)                                                # nothing sent for the car meanwhile
        self.place(7, 650.0, 3)                                       # 50 m in the second: a speed a car can do
        s = self.poll()
        self.assertEqual((s.extra["not_driving"], s.extra["in_realtime"]), ("team-mate", False))
        self.assertEqual(s.fuel_l, 60.0)                              # the last good figure, never an empty tank
        self.assertEqual([round(x, 1) for x in s.tyre_tread_pct], [95.0] * 4)   # the tyres as last read
        self.assertGreater(self.car(s, 7).speed_kph, 100.0)           # its speed from the lap distance, not Speed 0
        self.assertEqual(sorted(c.id for c in s.cars), [3, 7])
        # Back in the car: read live again at once.
        s = self.poll(IsOnTrack=True, FuelLevel=40.0)
        self.assertIsNone(s.extra["not_driving"])
        self.assertEqual(s.fuel_l, 40.0)

    def test_outside_a_team_race_it_is_not_in_car(self):
        self.poll()
        self.poll(IsOnTrack=False)
        s = self.poll(IsOnTrack=False)
        self.assertEqual(s.extra["not_driving"], "not in car")

    def test_a_replay_with_the_car_in_the_garage_still_reads_the_garage(self):
        self.poll()
        self.game.set_car(7, laps=-1, pct=-1.0, surface=-1)          # in the garage, the replay screen up
        s = self.poll(IsReplayPlaying=True, IsOnTrack=False, FuelLevel=75.0)
        self.assertEqual(s.extra["not_driving"], "replay")            # nothing said, Main says why
        self.assertEqual(s.fuel_l, 75.0)                              # the fuel set in the garage, as before

    def test_in_the_garage_is_not_away(self):
        self.poll()
        self.game.set_car(7, laps=-1, pct=-1.0, surface=-1)          # out of the world: in the garage
        for _ in range(3):
            s = self.poll(IsOnTrack=False)
        self.assertIsNone(s.extra["not_driving"])
        self.assertTrue(self.car(s, 7).in_pit)


class AwayRepairTests(_Stand):
    more_vars = [("PitRepairLeft", 4, 1), ("PitOptRepairLeft", 4, 1), ("PlayerCarMyIncidentCount", 2, 1)]

    def test_the_repair_and_incident_figures_are_held(self):
        self.info(team=1)
        s = self.poll(PitRepairLeft=12.0, PitOptRepairLeft=3.0, PlayerCarMyIncidentCount=4)
        held = (12.0, 3.0, 4)
        self.assertEqual((s.extra["pit_repair_s"], s.extra["pit_opt_repair_s"], s.extra["incident_points"]), held)
        # A team-mate in the car: nothing sent for it is read as the player's (the first moment too).
        for _ in range(3):
            s = self.poll(IsOnTrack=False, PitRepairLeft=0.0, PitOptRepairLeft=0.0, PlayerCarMyIncidentCount=0)
            self.assertEqual((s.extra["pit_repair_s"], s.extra["pit_opt_repair_s"], s.extra["incident_points"]),
                             held)
        self.assertEqual(s.extra["not_driving"], "team-mate")
        s = self.poll(IsOnTrack=True)                                  # back in the car: live again
        self.assertEqual((s.extra["pit_repair_s"], s.extra["pit_opt_repair_s"], s.extra["incident_points"]),
                         (0.0, 0.0, 0))


class AwayEngineerTests(_Stand):
    def frame(self, dist, lap, *, on_track=True, replay=False):
        """The player's car at `dist` metres into lap `lap` + 1 (laps done `lap`), car 3 half a lap on;
        fuel 3 L a lap from lap 4 (laps done 3), none sent while someone else drives; last lap 120 s."""
        done = (lap - 3) + dist / LENGTH
        self.place(7, dist, lap)
        ahead = dist + LENGTH / 2
        self.place(3, ahead % LENGTH, lap + int(ahead // LENGTH))
        self.game.set_car(7, last=120.0 if lap > 3 else -1.0)
        self.game.set_car(3, last=118.0 if lap > 3 else -1.0)
        self.game.values.update(IsOnTrack=on_track, IsReplayPlaying=replay, Speed=50.0 if on_track else 0.0,
                                FuelLevel=60.0 - 3.0 * done if on_track and not replay else 0.0,
                                LapLastLapTime=120.0 if lap > 3 else -1.0)
        self.t += STEP_M / 50.0
        self.game.publish(SessionTime=self.t)

    def laps(self, eng, laps, **kw):
        state = None
        for lap in laps:
            dist = 0.0
            while dist < LENGTH:
                self.frame(dist, lap, **kw)
                state = eng.update(self.src.poll())
                dist += STEP_M
        return state

    def test_live_laps_are_counted_as_before(self):
        eng = Engineer(log_dir=None)
        state = self.laps(eng, range(3, 7))
        self.assertIsNone(state["session"]["not_driven"])
        self.assertIsNone(state["session"]["in_car"])                 # iRacing does not say: as before
        self.assertAlmostEqual(state["player"]["fuel_per_lap"], 3.0, delta=0.05)
        self.assertEqual([(e["lap"], e["clean"], e.get("not_driven")) for e in eng.lap_log],
                         [(4, False, None), (5, True, None), (6, True, None)])

    def test_laps_by_a_team_mate_or_in_a_replay_count_for_nothing(self):
        for team, replay, why in ((1, False, "team-mate"), (0, False, "not in car"), (0, True, "replay")):
            with self.subTest(why=why):
                self.setUp()
                self.info(team=team)
                eng = Engineer(log_dir=None)
                live = self.laps(eng, [3])                               # the player's own first lap seen
                state = self.laps(eng, range(4, 8), on_track=replay, replay=replay)
                self.assertEqual((state["session"]["not_driven"], state["session"]["in_car"]), (why, False))
                # No lap's burn taken (the live estimate from the player's own lap stays as it was).
                self.assertEqual(state["player"]["fuel_per_lap"], live["player"]["fuel_per_lap"])
                self.assertEqual(len(eng.fuel.samples), 0)
                # Never the empty tank sent meanwhile: the last figure read with the player driving.
                self.assertEqual(state["player"]["fuel_l"], live["player"]["fuel_l"])
                self.assertGreater(state["player"]["fuel_l"], 50.0)
                self.assertEqual(list(eng.lap_times), [])
                self.assertEqual([(e["lap"], e["clean"], e.get("not_driven")) for e in eng.lap_log],
                                 [(4, False, None), (5, False, why), (6, False, why), (7, False, why)])
                self.assertFalse(any(len(d) for wheel in eng.tyres.samples.values() for d in wheel))
                self.assertEqual(len(state["cars"]), 2)                  # the standings go on

    def test_back_in_the_car_the_live_laps_count_again(self):
        self.info(team=1)
        eng = Engineer(log_dir=None)
        self.laps(eng, range(3, 5), on_track=False)
        state = self.laps(eng, range(5, 8))
        self.assertIsNone(state["session"]["not_driven"])
        self.assertAlmostEqual(state["player"]["fuel_per_lap"], 3.0, delta=0.05)
        self.assertEqual([(e["lap"], e["clean"], e.get("not_driven")) for e in eng.lap_log],
                         [(4, False, "team-mate"), (5, False, "team-mate"), (6, True, None), (7, True, None)])

    def make_app(self, script):
        test = self

        class Scripted(ir.IracingSource):
            n = 0

            def poll(self):
                Scripted.n += 1
                script(Scripted.n)
                return super().poll()

        app = App(lambda: Scripted(cache_dir=test.tmp.name, map_name=test.game.name),
                  log_dir=None, use_claude=False, strategist=Strategist(enabled=False), voice=False, hz=1000.0)
        self.addCleanup(app.close)
        self.said = []
        app.speaker.say = lambda text, **kw: self.said.append(str(text)) or True
        return app

    def test_no_call_while_a_team_mate_drives_and_main_says_why(self):
        def script_for(on_track):
            def script(n):
                lap, i = divmod(n - 1, int(LENGTH / STEP_M))
                if lap >= 4:
                    raise _EndLoop
                self.frame(STEP_M * i, 3 + lap, on_track=on_track)
            return script

        self.info(team=1)
        live = self.make_app(script_for(True))
        with self.assertRaises(_EndLoop):
            live.run_forever()
        self.assertTrue(any(w.startswith("Lap ") for w in self.said), self.said)   # live: the lap calls

        self.setUp()
        self.info(team=1)
        away = self.make_app(script_for(False))
        with self.assertRaises(_EndLoop):
            away.run_forever()
        self.assertEqual(self.said, [])                                    # not one call
        state = json.loads(away.state_json)
        self.assertEqual((state["session"]["not_driven"], state["session"]["in_car"]), ("team-mate", False))
        self.assertEqual(len(state["cars"]), 2)
        page = (ROOT / "race_engineer" / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn("'team-mate': 'Team-mate driving'", page)
        self.assertIn("'replay': 'Replay playing'", page)
        self.assertIn("AWAY_WORDS[s.session.not_driven]", page)


def call_state(*, in_car, in_pit, not_driven=None, t=100.0):
    state = {"session": {"elapsed_s": t, "finished": False, "time_left_s": 1800.0, "in_car": in_car,
                         "not_driven": not_driven},
             "player": {"id": 1, "lap": 3, "in_pit": in_pit},
             "cars": [{"id": 1, "frac": 0.2}], "plans": [], "call": {}, "guide": None, "tyres": None,
             "race_brief": None, "data_run_calls": None}
    state["next_stop"] = next_stop(state)
    return state


class AwayCallTests(unittest.TestCase):
    def hear(self, **kw):
        calls = PitCalls()
        pit_in = mock.patch.object(PitCalls, "_pit_in_call", return_value=["IN"])
        out = mock.patch.object(PitCalls, "_out_call", return_value=[])
        with pit_in as got_in, out:
            said = []
            for i in range(4):
                said += calls.update(call_state(t=100.0 + i, **kw))
        return said, got_in.called

    def test_no_pit_lane_call_while_someone_else_drives(self):
        for why in NOT_IN_CAR:
            self.assertEqual(self.hear(in_car=False, in_pit=True, not_driven=why), ([], False), why)

    def test_le_mans_ultimates_garage_at_the_monitor_as_before(self):
        said, called = self.hear(in_car=False, in_pit=True, not_driven="monitor")
        self.assertTrue(called)
        said, called = self.hear(in_car=None, in_pit=True)
        self.assertTrue(called)


if __name__ == "__main__":
    unittest.main()
