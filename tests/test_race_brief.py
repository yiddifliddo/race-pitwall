"""The race brief and Execute Race Plan (plan phases 6 and 11): a plan saved in the start window's
Race Day Brief picked on Main (GET /api/plans, POST /api/plan {"use": id}) becomes the race plan;
its brief worked out again from the plan's own figures (raceday.brief), shown on Main's RACE BRIEF
card and said by Bernie (pitcalls.brief_*): in full on joining a practice, qualifying or warm-up at
the plan's track (in the garage or the pits) and at each press, the reminder at 5 and 2 minutes left
in practice and qualifying, the short brief on the repeat key, one line for a plan made for another
track, class or car. Each stop's "if wet" fill on the card and the saved plan, and once, short, at the
end of the full brief. The Race plan web page is gone.

The server tests run a real server on 127.0.0.1 on a port from RACE_ENGINEER_TEST_PORTS, over the
demo race stepped by the test, with the voice off (nothing is played). Every file is written in a
temporary folder: never the worktree's logs or tracks. No game, no network.
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from race_engineer import raceday, raceplan, savedplans, server  # noqa: E402
from race_engineer.pitcalls import (BRIEF_REMIND, SHAPE_NAMES, PitCalls, baseline_calls, brief_calls, brief_load_words,  # noqa: E402
                                    brief_remind_words, brief_short_words, brief_stop_words, brief_wear_words,
                                    brief_wet_words, brief_words, next_stop)
from race_engineer.simulator import Simulator  # noqa: E402
from test_plan_page import CLS, CAR, TRACK, ServerCase, Source  # noqa: E402

SPA = "Circuit de Spa-Francorchamps"
PLAN_ID = "0123456789ab"
# A GT3 at Spa on 138 s laps: 5.2% of the virtual energy and 2.87 L a lap, fuel ratio 0.92 (92 L at
# 100%), each corner's wear a lap (the front right the most).
VE_FIG = {"lap_s": 138.0, "fuel_per_lap": 2.87, "capacity_l": 110.0, "energy_per_lap": 5.2, "fuel_ratio_lap": 0.92,
          "wear_per_lap": 2.55, "corners": [2.4, 2.55, 1.75, 1.8]}
# A car on litres only: 2.7 L a lap from a 60 L tank, the worst tyre's wear only.
LITRES_FIG = {"lap_s": 138.0, "fuel_per_lap": 2.7, "capacity_l": 60.0, "wear_per_lap": 2.0}
FULL_BRIEF = ("Race plan: ELMS Super 60 Spa. 60 minutes, about 27 laps. One stop. Race start: virtual energy 100 "
              "percent, 19 laps. Fuel ratio 0.92. You should see 92 litres. All New Mediums. Stop 1, box lap 17: "
              "energy to 60 percent, 11 laps. Fuel ratio 0.92. You should see 55 litres. Tyres about 54 percent "
              "left, front right the lowest. Keep These Tyres. That gets you to the flag. Load your race set-up and "
              "set race fuel before qualifying ends. I'll call each stop in the race. If it rains, the first wet "
              "stop is about 55 percent.")
SHORT_BRIEF = ("Race plan: ELMS Super 60 Spa. Race start: virtual energy 100 percent, 19 laps. Fuel ratio 0.92. "
               "You should see 92 litres. Box lap 17.")


def saved(fig=None, start=None, *, stop_laps=(17,), tyres=((),), name="ELMS Super 60 Spa", game="lmu", track=SPA,
          car="McLaren 720S GT3", cls="LMGT3", minutes=60, letter="A", shape="long_first", pid=PLAN_ID,
          wet_fig=None, wets=True, kind="dry", car_tyres=("Medium", "Wet")) -> dict:
    """A plan as the saved plans keep it (savedplans.clean), with its id."""
    p = {"name": name, "game": game, "track": track, "car": car, "cls": cls, "kind": kind, "race": {"from": "typed"},
         "rules": {"minutes": minutes, "tyre_sets": 3, "dry_tyre": "Medium", "wets": wets, "formation_laps": 1},
         "tyre_name": "Medium", "tyres": list(car_tyres),
         "plan": {"letter": letter, "shape": shape, "stop_laps": list(stop_laps), "tyres": [list(t) for t in tyres],
                  "start": start or {"energy_pct": 100.0}, "fig": dict(fig or VE_FIG), "wet_fig": wet_fig}}
    got = savedplans.clean(p)
    got["id"] = pid
    return got


def shown(b, session=6, asked=0, car_words=None) -> dict:
    """A brief as state["race_brief"] carries it (server._brief_state)."""
    return dict(b, status="ok", session=session, asked=asked, car_words=car_words)


# -- the sums ----------------------------------------------------------------------------------------

class BriefSumsTests(unittest.TestCase):
    def test_the_plan_worked_out_again_on_its_own_figures(self):
        b = raceday.brief(saved())
        self.assertEqual((b["id"], b["title"], b["letter"], b["plan_name"]), (PLAN_ID, "ELMS Super 60 Spa", "A", "Fewest stops"))
        self.assertEqual((b["game"], b["track"], b["car"], b["cls"]), ("lmu", SPA, "McLaren 720S GT3", "LMGT3"))
        self.assertEqual((b["race"], b["race_laps"], b["timed"], b["stop_laps"]), ({"laps": None, "minutes": 60.0}, 27, True, [17]))
        # The start in the game's order: energy, its laps, the ratio, the litres; then the tyres.
        self.assertEqual(list(b["start"]), ["energy_pct", "energy_laps", "fuel_ratio", "fuel_l", "fuel_laps", "tyres"])
        self.assertEqual((b["start"]["energy_pct"], b["start"]["fuel_ratio"], b["start"]["fuel_l"], b["start"]["tyres"]),
                         (100, 0.92, 92.0, "All New Mediums"))
        stop = b["stops"][0]
        self.assertEqual((stop["n"], stop["lap"], stop["energy_pct"], stop["fuel_ratio"], stop["tyres"], stop["corners"]),
                         (1, 17, 60, 0.92, "Keep These Tyres", []))
        self.assertEqual(b["wear"], "corners")
        self.assertEqual(stop["wear"], {"FL": 43.2, "FR": 45.9, "RL": 31.5, "RR": 32.4})
        self.assertEqual(b["flag"]["lap"], 27)

    def test_each_stops_tyres_in_the_exact_words_and_never_a_compound_the_car_lacks(self):
        b = raceday.brief(saved(stop_laps=(9, 18), tyres=(("FL", "FR"), ("FL",))))
        self.assertEqual([(s["tyres"], s["corners"]) for s in b["stops"]],
                         [("Front Mediums. Keep Rears.", ["FL", "FR"]), ("Just Front Left.", ["FL"])])
        self.assertEqual(raceday.brief(saved(tyres=(("FL", "RL"),)))["stops"][0]["tyres"], "Left Mediums. Keep Rights.")
        self.assertEqual(raceday.brief(saved(tyres=(("FR", "RR"),)))["stops"][0]["tyres"], "Right Mediums. Keep Lefts.")
        self.assertEqual(raceday.brief(saved(tyres=(("RL", "RR"),)))["stops"][0]["tyres"], "Rear Mediums. Keep Fronts.")
        self.assertEqual(raceday.brief(saved(tyres=(("FL", "FR", "RL", "RR"),)))["stops"][0]["tyres"], "All New Mediums")
        said = brief_words(shown(b))
        for compound in ("Soft", "Hard", "Inter"):          # a GT3 has Mediums and Wets only
            self.assertNotIn(compound, said)

    def test_each_stop_says_why_its_tyres_as_the_dialog_did(self):
        # The Spa demo's car (the pit lane measured), Plan C: the rears kept at the second stop.
        fig = dict(VE_FIG, energy_per_lap=3.24, fuel_ratio_lap=0.89, wear_per_lap=3.0, corners=[2.6, 3.0, 1.4, 1.6])
        b = raceday.brief(saved(fig, stop_laps=(9, 18), tyres=((), ("FL", "FR")), letter="C"))
        self.assertEqual([(s["tyres"], s["why"]) for s in b["stops"]],
                         [("Keep These Tyres", "All four kept, front right 43% left at lap 18"),
                          ("Front Mediums. Keep Rears.", "Rears 70% left: kept, 55% left at the flag")])
        # Each stop and the flag carry the tyres as whole % left (what Main's card shows), beside the
        # % worn the sums keep.
        self.assertEqual(b["stops"][1]["left"], {"FL": 51, "FR": 43, "RL": 73, "RR": 70})
        self.assertEqual(b["flag"]["left"]["RR"], 55)
        # The flag says which tyres are new since the last stop, as Main's card shows it.
        self.assertEqual(b["flag"]["text"], "Flag: new fronts FL 77% FR 73% · rears RL 61% RR 55%")
        # A plan whose practice measured the fade says what fresher tyres would gain, as the dialog did.
        fast = dict(fig, fade_s_per_lap=0.08, fade_measured=True, tyres2_s=9.0)
        b = raceday.brief(saved(fast, stop_laps=(9, 18), tyres=((), ("FL", "FR")), letter="C"))
        self.assertEqual(b["stops"][1]["why"], "Rears 70% left: kept, 55% left at the flag, new 7 s quicker")
        # The plan as saved, words only (no fuel figure kept): no why.
        bare = raceday.brief(saved({"lap_s": 138.0}, stop_laps=(9,), tyres=(("FL", "FR"),)))
        self.assertEqual(bare["stops"][0]["why"], "")

    def test_a_car_on_litres_only_and_the_worst_tyre_only(self):
        b = raceday.brief(saved(LITRES_FIG, {"fuel_l": 60.0}, stop_laps=(20,), tyres=(("FL", "FR", "RL", "RR"),)))
        self.assertIsNone(b["start"]["energy_pct"])
        self.assertEqual((b["start"]["fuel_l"], int(b["start"]["fuel_laps"])), (60.0, 22))
        self.assertEqual(b["wear"], "worst")
        self.assertEqual(b["stops"][0]["wear"], {"worst": 42.0})
        self.assertEqual(b["stops"][0]["tyres"], "All New Mediums")

    def test_the_plan_as_the_race_follows_it(self):
        x = raceday.executed(saved(stop_laps=(9, 18), tyres=(("FL", "FR"), ())))
        self.assertEqual((x["title"], x["plan_id"], x["kind"], x["tyre_name"]), ("ELMS Super 60 Spa", PLAN_ID, "dry", "Medium"))
        self.assertEqual((x["shape"], x["name"], x["stop_laps"], x["new_tyres"]), ("long_first", "Long first", [9, 18], [True, False]))
        self.assertEqual(x["race"], {"minutes": 60.0, "tyre_sets": 3, "formation_laps": 1.0})
        self.assertNotIn("corners", x["fig"])
        # The corners each stop changes go with it, so the race calls "Front Mediums. Keep Rears.", and
        # each corner's wear a lap (the multiplier in) for re-working them.
        self.assertEqual((x["tyre_corners"], x["corner_wear"]), ([["FL", "FR"], []], VE_FIG["corners"]))
        # The start load as the brief works it out (and Bernie says it).
        self.assertEqual(x["start"], {k: raceday.brief(saved())["start"][k] for k in raceplan._START})
        self.assertEqual((x["start"]["energy_pct"], x["start"]["fuel_ratio"], x["start"]["fuel_l"]), (100, 0.92, 92.0))
        # Kept as it is by the race plan file, and read back the same.
        self.assertEqual(raceplan.clean(x), x)
        # A plan from before (no title): as it was, with no new keys.
        new_keys = ("title", "plan_id", "kind", "tyre_name", "tyre_corners", "corner_wear")
        old = raceplan.clean({k: v for k, v in x.items() if k not in new_keys})
        self.assertFalse(set(new_keys) & set(old))
        # What cannot be kept is dropped, never kept wrong.
        bad = raceplan.clean(dict(x, plan_id="../x", kind="snow", title=7))
        self.assertFalse({"title", "plan_id", "kind"} & set(bad))

    def test_the_corners_a_stop_changes_are_kept_only_when_they_are_the_drivers_wording(self):
        x = raceday.executed(saved(stop_laps=(9, 18), tyres=(("FL", "FR"), ())))
        for corners in ([["FL", "FR"]], [["FL", "RR"], []], [["FL", "FR", "RL"], []], [[], []], [["FL", "FR"], ["RL"]],
                        [["FL", "FL"], []], [["XX"], []], "FL", [None, []], [("FL", "FR"), 7]):
            with self.subTest(corners=corners):
                self.assertNotIn("tyre_corners", raceplan.clean(dict(x, tyre_corners=corners)))
        # (Any order: kept in FL FR RL RR order.)
        self.assertEqual(raceplan.clean(dict(x, tyre_corners=[["FR", "FL"], []]))["tyre_corners"], [["FL", "FR"], []])
        for wear in ([1.0, 2.0, 3.0], [1.0, 2.0, 3.0, True], [1.0, 2.0, 3.0, 999.0], "x"):
            with self.subTest(wear=wear):
                self.assertNotIn("corner_wear", raceplan.clean(dict(x, corner_wear=wear)))

    def test_the_brief_of_a_plan_whose_saved_plan_has_gone(self):
        x = raceday.executed(saved(stop_laps=(9, 18), tyres=(("FL", "FR"), ())))
        b = raceday.brief(raceday.from_executed(x))
        self.assertEqual((b["title"], b["stop_laps"], b["wear"]), ("ELMS Super 60 Spa", [9, 18], "corners"))
        self.assertEqual([s["tyres"] for s in b["stops"]], ["Front Mediums. Keep Rears.", "Keep These Tyres"])
        # A plan kept by an earlier version (no corners): all four or none, the worst tyre's wear only.
        old = {k: v for k, v in x.items() if k not in ("tyre_corners", "corner_wear")}
        b = raceday.brief(raceday.from_executed(old))
        self.assertEqual(b["wear"], "worst")
        self.assertEqual([s["tyres"] for s in b["stops"]], ["All New Mediums", "Keep These Tyres"])

    def test_each_stops_if_wet_fill_an_estimate_without_wet_figures(self):
        b = raceday.brief(saved(stop_laps=(9, 18), tyres=((), ())))
        for stop in b["stops"]:
            wet = stop["wet"]
            self.assertEqual((wet["tyres"], wet["estimate"]), ("All New Wets", True))
            self.assertEqual(list(wet)[:4], ["energy_pct", "energy_laps", "fuel_ratio", "fuel_l"])
        # The same fills plan_race gives for the plan's own figures and laps.
        again = raceday.check(raceday._brief_entry(saved(stop_laps=(9, 18), tyres=((), ()))),
                              raceday._brief_rules(saved()), stop_laps=[9, 18], tyres=[[], []], start_energy_pct=100)
        self.assertEqual([s["wet"] for s in b["stops"]], [s["wet"] for s in again["stops"]])
        self.assertRegex(raceday.wet_text(b["stops"][0]["wet"]),
                         r"^If wet: Energy \d+% · \d+ laps · Ratio 0\.92 · \d+ L \(estimate\)$")

    def test_the_wet_figures_saved_with_the_plan_make_it_no_estimate(self):
        wet_fig = dict(VE_FIG, lap_s=152.0, fuel_per_lap=2.5, energy_per_lap=4.5)
        wet_fig.pop("corners")
        b = raceday.brief(saved(wet_fig=wet_fig))
        wet = b["stops"][0]["wet"]
        self.assertFalse(wet["estimate"])
        self.assertLess(wet["energy_pct"], raceday.brief(saved())["stops"][0]["wet"]["energy_pct"])   # less burn
        self.assertNotIn("estimate", raceday.wet_text(wet))
        # A plan made from wet practice: its own figures are the wet ones.
        own = raceday.brief(saved(kind="wet"))
        self.assertFalse(own["stops"][0]["wet"]["estimate"])

    def test_no_wet_fill_without_wets(self):
        for plan in (saved(wets=False), saved(car_tyres=("Medium",))):
            b = raceday.brief(plan)
            self.assertIsNone(b["stops"][0]["wet"])
            self.assertNotIn("rains", brief_words(shown(b)))
        # No fuel figure kept: the box laps and tyres only, and no wet fill either.
        bare = raceday.brief(saved({"lap_s": 138.0}))
        self.assertIsNone(bare["stops"][0]["wet"])

    def test_never_raises(self):
        for junk in (None, 7, "x", [], {}, {"plan": "x"}, {"plan": {"stop_laps": "x"}}, {"plan": {"fig": [1]}},
                     {"plan": {"wet_fig": [1]}}, {"plan": {"stop_laps": [9], "fig": dict(VE_FIG), "wet_fig": "x"}}):
            with self.subTest(junk=junk):
                raceday.brief(junk)
                raceday.executed(junk)
                raceday.from_executed(junk)
        self.assertIsNone(raceday.brief(None))
        self.assertIsNone(raceday.executed(None))


# -- the words ---------------------------------------------------------------------------------------

class BriefWordsTests(unittest.TestCase):
    def setUp(self):
        self.b = raceday.brief(saved())

    def test_the_full_brief_in_the_games_order(self):
        self.assertEqual(brief_words(shown(self.b)), FULL_BRIEF)
        # Warm-up: the race is next.
        self.assertTrue(brief_words(shown(self.b, session=9)).endswith(
            "Load your race set-up and set race fuel before the race starts. I'll call each stop in the race. "
            "If it rains, the first wet stop is about 55 percent."))

    def test_the_short_brief_and_the_reminders(self):
        self.assertEqual(brief_short_words(shown(self.b)), SHORT_BRIEF)
        two = raceday.brief(saved(stop_laps=(10, 19), tyres=((), ())))
        self.assertTrue(brief_short_words(shown(two)).endswith("Box laps 10 and 19."))
        self.assertEqual(brief_remind_words(shown(self.b, session=6), 5),
                         "Five minutes left in qualifying. Load your race set-up. Race fuel: virtual energy 100 "
                         "percent, 19 laps. Fuel ratio 0.92. You should see 92 litres.")
        self.assertTrue(brief_remind_words(shown(self.b, session=2), 2).startswith("Two minutes left in practice."))

    def test_a_car_on_litres_only(self):
        b = raceday.brief(saved(LITRES_FIG, {"fuel_l": 60.0}, stop_laps=(20,), tyres=(("FL", "FR", "RL", "RR"),)))
        said = brief_words(shown(b))
        self.assertIn("Race start: fuel 60 litres, 22 laps. All New Mediums.", said)
        self.assertIn("Stop 1, box lap 20: fuel, 20 litres. Tyres about 58 percent left. All New Mediums.", said)
        self.assertNotIn("energy", said.lower())
        wet = b["stops"][0]["wet"]
        self.assertTrue(said.endswith(f"I'll call each stop in the race. If it rains, the first wet stop is about "
                                      f"{round(wet['fuel_l'])} litres in the tank."))
        self.assertRegex(raceday.wet_text(wet), r"^If wet: \d+ L · \d+ laps \(estimate\)$")

    def test_the_wet_fill_said_once_short_at_the_end_of_the_full_brief_only(self):
        said = brief_words(shown(self.b))
        self.assertEqual(said.count("If it rains"), 1)
        self.assertTrue(said.endswith(" If it rains, the first wet stop is about 55 percent."))
        # (Below the stop's own 60 percent: in 60 minutes the wet laps, 10% slower, are fewer to the flag.)
        self.assertLess(self.b["stops"][0]["wet"]["energy_pct"], self.b["stops"][0]["energy_pct"])
        two = raceday.brief(saved(stop_laps=(9, 18), tyres=((), ())))
        first = two["stops"][0]["wet"]["energy_pct"]
        self.assertTrue(brief_words(shown(two)).endswith(f"the first wet stop is about {first} percent."))
        self.assertEqual(brief_words(shown(two)).count("If it rains"), 1)
        # Never in the short brief or the reminders.
        self.assertNotIn("rains", brief_short_words(shown(self.b)))
        self.assertNotIn("rains", brief_remind_words(shown(self.b), 5))
        # The parts.
        self.assertEqual(brief_wet_words({"energy_pct": 55, "fuel_l": 50.0}), "If it rains, the first wet stop is about 55 percent.")
        self.assertEqual(brief_wet_words({"energy_pct": None, "fuel_l": 50.4}),
                         "If it rains, the first wet stop is about 50 litres in the tank.")
        for nothing in (None, {}, "x"):
            self.assertEqual(brief_wet_words(nothing), "")
        # No stop: nothing to say.
        none = raceday.brief(saved(stop_laps=(), tyres=(), minutes=20))
        self.assertNotIn("rains", brief_words(shown(none)))

    def test_the_parts(self):
        # Said as percent left, a new tyre 100 (the wear given is % worn): never "worn".
        self.assertEqual(brief_wear_words({"worst": 43.2}), "Tyres about 57 percent left.")
        self.assertEqual(brief_wear_words({"FL": 41, "FR": 43, "RL": 30, "RR": 31}),
                         "Tyres about 57 percent left, front right the lowest.")
        # The plan's own whole % left goes first when it has one.
        self.assertEqual(brief_wear_words({"FL": 41, "FR": 43, "RL": 30, "RR": 31}, {"FL": 59, "FR": 57, "RL": 70, "RR": 69}),
                         "Tyres about 57 percent left, front right the lowest.")
        self.assertEqual(brief_wear_words(None, {"worst": 24}), "Tyres about 24 percent left.")
        self.assertEqual(brief_wear_words(None), "")
        self.assertEqual(brief_load_words({"fuel_l": 60.0, "fuel_laps": 22.4}, "Race fuel:"), "Race fuel: fuel 60 litres, 22 laps.")
        self.assertEqual(brief_load_words({}, "Race fuel:"), "")
        self.assertEqual(brief_stop_words({"n": 2, "lap": 30, "tyres": "Keep These Tyres"}),
                         "Stop 2, box lap 30: Keep These Tyres.")
        for nothing in (None, {}, {"status": "wrong_track", "words": "x"}):
            self.assertEqual(brief_words(nothing), "")
            self.assertEqual(brief_short_words(nothing), "")

    def test_the_race_start_line_says_a_saved_plans_own_name(self):
        state = {"session": {"race": True}, "baseline": {"key": "raceplan", "status": "following", "n": 1, "next_lap": 17,
                                                         "name": "ELMS Super 60 Spa"}}
        self.assertEqual(baseline_calls(state), {("plan_start", 1): "Race plan: ELMS Super 60 Spa. First stop lap 17."})
        state["baseline"]["name"] = "Long first"
        self.assertEqual(baseline_calls(state), {("plan_start", 1): "Race plan: long first. First stop lap 17."})
        # The names said in lower case are the shapes' own (raceplan.NAMES), every one of them.
        self.assertEqual(SHAPE_NAMES, tuple(raceplan.NAMES.values()))


# -- when it is said ---------------------------------------------------------------------------------

def brief_state(brief, *, t=100.0, left=1800.0, in_pit=False, lap=3, lines=None):
    """A state in practice or qualifying with the race brief and nothing else to call."""
    state = {"session": {"elapsed_s": t, "finished": False, "time_left_s": left},
             "player": {"id": 1, "lap": lap, "in_pit": in_pit},
             "cars": [{"id": 1, "frac": 0.2}], "plans": [], "call": {}, "guide": None, "tyres": None,
             "race_brief": brief, "data_run_calls": lines}
    state["next_stop"] = next_stop(state)
    return state


class BriefTimingTests(unittest.TestCase):
    def setUp(self):
        self.b = raceday.brief(saved())

    def hear(self, calls, brief, *, t=100.0, updates=12, voice_free=True, **kw):
        """The same brief for six seconds of session time; everything said."""
        said = []
        for i in range(updates):
            said += calls.update(brief_state(brief, t=t + i * 0.5, **kw), voice_free=voice_free)
        return said

    def test_on_joining_the_full_brief_once_in_the_garage_or_pits_never_on_track(self):
        calls = PitCalls()
        self.assertEqual(self.hear(calls, shown(self.b)), [])                     # on track: not yet
        said = self.hear(calls, shown(self.b), t=110.0, in_pit=True)
        self.assertEqual(said, [FULL_BRIEF])
        self.assertIs(said[0].urgent, False)
        self.assertEqual(self.hear(calls, shown(self.b), t=120.0, in_pit=True), [])     # once a session
        self.assertEqual(self.hear(calls, shown(self.b), t=130.0), [])

    def test_after_the_data_runs_lines_and_only_when_the_voice_is_free(self):
        start = "Practice data run, 60 minutes. Virtual energy 50 percent, 16 laps. Fuel ratio 0.99."
        lines = {"n": 1, "note": None, "lines": [{"key": "datarun_start", "text": start, "at_s": 99.0}]}
        calls = PitCalls()
        self.assertEqual(self.hear(calls, shown(self.b), in_pit=True, voice_free=False, lines=lines), [])
        self.assertEqual(self.hear(calls, shown(self.b), t=110.0, in_pit=True, lines=lines), [start, FULL_BRIEF])

    def test_each_press_says_it_again_wherever_the_car_is(self):
        calls = PitCalls()
        self.assertEqual(self.hear(calls, shown(self.b, asked=1)), [FULL_BRIEF])          # on track: at once
        self.assertEqual(self.hear(calls, shown(self.b, asked=1), t=110.0, in_pit=True), [])   # it stood for the join
        self.assertEqual(self.hear(calls, shown(self.b, asked=2), t=120.0), [FULL_BRIEF])
        self.assertEqual(self.hear(calls, shown(self.b, asked=2), t=130.0), [])

    def test_the_reminders_at_5_and_2_minutes_left_once_each(self):
        calls = PitCalls()
        lo5, hi5 = BRIEF_REMIND[5]
        self.assertEqual(self.hear(calls, shown(self.b), left=hi5 + 30), [])
        five = brief_remind_words(shown(self.b), 5)
        self.assertEqual(self.hear(calls, shown(self.b), left=hi5 - 5, t=110.0), [five])
        self.assertEqual(self.hear(calls, shown(self.b), left=lo5 + 5, t=120.0), [])
        self.assertEqual(self.hear(calls, shown(self.b), left=200.0, t=130.0), [])
        two = brief_remind_words(shown(self.b), 2)
        self.assertEqual(self.hear(calls, shown(self.b), left=100.0, t=140.0), [two])
        self.assertTrue(two.startswith("Two minutes left in qualifying. Load your race set-up. Race fuel: "))
        self.assertEqual(self.hear(calls, shown(self.b), left=30.0, t=150.0), [])
        # In the pits too (the full brief first: joining there).
        calls = PitCalls()
        self.assertEqual(self.hear(calls, shown(self.b), left=290.0, in_pit=True, updates=24), [FULL_BRIEF, five])

    def test_no_reminder_in_warm_up_and_nothing_with_no_brief(self):
        self.assertEqual(self.hear(PitCalls(), shown(self.b, session=9), left=290.0), [])
        for nothing in (None, {}):
            self.assertEqual(self.hear(PitCalls(), nothing, in_pit=True, left=290.0), [])
            self.assertEqual(brief_calls(brief_state(nothing), True), {})

    def test_one_line_for_another_track_class_or_car(self):
        words = "Race plan ELMS Super 60 Spa is for Spa, not this track."
        calls = PitCalls()
        self.assertEqual(self.hear(calls, {"status": "wrong_track", "title": "ELMS Super 60 Spa", "words": words}), [words])
        self.assertEqual(self.hear(calls, {"status": "wrong_track", "title": "x", "words": words}, t=110.0), [])
        cls = "Race plan ELMS Super 60 Spa is for LMGT3, not this class."
        self.assertEqual(self.hear(PitCalls(), {"status": "wrong_class", "words": cls}, in_pit=True), [cls])
        car = "Plan made in the McLaren 720S GT3; you're in the Ferrari 296 GT3: fuel figures may differ."
        self.assertEqual(self.hear(PitCalls(), shown(self.b, car_words=car), in_pit=True, updates=24), [FULL_BRIEF, car])


# -- the server and the pages ------------------------------------------------------------------------

def sim_plan(name, track=TRACK, cls=CLS, car=CAR, pid=None, tyres=(("FL", "FR", "RL", "RR"),), corners=None) -> dict:
    """A saved plan for the demo race (60 minutes of 104 s laps, 3.6 L a lap, 90 L). `corners`: each
    corner's wear a lap (None: the worst tyre's only)."""
    fig = {"lap_s": 104.0, "fuel_per_lap": 3.6, "capacity_l": 90.0, "wear_per_lap": 2.0}
    if corners:
        fig.update(wear_per_lap=max(corners), corners=list(corners))
    p = saved(fig, {"fuel_l": 90.0}, stop_laps=(20,), tyres=tyres, name=name, game="sim",
              track=track, car=car, cls=cls, pid=pid or PLAN_ID)
    p.pop("id")
    return p


class PracticeSource(ServerCase):
    """The demo race as a practice session (LMU's session 3)."""
    session = 3

    def make_source(self):
        return Source(Simulator(race_minutes=60, seed=3, session=self.session))

    def keep(self, plan) -> dict:
        got, words = savedplans.save(self.logs_dir, plan)
        self.assertIsNotNone(got, words)
        return got

    def brief(self):
        return self.state().get("race_brief")


class ThePlanPageIsGoneTests(ServerCase):
    def test_no_page_at_plan_and_no_link_to_it(self):
        self.assertNotIn("/plan", server.PAGES)
        self.assertNotIn("plan.html", server.PAGES.values())
        self.assertFalse((ROOT / "race_engineer" / "web" / "plan.html").exists())
        for path in ("/plan", "/plan.html", "/plan?x=1"):
            self.assertEqual(self.request("GET", path)[0], 404, path)
        for page in (ROOT / "race_engineer" / "web").glob("*.*"):
            if page.suffix in (".html", ".js", ".css"):
                text = page.read_text(encoding="utf-8")
                self.assertNotIn('href="/plan"', text, page.name)
                self.assertNotIn("'/plan'", text, page.name)
                self.assertNotIn("Race plan page", text, page.name)


class PlansListTests(PracticeSource):
    def test_before_a_session_every_saved_plan(self):
        for name, track, cls in (("Here", TRACK, CLS), ("Other class", TRACK, "LMP2"), ("Spa", SPA, CLS)):
            self.keep(sim_plan(name, track=track, cls=cls))
        status, got, head = self.request("GET", "/api/plans")
        self.assertEqual(status, 200, got)
        self.assertEqual(head["Cache-Control"], "no-store")
        self.assertIsNone(got["now"])
        self.assertEqual(sorted(p["name"] for p in got["plans"]), ["Here", "Other class", "Spa"])
        row = got["plans"][0]
        self.assertEqual(set(row), {"id", "name", "summary", "game", "track", "car", "cls", "saved", "stop_laps", "in_use"})
        self.assertIsNone(got["problem"])

    def test_in_a_session_the_plans_for_this_game_track_and_class(self):
        here = self.keep(sim_plan("Here"))
        self.keep(sim_plan("Other class", cls="LMP2"))
        self.keep(sim_plan("Spa", track=SPA))
        self.live()
        got = self.until(lambda: (lambda j: j if j["now"] else None)(self.request("GET", "/api/plans")[1]),
                         "the session to be known")
        self.assertEqual(got["now"], {"game": "sim", "track": TRACK, "cls": CLS})
        self.assertEqual([p["id"] for p in got["plans"]], [here["id"]])
        self.assertEqual(got["plans"][0]["summary"], savedplans.summary(here))

    def test_one_method_only_and_logs_off(self):
        status, got, head = self.request("POST", "/api/plans", {})
        self.refused(status, got, 405)
        self.assertEqual(head["Allow"], "GET")
        self.app.log_dir = None
        got = self.request("GET", "/api/plans")[1]
        self.assertEqual((got["plans"], got["problem"]), ([], server.NO_LOGS_PLANS))


class ExecuteTests(PracticeSource):
    def test_a_saved_plan_becomes_the_race_plan_and_its_brief_shows_and_is_said(self):
        plan = self.keep(sim_plan("Demo 60"))
        self.live()
        status, got, _ = self.request("POST", "/api/plan", {"use": plan["id"]})
        self.assertEqual(status, 200, got)
        kept = json.loads((self.logs_dir / raceplan.FILE_NAME).read_text(encoding="ascii"))
        self.assertEqual((kept["title"], kept["plan_id"], kept["stop_laps"], kept["new_tyres"]),
                         ("Demo 60", plan["id"], [20], [True]))
        self.assertEqual(got["saved"]["title"], "Demo 60")
        self.assertEqual(got["brief"]["title"], "Demo 60")
        b = self.until(lambda: (lambda x: x if x and x.get("asked") == 1 else None)(self.brief()), "the brief in the state")
        self.assertEqual((b["status"], b["session"], b["track"], b["stop_laps"]), ("ok", 3, TRACK, [20]))
        self.assertIsNone(b["car_words"])
        # The repeat key: the short brief.
        self.assertEqual(self.app.stop_words(), brief_short_words(b))
        self.assertTrue(self.app.stop_words().startswith("Race plan: Demo 60. Race start: fuel 90 litres"))
        # Pressed again: said again.
        self.request("POST", "/api/plan", {"use": plan["id"]})
        self.until(lambda: (self.brief() or {}).get("asked") == 2, "the second press")
        # The list says which is in use.
        self.assertTrue(self.request("GET", "/api/plans")[1]["plans"][0]["in_use"])

    def test_refusals_change_nothing(self):
        other = self.keep(sim_plan("Other class", cls="LMP2"))
        self.live()
        self.until(lambda: self.request("GET", "/api/plans")[1]["now"], "the session to be known")
        for body, want in (({"use": "nope"}, 400), ({"use": 7}, 400), ({"use": "fedcba987654"}, 404),
                           ({"use": other["id"]}, 409), ({"use": PLAN_ID, "clear": True}, 400)):
            with self.subTest(body=body):
                status, got, _ = self.request("POST", "/api/plan", body)
                self.refused(status, got, want)
        self.assertIn("LMP2", self.request("POST", "/api/plan", {"use": other["id"]})[1]["error"])
        self.assertFalse(self.plan_file().exists())
        self.assertIsNone(self.app._race_plan)

    def test_logs_off(self):
        self.app.log_dir = None
        self.refused(*self.request("POST", "/api/plan", {"use": PLAN_ID})[:2], 409)

    def test_a_plan_for_another_track_says_so_in_one_line(self):
        plan = self.keep(sim_plan("Spa race", track=SPA))
        status, got, _ = self.request("POST", "/api/plan", {"use": plan["id"]})       # (no session yet: any plan)
        self.assertEqual(status, 200, got)
        self.live()
        b = self.until(self.brief, "the brief's line")
        self.assertEqual(b, {"status": "wrong_track", "title": "Spa race",
                             "words": f"Race plan Spa race is for {SPA}, not this track."})

    def test_the_same_class_in_another_car(self):
        plan = self.keep(sim_plan("Demo 60", car="Other Hypercar"))
        self.request("POST", "/api/plan", {"use": plan["id"]})
        self.live()
        b = self.until(self.brief, "the brief")
        self.assertEqual(b["car_words"], f"Plan made in the Other Hypercar; you're in the {CAR}: fuel figures may differ.")


class NoBriefInARaceTests(PracticeSource):
    session = None                         # the demo race: a race

    def test_a_race_gives_no_brief(self):
        plan = self.keep(sim_plan("Demo 60"))
        self.request("POST", "/api/plan", {"use": plan["id"]})
        self.live()
        base = self.until(lambda: self.state().get("baseline"), "the race to follow the plan")
        self.assertEqual((base["name"], base["stop_laps"]), ("Demo 60", [20]))
        self.assertIsNone(self.brief())

    def test_a_stop_for_some_corners_goes_to_the_race_as_the_brief_says_it(self):
        plan = self.keep(sim_plan("Demo fronts", tyres=(("FL", "FR"),), corners=(1.9, 1.6, 1.3, 1.2)))
        self.assertEqual(raceday.brief(plan)["stops"][0]["tyres"], "Front Mediums. Keep Rears.")
        status, got, _ = self.request("POST", "/api/plan", {"use": plan["id"]})
        self.assertEqual(status, 200, got)
        kept = json.loads((self.logs_dir / raceplan.FILE_NAME).read_text(encoding="ascii"))
        self.assertEqual((kept["new_tyres"], kept["tyre_corners"], kept["corner_wear"]),
                         ([True], [["FL", "FR"]], [1.9, 1.6, 1.3, 1.2]))
        self.live()
        self.until(lambda: self.state().get("baseline"), "the race to follow the plan")
        base = self.app.engineer._baseline
        self.assertEqual((base["new_tyres"], base["corners"], base["corner_wear"]),
                         ([("FL", "FR")], True, [1.9, 1.6, 1.3, 1.2]))

    def test_a_plan_for_another_class_is_not_followed(self):
        plan = self.keep(sim_plan("Other class", cls="LMP2"))
        self.request("POST", "/api/plan", {"use": plan["id"]})
        self.live()
        self.until(lambda: self.app._plan_given is not None and self.app._plan_given[1] == self.app._plan_rev,
                   "the plan looked at by the loop")
        self.assertIsNone(self.state().get("baseline"))


class MainPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main = (ROOT / "race_engineer" / "web" / "index.html").read_text(encoding="utf-8")

    def test_execute_race_plan_beside_practice_session_the_same_size(self):
        practice = self.main[self.main.index('<section id="practice">'):self.main.index("</section>", self.main.index('<section id="practice">'))]
        self.assertIn('<button id="ps-go" type="button" aria-haspopup="dialog">Practice Session</button>', practice)
        self.assertIn('<button id="rp-go" type="button" aria-haspopup="dialog">Execute Race Plan</button>', practice)
        self.assertIn("#practice>button{flex:1 1 0;min-width:0}", self.main)
        self.assertIn("html:not(.stack) #ps-go,html:not(.stack) #rp-go{min-height:max(74px, calc(64px / var(--fit-z,1)))}", self.main)

    def test_the_picker(self):
        self.assertIn('<dialog id="rp-dlg" aria-labelledby="rp-title">', self.main)
        self.assertIn("Which plan for this race?", self.main)
        self.assertIn("fetch('/api/plans')", self.main)
        self.assertIn("body: JSON.stringify({ use: id })", self.main)
        self.assertIn("$('ps-dlg').open || $('rp-dlg').open) return;", self.main)       # the arrow keys leave it alone
        self.assertNotIn("innerHTML", self.main[self.main.index("function rpList"):self.main.index("// The RACE BRIEF card")])

    def test_the_brief_card(self):
        self.assertIn('<section id="brief" aria-label="Race brief">', self.main)
        self.assertIn('<span id="br-lbl">RACE BRIEF</span>', self.main)
        self.assertIn("if (drawBrief(s.session ? s.race_brief : null)) refit = true;", self.main)
        card = self.main[self.main.index("// The RACE BRIEF card"):self.main.index("// One landscape screen")]
        for bit in ("'BOX L' + s.lap", "'START'", "'PLAN ' + b.letter", "corners.includes(c) ? '#ffffff'", "'circle'",
                    "'FLAG L' + total", "brLeft(s.left, s.wear)", "const fw = brFlag(b.flag);",
                    "if (!text) return brLeft(flag.left, flag.wear);", "text.split(' \\u00b7 ')",
                    "[text.slice(0, i), text.slice(i + 1)]",
                    "'Tyres left'", "% left (worst tyre)", "brLeftPct(wear[c])", "brTyres(s.tyres)",
                    "const v = Math.max(0, Math.min(100, 100 - worn)), n = Math.round(v);",
                    "return v < BR_LIMIT_LEFT ? Math.min(n, BR_LIMIT_LEFT - 1) : n;"):
            self.assertIn(bit, card)
        # The card's own sums of % left (for a brief with no "left") keep tyreleft's limit: under it never "25%".
        self.assertIn(f"const BR_LIMIT_LEFT = {raceplan.TYRE_LIMIT_PCT:g};", card)
        self.assertNotIn("innerHTML", card)

    def test_the_brief_card_shows_each_stops_if_wet_fill_after_the_tyre_call(self):
        card = self.main[self.main.index("// The RACE BRIEF card"):self.main.index("// One landscape screen")]
        self.assertIn("const BR_WET = '#56d4dd', BR_WHY = '#b1bac4';", card)
        for bit in ("function brWet(wet, rain)", "'If wet: ' + lines[0]", "if (wet.estimate !== false) lines[lines.length - 1] += ' (estimate)';",
                    "const lines = [...dry, ...tyres, ...why, ...wet];", "kind === 'wet' ? BR_WET"):
            self.assertIn(bit, card)
        # The teal is none of the plans' own colours, nor the tyre call's white.
        self.assertNotIn("#56d4dd", card[card.index("BR_COL = {"):card.index("};", card.index("BR_COL = {"))])

    def test_the_brief_card_says_why_each_stop_takes_its_tyres(self):
        # raceday's "why", one clause a line ("Rears 70% left: kept" over "55% left at the flag"), after the tyre
        # call and before the "if wet" fill, quieter than both.
        card = self.main[self.main.index("// The RACE BRIEF card"):self.main.index("// One landscape screen")]
        for bit in ("function brWhy(why)", "return (why || '').split(', ').filter(x => x);", "why = brWhy(s.why)",
                    "kind === 'why' ? BR_WHY"):
            self.assertIn(bit, card)
        self.assertEqual(raceday.why_lines("Rears 70% left: kept, 55% left at the flag"),
                         ["Rears 70% left: kept", "55% left at the flag"])
        self.assertNotIn("brWear", card)                  # (the old card's % figures read as left: gone)

    def test_no_link_to_the_old_page(self):
        self.assertNotIn("g-plan", self.main)
        setup = (ROOT / "race_engineer" / "web" / "setup.html").read_text(encoding="utf-8")
        self.assertNotIn("plan-panel", setup)
        pit = (ROOT / "race_engineer" / "web" / "pit.html").read_text(encoding="utf-8")
        self.assertNotIn("Change on the Race plan page", pit)


if __name__ == "__main__":
    unittest.main()
