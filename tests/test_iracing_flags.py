"""iRacing's furled black flag and its pits closed under a caution (an idea from CrewChief).

  - A black flag with the Furled bit (0x80000) is a slow-down warning, never a penalty to serve:
    "Slow down. Give the place back or lose the time." and "Slow-down cleared.", never "box". Only
    a black flag without Furled is a penalty; in qualifying a furled flag is neither.
  - With the pits closed under a caution (PitsOpen false), no stop is cheap and no call says
    "box" but an emergency (the fuel or energy will not last until they can open again); "Pits
    open." once they open with something held, and the box call follows. LMU never has either.
"""
from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from race_engineer import iracing_source  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.model import pits_closed  # noqa: E402
from race_engineer.penalties import SLOW_DOWN_DONE_WORDS, SLOW_DOWN_WORDS, SlowDownWatch  # noqa: E402
from race_engineer.pitcalls import (BOX_WORD, PitCalls, closed_short, closed_words, next_stop,  # noqa: E402
                                    without_box)
from race_engineer.simulator import Simulator  # noqa: E402
from race_engineer.strategist import Strategist  # noqa: E402

BLACK, FURLED = 0x00010000, 0x00080000
STOP = {"lap": 10, "in_laps": 3.0, "add_l": 62.4, "energy_to_pct": 100, "new_tyres": True, "est_stop_s": 70}


class V:
    """CarIdxSessionFlags as the iRacing reader gives it."""
    def __init__(self, flags):
        self.flags = flags

    def has(self, name):
        return self.flags is not None

    def array(self, name, n, default):
        return list(self.flags[:n]) + [default] * (n - len(self.flags))


class BlackFlagTests(unittest.TestCase):
    def test_black_without_furled_is_a_penalty(self):
        got = iracing_source.black_flag(V([0, BLACK]), 1)
        self.assertEqual((got["penalties"], got["penalty_kind"], got["slow_down"]), (1, "black flag", False))

    def test_furled_black_is_a_slow_down_not_a_penalty(self):
        got = iracing_source.black_flag(V([0, BLACK | FURLED]), 1)
        self.assertEqual((got["penalties"], got["penalty_kind"], got["slow_down"]), (0, None, True))
        # Furled alone, and Furled in the player's SessionFlags (as CrewChief reads it): the same.
        self.assertEqual(iracing_source.black_flag(V([0, FURLED]), 1)["slow_down"], True)
        got = iracing_source.black_flag(V([0, BLACK]), 1, session_flags=BLACK | FURLED)
        self.assertEqual((got["penalties"], got["slow_down"]), (0, True))

    def test_qualifying_furled_is_neither(self):
        got = iracing_source.black_flag(V([0, BLACK | FURLED]), 1, qualifying=True)
        self.assertEqual((got["penalties"], got["slow_down"]), (0, False))
        # A real black flag in qualifying is still a penalty.
        self.assertEqual(iracing_source.black_flag(V([0, BLACK]), 1, qualifying=True)["penalties"], 1)

    def test_not_published(self):
        self.assertEqual(iracing_source.black_flag(V(None), 1), {"penalties": None})


class SlowDownWatchTests(unittest.TestCase):
    def feed(self, watch, t, on):
        watch.update(SimpleNamespace(elapsed_s=t, extra={"slow_down": on}))

    def test_episodes(self):
        w = SlowDownWatch()
        self.assertIsNone(w.state())
        w.update(SimpleNamespace(elapsed_s=1.0, extra={}))       # LMU, the simulator: nothing known
        self.assertIsNone(w.state())
        self.feed(w, 2.0, False)
        self.assertEqual(w.state()["on"], False)
        self.feed(w, 3.0, True)
        self.assertEqual((w.state()["on"], w.state()["n"]), (True, 1))
        self.feed(w, 4.0, False)                                  # a flicker: the same warning
        self.feed(w, 4.5, True)
        self.assertEqual((w.state()["on"], w.state()["n"], w.state()["done"]), (True, 1, None))
        self.feed(w, 6.0, False)
        self.feed(w, 8.5, False)                                  # gone 2.5 s: over
        self.assertEqual((w.state()["on"], w.state()["done"]), (False, 1))
        self.feed(w, 20.0, True)
        self.assertEqual((w.state()["on"], w.state()["n"]), (True, 2))


