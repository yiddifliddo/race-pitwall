"""Yellow flags in a game with no full-course yellow (Le Mans Ultimate), and iRacing's caution.

Le Mans Ultimate has no safety car and no working full-course yellow: only local yellow flags,
which do not slow the field. Up to 0.7.1 a yellow in all three sectors at once was taken for a
full-course yellow there: stops were called cheap, the undercut and cover calls were switched off
("every car's stop is cheap now") and Claude's "Switch if" line read "a yellow flag near lap 30
would make an early cheap stop worth taking". Now only the source can report one
(extra["full_course_yellow"] True), and only iRacing's does. These tests hold both halves: Le Mans
Ultimate with every sector yellow changes nothing, and iRacing's caution does all it did."""
import re
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_engineer as te  # noqa: E402
import test_gaps as tg  # noqa: E402
import test_radio_incident as ri  # noqa: E402

from race_engineer import bernie, strategist  # noqa: E402
from race_engineer import undercut as uc  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.model import CarSnap, Snapshot, full_course_yellow, has_full_course_yellow  # noqa: E402
from race_engineer.pitcalls import PitCalls  # noqa: E402
from race_engineer.radio import Radio  # noqa: E402
from race_engineer.traffic import Traffic  # noqa: E402

WEB = ROOT / "race_engineer" / "web"
LMU = {"game": "lmu", "full_course_yellow": None}            # as lmu_source.py gives it
IRACING = {"game": "iracing", "full_course_yellow": False}   # as iracing_source.py gives it
ALL = [True, True, True]


def snap_of(flag="green", yellow=(False, False, False), **extra):
    return SimpleNamespace(flag=flag, yellow_sectors=list(yellow), extra=dict(extra))


def now_plan(state):
    return next(p for p in state["plans"] if p["key"] == "now")


def words_of(state) -> str:
    """Every word of the state a driver could be shown or told, in one string."""
    out = []

    def walk(x):
        if isinstance(x, str):
            out.append(x)
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
    walk(state)
    return " ".join(out).lower()


class WhoCanSayTests(unittest.TestCase):
    def test_only_the_source_says_a_full_course_yellow(self):
        self.assertTrue(full_course_yellow(snap_of("yellow", ALL, full_course_yellow=True)))
        self.assertTrue(full_course_yellow(snap_of("green", full_course_yellow=True)))
        # Never from the flag or the lights, whatever the game.
        self.assertFalse(full_course_yellow(snap_of("yellow", ALL)))
        self.assertFalse(full_course_yellow(snap_of("yellow", ALL, **LMU)))
        self.assertFalse(full_course_yellow(snap_of("yellow", ALL, game="sim")))
        self.assertFalse(full_course_yellow(snap_of("yellow", ALL, **IRACING)))

    def test_whether_the_game_has_one_at_all(self):
        self.assertTrue(has_full_course_yellow(snap_of(**IRACING)))
        self.assertTrue(has_full_course_yellow(snap_of(game="iracing", full_course_yellow=True)))
        self.assertFalse(has_full_course_yellow(snap_of("yellow", ALL, **LMU)))
        self.assertFalse(has_full_course_yellow(snap_of("yellow", ALL, game="sim")))      # the key is absent


