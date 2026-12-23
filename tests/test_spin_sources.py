"""The player's own incidents as the sources give them (hits.py reads these): Le Mans Ultimate's
repair time from the pit estimate and its pit menu's DAMAGE item, iRacing's incident points and
repair times (and that it measures tread only in the stall), the simulator's `player_spins`, and
the --demo-spin option and the start window's "Spin on lap" field that set it.

Nothing here talks to a real game: the readers run against the stand-ins of their own tests."""
import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from race_engineer import hits  # noqa: E402
from race_engineer import iracing_source as ir  # noqa: E402
from race_engineer import launcher  # noqa: E402
from race_engineer import lmu_source as lmu  # noqa: E402
from race_engineer import simulator as simmod  # noqa: E402
from race_engineer.simulator import Simulator, parse_spins  # noqa: E402

import test_iracing_source as ir_tests  # noqa: E402
import test_lmu_source as lmu_tests  # noqa: E402

DATA = Path(__file__).resolve().parent / "data"
WINDOWS = sys.platform == "win32"


# -- Le Mans Ultimate ---------------------------------------------------------------------------

def gt3_menu(damage_setting=None):
    """The GT3 pit menu as captured (DAMAGE: 'Do Not Repair', 'Repair Body'), its DAMAGE item set
    to this setting (None: as captured, 0 = Do Not Repair)."""
    menu = json.loads((DATA / "lmu_pit_menu_gt3.json").read_text(encoding="utf-8-sig"))
    if damage_setting is not None:
        next(i for i in lmu._menu_items(menu) if i["name"] == "DAMAGE:")["currentSetting"] = damage_setting
    return menu


class LmuParserTests(unittest.TestCase):
    def test_the_estimates_damage_part(self):
        est = {"damage": 24.0, "fuel": 5.68, "tires": 0.0, "total": 30.2, "ve": 6.15}
        self.assertEqual(lmu.parse_menu_repair(est), 24.0)
        self.assertEqual(lmu.parse_menu_repair({"damage": 0, "total": 6.15}), 0.0)    # nothing to repair: kept as 0
        self.assertEqual(lmu.parse_menu_repair({"damage": 12}), 12.0)
        # A total with no damage part: the game leaves it out with nothing to repair, so 0 (a repair
        # that drops out of the estimate clears the old figure).
        self.assertEqual(lmu.parse_menu_repair({"total": 6.15}), 0.0)
        for nonsense in (None, [], "x", {}, {"damage": True}, {"damage": "soon"}, {"damage": -1.0},
                         {"damage": float("nan")}, {"damage": 99999.0}):
            self.assertIsNone(lmu.parse_menu_repair(nonsense), nonsense)

    def test_the_pit_menus_damage_item(self):
        self.assertIs(lmu.parse_pit_repair(gt3_menu()), False)            # as captured: Do Not Repair
        self.assertIs(lmu.parse_pit_repair(gt3_menu(1)), True)            # Repair Body
        nested = {"pitMenu": {"pitMenu": lmu._menu_items(gt3_menu(1))}}    # as the RepairAndRefuel screen nests it
        self.assertIs(lmu.parse_pit_repair(nested), True)
        item = {"name": "DAMAGE:", "currentSetting": 0, "settings": [{"text": "DO NOT REPAIR"}]}
        self.assertIs(lmu.parse_pit_repair([item]), False)                # any case
        item = {"name": " damage: ", "currentSetting": 0, "settings": [{"text": "Repair All"}]}
        self.assertIs(lmu.parse_pit_repair([item]), True)
        for menu in (None, {}, [], [{"name": "TIRES:"}], [{"name": "DAMAGE:", "currentSetting": 3, "settings": []}],
                     [{"name": "DAMAGE:", "currentSetting": 0, "settings": [{"text": "Something"}]}]):
            self.assertIsNone(lmu.parse_pit_repair(menu), menu)
        no_damage_item = [i for i in lmu._menu_items(gt3_menu()) if i["name"] != "DAMAGE:"]
        self.assertIsNone(lmu.parse_pit_repair(no_damage_item))

    def test_both_come_from_answers_already_asked_for(self):
        paths = {key: path for key, path, *_ in lmu._WebApi.FETCHES}
        self.assertEqual(paths["menu_repair_s"], paths["menu_stop_s"])     # one GET serves both
        self.assertEqual(paths["pit_repair"], paths["pit_menu"])


