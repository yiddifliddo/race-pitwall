"""Claude in the rain (Race Day Brief plan, phases 10 and 12, and section 8's decisions 3 and 4).

- Ask Bernie in the race (bernie.py): compares with the race plan followed, by its own name ("8 seconds
  quicker than your race plan, ELMS Super 60 Spa."); never names a tyre the car does not have (an Inter
  answer on a GT3 is refused and the calculated plan is said); a partial tyre change only in the fixed
  words ("Front Mediums. Keep Rears.", "Just Front Left."), never three tyres or two across the car.
- The rain check (claudecheck.RainCheck, engineer._rain_tick and _rain_apply): while it is wet Claude
  re-checks the race plan followed when it turns wet, every 5 laps, and on every Ask Bernie press, and
  the plan is adjusted only when the race engine can drive Claude's stops; the weather swing is said
  once by the compound's name. Only with the Claude link up and a key: without it nothing is asked and
  the calculated engine goes on as ever.
- Ask Bernie to check these plans (claudecheck.check_plans and the Race Day Brief's step 3): Claude's
  pick and why in words only; the plans are never changed; a failure says so.

Claude is always a fake here (a strategist whose ask_once answers from the test): never the network,
never a real key. No sound, no files outside temporary folders.
"""
from __future__ import annotations

import copy
import sys
import tempfile
import time
import unittest
from functools import lru_cache
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from race_engineer import bernie, claudecheck, raceday  # noqa: E402
from race_engineer.pitcalls import PitCalls, take_words  # noqa: E402
from race_engineer.strategist import Strategist  # noqa: E402
import test_baseline  # noqa: E402
from test_ask_bernie import GOOD, check, PLANS, RACE, Clock, FakeEngineer, SyncThread, calc, follow_for  # noqa: E402
from test_baseline import drive  # noqa: E402
from test_rain_plan import call_state  # noqa: E402

NAME = "ELMS Super 60 Spa"
GT3_TYRES = bernie.car_tyres(["Medium", "Wet"], "LMGT3")


class Link(Strategist):
    """A Claude link that is up with a key, and answers from the test: `answer(system, payload)` returns
    the JSON object Claude would (or raises). Nothing is sent anywhere."""

    def __init__(self, answer=None):
        super().__init__(enabled=False)
        self.enabled, self._client, self.state, self.credential = True, object(), "ready", "saved key"
        self.answer = answer or (lambda system, payload: {})
        self.asked: list = []

    def maybe_ask(self, summary, plans, trigger):            # the plan picker: not asked here
        pass

    def ask_once(self, system, schema, payload, timeout_s):
        self.asked.append((system, payload))
        return self.answer(system, payload)


def gt3(c):
    """A calculated Ask Bernie plan for a GT3 in Le Mans Ultimate (Medium and Wet only)."""
    c["ask"].update(tyre_kinds=GT3_TYRES["kinds"], tyre_list=GT3_TYRES["names"], tyre_name="Medium")
    return c


# -- Ask Bernie: the comparison and the tyres ------------------------------------------------------

class RacePlanCompareTests(unittest.TestCase):
    def test_compared_with_the_race_plan_by_its_name(self):
        race = dict(RACE)
        c = bernie.calc_plan(follow_for(race), race, plans=PLANS, recommended="A", locked=None,
                             race_plan={"name": NAME, "est_time_cost_s": 140.0})
        self.assertEqual(c["ask"]["compare"]["name"], "your race plan, ELMS Super 60 Spa")
        self.assertEqual(c["ask"]["compare"]["delta_s"], -18.0)            # 122 (new tyres) against 140
        # Claude's choices compared by the app's own sums: 18 s quicker, less the 2 s more they cost.
        words = bernie.plan_words(check(GOOD, c))
        self.assertIn("16 seconds quicker than your race plan, ELMS Super 60 Spa.", words)
        self.assertNotIn("plan A", words)
        # A plan the driver locked comes first; with no race plan, the recommended plan by its letter.
        locked = bernie.calc_plan(follow_for(race), race, plans=PLANS, recommended="A", locked={"key": "now"},
                                  race_plan={"name": NAME, "est_time_cost_s": 140.0})
        self.assertEqual(locked["ask"]["compare"]["name"], "plan B")
        self.assertEqual(calc()["ask"]["compare"]["name"], "plan A")


