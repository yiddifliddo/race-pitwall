"""Race rules from the game: Le Mans Ultimate's session settings (its web API's /rest/sessions), the
fuel use and tyre wear multipliers kept with the practice data, and the Race Day Brief filled from
the game's session (the idea is CrewChief's: its LMU_REST_API.cs and Fuel.cs).

  - lmu_source.parse_session_rules: a canned /rest/sessions reply at 1x, 2x and 3x tyre wear, the
    fuel multiplier, the formation laps, the length and the tyre rules; a value whose words do not
    read ("Normal", a bare "2", "0x") is never guessed; the keys in either case; no settings: None.
  - The reader asks once a session, GET only, and gives extra["session_rules"]; live_session_rules
    (the start window's Race Day Brief) looks at shared memory first: with no game it asks nothing.
  - The car book keeps the burn and the wear at 1x with the multiplier each was driven at, and an
    entry from before (no multiplier) is taken as 1x; raceplan.at_rules scales them back.
  - The Engineer plans from the book at the session's multipliers (as driven when not known).
  - schedule.race_rules and briefwindow.game_rules: the brief's rules from the game's session for
    that race only, each still the driver's to change; with no game, exactly as before.

Every file is in a temporary folder. The game is a stand-in (shared memory under another name and a
local web server on a free port): never a game on this PC. No sound, no network.
"""
import json
import sys
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import briefwindow as bw  # noqa: E402
from race_engineer import datarun, raceday, raceplan, schedule  # noqa: E402
from race_engineer import lmu_source as lmu  # noqa: E402

DAY = "2026-12-22"
SPA = "Circuit de Spa-Francorchamps"


def item(text, value=1.0):
    """One SESSSET_ item as CrewChief's classes have it (LMU_REST_API_classes.cs)."""
    return {"currentValue": value, "numStepsTotal": 6.0, "settingID": 1.0, "stringValue": text,
            "uiSelectionType": "LIST", "valueType": "FLOAT"}


def reply(fuel="1x", wear="1x", formation="1 lap", finish="Time", laps="20 laps", time_="45 minutes",
          limited="On", warmers="Off", **more):
    """A canned /rest/sessions answer (the keys spelt as CrewChief's classes spell them)."""
    out = {"SESSSET_Fuel_Usage": item(fuel), "SESSSET_Tire_Wear": item(wear), "SESSSET_formation": item(formation),
           "SESSSET_Finish_Criteria": item(finish), "SESSSET_Race_Laps": item(laps), "SESSSET_race_time": item(time_),
           "SESSSET_limited_tire_rules": item(limited), "SESSSET_tire_warmers": item(warmers),
           "SESSSET_AI_Strength": item("90%")}
    out.update(more)
    return out


class ParseTests(unittest.TestCase):
    def test_the_multipliers_at_1x_2x_and_3x_wear(self):
        for text, x in (("1x", 1.0), ("2x", 2.0), ("3x", 3.0)):
            got = lmu.parse_session_rules(reply(fuel="2x", wear=text))
            self.assertEqual((got["fuel_x"], got["wear_x"]), (2.0, x))
            self.assertEqual(got["said"]["wear_x"], text)
        self.assertEqual(lmu.parse_session_rules(reply(fuel="x1.5", wear="2.5X"))["fuel_x"], 1.5)
        self.assertEqual(lmu.parse_session_rules(reply(wear="2.5X"))["wear_x"], 2.5)

    def test_a_value_whose_words_do_not_read_is_never_guessed(self):
        # currentValue may be a step's index (CrewChief casts it to a whole number): only the words count.
        for text in ("Normal", "2", "0x", "11x", "Off", "", "x", "2x faster", None, 2):
            data = reply()
            data["SESSSET_Fuel_Usage"] = dict(item("1x", 3.0), stringValue=text)
            data["SESSSET_Tire_Wear"] = dict(item("1x", 2.0), stringValue=text)
            got = lmu.parse_session_rules(data)
            self.assertEqual((got["fuel_x"], got["wear_x"]), (None, None), text)
        got = lmu.parse_session_rules(reply(wear="Normal"))
        self.assertEqual(got["said"]["wear_x"], "Normal")          # (kept, so the brief can say it)

    def test_the_length_the_formation_and_the_tyre_rules(self):
        got = lmu.parse_session_rules(reply())
        self.assertEqual((got["finish"], got["minutes"], got["laps"]), ("time", 45.0, None))
        self.assertEqual((got["formation_laps"], got["limited_tyres"], got["tyre_warmers"]), (1, True, False))
        got = lmu.parse_session_rules(reply(finish="Laps", laps="25 Laps"))
        self.assertEqual((got["finish"], got["laps"], got["minutes"]), ("laps", 25, None))
        self.assertEqual(lmu.parse_session_rules(reply(time_="1h 30m"))["minutes"], 90.0)
        self.assertEqual(lmu.parse_session_rules(reply(time_="2 hours"))["minutes"], 120.0)
        # Laps and time together: which comes first is not known, so no length; nor from a bare number.
        both = lmu.parse_session_rules(reply(finish="Laps & Time"))
        self.assertEqual((both["finish"], both["laps"], both["minutes"]), ("both", None, None))
        self.assertIsNone(lmu.parse_session_rules(reply(finish="Laps", laps="25"))["laps"])
        self.assertIsNone(lmu.parse_session_rules(reply(time_="1:00"))["minutes"])
        for text, n in (("2 formation laps", 2), ("Formation lap", 1), ("No formation", 0), ("0 laps", 0),
                        ("Rolling start", None), ("Fast rolling start", None), ("9 laps", None)):
            self.assertEqual(lmu.parse_session_rules(reply(formation=text))["formation_laps"], n, text)
        self.assertIsNone(lmu.parse_session_rules(reply(limited="Sometimes"))["limited_tyres"])

    def test_the_keys_in_either_case_and_no_settings(self):
        got = lmu.parse_session_rules({"sessset_fuel_usage": item("3x"), "SESSSET_TIRE_WEAR": item("2x")})
        self.assertEqual((got["fuel_x"], got["wear_x"], got["formation_laps"]), (3.0, 2.0, None))
        for nothing in (None, [], "text", {}, {"SESSSET_AI_Strength": item("90%")}, {"SESSSET_Fuel_Usage": "2x"}):
            self.assertIsNone(lmu.parse_session_rules(nothing), nothing)
        text = json.dumps(lmu.parse_session_rules(reply()))
        self.assertNotIn("90%", text)                               # (only the settings it reads)


