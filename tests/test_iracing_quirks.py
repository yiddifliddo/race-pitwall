"""iRacing's small quirks (iracing_source.class_names, driver_ident, plausible_speed, PAST_ARRAYS; the
ideas are CrewChief V4's, the code our own).

A car slot (CarIdx) taken over by a different driver: outside a team race, a new CarNumber, UserID or
CarPath at the same CarIdx starts a fresh record (no stops, lap timing or speed carried over); in a team
race a driver change is the same car, as before. A field missing from the session text for an update is
no change (new_driver), and the engineer does not take the new car's stop count dropping to 0 as a stop.

Classes: one class per CarClassID. Named once (the first short name, mapped; else a class word in one of
its cars' names; else "Class <id>"), so a class whose short name is empty no longer splits when one
model's name has the class word and another's has none, and two class IDs never share a name.
WeekendInfo NumCarClasses 1: every car is the player's class.

Speeds: iRacing sends the odd wild speed (over 400 m/s for the player; the network moves other cars in
jumps). A speed over 110 m/s or below -20 m/s (CrewChief's limits) is never used: the car keeps its last
good speed; the map's slow check takes the last good speed too, so a spike does not throw away the lap.

More than 64 cars: the player's car past the telemetry arrays (irsdkLogAllCar off in iRacing's app.ini)
is said plainly on Main with the setting that fixes it, instead of waiting for the car for good.

Run against the stand-in for iRacing's shared memory (test_iracing_source.FakeIracing): never a real
game, and nothing is played (the voice's say() is replaced) or written (no log folder, a temporary map
folder). Le Mans Ultimate is not touched by any of it."""
import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from race_engineer import iracing_source as ir  # noqa: E402
from race_engineer.server import App  # noqa: E402
from race_engineer.strategist import Strategist  # noqa: E402

from race_engineer.engineer import Engineer  # noqa: E402
import test_iracing_end as _end  # noqa: E402  (neither module's tests collected here: no class bound by name)
import test_iracing_source as _src  # noqa: E402
from test_iracing_source import LENGTH, VARS, FakeIracing, driver, session_doc, to_yaml  # noqa: E402


class _EndLoop(BaseException):
    """Ends App.run_forever in a test (it only catches Exception)."""


def car(idx, cls, screen, class_id, user=None):
    d = driver(idx, f"Driver {idx}", idx + 10, cls=cls, screen=screen, class_id=class_id)
    d["UserID"] = user if user is not None else 1000 + idx
    return d


