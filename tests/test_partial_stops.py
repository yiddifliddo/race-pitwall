"""The race follows a saved plan's partial stops: a stop the Race Day Brief planned for some corners
only ("Front Mediums. Keep Rears.", one side, one tyre) is called in the race as the brief says it.

The saved plan's corners go through raceday.executed (the race plan file keeps them, "tyre_corners")
to the Engineer (set_baseline) and from there into every stop the race plan gives (plans.fixed_plan's
"corners"), so the countdown at 5, 3 and 1 laps, the box call, the late "Box, box." reminder, the
repeat key (the countdown card's words) and Main's stop box all say the same tyres. Tyres are counted
four to a set (a stop for the fronts is half a set). When the plan is re-worked in the race (a missed
stop, fewer stops, the weather) the plan's corners are kept where they still hold, else worked again
from the wear now by the rule the plans before the race use (raceday.race_corners). A stop for wets
is always "All New Wets".

Driven with the simulator, whose driver obeys Engineer.orders (and fits only the corners a stop
says): the Hypercar of test_baseline, about 104 s a lap, in a race that ends at the clock. No server,
no sound, no file, no network.
"""
from __future__ import annotations

import sys
import unittest
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from race_engineer import raceday, raceplan  # noqa: E402
from race_engineer.simulator import TYRE_WEAR  # noqa: E402
from test_baseline import changes, drive, stay_out  # noqa: E402
from test_race_brief import saved  # noqa: E402

FRONTS = "Front Mediums. Keep Rears."
SIM_FIG = {"lap_s": 104.0, "fuel_per_lap": 3.6, "capacity_l": 90.0}


def race_plan(tyres, *, stop_laps=(9, 22), wear=TYRE_WEAR, shape="short_first", fade=None) -> dict:
    """A plan saved in the Race Day Brief (savedplans' form) for the simulated race, as the race is
    given it: raceday.executed, the race plan file's clean, then what the server hands the Engineer
    (server._offer_plan). `fade`: the plan's fade_s_per_lap (None: the assumed one)."""
    fig = dict(SIM_FIG, wear_per_lap=max(wear), corners=list(wear))
    if fade is not None:
        fig["fade_s_per_lap"] = fade
    x = raceplan.clean(raceday.executed(saved(fig, {"fuel_l": 90.0}, stop_laps=stop_laps, tyres=tyres,
                                              game="sim", shape=shape)))
    given = {"key": "raceplan", "name": x["title"], "shape": x["shape"], "stop_laps": x["stop_laps"],
             "new_tyres": x["new_tyres"], "start": x["start"], "fig": x["fig"], "timed": True, "kind": x["kind"]}
    for k in ("tyre_corners", "corner_wear"):
        if x.get(k) is not None:
            given[k] = x[k]
    return given


def wearing(wear):
    """tune(): the player's tyres wear this much a lap, FL FR RL RR."""
    def tune(sim):
        if sim.player.wear != list(wear):
            sim.player.wear = list(wear)
    return tune


@lru_cache(maxsize=None)
def run(name: str) -> dict:
    """The simulated races the tests read, each run once. Each also keeps, for every update, the
    player's tread and the tyres counted (`seen`)."""
    seen = []

    def each(eng, state):
        seen.append({"lap": state["player"]["lap"], "tread": list(eng.tyres.tread or []),
                     "fitted": eng.tyres.tyres_fitted, "sets_left": eng.tyres.sets_left,
                     "countdown": (state["next_stop"] or {}).get("countdown")})

    if name == "fronts":                     # "Front Mediums. Keep Rears." on lap 9, nothing on lap 22
        got = drive(race_plan((("FL", "FR"), ())), until_lap=12, each=each)
    elif name == "fronts, missed":           # ... and the driver stays out on lap 9
        got = drive(race_plan((("FL", "FR"), ())), until_lap=13, each=each, obey=stay_out(9))
    elif name == "rears, fronts wearing":    # the rears on lap 9, the fronts wearing 3% a lap: missed
        wear = (3.0, 3.0, 1.0, 1.0)
        got = drive(race_plan((("RL", "RR"), ()), wear=wear), until_lap=26, each=each, obey=stay_out(9),
                    tune=wearing(wear))
    elif name == "rears, fronts wearing, little fade":   # as above, old tyres lose little time a lap
        wear = (3.0, 3.0, 1.0, 1.0)
        got = drive(race_plan((("RL", "RR"), ()), wear=wear, fade=0.002), until_lap=26, each=each,
                    obey=stay_out(9), tune=wearing(wear))
    elif name == "fronts twice, one set":    # the fronts on laps 9 and 22, four new tyres in all
        def one_set(eng):
            eng.tyres.allocation = 2         # (the set the car starts on and one more)
        got = drive(race_plan((("FL", "FR"), ("FL", "FR"))), until_lap=23, each=each, prepare=one_set)
    elif name == "one side":
        got = drive(race_plan((("FL", "RL"), ())), until_lap=10, each=each)
    elif name == "rain":                     # heavy rain from minute 10, the plan's fronts on lap 12
        got = drive(race_plan((("FL", "FR"), ()), stop_laps=(12, 23), shape="even"), seed=7, until_lap=14,
                    advise=True, each=each,
                    sim_kw={"weather": "rain-at:10:0.9", "follow_calls": True, "exact_pits": True})
    else:
        raise KeyError(name)
    got["seen"] = seen
    return got