@unittest.skipUnless(sys.platform == "win32", "the game and its shared memory are Windows only")
class ReaderTests(unittest.TestCase):
    def setUp(self):
        from tests.test_lmu_source import FakeGame, FakeWebApi
        self.FakeWebApi = FakeWebApi
        self.game = FakeGame(f"RaceEngineerRulesTest_{id(self)}")
        self.addCleanup(self.game.close)
        self.me, tele = self.game.add_car(7, b"Test Driver", b"Test Entry #7", b"GT3", 1, player=True)
        tele.mFuel, tele.mFuelCapacity, tele.mVirtualEnergy = 60.0, 100.0, 0.80
        self.game.place_car(self.me, 600.0, 3)

    def api(self, page):
        class Pages(dict):                                         # counts the asks for the session's rules
            asked = 0

            def get(self, key, default=None):
                if key == lmu.SESSION_PATH:
                    Pages.asked += 1
                return super().get(key, default)
        pages = Pages({lmu.SESSION_PATH: page})
        api = self.FakeWebApi(pages)
        api.pages = pages
        self.addCleanup(api.close)
        return api

    def test_the_session_rules_are_read_once_a_session_get_only(self):
        api = self.api(reply(fuel="2x", wear="3x"))
        src = lmu.LmuSource(cache_dir=None, map_name=self.game.name, web_api_port=api.port)
        self.addCleanup(src.close)
        self.game.publish(500.0)
        self.assertIsNone(src.poll().extra["session_rules"])      # nothing read yet: a snapshot all the same
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and "session_rules" not in src._api.values():
            time.sleep(0.05)
        got = src.poll().extra["session_rules"]
        self.assertEqual((got["fuel_x"], got["wear_x"], got["minutes"]), (2.0, 3.0, 45.0))
        self.assertEqual(api.pages.asked, 1)
        src._api._wake.set()                                       # another cycle: not asked again
        time.sleep(0.5)
        self.assertEqual(api.pages.asked, 1)
        src._api.clear()                                           # a new session: asked again
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and api.pages.asked < 2:
            time.sleep(0.05)
        self.assertEqual(api.pages.asked, 2)
        self.assertEqual(api.methods, {"GET"})

    def test_the_brief_reads_the_games_session_and_nothing_with_no_game(self):
        api = self.api(reply(wear="2x"))
        self.game.publish(500.0)
        got = lmu.live_session_rules(port=api.port, map_name=self.game.name)
        self.assertEqual((got["track"], got["cls"], got["race"]), ("Test Ring", "LMGT3", True))
        self.assertEqual(got["rules"]["wear_x"], 2.0)
        self.assertEqual(api.methods, {"GET"})
        hits = api.hits
        self.assertIsNone(lmu.live_session_rules(port=api.port, map_name="RaceEngineerNoSuchGame"))
        self.assertEqual(api.hits, hits)                           # no game: the web API is not asked
        broken = self.api("not json at all")
        self.assertIsNone(lmu.live_session_rules(port=broken.port, map_name=self.game.name))


