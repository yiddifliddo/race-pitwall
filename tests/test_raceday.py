"""The Race Day Brief's plan engine (raceday.py): Plans A, B and C from the car book and the race
rules, each stop's fuel in the game's order, the wear of each corner, the tyres planned corner by
corner in the fixed wording, the stop windows, the "if wet" fills, and the change checker.

Pure sums: no server, no game, no sound, no network, no file (the car book entries are made here).
"""
import ast
import random
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import raceday, raceplan  # noqa: E402
from race_engineer.pitcalls import tyre_words as said  # noqa: E402

DAY = "2026-12-20"
BOTH = {"60": DAY, "90": "2026-12-21"}
LIMIT_WORN = 100.0 - raceplan.TYRE_LIMIT_PCT       # 75% worn: the wear limit


def f(v, src="measured"):
    return {"v": v, "n": 9, "from": src, "at": DAY}


def entry(corners=(2.6, 3.0, 1.4, 1.6), *, cls="LMGT3", tyres=("Medium", "Wet"), tyre_name="Medium",
          sessions=None, litres=False, worst=None, **more):
    """A car book entry for a GT3 on 124 s laps, 2.87 L and 3.24% a lap, a 110 L tank, ratio 0.89:
    the corners' wear a lap FL FR RL RR (None: an entry from before the corners were kept)."""
    fig = {"lap_s": f(124.0), "fuel_per_lap": f(2.87), "capacity_l": f(110.0, "game")}
    if not litres:
        fig.update(energy_per_lap=f(3.24), fuel_ratio_lap=f(0.89))
    if corners:
        fig["wear_per_lap"] = f(max(corners))
        fig.update({n: f(v) for n, v in zip(raceplan.CORNER_FIGURES, corners)})
    elif worst:
        fig["wear_per_lap"] = f(worst)
    fig.update({k: f(v) for k, v in more.items()})
    out = {"game": "lmu", "track": "Spa", "car": "Model GT3", "cls": cls, "kind": "dry", "at": DAY,
           "sessions": dict(BOTH if sessions is None else sessions), "fig": fig}
    if tyre_name:
        out["tyre_name"] = tyre_name
    if tyres:
        out["tyres"] = list(tyres)
    return out


def worn(view, wear: dict) -> float:
    return max(v for v in wear.values() if v is not None)


# The fixed wording, every change a stop may have.
WORDING = {(): "Keep These Tyres", ("FL", "FR", "RL", "RR"): "All New Mediums",
           ("FL", "FR"): "Front Mediums. Keep Rears.", ("RL", "RR"): "Rear Mediums. Keep Fronts.",
           ("FL", "RL"): "Left Mediums. Keep Rights.", ("FR", "RR"): "Right Mediums. Keep Lefts.",
           ("FL",): "Just Front Left.", ("FR",): "Just Front Right.", ("RL",): "Just Rear Left.",
           ("RR",): "Just Rear Right."}


class RulesAndNamesTests(unittest.TestCase):
    def test_the_rules_are_checked_with_their_defaults(self):
        got = raceday.rules({"minutes": 60})
        self.assertEqual(got, {"minutes": 60.0, "tyre_sets": None, "dry_tyre": None, "wets": True, "wear_x": 1.0,
                               "fuel_x": 1.0, "formation_laps": 1})
        got = raceday.rules({"laps": 25.2, "minutes": 60, "tyre_sets": 3, "wear_x": 2, "fuel_x": 99,
                             "formation_laps": 9, "wets": False, "dry_tyre": "Medium"})
        self.assertEqual((got["laps"], "minutes" in got, got["tyre_sets"], got["wear_x"], got["fuel_x"]),
                         (26, False, 3, 2.0, 1.0))
        self.assertEqual((got["formation_laps"], got["wets"], got["dry_tyre"]), (1, False, "Medium"))
        self.assertEqual(raceday.rules({"tyre_sets": 0})["tyre_sets"], None)          # blank: no limit
        self.assertEqual(raceday.rules("nonsense")["wets"], True)

    def test_a_gt3_is_only_ever_named_medium_and_wet(self):
        got = raceday.tyre_names(entry(), {})
        self.assertEqual((got["dry"], got["wet"], got["note"]), ("Medium", "Wet", None))
        got = raceday.tyre_names(entry(), {"dry_tyre": "Soft"})
        self.assertEqual(got["dry"], "Medium")
        self.assertEqual(got["note"], "The car has no Soft tyre: Medium is used.")
        old = entry(tyres=None, tyre_name=None)                 # a row from before the names were kept
        self.assertEqual(raceday.tyre_names(old, {"dry_tyre": "Hard"})["dry"], "Medium")
        self.assertEqual(raceday.tyre_names(old, {})["wet"], "Wet")
        self.assertIsNone(raceday.tyre_names(entry(), {"wets": False})["wet"])
        self.assertIsNone(raceday.tyre_names(entry(tyres=("Medium",)), {})["wet"])   # the car has no wets

    def test_another_class_takes_its_own_dry_tyre_from_its_list(self):
        hyper = entry(cls="Hypercar", tyres=("Soft", "Medium", "Hard", "Wet"), tyre_name="Medium")
        self.assertEqual(raceday.tyre_names(hyper, {"dry_tyre": "hard"})["dry"], "Hard")
        self.assertEqual(raceday.tyre_names(hyper, {})["dry"], "Medium")
        self.assertEqual(raceday.tyre_names(hyper, {"dry_tyre": "Inter"})["dry"], "Medium")
        self.assertIsNone(raceday.tyre_names(entry(cls="Hypercar", tyres=None, tyre_name=None), {})["dry"])

    def test_the_tyres_are_said_in_the_fixed_wording(self):
        for corners, words in WORDING.items():
            self.assertEqual(raceday.tyre_words(corners, "Medium"), words)
        self.assertEqual(raceday.tyre_words((), None), "Keep These Tyres")
        self.assertEqual(raceday.tyre_words(raceday.OPTIONS[1], None), "All New Tyres")
        self.assertEqual(raceday.wet_words("Wet"), "All New Wets")
        # The same words the box calls say (pitcalls.tyre_words), with the full stop the owner's list has.
        self.assertEqual(raceday.tyre_words(("FL", "FR"), "Medium"), said({"corners": ["FL", "FR"]}, "Medium") + ".")
        self.assertEqual({frozenset(o) for o in raceday.OPTIONS}, {frozenset(k) for k in WORDING})