def base_state(t, lap=7, frac=0.2, closed=None, slow=None, penalty=None, tyres=None, laps_left=None,
               stop_lap=10, laps_to_finish=40.0):
    plan = {"id": "A", "key": "long", "name": "Run long", "stop_count": 2, "tyre_risk": False,
            "stops": [dict(STOP, lap=stop_lap), dict(STOP, lap=stop_lap + 20)] if stop_lap else []}
    state = {
        "session": {"elapsed_s": t, "finished": False, "race": True,
                    "full_course_yellow": closed is not None and True, "pits_closed": closed},
        "player": {"id": 1, "lap": lap, "laps_done": lap - 1, "in_pit": False, "laps_left": laps_left,
                   "laps_to_finish": laps_to_finish, "limiting": "fuel"},
        "cars": [{"id": 1, "frac": frac, "pit_stops": 0}],
        "plans": [plan], "call": {"recommended": "A"}, "guide": None, "tyres": tyres,
        "penalty": penalty, "slow_down": slow,
    }
    state["next_stop"] = next_stop(state)
    return state


def run(calls, states):
    said = []
    for st in states:
        said += [str(c) for c in calls.update(st)]
    return said


class SlowDownCallTests(unittest.TestCase):
    def test_said_once_never_box_and_cleared(self):
        calls = PitCalls()
        on = {"on": True, "n": 1, "done": None}
        off = {"on": False, "n": 1, "done": 1}
        said = run(calls, [base_state(100 + i * 0.5, slow=on, stop_lap=30) for i in range(10)] +
                   [base_state(106 + i * 0.5, slow=off, stop_lap=30) for i in range(10)])
        self.assertEqual(said, [SLOW_DOWN_WORDS, SLOW_DOWN_DONE_WORDS])
        self.assertFalse(any(BOX_WORD.search(w) for w in said))
        self.assertEqual(SLOW_DOWN_WORDS, "Slow down. Give the place back or lose the time.")

    def test_a_flash_is_not_said(self):
        # Gone before it has settled: no warning, so no "cleared" either.
        calls = PitCalls()
        said = run(calls, [base_state(100, slow={"on": True, "n": 1, "done": None}, stop_lap=30)] +
                   [base_state(101 + i * 0.5, slow={"on": False, "n": 1, "done": 1}, stop_lap=30) for i in range(10)])
        self.assertEqual(said, [])

    def test_a_furled_flag_through_the_engineer_is_no_penalty(self):
        # The iRacing reading as the engineer gets it: a furled black flag gives penalties 0 and a
        # slow-down, so no penalty is logged and no "box" is said for it.
        sim = Simulator(race_minutes=20, speed=1000)
        eng = Engineer(strategist=Strategist(enabled=False), log_dir=None)
        calls = PitCalls()
        said = []
        for i in range(400):
            s = sim.poll()
            s.extra.update(iracing_source.black_flag(V([BLACK | FURLED] * 40), s.player_id))
            st = eng.update(s)
            said += [str(c) for c in calls.update(st)]
        self.assertEqual(st["penalty"]["outstanding"], 0)
        self.assertEqual(st["penalty"]["events"], [])
        self.assertTrue(st["slow_down"]["on"])
        self.assertIn(SLOW_DOWN_WORDS, said)
        self.assertFalse(any("Black flag" in w for w in said))


class PitsClosedModelTests(unittest.TestCase):
    def test_only_with_the_caution_and_pits_open_false(self):
        def snap(**extra):
            return SimpleNamespace(extra=extra)
        self.assertTrue(pits_closed(snap(full_course_yellow=True, pits_open=False)))
        self.assertFalse(pits_closed(snap(full_course_yellow=True, pits_open=True)))
        self.assertFalse(pits_closed(snap(full_course_yellow=True, pits_open=None)))
        self.assertFalse(pits_closed(snap(full_course_yellow=False, pits_open=False)))
        self.assertFalse(pits_closed(snap(pits_open=False)))                 # LMU: no full-course yellow
        self.assertFalse(pits_closed(snap()))


