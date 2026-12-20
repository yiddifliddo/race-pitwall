"""Every car's pit stops (stopwatch.py): the evidence, the verdicts, the stops file and the resume.

Made-up data only: no real race, no real names."""
import dataclasses
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer import stopwatch as sw
from race_engineer import undercut as uc
from race_engineer.model import CarSnap

# A GT3-like class: the hose 8 s, a whole tank about 45 s, four tyres 18 s, a swap 20 s alongside.
MODEL = sw.PitModel(base_s=8.0, fuel_tank_s=45.0, tyres4_s=18.0, swap_s=20.0, swap_alongside=True,
                    burn_frac=0.045, source="game")
IRACING = sw.PitModel(base_s=8.0, fuel_tank_s=45.0, tyres4_s=18.0, burn_frac=0.045, concurrent=True)


def rec(stand, fill=None, est=None, wear=None, compound=None, dents=None, **more):
    """A stop record as FieldStops makes it: `fill` seen (before 0.1), `est` estimated, `wear`
    (before, after), `compound` (before, after), `dents` (before, after)."""
    r = {"stand_s": stand, "fuel_before": None, "fuel_after": None, "fill_est": est,
         "wear_before": None, "wear_after": None, "compound_before": None, "compound_after": None,
         "compound_seen": False, "dents_before": None, "dents_after": None, "damage": {}}
    if fill is not None:
        r["fuel_before"], r["fuel_after"] = 0.1, round(0.1 + fill, 4)
    if wear:
        r["wear_before"], r["wear_after"] = wear
    if compound:
        r["compound_before"], r["compound_after"] = compound
        r["compound_seen"] = True
    if dents:
        r["dents_before"], r["dents_after"] = dents
    r.update(more)
    return r


class JudgeTests(unittest.TestCase):
    def test_barcelona_fuel_and_repair_is_not_new_tyres(self):
        # Stood 51 s for a fill and a repair after contact (3 dents), no tyres. The old rule (a stand
        # over 0.9 of a tyre change: new tyres) said new tyres. The repair takes the time over first.
        r = rec(51.0, fill=0.55, dents=(3, 0), damage={"contacts": 2, "max_force": 3.1, "lines": [], "dent_rise": 3})
        v = sw.judge(r, MODEL, final=True)
        self.assertNotIn(v["tyres"], (2, 3, 4), v)
        self.assertIsNone(v["tyres"])                                   # not known: the repair took the time
        self.assertEqual(v["repair"]["how"], "seen")                     # the dents went from 3 to 0
        self.assertEqual((v["fuel"], v["fuel_how"]), (0.55, "seen"))
        self.assertFalse(sw.changed_tyres(v))
        self.assertTrue(any("repair" in w for w in v["why"]), v["why"])
        # With the wear seen and not rising: tyres kept, seen.
        r = rec(51.0, fill=0.55, dents=(3, 0), wear=([0.62, 0.64, 0.7, 0.71], [0.618, 0.638, 0.699, 0.708]),
                damage={"dent_rise": 3})
        v = sw.judge(r, MODEL, final=True)
        self.assertEqual((v["tyres"], v["tyres_how"], v["repair"]["how"]), (0, "seen", "seen"))
        # A damage line and no dents seen (the slot empty): still no tyres said.
        r = rec(51.0, fill=0.55, damage={"contacts": 1, "max_force": 2.0, "lines": ["suspension"], "dent_rise": None})
        v = sw.judge(r, MODEL, final=True)
        self.assertIsNone(v["tyres"])
        self.assertEqual(v["repair"]["how"], "strong")
        self.assertEqual(sw.tyre_words(v), "TYRES?")

    def test_contact_alone_is_no_repair(self):
        # Owner's rule: REPAIR? only with a damage line or a dent rise. Contact alone: the time over is
        # read as tyres, a guess only (never enough for the cover).
        r = rec(51.0, fill=0.55, damage={"contacts": 3, "max_force": 4.0, "lines": [], "dent_rise": None})
        v = sw.judge(r, MODEL, final=True)
        self.assertIsNone(v["repair"])
        self.assertEqual((v["tyres"], v["tyres_how"]), (4, "guess"))
        self.assertFalse(sw.changed_tyres(v))
        self.assertIn("could be a repair", v["why"][-1])

    def test_damage_not_shown_caps_four_tyres_at_a_guess(self):
        # 51 s for 46% (28.7 s expected): 22 s over. The dents are not shown for this car and it had
        # contact, so the time over could be a repair: four tyres, but a guess. Dents shown and not
        # risen: the damage would show, so the call stands strong. No contact at all: strong.
        dmg = {"contacts": 1, "max_force": 0.0, "lines": [], "dent_rise": None}
        v = sw.judge(rec(51.0, fill=0.46, damage=dmg), MODEL, final=True)
        self.assertEqual((v["tyres"], v["tyres_how"], v["repair"]), (4, "guess", None))
        v = sw.judge(rec(51.0, fill=0.46, dents=(0, 0), damage=dict(dmg, dent_rise=0)), MODEL, final=True)
        self.assertEqual((v["tyres"], v["tyres_how"]), (4, "strong"))
        v = sw.judge(rec(51.0, fill=0.46, damage={"contacts": 0, "max_force": 0.0, "lines": []}), MODEL, final=True)
        self.assertEqual((v["tyres"], v["tyres_how"]), (4, "strong"))

    def test_splash_and_four_tyres(self):
        v = sw.judge(rec(31.0, fill=0.1), MODEL, final=True)          # 8 + 4.5 = 12.5 expected
        self.assertEqual((v["tyres"], v["tyres_how"]), (4, "strong"))
        self.assertAlmostEqual(v["leftover_s"], 18.5)
        self.assertTrue(sw.changed_tyres(v))
        # Seen: the wear rose on all four.
        v = sw.judge(rec(31.0, fill=0.1, wear=([0.6, 0.6, 0.7, 0.7], [1.0, 1.0, 1.0, 1.0])), MODEL)
        self.assertEqual((v["tyres"], v["tyres_how"], v["status"]), (4, "seen", "provisional"))

    def test_full_fill_no_tyres(self):
        # A full fill stands longer than a splash with tyres: 52 s, against 8 + 0.95 x 45 = 50.75.
        v = sw.judge(rec(52.0, fill=0.95), MODEL, final=True)
        self.assertEqual((v["tyres"], v["tyres_how"]), (0, "strong"))
        self.assertEqual(sw.tyre_words(v), "KEPT")
        self.assertFalse(sw.changed_tyres(v))
        # Two tyres: a quarter to 0.6 of a change over, a guess ("tyres?" until a two-tyre time is learnt).
        v = sw.judge(rec(58.0, fill=0.95), MODEL, final=True)
        self.assertEqual((v["tyres"], v["tyres_how"]), (2, "guess"))
        self.assertIn("(tyres?)", v["why"][-1])

    def test_swap_under_fuel(self):
        r = rec(45.0, fill=0.8, driver_change=True)                     # 8 + 36 = 44; the swap hidden under it
        v = sw.judge(r, MODEL, final=True)
        self.assertEqual((v["swap"], v["tyres"]), ("seen", 0))
        on_top = sw.PitModel(base_s=8.0, fuel_tank_s=45.0, tyres4_s=18.0, swap_s=20.0, swap_alongside=False)
        v = sw.judge(rec(65.0, fill=0.8, driver_change=True), on_top, final=True)
        self.assertEqual((v["tyres"], v["expected_s"]), (0, 64.0))
        v = sw.judge(rec(65.0, fill=0.8, driver_change=False), on_top, final=True)
        self.assertEqual(v["tyres"], 4)                                  # no swap: the time over is tyres

    def test_drive_through_garage_and_untimed(self):
        self.assertEqual(sw.judge(rec(0.4), MODEL)["kind"], "drive-through")
        g = sw.judge(rec(400.0, fill=0.5, garage=True), MODEL)
        self.assertEqual((g["kind"], g["tyres"]), ("garage", None))
        self.assertIsNone(sw.judge(rec(None), MODEL)["tyres"])
        self.assertIsNone(sw.judge(rec(30.0, partial=True), MODEL)["tyres"])

    def test_no_model_no_guess(self):
        v = sw.judge(rec(31.0, fill=0.1), None, final=True)
        self.assertIsNone(v["tyres"])
        self.assertIn("no pit-time figures", v["why"][-1])

    def test_hidden_fuel_is_estimated(self):
        v = sw.judge(rec(30.0, est=0.9), MODEL, final=True)              # 8 + 40.5 = 48.5 expected
        self.assertEqual((v["fuel_how"], v["tyres"], v["tyres_how"]), ("estimated", 0, "guess"))
        # Even a full tank (53 s) leaves 17 s: four tyres, a strong guess.
        v = sw.judge(rec(71.0, est=0.9), MODEL, final=True)
        self.assertEqual((v["tyres"], v["tyres_how"]), (4, "strong"))
        # Even no fuel at all leaves no time for tyres: kept, strong.
        v = sw.judge(rec(4.0, est=0.9), MODEL, final=True)
        self.assertEqual((v["tyres"], v["tyres_how"]), (0, "strong"))
        # No estimate either: not known.
        self.assertIsNone(sw.judge(rec(40.0), MODEL)["tyres"])

    def test_a_stop_go_is_not_service(self):
        v = sw.judge(rec(10.4, penalty={"kind": "stop-go", "s": 10.0}), MODEL, final=True)
        self.assertEqual((v["kind"], v["tyres"], v["tyres_how"]), ("penalty", 0, "strong"))
        self.assertEqual(v["penalty"]["kind"], "stop-go")
        # A long stand with a penalty served is still a service.
        v = sw.judge(rec(40.0, fill=0.5, penalty={"kind": "stop-go", "s": 10.0}), MODEL, final=True)
        self.assertEqual(v["kind"], "service")
        self.assertEqual(v["expected_s"], 8 + 22.5 + 10.0)

    def test_iracing_guesses_only_and_long_fills_hide_the_tyres(self):
        v = sw.judge(rec(48.0, est=0.9), IRACING, final=True)
        self.assertIsNone(v["tyres"])
        self.assertIn("hidden inside the fuel time", v["why"][-1])
        v = sw.judge(rec(26.0, est=0.05), IRACING, final=True)            # a splash: tyres would show
        self.assertEqual((v["tyres"], v["tyres_how"]), (4, "guess"))

    def test_wear_and_compound_seen(self):
        # A rise of 0.025 (0.97 -> 0.995) on a short stint is a change; 0.003 is not.
        n, side, _ = sw.tyres_seen(rec(30.0, wear=([0.97, 0.97, 0.98, 0.98], [0.995, 0.995, 0.977, 0.977])))
        self.assertEqual((n, side), (2, "front"))
        n, _, _ = sw.tyres_seen(rec(30.0, wear=([0.97] * 4, [0.973] * 4)))
        self.assertEqual(n, 0)
        # A change of compound with a small rise: changed.
        n, _, why = sw.tyres_seen(rec(30.0, wear=([0.99] * 4, [0.992] * 4), compound=("Medium", "Wet")))
        self.assertEqual(n, 4)
        self.assertIn("compound", why)
        # The rear only, by the compound (front and rear differ after).
        self.assertEqual(sw.tyres_seen(rec(30.0, compound=("Medium", "Medium / Wet")))[:2], (2, "rear"))
        # Wear all zero: not known.
        self.assertEqual(sw.tyres_seen(rec(30.0, wear=None)), (None, None, None))