class NoPlanTests(unittest.TestCase):
    def test_no_practice_data_is_practice_track_data_required(self):
        for e in (None, entry(sessions={"60": None, "90": None})):
            got = raceday.plan_race(e, {"minutes": 60})
            self.assertFalse(got["ok"])
            self.assertTrue(got["why"].startswith(raceday.NO_DATA_WORDS), got["why"])
            self.assertEqual(got["plans"], [])
        rows = raceday.practice_rows([entry(sessions={"60": None, "90": None}), entry()])
        self.assertEqual([(r["can_plan"], r["status"]) for r in rows], [(False, raceday.NO_DATA_WORDS), (True, "")])

    def test_no_race_length_or_no_fuel_figure_says_so(self):
        self.assertEqual(raceday.plan_race(entry(), {})["why"], "No race length: give the minutes or the laps.")
        e = entry()
        del e["fig"]["fuel_per_lap"]
        self.assertIn("no fuel figure", raceday.plan_race(e, {"minutes": 60})["why"])
        self.assertFalse(raceday.check(None, {"minutes": 60}, stop_laps=[10])["ok"])


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.got = raceday.plan_race(entry(), {"minutes": 60, "tyre_sets": 3})
        self.plans = {p["letter"]: p for p in self.got["plans"]}

    def test_three_plans_each_its_own_kind_and_the_quickest_that_works_recommended(self):
        got = self.got
        self.assertTrue(got["ok"])
        self.assertEqual((got["race_laps"], got["fewest_stops"]), (30, 1))     # floor(3600 / 124) + 1
        self.assertEqual([p["letter"] for p in got["plans"]], ["A", "B", "C"])
        self.assertEqual([p["name"] for p in got["plans"]], ["Fewest stops", "Short first", "Extra stop / tyre saver"])
        a, b, c = self.plans["A"], self.plans["B"], self.plans["C"]
        self.assertEqual((a["stop_count"], b["stop_count"], c["stop_count"]), (1, 1, 2))
        # Short first: a light start and an earlier stop. (A stop on lap 3 would leave one set 27 laps
        # to the flag, past the wear limit: B takes the earliest short stint that passes.)
        self.assertGreaterEqual(b["stop_laps"][0], raceplan.SHORT_FIRST_LAPS)
        self.assertLess(b["stop_laps"][0], a["stop_laps"][0])
        self.assertLess(b["start"]["energy_pct"], a["start"]["energy_pct"])
        self.assertTrue(all(p["ok"] for p in got["plans"]), [p["reasons"] for p in got["plans"]])
        good = [p for p in got["plans"] if p["ok"]]
        self.assertEqual(got["recommended"], min(good, key=lambda p: p["total_s"])["letter"])
        self.assertEqual([p["recommended"] for p in got["plans"]].count(True), 1)
        self.assertEqual(min(p["vs_best_s"] for p in got["plans"]), 0.0)
        self.assertEqual(got["rain_words"], raceday.RAIN_WORDS)

    def test_every_stop_is_in_the_games_order_then_the_wear_then_the_tyres(self):
        a = self.plans["A"]
        self.assertEqual(list(a["start"])[:5], ["energy_pct", "energy_laps", "fuel_ratio", "fuel_l", "fuel_laps"])
        self.assertEqual(a["start"]["tyres"], "All New Mediums")
        stop = a["stops"][0]
        keys = list(stop)
        self.assertLess(keys.index("energy_pct"), keys.index("energy_laps"))
        self.assertLess(keys.index("energy_laps"), keys.index("fuel_ratio"))
        self.assertLess(keys.index("fuel_ratio"), keys.index("fuel_l"))
        self.assertLess(keys.index("fuel_l"), keys.index("wear"))
        self.assertLess(keys.index("wear"), keys.index("tyres"))
        self.assertEqual(raceday.fuel_text(a["start"]),
                         f"Energy {a['start']['energy_pct']}% · {int(a['start']['energy_laps'])} laps · "
                         f"Ratio {a['start']['fuel_ratio']:.2f} · {a['start']['fuel_l']:.0f} L")
        self.assertTrue(raceday.wear_text(stop["wear"]).startswith("Tyres left: FL "))
        self.assertLess(keys.index("wear"), keys.index("left"))
        self.assertLess(keys.index("left"), keys.index("tyres"))

    def test_the_fills_are_fixed_plans_own_and_the_same_as_the_checker_gives(self):
        for p in self.got["plans"]:
            again = raceday.check(entry(), {"minutes": 60, "tyre_sets": 3}, stop_laps=p["stop_laps"], tyres=p["tyres"])
            self.assertEqual(again["stops"], p["stops"], p["letter"])
            self.assertEqual(again["start"], p["start"], p["letter"])
            self.assertEqual(again["ok"], p["ok"], p["letter"])
        # The same sums as raceplan's spreads: the fewest-stops layout with no wear in it fills alike.
        bare = entry(corners=None)
        got = raceday.plan_race(bare, {"laps": 30, "formation_laps": 1})
        spread = next(s for s in raceplan.spreads(race_laps=30, fig=raceplan.figures(car_entry=bare), formation_laps=1)
                      if s["stop_laps"] == got["plans"][0]["stop_laps"])
        a = got["plans"][0]
        self.assertEqual(a["start"]["energy_pct"], spread["start"]["energy_pct"])
        self.assertEqual(a["start"]["fuel_ratio"], spread["start"]["fuel_ratio"])
        for mine, theirs in zip(a["stops"], spread["stops"]):
            self.assertEqual((mine["energy_pct"], mine["fuel_ratio"], mine["fuel_l"]),
                             (theirs["energy_to_pct"], theirs["fuel_ratio"], theirs["fuel_after_l"]))

    def test_the_wear_of_each_corner_counts_the_formation_lap_and_the_multiplier(self):
        a = self.plans["A"]
        lap = a["stop_laps"][0]
        rates = (2.6, 3.0, 1.4, 1.6)
        self.assertEqual(a["stops"][0]["wear"], {c: round((lap + 1) * r, 1) for c, r in zip(raceday.WHEELS, rates)})
        twice = raceday.check(entry(), {"minutes": 60, "wear_x": 2.0}, stop_laps=[10, 20], tyres=[True, True])
        self.assertEqual(twice["stops"][0]["wear"]["FR"], round(11 * 3.0 * 2, 1))
        self.assertEqual(twice["stops"][1]["wear"]["FR"], round(10 * 3.0 * 2, 1))
        self.assertEqual(twice["flag"]["wear"]["FR"], round(10 * 3.0 * 2, 1))
        none = raceday.check(entry(), {"minutes": 60, "formation_laps": 0}, stop_laps=[10, 20], tyres=[True, True])
        self.assertEqual(none["stops"][0]["wear"]["FL"], round(10 * 2.6, 1))

    def test_the_fuel_multiplier_scales_the_burn(self):
        heavy = raceday.plan_race(entry(), {"minutes": 60, "fuel_x": 1.5})
        self.assertEqual(heavy["fig"]["fuel_per_lap"], 2.87 * 1.5)
        self.assertEqual(heavy["fig"]["energy_per_lap"], 3.24 * 1.5)
        self.assertGreater(heavy["plans"][0]["start"]["energy_pct"], self.plans["A"]["start"]["energy_pct"])
        self.assertIn(raceday.MULT_WORDS, heavy["notes"][-1])

    def test_the_windows_are_the_laps_the_plan_works_on_with_that_stop_alone_moved(self):
        for p in self.got["plans"]:
            held = {"start_energy_pct": p["start"]["energy_pct"]}
            for i, stop in enumerate(p["stops"]):
                lo, hi = stop["window"]
                self.assertLessEqual(lo, stop["lap"])
                self.assertGreaterEqual(hi, stop["lap"])
                for lap in (lo, hi):
                    laps = raceday.move_stop(p["stop_laps"], i, lap - stop["lap"])
                    if p["ok"]:
                        self.assertTrue(raceday.check(entry(), {"minutes": 60, "tyre_sets": 3}, stop_laps=laps,
                                                      tyres=p["tyres"], **held)["ok"], (p["letter"], lap))
                for lap in (lo - 1, hi + 1):
                    laps = raceday.move_stop(p["stop_laps"], i, lap - stop["lap"])
                    if laps == sorted(set(laps)) and laps[0] >= 1:
                        self.assertFalse(raceday.check(entry(), {"minutes": 60, "tyre_sets": 3}, stop_laps=laps,
                                                       tyres=p["tyres"], **held)["ok"], (p["letter"], lap))

    def test_two_plans_that_come_out_the_same_say_so(self):
        real = raceplan._build

        def same(car, env, shape, n, key=None, tyre_life=False, keep=None):
            return real(car, env, "long_first", n, key, tyre_life, keep)      # every layout the same

        def as_laid(s, got, fixed=0):                     # (no stop placed for the tyres: B's short stop stays)
            return dict(got, placed=[""] * len(got["stop_laps"]))

        with mock.patch.object(raceplan, "_build", side_effect=same), mock.patch.object(raceday, "_place", as_laid):
            got = raceday.plan_race(entry(), {"minutes": 60, "tyre_sets": 3})
        b = next(p for p in got["plans"] if p["letter"] == "B")
        a = next(p for p in got["plans"] if p["letter"] == "A")
        self.assertEqual(b["stop_laps"], a["stop_laps"])
        self.assertEqual((a["same_as"], b["same_as"], b["same_words"]), (None, "A", raceday.SAME_WORDS))
        self.assertFalse(b["recommended"])                 # a copy is never the one recommended

    def test_plan_a_is_the_fewest_stops_inside_the_wear_limit(self):
        # Six hours, a full load 30 laps and a set 25 laps to the limit on the front right: the fuel
        # needs 5 stops, the tyres more. A takes the fewest that keep every corner inside the limit,
        # C one more, and the checker takes C's stops as within "the fewest and two more".
        race = {"minutes": 360}
        got = raceday.plan_race(entry(), race)
        plans = {p["letter"]: p for p in got["plans"]}
        a, c = plans["A"], plans["C"]
        self.assertTrue(a["ok"], a["reasons"])
        self.assertGreater(a["stop_count"], got["fewest_stops"])
        self.assertEqual(c["stop_count"], a["stop_count"] + 1)
        self.assertTrue(c["ok"], c["reasons"])
        self.assertTrue(raceday.check(entry(), race, stop_laps=c["stop_laps"], tyres=c["tyres"])["ok"])
        self.assertEqual(got["recommended"], "A")
        # At the fuel's fewest stops every layout runs a corner past the limit: refused, with the reason.
        fuel_only = raceday.check(entry(), race, stop_laps=raceday.remove_stop(entry(), race, a["stop_laps"])
                                  or [29, 59, 89, 119, 149])
        self.assertFalse(fuel_only["ok"])
        self.assertTrue(any("% left" in r and "limit 25% left" in r for r in fuel_only["reasons"]), fuel_only["reasons"])
        self.assertFalse(any("worn" in r for r in fuel_only["reasons"]), fuel_only["reasons"])

    def test_a_reason_past_the_limit_never_reads_as_the_limit(self):
        # Front right 3.0 a lap: 25.13 laps is 75.4% worn, 24.6% left, past the 25% left limit: said
        # "24% left", never "25%".
        got = raceday.check(entry(corners=(1.0, 3.016, 1.0, 1.0)), {"laps": 23, "formation_laps": 0}, stop_laps=[])
        self.assertEqual(got["reasons"], ["Front right 24% left at the flag if the race runs 2 laps longer: limit 25% left."])

    def test_a_race_with_no_stop_has_plan_a_only(self):
        got = raceday.plan_race(entry(corners=(0.5, 0.6, 0.4, 0.4)), {"minutes": 20})
        self.assertEqual([p["letter"] for p in got["plans"]], ["A"])
        self.assertEqual((got["fewest_stops"], got["plans"][0]["stops"]), (0, []))
        self.assertEqual(got["recommended"], "A")

    def test_a_car_on_litres_shows_litres_and_laps(self):
        got = raceday.plan_race(entry(litres=True), {"minutes": 90})      # 38 laps a tank: one stop
        a = got["plans"][0]
        self.assertIsNone(a["start"]["energy_pct"])
        self.assertIsNone(a["start"]["fuel_ratio"])
        self.assertEqual(raceday.fuel_text(a["start"]), f"{a['start']['fuel_l']:.0f} L · {int(a['start']['fuel_laps'])} laps")
        stop = a["stops"][0]
        self.assertAlmostEqual(stop["fuel_l"], min(110.0, stop["arrive_l"] + stop["add_l"]), delta=0.11)
        # Every stop too: the litres you should see and the laps they last.
        self.assertEqual(raceday.fuel_text(stop), f"{stop['fuel_l']:.0f} L · {int(stop['fuel_l'] / 2.87)} laps")
        self.assertRegex(raceday.fuel_text(stop["wet"]), r"^\d+ L · \d+ laps$")


