"""The game's weather forecast (Le Mans Ultimate's web API, GET /rest/sessions/weather): read about once
a minute, kept only as a chance of rain at five points through each session (its start, 25, 50 and 75
percent, the finish), and used to mark the stints of a plan that may need wets.

  - lmu_source.parse_forecast on canned replies: the five points of each session, the keys in either
    case, a bare number or "40%" in the words, a point or a field missing, odd types and values out of
    range left out, nothing that reads: None. It never raises.
  - weather.py: a point's chance holds to the next point (from now to the next point is never left
    without one), the finish point only for a stint run to the flag, the marks by laps of the race (a
    race to laps as well as one to time), the one line Bernie says, and never any wetness or tyre call.
  - The Race Day plan (raceday.plan_race, check, the dialog's Draft and strategy lines, the brief
    window's game_forecast): the stints marked, "Forecast rain 40% from lap 18" over a stop's "if wet"
    fill, the notes saying it is the game's forecast, and every fill, stop and tyre exactly as with no
    forecast. With no forecast: nothing marked, nothing new in the plans.
  - The race brief (raceday.brief_forecast, pitcalls.brief_words): one line, "Rain 60 percent forecast at
    half distance.", and the wet line for the first stop the forecast marks (a later stop named by its
    box lap); quiet with none, or a forecast with no rain in it.
  - The plan picker is given the marks with the live plans (and the forecast itself with its age in the
    race picture: test_claude_told.py); the Race Day Brief check's start is not (claudecheck.check_payload).
  - The app (a real server over the demo race): in practice the brief is marked from the race's own start,
    never from the clock of the session under way, and the live plans are not; in a race the live plans
    are ("Forecast rain 60% from lap 21, after the lap 20 stop"), from the laps done; with no forecast
    nothing is.
  - The Race Day Brief window (a stand-in game, never shown): the plans and step 4 marked, the notes
    saying it is the game's forecast; with none nothing marked.
  - The reader through a stand-in game (Windows): the forecast asked GET only, a broken answer leaves
    the snapshot as it was; the Race Day Brief's one read of the game gives it, and no forecast page
    keeps the rules.

Every file is in a temporary folder. The game is a stand-in (shared memory under another name and a
local web server on a free port): never a game on this PC. No sound, no network.
"""
import json
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from race_engineer import briefwindow as bw  # noqa: E402
from race_engineer import lmu_source as lmu  # noqa: E402
from race_engineer import raceday  # noqa: E402
from race_engineer import weather as wx  # noqa: E402
from race_engineer.pitcalls import brief_wet_words, brief_words  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402
from test_briefwindow import RULES, SOURCES, Folder, car, mclaren, rows_of, write_book  # noqa: E402
from test_plan_page import CLS, TRACK, ServerCase, Source  # noqa: E402
from test_race_brief import FULL_BRIEF, saved, shown, sim_plan  # noqa: E402

SPA = "Circuit de Spa-Francorchamps"


def wnv(value, words=None):
    """One WNV_ item as the SESSSET_ items have it: a currentValue and the game's own words."""
    return {"currentValue": value, "stringValue": words if words is not None else f"{value}"}


def point(rain, sky=2, temp=21.0):
    return {"WNV_RAIN_CHANCE": wnv(rain, f"{rain}%"), "WNV_SKY": wnv(sky), "WNV_TEMPERATURE": wnv(temp)}


def reply(race=(0, 0, 60, 60, 30), qualify=(0, 0, 0, 0, 0), practice=(10, 10, 10, 10, 10)) -> dict:
    """A canned /rest/sessions/weather answer: each session's five points with these chances of rain."""
    def ses(chances):
        return {node: point(c) for (node, _at), c in zip(wx.FORECAST_NODES, chances)}
    return {"PRACTICE": ses(practice), "QUALIFY": ses(qualify), "RACE": ses(race)}


def nodes(*chances) -> list:
    """A session's points as the reader keeps them, from five chances of rain."""
    return lmu.parse_forecast(reply(race=chances))["race"]


RAIN_HALF = nodes(0, 0, 60, 60, 30)        # dry to half distance, then 60% (the finish 30%)
DRY = nodes(0, 5, 10, 5, 0)                # never as much as the mark


def without_rain(got):
    """A plan's result with the forecast's own parts taken out: what it was with no forecast."""
    got = json.loads(json.dumps(got))
    got.pop("forecast", None)
    for p in got.get("plans") or [got]:
        if isinstance(p.get("start"), dict):
            p["start"].pop("rain", None)
        for s in p.get("stops") or []:
            s.pop("rain", None)
    return got


# -- reading the answer -------------------------------------------------------------------------------