@unittest.skipUnless(WINDOWS, "the game and its shared memory are Windows only")
class LmuSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.game = lmu_tests.FakeGame(f"RaceEngineerTest_spin_{os.getpid()}_{id(self)}")
        self.addCleanup(self.game.close)
        self.me, self.tele = self.game.add_car(7, b"Test Driver", b"McLaren Custom Team 2025 #397", b"GT3", 1,
                                               player=True)
        self.tele.mFuel, self.tele.mFuelCapacity, self.tele.mVirtualEnergy = 60.0, 100.0, 0.80
        self.game.place_car(self.me, 600.0, 3)

    def source(self, pages):
        served = {**lmu_tests.WEB_API_PAGES, **pages}
        api = lmu_tests.FakeWebApi(served)
        api.pages = served                                                  # the very dict it serves from
        self.addCleanup(api.close)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        src = lmu.LmuSource(cache_dir=tmp.name, map_name=self.game.name, web_api_port=api.port)
        self.addCleanup(src.close)
        return src, api

    def wait(self, src, keys):
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and not set(keys) <= set(src._api.values()):
            time.sleep(0.05)
        self.assertLessEqual(set(keys), set(src._api.values()))

    def test_the_repair_time_and_the_menu_setting_reach_the_snapshot(self):
        self.tele.mDentSeverity[0], self.tele.mDentSeverity[3] = 2, 1
        src, api = self.source({"/rest/strategy/pitstop-estimate": {"damage": 24.0, "fuel": 5.68, "tires": 0.0,
                                                                    "total": 30.2, "ve": 6.15},
                                "/rest/garage/PitMenu/receivePitMenu": gt3_menu(1)})
        self.game.publish(500.0)
        first = src.poll()
        self.assertNotIn("pit_repair_s", first.extra)                      # not read yet: not known
        self.assertIsNone(first.extra["repair_set"])
        self.assertEqual(first.extra["damage"], 3)                          # the dents, as before
        self.wait(src, ("menu_repair_s", "pit_repair"))
        s = src.poll()
        self.assertEqual((s.extra["pit_repair_s"], s.extra["repair_set"]), (24.0, True))
        self.assertNotIn("tread_live", s.extra)                             # measured on track
        self.assertEqual(api.methods, {"GET"})

    def test_nothing_to_repair_and_do_not_repair(self):
        src, _api = self.source({"/rest/garage/PitMenu/receivePitMenu": gt3_menu(0)})   # estimate has no damage
        self.game.publish(500.0)
        src.poll()
        self.wait(src, ("pit_repair", "menu_stop_s"))
        s = src.poll()
        self.assertEqual(s.extra["pit_repair_s"], 0.0)                      # no damage part: nothing to repair
        self.assertIs(s.extra["repair_set"], False)
        src2, _api2 = self.source({"/rest/strategy/pitstop-estimate": {"damage": 0.0, "total": 6.15}})
        src2.poll()
        self.wait(src2, ("menu_repair_s",))
        s = src2.poll()
        self.assertEqual(src2._api.values()["menu_repair_s"], 0.0)           # kept, so a repair done clears it
        self.assertEqual(s.extra["pit_repair_s"], 0.0)                      # and sent: 0 = nothing to repair

    def test_a_finished_repair_reads_0(self):
        est = {"damage": 24.0, "fuel": 5.68, "tires": 0.0, "total": 30.2, "ve": 6.15}
        src, api = self.source({"/rest/strategy/pitstop-estimate": est})
        self.game.publish(500.0)
        src.poll()
        self.wait(src, ("menu_repair_s",))
        self.assertEqual(src.poll().extra["pit_repair_s"], 24.0)
        api.pages["/rest/strategy/pitstop-estimate"] = dict(est, damage=0.0)   # the stop repaired it
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and src._api.values().get("menu_repair_s") != 0.0:
            time.sleep(0.05)
        self.assertEqual(src.poll().extra["pit_repair_s"], 0.0)              # present and 0, not left out