class TyrePlanTests(unittest.TestCase):
    def test_the_fronts_alone_when_the_rears_last_and_the_tyres_are_short(self):
        got = raceday.plan_race(entry(corners=(2.6, 2.9, 0.9, 1.0)), {"minutes": 120, "tyre_sets": 2})
        a = got["plans"][0]
        self.assertTrue(a["ok"])
        self.assertTrue(all(len(c) < 4 for c in a["tyres"]), a["tyres"])     # one set to share: never all four
        self.assertLessEqual(a["new_tyres_used"], 4)
        self.assertIn("Front Mediums. Keep Rears.", [s["tyres"] for p in got["plans"] for s in p["stops"]])
        # Only the front right wearing fast: the front left lasts too, so the fewest tyres is that one alone.
        one = raceday.plan_race(entry(corners=(1.0, 2.9, 0.9, 1.0)), {"minutes": 120, "tyre_sets": 2})
        self.assertEqual({s["tyres"] for p in one["plans"] for s in p["stops"]}, {"Just Front Right."})

    def test_one_tyre_when_one_corner_wears_far_faster(self):
        got = raceday.plan_race(entry(corners=(0.6, 2.9, 0.5, 0.6)), {"minutes": 120, "tyre_sets": 2})
        words = [s["tyres"] for p in got["plans"] for s in p["stops"]]
        self.assertIn("Just Front Right.", words)

    def test_an_old_entry_is_the_worst_tyre_only_and_all_four_or_none(self):
        got = raceday.plan_race(entry(corners=None, worst=3.0), {"minutes": 90, "tyre_sets": 3})
        self.assertEqual(got["wear"], "worst")
        self.assertIn(raceday.WORST_ONLY_WORDS, got["notes"])
        for p in got["plans"]:
            for s in p["stops"]:
                self.assertEqual(set(s["wear"]), {"worst"})
                self.assertIn(s["tyres"], ("All New Mediums", "Keep These Tyres"))
            self.assertTrue(raceday.wear_text(p["flag"]["wear"]).endswith("(worst tyre)"))
        got = raceday.plan_race(entry(corners=None), {"minutes": 60})
        self.assertIn(raceday.NO_WEAR_WORDS, got["notes"])

    def test_random_cars_every_plan_keeps_every_rule(self):
        rng = random.Random(26)
        for _ in range(40):
            corners = tuple(round(rng.uniform(0.3, 3.5), 2) for _ in range(4))
            sets = rng.choice([None, 1, 2, 3, 5])
            race = {"minutes": rng.choice([20, 45, 60, 90, 120, 180]), "tyre_sets": sets,
                    "formation_laps": rng.choice([0, 1, 2]), "wear_x": rng.choice([1.0, 1.0, 2.0]),
                    "dry_tyre": rng.choice([None, "Soft", "Medium"])}
            e = entry(corners=corners, litres=rng.random() < 0.2)
            got = raceday.plan_race(e, race)
            self.assertTrue(got["ok"], (race, corners, got["why"]))
            total = got["race_laps"]
            for p in got["plans"]:
                for c in p["tyres"]:
                    self.assertIn(frozenset(c), {frozenset(o) for o in raceday.OPTIONS})   # never three, never a diagonal
                for s in p["stops"] + [p["start"]]:
                    self.assertNotRegex(s["tyres"], r"Soft|Hard|Inter|Slick")             # a GT3: Mediums only
                self.assertTrue(all(raceday.FIRST_STOP_LAP <= lap < total for lap in p["stop_laps"]))
                if sets is not None:
                    self.assertTrue(p["new_tyres_used"] <= 4 * (sets - 1) or not p["ok"], (p, sets))
                if p["ok"]:
                    for s in p["stops"]:
                        self.assertLessEqual(worn(p, s["wear"]), LIMIT_WORN + 1e-6)
                    self.assertLessEqual(worn(p, p["flag"]["wear"]), LIMIT_WORN + 1e-6)
                    # Every stint with room, not the last only: no corner past the limit at a stop made
                    # STOP_ROOM_LAPS late (the wear is kept to 0.1: the tolerance).
                    rates = [r * race["wear_x"] for r in corners]
                    for s in p["stops"]:
                        for c, rate in zip(raceday.WHEELS, rates):
                            self.assertLessEqual(s["wear"][c] + raceday.STOP_ROOM_LAPS * rate, LIMIT_WORN + 0.06,
                                                 (race, corners, p["letter"], s["lap"], c))
                    self.assertEqual(len(p["placed"]), len(p["stops"]))
                    again = raceday.check(e, race, stop_laps=p["stop_laps"], tyres=p["tyres"])
                    self.assertTrue(again["ok"], again["reasons"])
                    self.assertEqual(again["stops"], p["stops"])
                else:
                    self.assertTrue(p["reasons"] or p["risk"])


def spa(corners=(2.6, 3.0, 1.4, 1.6), **more):
    """The Spa demo's car book entry: the GT3 above on 138 s laps with the pit lane measured (24 s:
    the cold out-lap is in it), each corner's wear a lap FL FR RL RR as the practice measured it."""
    e = entry(corners, **more)
    e["fig"].update(lap_s=f(138.0), pit_lane_loss_s=f(24.0))
    return e