class ParseTests(unittest.TestCase):
    def test_each_sessions_five_points_in_order(self):
        got = lmu.parse_forecast(reply())
        self.assertEqual(set(got), {"practice", "qualify", "race"})
        race = got["race"]
        self.assertEqual([(p["node"], p["at"], p["rain_pct"]) for p in race],
                         [("START", 0.0, 0.0), ("NODE_25", 0.25, 0.0), ("NODE_50", 0.5, 60.0),
                          ("NODE_75", 0.75, 60.0), ("FINISH", 1.0, 30.0)])
        self.assertEqual((race[0]["sky"], race[0]["temp_c"]), (2, 21.0))

    def test_the_keys_in_either_case_and_the_words_when_there_is_no_number(self):
        data = {"race": {"node_50": {"wnv_rain_chance": {"currentvalue": 40}},
                         "Node_75": {"WNV_RAIN_CHANCE": {"stringValue": "70 %"}},
                         "finish": {"WNV_RAIN_CHANCE": 20}}}
        got = lmu.parse_forecast(data)["race"]
        self.assertEqual([(p["at"], p["rain_pct"], p["sky"], p["temp_c"]) for p in got],
                         [(0.5, 40.0, None, None), (0.75, 70.0, None, None), (1.0, 20.0, None, None)])

    def test_what_does_not_read_is_left_out_and_nothing_is_none(self):
        data = reply()
        data["RACE"]["START"]["WNV_RAIN_CHANCE"] = wnv("heavy", "heavy")       # no number: left out
        data["RACE"]["NODE_25"]["WNV_RAIN_CHANCE"] = wnv(140)                   # out of range: left out
        data["RACE"]["NODE_50"]["WNV_SKY"] = wnv(2.5)                           # the point stays, no sky
        data["RACE"]["NODE_50"]["WNV_TEMPERATURE"] = wnv(400)                   # not Celsius: none
        del data["RACE"]["NODE_75"]                                             # a point missing
        got = lmu.parse_forecast(data)["race"]
        self.assertEqual([p["node"] for p in got], ["NODE_50", "FINISH"])
        self.assertEqual((got[0]["sky"], got[0]["temp_c"]), (None, None))
        for nothing in (None, [], "text", 7, {}, {"RACE": "x"}, {"RACE": {"START": []}},
                        {"RACE": {"START": {"WNV_SKY": wnv(1)}}}, {"WEATHER": reply()["RACE"]},
                        {"RACE": {"START": {"WNV_RAIN_CHANCE": [40]}}}, {"RACE": {"START": {"WNV_RAIN_CHANCE": True}}}):
            self.assertIsNone(lmu.parse_forecast(nothing), nothing)

    def test_it_never_raises(self):
        class Odd(dict):
            def items(self):
                raise RuntimeError("a changed answer")
        for odd in (Odd(), {"RACE": Odd()}, {"RACE": {"START": Odd()}}, {1: 2, None: {"x": 1}}):
            self.assertIsNone(lmu.parse_forecast(odd))

    def test_read_about_once_a_minute_get_only(self):
        rows = {key: (path, every, keep) for key, path, _parse, every, keep in lmu._WebApi.FETCHES}
        self.assertEqual(rows["forecast"][0], lmu.FORECAST_PATH)
        self.assertEqual(lmu.FORECAST_PATH, "/rest/sessions/weather")
        self.assertEqual(lmu._WebApi.CYCLE_S * rows["forecast"][1], 60.0)
        self.assertEqual(rows["forecast"][2], 180.0)                            # three missed reads: gone
        self.assertNotIn(lmu.FORECAST_PATH, lmu._WebApi.FAST_PATHS)
        self.assertIs(next(p for k, _, p, *_ in lmu._WebApi.FETCHES if k == "forecast"), lmu.parse_forecast)


# -- the sums -------------------------------------------------------------------------------------------