def fig(v, src="measured"):
    return {"v": v, "n": 12, "from": src}


RUN = {"lap_s": fig(120.0), "fuel_per_lap": fig(6.0), "energy_per_lap": fig(9.0), "fuel_ratio_lap": fig(0.67),
       "wear_per_lap": fig(4.5), "capacity_l": fig(110.0, "game"),
       **{n: fig(v) for n, v in zip(raceplan.CORNER_FIGURES, (3.0, 4.5, 1.5, 2.1))}}


class CarBookTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def book(self):
        return datarun.CarBook(self.folder)

    def test_a_run_at_2x_fuel_and_3x_wear_is_kept_at_1x_with_what_it_was_driven_at(self):
        self.assertTrue(self.book().put("lmu", SPA, "Car GT3", "dry", "LMGT3", RUN, DAY,
                                        rules={"fuel_x": 2.0, "wear_x": 3.0}))
        e = datarun.CarBook(self.folder).entry("lmu", SPA, "Car GT3")      # (read from the file again)
        f = e["fig"]
        self.assertEqual((f["fuel_per_lap"]["v"], f["fuel_per_lap"]["x"]), (3.0, 2.0))
        self.assertEqual((f["energy_per_lap"]["v"], f["energy_per_lap"]["x"]), (4.5, 2.0))
        self.assertEqual((f["wear_per_lap"]["v"], f["wear_per_lap"]["x"]), (1.5, 3.0))
        self.assertEqual([f[n]["v"] for n in raceplan.CORNER_FIGURES], [1.0, 1.5, 0.5, 0.7])
        # The fuel ratio, the lap and the tank are not scaled, and carry no multiplier.
        self.assertEqual((f["fuel_ratio_lap"]["v"], f["lap_s"]["v"], f["capacity_l"]["v"]), (0.67, 120.0, 110.0))
        self.assertFalse(any("x" in f[n] for n in ("fuel_ratio_lap", "lap_s", "capacity_l")))
        self.assertEqual(datarun.driven_at(e), {"fuel_x": 2.0, "wear_x": 3.0})
        # Back at the race's own: at 2x and 3x as driven, at 1x, at 3x fuel.
        for want, fuel, wear in (({"fuel_x": 2.0, "wear_x": 3.0}, 6.0, 4.5), ({"fuel_x": 1.0, "wear_x": 1.0}, 3.0, 1.5),
                                 ({"fuel_x": 3.0, "wear_x": 2.0}, 9.0, 3.0)):
            got = datarun.at_rules(e, want)["fig"]
            self.assertEqual((got["fuel_per_lap"]["v"], got["wear_per_lap"]["v"]), (fuel, wear), want)
            self.assertEqual(got["energy_per_lap"]["v"], round(4.5 * want["fuel_x"], 5))
            self.assertEqual(got["fuel_ratio_lap"]["v"], 0.67)
        # A session whose multipliers are not known: each figure as it was driven.
        for unknown in (None, {}, {"fuel_x": None, "wear_x": "2x"}, {"fuel_x": 0.0, "wear_x": 50.0}):
            got = datarun.at_rules(e, unknown)["fig"]
            self.assertEqual((got["fuel_per_lap"]["v"], got["wear_per_lap"]["v"]), (6.0, 4.5), unknown)
        self.assertEqual(e["fig"]["fuel_per_lap"]["v"], 3.0)          # (a copy: the entry is as it was)
        self.assertIsNone(datarun.at_rules(None, {"fuel_x": 2.0}))

    def test_a_run_with_no_multiplier_read_and_an_old_entry_are_taken_as_1x(self):
        book = self.book()
        self.assertTrue(book.put("lmu", SPA, "Car GT3", "dry", "LMGT3", RUN, DAY, rules={"fuel_x": None}))
        e = book.entry("lmu", SPA, "Car GT3")
        self.assertEqual(e["fig"]["fuel_per_lap"], {"v": 6.0, "n": 12, "from": "measured", "at": DAY})
        self.assertEqual(datarun.driven_at(e), {"fuel_x": None, "wear_x": None})
        self.assertEqual(datarun.at_rules(e, {"fuel_x": 2.0, "wear_x": 1.0})["fig"]["fuel_per_lap"]["v"], 12.0)
        # An entry written before this version (no "x"), or with an "x" that is not one: 1x.
        old = {"game": "lmu", "track": SPA, "car": "Old GT3", "cls": "LMGT3", "kind": "dry", "at": DAY, "runs": 1,
               "fig": {"fuel_per_lap": {"v": 5.0, "n": 9, "from": "measured", "at": DAY},
                       "wear_per_lap": {"v": 2.0, "n": 9, "from": "measured", "at": DAY, "x": "2x"},
                       "energy_per_lap": {"v": 8.0, "n": 9, "from": "measured", "at": DAY, "x": 99}},
               "sessions": {"60": DAY, "90": None}}
        (self.folder / datarun.BOOK_NAME).write_text(json.dumps({"v": datarun.BOOK_VERSION, "cars": [old]}),
                                                     encoding="utf-8")
        e = datarun.CarBook(self.folder).entry("lmu", SPA, "Old GT3")
        self.assertFalse(any("x" in f for f in e["fig"].values()))
        self.assertEqual(datarun.at_rules(e, None)["fig"]["fuel_per_lap"]["v"], 5.0)
        self.assertEqual(datarun.at_rules(e, {"fuel_x": 2.0})["fig"]["fuel_per_lap"]["v"], 10.0)
        # The same run written again as it goes keeps one multiplier, never divided twice.
        book = self.book()
        for _ in range(3):
            self.assertTrue(book.put("lmu", SPA, "Car GT3", "dry", "LMGT3", RUN, DAY, run="ab12cd34ef56ab78",
                                     rules={"fuel_x": 2.0, "wear_x": 2.0}))
        self.assertEqual(book.entry("lmu", SPA, "Car GT3")["fig"]["fuel_per_lap"]["v"], 3.0)

    def test_the_data_run_keeps_the_sessions_multipliers_for_the_book(self):
        run = datarun.DataRun(game="lmu", track=SPA, car="Car GT3", cls="LMGT3", day=DAY)
        self.assertEqual(run._rules, {"fuel_x": None, "wear_x": None})
        run.update(laps=0, in_pit=True, rules={"fuel_x": 2.0, "wear_x": 3.0, "said": {"fuel_x": "2x"}})
        run.update(laps=0, in_pit=True, rules=None)                # (an answer that went: kept)
        run.update(laps=0, in_pit=True, rules={"fuel_x": None, "wear_x": 99})
        self.assertEqual(run._rules, {"fuel_x": 2.0, "wear_x": 3.0})
        run._fig = {"fuel_per_lap": {"v": 6.0, "n": 5, "from": "measured"}}
        self.assertEqual(run._figures()["rules"], {"fuel_x": 2.0, "wear_x": 3.0})