def gt3(cid=12, laps=0, frac=0.5, in_pit=False, speed=200.0, fuel=0.5, wear=None, dents=0, pens=0,
        driver="Driver 01", compound="Medium", state=0, garage=False):
    detail = {"fuel": fuel, "wear": wear if wear is not None else [0.8, 0.8, 0.85, 0.85], "dents": dents, "slot": True,
              "penalties": pens, "driver_key": sw.driver_key(driver), "pit_state": state, "garage": garage,
              "control": "ai"}
    return CarSnap(id=cid, number=str(cid), driver=driver, cls="LMGT3", place=1, laps=laps, lap_frac=frac,
                   x=0.0, y=0.0, speed_kph=speed, in_pit=in_pit, compound=compound, compound_from="game",
                   pit_detail=detail)


def other(cid=3, laps=0, fuel=0.6):
    return CarSnap(id=cid, number=str(cid), driver="Driver 02", cls="LMGT3", place=2, laps=laps, lap_frac=0.4,
                   x=0.0, y=0.0, speed_kph=200.0, in_pit=False, pit_detail={"fuel": fuel, "slot": True})


class Race:
    """Stints and FieldStops driven together, as Engineer.update drives them."""

    def __init__(self, wall=None):
        self.stints, self.field = uc.Stints(), sw.FieldStops(game="lmu", wall=wall or time.time)
        self.t = 0.0

    def step(self, cars, dt=1.0, fcy=False, model=MODEL):
        self.t += dt
        self.field.observe(self.t, cars, own_id=99, step_s=0.2)
        self.stints.update(cars, fcy, 25.0, now_s=self.t, own_id=99)
        for car, visit in self.stints.take_visits():
            self.field.add_visit(car, visit, model)
        for r in self.field.take_finals():
            v = r["verdict"]
            if r.get("counted") and not r.get("drive_through"):
                self.stints.apply_tyres(r["car"], r["lap"], v["tyres"], v["side"])

    def run(self, seq, **kw):
        for cars in seq:
            self.step(cars, **kw)