class ClassNameTests(unittest.TestCase):
    def test_a_class_with_no_short_name_is_one_class(self):
        drivers = [car(7, "", "Porsche 911 GT3 R (992)", 4011), car(5, "", "Chevrolet Corvette Z06 GT3.R", 4011),
                   car(3, "", "Porsche 963", 4029)]
        got = ir.class_names(drivers, 7)
        self.assertEqual(got, {7: "GT3", 5: "GT3", 3: "Class 4029"})
        # Per car, as before, the Corvette was a class of its own.
        self.assertEqual(ir.class_name("", "Chevrolet Corvette Z06 GT3.R", 4011), "Class 4011")

    def test_the_first_short_name_names_the_whole_class(self):
        drivers = [car(2, "", "Mercedes-AMG GT3", 4011), car(4, "GT3 Class", "Porsche 911 GT3 R (992)", 4011),
                   car(6, "", "Chevrolet Corvette Z06 GT3.R", 4011)]
        self.assertEqual(set(ir.class_names(drivers, 2).values()), {"GT3"})

    def test_two_class_ids_never_share_a_name(self):
        # GTD and GT3 both map to "GT3": the player's class keeps it, the other its own short name.
        drivers = [car(7, "GT3", "Porsche 911 GT3 R (992)", 4011), car(3, "GTD", "Ferrari 296 GT3", 4090)]
        self.assertEqual(ir.class_names(drivers, 7), {7: "GT3", 3: "GTD"})
        self.assertEqual(ir.class_names(drivers, 3), {7: "Class 4011", 3: "GT3"})
        # Two classes named only from their cars' names: the lower ID keeps it with no player in either.
        drivers = [car(7, "", "Porsche 911 GT3 R (992)", 4011), car(3, "", "Audi R8 GT3", 4090)]
        self.assertEqual(ir.class_names(drivers, None), {7: "GT3", 3: "Class 4090"})
        # The same short name twice: one keeps it, the other "Class <id>".
        drivers = [car(7, "GT3 Class", "Porsche 911 GT3 R (992)", 4011), car(3, "GT3 Class", "Audi R8 GT3", 4090)]
        self.assertEqual(ir.class_names(drivers, 3), {7: "Class 4011", 3: "GT3"})

    def test_one_class_in_the_session_makes_every_car_the_players(self):
        drivers = [car(7, "", "Porsche 911 GT3 R (992)", 4011), car(3, "", "Mazda MX-5 Cup", 74)]
        self.assertEqual(ir.class_names(drivers, 7, "2"), {7: "GT3", 3: "Class 74"})
        self.assertEqual(ir.class_names(drivers, 7, "1"), {7: "GT3", 3: "GT3"})
        self.assertEqual(ir.class_names(drivers, 7, None), {7: "GT3", 3: "Class 74"})

    def test_the_pace_car_spectators_and_cars_with_no_class_id(self):
        drivers = [driver(0, "Pace Car", 0, cls="", screen="Safety Car", class_id=11, pace=1),
                   car(9, "GT3", "Audi R8 GT3", 4011), car(7, "GT3", "Porsche 911 GT3 R (992)", 4011)]
        drivers[1]["IsSpectator"] = 1
        no_id = car(5, "GTP", "Porsche 963", 0)
        no_id["CarClassID"] = ""
        got = ir.class_names(drivers + [no_id], 7, pace_idx=0)
        self.assertEqual(got, {7: "GT3", 5: "GTP"})

    def test_class_speeds_by_the_class_shown(self):
        drivers = [car(7, "", "Porsche 911 GT3 R (992)", 4011), car(5, "", "Chevrolet Corvette Z06 GT3.R", 4011)]
        drivers[1]["CarClassEstLapTime"] = "112.0000"
        drivers[0]["CarClassRelSpeed"] = drivers[1]["CarClassRelSpeed"] = 50
        got = ir.class_speeds(list(reversed(drivers)), ir.class_names(drivers, 7))
        self.assertEqual(got, {"class_rel_speed": {"GT3": 50.0}, "class_est_lap_s": {"GT3": 112.0}})
        # Without the names, as before (each car's own).
        self.assertIn("Class 4011", ir.class_speeds(drivers)["class_est_lap_s"])


class SpeedRuleTests(unittest.TestCase):
    def test_crewchiefs_limits(self):
        for good in (0.0, 70.0, 110.0, -5.0, -20.0):
            self.assertTrue(ir.plausible_speed(good), good)
        for bad in (110.5, 450.0, -20.5, float("nan"), float("inf"), None, "70"):
            self.assertFalse(ir.plausible_speed(bad), bad)