class EngineerTests(unittest.TestCase):
    """The race plans from the book's figures at the session's multipliers, through the real Engineer
    and the simulator (tests.test_race_uses_practice)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def first_state(self, rules):
        from tests.test_race_uses_practice import CAR, CLS, TRACK, ride
        book = datarun.CarBook(self.folder)
        measured = {"fuel_per_lap": 7.4, "energy_per_lap": 15.0, "fuel_ratio_lap": 0.62, "lap_s": 105.5,
                    "wear_per_lap": 4.4}
        given = {k: {"v": v, "n": 12, "from": "measured"} for k, v in measured.items()}
        given.update(capacity_l={"v": 90.0, "n": None, "from": "game"})
        self.assertTrue(book.put("sim", TRACK, CAR, "dry", CLS, given, DAY, rules={"fuel_x": 2.0, "wear_x": 2.0}))

        def see(snap):
            return replace(snap, extra={**snap.extra, "session_rules": rules}) if rules is not None else snap
        st = ride(datarun.CarBook(self.folder), until_lap=1, see=see)["states"][0]
        p = st["player"]
        return p["burn_from"], p["fuel_per_lap"], p["energy_per_lap"], max(st["tyres"]["wear_per_lap"])

    def test_the_books_burn_and_wear_at_the_sessions_multipliers(self):
        self.assertEqual(self.first_state({"fuel_x": 1.0, "wear_x": 1.0}), ("book", 3.7, 7.5, 2.2))
        self.assertEqual(self.first_state({"fuel_x": 3.0, "wear_x": 3.0}), ("book", 11.1, 22.5, 6.6))
        # Not known (no web API, another game): as driven, the run's own 2x.
        self.assertEqual(self.first_state(None), ("book", 7.4, 15.0, 4.4))


class EngineerRunTests(unittest.TestCase):
    """A practice data run through the real Engineer, PitCalls and Simulator (tests.test_datarun's
    practice) with the game's session at 2x fuel and 2x wear: the run's load is planned on the book
    at the session's multipliers, and what it measures is written at 1x with the multiplier."""

    def test_the_run_plans_at_the_sessions_multipliers_and_writes_at_1x(self):
        from unittest import mock
        from race_engineer.simulator import CAR_MODELS, Simulator, Track
        from tests.test_datarun import practice
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        rules = {"fuel_x": 2.0, "wear_x": 2.0, "said": {"fuel_x": "2x", "wear_x": "2x"}}
        given = {"fuel_per_lap": {"v": 1.25, "n": 12, "from": "measured"},
                 "energy_per_lap": {"v": 1.5, "n": 12, "from": "measured"}}
        car = CAR_MODELS["LMGT3"]
        self.assertTrue(datarun.CarBook(tmp.name).put("sim", Track().name, car, "dry", "LMGT3", given, DAY,
                                                      rules={"fuel_x": 1.0, "wear_x": 1.0}))
        puts = []

        class Book(datarun.CarBook):
            def put(self, *a, **kw):
                ok = super().put(*a, **kw)
                fig = a[5] if len(a) > 5 else kw.get("fig")
                puts.append((ok and "fuel_per_lap" in (fig or {}), kw.get("rules")))   # (a write with the burn)
                return ok
        book = Book(tmp.name)
        snapshot = Simulator.snapshot

        def at_2x(sim):
            snap = snapshot(sim)
            return replace(snap, extra={**snap.extra, "session_rules": rules})
        with mock.patch.object(Simulator, "snapshot", at_2x):
            got = practice(book=book, stop_when=lambda st: any(ok for ok, _ in puts))
        # The load was planned on the book's 1x burn at the session's 2x.
        self.assertEqual((got["eng"]._run._book["fuel_per_lap"], got["eng"]._run._book["energy_per_lap"]),
                         (2.5, 3.0))
        self.assertTrue(puts and puts[-1][0], puts)
        self.assertEqual(puts[-1][1], {"fuel_x": 2.0, "wear_x": 2.0})       # (the rules handed to the book)
        # Ended (the app closed): the run's result written once more, with the same multipliers.
        n = len(puts)
        got["eng"].close()
        self.assertEqual(len(puts), n + 1)
        self.assertEqual(puts[-1], (True, {"fuel_x": 2.0, "wear_x": 2.0}))
        # The simulator burns 2.6 L and 3.0% a lap: kept at 1x, with the 2x it was driven at.
        f = datarun.CarBook(tmp.name).entry("sim", Track().name, car)["fig"]
        self.assertEqual((f["fuel_per_lap"]["x"], f["energy_per_lap"]["x"]), (2.0, 2.0))
        self.assertAlmostEqual(f["fuel_per_lap"]["v"], 1.3, delta=0.1)
        self.assertAlmostEqual(f["energy_per_lap"]["v"], 1.5, delta=0.12)