def lap_to_stop(fuel_in=0.1, stand=30, fuel_out=0.95, wear_out=None, compound_out="Medium", dents=(0, 0),
                pens=(0, 0), drivers=("Driver 01", "Driver 01"), garage=False, other_fuel=(0.6, 0.55), hidden=False,
                wear_in=None):
    """Car 12 from the start, a stop at the end of lap 10: 10 s down the lane, `stand` s in the box
    (new readings from the box on), 10 s out, then on track. Car 3 runs alongside, its fuel moving
    (so the fuel is believed)."""
    of = other_fuel[1]
    seq = [[gt3(wear=wear_in, laps=0, fuel=fuel_in if hidden else 0.9), other(fuel=other_fuel[0])]]
    seq += [[gt3(wear=wear_in, laps=lap, fuel=fuel_in if hidden else 0.9 - 0.08 * lap, dents=dents[0], pens=pens[0], driver=drivers[0]),
             other(laps=lap, fuel=other_fuel[1])] for lap in range(1, 10)]
    seq += [[gt3(wear=wear_in, laps=9, frac=0.97, fuel=fuel_in, dents=dents[0], pens=pens[0], driver=drivers[0]), other(laps=9, fuel=of)]]
    seq += [[gt3(wear=wear_in, laps=9, frac=0.98, in_pit=True, speed=60.0, fuel=fuel_in, dents=dents[0], pens=pens[0],
                 driver=drivers[0], garage=garage), other(laps=9, fuel=of)] for _ in range(9)]
    seq += [[gt3(wear=wear_in, laps=10, frac=0.0, in_pit=True, speed=0.0, fuel=fuel_in, dents=dents[0], pens=pens[0],
                 driver=drivers[0], garage=garage, state=3), other(laps=10, fuel=of)]]
    after = dict(fuel=fuel_out, wear=wear_out, compound=compound_out, dents=dents[1], pens=pens[1], driver=drivers[1])
    seq += [[gt3(laps=10, frac=0.0, in_pit=True, speed=0.0, garage=garage, state=3, **after), other(laps=10, fuel=of)]
            for _ in range(stand)]
    seq += [[gt3(laps=10, frac=0.01, in_pit=True, speed=60.0, **after), other(laps=10, fuel=of)] for _ in range(10)]
    seq += [[gt3(laps=10, frac=0.05 + 0.01 * i, **after), other(laps=10, fuel=of)] for i in range(6)]
    return seq