class TyreTests(unittest.TestCase):
    def test_what_the_car_has(self):
        self.assertEqual(bernie.car_tyres(["Medium", "Wet"]), {"kinds": ["dry", "wet"], "names": ["Medium", "Wet"]})
        self.assertEqual(bernie.car_tyres(None, "LMGT3"), {"kinds": ["dry", "wet"], "names": ["Medium", "Wet"]})
        self.assertEqual(bernie.car_tyres([], "Hypercar"), {"kinds": None, "names": None})
        kinds, names = GT3_TYRES["kinds"], GT3_TYRES["names"]
        for text, gone in (("Box for inters", "inters"), ("Intermediates now", "Intermediates"),
                           ("Fit softs", "softs"), ("Hards for the long stint", "Hards"),
                           ("All New Mediums", None), ("Box for wets", None), ("The track is wet", None), ("", None)):
            with self.subTest(text=text):
                self.assertEqual(bernie.missing_tyre(text, kinds, names), gone)
        self.assertIsNone(bernie.missing_tyre("Box for inters", None, None))     # not known: nothing refused
        # Words that are no tyre: a dry compound only as a tyre ("Softs", "soft tyres"), never "push
        # hard" or "a medium fuel load"; a multi-class race's "inter-class" traffic is no Inter.
        for text in ("Push hard on the out lap.", "Hard to pass in sector 2.", "A medium fuel load.",
                     "Watch the inter-class traffic.", "Soft on the throttle out of the hairpin."):
            with self.subTest(text=text):
                self.assertIsNone(bernie.missing_tyre(text, kinds, names))
        for text, gone in (("Soft tyres now", "Soft tyres"), ("the hard compound", "hard compound")):
            with self.subTest(text=text):
                self.assertEqual(bernie.missing_tyre(text, kinds, names), gone)
        # A compound field is the name alone: "Soft" on a GT3 is refused.
        self.assertEqual(bernie.missing_tyre("Soft", kinds, names, field=True), "Soft")
        self.assertIsNone(bernie.missing_tyre("Medium", kinds, names, field=True))
        self.assertEqual(bernie.missing_tyre("Box for wets", ["dry"], ["Medium"]), "wets")

    def test_an_inter_answer_on_a_gt3_is_refused(self):
        for bad in (dict(GOOD, corners=list(bernie.WHEELS), compound="inter"),
                    dict(GOOD, corners=list(bernie.WHEELS), compound="Intermediate"),
                    dict(GOOD, corners=list(bernie.WHEELS), compound="Soft"),
                    dict(GOOD, headline="Box next lap for inters")):
            with self.subTest(bad=bad), self.assertRaises(ValueError) as cm:
                check(bad, gt3(calc()))
            self.assertIn("tyre this car does not have", str(cm.exception))
        # Wets on a GT3 are fine; and with nothing known of the car nothing is refused.
        self.assertIn("All New Wets.", bernie.plan_words(
            check(dict(GOOD, corners=list(bernie.WHEELS), compound="wet"), gt3(calc()))))
        check(dict(GOOD, corners=list(bernie.WHEELS), compound="inter"), calc())
        # A headline that only says "hard" as a word is no tyre: it is used.
        plan = check(dict(GOOD, headline="Box next lap and push hard."), gt3(calc()))
        self.assertEqual(plan["ask"]["source"], "claude")

    def test_partial_changes_only_in_the_fixed_words(self):
        said = {("FL", "FR"): "Front Mediums. Keep Rears.", ("RL", "RR"): "Rear Mediums. Keep Fronts.",
                ("FL", "RL"): "Left Mediums. Keep Rights.", ("FR", "RR"): "Right Mediums. Keep Lefts.",
                ("FL",): "Just Front Left.", ("RR",): "Just Rear Right.", (): "Keep These Tyres.",
                bernie.WHEELS: "All New Mediums."}
        for corners, words in said.items():
            with self.subTest(corners=corners):
                plan = check(dict(GOOD, corners=list(corners)), gt3(calc()))
                self.assertIn(words, bernie.plan_words(plan))
                take = bernie.take_stop(calc()["stops"][0], plan["take_set"])
                self.assertIn(words, take_words(take, "Medium"))
        for corners in (["FL", "FR", "RL"], ["FL", "RR"], ["FR", "RL"]):
            with self.subTest(corners=corners), self.assertRaises(ValueError) as cm:
                check(dict(GOOD, corners=corners), gt3(calc()))
            self.assertIn("cannot say", str(cm.exception))

    def test_refused_the_calculated_plan_is_said(self):
        link = Link(lambda system, payload: dict(GOOD, corners=list(bernie.WHEELS), compound="Inter"))
        ask = bernie.AskBernie(on=True, strategist=link, clock=Clock(), thread=SyncThread)
        self.assertEqual(ask.press(), "ask")
        got = ask.tick(FakeEngineer(gt3(calc())))
        self.assertEqual(got["source"], "fallback")
        self.assertTrue(got["words"].startswith(bernie.FALLBACK_WORDS + " Box next lap."), got["words"])
        self.assertNotIn("Inter", got["words"])
        self.assertEqual(got["plan"]["ask"]["fuel_l"], 42.0)               # the app's own sums
        self.assertIn("tyre this car does not have", got["why"])