@unittest.skipUnless(sys.platform == "win32", "the app's server tests run on Windows")
class PlanPageTests(unittest.TestCase):
    """GET /api/plan/figures (server.plan_figures_for) for the live session's car at the session's
    multipliers, another car's as driven (through tests.test_plan_page's server)."""

    def test_the_live_cars_figures_at_the_sessions_multipliers(self):
        from tests import test_plan_page as pp

        class Case(pp.ServerCase):
            def make_source(self):
                return pp.Source(pp.Simulator(race_minutes=60, seed=3),
                                 extra={"session_rules": {"fuel_x": 3.0, "wear_x": 1.5}})

            def runTest(self):
                pass
        case = Case()
        case.setUp()
        self.addCleanup(case.doCleanups)
        given = {"fuel_per_lap": {"v": 6.0, "n": 14, "from": "measured"},
                 "wear_per_lap": {"v": 4.0, "n": 14, "from": "measured"},
                 "fuel_ratio_lap": {"v": 0.84, "n": 14, "from": "measured"}}
        for track in (pp.TRACK, "Other Track"):
            self.assertTrue(datarun.CarBook(case.logs_dir).put("sim", track, pp.CAR, "dry", pp.CLS, given, DAY,
                                                               rules={"fuel_x": 2.0, "wear_x": 2.0}))
        case.live()
        fig = case.figures(game="sim", track=pp.TRACK, car=pp.CAR, cls=pp.CLS, kind="dry")["fig"]
        self.assertEqual((fig["fuel_per_lap"]["v"], fig["wear_per_lap"]["v"], fig["fuel_ratio_lap"]["v"]),
                         (9.0, 3.0, 0.84))                         # 1x (3.0 and 2.0) at 3x fuel and 1.5x wear
        fig = case.figures(game="sim", track="Other Track", car=pp.CAR, cls=pp.CLS, kind="dry")["fig"]
        self.assertEqual((fig["fuel_per_lap"]["v"], fig["wear_per_lap"]["v"]), (6.0, 4.0))   # not live: as driven
        self.assertNotIn("x", fig["fuel_per_lap"])