class PartialChoiceTests(unittest.TestCase):
    """At each stop the fewest new tyres that keep every corner inside the wear limit, with room, to
    the next stop or the flag, unless more cost no time (a learnt two-tyre box time, the practice's
    own fade); and every stop says why."""

    def test_the_spa_demo_keeps_the_rears_at_plan_cs_second_stop(self):
        got = raceday.plan_race(spa(), {"minutes": 60, "tyre_sets": 3})
        plans = {p["letter"]: p for p in got["plans"]}
        c = plans["C"]
        self.assertEqual((got["race_laps"], c["stop_laps"]), (27, [9, 18]))
        first, second = c["stops"]
        self.assertEqual((first["tyres"], first["why"]), ("Keep These Tyres", "All four kept, front right 43% left at lap 18"))
        # The rears 27% and 30% worn (73% and 70% left) at lap 18: two new fronts do, the rears 61% and
        # 55% left at the flag. Every figure said is % left, as the game shows tread.
        self.assertEqual(second["wear"], {"FL": 49.4, "FR": 57.0, "RL": 26.6, "RR": 30.4})
        self.assertEqual(second["tyres"], "Front Mediums. Keep Rears.")
        self.assertEqual(second["why"], "Rears 70% left: kept, 55% left at the flag")
        self.assertEqual(raceday.why_lines(second["why"]), ["Rears 70% left: kept", "55% left at the flag"])
        self.assertEqual(c["flag"]["wear"]["RR"], 44.8)                 # the 55% left is the flag's own
        self.assertEqual(c["flag"]["left"]["RR"], 55)
        self.assertEqual(second["left"], {"FL": 51, "FR": 43, "RL": 73, "RR": 70})
        self.assertTrue(c["ok"], c["reasons"])
        self.assertEqual((c["new_tyres_used"], c["tyre_sets_used"]), (2, 2))
        # Plan A: never on lap 24, the last lap the fuel allows, with the front right at the limit and
        # new fronts for 3 laps. Placed for the tyres: both front sets do even stints, and it says so;
        # the window every lap that works with the start load held; the flag says the fronts are new.
        a = plans["A"]
        self.assertEqual((a["stop_laps"], a["tyres"]), ([13], [["FL", "FR"]]))
        self.assertEqual(a["placed"], ["Lap 13: both front sets do 13 to 14 laps"])
        self.assertEqual(a["stops"][0]["window"], [4, 13])
        self.assertEqual(a["stops"][0]["why"], "Rears 78% left: kept, 55% left at the flag")
        self.assertEqual(a["flag"]["text"], "Flag: new fronts FL 64% FR 58% · rears RL 61% RR 55%")
        self.assertEqual(a["flag"]["new"], ["FL", "FR"])
        self.assertEqual(got["recommended"], "A")
        # B keeps its short first stop (its own idea), C its even stints: neither said as placed.
        self.assertEqual((plans["B"]["stop_laps"], plans["B"]["placed"]), ([6], [""]))
        self.assertEqual(plans["C"]["placed"], ["", ""])
        self.assertEqual(c["flag"]["text"], "Flag: new fronts FL 77% FR 73% · rears RL 61% RR 55%")
        # A and B too: the fronts only at their one stop, the rears kept to the flag.
        for p in got["plans"]:
            self.assertTrue(p["ok"], (p["letter"], p["reasons"]))
            self.assertEqual(p["tyres"][-1], ["FL", "FR"], p["letter"])
            self.assertTrue(p["stops"][-1]["why"].startswith("Rears "), p["stops"][-1]["why"])
        self.assertTrue(all(s["why"] for p in got["plans"] for s in p["stops"]))
        # The same plan worked again by the checker (step 4, the brief) says the same.
        again = raceday.check(spa(), {"minutes": 60, "tyre_sets": 3}, stop_laps=c["stop_laps"], tyres=c["tyres"])
        self.assertEqual([s["why"] for s in again["stops"]], [s["why"] for s in c["stops"]])

    def test_a_tyre_limited_race_uses_part_changes_to_stay_within_the_sets(self):
        race = {"minutes": 195, "tyre_sets": 3}           # 85 laps on three sets: eight new tyres
        got = raceday.plan_race(spa(), race)
        a = next(p for p in got["plans"] if p["letter"] == "A")
        self.assertTrue(a["ok"], a["reasons"])
        self.assertLessEqual((a["new_tyres_used"], a["tyre_sets_used"]), (8, 3))
        self.assertTrue(any(0 < len(c) < 4 for c in a["tyres"]), a["tyres"])
        for s in a["stops"]:
            self.assertLessEqual(worn(a, s["wear"]), LIMIT_WORN + 1e-6)
        # All four or none at every stop cannot do it on these sets: the part changes are what fit.
        with mock.patch.object(raceday, "_options", lambda s, stops: raceday.OPTIONS[:2]):
            whole = raceday.check(spa(), race, stop_laps=a["stop_laps"])
        self.assertFalse(whole["ok"])

    def test_a_learnt_two_tyre_time_is_the_box_time_of_a_part_stop(self):
        plain = raceday.plan_race(spa(), {"minutes": 60})
        learnt = raceday.plan_race(spa(), {"minutes": 60}, tyre_times={"tyres2_s": 9.0, "tyres4_s": None, "n": 12})
        for p, q in zip(plain["plans"], learnt["plans"]):
            self.assertEqual(p["tyres"], q["tyres"])
            parts = sum(1 for c in q["tyres"] if 0 < len(c) < 4)
            self.assertGreater(parts, 0)
            self.assertAlmostEqual(p["pit_time_s"] - q["pit_time_s"], parts * (18.0 - 9.0), delta=0.11)
        self.assertIn("Box time learnt from past stops: one or two tyres 9 s, four 18 s.", learnt["notes"])
        self.assertEqual((learnt["fig"]["tyres2_s"], plain["fig"]["tyres2_s"]), (9.0, None))
        again = raceday.check(spa(), {"minutes": 60}, stop_laps=learnt["plans"][0]["stop_laps"],
                              tyres=learnt["plans"][0]["tyres"], tyre_times={"tyres2_s": 9.0})
        self.assertEqual(again["pit_time_s"], learnt["plans"][0]["pit_time_s"])
        # Against a learnt four: the same share of this car's four. Never as long as four, never nonsense.
        self.assertEqual(raceday.two_tyre_s({"tyres2_s": 19.5, "tyres4_s": 24.0}, 18.0), 14.6)
        self.assertEqual(raceday.two_tyre_s({"tyres2_s": 9.0}, 18.0), 9.0)
        for bad in ({"tyres2_s": 20.0}, {"tyres2_s": 0.2}, {"tyres2_s": "9"}, {"tyres2_s": True}, None, "x"):
            self.assertIsNone(raceday.two_tyre_s(bad, 18.0), bad)

    def test_the_practices_own_fade_fits_fresher_tyres_only_when_meaningfully_quicker(self):
        # A fade the practice measured at 0.08 s a lap: new rears at Plan C's second stop gain 7 s to
        # the flag, more than PACE_GAIN_S, and the box time is the same: all four, and why.
        fast = {p["letter"]: p for p in raceday.plan_race(spa(fade_s_per_lap=0.08), {"minutes": 60})["plans"]}
        c = fast["C"]
        self.assertEqual(c["stop_laps"], [9, 18])
        self.assertEqual(c["stops"][1]["tyres"], "All New Mediums")
        self.assertEqual(c["stops"][1]["why"], "Rears 70% left: new as well, 7 s quicker")
        self.assertEqual(c["stops"][0]["why"], "All four kept, front right 43% left at lap 18, new 7 s quicker")
        # Two tyres 9 s quicker in the box than four: the 7 s do not pay for it. The rears kept, and said.
        part = raceday.check(spa(fade_s_per_lap=0.08), {"minutes": 60}, stop_laps=[9, 18], tyre_times={"tyres2_s": 9.0})
        self.assertEqual(part["stops"][1]["tyres"], "Front Mediums. Keep Rears.")
        self.assertEqual(part["stops"][1]["why"], "Rears 70% left: kept, 55% left at the flag, new 7 s quicker")
        # A small fade, measured: not worth two tyres. The assumed fade is never said.
        for e in (spa(fade_s_per_lap=0.01), spa()):
            got = raceday.check(e, {"minutes": 60}, stop_laps=[9, 18])
            self.assertEqual(got["stops"][1]["tyres"], "Front Mediums. Keep Rears.")
            self.assertEqual(got["stops"][1]["why"], "Rears 70% left: kept, 55% left at the flag")
        self.assertEqual((raceday.plan_race(spa(fade_s_per_lap=0.08), {"minutes": 60})["fig"]["fade_measured"],
                          raceday.plan_race(spa(), {"minutes": 60})["fig"]["fade_measured"]), (True, False))

    def test_of_two_choices_as_good_the_fewer_tyres_go_on_first(self):
        # 85 laps, no limit on the sets: Plan C's four stops take twelve new tyres either way. The
        # fronts alone at the first stop (the rears 29% worn last to the next), all four at the next:
        # never all four first with the rears "new as well" for no reason.
        got = raceday.plan_race(spa(), {"minutes": 195})
        c = next(p for p in got["plans"] if p["letter"] == "C")
        self.assertEqual(c["stop_laps"], [17, 34, 51, 68])
        self.assertEqual(c["tyres"], [["FL", "FR"], list(raceday.WHEELS)] * 2)
        self.assertEqual(c["stops"][0]["why"], "Rears 71% left: kept, 44% left at lap 34")
        self.assertFalse([p["letter"] for p in got["plans"] for s in p["stops"] if "new as well" in s["why"]])

    def test_every_corner_has_room_past_every_stop(self):
        # The fronts 3% a lap, 8 laps on at the first stop and 16.5 more to the second: 73.5% worn
        # there, inside the limit, but 79.5% two laps later. With room: the fronts at both stops.
        car = raceplan._car(raceplan.figures(car_entry=entry()))
        rates, runs = [3.0, 3.0, 1.0, 1.0], [8.0, 16.5, 10.0]
        got, risk = raceday._relaxed(car, rates, [0.0] * 4, runs, raceday.OPTIONS, None)
        self.assertEqual((got, risk), ([("FL", "FR"), ("FL", "FR")], False))
        # With only two new tyres there is no room to be had: kept to the stop itself, not a risk.
        got, risk = raceday._relaxed(car, rates, [0.0] * 4, runs, raceday.OPTIONS, 2)
        self.assertEqual((got, risk), ([(), ("FL", "FR")], False))
        # In the race the tread is measured: no room past the next stop there.
        fig = {"fuel_per_lap": 2.87, "capacity_l": 110.0, "energy_per_lap": 3.24, "lap_s": 124.0}
        race = raceday.race_corners(fig, runs=runs, tread=[100.0] * 4, rates=rates)
        self.assertEqual(race["corners"], [(), ("FL", "FR")])

    def test_all_four_says_why_the_pair_nearest_keeping_was_not_kept(self):
        # Every corner 3% a lap, all four at lap 14 of 27: any pair kept is 84% worn (16% left) at the flag.
        got = raceday.check(spa(corners=(3.0, 3.0, 3.0, 3.0)), {"minutes": 60}, stop_laps=[14], tyres=[True])
        self.assertEqual(got["stops"][0]["why"], "Fronts 55% left: new, 16% left at the flag if kept")
        # 2.6% a lap: 27% left at the flag, inside the limit, but past it if the race runs 2 laps longer.
        got = raceday.check(spa(corners=(2.6, 2.6, 2.6, 2.6)), {"minutes": 60}, stop_laps=[14], tyres=[True])
        self.assertEqual(got["stops"][0]["why"], "Fronts 61% left: new, 27% left at the flag if kept, too near the limit")
        # The rears would last: changed by the driver's choice, said so.
        got = raceday.check(spa(), {"minutes": 60}, stop_laps=[18], tyres=[True])
        self.assertEqual(got["stops"][0]["why"], "Rears 70% left: new as well")
        # The worst tyre only (an old entry): "Tyres".
        old = raceday.check(spa(corners=None, worst=3.0), {"minutes": 60}, stop_laps=[9, 18])
        self.assertEqual([s["why"] for s in old["stops"]],
                         ["Tyres 70% left: kept, 43% left at lap 18", "Tyres 43% left: new, 16% left at the flag if kept"])
        self.assertEqual(raceday.why_lines(""), [])