# -- the rain check, on its own ------------------------------------------------------------------------

CTX = {"lap": 6, "last_stop_lap": 25, "most_stops": 3, "kinds": ["dry", "wet"], "names": ["Medium", "Wet"],
       "no_fcy": True}
KEEP = {"keep": True, "stop_laps": [], "tyres": [], "swing": "none", "why": "It holds.", "watch": "Front right."}
MOVE = {"keep": False, "stop_laps": [11, 22], "tyres": ["keep", "auto"], "swing": "wetter",
        "why": "Box a lap early for the rain.", "watch": "The rain on sector 2."}


class CheckRainTests(unittest.TestCase):
    def test_a_good_answer(self):
        self.assertEqual(claudecheck.check_rain(KEEP, CTX)["keep"], True)
        got = claudecheck.check_rain(dict(MOVE, stop_laps=[11, 20]), CTX)
        self.assertEqual((got["laps"], got["tyres"], got["swing"]), ([11, 20], [False, None], "wetter"))

    def test_what_is_refused(self):
        for bad, why in ((dict(MOVE, stop_laps=[6, 20]), "under way"), (dict(MOVE, stop_laps=[11, 30]), "finish"),
                         (dict(MOVE, stop_laps=[20, 11]), "in order"), (dict(MOVE, tyres=["new"]), "one tyres entry"),
                         (dict(MOVE, stop_laps=[8, 10, 12, 14], tyres=["new"] * 4), "more than 3"),
                         (dict(MOVE, stop_laps=[11.5, 20]), "whole laps"),
                         (dict(MOVE, why="Box for inters at lap 11."), "tyre the car does not have"),
                         (dict(MOVE, why="Wait for the safety car."), "yellow"),
                         (dict(MOVE, why="Box under the yellow, it is cheap."), "yellow"),
                         ({"keep": True}, "missing")):
            with self.subTest(why=why), self.assertRaises(ValueError) as cm:
                claudecheck.check_rain(bad, CTX)
            self.assertIn(why, str(cm.exception))
        # A watch line that counts on a yellow or names a missing tyre is dropped, the answer kept.
        self.assertEqual(claudecheck.check_rain(dict(KEEP, watch="Inters if it gets heavier."), CTX)["watch"], "")
        # "Push hard" or "inter-class traffic" names no tyre: the answer stands.
        self.assertEqual(claudecheck.check_rain(dict(KEEP, why="Push hard while it is dry."), CTX)["why"],
                         "Push hard while it is dry.")
        self.assertEqual(claudecheck.check_rain(dict(KEEP, watch="The inter-class traffic."), CTX)["watch"],
                         "The inter-class traffic.")
        # Where the game has a full-course yellow (iRacing), a caution is Claude's to mention.
        self.assertEqual(claudecheck.check_rain(dict(KEEP, why="A caution would help."), dict(CTX, no_fcy=False))["why"],
                         "A caution would help.")

    def test_the_timing(self):
        rc = claudecheck.RainCheck(Link(), clock=Clock(), thread=SyncThread)
        self.assertIsNone(rc.due(3, False))                               # dry: nothing
        rc.press()
        self.assertIsNone(rc.due(3, False))                               # a press in the dry: nothing
        self.assertEqual(rc.due(4, True), "wet")                          # it turns wet
        rc.start(4, "wet", {}, CTX)
        self.assertIsNone(rc.due(5, True))                                # one at a time
        rc._job = None
        self.assertIsNone(rc.due(8, True))
        self.assertEqual(rc.due(9, True), "laps")                         # 5 laps after the last
        rc.press()
        self.assertEqual(rc.due(9, True), "press")                        # Ask Bernie pressed in the wet
        self.assertEqual(rc.due(12, False), "dry")                        # dried after a check: once more
        self.assertIsNone(rc.due(13, False))

    def test_an_answer_too_late_is_a_failure(self):
        clock = Clock()
        rc = claudecheck.RainCheck(Link(), clock=clock, thread=lambda **k: type("T", (), {"start": lambda s: None})())
        rc.start(4, "wet", {}, CTX)
        self.assertIsNone(rc.poll())
        clock.t += claudecheck.RAIN_WAIT_S + 1
        got = rc.poll()
        self.assertEqual((got["ok"], got["why"]), (False, "no answer in 30 s"))

    def test_the_swing_is_said_once_by_the_compounds_name(self):
        rc = claudecheck.RainCheck(Link())
        rc.swung("dry", "Mediums")
        st = rc.state(True, True, 10)
        self.assertEqual((st["swing_n"], st["swing_words"]), (1, "The track is drying: Mediums may be needed soon."))
        rc.swung("dry", "Mediums")
        self.assertEqual(rc.state(True, True, 10)["swing_n"], 1)          # the same swing again: nothing new
        calls, said = PitCalls(), []
        for i in range(16):                                               # 8 seconds of updates
            state = dict(call_state(t=100.0 + i / 2, stop_lap=None), rain_check=rc.state(True, True, 7))
            said += [str(c) for c in calls.update(state)]
        self.assertEqual(said.count("The track is drying: Mediums may be needed soon."), 1, said)
        self.assertFalse([w for w in said if "Slicks" in w or "slicks" in w])

    def test_no_flip_flop_on_a_check_with_no_swing(self):
        rc = claudecheck.RainCheck(Link())
        rc.swung("wet", "Wets")
        rc.swung(None)                                                    # a check with no swing between
        rc.swung("wet", "Wets")
        self.assertEqual(rc.state(True, True, 10)["swing_n"], 1)          # one shower, one line
        rc.swung(None, end=True)                                          # the check once it has dried
        rc.swung("wet", "Wets")                                           # the next shower: said again
        st = rc.state(True, True, 20)
        self.assertEqual((st["swing_n"], st["swing_words"]), (2, "The rain is building: Wets may be needed soon."))

    def test_an_answer_after_a_missed_stop_is_dropped_quietly(self):
        from types import SimpleNamespace
        from race_engineer.engineer import Engineer
        eng = SimpleNamespace(rain=claudecheck.RainCheck(Link()), _rain_take=None)
        rain = {"answer": claudecheck.check_rain(MOVE, CTX), "lap": 6, "n": 1}
        b = {"key": "raceplan", "stop_laps": [5, 22], "new_tyres": [False, False]}

        def never(*a, **k):
            raise AssertionError("not worked out")
        got = Engineer._rain_apply(eng, rain, b, 6, "live", False, "Missed the stop planned for lap 5.", never, never)
        self.assertEqual(got, "live")
        last = eng.rain.state(True, True, 6)
        self.assertEqual(last["last"]["what"], "dropped")
        self.assertFalse(last["note"])                                    # nothing on Main: not "plan kept"
        self.assertEqual(eng.rain.take_events()[-1]["why"], "Missed the stop planned for lap 5.")