class SumsTests(unittest.TestCase):
    def test_a_points_chance_holds_to_the_next_point(self):
        n = nodes(0, 40, 10, 70, 20)
        # From now (a third of the way) to the next point: the quarter's 40%, carried on, never nothing.
        self.assertEqual(wx.rain_over(n, 0.3, 0.45), {"pct": 40, "at": 0.3})
        self.assertEqual(wx.rain_over(n, 0.55, 0.7), {"pct": 10, "at": 0.55})
        self.assertEqual(wx.rain_over(n, 0.55, 0.8), {"pct": 70, "at": 0.75})
        # The finish point counts only for a stretch that runs to the flag.
        self.assertEqual(wx.rain_over(nodes(0, 0, 0, 0, 80), 0.8, 0.99)["pct"], 0)
        self.assertEqual(wx.rain_over(nodes(0, 0, 0, 0, 80), 0.8, 1.0), {"pct": 80, "at": 1.0})
        # A point exactly at a stop belongs to the stint after it.
        self.assertEqual(wx.rain_over(n, 0.25, 0.5)["pct"], 40)
        self.assertEqual(wx.rain_over(n, 0.0, 0.25)["pct"], 0)
        self.assertIsNone(wx.rain_over([], 0.0, 1.0))

    def test_the_stints_by_laps_of_the_race(self):
        marks = wx.stint_rain(RAIN_HALF, [10, 20], 30)
        self.assertEqual(marks, [None, {"pct": 60, "from_lap": 16}, {"pct": 60, "from_lap": 21}])
        # In the race, from the laps done: the stint from now on.
        self.assertEqual(wx.stint_rain(RAIN_HALF, [20], 30, from_lap=17), [{"pct": 60, "from_lap": 18},
                                                                           {"pct": 60, "from_lap": 21}])
        self.assertEqual(wx.stint_rain(DRY, [10, 20], 30), [None, None, None])
        self.assertEqual(wx.stint_rain(RAIN_HALF, [10], None), [])
        self.assertEqual(wx.stint_rain(None, [10], 30), [])

    def test_the_words_a_chance_and_where(self):
        view = wx.forecast_view(RAIN_HALF)
        self.assertEqual(view["line"], "Rain 60 percent forecast at half distance.")
        self.assertEqual(view["text"], "Game's forecast: rain 60% at half distance")
        self.assertEqual(view["from"], "game")
        self.assertEqual(wx.forecast_view(nodes(40, 10, 10, 10, 10))["line"], "Rain 40 percent forecast at the start.")
        self.assertEqual(wx.forecast_view(nodes(0, 0, 30, 70, 10))["line"],
                         "Rain 70 percent forecast at three-quarter distance.")
        dry = wx.forecast_view(DRY)
        self.assertEqual((dry["line"], dry["text"], dry["peak"]), ("", "Game's forecast: no rain", None))
        self.assertIsNone(wx.forecast_view(None))
        self.assertIsNone(wx.forecast_view([{"at": 2.0, "rain_pct": 50}]))
        self.assertEqual(wx.rain_text({"pct": 40, "from_lap": 18}), "Forecast rain 40% from lap 18")
        self.assertEqual(wx.rain_text(None), "")

    def test_a_chance_is_never_a_wetness_or_a_tyre(self):
        text = json.dumps([wx.forecast_view(RAIN_HALF), wx.stint_rain(RAIN_HALF, [10], 30)]).lower()
        for word in ("wetness", "damp", "wets", "inter", "box", "slick", "safety car", "full course"):
            self.assertNotIn(word, text)

    def test_the_live_plans_marked_from_now(self):
        plans = [{"id": "A", "stops": [{"lap": 20}]}, {"id": "B", "stops": [{"lap": 12}, {"lap": 24}]},
                 {"id": "C", "stops": []}]
        wx.mark_plans(plans, RAIN_HALF, 30, 8)
        self.assertEqual(plans[0]["rain_text"], "Forecast rain 60% from lap 16, before the first stop")
        self.assertEqual(plans[0]["stops"][0]["rain"], {"pct": 60, "from_lap": 21})
        self.assertIsNone(plans[1]["rain_now"])
        self.assertEqual(plans[1]["rain_text"], "Forecast rain 60% from lap 16, after the lap 12 stop")
        self.assertEqual(plans[2]["rain_text"], "Forecast rain 60% from lap 16, to the flag")
        quiet = [{"id": "A", "stops": [{"lap": 20}]}]
        for forecast, total in ((None, 30), ([], 30), (RAIN_HALF, None)):
            wx.mark_plans(quiet, forecast, total, 8)
            self.assertEqual(quiet, [{"id": "A", "stops": [{"lap": 20}]}])
        wx.mark_plans(quiet, DRY, 30, 8)
        self.assertEqual(quiet[0]["rain_text"], "")


# -- the Race Day plan ------------------------------------------------------------------------------------