class EngineerTests(unittest.TestCase):
    def drive(self, extra, ahead=False):
        """Four laps under green. `ahead`: a class car in front (the undercut's car)."""
        calls = PitCalls()
        s = te.Stint(Engineer(log_dir=None), fuel=60.0, calls=calls, extra=extra, place=2 if ahead else 1,
                     others=[te.other_car(1, 50, 0.5, best=100.0)] if ahead else ())
        for _ in range(4):
            s.lap()
        return s

    def test_le_mans_ultimate_with_every_sector_yellow_is_still_a_race(self):
        s = self.drive(LMU)
        green = s.part(0.3)
        cost = now_plan(green)["est_time_cost_s"]
        recommended = green["call"]["recommended"]
        self.assertIsNone(green["session"]["full_course_yellow"])       # this game has none
        s.flag, s.yellow = "yellow", list(ALL)                          # game phase 6, or three local yellows
        lit = s.part(0.7, start=0.3)
        now = now_plan(lit)
        # The stop is not cheap, the call does not move to it, nothing is said but the yellow itself
        # (yellows.py: news only, never a box call).
        self.assertAlmostEqual(now["est_time_cost_s"], cost, delta=1.0)
        self.assertEqual(lit["call"]["recommended"], recommended)
        self.assertNotEqual(lit["call"]["recommended"], now["id"])
        self.assertNotIn("yellow", now["idea"])
        self.assertEqual(s.said, ["Yellow in all three sectors."])
        self.assertEqual(lit["session"]["yellow_sectors"], ALL)         # the lights are still shown
        self.assertIsNone(lit["session"]["full_course_yellow"])
        # Not one word of a full-course yellow, a safety car or a cheap stop anywhere in the state.
        text = words_of(lit)
        for words in ("full-course", "full course", "safety car", "cheap"):
            self.assertNotIn(words, text)
        # The undercut and cover sums are not gated off.
        self.assertFalse(s.eng._fcy_now)
        for side in ("attack", "defence"):
            self.assertNotIn("yellow", str(((lit.get("undercut") or {}).get(side) or {}).get("text")))
        # Claude is told the game has none.
        summary = s.eng.summary(lit)
        self.assertIn("full_course_yellow", summary)
        self.assertIsNone(summary["full_course_yellow"])
        self.assertEqual(summary["yellow_sectors"], [1, 2, 3])

    def test_le_mans_ultimate_laps_under_yellows_count_as_laps(self):
        # iRacing's caution laps set no fuel rate (test_engineer.NotRacingLapTests); these do, as
        # the field is still racing.
        s = self.drive(LMU)
        s.flag, s.yellow = "yellow", list(ALL)
        for _ in range(3):
            s.lap(burn=3.0)
        after = s.line()
        self.assertEqual([e["clean"] for e in s.eng.lap_log], [False, True, True, True, True, True, True])
        self.assertAlmostEqual(after["player"]["fuel_per_lap"], 3.0, delta=0.005)
        # The local rule is kept: a lap through a yellow sector is no lap to measure the pit lane against.
        self.assertTrue({6, 7} <= s.eng._spoiled_laps, s.eng._spoiled_laps)

    def test_another_cars_lap_under_le_mans_ultimate_yellows_is_its_pace(self):
        # (test_gaps: a lap behind iRacing's pace car is not a car's pace.)
        def laps_kept(**yellow):
            eng = Engineer(log_dir=None)
            cars = lambda laps, last: [tg.car(1, 1, laps + 1, 0.0, last=100.0),
                                       tg.car(2, 2, laps, 0.9, last=last, best=104.6)]
            tg.update(eng, 0.0, cars(3, 106.0))
            tg.update(eng, 105.0, cars(4, 105.0))
            snap = Snapshot(elapsed_s=200.0, time_left_s=3400.0, cars=cars(4, 105.0), player_id=1, fuel_l=60.0,
                            fuel_capacity_l=100.0, energy_pct=None, track_name="Test Ring", track_length_m=5000.0,
                            **yellow)
            eng.update(snap)
            tg.update(eng, 300.0, cars(5, 106.0))
            return list(eng._car_laps[2][2])
        self.assertEqual(laps_kept(flag="yellow", yellow_sectors=ALL, extra=dict(LMU)), [105.0, 106.0])
        self.assertEqual(laps_kept(flag="yellow", yellow_sectors=ALL,
                                   extra={"game": "iracing", "full_course_yellow": True}), [105.0])

    def test_le_mans_ultimate_yellows_leave_the_undercut_sums_on(self):
        s = self.drive(LMU, ahead=True)
        green = s.part(0.3)["undercut"]["attack"]["text"]
        s.flag, s.yellow = "yellow", list(ALL)
        lit = s.part(0.7, start=0.3)["undercut"]["attack"]["text"]
        self.assertEqual(lit, green)                                    # the same sums as under green
        self.assertNotIn("yellow", lit)

    def test_iracing_caution_still_makes_the_stop_cheap(self):
        s = self.drive(IRACING)
        green = s.part(0.3)
        cost = now_plan(green)["est_time_cost_s"]
        self.assertIs(green["session"]["full_course_yellow"], False)
        # A local yellow, even were every sector lit: nothing.
        s.flag, s.yellow = "green", [False, True, False]
        local = s.part(0.4, start=0.3)
        self.assertAlmostEqual(now_plan(local)["est_time_cost_s"], cost, delta=1.0)
        # The caution, as iracing_source.py reports it.
        s.flag, s.yellow, s.extra["full_course_yellow"] = "yellow", list(ALL), True
        full = s.part(0.7, start=0.4)
        now = now_plan(full)
        self.assertLess(now["est_time_cost_s"], cost - 15.0)
        self.assertEqual(full["call"]["recommended"], now["id"])
        self.assertIn("yellow", now["idea"])
        self.assertIs(full["session"]["full_course_yellow"], True)
        self.assertTrue(s.eng._fcy_now)
        self.assertIs(s.eng.summary(full)["full_course_yellow"], True)

    def test_iracing_caution_still_switches_the_undercut_off(self):
        s = self.drive(IRACING, ahead=True)
        green = s.part(0.3)["undercut"]["attack"]["text"]
        self.assertNotIn("yellow", green)
        s.flag, s.yellow, s.extra["full_course_yellow"] = "yellow", list(ALL), True
        full = s.part(0.7, start=0.3)
        self.assertEqual(full["undercut"]["attack"]["text"],
                         "No undercut under the full-course yellow: every car's stop is cheap now.")

    def test_a_yellow_is_a_reason_to_ask_claude_again_only_where_the_game_slows_the_field(self):
        # Le Mans Ultimate goes to game phase 6 (flag "yellow", every sector lit) and back: no new
        # trigger, so no paid call whose only reason is a yellow that changes nothing. It went out as
        # "flag changed to yellow at 1234s" beside full_course_yellow null. The demo race the same.
        for extra in (LMU, {"game": "sim"}):
            s = self.drive(extra)
            s.part(0.3)
            before = s.eng._trigger
            self.assertNotIn("flag", before)
            s.flag, s.yellow = "yellow", list(ALL)
            s.part(0.5, start=0.3)
            self.assertEqual(s.eng._trigger, before, extra)
            s.flag, s.yellow = "green", [False] * 3
            s.part(0.7, start=0.5)
            self.assertEqual(s.eng._trigger, before, extra)
            # The finish is still one, in any game.
            s.flag = "finish"
            s.part(0.8, start=0.7)
            self.assertTrue(s.eng._trigger.startswith("flag changed to finish at "), s.eng._trigger)
        # iRacing: its yellow flag is the caution. Out, and back to green: each a reason, as before.
        s = self.drive(IRACING)
        s.part(0.3)
        s.flag, s.yellow, s.extra["full_course_yellow"] = "yellow", list(ALL), True
        s.part(0.5, start=0.3)
        self.assertTrue(s.eng._trigger.startswith("flag changed to yellow at "), s.eng._trigger)
        s.flag, s.yellow, s.extra["full_course_yellow"] = "green", [False] * 3, False
        s.part(0.7, start=0.5)
        self.assertTrue(s.eng._trigger.startswith("flag changed to green at "), s.eng._trigger)

    def test_the_simulator_has_none_either(self):
        s = self.drive({"game": "sim"})
        green = s.part(0.3)
        cost = now_plan(green)["est_time_cost_s"]
        s.flag, s.yellow = "yellow", list(ALL)                          # three cars stopped, one in each sector
        lit = s.part(0.7, start=0.3)
        self.assertAlmostEqual(now_plan(lit)["est_time_cost_s"], cost, delta=1.0)
        self.assertIsNone(lit["session"]["full_course_yellow"])