# -- the rain check in a simulated race -------------------------------------------------------------

def plan_of(laps, name=NAME):
    return {"key": "raceplan", "name": name, "shape": "even", "stop_laps": list(laps),
            "new_tyres": [False] * len(laps), "kind": "dry"}


@lru_cache(maxsize=None)
def wet(name: str) -> dict:
    """The simulated races, each run once: 40 minutes, Le Mans Ultimate's GT3 (Medium and Wet), the plan
    stopping on laps 12 and 22, rain from minute 5 (the track wet from lap 4). Claude's first answer is
    the race's own; later ones keep the plan."""
    first = {"move": MOVE, "keep": KEEP, "refused": dict(MOVE, stop_laps=[19], tyres=["new"], swing="none"),
             "inters": dict(MOVE, why="Inters at lap 11."), "dry": KEEP, "no key": KEEP}[name]
    asked, seen = [], {}

    def answer(system, payload):
        asked.append((payload["trigger"], payload["lap"], list(payload["race_plan"]["stop_laps"])))
        seen.setdefault("payload", payload)
        return copy.deepcopy(first if len(asked) == 1 else KEEP)
    link = Link(answer) if name != "no key" else Strategist(enabled=False)
    states = []

    def prepare(eng):
        eng.rain.thread = SyncThread
        seen["eng"] = eng

    def each(eng, state):
        states.append({"lap": state["player"]["lap"], "rc": state.get("rain_check"),
                       "summary": eng.summary(state) if state["player"]["lap"] == 3 and not seen.get("sum") else None})
        if states[-1]["summary"]:
            seen["sum"] = states[-1]["summary"]
    run = drive(plan_of([12, 22]), minutes=40, seed=7, until_lap=16 if name == "move" else 10, strategist=link,
                prepare=prepare, each=each, advise=True,
                sim_kw={"weather": None if name == "dry" else "rain-at:5:0.6", "follow_calls": True, "exact_pits": True})
    return dict(run, asked=asked, seen=seen, states=states)