# -- iRacing ------------------------------------------------------------------------------------

REPAIR_VARS = [("PitRepairLeft", 4, 1), ("PitOptRepairLeft", 4, 1), ("PlayerCarMyIncidentCount", 2, 1)]


class IracingValuesTests(unittest.TestCase):
    class V:
        def __init__(self, **values):
            self.values = values

        def get(self, name, default=None):
            return self.values.get(name, default)

    def test_values(self):
        out = ir.repair_values(self.V(PitRepairLeft=24.04, PitOptRepairLeft=31.5, PlayerCarMyIncidentCount=4))
        self.assertEqual(out, {"tread_live": False, "pit_repair_s": 24.0, "pit_opt_repair_s": 31.5,
                               "incident_points": 4})
        self.assertEqual(ir.repair_values(self.V()), {"tread_live": False})                 # none published
        # Published and 0: sent as 0 (nothing left to repair), so a done repair clears the old figure.
        self.assertEqual(ir.repair_values(self.V(PitRepairLeft=0.0, PitOptRepairLeft=0.0, PlayerCarMyIncidentCount=0)),
                         {"tread_live": False, "pit_repair_s": 0.0, "pit_opt_repair_s": 0.0, "incident_points": 0})
        self.assertEqual(ir.repair_values(self.V(PitRepairLeft=0.0)), {"tread_live": False, "pit_repair_s": 0.0})
        self.assertEqual(ir.repair_values(self.V(PitOptRepairLeft=0)), {"tread_live": False, "pit_opt_repair_s": 0.0})
        self.assertEqual(ir.repair_values(self.V(PitRepairLeft=-1.0, PitOptRepairLeft=36000.0)), {"tread_live": False})
        self.assertEqual(ir.repair_values(self.V(PitRepairLeft=float("nan"), PlayerCarMyIncidentCount=-1)),
                         {"tread_live": False})


@unittest.skipUnless(WINDOWS, "iRacing and its shared memory are Windows only")
class IracingSnapshotTests(unittest.TestCase):
    def make(self, variables):
        game = ir_tests.FakeIracing(f"RaceEngineerTest_iRacingSpin_{os.getpid()}_{id(self)}_{len(variables)}",
                                    variables=variables)
        self.addCleanup(game.close)
        drivers = [ir_tests.driver(0, "Pace Car", 0, cls="", screen="Safety Car", class_id=11, pace=1),
                   ir_tests.driver(7, "Test Driver", 42)]
        game.set_info(ir_tests.to_yaml(ir_tests.session_doc(drivers)))
        game.values.update(
            SessionTime=500.0, SessionNum=2, SessionState=4, SessionFlags=0x4, SessionUniqueID=1,
            SessionTimeRemain=3100.0, SessionLapsTotal=32767, SessionLapsRemainEx=32767, PlayerCarIdx=7,
            IsOnTrack=True, FuelLevel=60.0, Speed=70.0, PlayerTrackSurface=3, PlayerTireCompound=0,
            TireSetsAvailable=255, LFTiresAvailable=255, RFTiresAvailable=255, LRTiresAvailable=255,
            RRTiresAvailable=255, WeekendName="Test weekend", LapDistPct=0.1)
        game.set_car(7, laps=3, pct=0.1, surface=3, pit=False)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return game, ir.IracingSource(cache_dir=tmp.name, map_name=game.name)

    def test_without_the_variables(self):
        game, src = self.make(ir_tests.VARS)
        game.publish(SessionTime=500.0)
        s = src.poll()
        self.assertIs(s.extra["tread_live"], False)
        for key in ("pit_repair_s", "pit_opt_repair_s", "incident_points"):
            self.assertNotIn(key, s.extra)

    def test_with_the_variables(self):
        game, src = self.make(ir_tests.VARS + REPAIR_VARS)
        game.publish(SessionTime=500.0, PitRepairLeft=0.0, PitOptRepairLeft=0.0, PlayerCarMyIncidentCount=0)
        s = src.poll()
        self.assertEqual(s.extra["incident_points"], 0)
        self.assertEqual((s.extra["pit_repair_s"], s.extra["pit_opt_repair_s"]), (0.0, 0.0))   # published: 0 = nothing
        game.publish(SessionTime=501.0, PitRepairLeft=22.5, PitOptRepairLeft=40.0, PlayerCarMyIncidentCount=4)
        s = src.poll()
        self.assertEqual((s.extra["pit_repair_s"], s.extra["pit_opt_repair_s"], s.extra["incident_points"]),
                         (22.5, 40.0, 4))
        self.assertIs(s.extra["tread_live"], False)
        game.publish(SessionTime=502.0, PitRepairLeft=0.0, PitOptRepairLeft=0.0, PlayerCarMyIncidentCount=4)
        s = src.poll()
        self.assertEqual((s.extra["pit_repair_s"], s.extra["pit_opt_repair_s"]), (0.0, 0.0))   # repaired: reads 0