class ClosedWordsTests(unittest.TestCase):
    def test_without_box(self):
        self.assertEqual(without_box("Puncture, front left. Box this lap. Fuel, 25 litres."), "Puncture, front left.")
        self.assertEqual(without_box("Black flag. Box this lap to serve it."), "Black flag.")
        self.assertEqual(without_box("Box this lap."), "")

    def test_closed_words(self):
        self.assertEqual(closed_words("Box this lap. All New Mediums."), "Pits closed. Stop when they open. All New Mediums.")
        self.assertEqual(closed_words("Box lap 17. Front Mediums. Keep Rears."), "Pits closed. Stop lap 17. Front Mediums. Keep Rears.")
        self.assertEqual(closed_words("Box, box. All New Mediums."), "Pits closed. All New Mediums.")
        self.assertEqual(closed_words("Gap ahead 2.1."), "Gap ahead 2.1.")
        for w in ("Box this lap.", "Box now.", "Plan B locked. Box lap 32.", "Box next lap. Fuel, 40 litres."):
            self.assertIsNone(BOX_WORD.search(closed_words(w)), w)

    def test_closed_short(self):
        st = base_state(100, frac=0.2, laps_left=1.2)
        self.assertEqual(closed_short(st, 7, 0.2, 0.95), "fuel")      # entry 0.75 lap away, then one more lap
        self.assertIsNone(closed_short(base_state(100, laps_left=2.0), 7, 0.2, 0.95))
        self.assertIsNone(closed_short(base_state(100, laps_left=1.2, laps_to_finish=1.0), 7, 0.2, 0.95))
        self.assertIsNone(closed_short(base_state(100, laps_left=None), 7, 0.2, 0.95))
        energy = base_state(100, laps_left=0.5)
        energy["player"]["limiting"] = "energy"
        self.assertEqual(closed_short(energy, 7, 0.2, 0.95), "energy")