class FieldStopsTests(unittest.TestCase):
    def test_a_stop_recorded_with_its_evidence(self):
        race = Race()
        race.run(lap_to_stop(wear_out=[1.0, 1.0, 1.0, 1.0]))
        r = race.field.last_stop(12)
        self.assertEqual((r["n"], r["lap"], r["counted"], r["drive_through"], r["garage"]), (1, 10, True, False, False))
        self.assertEqual(r["stand_from"], "pit state")                  # the span of pit state 3, plus a step
        self.assertAlmostEqual(r["stand_s"], 30.2)
        self.assertEqual((r["fuel_before"], r["fuel_after"]), (0.1, 0.95))
        self.assertEqual(r["verdict"]["status"], "final")
        self.assertEqual((r["verdict"]["tyres"], r["verdict"]["tyres_how"]), (4, "seen"))
        st = race.stints.cars[12]
        self.assertEqual((st.stops, st.start, st.kept, st.age_known), ([10], 10, [False], True))

    def test_the_final_verdict_updates_the_tyre_age(self):
        # At the exit the wear has not moved yet (provisional: kept, by the stand); three seconds later
        # it has (final: four new): the tyre age starts again only then.
        race = Race()
        seq = lap_to_stop(stand=15, fuel_out=0.4)
        exit_at = next(i for i in range(len(seq)) if i > 20 and not seq[i][0].in_pit)
        race.run(seq[:exit_at + 1])
        r = race.field.last_stop(12)
        self.assertEqual((r["verdict"]["status"], r["verdict"]["tyres"]), ("provisional", 0))
        self.assertEqual(race.stints.cars[12].kept, [None])             # not handed over yet
        new = [[gt3(laps=10, frac=0.06 + 0.01 * i, fuel=0.4, wear=[1.0] * 4), other(laps=10)] for i in range(5)]
        race.run(new)
        self.assertEqual((r["verdict"]["status"], r["verdict"]["tyres"], r["verdict"]["tyres_how"]), ("final", 4, "seen"))
        self.assertEqual((race.stints.cars[12].kept, race.stints.cars[12].start), ([False], 10))

    def test_drive_through(self):
        race = Race()
        seq = [[gt3(laps=lap), other(laps=lap, fuel=0.6 - 0.02 * lap)] for lap in range(0, 6)]
        seq += [[gt3(laps=5, frac=0.98, in_pit=True, speed=80.0), other(laps=5)] for _ in range(20)]
        seq += [[gt3(laps=6, frac=0.05), other(laps=6)] for _ in range(5)]
        race.run(seq)
        r = race.field.last_stop(12)
        self.assertEqual((r["drive_through"], r["verdict"]["kind"], r["n"]), (True, "drive-through", 0))
        self.assertEqual(race.stints.cars[12].stops, [])                # its stint goes on

    def test_garage_visit(self):
        race = Race()
        race.run(lap_to_stop(stand=40, garage=True))
        r = race.field.last_stop(12)
        self.assertEqual((r["garage"], r["verdict"]["kind"], r["verdict"]["tyres"]), (True, "garage", None))
        st = race.stints.cars[12]
        self.assertEqual((st.start, st.age_known), (10, False))         # tyre age 0, "age?"

    def test_fcy_stop(self):
        # A yellow that comes out while the car is in the lane: the visit is marked (its lane time is
        # not a clean one), but it boxed on its plan under green: its stint still says when the class stops.
        race = Race()
        seq = lap_to_stop()
        race.run(seq[:15])
        race.run(seq[15:17], fcy=True)                                   # a full-course yellow in the visit
        race.run(seq[17:])
        r = race.field.last_stop(12)
        self.assertTrue(r["fcy"])
        self.assertIn(("LMGT3", "first", 10), race.stints.take_events())
        # Boxed under the yellow (at its entry): marked, and not when the class stops.
        race = Race()
        race.run(seq[:10])
        race.run(seq[10:13], fcy=True)
        race.run(seq[13:])
        self.assertTrue(race.field.last_stop(12)["fcy"])
        self.assertNotIn(("LMGT3", "first", 10), race.stints.take_events())

    def test_hidden_fuel(self):
        # Every car's fuel the same figure all race (a server that hides it): the fuel is not believed,
        # the fill is estimated from the laps since the last fill (10 laps x 0.045 of a tank).
        race = Race()
        seq = lap_to_stop(fuel_in=0.0, fuel_out=0.0, stand=52, other_fuel=(0.0, 0.0), hidden=True,
                          wear_in=[0.0] * 4, wear_out=[0.0] * 4)                # the wear hidden too
        for cars in seq:
            race.step(cars, dt=20.0 if race.t < 300 else 1.0)            # long enough to call it hidden
        self.assertIs(race.field.fuel_visible, False)
        r = race.field.last_stop(12)
        self.assertEqual((r["fuel_before"], r["fill_est"]), (None, 0.45))
        v = r["verdict"]
        # 52 s against 8 + 0.45 x 45 = 28: 24 s over, four tyres; a guess (a full tank, 53 s, would explain it).
        self.assertEqual((v["fuel_how"], v["tyres"], v["tyres_how"]), ("estimated", 4, "guess"))
        self.assertFalse(race.field.reacted(12, 10))
        # Wear seen without a rise overrides it: kept.
        race2 = Race()
        for cars in lap_to_stop(fuel_in=0.0, fuel_out=0.0, stand=52, wear_out=[0.8, 0.8, 0.85, 0.85],
                                other_fuel=(0.0, 0.0), hidden=True):
            race2.step(cars, dt=20.0 if race2.t < 300 else 1.0)
        self.assertEqual(race2.field.last_stop(12)["verdict"]["tyres"], 0)

    def test_driver_change_and_penalty(self):
        race = Race()
        seq = lap_to_stop(stand=60, fuel_out=0.95, pens=(1, 0), drivers=("Driver 01", "Driver 02"))
        race.run(seq[:2])
        race.field.stream([{"kind": "penalty", "car": 12, "penalty": "stop-go", "s": 10.0, "et": 5.0}])
        race.run(seq[2:])
        r = race.field.last_stop(12)
        self.assertIs(r["driver_change"], True)
        self.assertEqual(r["penalty"], {"kind": "stop-go", "s": 10.0})
        self.assertEqual(r["verdict"]["swap"], "seen")

    def test_stream_lines_deduped_and_damage(self):
        race = Race()
        race.run(lap_to_stop()[:3])
        line = {"kind": "contact", "car": 12, "other": 3, "force": 2.5, "et": 100.0}
        race.field.stream([line, dict(line)])
        race.field.stream([dict(line), {"kind": "damage", "car": 12, "part": "suspension", "et": 100.0}])
        b = race.field.cars[12]
        self.assertEqual((b.contacts, b.max_force, b.lines), (1, 2.5, {"suspension"}))
        self.assertEqual(race.field.cars[3].contacts, 1)
        self.assertEqual(race.field.seen["lines"], {"contact", "damage"})

    def test_the_cover_rule(self):
        # In its box: a fuel-only stand never counts, however long; past the full fill plus 0.6 of a
        # tyre change it does. Out again: the verdict decides.
        race = Race()
        seq = lap_to_stop()
        race.run(seq[:16])                                               # in the pit lane, before the box
        fill = race.field.likely_fill(12, 10, MODEL)
        self.assertAlmostEqual(fill, 0.9)                                # a full tank from 0.1
        fuel_only = MODEL.stand(fill)                                    # 48.5 s
        self.assertFalse(race.field.boxed_for_tyres(12, fuel_only, MODEL))
        self.assertFalse(race.field.boxed_for_tyres(12, fuel_only + 10.0, MODEL))
        self.assertTrue(race.field.boxed_for_tyres(12, fuel_only + 11.0, MODEL))
        race.run(seq[16:])
        self.assertFalse(race.field.reacted(12, 10))                     # 30 s for 85%: kept
        race2 = Race()
        race2.run(lap_to_stop(wear_out=[1.0] * 4))
        self.assertTrue(race2.field.reacted(12, 10))

    def test_a_drive_through_keeps_the_damage_for_the_repair_stop(self):
        # Contact and a suspension line, then a drive-through penalty, then a long stop for fuel and a
        # repair a few laps later (dents not shown). The drive-through repairs nothing, so the stop is
        # still judged with the damage: tyres not known (the Barcelona stop), not four new.
        race = Race()
        gt3 = lambda **k: globals()["gt3"](wear=[0.0] * 4, **k)        # no wear shown
        seq = [[gt3(laps=lap, fuel=0.9 - 0.05 * lap, dents=None), other(laps=lap, fuel=0.6 - 0.01 * lap)]
               for lap in range(0, 6)]
        race.run(seq[:4])
        race.field.stream([{"kind": "contact", "car": 12, "other": 3, "force": 3.0, "et": 40.0},
                           {"kind": "damage", "car": 12, "part": "suspension", "et": 40.0}])
        race.run(seq[4:])
        race.run([[gt3(laps=5, frac=0.98, in_pit=True, speed=80.0, fuel=0.65, dents=None), other(laps=5)]
                  for _ in range(10)])                                    # the drive-through
        race.run([[gt3(laps=lap, frac=0.5, fuel=0.9 - 0.05 * lap, dents=None), other(laps=lap)] for lap in (6, 7, 8)])
        self.assertEqual(race.field.last_stop(12)["verdict"]["kind"], "drive-through")
        self.assertEqual(race.field.cars[12].lines, {"suspension"})      # still there
        race.run([[gt3(laps=8, frac=0.98, in_pit=True, speed=60.0, fuel=0.45, dents=None), other(laps=8)]
                  for _ in range(5)])
        race.run([[gt3(laps=9, frac=0.0, in_pit=True, speed=0.0, fuel=1.0, dents=None), other(laps=9)]
                  for _ in range(64)])
        race.run([[gt3(laps=9, frac=0.05, fuel=1.0, dents=None), other(laps=9)] for _ in range(6)])
        r = race.field.last_stop(12)
        self.assertEqual((r["lap"], r["verdict"]["status"], r["verdict"]["kind"]), (9, "final", "service"))
        self.assertEqual(r["damage"]["lines"], ["suspension"])
        self.assertIsNone(r["verdict"]["tyres"])
        self.assertFalse(race.field.reacted(12, 9))
        self.assertFalse(race.stints.cars[12].age_known)
        # The repair stop cleared it.
        self.assertEqual((race.field.cars[12].lines, race.field.cars[12].contacts), (set(), 0))

    def test_one_drive_through_rule(self):
        # The pit state seen "stopped" for one update while the car stood 20 s by its speed: a stop
        # timed by its speed, not a drive-through; Stints and FieldStops agree.
        race = Race()
        seq = lap_to_stop(stand=20, wear_out=[1.0] * 4)
        first = True
        for cars in seq:
            d = cars[0].pit_detail
            if d.get("pit_state") == 3:
                d["pit_state"] = 3 if first else 0
                first = False
        race.run(seq)
        r = race.field.last_stop(12)
        self.assertEqual((r["drive_through"], r["stand_from"], r["n"]), (False, "updates", 1))
        self.assertAlmostEqual(r["stand_s"], 20.2)
        self.assertEqual((race.stints.cars[12].stops, race.stints.cars[12].kept), ([10], [False]))
        # Stints' call stands: a visit it calls a drive-through is one here too, whatever the step.
        f = sw.FieldStops(game="lmu")
        car = gt3(laps=5)
        f.observe(1.0, [car])
        got = f.add_visit(car, {"lap": 6, "counted": True, "partial": False, "stood_s": 0.9, "box_s": 10.0,
                                "box_out_s": 10.9, "in_s": 0.0, "out_s": 20.0, "step_s": 1.0,
                                "drive_through": True}, MODEL)
        self.assertEqual((got["drive_through"], got["verdict"]["kind"], f.cars[12].n), (True, "drive-through", 0))

    def test_a_visit_first_seen_half_way_is_not_a_stop(self):
        # A car first seen in its garage (leaving it at the start of an online race): not a stop, not
        # its last stop, not in the file; the lane's loss goes to that visit, not to an earlier stop.
        with tempfile.TemporaryDirectory() as d:
            race = Race()
            race.field.start({"game": "lmu", "track": "T"}, path_fn=lambda: Path(d) / "20261218-120000-stops.jsonl")
            race.run([[gt3(laps=0, in_pit=True, speed=0.0, garage=True), other()] for _ in range(5)])
            race.run([[gt3(laps=0, frac=0.1), other()] for _ in range(5)])
            self.assertIsNone(race.field.last_stop(12))
            self.assertEqual(race.field.stops, [])
            self.assertIsNone(race.field.state(lap_to_stop()[0])["cars"]["12"]["last"])
            got = race.field.set_lane(12, 25.0)
            self.assertTrue(got["partial"])
            self.assertEqual(got["verdict"]["kind"], "partial")
            self.assertFalse(list(Path(d).iterdir()))                    # nothing written

    def half_seen(self, stand=30, **after):
        """Car 12 from the start; after lap 5 it is on the track in one update (at 0 mph: the game a
        moment behind) and standing in its box in the next, `stand` s; then out and on."""
        seq = [[gt3(laps=lap), other(laps=lap, fuel=0.6 - 0.02 * lap)] for lap in range(0, 6)]
        seq += [[gt3(laps=5, frac=0.02, speed=0.0), other(laps=5)]]
        seq += [[gt3(laps=5, frac=0.02, in_pit=True, speed=0.0, state=3), other(laps=5)] for _ in range(stand)]
        seq += [[gt3(laps=5, frac=0.03, in_pit=True, speed=60.0, **after), other(laps=5)] for _ in range(12)]
        seq += [[gt3(laps=5, frac=0.06 + 0.01 * i, **after), other(laps=5)] for i in range(6)]
        return seq

    def test_a_car_first_seen_standing_in_its_box_is_not_a_timed_stop(self):
        # Barcelona, 18 December 2026: a saved race resumed with the car in its box. The first update
        # said "not in the pits", the second "in the pits" at 0 mph, and it was written down as a stop
        # (in_s the same as box_s, a 13 s pit lane). It did not drive in then: not timed from its entry,
        # so not a stop to learn from, not in the list and not in the file. Its stint ends all the same.
        with tempfile.TemporaryDirectory() as d:
            race = Race()
            race.field.start({"game": "lmu", "track": "T"}, path_fn=lambda: Path(d) / "20261218-120000-stops.jsonl")
            race.run(self.half_seen(fuel=0.95, wear=[1.0] * 4))
            self.assertIsNone(race.field.last_stop(12))
            self.assertEqual((race.field.stops, race.field.cars[12].n), ([], 0))
            self.assertFalse(list(Path(d).iterdir()))                    # nothing written
            v = race.field.cars[12].last_visit
            self.assertEqual((v["partial"], v["counted"], v["lap"], v["drive_through"], v["second_visit"]),
                             (True, True, 5, False, False))
            self.assertEqual((v["stand_s"], v["stand_from"], v["lane_s"]), (None, None, None))
            self.assertEqual((v["verdict"]["kind"], v["verdict"]["status"], v["verdict"]["tyres"]), ("partial", "final", None))
            self.assertIn("first seen standing in its box", v["verdict"]["why"][0])
            self.assertIsNone(race.field.state(self.half_seen()[0])["cars"]["12"]["last"])
            self.assertEqual(race.field.take_finals(), [])               # no verdict to come
            # What went into the car is not known: its next fill is not estimated from its laps.
            self.assertIsNone(race.field.cars[12].last_fill_lap)
            # Its stint ends there (it left its box), its tyres not known ("age?"), nothing learnt.
            st = race.stints.cars[12]
            self.assertEqual((st.stops, st.unseen, st.stands, st.kept, st.start, st.age_known),
                             ([5], {5}, [None], [None], 5, False))
            self.assertEqual((st.lengths(), st.first_stop(), race.stints.take_events()), ([], None, []))

    def test_the_stop_after_one_first_seen_in_the_box_is_an_ordinary_stop(self):
        race = Race()
        race.run(self.half_seen())
        seq = [[gt3(laps=lap, fuel=0.9 - 0.08 * (lap - 5)), other(laps=lap, fuel=0.5)] for lap in range(6, 15)]
        seq += [[gt3(laps=14, frac=0.98, in_pit=True, speed=60.0, fuel=0.1), other(laps=14)] for _ in range(9)]
        seq += [[gt3(laps=15, frac=0.0, in_pit=True, speed=0.0, fuel=0.1, state=3), other(laps=15)]]
        seq += [[gt3(laps=15, frac=0.0, in_pit=True, speed=0.0, fuel=0.95, wear=[1.0] * 4, state=3), other(laps=15)]
                for _ in range(30)]
        seq += [[gt3(laps=15, frac=0.01, in_pit=True, speed=60.0, fuel=0.95, wear=[1.0] * 4), other(laps=15)] for _ in range(10)]
        seq += [[gt3(laps=15, frac=0.05 + 0.01 * i, fuel=0.95, wear=[1.0] * 4), other(laps=15)] for i in range(6)]
        race.run(seq)
        r = race.field.last_stop(12)
        self.assertEqual((r["n"], r["lap"], r["partial"], r["counted"], r["fill_est"]), (1, 15, False, True, None))
        self.assertEqual((r["verdict"]["tyres"], r["verdict"]["tyres_how"]), (4, "seen"))
        st = race.stints.cars[12]
        # The stint from the box to this stop is a stint (10 laps); the one that ended in the box is not.
        self.assertEqual((st.stops, st.lengths(), st.between(), st.first_stop(), st.age_known, st.start),
                         ([5, 15], [10], [10], None, True, 15))
        self.assertIn(("LMGT3", "lengths", 10), race.stints.take_events())

    def test_a_slot_handed_to_another_car(self):
        # Online, a slot's id used again by another car after a driver left: a book and stints of its own.
        race = Race()
        race.run(lap_to_stop(wear_out=[1.0] * 4))
        new = dataclasses.replace(gt3(laps=14, frac=0.2), number="77")
        new = dataclasses.replace(new, pit_stops=2)
        race.step([new, other(laps=14)])
        b = race.field.cars[12]
        self.assertEqual((b.number, b.n, b.stops, b.from_lap, b.last_fill_lap), ("77", 2, [], 15, None))
        self.assertEqual(race.stints.cars[12].stops, [])
        self.assertEqual(race.field.state([new])["cars"]["12"]["number"], "77")
        # The same number in another class: another car too, for Stints as for FieldStops.
        race = Race()
        race.run(lap_to_stop(wear_out=[1.0] * 4))
        new = dataclasses.replace(gt3(laps=14, frac=0.2), cls="Hypercar", pit_stops=2)
        race.step([new, other(laps=14)])
        b, st = race.field.cars[12], race.stints.cars[12]
        self.assertEqual((b.cls, b.n, b.stops), ("Hypercar", 2, []))
        self.assertEqual((st.cls, st.stops, st.marks, st.first_laps), ("Hypercar", [], [], 14))

    def test_a_slot_handed_on_before_the_final_verdict(self):
        # The slot goes to another car within FINAL_AFTER_S of the old car's exit: the old car's stop is
        # finalised with the readings it had at the exit, not the new car's (new tyres, a full tank).
        # Its fuel at the exit is dropped (it can still be the reading from before the stop), so the
        # fill is the estimate, and the record is marked for the learning to skip.
        race = Race()
        seq = lap_to_stop(stand=15, fuel_out=0.4)
        exit_at = next(i for i in range(len(seq)) if i > 20 and not seq[i][0].in_pit)
        race.run(seq[:exit_at + 1])
        r = race.field.last_stop(12)
        self.assertEqual((r["verdict"]["status"], r["fuel_after"], r["final_from_exit"]), ("provisional", 0.4, False))
        new = dataclasses.replace(gt3(laps=10, frac=0.2, fuel=0.95, wear=[1.0] * 4), number="77", pit_stops=3)
        race.run([[new, other(laps=10)] for _ in range(5)])
        v = r["verdict"]
        self.assertEqual(v["status"], "final")
        self.assertEqual((r["fuel_after"], r["wear_after"], r["final_from_exit"]), (None, [0.8, 0.8, 0.85, 0.85], True))
        self.assertEqual((v["fuel"], v["fuel_how"]), (r["fill_est"], "estimated"))
        self.assertEqual((v["tyres"], v["tyres_how"]), (0, "seen"))
        self.assertEqual((race.field.cars[12].number, race.field.cars[12].stops), ("77", []))
        self.assertEqual(race.field.cars[12].last_fill_lap, None)       # the new car's book left alone

    def test_a_slot_handed_on_after_a_lagging_exit_reading(self):
        # The fuel reading lags at the exit (still 0.1, no wear shown), so the exit's verdict reads the
        # whole stand as four tyres. The slot is handed on before the reading after: the final verdict
        # works from the estimated fill (a strong four tyres is not written from a stale reading), and
        # the line in the stops file says it came from the exit.
        d = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        race = Race()
        race.field.start({"game": "lmu", "track": "Test Ring"}, path_fn=lambda: d / "20261218-120000-stops.jsonl")
        seq = lap_to_stop(stand=30, fuel_out=0.1, wear_in=[0.0] * 4, wear_out=[0.0] * 4)
        exit_at = next(i for i in range(len(seq)) if i > 20 and not seq[i][0].in_pit)
        race.run(seq[:exit_at + 1])
        r = race.field.last_stop(12)
        self.assertEqual((r["verdict"]["status"], r["verdict"]["tyres"], r["verdict"]["fuel_how"]),
                         ("provisional", 4, "seen"))
        new = dataclasses.replace(gt3(laps=10, frac=0.2, fuel=0.95, wear=[0.0] * 4), number="77", pit_stops=3)
        race.run([[new, other(laps=10)] for _ in range(5)])
        v = r["verdict"]
        self.assertEqual((v["status"], v["fuel_how"], v["fuel"]), ("final", "estimated", r["fill_est"]))
        self.assertNotEqual((v["tyres"], v["tyres_how"]), (4, "strong"))
        rows = [json.loads(x) for x in (d / "20261218-120000-stops.jsonl").read_text(encoding="utf-8").splitlines()]
        stop = [x for x in rows if x["type"] == "stop"][-1]
        self.assertEqual((stop["final_from_exit"], stop["fuel_after"]), (True, None))
        # A stop whose reading after was taken is not marked.
        race = Race()
        race.run(lap_to_stop(stand=30, fuel_out=0.95))
        self.assertEqual((race.field.last_stop(12)["final_from_exit"], race.field.last_stop(12)["fuel_after"]),
                         (False, 0.95))

    def test_the_cover_waits_with_contact_and_no_dents_shown(self):
        # Contact, the car's dents not shown (its slot empty): judge() makes four tyres a guess at most
        # (the time over could be a repair the game does not show), so the cover does not count it in
        # its box either: no reaction offered and then taken back. Without the contact it counts.
        for contact in (True, False):
            race = Race()
            seq = lap_to_stop(stand=51, fuel_in=0.5, fuel_out=1.0, dents=(None, None),
                              wear_in=[0.0] * 4, wear_out=[0.0] * 4)
            seq[0][0].pit_detail["dents"] = None                         # not shown from the start either
            race.run(seq[:5])
            if contact:
                race.field.stream([{"kind": "contact", "car": 12, "other": 3, "force": 0.5, "et": 3.0}])
            race.run(seq[5:40])                                          # standing in its box
            self.assertTrue(race.field.cars[12].in_pit)
            self.assertIs(race.field.boxed_for_tyres(12, 51.0, MODEL, 10), not contact, contact)  # 41.3 s needed
            race.run(seq[40:])
            v = race.field.last_stop(12)["verdict"]
            self.assertEqual((v["status"], v["tyres"], v["tyres_how"]), ("final", 4, "guess" if contact else "strong"))
            self.assertIs(race.field.reacted(12, 10), not contact, contact)

    def test_the_cover_waits_for_the_final_verdict(self):
        # The fuel reading after the stop lags: at the exit it still says 0.1, so the provisional
        # verdict reads the whole stand as time over (four tyres). The cover goes by what it had in
        # the box until the final verdict (with the fill seen: kept) is in.
        race = Race()
        seq = lap_to_stop(stand=30, fuel_out=0.1, wear_in=[0.0] * 4, wear_out=[0.0] * 4)   # no wear shown
        exit_at = next(i for i in range(len(seq)) if i > 20 and not seq[i][0].in_pit)
        race.run(seq[:exit_at - 12])
        self.assertTrue(race.field.cars[12].in_pit)
        self.assertFalse(race.field.boxed_for_tyres(12, 30.0, MODEL, 10))   # 30 s for a likely 90%: in the lane
        race.run(seq[exit_at - 12:exit_at + 1])
        r = race.field.last_stop(12)
        self.assertEqual((r["verdict"]["status"], r["verdict"]["tyres"]), ("provisional", 4))
        self.assertFalse(race.field.reacted(12, 10))
        race.run([[gt3(laps=10, frac=0.07 + 0.01 * i, fuel=0.95, wear=[0.0] * 4), other(laps=10)] for i in range(5)])
        self.assertEqual((r["verdict"]["status"], r["verdict"]["tyres"]), ("final", 0))
        self.assertFalse(race.field.reacted(12, 10))

    def test_the_cover_in_the_box_counts_a_repair_and_a_swap(self):
        race = Race()
        seq = lap_to_stop(stand=60, fuel_in=0.5)
        race.run(seq[:5])
        race.field.stream([{"kind": "damage", "car": 12, "part": "suspension", "et": 3.0}])
        race.run(seq[5:16])
        # 0.5 to fill (30.5 s) + 10.8: 41.3 s. With a damage line and no dent count: not until the verdict.
        self.assertFalse(race.field.boxed_for_tyres(12, 51.0, MODEL, 10))
        race2 = Race()
        seq2 = lap_to_stop(stand=60, fuel_in=0.5, dents=(2, 2))
        race2.run(seq2[:16])                                             # dents 0 at the start, 2 before the stop
        self.assertEqual(race2.field.cars[12].dents_ref, 0)
        self.assertFalse(race2.field.boxed_for_tyres(12, 41.5, MODEL, 10))
        self.assertTrue(race2.field.boxed_for_tyres(12, 41.5 + 2 * sw.REPAIR_S_PER_DENT, MODEL, 10))
        race3 = Race()
        seq3 = lap_to_stop(stand=60, fuel_in=0.5, drivers=("Driver 01", "Driver 02"))
        race3.run(seq3[:25])                                             # in the box, the new driver in
        on_top = sw.PitModel(base_s=8.0, fuel_tank_s=45.0, tyres4_s=18.0, swap_s=20.0, swap_alongside=False)
        self.assertFalse(race3.field.boxed_for_tyres(12, 45.0, on_top, 10))  # 30.5 + 20 swap + 10.8
        self.assertTrue(race3.field.boxed_for_tyres(12, 62.0, on_top, 10))

    def test_the_cover_on_iracing(self):
        # Fuel and tyres together: what tyres would add beyond the fuel. A short fill: past the fuel plus
        # 0.6 of what tyres add. A long fill hides the tyres: 0.9 of a tyre change (0.7.1's rule, a guess).
        f = sw.FieldStops(game="iracing")
        bare = lambda laps, pit=False: CarSnap(id=12, number="12", driver="Driver 01", cls="GT3", place=1, laps=laps,
                                               lap_frac=0.5, x=0.0, y=0.0, speed_kph=0.0 if pit else 200.0,
                                               in_pit=pit)
        f.observe(1.0, [bare(0), other()])
        f.observe(2.0, [bare(2), other()])
        self.assertAlmostEqual(f.likely_fill(12, 2, IRACING), 0.09)      # 8 + 4.05 = 12.05 s of fuel
        self.assertFalse(f.boxed_for_tyres(12, 12.5, IRACING, 2))
        self.assertTrue(f.boxed_for_tyres(12, 18.0, IRACING, 2))         # four tyres stand 18 s
        self.assertAlmostEqual(f.likely_fill(12, 10, IRACING), 0.45)     # 28.25 s of fuel: tyres hidden
        self.assertFalse(f.boxed_for_tyres(12, 16.0, IRACING, 10))
        self.assertTrue(f.boxed_for_tyres(12, 28.5, IRACING, 10))
        # Out again: tyres not known (hidden) with a stand of 0.9 of a tyre change counts; a splash not.
        race = Race()
        race.field.game = "iracing"
        race.run(lap_to_stop(stand=30, wear_in=[0.0] * 4, wear_out=[0.0] * 4), model=IRACING)
        v = race.field.last_stop(12)["verdict"]
        self.assertEqual((v["status"], v["tyres"]), ("final", None))
        self.assertTrue(race.field.reacted(12, 10))
        race = Race()
        race.field.game = "iracing"
        race.run(lap_to_stop(stand=10, fuel_in=0.85, wear_in=[0.0] * 4, wear_out=[0.0] * 4), model=IRACING)
        self.assertFalse(race.field.reacted(12, 10))

    def test_state_has_no_names(self):
        race = Race()
        race.run(lap_to_stop(wear_out=[1.0] * 4, drivers=("Driver 01", "Driver 02")))
        cars = lap_to_stop()[-1]
        state = race.field.state(cars, stood=lambda cid: None, models={"LMGT3": MODEL})
        text = json.dumps(state)
        self.assertNotIn("Driver", text)
        self.assertEqual(state["cars"]["12"]["last"]["tyre_words"], "4 TYRES")
        row = state["cars"]["12"]
        self.assertEqual((row["number"], row["cls"]), ("12", "LMGT3"))
        self.assertIn("model", row)                                      # number and car, never a name
        self.assertEqual(state["models"]["LMGT3"]["from"], "game")
        self.assertIs(state["fuel_visible"], True)


class StopsFileTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.dir, ignore_errors=True))
        self.info = {"game": "lmu", "track": "Test Ring", "class": "LMGT3", "race_s": 3600, "max_laps": None,
                     "session_start": 1_800_000_000.0, "car_model": "Car A", "app_version": "0.7.2"}

    def race_with_file(self, name="20261218-120000-stops.jsonl"):
        race = Race(wall=lambda: 1_800_000_100.0)
        race.field.start(self.info, path_fn=lambda: self.dir / name)
        race.run(lap_to_stop(wear_out=[1.0] * 4, drivers=("Driver 01", "Driver 02")))
        os.utime(self.dir / name, (1_800_000_100.0, 1_800_000_100.0))   # written on the test's clock
        return race

    def test_the_header_and_one_line_a_stop_no_names(self):
        race = self.race_with_file()
        text = (self.dir / "20261218-120000-stops.jsonl").read_text(encoding="utf-8")
        rows = [json.loads(x) for x in text.splitlines()]
        self.assertEqual(rows[0]["type"], "stops")
        self.assertEqual((rows[0]["fuel_visible"], rows[0]["slots"]["wear"], rows[0]["track"]), (True, True, "Test Ring"))
        stops = [r for r in rows if r["type"] == "stop"]
        self.assertEqual(len(stops), 1)
        self.assertTrue(stops[0]["driver_change"])
        self.assertNotIn("Driver", text)                                 # no name ...
        self.assertNotIn(sw.driver_key("Driver 01"), text)               # ... and no hash of one
        self.assertFalse([k for k in stops[0] if k.startswith("_")])
        self.assertEqual(race.field.path.name, "20261218-120000-stops.jsonl")

    def test_resumed_after_a_restart(self):
        self.race_with_file()
        f = self.dir / "20261218-120000-stops.jsonl"
        # The app starts again 40 s of wall clock later in the same session (its start 20 s off).
        again = Race(wall=lambda: 1_800_000_140.0)
        info = dict(self.info, session_start=1_800_000_020.0)
        self.assertTrue(again.field.start(info, path_fn=lambda: self.dir / "other-stops.jsonl", folder=self.dir,
                                          now_s=120.0))
        self.assertEqual(again.field.resumed_from, f.name)
        again.stints.restore(again.field.restored_stints())
        again.t = 120.0
        again.step([gt3(laps=11, frac=0.3, wear=[0.98] * 4, driver="Driver 02"), other(laps=11)])
        st = again.stints.cars[12]
        self.assertEqual((st.stops, st.start, st.first_laps), ([10], 10, 0))   # its stint and tyre age carry on
        self.assertEqual(again.field.cars[12].n, 1)
        self.assertEqual(again.field.cars[12].last_fill_lap, 10)
        self.assertTrue(again.field.state([], None)["resumed"])
        # Another session (its start two minutes off), a file too old, or a stop later than the clock now: not resumed.
        for info, wall, now in ((dict(self.info, session_start=1_800_000_120.0), 1_800_000_140.0, 120.0),
                                (self.info, 1_800_000_140.0 + sw.RESUME_AGE_S + 3600, 120.0),
                                (self.info, 1_800_000_140.0, 5.0)):
            other_race = Race(wall=lambda w=wall: w)
            if wall > 1_800_000_200.0:
                os.utime(f, (1_800_000_100.0, 1_800_000_100.0))
            self.assertFalse(other_race.field.start(info, folder=self.dir, now_s=now), (info, wall, now))

    def test_resumed_when_the_real_number_comes_late(self):
        # LMU: a car whose name has no number shows its slot id until the web API's standings come in.
        # The resumed file's stops for it are kept (not thrown away) until its real number is seen.
        self.race_with_file()
        f = self.dir / "20261218-120000-stops.jsonl"
        text = f.read_text(encoding="utf-8")
        self.assertIn('"number": "12"', text)
        f.write_text(text.replace('"number": "12"', '"number": "51"'), encoding="utf-8")
        os.utime(f, (1_800_000_100.0, 1_800_000_100.0))
        again = Race(wall=lambda: 1_800_000_140.0)
        info = dict(self.info, session_start=1_800_000_020.0)
        self.assertTrue(again.field.start(info, folder=self.dir, now_s=120.0))
        again.stints.restore(again.field.restored_stints())
        again.t = 120.0
        slot_id = dataclasses.replace(gt3(laps=11, frac=0.3, wear=[0.98] * 4, driver="Driver 02"), pit_stops=1)
        self.assertEqual(slot_id.number, "12")                           # the slot id, before the standings
        again.step([slot_id, other(laps=11)])
        self.assertEqual((again.stints.cars[12].stops, again.field.cars[12].stops), ([], []))
        self.assertIn(12, again.field._restore)                          # kept, to try again
        self.assertIn(12, again.stints._restore)
        again.step([dataclasses.replace(slot_id, number="51", lap_frac=0.35), other(laps=11)])
        st, b = again.stints.cars[12], again.field.cars[12]
        self.assertEqual((st.stops, st.start, st.first_laps), ([10], 10, 0))   # its stint and tyre age carry on
        self.assertEqual((b.number, b.n, b.last_fill_lap, len(b.stops)), ("51", 1, 10, 1))
        self.assertNotIn(12, again.field._restore)
        self.assertNotIn(12, again.stints._restore)

    def test_resumed_after_a_slot_was_handed_on_in_the_file(self):
        # Slot 12 held car 51 (a stop on lap 10), then car 77 (a stop on lap 20). After a restart with
        # car 77 in the slot, its own stop comes back, never car 51's; car 51's stays in the race's list.
        self.race_with_file()
        f = self.dir / "20261218-120000-stops.jsonl"
        rows = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]
        first = next(r for r in rows if r["type"] == "stop")
        first["number"] = "51"
        later = dict(first, number="77", n=3, lap=20, laps_out=20, from_lap=15, in_s=200.0, out_s=250.0)
        rows = [first if r["type"] == "stop" else r for r in rows] + [later]
        f.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        os.utime(f, (1_800_000_100.0, 1_800_000_100.0))
        again = Race(wall=lambda: 1_800_000_400.0)
        info = dict(self.info, session_start=1_800_000_020.0)
        self.assertTrue(again.field.start(info, folder=self.dir, now_s=380.0))
        self.assertEqual(again.field._restore[12]["number"], "77")
        self.assertEqual([s["lap"] for s in again.field._restore[12]["stops"]], [20])
        self.assertEqual(len(again.field.stops), 2)
        again.stints.restore(again.field.restored_stints())
        again.t = 380.0
        again.step([dataclasses.replace(gt3(laps=22, frac=0.3), number="77", pit_stops=3), other(laps=22)])
        st, b = again.stints.cars[12], again.field.cars[12]
        self.assertEqual((st.stops, st.first_laps), ([20], 14))
        self.assertEqual((b.number, b.n, b.from_lap, [s["lap"] for s in b.stops]), ("77", 3, 15, [20]))
        # The paused-race check reads the slot's last car too: car 77 in slot 12 fits the file.
        self.assertTrue(sw._same_field(f, [dataclasses.replace(gt3(laps=22), number="77", pit_stops=3)]))
        self.assertFalse(sw._same_field(f, [dataclasses.replace(gt3(laps=22), number="51", pit_stops=3)]))

    def test_a_paused_race_and_a_half_written_line(self):
        # An offline race paused for 90 s after the file's last row (written 100 s in): the session
        # clock stopped, the wall clock did not, so its start now works out 90 s later. Picked up again
        # when the field fits the file (car 12 has the stop the file has); not without the field, nor
        # with a field that has no stops yet.
        self.race_with_file()
        f = self.dir / "20261218-120000-stops.jsonl"
        with f.open("ab") as fh:
            fh.write(b'{"type": "stop", "car": 5, "n"')                # the app stopped mid-write
        os.utime(f, (1_800_000_100.0, 1_800_000_100.0))
        info = dict(self.info, session_start=1_800_000_090.0)
        wall = lambda: 1_800_000_210.0
        fits = [dataclasses.replace(gt3(laps=11, frac=0.3), pit_stops=1), other(laps=11)]
        fresh = [gt3(laps=11, frac=0.3), other(laps=11)]                 # the game counts no stops
        for cars in (None, fresh):
            self.assertFalse(Race(wall=wall).field.start(info, folder=self.dir, now_s=120.0, cars=cars))
        # Earlier, not later: a pause only ever moves the start later.
        early = dict(self.info, session_start=1_799_999_000.0)
        self.assertFalse(Race(wall=wall).field.start(early, folder=self.dir, now_s=120.0, cars=fits))
        # A later race with the same settings and a field that fits the file: the file was last written
        # before it began, so not resumed. (Likewise a pause after the last row longer than the race
        # so far at that row: a new file, the safe way round.)
        for start in (1_800_001_600.0, 1_800_000_600.0):
            later = dict(self.info, session_start=start)
            self.assertFalse(Race(wall=lambda s=start: s + 120.0).field.start(later, folder=self.dir, now_s=120.0,
                                                                              cars=fits), start)
        again = Race(wall=wall)
        self.assertTrue(again.field.start(info, folder=self.dir, now_s=120.0, cars=fits))
        self.assertEqual(again.field.cars, {})
        again.field._write({"type": "seen", "test": True})
        lines = f.read_text(encoding="utf-8").splitlines()
        half = '{"type": "stop", "car": 5, "n"'
        self.assertIn(half, lines)                                       # the half line closed off ...
        self.assertEqual(json.loads(lines[-1]), {"type": "seen", "test": True})   # ... the rows after it whole
        for x in lines:
            if x != half:
                json.loads(x)


class DriverKeyTests(unittest.TestCase):
    def test_salted_short_and_never_the_name(self):
        k = sw.driver_key("Driver 01")
        self.assertEqual(len(k), 8)
        self.assertNotIn("Driver", k)
        self.assertEqual(k, sw.driver_key("Driver 01"))
        self.assertNotEqual(k, sw.driver_key("driver 01"))
        self.assertIsNone(sw.driver_key(""))


if __name__ == "__main__":
    unittest.main()