class _Stand(unittest.TestCase):
    """The stand-in: the player's car 7 (GT3), car 3 (GTP), and the cars a test adds."""
    made = 0
    variables = VARS

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        _Stand.made += 1
        self.game = FakeIracing(f"RaceEngineerTest_iRacing_quirks_{os.getpid()}_{_Stand.made}", self.variables)
        self.addCleanup(self.game.close)
        self.drivers = [driver(0, "Pace Car", 0, cls="", screen="Safety Car", class_id=11, pace=1),
                        car(7, "GT3", "Porsche 911 GT3 R (992)", 4011), car(3, "GTP", "Porsche 963", 4029)]
        self.doc_kw = {}
        self.weekend = {}
        self.info()
        self.game.values.update(
            SessionTime=500.0, SessionNum=2, SessionState=4, SessionFlags=0x4, SessionUniqueID=1,
            SessionTimeRemain=3100.0, SessionLapsTotal=32767, SessionLapsRemainEx=32767, PlayerCarIdx=7,
            IsOnTrack=True, FuelLevel=60.0, Speed=50.0, PlayerTrackSurface=3, PlayerTireCompound=0,
            TireSetsAvailable=255, LFTiresAvailable=255, RFTiresAvailable=255, LRTiresAvailable=255,
            RRTiresAvailable=255, WeekendName="Test weekend")
        for w in ("LF", "RF", "LR", "RR"):
            for s in "LMR":
                self.game.values[f"{w}wear{s}"] = 0.95
        self.dist = {7: 600.0, 3: 900.0}
        for idx, d in self.dist.items():
            self.place(idx, d, 3)
        self.src = ir.IracingSource(cache_dir=self.tmp.name, map_name=self.game.name)
        self.t = 500.0

    def info(self, **kw):
        self.doc_kw.update(kw)
        doc = session_doc(self.drivers, **self.doc_kw)
        doc["WeekendInfo"].update(self.weekend)
        self.game.set_info(to_yaml(doc))

    def place(self, idx, dist, laps, pit=False, surface=3):
        frac = (dist % LENGTH) / LENGTH
        self.game.set_car(idx, laps=laps, pct=frac, surface=surface, pit=pit)
        if idx == 7:
            self.game.values.update(LapDist=frac * LENGTH, LapDistPct=frac, OnPitRoad=pit)

    def poll(self, dt=0.2, **values):
        self.t += dt
        self.game.publish(SessionTime=self.t, **values)
        return self.src.poll()

    def drive(self, polls, speed=50.0, dt=0.2, pit=None, **values):
        """Every car on at `speed` m/s for `polls` updates; the last snapshot."""
        snap = None
        for _ in range(polls):
            for idx in self.dist:
                self.dist[idx] += speed * dt
                self.place(idx, self.dist[idx], 3, pit=bool(pit and idx in pit))
            snap = self.poll(dt, **values)
        return snap

    @staticmethod
    def car(snap, idx):
        return next(c for c in snap.cars if c.id == idx)


class SlotTakenOverTests(_Stand):
    def stopped_once(self):
        self.drive(5)
        self.drive(3, pit={3})
        snap = self.drive(5)
        self.assertEqual(self.car(snap, 3).pit_stops, 1)
        self.assertGreater(self.car(snap, 3).speed_kph, 150.0)
        return snap

    def test_a_new_car_number_at_the_same_slot_is_a_fresh_car(self):
        self.stopped_once()
        self.drivers[2] = driver(3, "Someone Else", 99, cls="GTP", screen="Porsche 963", class_id=4029)
        self.drivers[2]["UserID"] = 1003
        self.info()
        snap = self.drive(1)
        c = self.car(snap, 3)
        self.assertEqual((c.number, c.driver, c.pit_stops), ("99", "Someone Else", 0))
        self.assertEqual(c.speed_kph, 0.0)                    # no speed carried over from the old car
        self.assertIsNone(c.lap_start_s)
        snap = self.drive(5)
        self.assertGreater(self.car(snap, 3).speed_kph, 150.0)   # its own speed from then on
        self.assertEqual(self.car(snap, 3).pit_stops, 0)

    def test_a_new_user_or_car_model_is_a_fresh_car_too(self):
        self.stopped_once()
        self.drivers[2]["UserID"] = 5555                     # the same number, another driver
        self.info()
        self.assertEqual(self.car(self.drive(1), 3).pit_stops, 0)
        self.drive(3, pit={3})
        self.assertEqual(self.car(self.drive(5), 3).pit_stops, 1)
        self.drivers[2]["CarPath"] = "bmwmhybridv8"            # the same driver, another car
        self.info()
        self.assertEqual(self.car(self.drive(1), 3).pit_stops, 0)

    def test_the_same_driver_keeps_the_record(self):
        self.stopped_once()
        self.drivers[2]["UserName"] = "A Rival Renamed"        # the session text again, nothing that says who
        self.info()
        snap = self.drive(1)
        self.assertEqual(self.car(snap, 3).pit_stops, 1)
        self.assertGreater(self.car(snap, 3).speed_kph, 150.0)

    def test_a_team_race_driver_change_is_the_same_car(self):
        self.info(team=1)
        self.stopped_once()
        self.drivers[2]["UserID"] = 5555
        self.drivers[2]["UserName"] = "Second Driver"
        self.info()
        snap = self.drive(1)
        self.assertEqual(self.car(snap, 3).pit_stops, 1)       # the team's car: its stops kept, as before

    def test_the_new_car_is_finished_at_its_own_next_crossing(self):
        # After the chequered flag a car new to the slot is not taken as over the line by the old one's laps.
        self.drive(3)
        src = self.src
        src._flag_laps = {3: 10, 7: 3}
        src._finished = [3]
        self.drivers[2]["CarNumber"] = '"99"'
        self.info()
        self.drive(1)
        self.assertNotIn(3, src._finished)
        self.assertEqual(src._flag_laps[3], 3)