class RaceDayTests(Folder):
    def setUp(self):
        super().setUp()
        write_book(self.folder, [car()])
        self.row = mclaren(rows_of(self.folder))
        self.entry = self.row["entry"]

    def test_the_stints_that_may_need_wets_are_marked_and_nothing_else_changes(self):
        plain = raceday.plan_race(self.entry, RULES)
        got = raceday.plan_race(self.entry, RULES, forecast=RAIN_HALF)
        self.assertTrue(got["ok"])
        self.assertEqual(without_rain(got), without_rain(plain))          # every fill, stop and tyre the same
        self.assertEqual(got["forecast"]["text"], "Game's forecast: rain 60% at half distance")
        total = got["race_laps"]
        marked = 0
        for p in got["plans"]:
            laps = p["stop_laps"]
            self.assertEqual([p["start"]["rain"]] + [s["rain"] for s in p["stops"]],
                             wx.stint_rain(RAIN_HALF, laps, total))
            for s, nxt in zip(p["stops"], laps[1:] + [total]):
                # A stint that runs past half distance has the 60%; one that ends before it has none.
                self.assertEqual(s["rain"] is not None, nxt > total / 2, (laps, s["lap"]))
                if s["rain"]:
                    marked += 1
                    self.assertTrue(raceday.wet_text(s["wet"], s["rain"]).startswith(
                        f"Forecast rain 60% from lap {s['rain']['from_lap']}. If wet: Energy "))
                else:
                    self.assertTrue(raceday.wet_text(s["wet"], s["rain"]).startswith("If wet: Energy "))
        self.assertGreater(marked, 0)
        # No forecast: nothing marked and nothing new in the plans.
        self.assertIsNone(plain["forecast"])
        self.assertNotIn("rain", json.dumps([p["stops"] for p in plain["plans"]]))

    def test_a_race_to_laps_is_marked_too(self):
        laps = dict(RULES, laps=30)
        laps.pop("minutes")
        got = raceday.plan_race(self.entry, laps, forecast=nodes(0, 0, 0, 80, 80))
        self.assertTrue(got["ok"])
        self.assertEqual(got["race_laps"], 30)
        a = got["plans"][0]
        self.assertEqual([a["start"]["rain"]] + [s["rain"] for s in a["stops"]],
                         wx.stint_rain(nodes(0, 0, 0, 80, 80), a["stop_laps"], 30))
        self.assertTrue(any(s["rain"] for s in a["stops"]) or a["start"]["rain"])

    def test_a_dry_forecast_marks_nothing(self):
        got = raceday.plan_race(self.entry, RULES, forecast=DRY)
        self.assertEqual(got["forecast"]["text"], "Game's forecast: no rain")
        for p in got["plans"]:
            self.assertTrue(all(s["rain"] is None for s in p["stops"]))
            self.assertTrue(all(raceday.wet_text(s["wet"], s["rain"]).startswith("If wet: ") for s in p["stops"]))

    def test_a_change_the_driver_makes_keeps_the_marks(self):
        a = raceday.plan_race(self.entry, RULES, forecast=RAIN_HALF)["plans"][0]
        d = bw.Draft(row=self.row, rules=raceday.rules(RULES), sources=SOURCES, race=None, card=a, forecast=RAIN_HALF)
        d.move(0, -2) if d.stop_laps else None
        total = raceday.plan_race(self.entry, RULES)["race_laps"]
        self.assertEqual([s["rain"] for s in d.result["stops"]], wx.stint_rain(RAIN_HALF, d.stop_laps, total)[1:])
        plain = bw.Draft(row=self.row, rules=raceday.rules(RULES), sources=SOURCES, race=None,
                         card=raceday.plan_race(self.entry, RULES)["plans"][0])
        plain.move(0, -2) if plain.stop_laps else None
        self.assertNotIn("rain", json.dumps(plain.result["stops"]))
        # raceday.check, as the dialog's changes use it.
        got = raceday.check(self.entry, RULES, stop_laps=[10], forecast=RAIN_HALF)
        self.assertEqual(got["stops"][0]["rain"], wx.stint_rain(RAIN_HALF, [10], total)[1])

    def test_the_strategy_lines_show_the_mark_over_the_if_wet_fill_in_teal(self):
        got = raceday.plan_race(self.entry, RULES, forecast=RAIN_HALF)
        lay = bw.layout(got["plans"], total_laps=got["race_laps"], width=1400)
        teal = [t["text"] for row in lay["rows"] for t in row["texts"] if t["colour"] == bw.WET]
        marks = [wx.rain_text(s["rain"]) for p in got["plans"] if not p.get("same_as") for s in p["stops"] if s["rain"]]
        marks += [wx.rain_text(p["start"]["rain"]) for p in got["plans"] if not p.get("same_as") and p["start"]["rain"]]
        self.assertTrue(marks)
        self.assertEqual(sorted(t for t in teal if t.startswith("Forecast rain")), sorted(marks))
        s = next(s for p in got["plans"] for s in p["stops"] if s["rain"])
        lines = bw.wet_lines(s["wet"], s["rain"])
        self.assertEqual(lines[0], wx.rain_text(s["rain"]))
        self.assertTrue(lines[1].startswith("If wet: "))
        self.assertEqual(bw.wet_lines(s["wet"]), lines[1:])
        self.assertEqual(bw.wet_lines(None, s["rain"]), lines[:1])           # (a car with no wet fill)

    def test_the_game_forecast_only_for_that_races_own_session(self):
        live = {"track": SPA, "cls": "LMGT3", "race": False, "rules": {"fuel_x": None},
                "forecast": lmu.parse_forecast(reply())}
        self.assertEqual(bw.game_forecast(self.row, live), RAIN_HALF)
        for other in (dict(live, track="Monza"), dict(live, cls="Hypercar"), dict(live, forecast=None),
                      dict(live, forecast={"practice": RAIN_HALF}), None):
            self.assertIsNone(bw.game_forecast(self.row, other), other)
        self.assertIsNone(bw.game_forecast(dict(self.row, game="iracing"), live))