# -- the simulator ------------------------------------------------------------------------------

class ParseSpinsTests(unittest.TestCase):
    def test_good_forms(self):
        self.assertEqual(parse_spins("12"), [(12, simmod.SPIN_AT)])
        self.assertEqual(parse_spins(" 30 , 12 "), [(12, 0.5), (30, 0.5)])
        self.assertEqual(parse_spins("12:0.3,4"), [(4, 0.5), (12, 0.3)])
        self.assertEqual(parse_spins([5, (7, 0.2)]), [(5, 0.5), (7, 0.2)])

    def test_bad_ones_name_the_part(self):
        for spec in ("", "x", "0", "-3", "12:1.0", "12:0.01", "12.5", "12:a", "1:2:3", "12,,13", [True], [(1, "x")]):
            with self.assertRaises(ValueError, msg=spec) as cm:
                parse_spins(spec)
            self.assertTrue(str(cm.exception).startswith(("bad spin", "no spin")), cm.exception)
        with self.assertRaises(ValueError):
            Simulator(race_minutes=10, seed=1, player_spins="oops")


def player(sim):
    snap = sim.snapshot()
    return snap, next(c for c in snap.cars if c.id == snap.player_id)


class SimulatorSpinTests(unittest.TestCase):
    SPIN_LAP = 3

    def run_both(self, until_s, step=0.5, **kw):
        """The same race with and without a spin, stepped together; every other car compared each step."""
        plain = Simulator(race_minutes=60, seed=3, **kw)
        spun = Simulator(race_minutes=60, seed=3, player_spins=[self.SPIN_LAP], **kw)
        rows = []
        while spun.t < until_s:
            plain.step(step)
            spun.step(step)
            a, b = plain.snapshot(), spun.snapshot()
            for ca, cb in zip(a.cars, b.cars):
                if ca.id != a.player_id:
                    self.assertEqual((ca.laps, ca.lap_frac, ca.pit_stops, ca.in_pit, ca.speed_kph, ca.last_lap_s),
                                     (cb.laps, cb.lap_frac, cb.pit_stops, cb.in_pit, cb.speed_kph, cb.last_lap_s),
                                     f"car {ca.id} at {b.elapsed_s:.1f} s")
            rows.append((a, b))
        return plain, spun, rows

    def test_no_spin_option_changes_nothing(self):
        plain, empty = Simulator(race_minutes=20, seed=5), Simulator(race_minutes=20, seed=5, player_spins=[])
        for _ in range(240):
            plain.step(5.0)
            empty.step(5.0)
        a, b = plain.snapshot(), empty.snapshot()
        self.assertEqual([(c.laps, c.lap_frac, c.pit_stops) for c in a.cars],
                         [(c.laps, c.lap_frac, c.pit_stops) for c in b.cars])
        self.assertEqual(a.tyre_tread_pct, b.tyre_tread_pct)
        for key in ("damage", "repair_set", "pit_repair_s", "impact_s", "impact_force"):
            self.assertNotIn(key, a.extra)                                   # off: as before
        self.assertEqual((b.extra["damage"], b.extra["repair_set"]), (0, True))   # on with no spin: no damage
        self.assertEqual(b.extra["pit_repair_s"], 0)                        # as the game's estimate: 0 = nothing

    def test_the_spin(self):
        plain, spun, rows = self.run_both(800.0)
        slow = [(b.elapsed_s, p.speed_kph) for _a, b in rows for p in [player_of(b)]
                if p.laps == self.SPIN_LAP - 1 and not p.in_pit and p.speed_kph < 25.0]
        self.assertTrue(slow, "the car never slowed")
        span = slow[-1][0] - slow[0][0]
        self.assertTrue(4.0 <= span <= simmod.SPIN_S + 0.5, slow)            # about 5 s below 25 km/h
        first = next(i for i, (_a, b) in enumerate(rows) if b.extra.get("damage"))
        before, after = rows[first - 1][1], rows[first][1]
        self.assertEqual((before.extra["damage"], after.extra["damage"]), (0, simmod.SPIN_DAMAGE))
        lost = [x - y for x, y in zip(before.tyre_tread_pct, after.tyre_tread_pct)]
        for got, lump in zip(lost, simmod.SPIN_LUMP_PCT):                    # the uneven lump (and a step's wear)
            self.assertGreaterEqual(got, lump)
            self.assertLess(got, lump + 0.1)
        self.assertEqual(after.extra["pit_repair_s"], simmod.REPAIR_S_PER_DENT * simmod.SPIN_DAMAGE)
        self.assertIs(after.extra["repair_set"], True)
        self.assertEqual(after.extra["impact_force"], simmod.SPIN_IMPACT)
        self.assertTrue(before.elapsed_s <= after.extra["impact_s"] <= after.elapsed_s)
        self.assertNotIn("damage", rows[first][0].extra)                     # the race without: no damage model
        # The player lost time but the race is the same race: compared above for every other car.
        pa, pb = player_of(rows[-1][0]), player_of(rows[-1][1])
        self.assertLess(pb.laps + pb.lap_frac, pa.laps + pa.lap_frac)

    def test_the_front_left_wears_faster_until_new_tyres(self):
        plain, spun, rows = self.run_both(1300.0)

        def at_line(i, lap):
            return next(r[i] for r in rows if player_of(r[i]).laps == lap).tyre_tread_pct

        lap = self.SPIN_LAP + 2                                              # a whole lap after the spin
        worn_plain = [x - y for x, y in zip(at_line(0, lap), at_line(0, lap + 1))]
        worn_spun = [x - y for x, y in zip(at_line(1, lap), at_line(1, lap + 1))]
        self.assertAlmostEqual(worn_spun[0] / worn_plain[0], simmod.HIT_WEAR, delta=0.02)
        for i in (1, 2, 3):
            self.assertAlmostEqual(worn_spun[i] / worn_plain[i], 1.0, delta=0.02)
        p = spun.player
        base = list(p.base_wear)
        self.assertAlmostEqual(p.wear[0], base[0] * simmod.HIT_WEAR)
        # Run on to a stop with new tyres: the hit corner is gone.
        while spun.t < 3600.0 and p.tread != [100.0] * 4:
            spun.step(0.5)
        while spun.t < 3600.0 and min(p.tread) > 99.0 and p.in_pit:
            spun.step(0.5)
        self.assertIsNone(p.base_wear)
        self.assertEqual(p.wear, base)

    def test_the_next_stop_repairs_it_and_stands_longer(self):
        spun = Simulator(race_minutes=60, seed=3, player_spins=[self.SPIN_LAP], exact_pits=True)
        p = spun.player
        while spun.t < 3600.0 and not p.pit_release:                         # until it stands in the box
            spun.step(0.25)
        self.assertTrue(p.pit_release, "no stop")
        self.assertEqual(p.damage, simmod.SPIN_DAMAGE)
        stood = p.stopped_until - p.lap_start                                # from the moment it arrived
        self.assertAlmostEqual(stood, spun._stop_time(p) + simmod.REPAIR_S_PER_DENT * simmod.SPIN_DAMAGE, places=6)
        snap = spun.snapshot()
        self.assertEqual(snap.extra["pit_repair_s"], 15.0)
        while spun.t < 3600.0 and p.pit_release:
            spun.step(0.25)
        snap = spun.snapshot()
        self.assertEqual(snap.extra["damage"], 0)
        self.assertEqual(snap.extra["pit_repair_s"], 0)                     # repaired: present and 0

    def test_a_spin_due_in_the_pit_lane_is_dropped(self):
        sim = Simulator(race_minutes=30, seed=3, player_spins=[(2, 0.5), (3, 0.5)])
        p = sim.player
        p.laps, p.frac, p.in_pit = 1, 0.4999, True                          # in the lane as it reaches the spot
        sim.step(1.0)
        self.assertGreater(p.frac, 0.5)
        self.assertEqual(sim.snapshot().extra["damage"], 0)
        self.assertEqual(sim._spins, [(3, 0.5)])                             # that one went; the next still to come
        self.assertIsNone(sim._ghost)


