"""The player's own hits (hits.py), the wear rate after one (tyres.py), the repair in the plans
(plans.py) and the Engineer's part: the incident and damage in the state, the lap log and the
re-check asked of Claude."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_engineer as te  # noqa: E402

from race_engineer.engineer import REPAIR_S_PER_DENT, Engineer  # noqa: E402
from race_engineer.hits import (HIT_PCT, IMPACT_NEAR_S, MAX_OPEN_S, SETTLE_S,  # noqa: E402
                                HitTracker)
from race_engineer.plans import build_plans, follow_plan  # noqa: E402
from race_engineer.strategist import Strategist  # noqa: E402
from race_engineer.tyres import TyreTracker  # noqa: E402

LAP_S = 100.0
DT = 0.5


class Car:
    """A car going round a 100 s lap, wearing 1% a lap on every tyre, fed to a HitTracker. `rates`
    are the wear rates the tracker is given; `wear` the wear per lap the tyres really have (the
    rates, unless given)."""

    def __init__(self, tracker=None, rates=(1.0,) * 4, tread=(90.0,) * 4, extra=None, wear=None):
        self.h = tracker or HitTracker()
        self.t = 200.0                        # two laps in: racing
        self.rates = list(rates)
        self.wear = list(wear if wear is not None else rates)
        self.tread = list(tread)
        self.extra = dict(extra or {})
        self.speed = 200.0
        self.in_pit = False
        self.racing = True
        self.closed = []

    def step(self, seconds, lump=None, wear=True):
        """Drive on for `seconds`; `lump` = (FL, FR, RL, RR) % taken off over those seconds."""
        n = max(1, round(seconds / DT))
        for _ in range(n):
            self.t += DT
            if wear:
                self.tread = [t - (r or 0.0) * DT / LAP_S for t, r in zip(self.tread, self.wear)]
            if lump:
                self.tread = [t - x / n for t, x in zip(self.tread, lump)]
            laps, frac = int(self.t // LAP_S), (self.t % LAP_S) / LAP_S
            snap = SimpleNamespace(tyre_tread_pct=list(self.tread), extra=dict(self.extra))
            player = SimpleNamespace(speed_kph=self.speed, in_pit=self.in_pit)
            rec = self.h.update(snap, player, laps=laps, lap_frac=frac, in_pit=self.in_pit, racing=self.racing,
                                rates=self.rates, lap_s=LAP_S, now_s=self.t)
            if rec is not None:
                self.closed.append(dict(rec))
        return self


class DetectionTests(unittest.TestCase):
    def test_a_lump_over_two_seconds_opens_a_hit(self):
        c = Car().step(20)
        self.assertIsNone(c.h.state())
        c.step(2, lump=(8, 2, 5, 1))
        st = c.h.state()
        self.assertIsNotNone(st)
        self.assertTrue(st["open"])
        self.assertEqual(st["n"], 1)
        self.assertEqual(st["lap"], 3)
        self.assertTrue(c.h.lap_hit)

    def test_ordinary_wear_opens_nothing(self):
        c = Car(rates=(4.0, 3.0, 2.0, 2.0)).step(300)       # three laps, a fast-wearing front left
        self.assertIsNone(c.h.state())
        self.assertEqual(c.closed, [])

    def test_unknown_rate_allows_for_ordinary_wear(self):
        c = Car(rates=(None,) * 4)
        c.rates_true = (5.0,) * 4
        # Wets on a drying track: 5% a lap, no rate yet. 15 s of it is 0.75%: not a hit.
        for _ in range(60):
            c.tread = [t - 5.0 * 5.0 / LAP_S for t in c.tread]
            c.step(5, wear=False)
        self.assertEqual(c.closed, [])

    def test_a_lock_up_of_one_and_a_half_percent_opens_nothing(self):
        c = Car().step(20).step(1, lump=(1.5, 0, 0, 0)).step(30)
        self.assertIsNone(c.h.state())
        self.assertEqual(c.closed, [])
        self.assertLess(1.5, HIT_PCT)

    def test_nothing_opens_in_the_pit_lane_or_with_new_tyres(self):
        c = Car().step(20)
        c.in_pit = True
        c.step(5, lump=(10, 10, 10, 10))      # the stall's reading of the tread: not a hit
        c.in_pit = False
        c.step(30)
        self.assertIsNone(c.h.state())
        # New tyres: the tread goes up. Never a hit, whatever comes before it in the window.
        c.tread = [100.0] * 4
        c.step(30)
        self.assertIsNone(c.h.state())

    def test_nothing_opens_before_the_racing(self):
        c = Car()
        c.racing = False
        c.step(5).step(2, lump=(8, 0, 0, 0)).step(5)
        self.assertIsNone(c.h.state())


class SettleTests(unittest.TestCase):
    def test_it_closes_once_settled_with_the_figures(self):
        c = Car().step(20)
        before = list(c.tread)
        c.step(2, lump=(8, 2, 5, 1))
        c.step(3, lump=(0, 0, 0.6, 0))            # a little more as it slides on
        self.assertEqual(c.closed, [])            # still going
        c.step(SETTLE_S + 2)
        self.assertEqual(len(c.closed), 1)
        rec = c.closed[0]
        self.assertFalse(rec["open"])
        self.assertEqual(rec["kind"], "tyres")
        for got, want in zip(rec["before_pct"], before):           # the tread just before the hit
            self.assertAlmostEqual(got, want, delta=0.06)
        # What was lost beyond ordinary wear, 1 dp.
        self.assertEqual(rec["lost_pct"], [8.0, 2.0, 5.6, 1.0])
        self.assertEqual(rec["uneven_pct"], round(max(c.tread) - min(c.tread), 1))
        self.assertEqual([round(x, 1) for x in rec["after_pct"]], [round(t, 1) for t in c.tread])
        c.step(60)
        self.assertEqual(len(c.closed), 1)        # once only
        st = c.h.state()
        self.assertTrue(st["current"])
        self.assertGreater(st["ago_s"], 60)

    def test_two_hits_are_two_records(self):
        c = Car().step(20).step(2, lump=(8, 0, 0, 0)).step(20)
        c.step(2, lump=(0, 6, 0, 0)).step(20)
        self.assertEqual([r["n"] for r in c.closed], [1, 2])
        self.assertEqual(c.h.state()["n"], 2)

    def test_new_tyres_end_it(self):
        c = Car().step(20).step(2, lump=(8, 0, 0, 0)).step(20)
        self.assertIsNotNone(c.h.state())
        c.in_pit = True
        c.tread = [100.0] * 4
        c.step(10)
        self.assertIsNone(c.h.state())

    def test_lap_hit_resets_at_the_line(self):
        c = Car()
        c.t = 230.0
        c.step(5).step(2, lump=(8, 0, 0, 0)).step(20)
        self.assertTrue(c.h.lap_hit)
        c.step(300 - c.t + 1)                     # over the line into lap 4
        self.assertFalse(c.h.lap_hit)


class KindTests(unittest.TestCase):
    def test_a_stop_on_track_is_a_spin(self):
        c = Car().step(20)
        c.speed = 10.0
        c.step(4, lump=(8, 0, 5, 0))
        c.speed = 150.0
        c.step(20)
        self.assertEqual(c.closed[0]["kind"], "spin")

    def test_a_stop_just_before_counts(self):
        c = Car().step(20)
        c.speed = 5.0
        c.step(3, wear=False)
        c.speed = 80.0
        c.step(4).step(2, lump=(6, 0, 0, 0)).step(20)
        self.assertEqual(c.closed[0]["kind"], "spin")

    def test_damage_rising_is_contact(self):
        c = Car(extra={"damage": 0}).step(20)
        c.extra["damage"] = 3
        c.step(2, lump=(3, 0, 0, 0))
        c.extra["damage"] = 4                     # still rising: still open
        c.step(3)
        c.step(SETTLE_S + 1)
        rec = c.closed[0]
        self.assertEqual(rec["kind"], "contact")
        self.assertEqual((rec["damage_before"], rec["damage_after"]), (0, 4))

    def test_damage_alone_opens_one(self):
        c = Car(extra={"damage": 0}).step(20)
        c.extra["damage"] = 2
        c.step(SETTLE_S + 2)
        self.assertEqual(len(c.closed), 1)
        self.assertEqual(c.closed[0]["kind"], "contact")
        self.assertEqual(c.closed[0]["lost_pct"], [0.0] * 4)

    def test_repaired_damage_ends_it(self):
        c = Car(extra={"damage": 0}).step(20)
        c.extra["damage"] = 3
        c.step(SETTLE_S + 2)
        self.assertIsNotNone(c.h.state())
        c.in_pit = True
        c.extra["damage"] = 0
        c.step(5)
        self.assertIsNone(c.h.state())

    def test_iracing_points_open_a_hit_with_no_tyre_figures(self):
        c = Car(extra={"tread_live": False, "incident_points": 2}).step(20)
        c.speed = 8.0
        c.extra["incident_points"] = 4
        c.step(3, wear=False)
        c.speed = 150.0
        c.step(SETTLE_S + 2)
        rec = c.closed[0]
        self.assertEqual(rec["kind"], "spin")
        self.assertEqual(rec["points"], 2)
        self.assertIsNone(rec["lost_pct"])
        self.assertIsNone(rec["before_pct"])
        self.assertIsNone(rec["uneven_pct"])

    def test_iracing_one_point_is_nothing(self):
        c = Car(extra={"tread_live": False, "incident_points": 0}).step(20)
        c.extra["incident_points"] = 1
        c.step(20)
        self.assertEqual(c.closed, [])


def lap_of(t: TyreTracker, lap: int, wear, start):
    tread = list(start)
    for step in range(10):
        t.update(lap, step / 10, tread, False, condition="dry-dry")
        tread = [a - w / 10 for a, w in zip(tread, wear)]
    return tread


def r2(rates):
    return [None if r is None else round(r, 2) for r in rates]


NO_IMPACT = {"damage": 0, "impact_s": None, "impact_force": None}    # as Le Mans Ultimate's reader gives it


class DamageWithNothingHitTests(unittest.TestCase):
    """Barcelona, 18 December 2026: after a pit stop the game's dent reading went from 0 to 1 with no
    tread lost and nothing touched. The app said "Contact. Repair adds about 12 seconds." A rise in
    the damage is contact only when the game recorded an impact with it (extra["impact_s"],
    extra["impact_force"]); else, with no tread lost, its kind is "damage"."""

    def test_one_dent_with_no_impact_and_no_tread_lost_is_damage(self):
        c = Car(extra=NO_IMPACT).step(20)
        c.extra["damage"] = 1
        c.step(1)
        st = c.h.state()
        self.assertEqual((st["open"], st["kind"], st["impact"], st["minor"]), (True, "damage", False, True))
        c.step(SETTLE_S + 2)
        rec = c.closed[0]
        self.assertEqual(rec["kind"], "damage")
        self.assertIs(rec["impact"], False)
        self.assertTrue(rec["minor"])
        self.assertEqual(rec["lost_pct"], [0.0] * 4)
        self.assertEqual((rec["damage_before"], rec["damage_after"]), (0, 1))
        # It still describes the car until the repair: the plans carry it.
        self.assertTrue(c.h.current)
        self.assertEqual(c.h.state()["kind"], "damage")

    def test_an_impact_long_before_is_not_what_did_it(self):
        c = Car(extra=dict(NO_IMPACT, impact_s=100.0, impact_force=4000.0)).step(20)     # two minutes ago
        c.extra["damage"] = 1
        c.step(SETTLE_S + 2)
        self.assertEqual((c.closed[0]["kind"], c.closed[0]["impact"]), ("damage", False))

    def test_an_impact_just_before_the_rise_is_contact(self):
        c = Car(extra=NO_IMPACT).step(20)
        c.extra.update(damage=1, impact_s=c.t - IMPACT_NEAR_S + 1.0, impact_force=3000.0)
        c.step(SETTLE_S + 2)
        rec = c.closed[0]
        self.assertEqual((rec["kind"], rec["impact"], rec["minor"]), ("contact", True, False))

    def test_an_impact_of_any_size_is_an_impact(self):
        # The game gives only its LAST impact, read ten times a second. A real hit followed within a
        # tenth of a second by a scrape along the wall leaves only the scrape to read (size 20 here,
        # the big first hit written over): with a floor on the size it read "Body damage", "no
        # contact seen", and the banner dropped after a minute. So does a light tap.
        for force in (20.0, 40.0, 0.5, 4000.0, None):
            c = Car(extra=NO_IMPACT).step(20)
            c.extra.update(damage=1, impact_s=c.t, impact_force=force)
            c.step(SETTLE_S + 2)
            rec = c.closed[0]
            self.assertEqual((rec["kind"], rec["impact"], rec["minor"]), ("contact", True, False), force)
        # The scrapes go on after the dent: each a new last impact, each small.
        c = Car(extra=NO_IMPACT).step(20)
        c.extra.update(damage=1, impact_s=c.t, impact_force=20.0)
        for _ in range(4):
            c.step(DT)
            c.extra.update(impact_s=c.t, impact_force=20.0)
        c.step(SETTLE_S + 2)
        self.assertEqual((c.closed[0]["kind"], c.closed[0]["impact"]), ("contact", True))

    def test_an_impact_reported_while_it_is_open_makes_it_contact(self):
        c = Car(extra=NO_IMPACT).step(20)
        c.extra["damage"] = 1
        c.step(2)
        self.assertEqual(c.h.state()["kind"], "damage")
        c.extra.update(impact_s=c.t, impact_force=2500.0)
        c.step(SETTLE_S + 2)
        self.assertEqual((c.closed[0]["kind"], c.closed[0]["minor"]), ("contact", False))

    def test_tread_lost_with_the_dent_is_still_contact(self):
        # Something took a lump of tread and dented the car: not a reading that moved by itself.
        c = Car(extra=NO_IMPACT).step(20)
        c.extra["damage"] = 1
        c.step(2, lump=(3, 0, 0, 0))
        c.step(SETTLE_S + 2)
        rec = c.closed[0]
        self.assertEqual((rec["kind"], rec["impact"], rec["minor"]), ("contact", False, False))
        # A little over a percent, seen only after the damage rose: the same.
        c = Car(extra=NO_IMPACT).step(20)
        c.extra["damage"] = 1
        c.step(1).step(2, lump=(0, 1.4, 0, 0)).step(SETTLE_S + 2)
        self.assertEqual(c.closed[0]["kind"], "contact")

    def test_two_points_with_nothing_hit_is_damage_but_not_minor(self):
        c = Car(extra=NO_IMPACT).step(20)
        c.extra["damage"] = 2
        c.step(SETTLE_S + 2)
        self.assertEqual((c.closed[0]["kind"], c.closed[0]["minor"]), ("damage", False))

    def test_one_point_on_a_car_that_already_has_damage_is_not_minor(self):
        # Real contact takes the damage from 0 to 3: "contact", and the driving screen holds its
        # warning until the 33 s repair. Later the reading goes 3 to 4 with nothing hit. The new
        # record replaces the old one; marked minor, "repair +44 s" was dropped from the driving
        # screen a minute later with 4 points of real damage still to repair.
        c = Car(extra=NO_IMPACT).step(20)
        c.extra.update(damage=3, impact_s=c.t, impact_force=4000.0)
        c.step(SETTLE_S + 2)
        first = c.closed[0]
        self.assertEqual((first["kind"], first["minor"], first["damage_after"]), ("contact", False, 3))
        c.step(60)
        c.extra["damage"] = 4
        c.step(SETTLE_S + 2)
        rec = c.closed[1]
        self.assertEqual((rec["kind"], rec["impact"], rec["damage_before"], rec["damage_after"]), ("damage", False, 3, 4))
        self.assertFalse(rec["minor"])
        self.assertEqual((c.h.state()["n"], c.h.state()["minor"]), (rec["n"], False))

    def test_a_stop_on_track_is_still_a_spin(self):
        c = Car(extra=NO_IMPACT).step(20)
        c.speed = 10.0
        c.extra["damage"] = 1
        c.step(4)
        c.speed = 150.0
        c.step(SETTLE_S + 2)
        self.assertEqual((c.closed[0]["kind"], c.closed[0]["minor"]), ("spin", False))

    def test_a_source_with_no_impact_reading_calls_it_contact_as_before(self):
        c = Car(extra={"damage": 0}).step(20)                # no "impact_s" key at all: not known
        c.extra["damage"] = 1
        c.step(SETTLE_S + 2)
        rec = c.closed[0]
        self.assertEqual((rec["kind"], rec["impact"], rec["minor"]), ("contact", None, False))

    def test_the_engineer_still_plans_the_repair_and_asks_claude(self):
        strat = FakeStrategist()
        s = te.Stint(Engineer(strategist=strat, log_dir=None), tread=(90.0,) * 4,
                     extra=dict(NO_IMPACT, game="lmu", repair_set=True))
        for _ in range(4):
            s.lap()
        s.part(0.3)
        s.extra["damage"] = 1
        s.lap(start=0.3)
        state = s.line()
        inc = state["incident"]
        self.assertEqual((inc["kind"], inc["minor"], inc["impact"], inc["open"]), ("damage", True, False, False))
        self.assertEqual(state["damage"]["level"], 1)
        self.assertEqual(state["damage"]["repair_s"], REPAIR_S_PER_DENT)             # about 11 s a point
        first = next(p for p in state["plans"] if p["stops"])["stops"][0]
        self.assertEqual(first["repair_s"], REPAIR_S_PER_DENT)                       # in the stop's seconds
        self.assertEqual(len(strat.asked), 1)
        self.assertIn("damage on lap 5", strat.asked[0][0])
        self.assertIn("no tread lost to speak of", strat.asked[0][0])
        self.assertEqual(s.eng.lap_log[-1]["incident"]["kind"], "damage")


class AfterHitRateTests(unittest.TestCase):
    def setUp(self):
        self.t = TyreTracker()
        self.tread = [90.0] * 4
        for lap in range(3):
            self.tread = lap_of(self.t, lap, (1.0,) * 4, self.tread)
        self.t.update(3, 0.0, self.tread, False, condition="dry-dry")
        self.assertEqual(r2(self.t.per_lap), [1.0] * 4)

    def drive(self, lap, wear):
        self.tread = lap_of(self.t, lap, wear, self.tread)
        self.t.update(lap + 1, 0.0, self.tread, False, condition="dry-dry")

    def test_one_lap_after_is_the_higher_and_two_are_their_own(self):
        self.t.mark_hit()
        self.assertEqual(self.t.state()["rate_since_hit"], 0)
        self.assertEqual(r2(self.t.per_lap), [1.0] * 4)
        self.drive(3, (1.4, 0.8, 1.0, 1.0))
        self.assertEqual(r2(self.t.per_lap), [1.4, 1.0, 1.0, 1.0])   # never more hopeful
        self.assertEqual(self.t.state()["rate_since_hit"], 1)
        self.drive(4, (1.3, 0.8, 1.0, 1.0))
        self.assertEqual(r2(self.t.per_lap), [1.3, 0.8, 1.0, 1.0])   # the lower of the two
        self.assertIsNone(self.t.state()["rate_since_hit"])          # every wheel on 2 laps: no longer provisional

    def test_a_new_set_ends_it(self):
        self.t.mark_hit()
        self.drive(3, (1.4, 1.0, 1.0, 1.0))
        self.t.update(4, 0.1, [100.0] * 4, True, condition="dry-dry")
        self.assertIsNone(self.t.state()["rate_since_hit"])
        self.assertEqual(self.t.state()["uneven_pct"], 0.0)

    def test_without_a_hit_nothing_changes(self):
        self.drive(3, (1.4, 1.0, 1.0, 1.0))
        self.assertEqual(r2(self.t.per_lap), [1.0] * 4)              # median of 1, 1, 1, 1.4
        self.assertIsNone(self.t.state()["rate_since_hit"])

    def test_forget_last_lap(self):
        self.drive(3, (5.0, 1.0, 1.0, 1.0))
        self.t.forget_last_lap()
        self.assertEqual(len(self.t.samples["dry-dry"][0]), 3)


RACE = dict(current_lap=1, lap_frac=0.0, laps_to_finish=40, fuel_l=60.0, fuel_per_lap=3.0, capacity_l=100.0,
            tyre_tread=90.0, tyre_rate=1.0)


def plan(plans, key):
    return next(p for p in plans if p["key"] == key)


class PlanTests(unittest.TestCase):
    def test_repair_goes_on_the_first_stop_only(self):
        base = build_plans(**RACE)
        hit = build_plans(**RACE, repair_s=24.0)
        for key in ("long", "now"):
            b, h = plan(base, key), plan(hit, key)
            self.assertEqual(h["stops"][0]["repair_s"], 24)
            self.assertEqual(h["stops"][0]["est_stop_s"] - b["stops"][0]["est_stop_s"], 24)
            self.assertAlmostEqual(h["est_time_cost_s"] - b["est_time_cost_s"], 24.0, places=1)
            self.assertTrue(all("repair_s" not in s for s in h["stops"][1:]))
            self.assertTrue(all("repair_s" not in s for s in b["stops"]))

    def test_defaults_change_nothing(self):
        self.assertEqual(build_plans(**RACE), build_plans(**RACE, repair_s=0.0, tyre_fresh_rate=None))

    def test_follow_plan_takes_them_too(self):
        p = follow_plan(stop_lap=10, **RACE, repair_s=30.0)
        self.assertEqual((p["stops"][0]["lap"], p["stops"][0]["repair_s"]), (10, 30))

    def test_a_new_set_wears_at_the_fastest_wheel(self):
        race = dict(current_lap=1, lap_frac=0.0, laps_to_finish=60, fuel_l=60.0, fuel_per_lap=3.0,
                    capacity_l=100.0, tyre_tread=60.0, tyre_rate=1.0)
        base, fresh = build_plans(**race), build_plans(**race, tyre_fresh_rate=1.5)
        # The set fitted at lap 19 wears 1.5 a lap: kept at lap 52 it would go below 45, so it is changed.
        self.assertEqual([(s["lap"], s["new_tyres"]) for s in plan(base, "long")["stops"]], [(19, True), (52, False)])
        self.assertEqual([(s["lap"], s["new_tyres"]) for s in plan(fresh, "long")["stops"]], [(19, True), (52, True)])
        self.assertEqual((plan(base, "now")["end_tread_pct"], plan(fresh, "now")["end_tread_pct"]), (74.0, 61.0))


class FakeStrategist(Strategist):
    def __init__(self):
        super().__init__(enabled=False)
        self.asked = []

    def request(self, reason, incident=None):
        self.asked.append((reason, incident))


class EngineerTests(unittest.TestCase):
    def stint(self, **kw):
        self.strat = FakeStrategist()
        self.eng = Engineer(strategist=self.strat, log_dir=kw.pop("log_dir", None))
        return te.Stint(self.eng, **kw)

    def test_the_hit_lap_never_sets_the_rate_and_the_rate_is_remeasured(self):
        s = self.stint(tread=(90.0,) * 4)
        for _ in range(4):
            s.lap(wear=(1.0,) * 4)
        self.assertEqual(s.line()["tyres"]["wear_per_lap"], [1.0] * 4)
        s.lap(wear=(1.0,) * 4, hit=(0.4, 0, 8.0))         # 8% off the front left on lap 5
        after = s.line()
        self.assertEqual(after["tyres"]["wear_per_lap"], [1.0] * 4)       # not 9 a lap: the lump is no rate
        self.assertEqual(after["tyres"]["rate_since_hit"], 0)
        inc = after["incident"]
        self.assertEqual((inc["n"], inc["lap"], inc["open"], inc["kind"]), (1, 5, False, "tyres"))
        self.assertEqual(inc["lost_pct"], [8.0, 0.0, 0.0, 0.0])
        self.assertIn("long", inc["stops_before"])
        self.assertEqual(self.strat.asked, [("incident 1: tyres on lap 5; tread lost FL 8.0", 1)])
        self.assertEqual(s.eng.lap_log[-1]["incident"],
                         {"n": 1, "kind": "tyres", "lost_pct": [8.0, 0.0, 0.0, 0.0], "damage_before": None,
                          "damage_after": None})
        self.assertNotIn("incident", s.eng.lap_log[-2])
        s.lap(wear=(1.3, 1.0, 1.0, 1.0))
        one = s.line()["tyres"]
        self.assertEqual((one["wear_per_lap"][0], one["rate_since_hit"]), (1.3, 1))
        s.lap(wear=(1.2, 1.0, 1.0, 1.0))
        two = s.line()
        self.assertEqual((two["tyres"]["wear_per_lap"][0], two["tyres"]["rate_since_hit"]), (1.2, None))
        self.assertEqual(len(self.strat.asked), 1)                       # once per incident
        summary = s.eng.summary(two)
        self.assertEqual(summary["incident"]["n"], 1)
        self.assertIn("damage", summary)

    def test_a_hit_near_the_line_is_logged_on_its_own_lap(self):
        with tempfile.TemporaryDirectory() as d:
            s = self.stint(tread=(90.0,) * 4, log_dir=d)
            for _ in range(3):
                s.lap()
            s.lap(hit=(0.95, 2, 6.0))                     # 5 s before the line: it settles on the next lap
            self.assertNotIn("incident", s.eng.lap_log[-1])
            s.part(0.2)
            log = s.eng.lap_log
            self.assertEqual(log[-1]["lap"], 4)
            self.assertEqual(log[-1]["incident"]["lost_pct"][2], 6.0)
            rows = [json.loads(line) for f in Path(d).rglob("*.jsonl")
                    for line in f.read_text(encoding="utf-8").splitlines()]
            self.assertEqual([r.get("incident", {}).get("n") for r in rows if r.get("lap") == 4], [1])

    def test_a_lump_seen_at_the_line_leaves_the_lap_before_out_too(self):
        s = self.stint(tread=(90.0,) * 4)
        for _ in range(4):
            s.lap()
        s.line()
        self.assertEqual(len(s.eng.tyres.samples[s.eng.tyres.condition][0]), 3)
        s.lap(hit=(0.99, 0, 8.0))                     # first read on the line
        out = s.line()
        self.assertEqual(len(s.eng.tyres.samples[s.eng.tyres.condition][0]), 3)   # lap 4 taken back out
        self.assertEqual(out["tyres"]["wear_per_lap"], [1.0] * 4)
        self.assertTrue(s.eng.hits.lap_hit)

    def test_damage_state_rules(self):
        def dmg(**extra):
            return Engineer._damage_state(SimpleNamespace(extra=extra))

        self.assertIsNone(dmg())
        self.assertIsNone(dmg(damage=0))                     # no damage level, no repair: no damage
        self.assertIsNone(dmg(damage=0, pit_repair_s=0.0, repair_set=True))
        self.assertIsNone(dmg(pit_repair_s=0.0, pit_opt_repair_s=0.0, tread_live=False))   # a clean iRacing car
        self.assertEqual(dmg(damage=3)["repair_s"], 3 * REPAIR_S_PER_DENT)
        self.assertEqual(dmg(damage=3)["repair_from"], "estimate")
        self.assertEqual(dmg(damage=3, pit_repair_s=22.4)["repair_s"], 22.4)
        self.assertEqual(dmg(damage=3, pit_repair_s=22.4)["repair_from"], "game")
        self.assertEqual(dmg(damage=3, pit_repair_s=22.4, repair_set=False)["repair_s"], 0.0)
        self.assertEqual(dmg(damage=3, repair_set=True)["repair_set"], True)
        ir = dmg(pit_repair_s=30.0, pit_opt_repair_s=12.0)
        self.assertEqual((ir["level"], ir["repair_s"], ir["repair_from"], ir["optional_s"]), (None, 30.0, "game", 12.0))
        self.assertIsNone(dmg(pit_repair_s=0.0))
        # The game's figure wins whenever it is given, 0 included (0: nothing to repair).
        zero = dmg(damage=3, pit_repair_s=0.0)
        self.assertEqual((zero["level"], zero["repair_s"], zero["repair_from"]), (3, 0.0, "game"))
        self.assertEqual(dmg(pit_opt_repair_s=8.0), {"level": None, "repair_s": 0.0, "repair_from": None,
                                                     "repair_set": None, "optional_s": 8.0})

    def test_le_mans_ultimate_repair_rules(self):
        """Le Mans Ultimate: a repair above 0 from the game wins; with dents and the game saying 0 or
        nothing (or the menu set not to repair), the 0 is not trusted and the dents are reckoned."""
        def dmg(per_dent=None, **extra):
            return Engineer._damage_state(SimpleNamespace(extra={"game": "lmu", **extra}), per_dent)

        # The real race: 3 dents, the game said 0, and the stop stood about 33 s longer.
        zero = dmg(damage=3, pit_repair_s=0.0, repair_set=True)
        self.assertEqual((zero["repair_s"], zero["repair_from"], zero["per_dent_from"]), (33.0, "estimate", "assumed"))
        learnt = dmg((10.92, "learnt"), damage=3, pit_repair_s=0.0, repair_set=True)
        self.assertEqual((learnt["repair_s"], learnt["repair_from"], learnt["per_dent_from"]), (32.8, "estimate", "learnt"))
        self.assertEqual(dmg(damage=3, repair_set=False)["repair_from"], "estimate")      # "Do Not Repair" with dents
        # The game's figure above 0: from its estimate, else the menu's text "Repair Body (30s)".
        menu = dmg(damage=3, repair_set=True, pit_menu_repair_s=30.0)
        self.assertEqual((menu["repair_s"], menu["repair_from"], menu["game_repair_s"]), (30.0, "game", 30.0))
        est = dmg(damage=3, repair_set=True, pit_menu_estimate={"total": 48.2, "fuel": 18.2, "tires": 0.0, "damage": 30.0})
        self.assertEqual((est["repair_s"], est["repair_from"]), (30.0, "game"))
        # No dents and nothing from the game: no damage.
        self.assertIsNone(dmg(damage=0, pit_repair_s=0.0, repair_set=True))

    def test_damage_goes_into_the_plans_and_the_reason(self):
        s = self.stint(tread=(90.0,) * 4, extra={"damage": 0})
        for _ in range(4):
            s.lap()
        clean = s.line()
        self.assertIsNone(clean["damage"])                  # damage level 0: no damage
        self.assertTrue(all("repair_s" not in st for p in clean["plans"] for st in p["stops"]))
        s.part(0.3)
        s.extra["damage"] = 3
        s.lap(start=0.3, hit=(0.4, 1, 3.0))
        out = s.line()
        self.assertEqual(out["damage"], {"level": 3, "repair_s": 33.0, "repair_from": "estimate",
                                         "repair_set": None, "optional_s": None})
        self.assertEqual(out["incident"]["kind"], "contact")
        firsts = [p["stops"][0] for p in out["plans"] if p["stops"]]
        self.assertTrue(firsts and all(st["repair_s"] == 33 for st in firsts))
        self.assertEqual(self.strat.asked,
                         [("incident 1: contact on lap 5; tread lost FR 3.0; damage 0 -> 3; repair 33 s (estimate)", 1)])

    def test_no_incident_no_damage_keys_are_none(self):
        s = self.stint()
        s.lap()
        s.lap()
        out = s.line()
        self.assertIsNone(out["incident"])
        self.assertIsNone(out["damage"])
        self.assertIsNone(out["tyres"]["rate_since_hit"])
        self.assertEqual(self.strat.asked, [])


class FastWearTests(unittest.TestCase):
    """Wear faster than the rate the tracker has (a lumped tyre, no rate yet, wets on a drying track)
    neither opens a hit nor keeps one open."""

    def test_a_lump_then_faster_wear_on_that_tyre_closes(self):
        c = Car(rates=(1.0,) * 4).step(20)
        c.step(1, lump=(5, 0, 0, 0))
        c.wear = [6.0, 1.0, 1.0, 1.0]         # the lumped tyre wears six times as fast from here
        c.step(SETTLE_S + 6)
        self.assertEqual(len(c.closed), 1)
        lost = c.closed[0]["lost_pct"]
        self.assertGreaterEqual(lost[0], 5.0)
        self.assertLess(lost[0], 6.0)
        self.assertEqual(lost[1:], [0.0] * 3)
        c.step(100)                           # over the line: the next lap is an ordinary one again
        self.assertFalse(c.h.lap_hit)
        self.assertEqual(c.h.count, 1)

    def test_no_rate_and_4_2_a_lap_opens_nothing_and_a_lump_on_it_closes(self):
        c = Car(rates=(None,) * 4, wear=(4.2,) * 4).step(300)
        self.assertEqual(c.closed, [])
        self.assertIsNone(c.h.state())
        c.step(1, lump=(0, 5, 0, 0)).step(SETTLE_S + 6)
        self.assertEqual(len(c.closed), 1)
        self.assertAlmostEqual(c.closed[0]["lost_pct"][1], 5.0, delta=0.4)

    def test_wets_on_a_drying_track_never_open_one(self):
        # A rate of 2 a lap from the wet laps, 16 a lap now: 15 s of it is 2.1% beyond the rate,
        # but it comes evenly, not at once.
        c = Car(rates=(2.0,) * 4, wear=(16.0,) * 4, tread=(95.0,) * 4).step(250)
        self.assertEqual(c.closed, [])
        self.assertIsNone(c.h.state())
        self.assertFalse(c.h.lap_hit)

    def test_a_real_lump_opens_and_closes_with_the_right_loss(self):
        c = Car().step(20).step(1, lump=(5, 0, 0, 0))
        self.assertTrue(c.h.state()["open"])
        c.step(SETTLE_S + 3)
        self.assertEqual(len(c.closed), 1)
        self.assertEqual(c.closed[0]["lost_pct"], [5.0, 0.0, 0.0, 0.0])

    def test_a_hit_still_growing_is_closed_after_max_open_s(self):
        c = Car(rates=(2.0,) * 4, wear=(16.0,) * 4).step(20)
        c.step(1, lump=(6, 0, 0, 0))          # a real lump on wets that wear far faster than their rate
        self.assertTrue(c.h.state()["open"])
        c.step(MAX_OPEN_S - 10)
        self.assertEqual(c.closed, [])        # the loss keeps growing beyond the rate: still open
        c.step(12)
        self.assertEqual(len(c.closed), 1)
        self.assertFalse(c.closed[0]["open"])
        self.assertGreater(c.closed[0]["lost_pct"][0], 6.0)
        c.step(150)
        self.assertEqual(c.h.count, 1)        # and the fast wear opens no other

    def test_a_hit_open_at_the_line_closes_there_and_the_new_lap_counts(self):
        c = Car(rates=(2.0,) * 4, wear=(16.0,) * 4)
        c.t = 270.0
        c.step(5).step(1, lump=(6, 0, 0, 0))   # opens at 276 s; the line is at 300 s
        c.step(23)
        self.assertEqual(c.closed, [])
        self.assertTrue(c.h.lap_hit)
        c.step(1.5)                            # over the line
        self.assertEqual(len(c.closed), 1)
        self.assertFalse(c.h.lap_hit)


class RepairDoneTests(unittest.TestCase):
    """A hit that closed with a repair to make stops being current once the repair is done (iRacing
    gives no damage level, only the repair time left)."""

    def ir_hit(self):
        c = Car(extra={"tread_live": False, "incident_points": 0, "pit_repair_s": 0.0}).step(20)
        c.extra.update(incident_points=4, pit_repair_s=30.0)
        c.step(SETTLE_S + 2, wear=False)
        self.assertEqual(len(c.closed), 1)
        self.assertEqual(c.closed[0]["kind"], "contact")
        self.assertIsNotNone(c.h.state())
        return c

    def test_the_repair_reading_0_ends_it(self):
        c = self.ir_hit()
        c.in_pit = True
        c.extra["pit_repair_s"] = 12.0         # repairing
        c.step(5, wear=False)
        self.assertIsNotNone(c.h.state())
        c.extra["pit_repair_s"] = 0.0
        c.step(1, wear=False)
        self.assertIsNone(c.h.state())

    def test_0_on_track_ends_it_too(self):
        c = self.ir_hit()
        c.extra["pit_repair_s"] = 0.0
        c.step(1, wear=False)
        self.assertIsNone(c.h.state())

    def test_absent_after_an_in_pit_ends_it_but_not_on_track(self):
        c = self.ir_hit()
        del c.extra["pit_repair_s"]            # a frame without it, on track: not repaired
        c.step(5, wear=False)
        self.assertIsNotNone(c.h.state())
        c.in_pit = True
        c.step(1, wear=False)
        self.assertIsNone(c.h.state())

    def test_le_mans_0_counts_only_once_the_menu_is_read_as_repairing(self):
        # Le Mans Ultimate's estimate reads 0 when the menu is set not to repair, and before the menu
        # is read the app cannot tell: the hit stays current until the menu says repair.
        c = Car(extra={"damage": 2, "pit_repair_s": 0.0, "repair_set": None}).step(20)
        c.extra["pit_repair_s"] = 20.0
        c.step(3, lump=(5.0, 0, 0, 0))
        c.step(SETTLE_S + 2)
        self.assertEqual(len(c.closed), 1)
        c.extra["pit_repair_s"] = 0.0
        c.step(2)
        self.assertIsNotNone(c.h.state())        # menu not read yet: not known to be repaired
        c.extra["repair_set"] = False
        c.step(2)
        self.assertIsNotNone(c.h.state())        # set not to repair: still on the car
        c.extra["repair_set"] = True
        c.step(2)
        self.assertIsNone(c.h.state())           # set to repair and nothing left to repair

    def test_absent_at_the_close_keeps_the_figure_seen_before(self):
        c = Car(extra={"tread_live": False, "incident_points": 0}).step(20)
        c.extra.update(incident_points=4, pit_repair_s=30.0)
        c.step(2, wear=False)
        del c.extra["pit_repair_s"]
        c.step(SETTLE_S + 2, wear=False)
        self.assertEqual(len(c.closed), 1)
        c.extra["pit_repair_s"] = 0.0
        c.step(1, wear=False)
        self.assertIsNone(c.h.state())

    def test_no_repair_at_the_close_stays_until_new_tyres(self):
        c = Car(extra={"tread_live": False, "incident_points": 0, "pit_repair_s": 0.0}).step(20)
        c.extra["incident_points"] = 4
        c.step(SETTLE_S + 2, wear=False)
        c.in_pit = True
        c.step(5, wear=False)
        self.assertIsNotNone(c.h.state())


class PointsSpanTests(unittest.TestCase):
    """iRacing: a hit from incident points only when they come together."""

    def ir(self):
        return Car(extra={"tread_live": False, "incident_points": 0}).step(20, wear=False)

    def test_two_off_tracks_apart_are_no_spin(self):
        c = self.ir()
        c.extra["incident_points"] = 1
        c.step(6, wear=False)
        c.extra["incident_points"] = 2
        c.step(20, wear=False)
        self.assertEqual(c.closed, [])
        self.assertIsNone(c.h.state())

    def test_two_points_within_the_span_open_one(self):
        c = self.ir()
        c.extra["incident_points"] = 1
        c.step(1, wear=False)
        c.extra["incident_points"] = 2
        c.step(SETTLE_S + 2, wear=False)
        self.assertEqual(len(c.closed), 1)
        self.assertEqual((c.closed[0]["points"], c.closed[0]["kind"]), (2, "tyres"))

    def test_four_points_apart_are_not_contact(self):
        c = self.ir()
        c.extra["incident_points"] = 2
        c.step(6, wear=False)
        c.extra["incident_points"] = 4
        c.step(SETTLE_S + 2, wear=False)
        self.assertEqual(len(c.closed), 1)
        self.assertEqual((c.closed[0]["points"], c.closed[0]["kind"]), (4, "tyres"))

    def test_four_points_together_are_contact(self):
        c = self.ir()
        c.extra["incident_points"] = 2
        c.step(1, wear=False)
        c.extra["incident_points"] = 4
        c.step(SETTLE_S + 2, wear=False)
        self.assertEqual((c.closed[0]["points"], c.closed[0]["kind"]), (4, "contact"))

    def test_one_point_with_the_car_stopped_is_a_spin(self):
        c = self.ir()
        c.extra["incident_points"] = 1
        c.step(2, wear=False)
        self.assertIsNone(c.h.state())
        c.speed = 5.0
        c.step(1, wear=False)
        self.assertIsNotNone(c.h.state())
        c.speed = 150.0
        c.step(SETTLE_S + 2, wear=False)
        self.assertEqual((c.closed[0]["points"], c.closed[0]["kind"]), (1, "spin"))


class FreshRateTests(unittest.TestCase):
    """The rate a new set is planned at after a hit (Engineer._fresh_rate)."""

    def setUp(self):
        self.eng = Engineer(log_dir=None)
        t = self.eng.tyres
        tread = [90.0] * 4
        for lap in range(3):
            tread = lap_of(t, lap, (1.0, 1.0, 0.8, 0.8), tread)
        t.update(3, 0.0, tread, False, condition="dry-dry")
        self.tread = tread

    def after_hit_lap(self):
        t = self.eng.tyres
        t.mark_hit()
        self.tread = lap_of(t, 3, (1.6, 1.0, 0.8, 0.8), self.tread)
        t.update(4, 0.0, self.tread, False, condition="dry-dry")
        self.assertEqual(r2(t.per_lap)[0], 1.6)

    def test_no_hit_no_fresh_rate(self):
        self.assertIsNone(self.eng._fresh_rate())

    def test_no_tread_lost_no_fresh_rate(self):
        self.eng.hits.incident, self.eng.hits.current = {"n": 1, "open": False}, True   # a bump: current, no mark
        self.eng._damage = {"level": 2, "repair_s": 10.0, "repair_from": "estimate", "repair_set": None,
                            "optional_s": None}
        self.assertIsNone(self.eng._fresh_rate())

    def test_undamaged_a_new_set_wears_as_before_the_hit(self):
        self.after_hit_lap()
        self.assertAlmostEqual(self.eng._fresh_rate(), 1.0, places=6)
        self.eng._damage = {"level": 3, "repair_s": 0.0, "repair_from": "game", "repair_set": None,
                            "optional_s": None}                         # the game: nothing to repair
        self.assertAlmostEqual(self.eng._fresh_rate(), 1.0, places=6)

    def test_still_damaged_a_new_set_wears_at_the_raised_rate(self):
        self.after_hit_lap()
        self.eng._damage = {"level": 3, "repair_s": 15.0, "repair_from": "estimate", "repair_set": None,
                            "optional_s": None}                         # the stop repairs it: as before the hit
        self.assertAlmostEqual(self.eng._fresh_rate(), 1.0, places=6)
        self.eng._damage = {"level": 3, "repair_s": 0.0, "repair_from": None, "repair_set": False,
                            "optional_s": None}                         # set not to repair: it stays damaged
        self.assertAlmostEqual(self.eng._fresh_rate(), 1.6, places=6)

    def test_the_plans_fit_a_new_set_at_that_rate(self):
        race = dict(current_lap=1, lap_frac=0.0, laps_to_finish=60, fuel_l=60.0, fuel_per_lap=3.0,
                    capacity_l=100.0, tyre_tread=60.0, tyre_rate=1.5)    # the lumped wheel wears 1.5 now
        base, fresh = build_plans(**race), build_plans(**race, tyre_fresh_rate=1.0)
        self.assertGreater(plan(fresh, "now")["end_tread_pct"], plan(base, "now")["end_tread_pct"])


class RecheckTests(unittest.TestCase):
    """Which hits ask Claude to re-check the plans (Engineer._hit_closed)."""

    def setUp(self):
        self.strat = FakeStrategist()
        self.eng = Engineer(strategist=self.strat, log_dir=None)
        self.eng._shown_plans = [{"key": "long", "stops": []}, {"key": "now", "stops": []}]
        self.snap = SimpleNamespace(finished=False, extra={})

    def close(self, **rec):
        base = {"n": 1, "kind": "tyres", "lap": 5, "lost_pct": None, "damage_before": None, "damage_after": None,
                "points": None}
        base.update(rec)
        self.eng._hit_closed(self.snap, base)
        return [n for _, n in self.strat.asked]

    def test_points_only_is_not_rechecked(self):
        self.assertEqual(self.close(points=2), [])
        self.assertEqual(self.close(lost_pct=[1.5, 0.0, 0.0, 0.0]), [])     # a flat spot, below the mark
        self.assertFalse(self.eng.tyres.hit_marked)

    def test_what_changes_the_plans_is(self):
        self.assertEqual(self.close(n=1, lost_pct=[2.5, 0.0, 0.0, 0.0]), [1])
        self.assertTrue(self.eng.tyres.hit_marked)
        self.assertEqual(self.close(n=2, damage_before=0, damage_after=2), [1, 2])
        self.assertEqual(self.close(n=3, kind="spin"), [1, 2, 3])
        self.assertEqual(self.close(n=4, kind="contact", points=4), [1, 2, 3, 4])
        self.eng._damage = {"level": None, "repair_s": 12.0, "repair_from": "game", "repair_set": None,
                            "optional_s": None}
        self.assertEqual(self.close(n=5, points=2), [1, 2, 3, 4, 5])

    def test_not_with_fewer_than_two_plans_or_after_the_finish(self):
        self.eng._shown_plans = [{"key": "long", "stops": []}]
        self.assertEqual(self.close(kind="spin"), [])
        self.eng._shown_plans = [{"key": "long", "stops": []}, {"key": "now", "stops": []}]
        self.snap.finished = True
        self.assertEqual(self.close(kind="spin"), [])

    def test_the_lap_log_field_has_the_damage_before(self):
        self.close(n=1, kind="contact", damage_before=1, damage_after=4)
        self.assertEqual(self.eng._hit_log[5], {"n": 1, "kind": "contact", "lost_pct": None, "damage_before": 1,
                                                "damage_after": 4})


class DropPendingTests(unittest.TestCase):
    def test_the_end_of_the_session_drops_a_waiting_recheck_once(self):
        class Strat(FakeStrategist):
            dropped = 0

            def drop_pending(self):
                self.dropped += 1

        strat = Strat()
        s = te.Stint(Engineer(strategist=strat, log_dir=None))
        s.lap()
        s.lap()
        self.assertEqual(strat.dropped, 0)
        s.finished = True
        s.line()
        s.line()
        s.line()
        self.assertEqual(strat.dropped, 1)

    def test_a_strategist_without_it_is_fine(self):
        class Bare:
            enabled = available = False
            status = "off"

            def maybe_ask(self, *a):
                pass

            def current(self, plans):
                return {}

        s = te.Stint(Engineer(strategist=Bare(), log_dir=None))
        s.lap()
        s.finished = True
        s.line()


class ContactLogTests(unittest.TestCase):
    def test_a_contact_lap_logs_the_damage_before_and_after(self):
        strat = FakeStrategist()
        s = te.Stint(Engineer(strategist=strat, log_dir=None), tread=(90.0,) * 4, extra={"damage": 0})
        for _ in range(4):
            s.lap()
        s.part(0.3)
        s.extra["damage"] = 3
        s.lap(start=0.3, hit=(0.4, 1, 3.0))
        s.line()
        field = s.eng.lap_log[-1]["incident"]
        self.assertEqual((field["damage_before"], field["damage_after"]), (0, 3))


if __name__ == "__main__":
    unittest.main()