def lasts(run) -> list:
    """Each rain check's outcome as Main had it, once each, in order."""
    out = []
    for s in run["states"]:
        last = (s["rc"] or {}).get("last")
        if last and (not out or out[-1] != last):
            out.append(last)
    return out


class RainRaceTests(unittest.TestCase):
    def test_checked_when_wet_then_every_5_laps(self):
        run = wet("keep")
        self.assertEqual([(t, lap) for t, lap, _laps in run["asked"]], [("wet", 4), ("laps", 9)])
        p = run["seen"]["payload"]
        self.assertEqual((p["race_plan"]["name"], p["race_plan"]["kind"], p["race_plan"]["stop_laps"]),
                         (NAME, "dry", [12, 22]))
        self.assertEqual(p["tyres"], {"kinds": ["dry", "wet"], "names": ["Medium", "Wet"]})
        self.assertIsNone(p["race"]["full_course_yellow"])                # the demo race: none, as in LMU
        self.assertEqual([x["what"] for x in lasts(run)], ["kept", "kept"])
        self.assertIn("Bernie re-checked the plan: keep it.", [s["rc"]["note"] for s in run["states"]
                                                              if s["rc"] and s["rc"]["note"]][0])

    def test_claudes_change_taken_up_when_the_engine_can_drive_it(self):
        run = wet("move")
        ch = test_baseline.changes(run["rows"])[0]
        self.assertEqual((ch["why"], ch["from"], ch["to"]), (claudecheck.RAIN_WHY, [12, 22], [11, 22]))
        self.assertIn("Plan changed. Box lap 11.", [w for _lap, w in run["said"]])
        shown = {r["guide"]["warning"] for r in run["rows"] if (r["guide"] or {}).get("warning")}
        self.assertIn("Plan changed. " + claudecheck.RAIN_WHY, shown)
        self.assertEqual(lasts(run)[0]["what"], "changed")
        self.assertEqual(lasts(run)[0]["words"], "Bernie re-checked the plan: box lap 11.")
        # The swing, said once by the compound's name, never "slicks".
        said = [w for _lap, w in run["said"]]
        self.assertEqual(said.count("The rain is building: Wets may be needed soon."), 1)
        # The next check is about the plan as Claude left it.
        self.assertEqual(run["asked"][1][2][:1], [11])

    def test_a_change_the_engine_cannot_drive_is_not_taken(self):
        run = wet("refused")
        self.assertEqual(lasts(run)[0]["what"], "refused")
        self.assertEqual(lasts(run)[0]["words"], claudecheck.REFUSED_WORDS)
        self.assertFalse([c for c in test_baseline.changes(run["rows"]) if c["why"] == claudecheck.RAIN_WHY])

    def test_an_answer_naming_inters_on_a_gt3_is_not_used(self):
        run = wet("inters")
        self.assertEqual(lasts(run)[0]["what"], "failed")
        self.assertFalse([c for c in test_baseline.changes(run["rows"]) if c["why"] == claudecheck.RAIN_WHY])
        self.assertFalse([w for _lap, w in run["said"] if "nter" in w])

    def test_nothing_asked_in_the_dry(self):
        self.assertEqual(wet("dry")["asked"], [])

    def test_without_a_key_nothing_is_asked_and_the_plan_goes_on(self):
        run = wet("no key")
        self.assertEqual(run["asked"], [])
        self.assertTrue(all(s["rc"] and not s["rc"]["on"] for s in run["states"]))
        self.assertEqual({r["base"]["status"] for r in run["rows"] if r["base"] and r["lap"] >= 2}, {"following"})

    def test_the_race_plan_in_the_summary_not_a_locked_plan(self):
        got = wet("keep")["seen"]["sum"]
        self.assertIsNone(got["driver_locked_plan"])
        self.assertEqual((got["race_plan"]["name"], got["race_plan"]["stop_laps"]), (NAME, [12, 22]))