class RoomAndPlaceTests(unittest.TestCase):
    """Every stint with room (not only the last one to the flag), each tyre stop placed so the sets do
    even stints unless a later lap is clearly quicker on the practice's own fade, why it is on that
    lap, and the flag saying which tyres are new since the last stop."""

    def test_no_tyre_is_planned_down_to_the_limit_at_a_stop(self):
        # Spa, one stop on lap 24 with new fronts: the front right 25% left there, 19% if the stop is
        # made 2 laps late. Refused, and said; lap 22 has the room (25% left two laps late).
        late = raceday.check(spa(), {"minutes": 60}, stop_laps=[24], tyres=[["FL", "FR"]])
        self.assertFalse(late["ok"])
        self.assertEqual(late["reasons"], ["Front right 19% left at box lap 24 if you box 2 laps late: limit 25% left."])
        self.assertTrue(raceday.check(spa(), {"minutes": 60}, stop_laps=[22], tyres=[["FL", "FR"]])["ok"])
        self.assertEqual(raceday.STOP_ROOM_LAPS, raceplan.EXTRA_LAPS)      # the room the flag has
        # Plan A's window ends where the room does, never on lap 24.
        for race in ({"minutes": 60}, {"minutes": 60, "tyre_sets": 3}):
            a = raceday.plan_race(spa(), race)["plans"][0]
            self.assertNotEqual(a["stop_laps"], [24])
            self.assertLessEqual(a["stops"][0]["window"][1], 22)

    def test_no_stint_ends_with_a_corner_past_the_limit_less_the_room(self):
        for e, race in ((spa(), {"minutes": 60}), (spa(), {"minutes": 195}), (spa(), {"minutes": 195, "tyre_sets": 3}),
                        (entry(), {"minutes": 360}), (entry(corners=(2.6, 2.9, 0.9, 1.0)), {"minutes": 120, "tyre_sets": 2})):
            got = raceday.plan_race(e, race)
            rates = [x["v"] for x in (e["fig"][n] for n in raceplan.CORNER_FIGURES)]
            for p in got["plans"]:
                if not p["ok"]:
                    continue
                for s in p["stops"]:
                    for c, rate in zip(raceday.WHEELS, rates):
                        with self.subTest(race=race, plan=p["letter"], lap=s["lap"], corner=c):
                            self.assertLessEqual(s["wear"][c] + raceday.STOP_ROOM_LAPS * rate, LIMIT_WORN + 0.06)

    def test_a_late_stop_only_when_clearly_quicker_on_the_measured_fade(self):
        # The fade the practice measured (0.08 s a lap): lap 18 is 4 s quicker than lap 13, less than
        # PLACE_GAIN_S, so the sets do even stints. Asked for less, lap 18, and why.
        fast = spa(fade_s_per_lap=0.08)
        a = raceday.plan_race(fast, {"minutes": 60})["plans"][0]
        self.assertEqual((a["stop_laps"], a["placed"]), ([13], ["Lap 13: the sets do 13 to 14 laps"]))
        with mock.patch.object(raceday, "PLACE_GAIN_S", 1.0):
            a = raceday.plan_race(fast, {"minutes": 60})["plans"][0]
            self.assertEqual(a["stop_laps"], [18])
            self.assertEqual(a["placed"], ["Lap 18: 4 s quicker than lap 13, counting the tyre fade"])
            # The assumed fade is no practice data: the sets do even stints however small the gain.
            self.assertEqual(raceday.plan_race(spa(), {"minutes": 60})["plans"][0]["stop_laps"], [13])

    def test_a_stop_the_fuel_leaves_one_lap_says_nothing(self):
        # 195 minutes, no limit on the sets: the first stop has one lap the plan works on.
        a = raceday.plan_race(spa(), {"minutes": 195})["plans"][0]
        self.assertTrue(a["ok"], a["reasons"])
        for s, why in zip(a["stops"], a["placed"]):
            if s["window"][0] == s["window"][1]:
                self.assertEqual(why, "", s)
        # The checker works a plan as the driver placed it: nothing said as placed.
        self.assertNotIn("placed", raceday.check(spa(), {"minutes": 195}, stop_laps=a["stop_laps"]))

    def test_the_placed_words(self):
        self.assertEqual(raceday._set_words(("FL", "FR")), "both front sets")
        self.assertEqual(raceday._set_words(("RL", "RR")), "both rear sets")
        self.assertEqual(raceday._set_words(("FR", "RR")), "both right sets")
        self.assertEqual(raceday._set_words(raceday.WHEELS), "the sets")
        self.assertEqual(raceday._set_words(("FR",)), "both front right tyres")
        # One group of several in the line: no "both".
        self.assertEqual(raceday._set_words(("FL", "FR"), both=False), "front sets")
        self.assertEqual(raceday._set_words(("RR",), both=False), "rear right tyres")
        self.assertEqual(raceday._set_words(("FL", "FR", "RL"), both=False), "FL FR RL sets")

    def test_sets_with_different_laps_behind_them_are_each_said(self):
        # 195 minutes on 3 sets: all four new on lap 42, the fronts after 21 laps, the rears after
        # 42 (kept at lap 21). Never one range across both ("the sets do 21 to 43 laps").
        a = raceday.plan_race(spa(), {"minutes": 195, "tyre_sets": 3})["plans"][0]
        self.assertTrue(a["ok"], a["reasons"])
        self.assertEqual((a["stop_laps"], a["tyres"]), ([21, 42, 63], [["FL", "FR"], list(raceday.WHEELS), ["FL", "FR"]]))
        self.assertEqual(a["placed"], ["Lap 21: both front sets do 21 laps",
                                       "Lap 42: front sets do 21 laps, rear sets do 42 to 43 laps",
                                       "Lap 63: both front sets do 21 to 22 laps"])
        self.assertEqual(raceday.why_lines(a["placed"][1]), ["Lap 42: front sets do 21 laps", "rear sets do 42 to 43 laps"])
        self.assertNotIn("21 to 43", " ".join(a["placed"]))

    def test_every_corner_new_or_kept_and_the_first_stint_too_has_the_room(self):
        car = raceplan._car(raceplan.figures(car_entry=entry()))
        fr = [0.0, 3.0, 0.0, 0.0]                         # (the front right only: 3% a lap)
        # The first stint: the formation lap and 24 laps, 75% worn at the stop, the limit itself.
        # Inside it with no room, not with the 2 laps.
        runs = [24.0, 5.0]
        self.assertIsNotNone(raceday._pick(car, fr, [1.0] * 4, runs, raceday.OPTIONS, car.limit, None))
        self.assertIsNone(raceday._pick(car, fr, [1.0] * 4, runs, raceday.OPTIONS, car.limit, None,
                                        room=raceday.STOP_ROOM_LAPS))
        # A corner fitted new at a stop: 24 laps to the next, 72% worn there, 78% two laps late.
        runs = [10.0, 24.0, 4.0]
        self.assertIsNotNone(raceday._pick(car, fr, [0.0] * 4, runs, raceday.OPTIONS, car.limit, None))
        self.assertIsNone(raceday._pick(car, fr, [0.0] * 4, runs, raceday.OPTIONS, car.limit, None,
                                        room=raceday.STOP_ROOM_LAPS))

    def test_a_lap_looked_at_strictly_fails_as_the_full_check_does(self):
        # _place looks at each lap with no relaxed tyres (quicker): a lap whose tyres cannot keep the
        # room fails at once, as the full check fails it.
        s, _ = raceday._setup(spa(), raceday.rules({"minutes": 60}))
        late = raceday._work(s, [24], strict=True)
        self.assertEqual((late["ok"], late.get("stops")), (False, None))
        self.assertFalse(raceday._work(s, [24])["ok"])
        self.assertEqual(raceday._work(s, [13], strict=True), raceday._work(s, [13]))

    def test_a_long_race_has_the_stops_its_tyres_need(self):
        # 12 hours at Spa: 314 laps, the fuel 10 stops, the front right's sets 23 laps each with the
        # room: 13 stops at the least, more than the fuel's fewest and 2. Plan A passes with them,
        # and the checker takes up to 2 more than that.
        race = {"minutes": 720}
        s, _ = raceday._setup(spa(), raceday.rules(race))
        self.assertEqual((s.total, raceday._fewest(s), raceday._tyre_fewest(s)), (314, 10, 13))
        self.assertEqual(raceday._counts(s, 10), [(10, 12), (13, 15)])
        got = raceday.plan_race(spa(), race)
        a = got["plans"][0]
        self.assertTrue(a["ok"], a["reasons"])
        self.assertGreaterEqual(a["stop_count"], 13)
        self.assertEqual(got["recommended"], "A")
        rates = [x["v"] for x in (spa()["fig"][n] for n in raceplan.CORNER_FIGURES)]
        for s_ in a["stops"]:
            for c, rate in zip(raceday.WHEELS, rates):
                self.assertLessEqual(s_["wear"][c] + raceday.STOP_ROOM_LAPS * rate, LIMIT_WORN + 0.06)
        again = raceday.check(spa(), race, stop_laps=a["stop_laps"], tyres=a["tyres"])
        self.assertTrue(again["ok"], again["reasons"])
        laps = raceday.add_stop(spa(), race, raceday.add_stop(spa(), race, a["stop_laps"]))
        self.assertIsNotNone(laps)
        self.assertIsNone(raceday.add_stop(spa(), race, laps))
        # A short race starts at the fuel's fewest as before; no wear figure, no tyre count.
        s, _ = raceday._setup(spa(), raceday.rules({"minutes": 60}))
        self.assertEqual(raceday._counts(s, 1), [(1, 3)])
        s, _ = raceday._setup(entry(corners=None), raceday.rules({"minutes": 720}))
        self.assertEqual(raceday._tyre_fewest(s), 0)

    def test_the_flag_line_says_which_tyres_are_new_since_the_last_stop(self):
        left = {"FL": 92, "FR": 91, "RL": 61, "RR": 55}
        self.assertEqual(raceday.flag_text(left, ["FL", "FR"]), "Flag: new fronts FL 92% FR 91% · rears RL 61% RR 55%")
        self.assertEqual(raceday.flag_text(left, ["RL", "RR"]), "Flag: new rears RL 61% RR 55% · fronts FL 92% FR 91%")
        self.assertEqual(raceday.flag_text(left, ["FR"]), "Flag: new front right FR 91% · kept FL 92% RL 61% RR 55%")
        self.assertEqual(raceday.flag_text(left, raceday.WHEELS), "Flag: all four new FL 92% FR 91% RL 61% RR 55%")
        self.assertEqual(raceday.flag_text(left, ()), "Flag: tyres left FL 92% FR 91% RL 61% RR 55%")
        self.assertEqual(raceday.flag_text({"worst": 57}, raceday.WHEELS), "Flag: new tyres 57% left (worst tyre)")
        self.assertEqual(raceday.flag_text({"worst": 57}, ()), "Flag: tyres 57% left (worst tyre)")
        for none in (None, {"worst": None}, {"FL": None, "FR": None, "RL": None, "RR": None}):
            self.assertEqual(raceday.flag_text(none, ["FL"]), "")
        # A plan with no stop: nothing new.
        got = raceday.plan_race(entry(corners=(0.5, 0.6, 0.4, 0.4)), {"minutes": 20})["plans"][0]
        self.assertEqual((got["flag"]["new"], got["placed"]), ([], []))
        self.assertTrue(got["flag"]["text"].startswith("Flag: tyres left FL "))