class QuietTests(unittest.TestCase):
    """The traffic calls and the radio go quiet under a full-course yellow: not under Le Mans
    Ultimate's yellows."""

    @staticmethod
    def snap(**kw):
        me = CarSnap(id=1, number="1", driver="Test Driver", cls="GT3", place=1, laps=5, lap_frac=0.5, x=0.0, y=0.0,
                     speed_kph=200.0, in_pit=False)
        return Snapshot(elapsed_s=500.0, time_left_s=3000.0, cars=[me], player_id=1, fuel_l=50.0,
                        fuel_capacity_l=100.0, energy_pct=None, track_name="Test Ring", track_length_m=5000.0, **kw)

    def test_traffic(self):
        me = self.snap(flag="green", yellow_sectors=[False] * 3).cars[0]
        quiet = lambda **kw: Traffic._quiet(self.snap(**kw), {}, me)
        self.assertIsNone(quiet(flag="yellow", yellow_sectors=ALL, extra=dict(LMU)))
        self.assertIsNone(quiet(flag="yellow", yellow_sectors=ALL, extra={"game": "sim"}))
        self.assertEqual(quiet(flag="yellow", yellow_sectors=ALL, extra={"game": "iracing", "full_course_yellow": True}),
                         "yellow")

    def test_radio(self):
        # A settled spin waits to be said: held back behind iRacing's pace car, said under Le Mans
        # Ultimate's yellows (the field is racing).
        def heard(extra):
            r, out = Radio(lap_calls=False), []
            for t in range(105, 160):
                snap = replace(ri.snap(t, 0.3 + (t % 100) / 400), flag="yellow", yellow_sectors=list(ALL), extra=extra)
                r.update(snap, ri.state(t, ri.SPIN), [])
                out += [str(c) for c in r.calls]
            return out
        self.assertEqual(heard({"game": "iracing", "full_course_yellow": True}), [])
        said = heard(dict(LMU))
        self.assertEqual(len(said), 1)
        self.assertTrue(said[0].startswith("Spin."), said)