class SimulatorSpinAtHighSpeedTests(unittest.TestCase):
    """At a high playback speed one poll (10 a second) steps the race 0.1 x speed seconds: above
    about --speed 50 that is longer than the whole SPIN_S crawl. The first snapshot after the spin
    still shows the car at the crawl, so the spin is read as a spin, not as contact."""
    SPIN_LAP = 3

    def polls(self, dt, until_s=900.0, snapshots=True, **kw):
        sim = Simulator(race_minutes=60, seed=3, player_spins=[self.SPIN_LAP], **kw)
        snaps = []
        while sim.t < until_s:
            sim.step(dt)
            if snapshots:
                snaps.append(sim.snapshot())
        return sim, snaps

    def test_the_first_snapshot_after_the_spin_shows_the_crawl(self):
        for speed in (50, 100, 300, 1000):
            dt = 0.1 * speed
            with self.subTest(speed=speed):
                _sim, snaps = self.polls(dt)
                i = next(i for i, s in enumerate(snaps) if s.extra.get("damage"))
                p = player_of(snaps[i])
                self.assertFalse(p.in_pit)
                self.assertLess(p.speed_kph, hits.STOP_KPH)                # the crawl, however fast the playback
                self.assertLessEqual(p.speed_kph, simmod.SPIN_SPEED * 3.6 + 1e-9)
                nxt = player_of(snaps[i + 1])
                if not nxt.in_pit:
                    self.assertGreater(nxt.speed_kph, hits.STOP_KPH)        # once only: then the car's own speed
                self.assertFalse(_sim.player.spin_unseen)

    def test_the_hit_tracker_reads_it_as_a_spin(self):
        for speed in (10, 50, 100, 300):
            dt = 0.1 * speed
            with self.subTest(speed=speed):
                _sim, snaps = self.polls(dt, until_s=1100.0)
                tracker = hits.HitTracker()
                closed = None
                for s in snaps:
                    p = player_of(s)
                    rec = tracker.update(s, p, laps=p.laps, lap_frac=p.lap_frac, in_pit=p.in_pit, racing=True,
                                         rates=[None] * 4, lap_s=None, now_s=s.elapsed_s)
                    closed = closed or (dict(rec) if rec else None)
                self.assertIsNotNone(closed, "no hit closed")
                self.assertEqual(closed["kind"], "spin")
                self.assertEqual(closed["damage_after"], simmod.SPIN_DAMAGE)

    def test_snapshots_do_not_change_the_race(self):
        """The flag changes only what a snapshot says: the race runs the same whether or not it is
        polled, and every other car runs as in the race without a spin."""
        watched, _snaps = self.polls(30.0)
        unwatched, _none = self.polls(30.0, snapshots=False)
        plain = Simulator(race_minutes=60, seed=3)
        while plain.t < 900.0:
            plain.step(30.0)
        state = lambda c: (c.laps, c.frac, c.speed, c.pit_stops, c.in_pit, list(c.tread), c.damage)   # noqa: E731
        self.assertEqual([state(c) for c in watched.cars], [state(c) for c in unwatched.cars])
        for a, b in zip(plain.cars, watched.cars):
            if b is not watched.player:
                self.assertEqual(state(a)[:5], state(b)[:5], f"car {a.id}")

    def test_off_without_player_spins(self):
        sim = Simulator(race_minutes=20, seed=5)
        for _ in range(20):
            sim.step(30.0)
            self.assertFalse(any(c.spin_unseen for c in sim.cars))
            snap = sim.snapshot()
            self.assertNotIn("pit_repair_s", snap.extra)
            self.assertNotIn("damage", snap.extra)