class RaceCornersTests(unittest.TestCase):
    """The tyres of a plan re-worked in the race (raceday.race_corners): the plan's corners kept where
    they still hold, else worked again from the wear now by the rule the plans before the race use."""
    FIG = {"fuel_per_lap": 2.87, "capacity_l": 110.0, "energy_per_lap": 3.24, "lap_s": 124.0}
    # 10 laps on now, the fronts wearing three times the rears: stops after 8 and 20 more laps, 12 to the flag.
    RUNS = [8.0, 12.0, 12.0]
    TREAD = [70.0, 72.0, 90.0, 91.0]
    RATES = [3.0, 2.8, 1.0, 0.9]

    def got(self, **kw):
        args = dict(runs=self.RUNS, tread=self.TREAD, rates=self.RATES)
        args.update(kw)
        return raceday.race_corners(self.FIG, **args)

    def test_the_plans_corners_are_kept_while_they_hold(self):
        keep = [["FL", "FR"], ["FL", "FR"]]
        got = self.got(keep=keep)
        self.assertEqual((got["corners"], got["kept"], got["risk"]), ([("FL", "FR"), ("FL", "FR")], True, False))

    def test_corners_that_no_longer_hold_are_worked_again_from_the_wear_now(self):
        # The rears only at the first stop: the fronts would be far past the limit before the second.
        got = self.got(keep=[["RL", "RR"], []])
        self.assertFalse(got["kept"])
        self.assertFalse(got["risk"])
        for c in got["corners"]:
            self.assertIn(frozenset(c), {frozenset(o) for o in raceday.OPTIONS})
        self.assertTrue({"FL", "FR"} <= set(got["corners"][0]), got["corners"])
        # As many new tyres as there are, no more: with two only, the fronts once.
        two = self.got(keep=[["RL", "RR"], []], tyres_left=2)
        self.assertEqual(two["corners"], [("FL", "FR"), ()])
        # A plan whose corners need more new tyres than there are is not kept.
        self.assertFalse(self.got(keep=[["FL", "FR"], ["FL", "FR"]], tyres_left=2)["kept"])

    def test_more_stops_than_planned_with_corners_are_all_four_or_none(self):
        runs = [3.0] * (raceday.PARTIAL_MAX_STOPS + 2)
        got = raceday.race_corners(self.FIG, runs=runs, tread=self.TREAD, rates=self.RATES)
        self.assertTrue(all(len(c) in (0, 4) for c in got["corners"]))

    def test_nothing_to_work_on(self):
        for kw in ({"runs": [10.0]}, {"tread": [70.0, None, 90.0, 91.0]}, {"rates": [1.0] * 3}, {"runs": "x"},
                   {"tread": None}):
            with self.subTest(kw=kw):
                self.assertIsNone(self.got(**kw))
        self.assertIsNone(raceday.race_corners({"lap_s": 124.0}, runs=self.RUNS, tread=self.TREAD, rates=self.RATES))


