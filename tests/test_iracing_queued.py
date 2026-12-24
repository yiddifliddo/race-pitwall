"""iRacing's side of the queued fixes (the ideas are CrewChief V4's, MIT licence; the code our own).

Invalid laps: a 1x (PlayerCarMyIncidentCount up by exactly 1: iRacing's four wheels off) marks the lap
in progress as not counted (CarSnap.lap_counts False, last_lap_counts False at the line), as an off
read from PlayerTrackSurface already did: not on the out-lap, not before a race's green, not while the
player is not driving, and a 1x a moment after the line that belongs to an off already seen on the lap
before is that lap's. The lap log says "incident_1x"; a best lap iRacing gives from such a lap is
replaced by the best before it.

The pit limiter: not live while a replay plays at live time (the replayed car's EngineWarnings).

Slower classes ahead: iRacing's classes from CarClassEstLapTime alone (no CarClassRelSpeed, no laps
yet) give the slower classes and the call.

The local yellow ahead: iRacing gives no place for a local yellow, so a car off the track ahead
(CarIdxTrackSurface OffTrack, slow, for a second) 400 to 1000 m ahead is "Yellow in sector two, car off
the track." once for each off; never on an oval, under a caution, in Lone Qualify, in the pit lane, at
the start or with the player not driving; Le Mans Ultimate is as it was.

The fuel set in the pit menu: PitSvFuel (the litres to add) with PitSvFlags' FuelFill bit, checked
against the next stop as Le Mans Ultimate's FUEL item ("Pit menu fuel not ticked. Set plus 42
litres."), and the rejoin's range runs to the menu's fill, not a full tank.

Run against the stand-in for iRacing's shared memory (test_iracing_source.FakeIracing) and made-up
snapshots: never a real game, nothing played or written (no log folder, a temporary map folder)."""
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from race_engineer import iracing_source as ir  # noqa: E402
from race_engineer import menufuel  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.model import CarSnap, Snapshot  # noqa: E402
from race_engineer.pitcalls import PitCalls  # noqa: E402
from race_engineer.plans import Assumptions  # noqa: E402
from race_engineer.traffic import Traffic, slower_classes  # noqa: E402
from race_engineer.voice import LIVE_STALE_S  # noqa: E402
from race_engineer.yellows import (OFF_BACK_S, OFF_REPEAT_S, CarsOffAhead, OffAheadWatch,  # noqa: E402
                                   off_phrases, off_words, sector_of)

import test_iracing_source as _src  # noqa: E402
from test_iracing_source import LENGTH, VARS, FakeIracing, driver, session_doc, to_yaml  # noqa: E402
from test_racepace import ecar, eupdate  # noqa: E402  (functions only: no test class bound here)
from test_yellows import make_state  # noqa: E402

EXTRA_VARS = [("PlayerCarMyIncidentCount", 2, 1), ("PitSvFuel", 4, 1), ("PitSvFlags", 3, 1),
              ("EngineWarnings", 3, 1)]
_src.VAR_UNITS.setdefault("PitSvFuel", b"l")      # iRacing's unit for it (only this module's stand-ins have it)