class AskBernieInTheRainTests(unittest.TestCase):
    """Ask Bernie pressed in a wet race with the race plan followed: compared with it by name, an Inter
    answer on the GT3 refused, and the rain check asked as well."""

    @staticmethod
    def answer(compound=None):
        def go(system, payload):
            if system != bernie.SYSTEM:
                return copy.deepcopy(KEEP)
            a = payload["calculated"]["ask"]
            return {"fuel_l": a["fuel_l"], "energy_to_pct": a["energy_to_pct"],
                    "corners": list(bernie.WHEELS) if compound else [], "compound": compound, "repair": False,
                    "stop_s": a["stop_s"], "rejoin": {"place": None, "ahead": None, "ahead_gap_s": None,
                                                      "behind": None, "behind_gap_s": None},
                    "next_stop_lap": a["next_stop_lap"], "vs_current_s": -8, "headline": "Box next lap."}
        return go

    def press(self, compound=None):
        link = Link(self.answer(compound))
        seen = {}

        def prepare(eng):
            eng.rain.thread = SyncThread
            seen["eng"] = eng
        drive(plan_of([12, 22]), minutes=40, seed=7, until_lap=6, strategist=link, prepare=prepare, advise=True,
              sim_kw={"weather": "rain-at:5:0.6", "follow_calls": True, "exact_pits": True})
        eng = seen["eng"]
        ask = bernie.AskBernie(on=True, strategist=link, clock=Clock(), thread=SyncThread)
        self.assertEqual(ask.press(), "ask")
        eng.rain.press()                                                  # (the server does both on a press)
        return ask.tick(eng), eng, link

    def test_compared_with_the_race_plan_by_name(self):
        got, eng, link = self.press()
        self.assertEqual(got["source"], "claude")
        payload = next(p for s, p in link.asked if s == bernie.SYSTEM)
        # Claude's choices are the app's own here: the app's comparison stands, never Claude's -8.
        self.assertEqual(got["plan"]["ask"]["compare"], payload["calculated"]["ask"]["compare"])
        self.assertIn("than your race plan, ELMS Super 60 Spa.", got["words"])
        self.assertNotIn("8 seconds quicker", got["words"])
        self.assertEqual(payload["current_plan"]["name"], "your race plan, ELMS Super 60 Spa")
        self.assertEqual(payload["calculated"]["ask"]["tyre_kinds"], ["dry", "wet"])
        self.assertIsNone(payload["race"]["driver_locked_plan"])
        self.assertEqual(payload["race"]["race_plan"]["name"], NAME)
        self.assertTrue(eng.rain._pressed)                                # checked again at the next update

    def test_an_inter_answer_on_the_gt3_gives_the_calculated_plan(self):
        got, _eng, _link = self.press("Inter")
        self.assertEqual(got["source"], "fallback")
        self.assertTrue(got["words"].startswith(bernie.FALLBACK_WORDS), got["words"])
        self.assertNotIn("Inter", got["words"])
        self.assertIn("your race plan, ELMS Super 60 Spa.", got["words"])     # the app's own, against the race plan