def said_on(r, laps) -> list:
    return [w for lap, w in r["said"] if lap in laps]


class TheCallsSayTheSavedPlansTyresTests(unittest.TestCase):
    def setUp(self):
        self.r = run("fronts")

    def test_the_countdown_and_the_box_call_say_front_mediums_keep_rears(self):
        calls = [(lap, w) for lap, w in self.r["said"] if w.startswith(("Box in", "Box next lap", "Box this lap"))
                 and lap <= 9]
        self.assertEqual([lap for lap, _ in calls], [4, 6, 8, 9])
        self.assertEqual([w.split(".")[0] for _, w in calls], ["Box in 5 laps", "Box in 3 laps", "Box next lap",
                                                               "Box this lap"])
        for _, w in calls:
            self.assertTrue(w.endswith(FRONTS), w)
        # Never "All New Mediums" for that stop, in any call.
        self.assertFalse([w for w in said_on(self.r, range(1, 10)) if "All New" in w])

    def test_the_box_box_reminder_never_says_all_new(self):
        late = [w for _, w in self.r["said"] if w.startswith("Box, box.")]
        self.assertTrue(late)
        self.assertFalse([w for w in late if "All New" in w])

    def test_mains_stop_box_and_the_repeat_key_say_it(self):
        boxes = [s["countdown"] for s in self.r["seen"] if s["countdown"] and 4 <= s["lap"] <= 9]
        self.assertTrue(boxes)
        for c in boxes:
            self.assertEqual(c["tyres"] + ".", FRONTS)             # Main's stop box (pitcalls.StopBox)
            self.assertTrue(c["words"].endswith(FRONTS), c)        # the repeat key (server.stop_words)

    def test_the_stop_fits_the_fronts_only_and_counts_half_a_set(self):
        stop = self.r["stops"][0]
        self.assertEqual((stop["lap"], stop["take"]["corners"], stop["take"]["new_tyres"]), (9, ["FL", "FR"], True))
        after = [s for s in self.r["seen"] if s["lap"] == 11][-1]   # (a lap and more on them)
        self.assertGreater(min(after["tread"][:2]), 95.0)            # new fronts
        self.assertLess(max(after["tread"][2:]), 90.0)               # the rears kept
        self.assertEqual(after["fitted"], 2)

    def test_the_next_stop_keeps_these_tyres_as_the_plan_has_it(self):
        later = [w for lap, w in self.r["said"] if lap >= 10 and w.startswith("Box")]
        self.assertFalse([w for w in later if FRONTS in w or "All New" in w])


class HalfASetTests(unittest.TestCase):
    def test_two_new_tyres_left_are_enough_for_the_fronts(self):
        # One new set for the race: the fronts on lap 9 leave two new tyres, half a set. The whole sets
        # left say none, but the plan's second "Front Mediums. Keep Rears." is still made as planned.
        r = run("fronts twice, one set")
        after = [s for s in r["seen"] if 12 <= s["lap"] <= 21]
        self.assertTrue(after)
        self.assertEqual({(s["fitted"], s["sets_left"]) for s in after}, {(2, 0)})
        calls = [(lap, w) for lap, w in r["said"] if w.startswith(("Box in", "Box next lap", "Box this lap"))
                 and 17 <= lap <= 22]
        self.assertEqual([lap for lap, _ in calls], [17, 19, 21, 22])
        for _, w in calls:
            self.assertTrue(w.endswith(FRONTS), w)
        self.assertEqual([(s["lap"], s["take"]["corners"]) for s in r["stops"]], [(9, ["FL", "FR"]), (22, ["FL", "FR"])])