class PitsClosedCallTests(unittest.TestCase):
    def test_no_box_call_while_closed_then_pits_open_and_the_box_call(self):
        calls = PitCalls()
        closed = run(calls, [base_state(100 + i * 0.5, lap=10, closed=True, laps_left=8.0) for i in range(12)])
        self.assertEqual(closed, [])
        opened = run(calls, [base_state(110 + i * 0.5, lap=10, closed=False, laps_left=8.0) for i in range(12)])
        self.assertEqual(opened[0], "Pits open.")
        self.assertTrue(opened[1].startswith("Box this lap."), opened)

    def test_countdown_held_while_closed(self):
        calls = PitCalls()
        said = run(calls, [base_state(100 + i * 0.5, lap=7, closed=True, laps_left=8.0) for i in range(12)])
        self.assertEqual(said, [])
        said = run(calls, [base_state(110 + i * 0.5, lap=7, closed=False, laps_left=8.0) for i in range(12)])
        self.assertEqual(said[0], "Pits open.")
        self.assertTrue(said[1].startswith("Box in 3 laps."), said)

    def test_nothing_held_no_pits_open(self):
        # No stop near and nothing held while closed: "Pits open." is not said.
        calls = PitCalls()
        said = run(calls, [base_state(100 + i * 0.5, lap=2, closed=True, laps_left=30.0) for i in range(6)] +
                   [base_state(104 + i * 0.5, lap=2, closed=False, laps_left=30.0) for i in range(6)])
        self.assertEqual(said, [])

    def test_open_under_the_caution_as_today(self):
        # Pits open under the caution (closed False): the box call as ever.
        calls = PitCalls()
        said = run(calls, [base_state(100 + i * 0.5, lap=10, closed=False, laps_left=8.0) for i in range(12)])
        self.assertTrue(said and said[0].startswith("Box this lap."), said)

    def test_penalty_while_closed(self):
        pen = {"outstanding": 1, "events": [{"n": 0, "kind": "black flag", "reason": None, "stop_s": None,
                                             "lap": 7, "how": None}]}
        calls = PitCalls()
        said = run(calls, [base_state(100 + i * 0.5, lap=7, closed=True, laps_left=30.0, penalty=pen, stop_lap=30)
                           for i in range(6)])
        self.assertEqual(said, ["Black flag. Pits closed: serve it when they open."])
        said = run(calls, [base_state(104 + i * 0.5, lap=8, closed=True, laps_left=30.0, penalty=pen, stop_lap=30)
                           for i in range(6)])
        self.assertEqual(said, [])                               # the lap's "Black flag. Box this lap." held
        said = run(calls, [base_state(108 + i * 0.5, lap=8, closed=False, laps_left=30.0, penalty=pen, stop_lap=30)
                           for i in range(6)])
        self.assertEqual(said, ["Pits open.", "Black flag. Box this lap."])

    def test_puncture_while_closed(self):
        tyres = {"punctured": ["FL"], "sets_used": 0}
        calls = PitCalls()
        said = run(calls, [base_state(100 + i * 0.5, lap=10, closed=True, laps_left=8.0, tyres=tyres)
                           for i in range(8)])
        self.assertEqual(said, ["Puncture, front left. Pits closed."])

    def test_lost_wheel_and_puncture_with_this_laps_box_call_while_closed(self):
        # A wheel off and a puncture as one call that carried this lap's box call: said without its
        # box words, and the box call it carried is not counted as said: it comes once they open.
        tyres = {"punctured": ["RR"], "sets_used": 0}
        calls = PitCalls()
        closed = [base_state(100 + i * 0.5, lap=10, closed=True, laps_left=8.0, tyres=tyres) for i in range(8)]
        for st in closed:
            st["damage"] = {"major": True, "lost_wheels": ["FL"], "lost_bodywork": False, "lost_n": 1}
        said = run(calls, closed)
        self.assertEqual(said, ["You've lost the front left wheel. Puncture, rear right. Pits closed."])
        opened = [base_state(104 + i * 0.5, lap=10, closed=False, laps_left=8.0, tyres=tyres) for i in range(12)]
        for st in opened:
            st["damage"] = {"major": True, "lost_wheels": ["FL"], "lost_bodywork": False, "lost_n": 1}
        said = run(calls, opened)
        self.assertEqual(said[0], "Pits open.")
        self.assertTrue(len(said) > 1 and said[1].startswith("Box this lap."), said)

    def test_rejoin_held_while_closed(self):
        # Where the car would come out is said after the box call: not while the pits are closed.
        def said_with(closed):
            states = [base_state(100 + i * 0.5, lap=10, frac=0.1 + i * 0.07, closed=closed, laps_left=8.0)
                      for i in range(12)]
            for st in states:
                st["next_stop"]["take"] = dict(st["next_stop"]["take"], rejoin={"place": 5, "class_place": 5})
            return run(PitCalls(), states)
        self.assertIn("Rejoin P5.", said_with(False))              # open: after the box call, as ever
        self.assertEqual(said_with(True), [])

    def test_fuel_emergency_says_box_as_soon_as_they_open(self):
        calls = PitCalls()
        said = run(calls, [base_state(100 + i * 0.5, lap=10, frac=0.2, closed=True, laps_left=1.1)
                           for i in range(8)])
        self.assertEqual(said, ["Pits closed. Fuel won't last: box as soon as they open."])
        said = run(calls, [base_state(104 + i * 0.5, lap=10, frac=0.3, closed=False, laps_left=1.0)
                           for i in range(8)])
        self.assertEqual(said[0], "Pits open.")
        self.assertTrue(said[1].startswith("Box this lap."), said)

    def test_lmu_never_closed(self):
        # Le Mans Ultimate: pits_closed None (no full-course yellow, no PitsOpen): the box call as ever.
        calls = PitCalls()
        said = run(calls, [base_state(100 + i * 0.5, lap=10, closed=None, laps_left=1.1) for i in range(12)])
        self.assertTrue(said and said[0].startswith("Box this lap."), said)
        self.assertNotIn("Pits closed", " ".join(said))


class SpokenElsewhereTests(unittest.TestCase):
    """Ask Bernie's answer and the keys' words (server.App._say) with the pits closed: no "box"."""

    def fake(self, closed):
        from race_engineer.server import App
        heard = []
        log = SimpleNamespace(new_id=lambda: 1, event=lambda *a, **k: None)
        speaker = SimpleNamespace(say=lambda words, **kw: heard.append(str(words)) or True)
        app = SimpleNamespace(radio_log=log, speaker=speaker,
                              engineer=SimpleNamespace(_last_state={"session": {"pits_closed": closed}}))
        app._pits_closed_now = lambda: App._pits_closed_now(app)
        return app, heard, App._say

    def test_bernie_and_keys(self):
        app, heard, say = self.fake(True)
        say(app, "Box this lap. All New Mediums. Stop about 58 seconds.", src="bernie", urgent=True)
        say(app, "Plan B locked. Box lap 32.", src="key", urgent=True)
        say(app, "Box next lap. Fuel, 40 litres.", src="pit", urgent=True)      # the pit calls hold their own
        self.assertEqual(heard, ["Pits closed. Stop when they open. All New Mediums. Stop about 58 seconds.",
                                 "Pits closed. Plan B locked. Stop lap 32.", "Box next lap. Fuel, 40 litres."])

    def test_open_or_lmu_as_ever(self):
        for closed in (False, None):
            app, heard, say = self.fake(closed)
            say(app, "Box this lap. All New Mediums.", src="bernie", urgent=True)
            self.assertEqual(heard, ["Box this lap. All New Mediums."])