class LocalYellowAtThePitEntryTests(unittest.TestCase):
    """Stints marks a visit that began from a yellow sector ("yellow": its lane time is not a clean
    one). All three sectors lit is local too where the game has no full-course yellow."""

    @staticmethod
    def car(in_pit, frac=0.95, speed=60.0):
        return CarSnap(id=7, number="7", driver="Driver 07", cls="LMGT3", place=3, laps=5, lap_frac=frac, x=0.0,
                       y=0.0, speed_kph=speed, in_pit=in_pit)

    def visit(self, fcy, ys):
        st = uc.Stints()
        st.update([self.car(False)], fcy, 25.0, now_s=100.0, yellow_sectors=ys)
        st.update([self.car(True)], fcy, 25.0, now_s=101.0, yellow_sectors=ys)
        return st.cars[7]._visit

    def test_every_sector_lit_without_a_full_course_yellow_is_local(self):
        v = self.visit(False, ALL)
        self.assertTrue(v["yellow"])
        self.assertFalse(v["fcy"])

    def test_a_full_course_yellow_is_not_a_local_one(self):
        v = self.visit(True, ALL)                                      # iRacing: as before
        self.assertFalse(v["yellow"])
        self.assertTrue(v["fcy"])

    def test_one_sector(self):
        self.assertTrue(self.visit(False, [False, False, True])["yellow"])
        self.assertFalse(self.visit(False, [True, False, False])["yellow"])
        self.assertFalse(self.visit(False, [False] * 3)["yellow"])