# -- the race brief ---------------------------------------------------------------------------------------

class BriefTests(unittest.TestCase):
    def test_one_line_for_the_forecast_and_the_wet_line_where_it_marks(self):
        b = raceday.brief(saved())
        self.assertEqual(brief_words(shown(b)), FULL_BRIEF)
        got = raceday.brief_forecast(b, RAIN_HALF)
        self.assertIsNot(got, b)
        self.assertNotIn("rain", b["stops"][0])                               # (the kept brief is not changed)
        self.assertEqual(got["stops"][0]["rain"], {"pct": 60, "from_lap": 18})
        self.assertEqual(got["start"]["rain"], {"pct": 60, "from_lap": 14})
        self.assertEqual(brief_words(shown(got)), FULL_BRIEF.replace(
            "I'll call each stop in the race. If it rains",
            "I'll call each stop in the race. Rain 60 percent forecast at half distance. If it rains"))

    def test_the_wet_line_is_the_first_stop_the_forecast_marks(self):
        b = raceday.brief(saved(stop_laps=(9, 18), tyres=((), ())))
        got = raceday.brief_forecast(b, nodes(0, 0, 0, 70, 70))
        self.assertEqual([s["rain"] is not None for s in got["stops"]], [False, True])
        words = brief_words(shown(got))
        self.assertIn("Rain 70 percent forecast at three-quarter distance.", words)
        # A later stop is named by its lap, so its fill is never taken for the first stop's.
        self.assertTrue(words.endswith(brief_wet_words(got["stops"][1]["wet"], lap=18)), words)
        self.assertIn(" If it rains, the wet stop on box lap 18 is about ", words)
        self.assertNotIn("the first wet stop", words)
        self.assertEqual(brief_wet_words({"energy_pct": 55}, lap=18), "If it rains, the wet stop on box lap 18 is about 55 percent.")
        self.assertEqual(brief_wet_words({"fuel_l": 50.0}, lap=18),
                         "If it rains, the wet stop on box lap 18 is about 50 litres in the tank.")
        self.assertEqual(brief_wet_words({"energy_pct": 55}), "If it rains, the first wet stop is about 55 percent.")

    def test_quiet_with_no_forecast_or_no_rain_in_it(self):
        b = raceday.brief(saved())
        self.assertIs(raceday.brief_forecast(b, None), b)
        self.assertIs(raceday.brief_forecast(b, []), b)
        dry = raceday.brief_forecast(b, DRY)
        self.assertEqual(dry["forecast"]["line"], "")
        self.assertEqual(brief_words(shown(dry)), FULL_BRIEF)
        self.assertEqual(raceday.brief_forecast(None, RAIN_HALF), None)


# -- what Claude is given of the forecast ------------------------------------------------------------------