class PageTests(unittest.TestCase):
    """The Main and Pit screens say "Pits closed" (the pages have no test runner: the text is read)."""

    @classmethod
    def setUpClass(cls):
        web = Path(__file__).resolve().parent.parent / "race_engineer" / "web"
        cls.main = (web / "index.html").read_text(encoding="utf-8")
        cls.pit = (web / "pit.html").read_text(encoding="utf-8")

    def test_the_chip(self):
        self.assertIn("if (s.session.pits_closed === true && !s.session.finished) { f.className = 'chip crit'; "
                      "f.textContent += ' \u00b7 Pits closed'; }", self.main)
        self.assertIn("if (ses.pits_closed === true && !ses.finished) { flag.className = 'chip crit'; "
                      "flag.textContent += ' \u00b7 Pits closed'; }", self.pit)

    def test_the_big_calls(self):
        self.assertIn("$('g-head').textContent = closedHead(s, g.headline);", self.main)
        self.assertIn("if (s.session && s.session.pits_closed === true) $('sb-head').textContent = closedHead(s, c.head);",
                      self.main)
        self.assertIn("? 'PITS CLOSED' : head;", self.main)
        self.assertIn("if (s.session.pits_closed === true && !p.in_pit && /^BOX/.test(head)) {", self.pit)
        self.assertIn("head = 'PITS CLOSED';", self.pit)

    def test_the_strategy_headline(self):
        # Main's headline ("Box this lap: puncture, front left.", "BOX NOW", Claude's) never says box
        # while the pits are closed: closedLine.
        self.assertIn("$('s-headline').textContent = closedLine(s, c.headline) || '\u2013';", self.main)
        self.assertIn("function closedLine(s, line) {", self.main)
        self.assertIn("  return 'Pits closed. Stop when they open.' +", self.main)


class PitsClosedPlanTests(unittest.TestCase):
    def run_sim(self, pits_open):
        sim = Simulator(race_minutes=30, speed=1000, seed=2)
        eng = Engineer(strategist=Strategist(enabled=False), log_dir=None)
        st = None
        for i in range(2500):
            s = sim.poll()
            me = next(c for c in s.cars if c.id == s.player_id)
            if me.laps >= 3:
                s = replace(s, extra=dict(s.extra, full_course_yellow=True, pits_open=pits_open))
            st = eng.update(s)
            if me.laps >= 4 and st.get("plans"):
                break
        return st, eng

    def test_no_cheap_stop_with_the_pits_closed(self):
        st, eng = self.run_sim(pits_open=False)
        self.assertIs(st["session"]["pits_closed"], True)
        self.assertIs(eng.summary(st)["pits_closed"], True)
        self.assertTrue(st["plans"])
        for p in st["plans"]:
            self.assertNotIn("cheap", p.get("idea") or "")

    def test_cheap_once_open_under_the_caution(self):
        st, eng = self.run_sim(pits_open=True)
        self.assertIs(st["session"]["pits_closed"], False)
        now = [p for p in st["plans"] if p.get("key") == "now"]
        self.assertTrue(now)
        self.assertIn("cheap", now[0]["idea"])

    def test_the_simulator_has_none(self):
        sim = Simulator(race_minutes=20, speed=1000)
        eng = Engineer(strategist=Strategist(enabled=False), log_dir=None)
        st = eng.update(sim.poll())
        self.assertIsNone(st["session"]["pits_closed"])
        self.assertIsNone(st["slow_down"])


if __name__ == "__main__":
    unittest.main()