class CheckTests(unittest.TestCase):
    RACE = {"minutes": 60, "tyre_sets": 3}

    def test_a_stop_too_far_for_the_start_energy_says_the_latest_lap(self):
        got = raceday.check(entry(), self.RACE, stop_laps=[25], tyres=[True], start_energy_pct=50)
        self.assertFalse(got["ok"])
        m = re.fullmatch(r"Lap 25 is too far on 50% energy: latest lap is (\d+)\.", got["reasons"][0])
        self.assertIsNotNone(m, got["reasons"])
        latest = int(m.group(1))
        ok = raceday.check(entry(), self.RACE, stop_laps=[latest], tyres=[True], start_energy_pct=50)
        self.assertFalse([r for r in ok.get("reasons", []) if r.startswith("Lap ")], ok["reasons"])
        self.assertEqual(ok["start"]["energy_pct"], 50)                    # held as given
        over = raceday.check(entry(), self.RACE, stop_laps=[latest + 1], tyres=[True], start_energy_pct=50)
        self.assertTrue(over["reasons"][0].startswith(f"Lap {latest + 1} is too far"))
        litres = raceday.check(entry(litres=True), self.RACE, stop_laps=[29], tyres=[True], start_fuel_l=40)
        self.assertRegex(litres["reasons"][0], r"^Lap 29 is too far on 40 litres: latest lap is \d+\.$")

    def test_a_race_with_no_stop_passes_with_its_own_start_load_held(self):
        # A saved no-stop plan is checked again with its start held: the load plan_race sized must pass,
        # and a percent (or litres for a lap) less must not.
        for car, key, less in ((entry(), "energy_pct", 1), (entry(litres=True), "fuel_l", 2.87)):
            for minutes, form in ((20, 0), (30, 1), (30, 3), (35, 1)):
                race = {"minutes": minutes, "formation_laps": form}
                a = raceday.plan_race(car, race)["plans"][0]
                self.assertEqual(a["stop_laps"], [], (key, minutes, form))
                kw = "start_energy_pct" if key == "energy_pct" else "start_fuel_l"
                held = raceday.check(car, race, stop_laps=[], tyres=a["tyres"], **{kw: a["start"][key]})
                self.assertTrue(held["ok"], (key, minutes, form, held["reasons"]))
                self.assertEqual(held["start"], a["start"])
                short = raceday.check(car, race, stop_laps=[], tyres=a["tyres"], **{kw: a["start"][key] - less})
                self.assertFalse(short["ok"], (key, minutes, form))
                self.assertIn("No stop: the start load does not reach the flag with 2 laps room.", short["reasons"])

    def test_a_later_stop_too_far_on_a_full_load(self):
        got = raceday.check(entry(), {"minutes": 120}, stop_laps=[10, 50], tyres=[True, True])
        self.assertRegex(got["reasons"][0], r"^Box lap 50 is too far from box lap 10 on a full load: latest lap is \d+\.$")

    def test_a_corner_past_the_limit_is_said_and_the_tyres_are_never_swapped(self):
        got = raceday.check(entry(), self.RACE, stop_laps=[15], tyres=[[]])
        self.assertFalse(got["ok"])
        self.assertIn("Front right 7% left at the flag: limit 25% left.", got["reasons"])
        self.assertEqual(got["tyres"], [[]])                                # kept as given: refused, not swapped
        self.assertEqual(got["stops"][0]["tyres"], "Keep These Tyres")
        fronts = raceday.check(entry(), self.RACE, stop_laps=[15], tyres=[["FL", "FR"]])
        self.assertTrue(fronts["ok"], fronts["reasons"])
        self.assertEqual(fronts["stops"][0]["tyres"], "Front Mediums. Keep Rears.")

    def test_the_race_two_laps_longer_is_checked_too(self):
        e = entry(corners=(1.0, 3.5, 1.0, 1.0))
        got = raceday.check(e, {"laps": 20, "formation_laps": 0}, stop_laps=[])
        self.assertEqual(got["flag"]["wear"]["FR"], 70.0)
        self.assertEqual(got["reasons"], ["Front right 23% left at the flag if the race runs 2 laps longer: limit 25% left."])

    def test_tyre_changes_that_are_not_in_the_wording_are_refused(self):
        for pick in (["FL", "FR", "RL"], ["FL", "RR"], ["XX"]):
            got = raceday.check(entry(), self.RACE, stop_laps=[15], tyres=[pick])
            self.assertFalse(got["ok"])
            self.assertTrue(got["reasons"][0].startswith("Stop 1: "), got["reasons"])
            self.assertIn("is not one of the tyre changes", got["reasons"][0])

    def test_box_laps_the_race_does_not_allow(self):
        cases = {(2,): "Box lap 2 is too early: no stop before lap 3.",
                 (30,): "Box lap 30 is on or after the last lap (30): no stop there.",
                 (12, 12): "Two stops on lap 12.", (14, 12): "The box laps must be in order."}
        for laps, words in cases.items():
            self.assertIn(words, raceday.check(entry(), self.RACE, stop_laps=list(laps))["reasons"], laps)
        self.assertEqual(raceday.check(entry(), self.RACE, stop_laps=[1.5])["reasons"], ["The box laps must be whole laps."])

    def test_from_the_fewest_stops_to_two_more(self):
        self.assertEqual(raceday.check(entry(), self.RACE, stop_laps=[])["reasons"][0], "This race needs at least 1 stop.")
        got = raceday.check(entry(), self.RACE, stop_laps=[5, 10, 15, 20])
        self.assertEqual(got["reasons"][0], "At most 3 stops: the fewest the race needs and 2 more.")
        self.assertTrue(raceday.check(entry(), self.RACE, stop_laps=[8, 16, 23])["ok"])

    def test_more_new_tyres_than_the_sets_give(self):
        got = raceday.check(entry(), {"minutes": 60, "tyre_sets": 2}, stop_laps=[10, 20], tyres=[True, True])
        self.assertIn("Needs 3 sets of tyres, you have 2.", got["reasons"])
        got = raceday.check(entry(), {"minutes": 60, "tyre_sets": 2}, stop_laps=[10, 20], tyres=[True, ["FL", "FR"]])
        self.assertIn("Needs 6 new tyres, you have 4 (2 sets with the one you start on).", got["reasons"])

    def test_add_move_and_remove_a_stop(self):
        self.assertEqual(raceday.move_stop([10, 20], 1, 2), [10, 22])
        self.assertEqual(raceday.move_stop([10, 20], 5, 2), [10, 20])
        more = raceday.add_stop(entry(), self.RACE, [15])
        self.assertEqual(len(more), 2)
        self.assertTrue(raceday.check(entry(), self.RACE, stop_laps=more)["ok"])
        self.assertEqual(len(raceday.remove_stop(entry(), self.RACE, more)), 1)
        self.assertIsNone(raceday.remove_stop(entry(), self.RACE, [15]))               # fewer than the race needs
        self.assertIsNone(raceday.add_stop(entry(), self.RACE, [5, 10, 15]))           # more than two over