class ClaudeTests(Folder):
    """The plan picker is given the game's forecast (strategist.SYSTEM: a chance, never a tyre call): the
    live plans go with their marks, as on the screens (the race picture's own "forecast", with its age:
    tests/test_claude_told.py). The Race Day Brief check before the race is not (CHECK_SYSTEM still says
    there is none): the marks are taken out of what it reads."""

    def test_the_live_plans_go_to_claude_with_the_marks(self):
        from types import SimpleNamespace
        from race_engineer import strategist
        plans = [{"id": "A", "key": "late", "stops": [{"lap": 20}], "save_pct": 0, "est_time_cost_s": 30.0},
                 {"id": "B", "key": "now", "stops": [{"lap": 12}, {"lap": 24}], "save_pct": 0, "est_time_cost_s": 35.0}]
        wx.mark_plans(plans, RAIN_HALF, 30, 8)
        self.assertTrue(plans[0]["rain_text"] and plans[0]["stops"][0]["rain"])
        kept = json.loads(json.dumps(plans))
        sent = []

        def create(**kwargs):
            sent.append(kwargs)
            return SimpleNamespace(stop_reason="refusal", content=[])
        client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))
        err = type("Err", (Exception,), {})
        sdk = SimpleNamespace(AuthenticationError=err, RateLimitError=err, APIStatusError=err,
                              APIConnectionError=err, AnthropicError=err)
        s = strategist.Strategist(enabled=False)
        s._ask({}, plans, strategist._signature(plans), "lap", s._gen, client, sdk)
        self.assertEqual(len(sent), 1)
        payload = json.loads(sent[0]["messages"][0]["content"])
        self.assertEqual([[x["lap"] for x in p["stops"]] for p in payload["plans"]], [[20], [12, 24]])
        self.assertEqual(payload["plans"], kept)                          # the marks as the screens have them
        for word in ("rain_now", "rain_text", '"rain"', "Forecast rain"):
            self.assertIn(word, json.dumps(payload))
        self.assertEqual(plans, kept)                                     # the screens' plans as they were
        self.assertNotIn("The weather is current only", " ".join(strategist.SYSTEM.split()))
        self.assertIn("never call or fit wets for a forecast alone", " ".join(strategist.SYSTEM.split()))

    def test_the_race_day_check_goes_without_the_marks(self):
        from race_engineer import claudecheck
        write_book(self.folder, [car()])
        row = mclaren(rows_of(self.folder))
        got = raceday.plan_race(row["entry"], RULES, forecast=nodes(50, 50, 60, 60, 30))
        self.assertTrue(any(p["start"].get("rain") for p in got["plans"]))
        payload = claudecheck.check_payload(got, None, row)
        self.assertNotIn("rain", json.dumps(payload["plans"]))
        self.assertTrue(all(isinstance(p["start"].get("energy_pct"), (int, float)) for p in payload["plans"]))
        self.assertTrue(any(p["start"].get("rain") for p in got["plans"]))   # (the plans are not changed)


# -- the app ------------------------------------------------------------------------------------------------

class PracticeWithForecastTests(ServerCase):
    """The demo race as a practice session (LMU's session 3), the game's forecast in every snapshot."""

    def make_source(self):
        return Source(Simulator(race_minutes=60, seed=3, session=3), extra={"forecast": lmu.parse_forecast(reply())})

    def test_the_brief_is_marked_from_the_races_own_start_and_the_live_plans_are_not(self):
        from unittest import mock
        from race_engineer import savedplans
        calls = []
        patch = mock.patch("race_engineer.engineer.mark_plans", side_effect=lambda *a: calls.append(a))
        patch.start()
        self.addCleanup(patch.stop)
        plan, words = savedplans.save(self.logs_dir, sim_plan("Demo 60"))
        self.assertIsNotNone(plan, words)
        self.live()
        status, got, _ = self.request("POST", "/api/plan", {"use": plan["id"]})
        self.assertEqual(status, 200, got)
        b = self.until(lambda: self.state().get("race_brief"), "the brief in the state")
        self.assertEqual(b["forecast"]["text"], "Game's forecast: rain 60% at half distance")
        # The same marks however long the practice has run: the race's own laps, never this session's clock.
        want = raceday.brief_forecast(raceday.brief(plan), RAIN_HALF)
        self.assertEqual([s["rain"] for s in b["stops"]], [s["rain"] for s in want["stops"]])
        self.assertEqual(b["stops"][0]["rain"]["pct"], 60)
        state = self.state()
        self.assertEqual(state["forecast"]["line"], "Rain 60 percent forecast at half distance.")
        self.assertFalse(any("rain_text" in p or "rain_now" in p for p in state["plans"]))
        self.assertEqual(calls, [])                                       # the live plans: a race only


class RaceWithForecastTests(ServerCase):
    def make_source(self):
        return Source(Simulator(race_minutes=60, seed=3), extra={"forecast": lmu.parse_forecast(reply())})

    def test_the_live_plans_mark_their_stints(self):
        from unittest import mock
        calls = []

        def spy(plans, nodes, total, done):
            wx.mark_plans(plans, nodes, total, done)
            calls.append((json.loads(json.dumps(plans)), total, done))
        patch = mock.patch("race_engineer.engineer.mark_plans", side_effect=spy)
        patch.start()
        self.addCleanup(patch.stop)
        self.live()
        got = self.until(lambda: [p for p in self.state()["plans"] if p.get("rain_text")], "a plan marked", 30.0)
        for p in got:
            self.assertTrue(p["rain_text"].startswith("Forecast rain 60% from lap "), p["rain_text"])
            self.assertTrue(p["rain_text"].endswith((", before the first stop", ", to the flag", " stop")))
        self.assertEqual(self.state()["forecast"]["from"], "game")
        # From the laps done, on the race's laps: each plan's stints as stint_rain gives them from now.
        self.until(lambda: any(done > 0 for _p, _t, done in calls), "a lap done", 30.0)
        plans, total, done = next(c for c in calls if c[2] > 0)
        self.assertIsInstance(total, int)
        for p in plans:
            laps = [s["lap"] for s in p["stops"]]
            self.assertEqual([p["rain_now"]] + [s["rain"] for s in p["stops"]],
                             wx.stint_rain(RAIN_HALF, laps, total, from_lap=done), p)