# -- Ask Bernie to check these plans (the Race Day Brief) ----------------------------------------------

def plans_result():
    from test_briefwindow import RULES, car
    entry = car()
    row = dict(raceday.practice_rows([entry])[0], entry=entry)
    return raceday.plan_race(entry, RULES), row


class CheckPlansTests(unittest.TestCase):
    def test_the_pick_in_words_and_the_plans_unchanged(self):
        result, row = plans_result()
        before = copy.deepcopy(result)
        link = Link(lambda s, p: {"pick": "C", "why": "The front right wears fastest; C keeps it under 50%.",
                                  "watch": "Front right wear.", "other": "Fronts only at the second stop."})
        got = claudecheck.check_plans(link, result, {"name": NAME}, row)
        self.assertTrue(got["ok"])
        self.assertEqual(got["pick"], "C")
        self.assertTrue(got["words"].startswith("Bernie (API) would run Plan C. The front right wears fastest"))
        self.assertIn("Watch: Front right wear.", got["words"])
        self.assertIn("(words only: the plan is not changed)", got["words"])
        self.assertEqual(result, before)                                  # never a number changed
        system, payload = link.asked[0]
        self.assertEqual(system, claudecheck.CHECK_SYSTEM)
        self.assertEqual([p["letter"] for p in payload["plans"]], [p["letter"] for p in result["plans"]
                                                                   if not p.get("same_as")])
        self.assertEqual(payload["practice"]["track_temp_c"], 24.0)
        self.assertEqual(payload["race"]["laps"], result["race_laps"])

    def test_what_is_refused(self):
        result, row = plans_result()
        for answer in ({"pick": "D", "why": "x", "watch": "", "other": ""},
                       {"pick": "A", "why": "Inters if it rains.", "watch": "", "other": ""},
                       {"pick": "A", "why": "Wait for the safety car.", "watch": "", "other": ""},
                       {"pick": "A", "why": "", "watch": "", "other": ""}, "Plan A", {"pick": "A"}):
            with self.subTest(answer=answer):
                got = claudecheck.check_plans(Link(lambda s, p, a=answer: a), result, None, row)
                self.assertEqual((got["ok"], got["words"]), (False, claudecheck.CHECK_FAIL_WORDS))
        boom = Link(lambda s, p: (_ for _ in ()).throw(RuntimeError("down")))
        self.assertEqual(claudecheck.check_plans(boom, result, None, row)["words"], claudecheck.CHECK_FAIL_WORDS)
        # A watch line about a yellow is dropped; the pick stands.
        got = claudecheck.check_plans(Link(lambda s, p: {"pick": "A", "why": "Fewest stops.",
                                                         "watch": "A yellow would make it cheap.", "other": ""}),
                                      result, None, row)
        self.assertEqual((got["ok"], got["watch"]), (True, ""))

    def test_no_link_no_call(self):
        result, row = plans_result()
        for link in (None, Strategist(enabled=False)):
            got = claudecheck.check_plans(link, result, None, row)
            self.assertEqual((got["ok"], got["words"]), (False, claudecheck.NO_LINK_WORDS))

    def test_the_start_windows_link(self):
        from race_engineer import launcher
        from test_claude_key import fake_store
        self.assertIsNone(launcher.brief_link(False))                     # the tick off: no link at all
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        costs = Path(d.name) / "logs" / "api-costs.json"                  # never the real logs folder
        with mock.patch.object(launcher, "API_COSTS", costs):
            link = launcher.brief_link(True, store=fake_store()[0])       # (a test store: never the real key)
        self.assertEqual(link.costs.path, costs)
        self.assertIsInstance(link, Strategist)
        self.assertTrue(link.enabled)