class WetFillTests(unittest.TestCase):
    def test_each_stop_has_an_estimated_wet_fill_without_wet_figures(self):
        got = raceday.plan_race(entry(), {"minutes": 60, "tyre_sets": 3})
        for p in got["plans"]:
            for i, s in enumerate(p["stops"]):
                wet = s["wet"]
                self.assertEqual((wet["tyres"], wet["estimate"]), ("All New Wets", True))
                self.assertEqual(list(wet)[:4], ["energy_pct", "energy_laps", "fuel_ratio", "fuel_l"])
                dry_laps = (p["stop_laps"][i + 1] if i + 1 < len(p["stop_laps"]) else got["race_laps"]) - s["lap"]
                self.assertLessEqual(wet["laps"], dry_laps)                  # slower laps: never more of them
        a = got["plans"][0]
        last = a["stops"][-1]
        # 60 minutes: the time left at the box lap on the dry lap, over wet laps 10% slower.
        left = 3600.0 - last["lap"] * 124.0
        self.assertEqual(last["wet"]["laps"], min(30 - last["lap"], int(left // (124.0 * raceday.WET_LAP_FACTOR)) + 1))

    def test_wet_figures_make_it_no_estimate(self):
        wet = entry(corners=(4.0, 4.2, 3.0, 3.1), lap_s=140.0)
        wet["kind"] = "wet"
        wet["fig"]["fuel_per_lap"] = f(2.4)
        wet["fig"]["energy_per_lap"] = f(2.7)
        got = raceday.plan_race(entry(), {"minutes": 60}, wet_entry=wet)
        s = got["plans"][0]["stops"][0]
        self.assertFalse(s["wet"]["estimate"])
        self.assertLess(s["wet"]["energy_pct"], s["energy_pct"] + 1)

    def test_a_plan_from_wet_practice_has_its_own_figures_as_the_wet_ones(self):
        wet = entry(lap_s=140.0)
        wet["kind"] = "wet"
        got = raceday.plan_race(wet, {"minutes": 60})
        self.assertTrue(got["ok"], got["why"])
        self.assertTrue(all(s["wet"]["estimate"] is False for p in got["plans"] for s in p["stops"]))
        self.assertTrue(all(s["wet"]["estimate"] for p in raceday.plan_race(entry(), {"minutes": 60})["plans"]
                            for s in p["stops"]))

    def test_on_the_same_figures_and_laps_the_wet_fill_is_the_stops_own_fill(self):
        # Shown beside the dry fill, the "if wet" fill must never read higher on the same burn over the
        # same laps: it carries the room the plan's own fill carries, to the next stop and to the flag
        # (the last stop too: the margin and the finish margin, the energy rounded as that fill's is).
        keys = ("energy_pct", "fuel_ratio", "fuel_l")
        for litres in (False, True):
            for race in ({"minutes": 60}, {"minutes": 120}, {"minutes": 180}, {"laps": 30}, {"laps": 45}):
                own = entry(litres=litres)
                own["kind"] = "wet"                               # a plan from wet practice: its own figures
                for e, label in ((own, "wet practice"), (entry(litres=litres), "estimate")):
                    if label == "estimate" and "laps" not in race:
                        continue                                  # (timed: fewer, slower wet laps to the flag)
                    got = raceday.plan_race(e, race)
                    self.assertTrue(got["ok"], got["why"])
                    for p in got["plans"]:
                        for s in p["stops"]:
                            with self.subTest(litres=litres, race=race, kind=label, plan=p["letter"], stop=s["n"]):
                                if not litres:
                                    self.assertEqual({k: s["wet"][k] for k in keys}, {k: s[k] for k in keys})
                                else:     # (a litres car's fill is rounded to 0.1 L by two different sums)
                                    self.assertIsNone(s["wet"]["energy_pct"])
                                    self.assertAlmostEqual(s["wet"]["fuel_l"], s["fuel_l"], delta=0.1 + 1e-9)
        # In a timed race on the estimate the last stint's wet laps are fewer: its fill no higher.
        for p in raceday.plan_race(entry(), {"minutes": 60})["plans"]:
            last = p["stops"][-1]
            self.assertLessEqual(last["wet"]["energy_pct"], last["energy_pct"])

    def test_the_wet_fill_in_one_line(self):
        wet = raceday.plan_race(entry(), {"minutes": 60})["plans"][0]["stops"][0]["wet"]
        self.assertEqual(raceday.wet_text(wet), f"If wet: {raceday.fuel_text(wet)} (estimate)")
        self.assertEqual(raceday.wet_text(dict(wet, estimate=False)), f"If wet: {raceday.fuel_text(wet)}")
        self.assertEqual(raceday.wet_text(None), "")

    def test_no_wet_fill_for_a_car_without_wets_or_a_race_without_them(self):
        for e, race in ((entry(tyres=("Medium",)), {"minutes": 60}), (entry(), {"minutes": 60, "wets": False})):
            got = raceday.plan_race(e, race)
            self.assertTrue(all(s["wet"] is None for p in got["plans"] for s in p["stops"]))


class WordsTests(unittest.TestCase):
    def test_the_card_lines(self):
        self.assertEqual(raceday.fuel_text({"energy_pct": 50, "energy_laps": 10.4, "fuel_ratio": 0.92, "fuel_l": 46.0}),
                         "Energy 50% · 10 laps · Ratio 0.92 · 46 L")
        self.assertEqual(raceday.fuel_text({"energy_pct": None, "fuel_l": 60.0, "fuel_laps": 22.3}), "60 L · 22 laps")
        # The tyres as % left, a new tyre 100% (the wear given is % worn): never a worn figure.
        self.assertEqual(raceday.wear_text({"FL": 41.2, "FR": 43.0, "RL": 30.0, "RR": 31.4}),
                         "Tyres left: FL 59%  FR 57%  RL 70%  RR 69%")
        self.assertEqual(raceday.wear_text({"worst": 43.0}), "Tyres 57% left (worst tyre)")
        self.assertEqual(raceday.wear_text({"FL": 8.4, "FR": 9.0, "RL": None, "RR": 5.0}),
                         "Tyres left: FL 92%  FR 91%  RL -  RR 95%")
        self.assertEqual(raceday.wear_text({"worst": None}), "")
        self.assertEqual(raceday.fuel_text(None), "")


class ModuleTests(unittest.TestCase):
    def test_it_is_pure_sums_with_nothing_of_the_engineer_server_or_network_in_it(self):
        tree = ast.parse((ROOT / "race_engineer" / "raceday.py").read_text(encoding="utf-8"))
        ours, others = set(), set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                (ours if node.level else others).update([node.module] if node.module else [a.name for a in node.names])
            elif isinstance(node, ast.Import):
                others.update(a.name for a in node.names)
        # (pitcalls and weather for the tyre words and kinds only, loaded when first used)
        self.assertEqual(ours, {"plans", "raceplan", "pitcalls", "weather", "tyreleft"})
        self.assertEqual(others, {"__future__", "math", "dataclasses", "functools"})

    def test_no_plan_counts_on_a_safety_car_or_a_full_course_yellow(self):
        got = raceday.plan_race(entry(), {"minutes": 60})
        text = repr(got).lower()
        for word in ("safety car", "full course", "fcy", "yellow"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