class OneSideTests(unittest.TestCase):
    def test_left_mediums_keep_rights(self):
        r = run("one side")
        calls = [w for lap, w in r["said"] if w.startswith(("Box in", "Box next lap", "Box this lap"))]
        self.assertTrue(calls)
        for w in calls:
            self.assertTrue(w.endswith("Left Mediums. Keep Rights."), w)
        self.assertEqual(r["stops"][0]["take"]["corners"], ["FL", "RL"])


class ReWorkedInTheRaceTests(unittest.TestCase):
    def test_a_missed_stop_keeps_the_plans_corners_where_they_still_hold(self):
        r = run("fronts, missed")
        ch, = changes(r["rows"])
        self.assertEqual((ch["from"], ch["why"]), ([9, 22], "Missed the stop planned for lap 9."))
        told = [w for _, w in r["said"] if w.startswith("Plan changed")]
        self.assertEqual(len(told), 1)
        self.assertTrue(told[0].endswith(FRONTS), told)
        self.assertEqual(r["stops"][0]["take"]["corners"], ["FL", "FR"])

    def test_corners_that_no_longer_hold_are_worked_again_from_the_wear_now(self):
        # The plan changes the rears, but the fronts wear three times as fast. As soon as their
        # measured wear says they will not last to the flag (lap 4), the corners are worked again from
        # the wear (the rears kept at lap 9, the fronts at lap 22: "The tyres will not last to the
        # finish."); after the missed stop again, and no corner goes past the limit.
        r = run("rears, fronts wearing")
        self.assertEqual([c["why"] for c in changes(r["rows"])],
                         ["The tyres will not last to the finish.", "Missed the stop planned for lap 9."])
        self.assertFalse([w for lap, w in r["said"] if lap >= 4 and "Rear Mediums. Keep Fronts." in w])
        told = [w for lap, w in r["said"] if lap >= 10 and w.startswith(("Plan changed", "Box"))]
        self.assertTrue(told)
        self.assertFalse([w for w in told if "Rear Mediums. Keep Fronts." in w])
        self.assertGreaterEqual(min(min(s["tread"]) for s in r["seen"] if s["tread"]), raceplan.TYRE_LIMIT_PCT)
        fronts_new = [s for s in r["stops"] if s["take"] and s["take"]["new_tyres"]
                      and set(s["take"].get("corners") or raceday.WHEELS) >= {"FL", "FR"}]
        self.assertTrue(fronts_new, r["stops"])

    def test_the_corners_worked_again_are_a_part_change_when_that_is_quicker(self):
        # As above, but old tyres lose little time a lap: by the brief's own rule the fronts alone are
        # quicker than all four, so the stop re-worked from the wear says "Front Mediums. Keep Rears."
        # (never the plan's rears, never a new set by default).
        r = run("rears, fronts wearing, little fade")
        self.assertEqual([c["why"] for c in changes(r["rows"])],
                         ["The tyres will not last to the finish.", "Missed the stop planned for lap 9."])
        calls = [w for lap, w in r["said"] if lap >= 19 and w.startswith(("Box in", "Box next lap", "Box this lap"))]
        self.assertTrue(calls)
        for w in calls:
            self.assertTrue(w.endswith(FRONTS), w)
        self.assertEqual([(s["lap"], (s["take"] or {}).get("corners")) for s in r["stops"]], [(11, None), (24, ["FL", "FR"])])
        self.assertGreaterEqual(min(min(s["tread"]) for s in r["seen"] if s["tread"]), raceplan.TYRE_LIMIT_PCT)

    def test_a_stop_for_wets_is_always_all_new_wets(self):
        r = run("rain")
        wets = [(lap, w) for lap, w in r["said"] if w.startswith("Box for wets.")]
        self.assertEqual([lap for lap, _ in wets], [10])
        self.assertIn("All New Wets.", wets[0][1])
        self.assertFalse([w for lap, w in r["said"] if lap >= 10 and (FRONTS in w or "Front Wets" in w)])
        for row in r["rows"]:
            take = (row["guide"] or {}).get("take") or {}
            if row["lap"] >= 10 and take.get("compound_change"):
                self.assertNotIn("corners", take)


if __name__ == "__main__":
    unittest.main()