class PromptTests(unittest.TestCase):
    def test_bernie_is_told_le_mans_ultimate_has_no_safety_car_and_no_full_course_yellow(self):
        text = " ".join(bernie.SYSTEM.split())
        self.assertNotIn("only full-course yellows", text)
        self.assertIn("Le Mans Ultimate has no safety car and no full-course yellow, only local yellow flags "
                      "(`race.yellow_sectors`) that do not slow the field: a yellow there is never a cheap stop", text)
        self.assertIn("`race.full_course_yellow`", text)

    def test_the_plan_picker_is_told_what_a_yellow_is(self):
        text = " ".join(strategist.SYSTEM.split())
        self.assertNotIn("whether a yellow flag makes a stop cheap", text)
        self.assertIn("whether a full-course yellow makes a stop cheap right now", text)
        self.assertIn("null when this sim has no full-course yellow and no safety car at all", text)
        self.assertIn("Never call a stop cheap for a local yellow.", text)
        self.assertIn("When `full_course_yellow` is null, never plan for, wait for or mention a full-course yellow", text)
        self.assertNotIn("Le Mans Ultimate", strategist.SYSTEM)         # the same prompt serves every game

    def test_claudes_words_are_checked_where_the_game_has_none(self):
        lmu = {"full_course_yellow": None}
        answer = lambda **kw: dict({"recommended": "A", "headline": "Stay out, box lap 24.",
                                    "plans": [{"id": "A", "verdict": "recommended", "reason": "Fewest stops."},
                                              {"id": "B", "verdict": "viable", "reason": "Cheap under a safety car."}],
                                    "watch": "a yellow flag near lap 30 would make an early cheap stop worth taking"}, **kw)
        got = strategist.no_yellow_words(answer(), lmu)
        self.assertEqual(got["watch"], "")                              # the line a driver was shown
        self.assertEqual([p["reason"] for p in got["plans"]], ["Fewest stops.", ""])
        self.assertEqual(got["headline"], "Stay out, box lap 24.")
        with self.assertRaises(ValueError):
            strategist.no_yellow_words(answer(headline="Box now under the full-course yellow."), lmu)
        # A game that has one (iRacing), or a summary that does not say: the answer as it came.
        for summary in ({"full_course_yellow": False}, {"full_course_yellow": True}, {}, None):
            kept = strategist.no_yellow_words(answer(headline="Box now under the full-course yellow."), summary)
            self.assertEqual(kept, answer(headline="Box now under the full-course yellow."))
        # Words about anything else are left alone.
        plain = strategist.no_yellow_words(answer(watch="rain before lap 20"), lmu)
        self.assertEqual(plain["watch"], "rain before lap 20")

    def test_a_pick_that_rests_on_a_yellow_is_not_kept(self):
        # Claude picks "Pit now" and says why: "The yellow makes this stop cheap". Blanking the reason
        # alone kept the pick: with no plan locked the countdown and the spoken box call follow the
        # recommended plan, so the Pit screen and the voice said "Box this lap" for a yellow that slows
        # nobody. The whole answer is refused, so the calculated pick is shown.
        lmu = {"full_course_yellow": None}
        plans = [{"id": "A", "verdict": "viable", "reason": "Fewest stops."},
                 {"id": "C", "verdict": "recommended", "reason": "The yellow makes this stop cheap"}]
        answer = lambda **kw: dict({"recommended": "C", "headline": "Box this lap", "watch": "",
                                    "plans": [dict(p) for p in plans]}, **kw)
        with self.assertRaises(ValueError):
            strategist.no_yellow_words(answer(), lmu)
        # Any yellow in the reason of the plan picked, with or without the word "cheap", and the
        # other names for a slowed field.
        for reason in ("Stopping under the yellow saves about 15 seconds", "A caution is likely soon",
                       "The race is neutralised", "Slow zone at turn 5", "Code 60 is coming"):
            with self.assertRaises(ValueError, msg=reason):
                strategist.no_yellow_words(answer(plans=[plans[0], dict(plans[1], reason=reason)]), lmu)
        # The same reason on a plan that was not picked: only that reason is dropped.
        got = strategist.no_yellow_words(answer(recommended="A"), lmu)
        self.assertEqual((got["recommended"], [p["reason"] for p in got["plans"]]), ("A", ["Fewest stops.", ""]))
        got = strategist.no_yellow_words(answer(recommended="A", plans=[plans[0], dict(
            plans[1], reason="Stopping under the yellow saves about 15 seconds")]), lmu)
        self.assertEqual([p["reason"] for p in got["plans"]], ["Fewest stops.", ""])
        # A headline with any yellow in it, "cheap" or not.
        for headline in ("Box now under the yellow", "Box now: yellow saves 15 seconds", "Box now, caution is out"):
            with self.assertRaises(ValueError, msg=headline):
                strategist.no_yellow_words(answer(recommended="A", headline=headline), lmu)
        # And the watch line.
        for watch in ("A caution near lap 30 would make an early stop worth taking",
                      "A neutralised race near lap 30 would save a stop", "a slow zone would help"):
            self.assertEqual(strategist.no_yellow_words(answer(recommended="A", watch=watch), lmu)["watch"], "", watch)
        # A pick that rests on nothing of the kind is kept as it came.
        ok = answer(plans=[plans[0], dict(plans[1], reason="Tyres are finished: box now.")])
        self.assertEqual(strategist.no_yellow_words(answer(plans=[dict(p) for p in ok["plans"]]), lmu), ok)
        # iRacing (it has a caution): the answer as it came.
        self.assertEqual(strategist.no_yellow_words(answer(), {"full_course_yellow": True}), answer())

    def test_what_counts_as_naming_one(self):
        names = strategist.names_neutralisation
        for words in ("Box under the full-course yellow", "full course yellow", "FCY now", "a safety car",
                      "behind the pace car", "a VSC", "the yellow makes it cheap",
                      # Every word the prompt forbids where the game has none:
                      "Box now, caution is out", "two cautions so far", "the race is neutralised",
                      "a neutralized race", "neutralisation likely", "Slow zone at turn 5", "slow-zones",
                      "Code 60", "code60 now"):
            self.assertTrue(names(words), words)
        for words in ("Yellow in sector 2: no change", "Stay out", "Be cautious on cold tyres", "Box lap 60",
                      "Box now under the yellow", "", None):
            self.assertFalse(names(words), words)
        # Where the game has no full-course yellow, any yellow counts (the headline, the reasons, watch).
        self.assertTrue(names("Yellow in sector 2: no change", any_yellow=True))
        self.assertTrue(names("Box now under the yellow", any_yellow=True))
        self.assertFalse(names("Stay out", any_yellow=True))