class _Stand(unittest.TestCase):
    """The stand-in: the player's car 7 (GT3) at 70 m/s from 600 m into lap 4, car 3 (GTP) 300 m on."""
    made = 0
    variables = VARS + EXTRA_VARS
    player_cls = ("GT3", "Porsche 911 GT3 R (992)", 4011, "110.0000")
    rival_cls = ("GTP", "Porsche 963", 4029, "110.0000")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        _Stand.made += 1
        self.game = FakeIracing(f"RaceEngineerTest_iRacing_queued_{os.getpid()}_{_Stand.made}", self.variables)
        self.addCleanup(self.game.close)
        me, rival = driver(7, "Test Driver", 42, *self.player_cls[:3]), driver(3, "A Rival", 8, *self.rival_cls[:3])
        me["CarClassEstLapTime"], rival["CarClassEstLapTime"] = self.player_cls[3], self.rival_cls[3]
        self.drivers = [driver(0, "Pace Car", 0, cls="", screen="Safety Car", class_id=11, pace=1), me, rival]
        self.doc = session_doc(self.drivers)
        self.game.set_info(to_yaml(self.doc))
        self.game.values.update(
            SessionTime=500.0, SessionNum=2, SessionState=4, SessionFlags=0x4, SessionUniqueID=1,
            SessionTimeRemain=3100.0, SessionLapsTotal=32767, SessionLapsRemainEx=32767, PlayerCarIdx=7,
            IsOnTrack=True, FuelLevel=60.0, Speed=70.0, PlayerTrackSurface=3, PlayerTireCompound=0,
            TireSetsAvailable=255, LFTiresAvailable=255, RFTiresAvailable=255, LRTiresAvailable=255,
            RRTiresAvailable=255, WeekendName="Test weekend")
        if any(n == "PlayerCarMyIncidentCount" for n, *_ in self.variables):
            self.game.values["PlayerCarMyIncidentCount"] = 0
        for w in ("LF", "RF", "LR", "RR"):
            for s in "LMR":
                self.game.values[f"{w}wear{s}"] = 0.95
        self.t, self.me, self.rival = 500.0, 600.0, 900.0
        self.rival_speed, self.rival_surface = 70.0, 3
        self.pit = False
        self.src = ir.IracingSource(cache_dir=self.tmp.name, map_name=self.game.name)

    def place(self):
        frac = (self.me % LENGTH) / LENGTH
        self.game.set_car(7, laps=3 + int(self.me // LENGTH), pct=frac, surface=1 if self.pit else 3,
                          pit=self.pit)
        self.game.values.update(LapDist=frac * LENGTH, LapDistPct=frac, OnPitRoad=self.pit)
        self.game.set_car(3, laps=3 + int(self.rival // LENGTH), pct=(self.rival % LENGTH) / LENGTH,
                          surface=self.rival_surface, pit=False)

    def step(self, dt=0.2, speed=70.0, **values):
        self.t += dt
        self.me += speed * dt
        self.rival += self.rival_speed * dt
        self.place()
        self.game.publish(SessionTime=self.t, **values)
        return self.src.poll()

    def go(self, seconds, dt=0.2, **values):
        snap = None
        for _ in range(max(1, round(seconds / dt))):
            snap = self.step(dt, **values)
        return snap

    def to_line(self, **values):
        """On until the player's lap count goes up; the snapshot of that update."""
        laps = 3 + int(self.me // LENGTH)
        while True:
            snap = self.step(**values)
            if 3 + int(self.me // LENGTH) > laps:
                return snap

    @staticmethod
    def car(snap, idx):
        return next(c for c in snap.cars if c.id == idx)


class IncidentLapTests(_Stand):
    def test_a_1x_marks_the_lap_and_its_verdict_at_the_line(self):
        s = self.go(2.0)
        self.assertIsNone(self.car(s, 7).lap_counts)
        s = self.step(PlayerCarMyIncidentCount=1)
        me = self.car(s, 7)
        self.assertIs(me.lap_counts, False)
        self.assertEqual(s.extra["lap_invalid_why"], {"lap": ["incident_1x"], "last": []})
        s = self.go(5.0)
        self.assertIs(self.car(s, 7).lap_counts, False)          # it stays marked to the line
        s = self.to_line()
        me = self.car(s, 7)
        self.assertEqual((me.lap_counts, me.last_lap_counts), (None, False))
        self.assertEqual(s.extra["lap_invalid_why"], {"lap": [], "last": ["incident_1x"]})
        s = self.go(5.0)
        s = self.to_line()                                       # a whole lap with no incident
        self.assertEqual((self.car(s, 7).lap_counts, self.car(s, 7).last_lap_counts), (None, None))

    def test_a_2x_or_a_4x_is_no_cut(self):
        self.go(1.0)
        s = self.step(PlayerCarMyIncidentCount=2)                # a loss of control
        self.assertIsNone(self.car(s, 7).lap_counts)
        s = self.step(PlayerCarMyIncidentCount=6)                # contact
        self.assertIsNone(self.car(s, 7).lap_counts)
        s = self.step(PlayerCarMyIncidentCount=7)                # then a 1x
        self.assertIs(self.car(s, 7).lap_counts, False)

    def test_not_on_the_out_lap(self):
        self.go(1.0)
        self.pit = True
        self.go(2.0, speed=20.0)
        self.pit = False
        s = self.go(2.0)
        self.assertFalse(self.car(s, 7).in_pit)
        s = self.step(PlayerCarMyIncidentCount=1)                # still the lap the car left the pits on
        self.assertIsNone(self.car(s, 7).lap_counts)
        s = self.to_line()
        self.assertIsNone(self.car(s, 7).last_lap_counts)
        self.go(3.0)
        s = self.step(PlayerCarMyIncidentCount=2)                # a flying lap: marked
        self.assertIs(self.car(s, 7).lap_counts, False)

    def test_not_before_the_green(self):
        self.game.values["SessionState"] = 3                     # the pace laps (nothing read yet)
        self.go(1.0)
        s = self.step(PlayerCarMyIncidentCount=1)
        self.assertIsNone(self.car(s, 7).lap_counts)
        self.go(1.0, SessionState=4)                             # the green
        s = self.step(SessionState=4, PlayerCarMyIncidentCount=2)
        self.assertIs(self.car(s, 7).lap_counts, False)

    def test_not_while_the_player_is_not_driving_and_the_count_read_afresh_after(self):
        self.go(1.0)
        s = self.go(2.0, IsOnTrack=False, PlayerCarMyIncidentCount=1)
        self.assertEqual(s.extra["not_driving"], "not in car")
        self.assertIsNone(self.car(s, 7).lap_counts)
        s = self.go(1.0, IsOnTrack=True)                         # back: the count is read afresh
        self.assertIsNone(self.car(s, 7).lap_counts)
        s = self.step(PlayerCarMyIncidentCount=2)
        self.assertIs(self.car(s, 7).lap_counts, False)

    def test_a_1x_just_after_the_line_is_the_offs_on_the_lap_before(self):
        self.me = LENGTH - 300.0
        self.go(1.0)
        self.go(0.6, PlayerTrackSurface=ir.SURF_OFF_TRACK)       # four wheels off near the end of the lap
        s = self.to_line(PlayerTrackSurface=3)
        self.assertEqual(s.extra["lap_invalid_why"]["last"], ["off_track"])
        s = self.step(PlayerCarMyIncidentCount=1)                # its 1x, a moment late
        me = self.car(s, 7)
        self.assertEqual((me.lap_counts, me.last_lap_counts), (None, False))
        self.go(4.0)
        s = self.step(PlayerCarMyIncidentCount=2)                # a new 1x, well into the lap: this lap's
        self.assertIs(self.car(s, 7).lap_counts, False)
        self.assertEqual(s.extra["lap_invalid_why"]["lap"], ["incident_1x"])

    def test_a_count_that_goes_down_starts_afresh(self):
        s = self.go(1.0, PlayerCarMyIncidentCount=5)
        s = self.step(PlayerCarMyIncidentCount=0)
        self.assertIsNone(self.car(s, 7).lap_counts)
        s = self.step(PlayerCarMyIncidentCount=1)
        self.assertIs(self.car(s, 7).lap_counts, False)

    def test_a_best_lap_from_a_marked_lap_is_replaced(self):
        self.game.set_car(7, last=98.0, best=98.0)
        self.go(1.0)
        self.to_line()
        s = self.go(4.0)
        self.assertEqual(self.car(s, 7).best_lap_s, 98.0)
        self.step(PlayerCarMyIncidentCount=1)
        self.to_line()
        self.game.set_car(7, last=95.0, best=95.0)               # iRacing's best is the lap with the 1x
        s = self.step()
        me = self.car(s, 7)
        self.assertEqual((me.last_lap_s, me.last_lap_counts), (95.0, False))
        self.assertAlmostEqual(me.best_lap_s, 98.0, places=3)
        self.go(4.0)
        self.to_line()
        self.game.set_car(7, last=96.5, best=95.0)               # a clean lap, quicker than the best before
        s = self.step()
        self.assertAlmostEqual(self.car(s, 7).best_lap_s, 96.5, places=3)

    def test_the_lap_log_says_a_1x(self):
        eng = Engineer(log_dir=None)
        eupdate(eng, 100.0, [ecar(1, 1, 3, 0.9, last=100.0)], game="iracing")
        eupdate(eng, 150.0, [ecar(1, 1, 4, 0.5, last=100.0)], game="iracing")
        eupdate(eng, 160.0, [ecar(1, 1, 4, 0.6, last=100.0, lap_counts=False)], game="iracing",
                lap_invalid_why={"lap": ["incident_1x"], "last": []})
        eupdate(eng, 200.0, [ecar(1, 1, 5, 0.0, last=99.0, last_lap_counts=False)], game="iracing",
                lap_invalid_why={"lap": [], "last": ["incident_1x"]})
        entry = eng.lap_log[-1]
        self.assertEqual((entry["lap"], entry["clean"], entry.get("invalid"), entry.get("invalid_from")),
                         (5, False, True, ["incident_1x"]))
        self.assertNotIn(99.0, eng.lap_times)                    # no pace lap, best or comparison
        # An older reader's snapshot, with no word on why: "off_track" as before.
        eng = Engineer(log_dir=None)
        eupdate(eng, 100.0, [ecar(1, 1, 3, 0.9, last=100.0)], game="iracing")
        eupdate(eng, 150.0, [ecar(1, 1, 4, 0.5, last=100.0)], game="iracing")
        eupdate(eng, 200.0, [ecar(1, 1, 5, 0.0, last=99.0, last_lap_counts=False)], game="iracing")
        self.assertEqual(eng.lap_log[-1].get("invalid_from"), ["off_track"])


class LimiterReplayTests(_Stand):
    def test_not_live_while_a_replay_plays(self):
        s = self.go(1.0, EngineWarnings=ir.ENGINE_PIT_LIMITER)
        self.assertEqual(s.extra["limiter"], {"available": True, "on": True, "live": True, "near_pits": False})
        s = self.go(2.0, IsReplayPlaying=True)                   # watching at live time: the replayed car's bit
        self.assertEqual(s.extra["not_driving"], "replay")
        self.assertIs(s.extra["limiter"]["live"], False)
        s = self.go(2.0, IsReplayPlaying=False)
        self.assertIs(s.extra["limiter"]["live"], True)


class MenuFuelSourceTests(_Stand):
    def test_the_litres_to_add_only_with_fuel_ticked(self):
        s = self.go(1.0, PitSvFuel=30.0, PitSvFlags=ir.PIT_SV_FUEL_FILL | 0x0F)
        self.assertEqual(s.extra["pit_menu_fuel"], {
            "set_l": 30.0, "text": "+30L", "shown": 30.0, "unit": "L", "laps": None, "add": True, "top_l": None,
            "steps": [], "ticked": True, "menu_l": 30.0})
        s = self.go(1.0, PitSvFuel=30.0, PitSvFlags=0x0F)        # fuel not ticked: none goes in
        got = s.extra["pit_menu_fuel"]
        self.assertEqual((got["set_l"], got["ticked"], got["menu_l"], got["text"]),
                         (0.0, False, 30.0, "+0L, fuel not ticked"))
        s = self.go(1.0, PitSvFuel=12.345, PitSvFlags=ir.PIT_SV_FUEL_FILL)
        self.assertEqual((s.extra["pit_menu_fuel"]["set_l"], s.extra["pit_menu_fuel"]["text"]), (12.3, "+12.3L"))

    def test_held_while_the_player_is_not_driving(self):
        self.go(1.0, PitSvFuel=30.0, PitSvFlags=ir.PIT_SV_FUEL_FILL)
        s = self.go(2.0, IsOnTrack=False, PitSvFuel=0.0, PitSvFlags=0)
        self.assertEqual(s.extra["pit_menu_fuel"]["set_l"], 30.0)

    def test_none_for_a_build_without_it_or_an_electric_car(self):
        class Values:
            def __init__(self, vals, unit="l"):
                self.vals = vals
                self.vars = {n: types.SimpleNamespace(unit=unit) for n in vals}

            def has(self, n):
                return n in self.vals

            def get(self, n, default=None):
                return self.vals.get(n, default)

        self.assertIsNone(ir.pit_menu_fuel(Values({"PitSvFuel": 30.0})))                 # no PitSvFlags
        self.assertIsNone(ir.pit_menu_fuel(Values({"PitSvFlags": 0x10})))
        self.assertIsNone(ir.pit_menu_fuel(Values({"PitSvFuel": 30.0, "PitSvFlags": 0x10}, unit="kWh")))
        self.assertIsNone(ir.pit_menu_fuel(Values({"PitSvFuel": float("nan"), "PitSvFlags": 0x10})))
        self.assertIsNone(ir.pit_menu_fuel(Values({"PitSvFuel": -1.0, "PitSvFlags": 0x10})))
        self.assertEqual(ir.pit_menu_fuel(Values({"PitSvFuel": 30.0, "PitSvFlags": 0x10}, unit=""))["set_l"], 30.0)


def ir_menu(add_l, ticked=True):
    """The pit menu as iracing_source.pit_menu_fuel gives it."""
    return {"set_l": add_l if ticked else 0.0, "text": f"+{add_l:g}L" if ticked else "+0L, fuel not ticked",
            "shown": add_l if ticked else 0.0, "unit": "L", "laps": None, "add": True, "top_l": None, "steps": [],
            "ticked": ticked, "menu_l": add_l}


class MenuFuelCheckTests(unittest.TestCase):
    def check(self, menu, add_l=42.0, fuel_l=20.0):
        # 20 L in the tank at 3 L a lap with 4 laps to the stop: 8 L on arrival; the stop adds 42.
        return menufuel.menu_fuel_state(menu, {"add_l": add_l}, fuel_l=fuel_l, fuel_per_lap=3.0, capacity_l=100.0,
                                        to_stop_laps=4.0, has_energy=False)

    def test_fuel_not_ticked_says_so(self):
        p = self.check(ir_menu(30.0, ticked=False))
        self.assertEqual((p["menu_fuel_mode"], p["menu_fuel_status"], p["menu_fuel_set"], p["menu_fuel_rec"],
                          p["menu_fuel_ticked"]), (True, "low", "+0L, fuel not ticked", "+42L", False))
        self.assertEqual(p["menu_fuel_advice"], "Fuel is not ticked in the pit menu: no fuel goes in. Tick it and set +42L.")
        self.assertEqual(menufuel.words(p), "Pit menu fuel not ticked. Set plus 42 litres.")

    def test_too_little_enough_and_too_much(self):
        p = self.check(ir_menu(30.0))
        self.assertEqual((p["menu_fuel_status"], p["menu_fuel_short_l"], p["menu_fuel_ticked"]), ("low", 12.0, True))
        self.assertEqual(p["menu_fuel_advice"], "The pit menu puts in 12 L too little. Set +42L.")
        self.assertEqual(menufuel.words(p), "Pit menu fuel too low. Set plus 42 litres.")
        self.assertEqual(self.check(ir_menu(43.0))["menu_fuel_status"], "ok")
        p = self.check(ir_menu(120.0))                           # more than the tank takes: 92 L go in
        self.assertEqual((p["menu_fuel_status"], p["menu_fuel_extra_l"]), ("high", 50.0))
        self.assertIsNone(menufuel.words(p))

    def test_a_stop_with_no_fuel_and_fuel_not_ticked_is_right(self):
        self.assertEqual(self.check(ir_menu(30.0, ticked=False), add_l=0.0)["menu_fuel_status"], "ok")

    def test_le_mans_ultimates_menu_has_no_tick(self):
        lmu = {"set_l": 45.0, "text": "45L/4 laps", "shown": 45.0, "unit": "L", "laps": 4, "add": False,
               "top_l": 110.0, "steps": [[45.0, 45.0, 4], [50.0, 50.0, 5], [55.0, 55.0, 5]]}
        p = self.check(lmu)
        self.assertIsNone(p["menu_fuel_ticked"])
        self.assertEqual(menufuel.words(p), "Pit menu fuel too low. Set 50 litres, 5 laps.")


class PlanFillTests(unittest.TestCase):
    """The rejoin's range before an iRacing stop with no plan locked: to the menu's fill where it is read."""

    def run_fill(self, menu):
        eng = Engineer(log_dir=None)
        eng._game_stop = None
        eng.fuel = types.SimpleNamespace(per_lap=3.0)

        class Field:
            def rejoin(self, t_s, lap, pace):
                return {"hi": 14 + int((t_s - 50.0) // 3), "class_hi": 8 + int((t_s - 50.0) // 3)}

        eng._rejoin_ctx = (Field(), 0.0, 100.0)
        eng._walk_pace = {}
        ns = {"take": {"lap": 10, "add_l": 40.0,
                       "rejoin": {"t_s": 50.0, "hi": 14, "class_hi": 8, "place": 12, "class_place": 6}},
              "laps_until": 1, "source": "plan"}
        me = CarSnap(id=1, number="7", driver="", cls="GT3", place=12, laps=9, lap_frac=0.5, x=0.0, y=0.0,
                     speed_kph=200.0, in_pit=False)
        extra = {"game": "iracing"}
        if menu is not None:
            extra["pit_menu_fuel"] = menu
        snap = Snapshot(elapsed_s=1000.0, time_left_s=3000.0, flag="green", yellow_sectors=[False] * 3, cars=[me],
                        player_id=1, fuel_l=30.0, fuel_capacity_l=100.0, energy_pct=None, track_name="Test",
                        track_length_m=5000.0, extra=extra)
        eng._plan_fill(ns, snap, me, Assumptions())
        return ns["take"]["rejoin"]

    def test_the_menus_fill_not_a_full_tank(self):
        full = self.run_fill(None)                               # not read: up to a full tank (71.5 L to add)
        self.assertEqual(full["fill_from"], "full")
        menu = self.run_fill(ir_menu(60.0))                      # the menu adds 60 L: 20 more than the plan's 40
        self.assertEqual(menu["fill_from"], "menu")
        self.assertAlmostEqual(menu["fill_extra_s"], 20.0 / 2.2, places=1)
        self.assertLess(menu["fill_extra_s"], full["fill_extra_s"])
        self.assertGreater(menu["hi"], 14)

    def test_a_menu_set_to_the_plan_or_less_leaves_the_place(self):
        for menu in (ir_menu(40.0), ir_menu(20.0), ir_menu(60.0, ticked=False)):
            r = self.run_fill(menu)
            self.assertNotIn("fill_extra_s", r, menu)
            self.assertEqual(r["hi"], 14)


class SlowerClassTests(_Stand):
    """The player in a GTP, the GT3s slower: iRacing's CarClassEstLapTime alone (no relative speed, no laps)."""
    player_cls = ("GTP", "Porsche 963", 4029, "95.0000")
    rival_cls = ("GT3", "Porsche 911 GT3 R (992)", 4011, "110.0000")

    def test_the_estimates_give_the_slower_class(self):
        s = self.go(1.0)
        me, rival = self.car(s, 7), self.car(s, 3)
        self.assertEqual((me.cls, rival.cls), ("GTP", "GT3"))
        self.assertEqual(s.extra["class_est_lap_s"], {"GTP": 95.0, "GT3": 110.0})
        self.assertEqual(s.extra["class_rel_speed"], {})
        self.assertEqual((me.best_lap_s, rival.best_lap_s), (None, None))
        self.assertEqual(slower_classes(s.cars, me.cls, s.extra), {"GT3"})
        self.assertEqual(slower_classes(s.cars, rival.cls, s.extra), set())

    def test_the_call_from_the_estimates(self):
        tr, t, me_frac, gt3_frac, heard = Traffic(), 600.0, 0.2, 0.2 + 6.0 / 110.0, []
        leader_frac = me_frac - 0.4                              # the GT3s' class leader, far behind
        extra = {"game": "iracing", "full_course_yellow": False, "session": 10,
                 "class_est_lap_s": {"GTP": 95.0, "GT3": 110.0}, "class_rel_speed": {}}
        while (gt3_frac - me_frac) * 110.0 > 1.6:
            cars = [CarSnap(id=1, number="7", driver="", cls="GTP", place=1, laps=5, lap_frac=me_frac % 1.0, x=0.0,
                            y=0.0, speed_kph=250.0, in_pit=False),
                    CarSnap(id=2, number="91", driver="", cls="GT3", place=9, laps=5, lap_frac=gt3_frac % 1.0, x=0.0,
                            y=0.0, speed_kph=210.0, in_pit=False),
                    CarSnap(id=3, number="3", driver="", cls="GT3", place=2, laps=5, lap_frac=leader_frac % 1.0,
                            x=0.0, y=0.0, speed_kph=210.0, in_pit=False)]
            tr.update(Snapshot(elapsed_s=t, time_left_s=3000.0, flag="green", yellow_sectors=[False] * 3, cars=cars,
                               player_id=1, fuel_l=50.0, fuel_capacity_l=100.0, energy_pct=None, track_name="Test",
                               track_length_m=5000.0, extra=extra))
            heard += [str(c) for c in tr.calls]
            me_frac += 0.1 / 95.0
            gt3_frac += 0.1 / 110.0
            leader_frac += 0.1 / 110.0
            t += 0.1
        self.assertEqual(heard, ["GT3 ahead, 3 seconds."])


# -- the local yellow ahead --------------------------------------------------------------------------

OLEN = 6000.0


def ocar(i, frac, speed=200.0, off=False, in_pit=False, out=None, **detail):
    return CarSnap(id=i, number=str(i + 10), driver="", cls="GT3", place=i, laps=5, lap_frac=frac % 1.0, x=0.0, y=0.0,
                   speed_kph=speed, in_pit=in_pit, out=out, off_track=off, pit_detail=detail or None)


def osnap(t, cars, me_frac=0.1, me_speed=200.0, me_in_pit=False, length=OLEN, **extra):
    ex = {"game": "iracing", "full_course_yellow": False, "sector_ends": [0.3, 0.7], "oval": False}
    ex.update(extra)
    me = CarSnap(id=1, number="7", driver="", cls="GT3", place=1, laps=5, lap_frac=me_frac % 1.0, x=0.0, y=0.0,
                 speed_kph=me_speed, in_pit=me_in_pit)
    return Snapshot(elapsed_s=t, time_left_s=3000.0, flag="green", yellow_sectors=[False] * 3, cars=[me] + cars,
                    player_id=1, fuel_l=50.0, fuel_capacity_l=100.0, energy_pct=None, track_name="Test",
                    track_length_m=length, extra=ex)


class OffAheadDriver:
    """CarsOffAhead and OffAheadWatch fed snapshots every 0.2 s: cars(t) gives the other cars."""

    def __init__(self, t=100.0):
        self.cars_off, self.watch, self.t = CarsOffAhead(), OffAheadWatch(), t
        self.said, self.last = [], None

    def run(self, seconds, cars, fcy=False, live=True, **kw):
        for _ in range(round(seconds / 0.2)):
            self.t += 0.2
            self.last = self.cars_off.update(osnap(self.t, cars(self.t), **kw), live=live, fcy=fcy)
            got = self.watch.update(self.t, self.last)
            if got:
                self.said.append((round(self.t, 1), got[0]))
        return self.said


def ahead(metres, **kw):
    """A car `metres` ahead of the player (at 10% of the lap)."""
    return lambda t: [ocar(2, 0.1 + metres / OLEN, **kw)]


class OffAheadTests(unittest.TestCase):
    def test_the_words_and_the_sectors(self):
        self.assertEqual(off_words([{"sector": 2}]), "Yellow in sector two, car off the track.")
        self.assertEqual(off_words([{"sector": 3}, {"sector": 1}]), "Yellow in sector three, two cars off the track.")
        self.assertEqual(off_words([{"sector": None}]), "Yellow ahead, car off the track.")
        self.assertEqual(off_words([{"sector": 1}] * 6), "Yellow in sector one, cars off the track.")
        self.assertEqual((sector_of(0.1, [0.3, 0.7]), sector_of(0.5, [0.3, 0.7]), sector_of(0.9, (0.3, 0.7))),
                         (1, 2, 3))
        self.assertIsNone(sector_of(0.1, None))
        self.assertIsNone(sector_of(0.1, [0.7, 0.3]))
        self.assertIn("Yellow in sector two, car off the track.", off_phrases())
        self.assertTrue(all("full course" not in p.lower() and "safety car" not in p.lower() for p in off_phrases()))

    def test_a_car_off_and_slow_ahead_is_said_once_after_a_second(self):
        d = OffAheadDriver()
        said = d.run(5.0, ahead(800.0, off=True, speed=30.0))
        self.assertEqual([w for _t, w in said], ["Yellow in sector one, car off the track."])
        self.assertAlmostEqual(said[0][0], 101.0, delta=0.21)
        self.assertEqual(d.last["cars"][0]["dist_m"], 800)
        self.assertEqual(d.last["cars"][0]["sector"], 1)

    def test_running_wide_at_speed_or_a_moment_off_is_nothing(self):
        self.assertEqual(OffAheadDriver().run(5.0, ahead(800.0, off=True, speed=150.0)), [])
        d = OffAheadDriver()
        d.run(0.8, ahead(800.0, off=True, speed=30.0))
        self.assertEqual(d.run(3.0, ahead(800.0, off=False, speed=30.0)), [])
        self.assertEqual(OffAheadDriver().run(5.0, ahead(800.0, off=None, speed=0.0)), [])   # not known: nothing

    def test_only_from_400_to_1000_metres_ahead(self):
        self.assertEqual(OffAheadDriver().run(3.0, ahead(300.0, off=True, speed=0.0)), [])   # hazards.py says it
        self.assertEqual(OffAheadDriver().run(3.0, ahead(1200.0, off=True, speed=0.0)), [])
        self.assertEqual(OffAheadDriver().run(3.0, ahead(-200.0, off=True, speed=0.0)), [])  # behind
        d = OffAheadDriver()
        d.run(3.0, ahead(1200.0, off=True, speed=0.0))
        said = d.run(3.0, ahead(900.0, off=True, speed=0.0))      # comes within 1000 m: said then
        self.assertEqual([w for _t, w in said], ["Yellow in sector one, car off the track."])

    def test_a_short_lap_looks_no_more_than_half_a_lap_ahead(self):
        d = OffAheadDriver()
        cars = lambda t: [ocar(2, 0.1 + 0.6, off=True, speed=0.0)]   # 60% on: closer behind than ahead
        self.assertEqual(d.run(3.0, cars), [])
        # A 1500 m lap: a car 900 m on (60%) is within 1000 m but more than half a lap ahead, so it is
        # closer behind (600 m); 700 m on (47%) is ahead.
        for metres, heard in ((900.0, 0), (700.0, 1)):
            d = OffAheadDriver()
            said = d.run(3.0, lambda t: [ocar(2, 0.1 + metres / 1500.0, off=True, speed=0.0)], length=1500.0)
            self.assertEqual(len(said), heard, metres)

    def test_two_cars_are_one_call(self):
        cars = lambda t: [ocar(2, 0.1 + 700.0 / OLEN, off=True, speed=0.0),
                          ocar(3, 0.1 + 950.0 / OLEN, off=True, speed=10.0)]
        said = OffAheadDriver().run(3.0, cars)
        self.assertEqual([w for _t, w in said], ["Yellow in sector one, two cars off the track."])

    def test_never_a_car_in_the_pits_on_its_way_in_just_out_or_out_of_the_race(self):
        for kw in ({"in_pit": True}, {"approaching_pits": True}, {"garage": True}, {"out": "dnf"}):
            self.assertEqual(OffAheadDriver().run(3.0, ahead(800.0, off=True, speed=0.0, **kw)), [], kw)
        d = OffAheadDriver()
        d.run(1.0, ahead(800.0, in_pit=True))
        self.assertEqual(d.run(5.0, ahead(800.0, off=True, speed=20.0)), [])   # out of the pits 5 s ago
        said = d.run(8.0, ahead(800.0, off=True, speed=20.0))
        self.assertEqual(len(said), 1)                           # 10 s on: an off

    def test_parked_off_the_track_is_said_once(self):
        d = OffAheadDriver()
        d.run(3.0, ahead(800.0, off=True, speed=0.0))
        far = lambda t: [ocar(2, 0.1 + 3000.0 / OLEN, off=True, speed=0.0)]
        d.run(200.0, far)                                        # a lap and more on, still parked
        d.run(3.0, ahead(800.0, off=True, speed=0.0))
        self.assertEqual(len(d.said), 1)

    def test_back_on_the_track_and_off_again(self):
        d = OffAheadDriver()
        d.run(3.0, ahead(800.0, off=True, speed=0.0))
        d.run(OFF_BACK_S + 1.0, ahead(800.0, off=False, speed=150.0))
        d.run(3.0, ahead(800.0, off=True, speed=0.0))            # a new off, but within a minute: not again
        self.assertEqual(len(d.said), 1)
        d.run(OFF_REPEAT_S, ahead(800.0, off=False, speed=150.0))
        d.run(3.0, ahead(800.0, off=True, speed=0.0))
        self.assertEqual(len(d.said), 2)
        d.run(2.0, ahead(800.0, off=False, speed=150.0))         # back on only a moment: the same off
        d.run(OFF_REPEAT_S, ahead(800.0, off=True, speed=0.0))
        self.assertEqual(len(d.said), 2)

    def test_quiet_rules_and_seen_while_quiet_counts_as_said(self):
        cases = [({"fcy": True}, "caution"), ({"oval": True}, "oval"), ({"lone_qualify": True}, "lone qualify"),
                 ({"me_in_pit": True}, "pit"), ({"live": False}, "not driven"), ({"no_racing": True}, "start"),
                 ({"me_speed": 30.0}, "slow"), ({"player_finished": True}, "finished")]
        for kw, why in cases:
            d = OffAheadDriver()
            self.assertEqual(d.run(3.0, ahead(800.0, off=True, speed=0.0), **kw), [], why)
            self.assertEqual(d.last["quiet"], why)
            self.assertEqual(d.run(3.0, ahead(800.0, off=True, speed=0.0)), [], why)   # no burst after
        # Most of the field slow at once (a grid, a stopped session).
        slow = lambda t: [ocar(2, 0.1 + 800.0 / OLEN, off=True, speed=0.0)] + [ocar(i, 0.5 + i / 100, speed=20.0)
                                                                              for i in range(3, 7)]
        d = OffAheadDriver()
        self.assertEqual(d.run(3.0, slow), [])
        self.assertEqual(d.last["quiet"], "field slow")

    def test_none_where_every_yellow_is_local(self):
        for fcy in (None, "x"):
            got = CarsOffAhead().update(osnap(100.0, [ocar(2, 0.25, off=True, speed=0.0)], full_course_yellow=fcy))
            self.assertIsNone(got)
        self.assertIsNone(OffAheadWatch().update(100.0, None))

    def test_a_clock_gone_back_is_a_new_session(self):
        d = OffAheadDriver(t=500.0)
        d.run(3.0, ahead(800.0, off=True, speed=0.0))
        d.t = 10.0
        d.run(3.0, ahead(800.0, off=True, speed=0.0))
        self.assertEqual(len(d.said), 2)


def ostate(t, off_ahead, finished=False):
    """A state for the pit calls (test_yellows.make_state: no stop due), with iRacing's off_ahead."""
    st = make_state(t, finished=finished)
    st["yellow_ahead"], st["off_ahead"] = None, off_ahead
    return st


class OffAheadCallTests(unittest.TestCase):
    def test_an_urgent_live_call_with_its_figures(self):
        cars_off, calls = CarsOffAhead(), PitCalls()
        said = []
        for k in range(15):
            t = 100.0 + 0.2 * k
            st = cars_off.update(osnap(t, [ocar(2, 0.1 + 800.0 / OLEN, off=True, speed=0.0)]))
            said += calls.update(ostate(t, st))
        self.assertEqual(said, ["Yellow in sector one, car off the track."])
        self.assertTrue(said[0].urgent)
        self.assertEqual(said[0].stale_s, LIVE_STALE_S)
        self.assertEqual(said[0].figures["from"], "off_track")
        self.assertEqual(said[0].figures["cars"][0]["number"], "12")
        self.assertEqual(said[0].figures["cars"][0]["dist_m"], 800)

    def test_nothing_after_the_flag(self):
        cars_off, calls, said = CarsOffAhead(), PitCalls(), []
        for k in range(15):
            t = 100.0 + 0.2 * k
            st = cars_off.update(osnap(t, [ocar(2, 0.1 + 800.0 / OLEN, off=True, speed=0.0)]))
            said += calls.update(ostate(t, st, finished=True))
        self.assertEqual(said, [])


class OffAheadSourceTests(_Stand):
    """End to end: the iRacing reader, the Engineer and the pit calls."""

    def test_a_rival_off_the_track_ahead_is_called(self):
        eng, calls, said = Engineer(log_dir=None), PitCalls(), []
        self.rival = self.me + 700.0
        for _ in range(100):                                     # 20 s: past the start's first seconds
            said += [str(c) for c in calls.update(eng.update(self.step()))]
        self.assertFalse(any("off the track" in w for w in said), said)
        self.rival_speed, self.rival_surface = 5.0, ir.SURF_OFF_TRACK
        for _ in range(15):
            st = eng.update(self.step())
            said += [str(c) for c in calls.update(st)]
        self.assertEqual([w for w in said if "off the track" in w], ["Yellow in sector two, car off the track."])
        self.assertFalse(st["yellow_ahead"]["watch"])           # the sector flags' call stays off for iRacing

    def test_le_mans_ultimate_has_none(self):
        snap = osnap(100.0, [ocar(2, 0.25, off=True, speed=0.0)], game="lmu", full_course_yellow=None)
        self.assertIsNone(Engineer(log_dir=None).update(snap)["off_ahead"])


class _End(BaseException):
    pass


class PrecacheTests(unittest.TestCase):
    """The voice makes the off-the-track calls beforehand (said at once or not at all), only where they
    can be said: iRacing (state["off_ahead"] given), never for Le Mans Ultimate or the demo race."""

    def cached_with(self, fcy):
        from race_engineer.server import App
        from race_engineer.simulator import Simulator
        from race_engineer.voice import PiperVoice, Speaker
        sim, cached = Simulator(race_minutes=30, seed=3), []

        class Source:
            n = 0

            def poll(self):
                self.n += 1
                if self.n > 3:
                    raise _End
                sim.step(2.0)
                snap = sim.snapshot()
                if fcy is not None:
                    snap.extra["full_course_yellow"] = fcy      # as iRacing sends it
                return snap

            def track_outline(self):
                return sim.track_outline()

        class Ear(Speaker):
            def __init__(self):
                super().__init__(on=False, piper=PiperVoice(None))

            def precache(self, texts):
                cached.append(tuple(texts))

        app = App(Source, log_dir=None, use_claude=False, hz=1000.0)
        self.addCleanup(app.close)
        app.speaker = Ear()
        with self.assertRaises(_End):
            app.run_forever()
        self.assertTrue(cached)
        return cached[-1]

    def test_made_beforehand_with_iracing_only(self):
        got = off_phrases()
        self.assertEqual(len(got), len(set(got)))
        for w in ("Yellow ahead, car off the track.", "Yellow in sector three, two cars off the track."):
            self.assertIn(w, got)
        self.assertIn("Yellow in sector two, car off the track.", self.cached_with(False))
        self.assertIn("Stopped car ahead, on the left.", self.cached_with(None))
        self.assertFalse(any("off the track" in w for w in self.cached_with(None)))


class CreditTests(unittest.TestCase):
    def test_crewchief_is_credited_in_the_iracing_doc(self):
        doc = (ROOT / "docs" / "IRACING.md").read_text(encoding="utf-8")
        for words in ("PitSvFuel", "incident_1x", "car off the track", "CarClassEstLapTime"):
            self.assertIn(words, doc)
        self.assertIn("CrewChief", doc)


if __name__ == "__main__":
    unittest.main()