def player_of(snap):
    return next(c for c in snap.cars if c.id == snap.player_id)


# -- the command line and the start window ------------------------------------------------------

class OptionTests(unittest.TestCase):
    def run_main(self, *argv):
        import run
        seen = {}

        class FakeApp:
            def __init__(self, make_source, **kw):
                seen["source"] = make_source()

        class Out(io.StringIO):
            def reconfigure(self, **kw):
                pass

        with mock.patch.object(run, "App", FakeApp), mock.patch.object(run, "serve", lambda *a, **k: None), \
                mock.patch.object(sys, "argv", ["run.py", "--no-claude", "--voice", "off", *argv]), \
                contextlib.redirect_stdout(Out()), contextlib.redirect_stderr(io.StringIO()):
            run.main()
        return seen.get("source")

    def test_demo_spin(self):
        sim = self.run_main("--source", "sim", "--demo-spin", "12,30:0.2")
        self.assertEqual(sim._spins, [(12, 0.5), (30, 0.2)])
        self.assertIsNone(self.run_main("--source", "sim")._spins)

    def test_bad_or_misplaced_spins_are_refused_at_start_up(self):
        for argv in (("--source", "sim", "--demo-spin", "soon"), ("--source", "lmu", "--demo-spin", "12"),
                     ("--source", "iracing", "--demo-spin", "3")):
            with self.assertRaises(SystemExit) as cm:
                self.run_main(*argv)
            self.assertEqual(cm.exception.code, 2, argv)

    def test_the_start_window(self):
        self.assertEqual(launcher.DEFAULTS["sim_spin"], "")
        s = dict(launcher.DEFAULTS, source="sim", sim_spin=" 12,30 ")
        self.assertEqual(launcher.check(s), [])
        args = launcher.arguments(s)
        self.assertEqual(args[args.index("--demo-spin") + 1], "12,30")
        self.assertNotIn("--demo-spin", launcher.arguments(dict(launcher.DEFAULTS, source="sim")))
        self.assertNotIn("--demo-spin", launcher.arguments(dict(s, source="lmu")))   # the demo race only
        self.assertEqual(launcher.check(dict(s, sim_spin="lap 12")),
                         ["Spin on lap must be lap numbers from 1, such as 12 or 12,30, or empty."])
        self.assertEqual(launcher.check(dict(s, source="lmu", sim_spin="lap 12")), [])   # not checked for a game
        sim = self.run_main(*args[:args.index("--port")], *args[args.index("--speed"):])
        self.assertEqual(sim._spins, [(12, 0.5), (30, 0.5)])

    def test_saved_like_the_other_demo_fields(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "settings.json"
            launcher.save(dict(launcher.DEFAULTS, sim_spin="7"), path)
            self.assertEqual(launcher.load(path)["sim_spin"], "7")
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["launcher"]["sim_spin"], "7")


if __name__ == "__main__":
    unittest.main()