def entry(x=None, cls="LMGT3", track=SPA):
    """A car book entry for the brief: a GT3 on 138 s laps, 2.87 L and 3.24% a lap at 1x (`x`: the
    multipliers it was driven at, {"fuel_x", "wear_x"}, or None for an entry from before)."""
    def f(v, key=None):
        out = {"v": v, "n": 9, "from": "measured", "at": DAY}
        if x and key and x.get(key):
            out["x"] = x[key]
        return out
    fig = {"lap_s": f(138.0), "fuel_per_lap": f(2.87, "fuel_x"), "energy_per_lap": f(3.24, "fuel_x"),
           "fuel_ratio_lap": f(0.89), "capacity_l": dict(f(110.0), **{"from": "game"}), "wear_per_lap": f(3.0, "wear_x"),
           **{n: f(v, "wear_x") for n, v in zip(raceplan.CORNER_FIGURES, (2.6, 3.0, 1.4, 1.6))}}
    return {"game": "lmu", "track": track, "car": "McLaren 720S GT3", "cls": cls, "kind": "dry", "at": DAY, "runs": 2,
            "fig": fig, "sessions": {"60": DAY, "90": DAY}, "tyres": ["Medium", "Wet"], "tyre_name": "Medium"}


class BriefTests(unittest.TestCase):
    def test_with_no_game_the_rules_are_prefilled_as_before(self):
        got = schedule.race_rules({"minutes": 60}, entry(), 3)
        self.assertEqual(got, schedule.race_rules({"minutes": 60}, entry(), 3, game=None))
        r, s = got["rules"], got["sources"]
        self.assertEqual((r["minutes"], r["wear_x"], r["fuel_x"], r["formation_laps"], r["tyre_sets"]),
                         (60, 1.0, 1.0, raceday.FORMATION_DEFAULT, 3))
        self.assertEqual((s["length"], s["wear_x"], s["fuel_x"], s["formation_laps"]),
                         ("calendar", "default", "default", "default"))
        self.assertEqual(got["notes"], [schedule.NO_TYRE_RULES_WORDS, raceday.MULT_WORDS])
        # Practice driven at 2x: the race is prefilled at 2x, so the plan matches the practice as before.
        got = schedule.race_rules({"minutes": 60}, entry({"fuel_x": 2.0, "wear_x": 2.0}), 3)
        self.assertEqual((got["rules"]["fuel_x"], got["sources"]["fuel_x"]), (2.0, "practice"))
        self.assertEqual((got["rules"]["wear_x"], got["sources"]["wear_x"]), (2.0, "practice"))

    def test_the_games_session_fills_the_rules_at_1x_2x_and_3x_wear(self):
        for text, x in (("1x", 1.0), ("2x", 2.0), ("3x", 3.0)):
            game = lmu.parse_session_rules(reply(fuel="2x", wear=text, formation="2 formation laps",
                                                 limited="Off", warmers="On"))
            # An offline race (no calendar): the game's length too.
            got = schedule.race_rules(None, entry(), 3, game=game)
            r, s = got["rules"], got["sources"]
            self.assertEqual((r["wear_x"], r["fuel_x"], r["formation_laps"], r["minutes"], r["tyre_sets"]),
                             (x, 2.0, 2, 45.0, None))
            self.assertEqual({k: s[k] for k in ("wear_x", "fuel_x", "formation_laps", "length", "tyre_sets")},
                             dict.fromkeys(("wear_x", "fuel_x", "formation_laps", "length", "tyre_sets"), "game"))
            self.assertEqual((s["dry_tyre"], s["wets"]), ("practice", "practice"))
            self.assertIn(f"From the game's session settings (check them): fuel use 2x, tyre wear {text}, "
                          "2 formation laps, 45 min.", got["notes"])
            # A calendar race of the same length: the calendar's, and the game's multipliers.
            got = schedule.race_rules({"minutes": 45}, entry(), 3, game=game)
            r, s = got["rules"], got["sources"]
            self.assertEqual((r["minutes"], s["length"], r["wear_x"], s["wear_x"]), (45, "calendar", x, "game"))
            self.assertIn(f"From the game's session settings (check them): fuel use 2x, tyre wear {text}, "
                          "2 formation laps.", got["notes"])
            self.assertFalse(any(n.startswith("The game's session is") for n in got["notes"]))
            self.assertIn("The game's tyre rules: limited tyres off, tyre warmers on.", got["notes"])
            self.assertEqual(bw.source_words(s["wear_x"]), "the game's session")
            # The plans: the 1x practice burn and wear times the race's own.
            plan = raceday.plan_race(entry(), r)
            self.assertEqual((plan["fig"]["fuel_per_lap"], plan["fig"]["corners"][1]), (2.87 * 2, 3.0 * x))

    def test_a_calendar_race_keeps_its_own_length_against_another_session(self):
        # The game at the track in the class but set to 45 minutes (another session: a practice
        # session set up on its own): the calendar's 60 stays, and the note says to check the rest.
        game = lmu.parse_session_rules(reply(wear="2x"))
        got = schedule.race_rules({"minutes": 60}, entry(), 3, game=game)
        r, s = got["rules"], got["sources"]
        self.assertEqual((r["minutes"], s["length"]), (60, "calendar"))
        self.assertNotIn("laps", r)
        self.assertIn("The game's session is 45 min, the calendar's race 60 min: the calendar's kept. The game "
                      "may not be in this race's session: check the rules it gave.", got["notes"])
        self.assertIn("From the game's session settings (check them): fuel use 1x, tyre wear 2x, 1 formation lap.",
                      got["notes"])
        laps = schedule.race_rules({"minutes": 60}, entry(), 3,
                                   game=lmu.parse_session_rules(reply(finish="Laps", laps="25 laps")))
        self.assertEqual((laps["rules"]["minutes"], laps["sources"]["length"]), (60, "calendar"))
        self.assertIn("The game's session is 25 laps, the calendar's race 60 min: the calendar's kept. The game "
                      "may not be in this race's session: check the rules it gave.", laps["notes"])

    def test_a_game_value_that_does_not_read_is_left_to_the_driver(self):
        game = lmu.parse_session_rules(reply(fuel="Normal", wear="2", formation="Rolling start",
                                             finish="Laps & Time"))
        got = schedule.race_rules({"minutes": 60}, entry({"fuel_x": 2.0}), 3, game=game)
        r, s = got["rules"], got["sources"]
        self.assertEqual((r["fuel_x"], s["fuel_x"]), (2.0, "practice"))     # the practice's, not the game's
        self.assertEqual((r["wear_x"], s["wear_x"]), (1.0, "default"))
        self.assertEqual((r["formation_laps"], s["formation_laps"]), (raceday.FORMATION_DEFAULT, "default"))
        self.assertEqual((r["minutes"], s["length"]), (60, "calendar"))
        self.assertEqual((r["tyre_sets"], s["tyre_sets"]), (3, "setting"))  # limited tyres on: the setting's sets
        self.assertIn('The game\'s fuel use setting reads "Normal": not used, set it yourself.', got["notes"])
        self.assertIn('The game\'s tyre wear setting reads "2": not used, set it yourself.', got["notes"])
        self.assertIn('The game\'s formation setting reads "Rolling start": not used, set it yourself.', got["notes"])
        self.assertFalse(any(n.startswith("From the game's") for n in got["notes"]))

    def test_the_game_fills_only_its_own_races_session(self):
        live = {"track": SPA, "cls": "GT3", "race": False, "rules": lmu.parse_session_rules(reply(wear="3x"))}
        row = {"game": "lmu", "track": SPA, "cls": "LMGT3", "car": "McLaren 720S GT3"}
        self.assertEqual(bw.game_rules(row, live)["wear_x"], 3.0)
        self.assertEqual(bw.game_rules(dict(row, cls=None), live)["wear_x"], 3.0)
        self.assertIsNone(bw.game_rules(dict(row, track="Monza"), live))
        self.assertIsNone(bw.game_rules(dict(row, cls="Hypercar"), live))
        self.assertIsNone(bw.game_rules(dict(row, game="iracing"), live))
        self.assertIsNone(bw.game_rules(row, None))                        # no game running
        self.assertIsNone(bw.game_rules(row, dict(live, rules=None)))

    def test_the_brief_says_when_the_practice_does_not_say_its_multiplier(self):
        old = raceday.plan_race(entry(), {"minutes": 60, "wear_x": 2.0})
        line = next(n for n in old["notes"] if n.startswith("Race multipliers:"))
        self.assertEqual(line, f"Race multipliers: tyre wear x2, fuel use x1. {raceday.MULT_WORDS} "
                               f"{raceday.NO_MULT_WORDS}")
        new = raceday.plan_race(entry({"fuel_x": 1.0, "wear_x": 3.0}), {"minutes": 60, "wear_x": 2.0})
        self.assertNotIn(raceday.NO_MULT_WORDS, " ".join(new["notes"]))
        plain = raceday.plan_race(entry(), {"minutes": 60})
        self.assertFalse(any(n.startswith("Race multipliers:") for n in plain["notes"]))