class ClassFromIdTests(_Stand):
    def test_every_car_of_a_class_id_shows_one_class(self):
        self.drivers[1] = car(7, "", "Porsche 911 GT3 R (992)", 4011)
        self.drivers[2] = car(3, "", "Chevrolet Corvette Z06 GT3.R", 4011)
        self.drivers[2]["CarClassEstLapTime"] = "111.0000"
        self.drivers.append(car(5, "", "Porsche 963", 4029))
        self.dist[5] = 1500.0
        self.info()
        snap = self.drive(3)
        self.assertEqual([self.car(snap, i).cls for i in (7, 3, 5)], ["GT3", "GT3", "Class 4029"])
        self.assertEqual(set(snap.extra["class_est_lap_s"]), {"GT3", "Class 4029"})

    def test_one_class_in_the_session(self):
        self.drivers[2] = car(3, "", "Mazda MX-5 Cup", 74)
        self.info()
        snap = self.drive(1)
        self.assertEqual(self.car(snap, 3).cls, "Class 74")
        self.weekend = {"NumCarClasses": 1}
        self.info()
        snap = self.drive(1)
        self.assertEqual(self.car(snap, 3).cls, "GT3")


class SpeedSpikeTests(_Stand):
    def test_a_wild_player_speed_keeps_the_last_good_one(self):
        snap = self.drive(2, Speed=70.0)
        self.assertAlmostEqual(self.car(snap, 7).speed_kph, 252.0, places=3)
        for wild in (450.0, float("nan"), -30.0, 111.0):
            snap = self.drive(1, Speed=wild)
            self.assertAlmostEqual(self.car(snap, 7).speed_kph, 252.0, places=3, msg=wild)
        snap = self.drive(1, Speed=-5.0)                         # a little below 0: standing still
        self.assertEqual(self.car(snap, 7).speed_kph, 0.0)
        snap = self.drive(1, Speed=60.0)
        self.assertAlmostEqual(self.car(snap, 7).speed_kph, 216.0, places=3)

    def test_another_car_moved_in_a_jump_keeps_its_last_good_speed(self):
        snap = self.drive(6)
        self.assertAlmostEqual(self.car(snap, 3).speed_kph, 180.0, delta=1.0)
        self.dist[3] += 300.0                                  # the network puts the car 300 m on at once
        snap = self.drive(1)
        self.assertAlmostEqual(self.car(snap, 3).speed_kph, 180.0, delta=1.0)
        for _ in range(2):
            snap = self.drive(1)
            self.assertLess(self.car(snap, 3).speed_kph, 400.0)
        snap = self.drive(4)                                   # the jump out of the half second: its speed again
        self.assertAlmostEqual(self.car(snap, 3).speed_kph, 180.0, delta=1.0)