def pump(root, until, seconds=8.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and not until():
        root.update()
        time.sleep(0.02)
    return until()


class CheckWindowTests(unittest.TestCase):
    """The button on the dialog's step 3, the dialog opened without being shown."""

    def setUp(self):
        from test_briefwindow import car, write_book
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.folder = Path(d.name)
        try:
            import tkinter
            self.root = tkinter.Tk()
        except Exception as exc:                             # no screen (a build server)
            self.skipTest(f"no Tk: {exc}")
        self.root.withdraw()
        self.addCleanup(self.close_root)
        write_book(self.folder, [car()])

    def close_root(self):
        for after_id in self.root.tk.splitlist(self.root.tk.call("after", "info")):
            self.root.after_cancel(after_id)
        self.root.destroy()

    def at_plans(self, claude):
        from race_engineer import briefwindow as bw
        top = bw.open_dialog(self.root, folder=self.folder, tyre_sets=lambda: "3", gate=lambda: True,
                             opener=lambda url: True, modal=False, claude=claude)
        top.withdraw()
        d = top.race_day_brief
        self.addCleanup(d.close)
        self.assertTrue(pump(self.root, lambda: bool(d.rows)))
        d.p_tree.selection_set("0")
        self.root.update()
        d.next()
        d.toggle_offline()
        d.o_vars["name"].set("League round 3")
        d.b_vars["minutes"].set("60")
        d.b_tick.set(True)
        d.next()
        self.assertTrue(pump(self.root, lambda: d.step == 2))
        return d

    def test_bernies_pick_is_shown_and_the_plans_stay(self):
        made = []

        def claude():
            made.append(1)
            return Link(lambda s, p: {"pick": "A", "why": "Fewest stops, and the tyres last.",
                                      "watch": "Front right.", "other": ""})
        d = self.at_plans(claude)
        self.assertEqual(d.l_check.cget("text"), "Ask Bernie to check these plans")
        self.assertEqual(made, [])                                        # no link made until it is pressed
        before = copy.deepcopy(d.result)
        d.ask_check()
        self.assertTrue(pump(self.root, lambda: d.checked is not None))
        self.assertTrue(d.l_said.cget("text").startswith("Bernie (API) would run Plan A."))
        self.assertEqual(d.result, before)
        d.ask_check()                                                     # again: the same link
        self.assertTrue(pump(self.root, lambda: "check" not in d.jobs.busy))
        self.assertEqual(made, [1])

    def test_without_the_tick_it_says_calculated_only(self):
        d = self.at_plans(None)
        d.ask_check()
        self.assertEqual(d.l_said.cget("text"), claudecheck.NO_LINK_WORDS)
        self.assertIsNone(d.checked)

    def test_a_failure_says_so(self):
        d = self.at_plans(lambda: Link(lambda s, p: {"pick": "Z"}))
        d.ask_check()
        self.assertTrue(pump(self.root, lambda: d.checked is not None))
        self.assertEqual(d.l_said.cget("text"), claudecheck.CHECK_FAIL_WORDS)


if __name__ == "__main__":
    unittest.main()