class WindowTests(unittest.TestCase):
    """The dialog with a stand-in for the game's session (never the real reader), never shown."""

    def setUp(self):
        try:
            import tkinter
            self.root = tkinter.Tk()
        except Exception as exc:                             # no screen (a build server)
            self.skipTest(f"no Tk: {exc}")
        self.root.withdraw()
        self.addCleanup(self.close_root)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        (self.folder / datarun.BOOK_NAME).write_text(
            json.dumps({"v": datarun.BOOK_VERSION, "cars": [entry()]}), encoding="utf-8")

    def close_root(self):
        for after_id in self.root.tk.splitlist(self.root.tk.call("after", "info")):
            self.root.after_cancel(after_id)
        self.root.destroy()

    def offline_rules(self, live):
        from tests.test_briefwindow import pump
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
        return d

    def test_the_games_session_fills_the_boxes_and_the_driver_can_change_them(self):
        live = {"track": SPA, "cls": "GT3", "race": True,
                "rules": lmu.parse_session_rules(reply(fuel="2x", wear="3x", formation="2 formation laps"))}
        d = self.offline_rules(live)
        boxes = {k: d.b_vars[k].get() for k in ("fuel_x", "wear_x", "formation_laps", "minutes")}
        self.assertEqual(boxes, {"fuel_x": "2", "wear_x": "3", "formation_laps": "2", "minutes": "45"})
        self.assertEqual(d.b_from["wear_x"].cget("text"), "the game's session")
        self.assertIn("From the game's session settings", d.b_notes.cget("text"))
        d.b_vars["wear_x"].set("2")                                  # the driver's own from here on
        self.assertEqual(d.b_from["wear_x"].cget("text"), "you")

    def test_a_late_game_answer_never_overwrites_the_drivers_own(self):
        live = {"track": SPA, "cls": "GT3", "race": True,
                "rules": lmu.parse_session_rules(reply(fuel="2x", wear="3x", formation="2 formation laps"))}
        d = self.offline_rules(live)
        d.o_vars["name"].set("Club race")                            # the offline race's own boxes
        d.got_game(d.row, live["rules"], None)                       # (the answer again, late)
        self.assertEqual(d.o_vars["name"].get(), "Club race")
        self.assertEqual(d.b_vars["wear_x"].get(), "3")
        d.b_tick.set(True)                                           # checked: kept as it is
        d.got_game(d.row, dict(live["rules"], wear_x=1.5), None)
        self.assertEqual((d.b_vars["wear_x"].get(), d.b_tick.get()), ("3", True))
        d.b_tick.set(False)
        d.b_vars["fuel_x"].set("4")                                   # typed: kept as it is
        d.got_game(d.row, dict(live["rules"], fuel_x=1.0), None)
        self.assertEqual(d.b_vars["fuel_x"].get(), "4")

    def test_a_late_game_answer_keeps_a_calendar_races_rules_taken_on(self):
        live = {"track": SPA, "cls": "GT3", "race": True, "rules": lmu.parse_session_rules(reply(wear="3x"))}
        d = self.offline_rules(None)
        d.toggle_offline()                                           # back to the calendar
        race = {"id": "r1", "minutes": 60}
        d.race, d.game = race, None
        d._prefill(race, [])
        self.assertEqual(d.b_vars["wear_x"].get(), "1")
        d.got_game(d.row, live["rules"], None)                       # still the prefill: filled
        self.assertEqual((d.b_vars["wear_x"].get(), d.b_from["wear_x"].cget("text")), ("3", "the game's session"))
        d.rules = dict(d.rules, wear_x=2.0)                          # taken on with Next, then Back
        d._fill_rules(d.rules, dict(d.sources, wear_x="typed"))
        d.got_game(d.row, dict(live["rules"], wear_x=1.5), None)
        self.assertEqual(d.b_vars["wear_x"].get(), "2")

    def test_with_no_game_the_boxes_are_as_before(self):
        d = self.offline_rules(None)
        boxes = {k: d.b_vars[k].get() for k in ("fuel_x", "wear_x", "formation_laps", "minutes")}
        self.assertEqual(boxes, {"fuel_x": "1", "wear_x": "1", "formation_laps": "1", "minutes": ""})
        self.assertEqual(d.b_from["wear_x"].cget("text"), "not in any feed: check it")
        self.assertEqual(d.b_notes.cget("text"), raceday.MULT_WORDS)


if __name__ == "__main__":
    unittest.main()
