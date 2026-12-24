"""Checks for the Le Mans Ultimate reader, run against a stand-in for the game's shared memory.

The stand-in is a private, differently named memory mapping filled in with the same
structures the game uses, so these tests never touch a running game. They prove the
reader's logic; they cannot prove the game fills the fields in the way assumed.
"""
import http.server
import json
import math
import mmap
import os
import sys
import tempfile
import threading
import time
import unittest
from ctypes import sizeof
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer import lmu_source as lmu
from race_engineer.engineer import Engineer
from race_engineer.incidents import IncidentDetector
from race_engineer.model import SourceNotReady, full_course_yellow, has_full_course_yellow
from race_engineer.pitcalls import PitCalls
from race_engineer.server import App

DATA = Path(__file__).resolve().parent / "data"
LENGTH = 6000.0
RADIUS = LENGTH / (2 * math.pi)


class FakeGame:
    """Publishes a made-up session the way the game does."""

    def __init__(self, name: str):
        self.name = name
        self.data = lmu._Layout()
        self.map = mmap.mmap(-1, sizeof(lmu._Layout), tagname=name)
        info = self.data.scoring.scoringInfo
        info.mTrackName = b"Test Ring"
        info.mSession = 10
        info.mLapDist = LENGTH
        info.mEndET = 3600.0
        info.mGamePhase = 5
        info.mMaxLaps = 2147483647
        info.mInRealtime = True                 # the driver in the car (not at the monitor)
        self.cars = 0

    def add_car(self, slot_id, driver, vehicle, cls, place, player=False):
        v = self.data.scoring.vehScoringInfo[self.cars]
        v.mID, v.mDriverName, v.mVehicleName, v.mVehicleClass = slot_id, driver, vehicle, cls
        v.mPlace, v.mIsPlayer = place, player
        t = self.data.telemetry.telemInfo[self.cars]
        t.mID = slot_id
        if player:
            self.data.telemetry.playerVehicleIdx = self.cars
            self.data.telemetry.playerHasVehicle = True
        self.cars += 1
        self.data.scoring.scoringInfo.mNumVehicles = self.cars
        self.data.telemetry.activeVehicles = self.cars
        return v, t

    def place_car(self, v, dist, laps, speed=70.0, sector=None):
        v.mLapDist, v.mTotalLaps = dist, laps
        a = 2 * math.pi * dist / LENGTH
        v.mPos.x, v.mPos.y, v.mPos.z = RADIUS * math.cos(a), 12.0, RADIUS * math.sin(a)
        v.mLocalVel.z = -speed
        frac = dist / LENGTH
        v.mSector = sector if sector is not None else (1 if frac < 0.30 else 2 if frac < 0.70 else 0)

    def publish(self, et):
        self.data.scoring.scoringInfo.mCurrentET = et
        self.map.seek(0)
        self.map.write(bytes(self.data))

    def close(self):
        self.map.close()