class RaceWithNoForecastTests(ServerCase):
    def test_nothing_is_marked(self):
        self.live()
        self.until(lambda: self.state()["plans"], "the plans", 30.0)
        self.until(lambda: self.app.engineer._race_laps_now, "the race length", 30.0)
        state = self.state()
        self.assertIsNone(state["forecast"])
        self.assertFalse(any(k in p for p in state["plans"] for k in ("rain_text", "rain_now")))
        self.assertNotIn('"rain"', json.dumps(state["plans"]))


# -- the Race Day Brief window --------------------------------------------------------------------------

class WindowTests(unittest.TestCase):
    """The dialog with a stand-in for the game's session and its forecast (never the real reader),
    never shown."""

    def setUp(self):
        try:
            import tkinter
            self.root = tkinter.Tk()
        except Exception as exc:                             # no screen (a build server)
            self.skipTest(f"no Tk: {exc}")
        self.root.withdraw()
        self.addCleanup(self.close_root)
        import tempfile
        from race_engineer import datarun
        from test_session_rules import entry
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        (self.folder / datarun.BOOK_NAME).write_text(
            json.dumps({"v": datarun.BOOK_VERSION, "cars": [entry()]}), encoding="utf-8")

    def close_root(self):
        for after_id in self.root.tk.splitlist(self.root.tk.call("after", "info")):
            self.root.after_cancel(after_id)
        self.root.destroy()

    def plans(self, forecast):
        """Step 3 of an offline 90-minute race (one stop or more) with the game in that race's session,
        its forecast `forecast`."""
        from test_briefwindow import pump
        from test_session_rules import reply as rules_reply
        live = {"track": SPA, "cls": "GT3", "race": False, "rules": lmu.parse_session_rules(rules_reply(time_="90 minutes")),
                "forecast": forecast}
        asked = []

        def game():
            asked.append(1)
            return live
        top = bw.open_dialog(self.root, folder=self.folder, tyre_sets=lambda: "3", gate=lambda: True,
                             opener=lambda url: True, modal=False, game=game)
        top.withdraw()
        d = top.race_day_brief
        self.addCleanup(d.close)
        self.assertTrue(pump(self.root, lambda: bool(d.rows)))
        d.p_tree.selection_set("0")
        self.root.update()
        d.next()
        self.assertEqual(d.step, 1)
        d.toggle_offline()
        self.assertTrue(pump(self.root, lambda: bool(asked) and "game" not in d.jobs.busy))
        self.root.update()
        d.o_vars["name"].set("Club race")
        d.b_tick.set(True)
        d.next()
        self.assertTrue(pump(self.root, lambda: d.step == 2 and d.result is not None))
        return d

    def teal(self, d):
        return [d.l_canvas.itemcget(i, "text") for i in d.l_canvas.find_all()
                if d.l_canvas.type(i) == "text" and d.l_canvas.itemcget(i, "fill") == bw.WET]

    def test_the_games_forecast_marks_the_plans_and_the_draft(self):
        d = self.plans(lmu.parse_forecast(reply()))
        self.assertEqual(d.forecast, RAIN_HALF)
        self.assertEqual(d.result["forecast"]["text"], "Game's forecast: rain 60% at half distance")
        self.assertIn("Game's forecast: rain 60% at half distance. " + wx.FORECAST_NOTE, d.l_notes.cget("text"))
        marks = [t for t in self.teal(d) if t.startswith("Forecast rain 60% from lap ")]
        self.assertTrue(marks)
        d.use_plan("A")
        self.assertEqual(d.step, 3)
        self.assertEqual(d.draft.forecast, RAIN_HALF)
        wet_rows = [w.cget("text") for w in d.s_rows.winfo_children() if w.winfo_class() == "TLabel"
                    and str(w.cget("style")) == "BriefWet.TLabel"]
        self.assertEqual(wet_rows, [raceday.wet_text(s["wet"], s.get("rain")) for s in d.draft.result["stops"]])
        self.assertTrue(any(w.startswith("Forecast rain 60% from lap ") for w in wet_rows), wet_rows)

    def test_with_no_forecast_nothing_is_marked(self):
        d = self.plans(None)
        self.assertIsNone(d.forecast)
        self.assertNotIn("forecast", d.l_notes.cget("text").lower())
        self.assertFalse([t for t in self.teal(d) if t.startswith("Forecast")])
        self.assertTrue([t for t in self.teal(d) if t.startswith("If wet: ")])


