"""Tyres as % left: every tyre figure the driver sees or hears is percent LEFT, a new tyre 100%, as Le Mans
Ultimate shows tread. The plans keep % worn inside ("wear") and turn it at the last moment (tyreleft.py,
"left"). The plan cards once read "Flag: FL 8% FR 9%" for fronts 8-9% WORN three laps after a front change,
and that was read as 9% left: these tests fail if any driver-facing tyre text gives a percentage as worn.

Covered: tyreleft's sums; the Race Day Brief's plans (each stop's "left", the flag, the "why" lines, the
reasons a plan does not work, the card words), the dialog's strategy lines (step 3) and step 4's lines, the
saved plan's brief (Main's RACE BRIEF card) and Bernie's spoken brief, the tyre warning, the radio's last-stint
tyre ("at about 35 percent left"), what Claude reads and what of Claude's answers is shown (the plan check, the
rain check, the in-race pick and Ask Bernie's headline, through a fake `anthropic`), and the web pages (Main, Pit,
Stops, Review).

Pure: no window, no server, no sound, no network, no files written.
"""
import json
import re
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from race_engineer import bernie, briefwindow as bw, claudecheck, raceday, raceplan, radio, strategist, tyreleft  # noqa: E402
from race_engineer.pitcalls import brief_stop_words, brief_wear_words, brief_words, tyre_warning_words  # noqa: E402
from test_ask_bernie import GOOD, check, calc as bernie_calc  # noqa: E402
from test_claude_key import KEY, PLANS, WithSdk, ask, fake_store  # noqa: E402
from test_raceday import entry, spa  # noqa: E402

WEB = ROOT / "race_engineer" / "web"
# A tyre figure with no "left" after it, in a line about the tyres ("Rears 30%: kept" or "FR 9%" alone).
BARE = re.compile(r"\d+%(?! left)")