class PageTests(unittest.TestCase):
    """The flag chip on the Main and Pit screens: the pages have no test runner, so the text is read."""

    @classmethod
    def setUpClass(cls):
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")
        cls.pit = (WEB / "pit.html").read_text(encoding="utf-8")

    def test_full_course_yellow_only_when_the_state_says_so(self):
        self.assertIn("else if (s.session.full_course_yellow === true) { f.className = 'chip warn'; "
                      "f.textContent = 'Full course yellow'; }", self.main)
        self.assertIn("else if (ses.full_course_yellow === true) { flag.className = 'chip warn'; "
                      "flag.textContent = 'Full course yellow'; }", self.pit)
        for page in (self.main, self.pit):
            self.assertEqual(page.count("'Full course yellow'"), 1)
            # Never guessed from the flag and the number of lit sectors.
            self.assertIsNone(re.search(r"flag === 'yellow' && \w+\.length === 3", page))

    def test_lit_sectors_are_named_three_of_them_too(self):
        self.assertIn("f.textContent = 'Yellow: sector' + (ys.length > 1 ? 's ' : ' ') + ys.join(', ');", self.main)
        self.assertIn("flag.textContent = 'Yellow: sector' + (lit.length > 1 ? 's ' : ' ') + lit.join(', ');", self.pit)


if __name__ == "__main__":
    unittest.main()