# -- the pages and the docs ---------------------------------------------------------------------------------

class PageTests(unittest.TestCase):
    def test_main_shows_the_marks_as_the_games_forecast(self):
        main = (ROOT / "race_engineer" / "web" / "index.html").read_text(encoding="utf-8")
        for bit in ("if (p.rain_text) d.append(el('div', 'small fc', p.rain_text + ' (game\\'s forecast)'));",
                    "function brRain(rain)", "brWet(s.wet, s.rain)", "brRain((b.start || {}).rain)",
                    "const fc = b.forecast && b.forecast.text ? b.forecast.text + '.' : '';", ".small.fc{"):
            self.assertIn(bit, main)
        self.assertNotIn("innerHTML", main[main.index("function brRain"):main.index("function brFlag")])

    def test_the_docs_say_it_still_needs_checking_live(self):
        doc = (ROOT / "docs" / "LE-MANS-ULTIMATE.md").read_text(encoding="utf-8")
        self.assertIn("/rest/sessions/weather", doc)
        self.assertIn("still need checking on a live game", doc)


# -- the reader, through a stand-in game ------------------------------------------------------------------

@unittest.skipUnless(sys.platform == "win32", "the game and its shared memory are Windows only")
class ReaderTests(unittest.TestCase):
    def setUp(self):
        from test_lmu_source import FakeGame, FakeWebApi
        self.FakeWebApi = FakeWebApi
        self.game = FakeGame(f"RaceEngineerForecastTest_{id(self)}")
        self.addCleanup(self.game.close)
        self.me, tele = self.game.add_car(7, b"Test Driver", b"Test Entry #7", b"GT3", 1, player=True)
        tele.mFuel, tele.mFuelCapacity, tele.mVirtualEnergy = 60.0, 100.0, 0.80
        self.game.place_car(self.me, 600.0, 3)

    def api(self, pages):
        api = self.FakeWebApi(pages)
        self.addCleanup(api.close)
        return api

    def source(self, api):
        src = lmu.LmuSource(cache_dir=None, map_name=self.game.name, web_api_port=api.port)
        self.addCleanup(src.close)
        return src

    def test_the_forecast_in_the_snapshot_get_only(self):
        api = self.api({lmu.FORECAST_PATH: reply()})
        src = self.source(api)
        self.game.publish(500.0)
        first = src.poll().extra
        self.assertIsNone(first["forecast"])                              # nothing read yet: a snapshot all the same
        self.assertIsNone(first["forecast_age_s"])
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and "forecast" not in src._api.values():
            time.sleep(0.05)
        extra = src.poll().extra
        got = extra["forecast"]
        self.assertEqual(got["race"], RAIN_HALF)
        # How old the reading is, for Claude (Engineer.summary's "forecast": its "age_s").
        self.assertIsInstance(extra["forecast_age_s"], float)
        self.assertTrue(0.0 <= extra["forecast_age_s"] < 15.0, extra["forecast_age_s"])
        self.assertEqual(api.methods, {"GET"})

    def test_a_broken_answer_leaves_the_snapshot_as_it_was(self):
        for page in ("not json at all", {"RACE": "x"}, [1, 2, 3]):
            with self.subTest(page=page):
                api = self.api({lmu.FORECAST_PATH: page})
                src = self.source(api)
                self.game.publish(500.0)
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline and api.hits < 3:
                    time.sleep(0.05)
                snap = src.poll()
                self.assertIsNone(snap.extra["forecast"])
                self.assertEqual(snap.track_name, "Test Ring")

    def test_the_brief_reads_the_forecast_with_the_rules(self):
        from test_session_rules import reply as rules_reply
        api = self.api({lmu.SESSION_PATH: rules_reply(), lmu.FORECAST_PATH: reply()})
        self.game.publish(500.0)
        got = lmu.live_session_rules(port=api.port, map_name=self.game.name)
        self.assertEqual(got["forecast"]["race"], RAIN_HALF)
        self.assertEqual(api.methods, {"GET"})
        rules_only = self.api({lmu.SESSION_PATH: rules_reply()})       # no forecast page: the rules still
        got = lmu.live_session_rules(port=rules_only.port, map_name=self.game.name)
        self.assertIsNone(got["forecast"])
        self.assertEqual(got["rules"]["minutes"], 45.0)
        self.assertIsNone(lmu.read_forecast(port=rules_only.port))


if __name__ == "__main__":
    unittest.main()