def strings(obj):
    """Every string in a plan, a brief or a payload, however deep."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from strings(k)
            yield from strings(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from strings(v)


def saved(fig, *, stop_laps, tyres, minutes=60) -> dict:
    """A saved plan (savedplans.clean's form) on these figures, for raceday.brief."""
    return {"id": "0123456789ab", "name": "ELMS Super 60 Spa", "game": "lmu", "track": "Spa", "car": "Model GT3",
            "cls": "LMGT3", "kind": "dry", "tyre_name": "Medium", "tyres": ["Medium", "Wet"],
            "race": {"from": "offline", "series": "ELMS Super 60"},
            "rules": {"minutes": minutes, "tyre_sets": 3, "dry_tyre": "Medium", "wets": True, "wear_x": 1.0,
                      "fuel_x": 1.0, "formation_laps": 1},
            "plan": {"letter": "C", "shape": "even", "stop_laps": list(stop_laps), "tyres": [list(t) for t in tyres],
                     "start": None, "fig": fig, "wet_fig": None}}


SPA_FIG = {"lap_s": 138.0, "fuel_per_lap": 2.87, "capacity_l": 110.0, "energy_per_lap": 3.24, "fuel_ratio_lap": 0.89,
           "wear_per_lap": 3.0, "corners": [2.6, 3.0, 1.4, 1.6], "pit_lane_loss_s": 24.0}


class SumsTests(unittest.TestCase):
    def test_percent_left_is_a_hundred_less_the_wear(self):
        self.assertEqual(tyreleft.left(8.4), 91.6)
        self.assertEqual(tyreleft.left(0), 100.0)
        self.assertEqual((tyreleft.left(130.0), tyreleft.left(-5.0)), (0.0, 100.0))
        for junk in (None, "9", True, float("nan"), float("inf")):
            self.assertIsNone(tyreleft.left(junk), junk)
            self.assertIsNone(tyreleft.left_pct(junk), junk)

    def test_whole_percent_left_and_past_the_limit_never_reads_as_the_limit(self):
        self.assertEqual(tyreleft.left_pct(8.0), 92)
        self.assertEqual(tyreleft.left_pct(9.0), 91)
        self.assertEqual(tyreleft.left_pct(44.8), 55)
        self.assertEqual(tyreleft.left_pct(74.6), 25)                 # 25.4% left: at the limit, inside it
        self.assertEqual(tyreleft.left_pct(75.4), 24)                 # 24.6% left: past it, never "25"
        self.assertEqual(tyreleft.left_pct(75.4, limit_left=None), 25)
        self.assertEqual(tyreleft.left_pct(100.0), 0)
        self.assertEqual(tyreleft.LIMIT_LEFT_PCT, raceplan.TYRE_LIMIT_PCT)   # the one limit everywhere

    def test_a_plans_wear_as_left(self):
        self.assertEqual(tyreleft.left_view({"FL": 8.0, "FR": 9.0, "RL": None, "RR": 30.4}),
                         {"FL": 92, "FR": 91, "RL": None, "RR": 70})
        self.assertEqual(tyreleft.left_view({"worst": 43.2}), {"worst": 57})
        self.assertEqual(tyreleft.left_view({"worst": None}), {"worst": None})
        self.assertIsNone(tyreleft.left_view(None))

    def test_words_from_elsewhere_that_say_worn_are_said_as_left(self):
        self.assertEqual(tyreleft.worn_to_left("Front right 81% worn at the flag."), "Front right 19% left at the flag.")
        self.assertEqual(tyreleft.worn_to_left("rears 40 percent worn, FL 8.5%worn"), "rears 60 percent left, FL 91.5% left")
        self.assertEqual(tyreleft.worn_to_left("Box for tyres now"), "Box for tyres now")
        self.assertEqual(tyreleft.worn_to_left(None), None)
        self.assertTrue(tyreleft.says_worn("Tyres about 43 percent worn."))
        self.assertTrue(tyreleft.says_worn("FR 9 % WORN"))
        for fine in ("Tyres about 57 percent left.", "the worn tyres", "worn out", "50% energy", ""):
            self.assertFalse(tyreleft.says_worn(fine), fine)


class PlanWordsTests(unittest.TestCase):
    """Every string of the Race Day Brief's plans: no tyre figure as worn, and every tyre figure in a
    "why" line, a tyre reason or the card words with "left" after it."""

    CASES = ((spa(), {"minutes": 60, "tyre_sets": 3}), (entry(), {"minutes": 240, "tyre_sets": 3}),
             (spa(corners=None, worst=3.0), {"minutes": 60}), (entry(litres=True), {"minutes": 90}),
             (spa(fade_s_per_lap=0.08), {"minutes": 195}))

    def test_no_plan_string_says_worn(self):
        for e, race in self.CASES:
            got = raceday.plan_race(e, race)
            self.assertTrue(got["plans"], race)
            for text in strings(got):
                self.assertFalse(tyreleft.says_worn(text), text)
            for p in got["plans"]:
                for s in p["stops"]:
                    self.assertEqual(s["left"], tyreleft.left_view(s["wear"], raceplan.TYRE_LIMIT_PCT))
                    self.assertFalse(BARE.search(s["why"]), s["why"])
                    # The card words: labelled left ("Tyres left: FL 59% ...", "Tyres left" over the figures).
                    text, lines = raceday.wear_text(s["wear"]), bw.wear_lines(s["wear"])
                    if text:
                        self.assertRegex(text, r"^Tyres left: FL |^Tyres \d+% left \(worst tyre\)$")
                        self.assertRegex(lines[0], r"^Tyres left$|^Tyres \d+% left \(worst tyre\)$")
                if p["flag"]:
                    self.assertEqual(p["flag"]["left"], tyreleft.left_view(p["flag"]["wear"]))
                    lines = bw.flag_lines(p["flag"]["wear"])
                    if lines:
                        self.assertRegex(lines[0], r"^Flag, tyres left:$|^Flag: tyres \d+% left \(worst tyre\)$")
                for r in p["reasons"]:
                    if r.split()[0] in ("Front", "Rear", "Tyres"):
                        self.assertRegex(r, r"^\w+( \w+)? \d+% left .*: limit 25% left\.$")

    def test_a_reason_past_the_limit_is_said_as_left(self):
        got = raceday.check(entry(), {"minutes": 60, "tyre_sets": 3, "formation_laps": 1}, stop_laps=[15], tyres=[[]])
        self.assertIn("Front right 7% left at the flag: limit 25% left.", got["reasons"])

    def test_new_fronts_four_laps_from_the_flag_read_about_ninety_percent_left(self):
        # The case that was read wrong: fronts changed on lap 24 of 27. Three laps on them at the flag
        # are 8% and 9% WORN: the card says 92% and 91% LEFT, so it can never be read as 9% left.
        got = raceday.check(spa(), {"minutes": 60, "tyre_sets": 3}, stop_laps=[9, 24], tyres=[[], ["FL", "FR"]])
        flag = got["flag"]
        self.assertEqual((flag["wear"]["FL"], flag["wear"]["FR"]), (7.8, 9.0))
        self.assertEqual((flag["left"]["FL"], flag["left"]["FR"]), (92, 91))
        lines = bw.flag_lines(flag["wear"])
        self.assertEqual(lines[0], "Flag, tyres left:")
        self.assertTrue(lines[1].startswith("FL 92%  FR 91%  "), lines)
        # The flag's own line says the fronts are the new ones, so 92% can only be read as left.
        self.assertEqual(flag["text"], "Flag: new fronts FL 92% FR 91% · rears RL 61% RR 55%")
        lines = bw.flag_lines(flag["wear"], flag["text"])
        self.assertEqual(lines, ["Flag: new fronts FL 92% FR 91%", "rears RL 61% RR 55%"])
        # (A plan no driver would use: the front right at the limit on lap 24. Refused for the room.)
        self.assertIn("Front right 19% left at box lap 24 if you box 2 laps late: limit 25% left.", got["reasons"])
        lay = bw.layout([dict(got, letter="C", name="Extra stop / tyre saver")], total_laps=27, width=1400)
        right = [t for t, _f, _c in lay["rows"][0]["right"]]
        self.assertEqual(right[3:], lines)
        for t in lay["rows"][0]["texts"]:
            self.assertFalse(tyreleft.says_worn(t["text"]), t["text"])

    def test_the_card_words(self):
        self.assertEqual(raceday.wear_text({"FL": 8.0, "FR": 9.0, "RL": 30.4, "RR": 31.0}),
                         "Tyres left: FL 92%  FR 91%  RL 70%  RR 69%")
        self.assertEqual(bw.wear_lines({"FL": 8.0, "FR": 9.0, "RL": 30.4, "RR": 31.0}),
                         ["Tyres left", "FL 92%  FR 91%", "RL 70%  RR 69%"])


class BriefAndVoiceTests(unittest.TestCase):
    """The saved plan's brief (Main's RACE BRIEF card) and Bernie's spoken brief, the tyre warning."""

    def test_the_brief_and_bernies_words(self):
        b = raceday.brief(saved(SPA_FIG, stop_laps=(9, 18), tyres=((), ("FL", "FR"))))
        self.assertTrue(b["stops"])
        for s in b["stops"]:
            self.assertIsInstance(s["left"], dict)
        self.assertIsInstance(b["flag"]["left"], dict)
        card = dict(b, status="ok", session=6, asked=0, car_words=None)
        said = brief_words(card)
        for text in list(strings(b)) + [said] + [brief_stop_words(s) for s in b["stops"]]:
            self.assertFalse(tyreleft.says_worn(text), text)
        self.assertIn("Tyres about 43 percent left, front right the lowest.", said)
        self.assertNotIn(" the most.", said)

    def test_the_spoken_wear_and_warning(self):
        self.assertEqual(brief_wear_words({"FL": 41, "FR": 43, "RL": 30, "RR": 31}),
                         "Tyres about 57 percent left, front right the lowest.")
        for tread in ([61.0, 58.2, 27.4, 40.0], [99.0, 99.0, 99.0, 99.0], [0.0, 0.0, 0.0, 0.0]):
            words = tyre_warning_words({"worst_wheel": "RL", "tread_pct": tread, "threshold_pct": 25.0})
            self.assertIn("percent left", words)
            self.assertFalse(tyreleft.says_worn(words), words)


class ClaudeTests(unittest.TestCase):
    """What Claude reads is % left, and any of its words that say worn are shown as left."""

    def test_the_plan_check_reads_the_tyres_as_left(self):
        result = raceday.plan_race(spa(), {"minutes": 60, "tyre_sets": 3})
        payload = claudecheck.check_payload(result, {"name": "ELMS Super 60"}, {"track": "Spa", "cls": "LMGT3"})
        for p in payload["plans"]:
            for s in p["stops"]:
                self.assertNotIn("wear", s)
                self.assertIsInstance(s["tyres_left_pct"], dict)
            self.assertEqual(set(p["flag"]), {"lap", "tyres_left_pct"})
        self.assertFalse(tyreleft.says_worn(json.dumps(payload)))
        self.assertIn("percent LEFT", claudecheck.CHECK_SYSTEM)
        self.assertIn("never as percent worn", claudecheck.CHECK_SYSTEM)
        self.assertNotIn("75 percent worn", claudecheck.CHECK_SYSTEM)

    def test_claudes_words_that_say_worn_are_shown_as_left(self):
        result = {"plans": [{"letter": "A"}, {"letter": "B"}], "tyre_names": {"list": ["Medium", "Wet"]}}
        got = claudecheck.check_answer({"pick": "A", "why": "Plan A keeps the front right at 81% worn at the flag.",
                                        "watch": "Front right 70 percent worn by lap 20.", "other": ""},
                                       result, {"game": "lmu", "cls": "LMGT3"})
        self.assertEqual(got["why"], "Plan A keeps the front right at 19% left at the flag.")
        self.assertEqual(got["watch"], "Front right 30 percent left by lap 20.")
        self.assertFalse(tyreleft.says_worn(claudecheck.check_words(got)))
        rain = claudecheck.check_rain({"keep": True, "stop_laps": [], "tyres": [], "swing": "none",
                                       "why": "The rears are 60% worn.", "watch": ""}, {"no_fcy": True})
        self.assertEqual(rain["why"], "The rears are 40% left.")
        data = strategist.tyres_as_left({"headline": "Box: FR 80% worn", "watch": "FL 70% worn",
                                         "plans": [{"id": "A", "verdict": "recommended", "reason": "Rears 40% worn."}]})
        self.assertEqual((data["headline"], data["watch"], data["plans"][0]["reason"]),
                         ("Box: FR 20% left", "FL 30% left", "Rears 60% left."))
        self.assertIn("percent left", " ".join(strategist.SYSTEM.split()))
        self.assertIn("percent left", " ".join(bernie.SYSTEM.split()))


class ClaudeInRaceTests(WithSdk):
    """In the race, Claude's answer as the app takes it (a fake `anthropic`: nothing goes over the network):
    the pick shown on the pages and Ask Bernie's headline that is read out never give a tyre as worn."""

    def test_the_in_race_pick_says_left(self):
        data = {"recommended": "B", "headline": "Box late: FR 80% worn", "watch": "front left 70 percent worn",
                "plans": [{"id": "A", "verdict": "viable", "reason": "Rears 40% worn at the stop."},
                          {"id": "B", "verdict": "recommended", "reason": "Later."}]}
        self.sdk.reply = types.SimpleNamespace(stop_reason="end_turn", content=[
            types.SimpleNamespace(type="thinking", thinking=""), types.SimpleNamespace(type="text", text=json.dumps(data))])
        s = strategist.Strategist(store=fake_store(KEY)[0], environ={})
        ask(s)
        call = s.current(PLANS)
        self.assertEqual(call["source"], "claude")
        self.assertEqual(call["headline"], "Box late: FR 20% left")
        self.assertEqual(call["watch"], "front left 30 percent left")
        self.assertEqual(next(p["reason"] for p in call["plans"] if p["id"] == "A"), "Rears 60% left at the stop.")
        self.assertFalse(tyreleft.says_worn(json.dumps(call, default=str)))

    def test_ask_bernies_headline_says_left(self):
        # (The figure agrees with the tread the race picture gives Claude: test_bernie_words.)
        picture = {"race": {"tyres": {"tread_pct": [30.0, 24.0, 40.0, 50.0]}}}
        plan = check(dict(GOOD, headline="Box next lap, FR 76% worn."), bernie_calc(), context=picture)
        self.assertEqual(plan["ask"]["headline"], "Box next lap, FR 24% left.")
        self.assertEqual(check(GOOD, bernie_calc())["ask"]["headline"], GOOD["headline"])   # else as it is


class RadioTests(unittest.TestCase):
    def test_the_last_stint_tyre_is_said_as_left(self):
        done = {"next_stop": {"phase": "done", "tyre_risk": False}, "player": {"laps_to_finish": 10},
                "tyres": {"wear_per_lap": [0.3, 0.5, 1.0, 0.5]}}
        self.assertEqual(radio.change_words(done, 2, [80, 80, 44.6, 80]),
                         "No stop planned: they should last to the finish, at about 35 percent left.")


class PagesTests(unittest.TestCase):
    """No page gives a tyre figure as worn; the tread on Main, Pit and Review is labelled left."""

    def test_no_page_says_worn(self):
        for page in sorted(WEB.glob("*.html")) + sorted(WEB.glob("*.js")):
            text = page.read_text(encoding="utf-8")
            self.assertFalse(tyreleft.says_worn(text), page.name)

    def test_the_tread_is_labelled_left(self):
        main = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn("el('small', 'left', ' left')", main)                       # Main's tyre panel
        self.assertIn("% left limit in", main)
        self.assertIn("'Tyres left'", main)                                        # the RACE BRIEF card
        pit = (WEB / "pit.html").read_text(encoding="utf-8")
        self.assertIn("'% left, worst'", pit)
        self.assertNotIn("'% worst'", pit)
        self.assertIn("el('small', 'left', 'left')", pit)
        self.assertIn("% left`);", main[main.index("function incidentText"):main.index("function drawTyres")])  # "uneven 61–70% left"
        review = (WEB / "review.html").read_text(encoding="utf-8")
        self.assertIn("<th>FL % left</th>", review)
        # The wear beside the tread is a rate, labelled so: never a bare "FL wear" that could be read as a level.
        self.assertEqual(review.count("<th>FL wear / lap</th>"), 2)
        self.assertNotIn("<th>FL wear</th>", review)


if __name__ == "__main__":
    unittest.main()