class PastTheArraysTests(_Stand):
    def far_player(self):
        self.drivers[1] = car(70, "GT3", "Porsche 911 GT3 R (992)", 4011)
        self.info(player=70)
        self.game.values.update(PlayerCarIdx=70)

    def test_the_player_past_the_64_cars_is_told_how_to_fix_it(self):
        self.far_player()
        with self.assertRaises(ir.SourceNotReady) as cm:
            self.poll()
        said = str(cm.exception)
        self.assertEqual(said, ir.PAST_ARRAYS.format(n=64))
        self.assertIn("64", said)
        self.assertIn("irsdkLogAllCar=1", said)
        self.assertIn("[Misc]", said)
        self.assertIn("app.ini", said)
        self.assertNotEqual(said, ir.NO_CAR)

    def test_a_player_inside_the_arrays_is_as_before(self):
        snap = self.poll()
        self.assertEqual(snap.player_id, 7)
        self.drivers[1]["IsSpectator"] = 1
        self.info()
        with self.assertRaises(ir.SourceNotReady) as cm:
            self.poll()
        self.assertEqual(str(cm.exception), ir.NO_CAR)

    def test_main_shows_it(self):
        self.far_player()
        test = self

        class Scripted(ir.IracingSource):
            n = 0

            def poll(self):
                Scripted.n += 1
                if Scripted.n > 3:
                    raise _EndLoop
                test.t += 0.2
                test.game.publish(SessionTime=test.t)
                return super().poll()

        app = App(lambda: Scripted(cache_dir=self.tmp.name, map_name=self.game.name),
                  log_dir=None, use_claude=False, strategist=Strategist(enabled=False), voice=False, hz=1000.0)
        self.addCleanup(app.close)
        said = []
        app.speaker.say = lambda text, **kw: said.append(str(text)) or True
        with self.assertRaises(_EndLoop):
            app.run_forever()
        state = json.loads(app.state_json)
        self.assertEqual(state["waiting"], ir.PAST_ARRAYS.format(n=64))
        self.assertEqual(said, [])
        page = (ROOT / "race_engineer" / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn("$('waiting').textContent = s.waiting", page)


class SlotIdentityTests(_Stand):
    def test_a_field_missing_for_an_update_is_no_new_driver(self):
        self.assertFalse(ir.new_driver(None, ("7", "1007", "car")))
        self.assertFalse(ir.new_driver(("7", "1007", "car"), ("7", "", "car")))      # UserID left out
        self.assertFalse(ir.new_driver(("7", "", "car"), ("7", "1007", "car")))      # first given now
        self.assertTrue(ir.new_driver(("7", "1007", "car"), ("7", "2002", "car")))
        self.assertTrue(ir.new_driver(("7", "", "car"), ("99", "", "car")))

    def test_the_session_text_leaving_a_field_out_keeps_the_record(self):
        self.drive(5)
        self.drive(3, pit={3})
        self.assertEqual(self.car(self.drive(5), 3).pit_stops, 1)
        del self.drivers[2]["UserID"]                          # one update without the member number
        self.info()
        self.assertEqual(self.car(self.drive(1), 3).pit_stops, 1)
        self.drivers[2]["UserID"] = 1003                       # back, the same member
        self.info()
        self.assertEqual(self.car(self.drive(1), 3).pit_stops, 1)
        del self.drivers[2]["UserID"]                          # left out again, and the next update
        self.info()
        self.assertEqual(self.car(self.drive(1), 3).pit_stops, 1)
        self.drivers[2]["UserID"] = 5555                       # another driver: told from the one known before
        self.info()
        self.assertEqual(self.car(self.drive(1), 3).pit_stops, 0)


class FewerStopsTests(unittest.TestCase):
    """A car new to the slot starts from 0 stops: the engineer does not take that as a stop to re-ask
    Claude about (only a count going up is one)."""

    def test_only_a_count_going_up_is_a_stop(self):
        from types import SimpleNamespace as NS
        eng = Engineer(log_dir=None)
        me = NS(id=7, cls="GT3", number="7", pit_stops=0)
        rival = NS(id=3, cls="GT3", number="8", pit_stops=2)
        snap = NS(flag="green", elapsed_s=100.0)
        eng._note_events(snap, me, [me, rival])
        self.assertEqual(eng._trigger, "class rival #8 pitted (stop 2)")
        eng._trigger = None
        rival.pit_stops, rival.number = 0, "99"                # a new driver in the slot
        eng._note_events(snap, me, [me, rival])
        self.assertIsNone(eng._trigger)
        rival.pit_stops = 1                                    # its own first stop
        eng._note_events(snap, me, [me, rival])
        self.assertEqual(eng._trigger, "class rival #99 pitted (stop 1)")


class MapSpikeTests(unittest.TestCase):
    """A wild Speed in the middle of the player's lap neither counts for the map nor throws away the lap
    being drawn: the map's slow check takes the last good speed."""
    _base = _src.IracingSourceTests
    setUp, info, place, poll, drive, car = (_base.setUp, _base.info, _base.place, _base.poll, _base.drive,
                                            _base.car)

    def test_a_spike_mid_lap_still_draws_the_map(self):
        t, _ = self.drive(100.0, LENGTH - 300.0, 400.0, 2)
        t, _ = self.drive(t, 100.0, 2000.0, 3)
        for dist, wild in ((2102.0, 450.0), (2116.0, float("nan"))):    # on from where the drive left off
            self.place(7, dist, 3, speed=wild)
            self.poll(t)
            t += 0.2
        t, _ = self.drive(t, 2130.0, LENGTH - 2130.0 - 100.0, 3)
        self.assertFalse(self.src.track_extra()["complete"])
        t, _ = self.drive(t, LENGTH, 14.0 * 5 * (ir.MAP_PIT_MARGIN_S + 1.0), 3)
        self.assertTrue(self.src.track_extra()["complete"])

    def test_a_slow_car_still_spoils_the_lap(self):
        t, _ = self.drive(100.0, LENGTH - 300.0, 400.0, 2)
        t, _ = self.drive(t, 100.0, 2000.0, 3)
        self.place(7, 2102.0, 3, speed=5.0)                    # really slow: the lap is not one to map
        self.poll(t)
        t += 0.2
        t, _ = self.drive(t, 2116.0, LENGTH - 2116.0 - 100.0, 3)
        t, _ = self.drive(t, LENGTH, 14.0 * 5 * (ir.MAP_PIT_MARGIN_S + 1.0), 3)
        self.assertFalse(self.src.track_extra()["complete"])


class GridByClassIdTests(_end._Stand):
    """The grid puts each class's cars in its class's slots by their class places: with the short names
    empty, the Corvette is in the Porsche's class there too (per car it was a class of its own, and took
    the Porsche's slot)."""

    def test_the_grid_by_one_class_per_class_id(self):
        self.drivers[1:] = [car(7, "", "Porsche 911 GT3 R (992)", 4011), car(3, "", "Chevrolet Corvette Z06 GT3.R", 4011),
                            car(5, "", "Porsche 963", 4029)]
        # The GTP on pole; the Corvette second overall but second in class, the player first in class.
        self.info(grid=[(0, 0, 5), (1, 1, 3), (2, 0, 7)])
        for idx, dist in ((5, LENGTH - 30.0), (3, LENGTH - 60.0), (7, LENGTH - 90.0)):
            self.place(idx, dist, 0, pos=0, lap=0)
        s = self.poll(30.0, SessionState=3, SessionTimeRemain=-1.0)
        self.assertEqual([self.car(s, i).cls for i in (7, 3, 5)], ["GT3", "GT3", "Class 4029"])
        self.assertEqual(self.places(s), [5, 7, 3])


if __name__ == "__main__":
    unittest.main()