@unittest.skipUnless(sys.platform == "win32", "the game and its shared memory are Windows only")
class LmuSourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.game = FakeGame(f"RaceEngineerTest_{os.getpid()}_{id(self)}")
        self.addCleanup(self.game.close)
        self.me, self.tele = self.game.add_car(7, b"Test Driver", b"McLaren Custom Team 2025 #397", b"GT3", 2, player=True)
        self.other, _ = self.game.add_car(3, b"A Rival", b"Toyota Gazoo Racing 2025 #8:LM", b"Hyper", 1)
        self.tele.mFuel, self.tele.mFuelCapacity, self.tele.mVirtualEnergy = 60.0, 100.0, 0.80
        self.tele.mFrontTireCompoundName = self.tele.mRearTireCompoundName = b"Medium"
        for w, wear in zip(self.tele.mWheel, (0.95, 0.94, 0.97, 0.96)):
            w.mWear = wear
        self.game.place_car(self.me, 600.0, 3)
        self.game.place_car(self.other, 900.0, 3)
        # web_api_port=None throughout: tests must never talk to a real game on this PC.
        self.src = lmu.LmuSource(cache_dir=self.tmp.name, map_name=self.game.name, web_api_port=None)

    def test_structure_sizes_match_the_sdk(self):
        # Sizes that are fixed by the long-standing rFactor 2 / LMU plugin interface.
        self.assertEqual(sizeof(lmu._Wheel), 260)
        self.assertEqual(sizeof(lmu._VehScoring), 584)
        self.assertEqual(sizeof(lmu._Scoring), 548)
        self.assertEqual(sizeof(lmu._Telem), 1888)
        self.assertEqual(sizeof(lmu._AppState), 260)
        self.assertEqual(lmu._Layout.scoring.offset % 8, 0)

    def test_every_cars_pit_detail_and_the_stream(self):
        # What the stops are judged from (stopwatch.py): the fuel share, the pit state, who drives it,
        # the penalties, and from the car's telemetry slot its wear, dents and model. Never a name.
        from race_engineer import stopwatch
        v, t = self.other, self.game.data.telemetry.telemInfo[1]
        v.mFuelFraction, v.mPitState, v.mControl, v.mNumPenalties = 128, 3, 2, 1
        for w, wear in zip(t.mWheel, (0.9, 0.91, 0.92, 0.93)):
            w.mWear = wear
        t.mDentSeverity[0], t.mDentSeverity[3] = 2, 1
        t.mVehicleModel = b"Model X"
        t.mFrontTireCompoundName = t.mRearTireCompoundName = b"Soft"
        text = (b'<Incident et="12.0">A Rival(3) reported contact (0.8) with another vehicle Test Driver(7)</Incident>'
                b'<Incident et="13.5">A Rival(3) reports new suspension damage</Incident>')
        self.game.data.scoring.scoringStream = text
        self.game.data.scoring.scoringStreamSize = len(text)
        self.game.publish(500.0)
        s = self.src.poll()
        o = next(c for c in s.cars if c.id == 3)
        d = o.pit_detail
        self.assertAlmostEqual(d["fuel"], 128 / 255, places=3)
        self.assertEqual((d["pit_state"], d["control"], d["penalties"], d["garage"], d["slot"]), (3, "online", 1, False, True))
        self.assertEqual((d["wear"], d["dents"], d["model"]), ([0.9, 0.91, 0.92, 0.93], 3, "Model X"))
        self.assertEqual(d["driver_key"], stopwatch.driver_key("A Rival"))
        self.assertNotIn("Rival", json.dumps(d))
        self.assertEqual(o.compound, "Soft")
        self.assertEqual(next(c for c in s.cars if c.id == 7).pit_detail["control"], "player")
        self.assertEqual(s.extra["stream_events"], [
            {"kind": "contact", "car": 3, "other": 7, "force": 0.8, "et": 12.0},
            {"kind": "damage", "car": 3, "part": "suspension", "et": 13.5}])
        self.assertNotIn("Rival", json.dumps(s.extra["stream_events"]))
        # An empty slot: no wear, no dents (not known), not zero.
        t.mID = 99
        self.game.publish(501.0)
        d = next(c for c in self.src.poll().cars if c.id == 3).pit_detail
        self.assertEqual((d["slot"], d["wear"], d["dents"]), (False, None, None))

    def test_the_stream_parsed_by_slot_number(self):
        got = lmu.parse_stream("lower case name(4) reported contact (1.25)\nx(9) reports new engine damage", 7.0)
        self.assertEqual(got, [{"kind": "contact", "car": 4, "other": None, "force": 1.25, "et": 7.0},
                               {"kind": "damage", "car": 9, "part": "engine", "et": 7.0}])
        got = lmu.parse_stream('<Penalty Driver="Someone" ID="29" Penalty="Stop/Go" Time="10" Reason="x" et="40.5">')
        self.assertEqual(got, [{"kind": "penalty", "car": 29, "penalty": "stop-go", "s": 10.0, "et": 40.5}])
        self.assertEqual(lmu.parse_standings_fields([{"slotID": 1, "driverName": "N", "fuelFraction": 0.5}, 3]),
                         ["driverName", "fuelFraction", "slotID"])
        self.assertIsNone(lmu.parse_standings_fields({}))

    def test_a_stream_it_cannot_read_never_fails_the_poll(self):
        # A force that is not a number: the line is left out, never an error.
        self.assertEqual(lmu.parse_stream("x(4) reported contact (.)\ny(5) reported contact (1.2.3)"), [])
        self.assertEqual(lmu.safe_stream("x(4) reported contact (0.5)", 3.0)[0]["force"], 0.5)
        # Items with a time of their own, and a stream of unclosed tags read quickly.
        got = lmu.parse_stream('<Incident et="9.5">a(2) reported contact (0.4) with another vehicle b(6)</Incident>')
        self.assertEqual(got, [{"kind": "contact", "car": 2, "other": 6, "force": 0.4, "et": 9.5}])
        t0 = time.perf_counter()
        lmu.parse_stream("<Incident>x " * 6000)
        self.assertLess(time.perf_counter() - t0, 0.3)

    def test_waits_when_the_game_is_not_running(self):
        src = lmu.LmuSource(cache_dir=None, map_name=self.game.name + "_absent", web_api_port=None)
        with self.assertRaises(SourceNotReady):
            src.poll()

    def test_waits_until_a_session_is_loaded(self):
        self.game.data.scoring.scoringInfo.mNumVehicles = 0
        self.game.publish(10.0)
        with self.assertRaises(SourceNotReady):
            self.src.poll()

    def test_the_players_car_model_and_tank_are_given_and_never_the_entry_name(self):
        # For the car book (datarun.py): the car MODEL, read from the telemetry. The entry's name
        # holds the team's, so it is never what is given.
        self.game.publish(500.0)
        s = self.src.poll()
        self.assertIsNone(s.extra["car"])                       # the model not read yet: None, not the entry name
        self.assertAlmostEqual(s.extra["capacity_l"], 100.0)
        self.tele.mVehicleModel = b"Model GT3 Evo"
        self.game.publish(501.0)
        s = self.src.poll()
        self.assertEqual(s.extra["car"], "Model GT3 Evo")
        self.assertAlmostEqual(s.extra["capacity_l"], 100.0)
        self.assertNotIn("Custom Team", json.dumps(s.extra, default=str))

    def test_the_flat_flags_and_the_tyre_pressures_are_given(self):
        # For the puncture watch (punctures.py): mFlat and mPressure (kPa) per wheel, FL FR RL RR.
        for w, kpa in zip(self.tele.mWheel, (182.5, 181.0, 171.25, 170.0)):
            w.mPressure = kpa
        self.tele.mWheel[2].mFlat = True
        self.game.publish(500.0)
        s = self.src.poll()
        self.assertEqual(s.extra["tyre_flat"], [False, False, True, False])
        self.assertEqual(s.extra["tyre_pressure_kpa"], [182.5, 181.0, 171.25, 170.0])
        self.tele.mWheel[2].mFlat = False
        self.tele.mWheel[1].mPressure = float("nan")
        self.game.publish(501.0)
        s = self.src.poll()
        self.assertEqual((s.extra["tyre_flat"], s.extra["tyre_pressure_kpa"]),
                         ([False] * 4, [182.5, None, 171.25, 170.0]))

    def test_the_brake_temperatures_are_given_in_celsius(self):
        # For the brake warning (brakes.py): mBrakeTemp is in kelvin, given as C, FL FR RL RR.
        self.game.publish(500.0)
        self.assertIsNone(self.src.poll().extra["brake_temps_c"])     # not filled (0 K): none
        for w, k in zip(self.tele.mWheel, (873.15, 893.65, 673.15, 683.15)):
            w.mBrakeTemp = k
        self.game.publish(501.0)
        self.assertEqual(self.src.poll().extra["brake_temps_c"], [600.0, 620.5, 400.0, 410.0])
        self.tele.mWheel[3].mBrakeTemp = float("nan")
        self.game.publish(502.0)
        self.assertIsNone(self.src.poll().extra["brake_temps_c"])

    def test_the_wheel_and_bodywork_off_flags_are_given(self):
        # For the lost-part watch (lostparts.py): each wheel's mDetached, FL FR RL RR, and the car's own.
        self.game.publish(500.0)
        s = self.src.poll()
        self.assertEqual((s.extra["wheel_detached"], s.extra["part_detached"]), ([False] * 4, False))
        self.tele.mWheel[1].mDetached = True
        self.tele.mDetached = True
        self.game.publish(501.0)
        s = self.src.poll()
        self.assertEqual((s.extra["wheel_detached"], s.extra["part_detached"]), ([False, True, False, False], True))

    def test_the_games_own_gaps_are_given_in_a_race(self):
        # mTimeBehindNext / mLapsBehindNext and mTimeBehindLeader / mLapsBehindLeader (engineer._game_gap):
        # the player is P2, the Hypercar P1.
        self.me.mTimeBehindNext, self.me.mLapsBehindNext = 3.25, 0
        self.me.mTimeBehindLeader, self.me.mLapsBehindLeader = 3.25, 0
        self.game.publish(500.0)
        cars = {c.id: c for c in self.src.poll().cars}
        self.assertEqual((cars[7].behind_leader, cars[7].behind_next), ((0, 3.25), (0, 3.25)))
        self.assertEqual((cars[3].behind_leader, cars[3].behind_next), ((0, 0.0), None))     # the leader
        # Not filled (0 laps and 0.0 s behind from a car that is not leading), or no number: none.
        self.me.mTimeBehindNext = self.me.mTimeBehindLeader = 0.0
        self.game.publish(501.0)
        cars = {c.id: c for c in self.src.poll().cars}
        self.assertEqual((cars[7].behind_leader, cars[7].behind_next), (None, None))
        self.me.mTimeBehindNext, self.me.mLapsBehindLeader, self.me.mTimeBehindLeader = float("nan"), 1, 4.0
        self.game.publish(502.0)
        cars = {c.id: c for c in self.src.poll().cars}
        self.assertEqual((cars[7].behind_leader, cars[7].behind_next), ((1, 4.0), None))
        # Outside a race the gaps are best-lap differences: the game's are not given.
        self.game.data.scoring.scoringInfo.mSession = 1
        self.game.publish(503.0)
        cars = {c.id: c for c in self.src.poll().cars}
        self.assertEqual((cars[7].behind_leader, cars[3].behind_leader), (None, None))

    def test_game_gap(self):
        self.assertEqual(lmu.game_gap(0, 2.5, 3, True), (0, 2.5))
        self.assertEqual(lmu.game_gap(2, 0.0, 3, True), (2, 0.0))                 # whole laps behind
        self.assertEqual(lmu.game_gap(0, 7.0, 1, True), (0, 0.0))                 # the leader itself
        self.assertIsNone(lmu.game_gap(0, 7.0, 1, False))                        # nobody ahead of it
        for laps, secs in ((0, 0.0), (0, -1.0), (-1, 3.0), (0, float("inf")), (0, float("nan")), (0, 1e9)):
            self.assertIsNone(lmu.game_gap(laps, secs, 4, True), (laps, secs))

    def test_snapshot_fields(self):
        self.me.mLastLapTime, self.me.mLastSector1, self.me.mLastSector2 = 100.0, 30.0, 70.0
        self.me.mBestLapTime, self.me.mNumPitstops, self.me.mInPits = 99.5, 2, False
        self.me.mLapStartET, self.other.mLapStartET = 470.5, 9999.0
        self.game.publish(500.0)
        s = self.src.poll()
        self.assertEqual(next(c for c in s.cars if c.id == 7).lap_start_s, 470.5)
        self.assertIsNone(next(c for c in s.cars if c.id == 3).lap_start_s)     # a time in the future is not believed
        self.assertEqual((s.extra["max_laps"], s.extra["player_finished"]), (None, False))
        self.assertAlmostEqual(s.extra["clock_left_s"], 3100.0)
        self.assertEqual((s.track_name, s.track_length_m, s.player_id), ("Test Ring", LENGTH, 7))
        self.assertAlmostEqual(s.elapsed_s, 500.0)
        self.assertAlmostEqual(s.time_left_s, 3100.0)
        self.assertEqual((s.flag, s.yellow_sectors, s.finished), ("green", [False, False, False], False))
        self.assertAlmostEqual(s.fuel_l, 60.0)
        self.assertAlmostEqual(s.fuel_capacity_l, 100.0)
        self.assertAlmostEqual(s.energy_pct, 80.0, places=4)
        self.assertEqual([round(t, 3) for t in s.tyre_tread_pct], [95.0, 94.0, 97.0, 96.0])
        self.assertEqual(s.tyre_compound, "Medium")
        me = next(c for c in s.cars if c.id == 7)
        self.assertEqual((me.number, me.driver, me.cls, me.place, me.laps), ("397", "Test Driver", "LMGT3", 2, 3))
        self.assertAlmostEqual(me.lap_frac, 0.1)
        self.assertAlmostEqual(me.speed_kph, 252.0)
        self.assertAlmostEqual(me.x, RADIUS * math.cos(2 * math.pi * 0.1))
        self.assertAlmostEqual(me.y, RADIUS * math.sin(2 * math.pi * 0.1))
        self.assertEqual((me.last_lap_s, me.best_lap_s, me.pit_stops), (100.0, 99.5, 2))
        self.assertEqual([round(x, 6) for x in me.last_sectors], [30.0, 40.0, 30.0])
        rival = next(c for c in s.cars if c.id == 3)
        self.assertEqual((rival.number, rival.cls), ("8", "Hypercar"))

    def test_sectors_of_the_lap_in_progress_and_the_lap_invalid_flag(self):
        # mCurSector1 is sector 1 once it is done; mCurSector2 is sectors 1 + 2 once sector 2 is.
        self.me.mCurSector1, self.me.mCurSector2 = -1.0, -1.0
        self.game.publish(500.0)
        s = self.src.poll()
        me = next(c for c in s.cars if c.id == 7)
        self.assertIsNone(me.cur_sectors)
        self.assertFalse(s.extra["lap_invalid"])
        self.me.mCurSector1 = 30.25
        self.game.publish(501.0)
        self.assertEqual(next(c for c in self.src.poll().cars if c.id == 7).cur_sectors, (30.25,))
        self.me.mCurSector2 = 70.75
        self.tele.mLapInvalidated = True
        self.game.publish(502.0)
        s = self.src.poll()
        self.assertEqual(next(c for c in s.cars if c.id == 7).cur_sectors, (30.25, 40.5))
        self.assertTrue(s.extra["lap_invalid"])

    def test_engineer_finds_a_new_best_sector_from_the_games_times(self):
        eng = Engineer(log_dir=None)

        def at(et, dist, laps, lap_start, cur1=-1.0, cur2=-1.0, last=None):
            self.game.place_car(self.me, dist, laps)
            self.me.mLapStartET, self.me.mCurSector1, self.me.mCurSector2 = lap_start, cur1, cur2
            if last:
                self.me.mLastSector1, self.me.mLastSector2, self.me.mLastLapTime = last
            self.game.publish(et)
            return eng.update(self.src.poll())

        at(100.0, 600.0, 3, 94.0)                                   # joined part-way round lap 4
        at(115.0, 2000.0, 3, 94.0, 20.5)                            # its sector 1 was not all seen
        at(135.0, 4300.0, 3, 94.0, 20.5, 40.5)                      # sector 2: the first, not news
        s = at(155.0, 60.0, 4, 154.5, last=(20.5, 40.5, 60.5))      # sector 3 with the lap: the first
        self.assertEqual(s["player"]["best_sectors"], [None, 20.0, 20.0])
        s = at(175.0, 2000.0, 4, 154.5, 20.2)                       # sector 1: the first that counts
        self.assertIsNone(s["fastest_sector"])
        s = at(195.0, 4300.0, 4, 154.5, 20.2, 40.0)                 # sector 2 in 19.8: a new best
        self.assertEqual({k: s["fastest_sector"][k] for k in ("sector", "time_s", "lap")}, {"sector": 2, "time_s": 19.8, "lap": 5})
        self.assertEqual(s["player"]["best_sectors"], [20.2, 19.8, 20.0])
        self.assertEqual(PitCalls().update(s), ["Fastest sector 2, 19.80."])

    def test_the_lap_befores_sector_times_still_showing_are_not_this_laps(self):
        # Not seen live either way: if the game keeps mCurSector1/2 after the line until each
        # sector is done again, they equal mLastSector1/2 and are not this lap's.
        self.me.mLastSector1, self.me.mLastSector2, self.me.mLastLapTime = 30.25, 70.75, 100.0
        self.me.mCurSector1, self.me.mCurSector2 = 30.25, 70.75
        self.game.publish(500.0)
        self.assertIsNone(next(c for c in self.src.poll().cars if c.id == 7).cur_sectors)
        self.me.mCurSector1 = 31.0                                  # sector 1 done again; sector 2 not yet
        self.game.publish(501.0)
        self.assertEqual(next(c for c in self.src.poll().cars if c.id == 7).cur_sectors, (31.0,))

    def test_no_false_best_from_the_lap_befores_sector_2_still_showing(self):
        eng = Engineer(log_dir=None)

        def at(et, dist, laps, lap_start, cur1=-1.0, cur2=-1.0, last=None):
            self.game.place_car(self.me, dist, laps)
            self.me.mLapStartET, self.me.mCurSector1, self.me.mCurSector2 = lap_start, cur1, cur2
            if last:
                self.me.mLastSector1, self.me.mLastSector2, self.me.mLastLapTime = last
            self.game.publish(et)
            return eng.update(self.src.poll())

        at(100.0, 600.0, 3, 94.0)                                   # joined part-way round lap 4
        at(115.0, 2000.0, 3, 94.0, 20.5)
        at(135.0, 4300.0, 3, 94.0, 20.5, 40.5)                      # sector 2 in 20.0: the first
        # Over the line; the game still shows this lap's sectors as the lap in progress.
        at(155.0, 60.0, 4, 154.5, 20.5, 40.5, last=(20.5, 40.5, 60.5))
        at(175.0, 2000.0, 4, 154.5, 20.5, 40.5)
        at(176.5, 2100.0, 4, 154.5, 22.0, 40.5)                     # sector 1 done again, in 22.0
        s = at(196.0, 4300.0, 4, 154.5, 22.0, 40.5)                 # past sector 2; its time not in yet
        self.assertIsNone(s["fastest_sector"])                      # not "sector 2 in 18.5"
        self.assertEqual(s["player"]["best_sectors"][1], 20.0)
        self.assertEqual(PitCalls().update(s), [])

    def test_car_without_virtual_energy_reports_none(self):
        self.tele.mVirtualEnergy = 0.0
        self.game.publish(500.0)
        self.assertIsNone(self.src.poll().energy_pct)

    def test_finds_player_telemetry_when_the_slot_index_is_wrong(self):
        self.game.data.telemetry.playerVehicleIdx = 1
        self.game.publish(500.0)
        self.assertAlmostEqual(self.src.poll().fuel_l, 60.0)

    def test_local_yellows_and_never_a_full_course_yellow(self):
        # Le Mans Ultimate has no safety car and no working full-course yellow: only local yellows,
        # which do not slow the field. So the reader never reports one (None: "this game has none").
        info = self.game.data.scoring.scoringInfo
        info.mSectorFlag[lmu.SECTOR_FLAG_INDEX[1]] = lmu.SECTOR_FLAG_YELLOW       # sector 2
        self.game.publish(500.0)
        s = self.src.poll()
        self.assertEqual((s.flag, s.yellow_sectors), ("green", [False, True, False]))
        self.assertIsNone(s.extra["full_course_yellow"])
        for i in lmu.SECTOR_FLAG_INDEX:                                           # every sector at once
            info.mSectorFlag[i] = lmu.SECTOR_FLAG_YELLOW
        self.game.publish(500.5)
        s = self.src.poll()
        self.assertEqual((s.flag, s.yellow_sectors), ("green", [True, True, True]))
        self.assertIsNone(s.extra["full_course_yellow"])
        self.assertFalse(full_course_yellow(s))
        self.assertFalse(has_full_course_yellow(s))
        # Game phase 6, rFactor 2's full-course yellow: the game may still show its message, but no
        # rule slows the cars. Passed on as lit sectors and nothing more.
        info.mGamePhase = 6
        self.game.publish(501.0)
        s = self.src.poll()
        self.assertEqual((s.flag, s.yellow_sectors), ("yellow", [True, True, True]))
        self.assertIsNone(s.extra["full_course_yellow"])
        self.assertFalse(full_course_yellow(s))

    def test_finish(self):
        # The leader takes the flag: the session is over, the player still has the lap to finish.
        self.game.data.scoring.scoringInfo.mGamePhase = 8
        self.game.publish(3650.0)
        s = self.src.poll()
        self.assertEqual((s.finished, s.extra["player_finished"]), (True, False))
        self.me.mFinishStatus = 1
        self.game.publish(3700.0)
        s = self.src.poll()
        self.assertTrue(s.finished)
        self.assertEqual(s.flag, "finish")
        self.assertTrue(s.extra["player_finished"])
        self.assertIsNone(s.extra["clock_left_s"])                  # the clock has run out

    def test_the_chequered_flag_at_the_players_finish(self):
        # state["chequered"] (engineer.py): from mFinishStatus, the player's own; never the leader's.
        eng = Engineer(log_dir=None)
        self.game.publish(3500.0)
        self.assertIsNone(eng.update(self.src.poll())["chequered"])
        self.game.data.scoring.scoringInfo.mGamePhase = 8            # the leader takes the flag
        self.game.place_car(self.other, 20.0, 5)
        self.game.publish(3650.0)
        st = eng.update(self.src.poll())
        self.assertTrue(st["session"]["finished"])
        self.assertIsNone(st["chequered"])
        self.me.mFinishStatus = 1                                   # now the player
        self.game.place_car(self.me, 15.0, 4)
        self.game.publish(3700.0)
        st = eng.update(self.src.poll())
        self.assertTrue(st["player"]["finished"])
        self.assertIsInstance(st["chequered"]["id"], int)
        # The app started after the line: the game already says finished, and that is an old finish.
        late = Engineer(log_dir=None)
        self.game.publish(3710.0)
        self.assertIsNone(late.update(self.src.poll())["chequered"])

    def test_no_chequered_flag_for_a_car_out_of_the_race(self):
        # A DNF (2) or DQ (3) the game gives as the leader takes the flag: the car is "finished" but
        # never crossed the line to finish (CarSnap.out, engineer._note_chequered).
        info = self.game.data.scoring.scoringInfo
        for status in (2, 3):
            with self.subTest(status=status):
                info.mGamePhase, self.me.mFinishStatus = 5, 0
                self.game.place_car(self.other, 900.0, 3)
                src = lmu.LmuSource(cache_dir=self.tmp.name, map_name=self.game.name, web_api_port=None)
                eng = Engineer(log_dir=None)
                for et, dist in ((3300.0, 600.0), (3400.0, 3000.0), (3500.0, 5000.0)):
                    self.game.place_car(self.me, dist, 3)
                    self.game.publish(et)
                    self.assertIsNone(eng.update(src.poll())["chequered"])
                info.mGamePhase, self.me.mFinishStatus = 8, status
                self.game.place_car(self.other, 20.0, 5)
                self.game.publish(3650.0)
                st = eng.update(src.poll())
                self.assertTrue(st["player"]["finished"])
                self.assertFalse(eng._final["early"])            # not caught by the stopped-early rule
                self.assertIsNone(st["chequered"])

    def test_no_chequered_flag_outside_a_race(self):
        info = self.game.data.scoring.scoringInfo
        for session in (1, 5, 9):                                   # practice, qualifying, warm-up
            with self.subTest(session=session):
                info.mSession, info.mGamePhase, self.me.mFinishStatus = session, 5, 0
                src = lmu.LmuSource(cache_dir=self.tmp.name, map_name=self.game.name, web_api_port=None)
                eng = Engineer(log_dir=None)
                self.game.place_car(self.me, 600.0, 3)
                self.game.publish(3500.0)
                eng.update(src.poll())
                info.mGamePhase, self.me.mFinishStatus = 8, 1
                self.game.place_car(self.me, 15.0, 4)
                self.game.publish(3700.0)
                # Over the line after the clock (the lap after the clock, ClockLap): that update still
                # counts the lap, the next one is the finish.
                st = eng.update(src.poll())
                self.assertFalse(st["session"]["finished"])
                self.game.publish(3701.0)
                st = eng.update(src.poll())
                self.assertTrue(st["player"]["finished"])
                self.assertIsNone(st["chequered"])

    def test_lap_limited_race_estimates_time_left(self):
        info = self.game.data.scoring.scoringInfo
        info.mEndET, info.mMaxLaps = 0.0, 10
        self.other.mBestLapTime, self.me.mBestLapTime = 100.0, 110.0
        self.game.place_car(self.other, 3000.0, 4)
        self.game.publish(500.0)
        s = self.src.poll()
        self.assertAlmostEqual(s.time_left_s, 550.0)
        # The lap limit itself, and no clock, go along for the race-length forecast.
        self.assertEqual((s.extra["max_laps"], s.extra["clock_left_s"]), (10, None))
        state = Engineer(log_dir=None).update(s)
        self.assertEqual(state["player"]["race_laps"], 9)           # the leader is a lap and a half up the road

    def test_grid_before_the_start_is_the_start_of_lap_one(self):
        self.game.data.scoring.scoringInfo.mGamePhase = 4
        self.game.place_car(self.me, LENGTH - 80.0, 0, speed=0.0)
        self.game.place_car(self.other, LENGTH - 20.0, 0, speed=0.0)
        self.game.publish(30.0)
        s = self.src.poll()
        self.assertTrue(all(c.lap_frac == 0.0 and c.laps == 0 for c in s.cars))
        self.assertTrue(s.extra["no_racing"])
        det = IncidentDetector()
        for et in (40.0, 45.0, 50.0):
            self.game.publish(et)
            det.update(self.src.poll())
        self.assertEqual(det.incidents, [])               # standing on the grid is not an incident
        self.game.data.scoring.scoringInfo.mGamePhase = 5
        self.game.place_car(self.me, 150.0, 0)
        self.game.publish(60.0)
        me = next(c for c in self.src.poll().cars if c.id == 7)
        self.assertAlmostEqual(me.lap_frac, 0.025)

    def test_a_rolling_start_is_not_a_field_of_incidents(self):
        # Formation lap: the cars crawl round together before the race has gone green.
        info = self.game.data.scoring.scoringInfo
        info.mGamePhase = 3
        det = IncidentDetector()
        for i in range(30):
            self.game.place_car(self.me, 1000.0 + 5.0 * i, 0, speed=5.0)
            self.game.place_car(self.other, 1100.0 + 5.0 * i, 0, speed=5.0)
            self.game.publish(30.0 + i)
            s = self.src.poll()
            self.assertTrue(s.extra["no_racing"])
            det.update(s)
        info.mGamePhase = 5                               # green: the first seconds are still the start
        for i in range(10):
            self.game.place_car(self.me, 1200.0 + 30.0 * i, 0, speed=30.0)
            self.game.publish(60.0 + i)
            s = self.src.poll()
            self.assertTrue(s.extra["no_racing"])
            det.update(s)
        self.assertEqual(det.incidents, [])
        # Once the race is under way a car that stays stopped out there is an incident.
        self.game.place_car(self.me, 3000.0, 0)
        for et in (80.0, 82.0, 84.0):
            self.game.publish(et)
            s = self.src.poll()
            self.assertFalse(s.extra["no_racing"])
            det.update(s)
        self.assertEqual([i["number"] for i in det.incidents], ["8"])

    def test_cars_in_the_garage_or_the_pit_lane_are_not_on_track(self):
        self.game.data.scoring.scoringInfo.mSession = 1   # practice: nothing but this keeps them quiet
        self.game.place_car(self.other, 900.0, 3, speed=0.0)
        det = IncidentDetector()
        for et, garage, pit_lane in ((500.0, True, False), (505.0, True, False), (510.0, False, True),
                                     (515.0, False, True)):
            self.other.mInGarageStall, self.other.mInPits = garage, pit_lane
            self.game.publish(et)
            s = self.src.poll()
            self.assertFalse(s.extra["no_racing"])
            self.assertTrue(next(c for c in s.cars if c.id == 3).in_pit)
            det.update(s)
        self.assertEqual(det.incidents, [])

    def drive_lap(self, start_et=100.0, laps_done=3):
        """Both cars go round at 50 m/s, 5 samples a second: the player from just before the line,
        once round and on past MAP_PIT_MARGIN_S (so its whole lap is drawn); returns the last snapshot."""
        et, snap, dist = start_et, None, -100.0
        while dist < LENGTH + 50.0 * (lmu.MAP_PIT_MARGIN_S + 1.0):
            self.game.place_car(self.me, dist % LENGTH, laps_done + int(dist // LENGTH), speed=50.0)
            other = dist + 3000.0
            self.game.place_car(self.other, other % LENGTH, laps_done + int(other // LENGTH), speed=50.0)
            self.tele.mFuel = 60.0 - 3.0 * dist / LENGTH
            self.game.publish(et)
            snap = self.src.poll()
            dist += 10.0
            et += 0.2
        return snap

    # -- the map: whole clean laps only ------------------------------------------------------------
    PIT_OFFSET = 40.0                                     # the pit lane and its roads: 40 m inside the track

    def put(self, v, dist, laps, offset=0.0, speed=50.0, pit=False, garage=False):
        """A car at this lap distance, `offset` metres inside the racing line (the circle)."""
        self.game.place_car(v, dist % LENGTH, laps, speed=speed)
        a = 2 * math.pi * (dist % LENGTH) / LENGTH
        v.mPos.x, v.mPos.z = (RADIUS - offset) * math.cos(a), (RADIUS - offset) * math.sin(a)
        v.mInPits, v.mInGarageStall = pit, garage

    def drive_out_laps_and_in(self, clean_laps=2, et=100.0):
        """The player's session: out of the garage (box at 0.90), down the pit lane (in the pits to 0.96),
        along the pit exit road over the line (out of the pits, still off the track) and onto the track
        at 0.10; `clean_laps` whole laps; then off the track at 0.93 onto the pit entry road, over the
        line, into the pit lane at 0.03 and the box at 0.06. The rival sits in its garage."""
        self.put(self.other, 900.0, 3, speed=0.0, pit=True, garage=True)
        box = 0.90 * LENGTH
        dist, laps = box, 0
        for _ in range(10):                               # in the garage, then off down the pit lane
            self.put(self.me, dist, laps, offset=self.PIT_OFFSET, speed=0.0, pit=True, garage=True)
            self.game.publish(et)
            self.src.poll()
            et += 0.2
        while dist < 0.96 * LENGTH:                       # the pit lane at the limit
            self.put(self.me, dist, laps, offset=self.PIT_OFFSET, speed=16.0, pit=True)
            self.game.publish(et)
            self.src.poll()
            dist += 3.2
            et += 0.2
        join, end = (1.08 * LENGTH, 1.10 * LENGTH), (clean_laps + 1.93) * LENGTH
        while dist < end:                                 # the exit road, the clean laps
            off = self.PIT_OFFSET if dist < join[0] else self.PIT_OFFSET * max(0.0, join[1] - dist) / (join[1] - join[0])
            self.put(self.me, dist, laps + int(dist // LENGTH), offset=off)
            self.game.publish(et)
            self.src.poll()
            dist += 10.0
            et += 0.2
        lane, stop = end + 0.10 * LENGTH, end + 0.13 * LENGTH
        while dist < stop:                                # the entry road, over the line, into the pit lane
            off = self.PIT_OFFSET * min(1.0, (dist - end) / (0.02 * LENGTH))
            pit = dist >= lane
            self.put(self.me, dist, laps + int(dist // LENGTH), offset=off, speed=16.0 if pit else 50.0, pit=pit)
            self.game.publish(et)
            self.src.poll()
            dist += 3.2 if pit else 10.0
            et += 0.2
        for _ in range(200):                              # stopped in the box
            self.put(self.me, stop, laps + int(stop // LENGTH), offset=self.PIT_OFFSET, speed=0.0, pit=True)
            self.game.publish(et)
            self.src.poll()
            et += 0.2
        return et

    def assert_on_the_racing_line(self, rows):
        self.assertTrue(rows)
        for x, y, frac in rows:
            self.assertAlmostEqual(math.hypot(x, y), RADIUS, delta=0.2, msg=f"a point off the track at {frac}")

    def test_the_map_is_drawn_from_whole_clean_laps_never_the_pit_roads(self):
        # The user's case: the map began at the pit box, so the pit exit and entry roads (off the track,
        # but out of the pits to the game) were drawn, and later laps looked to be off the track.
        self.game.data.scoring.scoringInfo.mSession = 1
        self.drive_out_laps_and_in(clean_laps=2)
        self.assertTrue(self.src.track_extra()["complete"])
        rows = self.src.track_outline()
        self.assertGreater(len(rows), 0.985 * self.src._outline.n - 1)
        self.assert_on_the_racing_line(rows)
        saved = json.loads((Path(self.tmp.name) / "test-ring.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["outline_v"], lmu.OUTLINE_V)
        self.assert_on_the_racing_line(saved["outline"])

    def test_no_clean_lap_no_map(self):
        # Out of the pits and straight back in: the out-lap and the in-lap, nothing drawn at all.
        self.game.data.scoring.scoringInfo.mSession = 1
        self.drive_out_laps_and_in(clean_laps=0)
        self.assertFalse(self.src.track_extra()["complete"])
        self.assertEqual(self.src.track_outline(), [])
        self.assertFalse((Path(self.tmp.name) / "test-ring.json").exists())

    def test_the_in_lap_is_not_drawn(self):
        # The out-lap, then one lap from the line to the line that ran onto the pit entry road before the
        # line (out of the pits to the game) and into the pit lane just after it: the in-lap. Not drawn.
        self.game.data.scoring.scoringInfo.mSession = 1
        self.drive_out_laps_and_in(clean_laps=1)
        self.assertFalse(self.src.track_extra()["complete"])
        self.assertEqual(self.src.track_outline(), [])
        self.assertFalse((Path(self.tmp.name) / "test-ring.json").exists())

    def test_the_players_points_take_the_place_of_other_cars(self):
        outline = lmu._Outline("Test Ring", LENGTH, None)

        def half(r, start):                               # half a lap 5 m apart, at radius r
            return [((d % LENGTH) / LENGTH, r * math.cos(2 * math.pi * d / LENGTH), r * math.sin(2 * math.pi * d / LENGTH))
                    for d in range(int(start), int(start + LENGTH / 2), 5)]

        outline.add_lap(half(RADIUS + 5.0, 0.0), False)  # another car's line, then the player's over it
        outline.add_lap(half(RADIUS, 0.0), True)
        outline.add_lap(half(RADIUS + 5.0, 0.0), False)  # and another car's again: the player's stays
        self.assertFalse(outline.complete)
        for x, y, frac in outline.rows():
            self.assertAlmostEqual(math.hypot(x, y), RADIUS, delta=1.0, msg=f"another car's point at {frac}")
        outline.add_lap(half(RADIUS + 5.0, LENGTH / 2), False)   # the other half from another car fills it
        self.assertTrue(outline.complete)

    def test_an_old_map_is_shown_until_clean_laps_draw_it_again(self):
        # A map saved by an earlier version (no "outline_v"), with the pit exit road drawn into it,
        # and the pit lane measured from the player's stops in the same file.
        old = [[round((RADIUS - (self.PIT_OFFSET if i < 10 else 0.0)) * math.cos(2 * math.pi * i / 200), 1),
                round((RADIUS - (self.PIT_OFFSET if i < 10 else 0.0)) * math.sin(2 * math.pi * i / 200), 1),
                round(i / 200, 4)] for i in range(200)]
        lane = {"entry_frac": [0.93], "note": "kept"}
        f = Path(self.tmp.name) / "test-ring.json"
        f.write_text(json.dumps({"name": "Test Ring", "length_m": LENGTH, "sector_ends": [0.3, 0.7],
                                 "outline": old, "pit_lane": lane}), encoding="utf-8")
        src = self.src = lmu.LmuSource(cache_dir=self.tmp.name, map_name=self.game.name, web_api_port=None)
        self.game.data.scoring.scoringInfo.mSession = 1
        self.game.publish(99.0)
        src.poll()
        self.assertTrue(src.track_extra()["complete"])
        self.assertEqual(src.track_outline(), old)       # shown meanwhile
        self.assertTrue(src._outline.redrawing)
        rev = src.outline_rev
        self.drive_out_laps_and_in(clean_laps=2)
        self.assertFalse(src._outline.redrawing)
        self.assertGreater(src.outline_rev, rev)
        rows = src.track_outline()
        self.assertGreater(len(rows), 300)
        self.assert_on_the_racing_line(rows)
        saved = json.loads(f.read_text(encoding="utf-8"))
        self.assertEqual(saved["outline_v"], lmu.OUTLINE_V)
        self.assertEqual(len(saved["outline"]), len(rows))
        self.assertEqual(saved["pit_lane"], lane)        # the pit lane kept in the same file
        again = lmu.LmuSource(cache_dir=self.tmp.name, map_name=self.game.name, web_api_port=None)
        again.poll()
        self.assertFalse(again._outline.redrawing)      # drawn the new way: kept for good
        self.assertEqual(again.track_outline(), rows)

    def test_a_lap_with_a_jump_or_a_stop_is_not_drawn(self):
        trails = lmu._LapTrails(LENGTH)

        def lap(et, jump_at=None, stop_at=None, offset=0.0):
            got = []
            for i in range(-5, 620):
                d = 10.0 * i
                a = 2 * math.pi * (d % LENGTH) / LENGTH
                r = RADIUS + (500.0 if jump_at is not None and abs(d - jump_at) < 15 else 0.0)
                speed = 0.0 if stop_at is not None and abs(d - stop_at) < 15 else 180.0
                got += trails.feed(1, et, (d % LENGTH) / LENGTH, r * math.cos(a), r * math.sin(a), speed,
                                   False, True)
                et += 0.2
            a = 2 * math.pi * 0.05
            for _ in range(120):                          # on past the line long enough to be drawn
                got += trails.feed(1, et, 0.05, RADIUS * math.cos(a), RADIUS * math.sin(a), 180.0, False, True)
                et += 0.2
            return et, got

        et, got = lap(0.0, jump_at=3000.0)                # put back somewhere else and back again
        self.assertEqual(got, [])
        et, got = lap(et + 1000.0, stop_at=3000.0)        # stopped out there (or in a box the game missed)
        self.assertEqual(got, [])
        et, got = lap(et + 1000.0)                        # a clean one
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0][1])

    def test_records_outline_and_sector_boundaries_then_reuses_them(self):
        self.game.publish(99.0)
        self.src.poll()
        self.assertFalse(self.src.track_extra()["complete"])
        snap = self.drive_lap()
        extra = self.src.track_extra()
        self.assertTrue(extra["complete"])
        rows = self.src.track_outline()
        self.assertGreater(len(rows), 300)
        self.assertEqual(rows, sorted(rows, key=lambda r: r[2]))
        for x, y, frac in rows[::25]:                    # every point is on the circle, at its lap distance
            self.assertAlmostEqual(math.hypot(x, y), RADIUS, delta=0.2)
            self.assertAlmostEqual(math.atan2(y, x) % (2 * math.pi), 2 * math.pi * frac, delta=0.01)
        self.assertAlmostEqual(extra["sector_ends"][0], 0.30, delta=0.004)
        self.assertAlmostEqual(extra["sector_ends"][1], 0.70, delta=0.004)
        self.assertEqual(snap.extra["sector_ends"], extra["sector_ends"])
        saved = json.loads((Path(self.tmp.name) / "test-ring.json").read_text(encoding="utf-8"))
        self.assertEqual(len(saved["outline"]), len(rows))
        again = lmu.LmuSource(cache_dir=self.tmp.name, map_name=self.game.name, web_api_port=None)
        again.poll()
        self.assertTrue(again.track_extra()["complete"])  # the map is there at once next time
        self.assertEqual(len(again.track_outline()), len(rows))

    def test_new_session_gets_a_new_id(self):
        self.game.publish(500.0)
        self.src.poll()
        first = self.src.session_id
        self.game.publish(501.0)
        self.src.poll()
        self.assertEqual(self.src.session_id, first)
        self.drive_lap(start_et=502.0)
        self.assertGreater(len(self.src.track_outline()), 300)
        self.game.publish(5.0)                             # clock went back: session restarted
        self.src.poll()
        second = self.src.session_id
        self.assertNotEqual(second, first)
        self.assertGreater(len(self.src.track_outline()), 300)     # same track: the map is kept
        self.game.data.scoring.scoringInfo.mTrackName = b"Other Ring"
        self.game.publish(6.0)
        self.src.poll()
        self.assertNotEqual(self.src.session_id, second)
        self.assertLessEqual(len(self.src.track_outline()), 2)     # new track: the map starts again

    def test_engineer_measures_fuel_from_live_laps(self):
        eng = Engineer(log_dir=None)
        et = 100.0
        for lap in range(3, 6):
            dist = 0.0
            while dist < LENGTH:
                self.game.place_car(self.me, dist, lap)
                self.tele.mFuel = 60.0 - 3.0 * ((lap - 3) + dist / LENGTH)
                self.tele.mVirtualEnergy = 0.80 - 0.05 * ((lap - 3) + dist / LENGTH)
                self.me.mLastLapTime = 100.0 if lap > 3 else 0.0
                self.game.publish(et)
                state = eng.update(self.src.poll())
                dist += 50.0
                et += 0.8
        self.assertAlmostEqual(state["player"]["fuel_per_lap"], 3.0, delta=0.05)
        self.assertAlmostEqual(state["player"]["energy_per_lap"], 5.0, delta=0.1)
        self.assertEqual(state["player"]["cls"], "LMGT3")
        self.assertTrue(state["plans"])

    def test_app_waits_for_the_game_then_follows_it(self):
        name = self.game.name + "_late"
        app = App(lambda: lmu.LmuSource(cache_dir=self.tmp.name, map_name=name, web_api_port=None),
                  log_dir=None, use_claude=False)
        waiting = json.loads(app.state_json)
        self.assertIn("Waiting for Le Mans Ultimate", waiting["waiting"])
        self.assertIn("speed", waiting["voice"])        # the voice can be picked before the game is running
        self.assertIsNotNone(app.waiting)

    # -- the game's web API ---------------------------------------------------
    def wait_for_api(self, src, keys):
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            if set(keys) <= set(src._api.values()):
                return
            time.sleep(0.05)
        self.fail(f"web API values never arrived: {src._api.values()}")

    def test_web_api_adds_tyres_pit_times_and_numbers(self):
        self.game.add_car(9, b"No Number", b"Unnamed Entry", b"LMP2", 3)
        api = FakeWebApi(WEB_API_PAGES)
        self.addCleanup(api.close)
        src = lmu.LmuSource(cache_dir=None, map_name=self.game.name, web_api_port=api.port)
        self.addCleanup(src.close)
        self.game.publish(500.0)
        first = src.poll()                                  # nothing fetched yet: still a full snapshot
        self.assertIsNone(first.extra["new_tyres_left"])
        self.assertIsNone(first.extra["pit_times"])
        self.wait_for_api(src, ("new_tyres", "menu_stop_s", "numbers", "pit_times"))
        s = src.poll()
        self.assertEqual(s.extra["new_tyres_left"], 14)
        self.assertEqual(s.extra["pit_times"], {"refuel_l_per_s": 4.0, "stationary_s": 2.0,
                                                "tyre_change_s": 12.0, "energy_pct_per_s": 2.5})
        self.assertAlmostEqual(s.extra["pit_menu_stop_s"], 6.15)
        numbers = {c.id: c.number for c in s.cars}
        self.assertEqual(numbers[7], "397")                 # the number in the car's name wins
        self.assertEqual(numbers[9], "23")                  # no number in the name: the API's is used

        state = Engineer(log_dir=None, tyre_sets=4).update(s)
        self.assertEqual(state["tyres"]["new_tyres_left"], 14)
        self.assertEqual(state["tyres"]["sets_left"], 3)    # 14 single tyres = 3 full sets
        self.assertEqual(state["pit_times"]["source"], "game")
        self.assertEqual(state["pit_times"]["refuel_l_per_s"], 4.0)
        self.assertEqual(state["pit_times"]["tyre_change_s"], 12.0)
        self.assertEqual(state["pit_times"]["menu_stop_s"], 6.2)
        self.assertGreater(api.hits, 3)
        self.assertEqual(api.methods, {"GET"})              # it only ever reads

    def test_web_api_missing_or_broken_changes_nothing(self):
        api = FakeWebApi({"/rest/garage/UIScreen/TireManagement": "not json at all",
                          "/rest/watch/standings": {"unexpected": "shape"},
                          "/rest/garage/UIScreen/RepairAndRefuel": {"pitStopTimes": {"times": {"FuelFillRate": 0}}}})
        self.addCleanup(api.close)
        src = lmu.LmuSource(cache_dir=None, map_name=self.game.name, web_api_port=api.port)
        self.addCleanup(src.close)
        self.game.publish(500.0)
        src.poll()
        deadline = time.monotonic() + 10.0
        while api.hits < 4 and time.monotonic() < deadline:
            time.sleep(0.05)
        s = src.poll()
        self.assertEqual(src._api.values(), {})
        self.assertIsNone(s.extra["new_tyres_left"])
        self.assertEqual(next(c for c in s.cars if c.id == 7).number, "397")
        state = Engineer(log_dir=None, tyre_sets=4).update(s)
        self.assertEqual(state["tyres"]["sets_left"], 3)    # counted the old way: 4 sets, 1 in use
        self.assertEqual(state["pit_times"]["source"], "assumed")

    def test_web_api_reads_the_pit_menu_fuel_ratio(self):
        menu = json.loads((DATA / "lmu_pit_menu_gt3.json").read_text(encoding="utf-8-sig"))
        api = FakeWebApi({**WEB_API_PAGES, "/rest/garage/PitMenu/receivePitMenu": menu})
        self.addCleanup(api.close)
        src = lmu.LmuSource(cache_dir=None, map_name=self.game.name, web_api_port=api.port)
        self.addCleanup(src.close)
        self.game.publish(500.0)
        first = src.poll()                                  # not read yet: nothing said about the menu
        for key in ("fuel_ratio_set", "fuel_ratio_max", "energy_target_set_pct", "pit_menu_fuel_item"):
            self.assertIsNone(first.extra[key])
        self.wait_for_api(src, ("pit_menu",))
        s = src.poll()
        self.assertEqual(s.extra["fuel_ratio_set"], 0.96)
        self.assertEqual(s.extra["fuel_ratio_max"], 1.2)
        self.assertEqual(s.extra["energy_target_set_pct"], 100)
        self.assertIs(s.extra["pit_menu_fuel_item"], False)
        state = Engineer(log_dir=None).update(s)
        self.assertTrue(state["player"]["ratio_mode"])
        self.assertEqual(state["player"]["ratio_set"], 0.96)
        self.assertEqual(state["player"]["energy_target_set_pct"], 100)
        self.assertEqual(api.methods, {"GET"})              # it only ever reads, the pit menu included

    def test_web_api_answers_that_start_with_a_byte_order_mark_are_read(self):
        bom = {path: "﻿" + json.dumps(page) for path, page in WEB_API_PAGES.items()}
        api = FakeWebApi(bom)
        self.addCleanup(api.close)
        src = lmu.LmuSource(cache_dir=None, map_name=self.game.name, web_api_port=api.port)
        self.addCleanup(src.close)
        self.game.publish(500.0)
        src.poll()
        self.wait_for_api(src, ("new_tyres", "pit_times"))
        self.assertEqual(src.poll().extra["new_tyres_left"], 14)
        self.assertEqual(api.methods, {"GET"})

    def test_web_api_parsers_reject_nonsense(self):
        self.assertIsNone(lmu.parse_new_tyres({"tireInventory": {"newTires": -1}}))
        self.assertIsNone(lmu.parse_new_tyres([]))
        self.assertIsNone(lmu.parse_pit_times({"pitStopTimes": {"times": {}}}))
        self.assertIsNone(lmu.parse_menu_stop({"total": "soon"}))
        self.assertEqual(lmu.parse_standings({"not": "a list"}), {})
        no_energy = lmu.parse_pit_times({"pitStopTimes": {"times": {
            "FuelFillRate": 3.0, "FourTireChange": 20.0, "virtualEnergyFillRate": 0.0}}})
        self.assertEqual(no_energy, {"refuel_l_per_s": 3.0, "stationary_s": 0.0, "tyre_change_s": 20.0})

    # -- the weather and every car's compound ------------------------------------------------
    def test_weather_from_the_scoring_info(self):
        info = self.game.data.scoring.scoringInfo
        info.mRaining, info.mAvgPathWetness, info.mMinPathWetness, info.mMaxPathWetness = 0.4, 0.3, 0.05, 0.6
        info.mTrackTemp, info.mAmbientTemp, info.mDarkCloud = 24.5, 17.0, 0.7
        info.mWind.x, info.mWind.y, info.mWind.z = 3.0, 0.0, 4.0
        self.game.publish(500.0)
        s = self.src.poll()
        w = s.weather
        self.assertEqual((w.rain, w.wetness, w.wetness_min, w.wetness_max), (0.4, 0.3, 0.05, 0.6))
        self.assertEqual((w.track_temp_c, w.air_temp_c, w.clouds, w.source), (24.5, 17.0, 0.7, "lmu"))
        self.assertAlmostEqual(w.wind_ms, 5.0)
        self.assertIsNone(w.declared_wet)
        self.assertEqual(s.extra["raining"], 0.4)                         # the old extra keys are kept
        self.assertEqual(s.extra["wetness"], 0.3)
        state = Engineer(log_dir=None).update(s)
        self.assertEqual(state["weather"]["wind_mph"], 11.2)
        self.assertEqual(state["weather"]["source"], "lmu")
        self.assertEqual((state["crossover"]["status"], state["crossover"]["call"]), ("none", None))

    def test_weather_out_of_range_or_not_a_number(self):
        info = self.game.data.scoring.scoringInfo
        info.mRaining, info.mAvgPathWetness, info.mMaxPathWetness = 1.7, float("nan"), -0.5
        info.mTrackTemp, info.mWind.x = float("inf"), float("nan")
        self.game.publish(500.0)
        w = self.src.poll().weather
        self.assertEqual((w.rain, w.wetness, w.wetness_max, w.track_temp_c, w.wind_ms), (1.0, None, 0.0, None, None))

    def test_every_cars_compound_from_its_telemetry_slot(self):
        rival = self.game.data.telemetry.telemInfo[1]
        rival.mFrontTireCompoundName = rival.mRearTireCompoundName = b"Wet"
        self.game.publish(500.0)
        s = self.src.poll()
        cars = {c.id: c for c in s.cars}
        self.assertEqual((cars[7].compound, cars[7].compound_from), ("Medium", "game"))
        self.assertEqual((cars[3].compound, cars[3].compound_from), ("Wet", "game"))
        rival.mRearTireCompoundName = b"Medium"
        self.game.publish(501.0)
        self.assertEqual(next(c for c in self.src.poll().cars if c.id == 3).compound, "Wet / Medium")
        rival.mFrontTireCompoundName = rival.mRearTireCompoundName = b""      # an empty slot: not known
        self.game.publish(502.0)
        s = self.src.poll()
        self.assertEqual([(c.compound, c.compound_from) for c in s.cars if c.id == 3], [(None, None)])
        state = Engineer(log_dir=None).update(s)
        row = next(r for r in state["cars"] if r["id"] == 3)
        self.assertEqual((row["compound"], row["compound_from"]), ("dry", "assumed"))   # the player's kind, assumed
        self.assertEqual(lmu.compound_name("Medium", "Medium"), "Medium")
        self.assertEqual(lmu.compound_name("N/A", "-"), None)
        self.assertEqual(lmu.compound_name("", "Wet"), "Wet")

    def test_pit_menu_tyres(self):
        menu = json.loads((DATA / "lmu_pit_menu_gt3.json").read_text(encoding="utf-8-sig"))
        self.assertEqual(lmu.parse_pit_tyres(menu), {"tyres": None, "options": ["Medium", "Wet"], "mixed": False})
        tyres = next(i for i in lmu._menu_items(menu) if i["name"] == "TIRES:")
        tyres["currentSetting"] = 2
        self.assertEqual(lmu.parse_pit_tyres(menu)["tyres"], "Wet")
        tyres["settings"].append({"text": "Mixed Tyres", "type": "Wet"})
        tyres["currentSetting"] = 3
        self.assertEqual((lmu.parse_pit_tyres(menu)["tyres"], lmu.parse_pit_tyres(menu)["mixed"]), (None, True))
        # Mixed in the TIRES item: the per-wheel items say what each wheel gets.
        wheel = lambda name, i: {"name": name, "currentSetting": i, "settings": [
            {"text": "No Change"}, {"text": "New Medium ", "type": "Medium"}, {"text": "New Wet ", "type": "Wet"}]}
        menu2 = {"pitMenu": [dict(tyres)] + [wheel(n, 2) for n in ("FL TIRE:", "FR TIRE:", "RL TIRE:", "RR TIRE:")]}
        self.assertEqual(lmu.parse_pit_tyres(menu2), {"tyres": "Wet", "options": ["Medium", "Wet", ], "mixed": False})
        menu3 = {"pitMenu": [wheel("FL TIRE:", 1), wheel("FR TIRE:", 1), wheel("RL TIRE:", 2), wheel("RR TIRE:", 2)]}
        self.assertEqual(lmu.parse_pit_tyres(menu3)["mixed"], True)
        self.assertIsNone(lmu.parse_pit_tyres({"pitMenu": [{"name": "FUEL:", "currentSetting": 0, "settings": []}]}))
        self.assertIsNone(lmu.parse_pit_tyres("nonsense"))
        self.assertIsNone(lmu.parse_pit_tyres({"pitMenu": [{"name": "TIRES:", "currentSetting": 9, "settings": []}]}))

    def test_tyre_management_compounds(self):
        page = json.loads((DATA / "lmu_tire_management.json").read_text(encoding="utf-8"))
        # The rear right has no new wet on offer: new wets are not offered for all four wheels.
        self.assertEqual(lmu.parse_tyre_compounds(page), {"available": ["Medium", "Wet"], "new_offered": ["Medium"]})
        page["tireInvGarageOptions"]["tireOptions"][3][1]["isUsed"] = False
        self.assertEqual(lmu.parse_tyre_compounds(page)["new_offered"], ["Medium", "Wet"])
        del page["tireInvGarageOptions"]
        self.assertEqual(lmu.parse_tyre_compounds(page), {"available": ["Medium", "Wet"], "new_offered": None})
        self.assertIsNone(lmu.parse_tyre_compounds({"tireInventory": {"newTires": 4}}))
        self.assertIsNone(lmu.parse_tyre_compounds({"optimalCompoundConditions": {"compounds": [{"type": " "}]}}))
        self.assertIsNone(lmu.parse_tyre_compounds([]))
        self.assertEqual(lmu.parse_new_tyres(page), 14)                    # the count stays as it was read

    def test_web_api_adds_the_compounds_and_the_pit_menu_tyres(self):
        menu = json.loads((DATA / "lmu_pit_menu_gt3.json").read_text(encoding="utf-8-sig"))
        next(i for i in lmu._menu_items(menu) if i["name"] == "TIRES:")["currentSetting"] = 2
        tire = json.loads((DATA / "lmu_tire_management.json").read_text(encoding="utf-8"))
        api = FakeWebApi({**WEB_API_PAGES, "/rest/garage/PitMenu/receivePitMenu": menu,
                          "/rest/garage/UIScreen/TireManagement": tire})
        self.addCleanup(api.close)
        src = lmu.LmuSource(cache_dir=None, map_name=self.game.name, web_api_port=api.port)
        self.addCleanup(src.close)
        self.game.publish(500.0)
        first = src.poll()
        self.assertNotIn("pit_menu_tyres", first.extra)                    # not read yet: not known
        self.assertEqual(first.extra["game"], "lmu")
        self.wait_for_api(src, ("pit_tyres", "compounds", "new_tyres"))
        s = src.poll()
        self.assertEqual(s.extra["compounds_available"], ["Medium", "Wet"])
        self.assertEqual(s.extra["compounds_new_offered"], ["Medium"])
        self.assertEqual((s.extra["pit_menu_tyres"], s.extra["pit_menu_tyres_mixed"]), ("Wet", False))
        self.assertEqual(s.extra["pit_menu_tyre_options"], ["Medium", "Wet"])
        self.assertNotIn("new_tyres_by_compound", s.extra)                 # the game does not count per compound
        state = Engineer(log_dir=None).update(s)
        c = state["compounds"]
        self.assertEqual((c["available"], c["pit_menu"], c["pit_menu_cat"]), (["Medium", "Wet"], "Wet", "wet"))
        self.assertEqual(c["player"], {"name": "Medium", "cat": "dry"})
        self.assertEqual(api.methods, {"GET"})                              # it only ever reads


WEB_API_PAGES = {     # cut-down copies of what the game answered on 11 December 2026
    "/rest/garage/UIScreen/TireManagement": {"tireInventory": {"maxAvailableTires": 14, "newTires": 14}},
    "/rest/strategy/pitstop-estimate": {"fuel": 5.68, "tires": 0.0, "total": 6.15, "ve": 6.15},
    "/rest/watch/standings": [{"slotID": 7, "carNumber": "77", "driverName": "Test Driver"},
                              {"slotID": 9, "carNumber": "23", "driverName": "No Number"}],
    "/rest/garage/UIScreen/RepairAndRefuel": {"pitStopTimes": {"times": {
        "FuelFillRate": 4.0, "FuelInsert": 1.0, "FuelRemove": 1.0, "FourTireChange": 12.0,
        "virtualEnergyFillRate": 0.025, "OnTheFlyPressure": False}}},
}


class FakeWebApi:
    """A stand-in for the game's web API on a free local port."""

    def __init__(self, pages):
        fake = self
        self.hits, self.methods = 0, set()

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                fake.hits += 1
                fake.methods.add(self.command)
                page = pages.get(self.path)
                body = (page if isinstance(page, str) else json.dumps(page)).encode()
                self.send_response(200 if self.path in pages else 404)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_POST = do_PUT = do_DELETE = do_GET

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


if __name__ == "__main__":
    unittest.main()
