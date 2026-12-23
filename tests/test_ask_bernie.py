"""Ask Bernie (race_engineer/bernie.py): one press, "We are checking.", one plan for boxing next lap
(Claude's, or the app's own sums), and 15 seconds to lock it. Fake clocks, a fake `anthropic`
module (no network call to Anthropic), the voice off (nothing is played), settings and logs in
temporary folders only."""
import io
import json
import sys
import tempfile
import threading
import types
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from race_engineer import bernie, strategist  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.pitcalls import take_words  # noqa: E402
from race_engineer.server import App, make_handler  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402
from race_engineer.strategist import Strategist  # noqa: E402
from test_claude_key import KEY, WithSdk, fake_store, free_port  # noqa: E402

sys.path.insert(0, str(ROOT / "tools"))
import radio_log  # noqa: E402


# --- fakes --------------------------------------------------------------------------------------

class Clock:
    """A clock the test moves by hand."""

    def __init__(self, t: float = 1000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


class SyncThread:
    """Runs its target at once (Claude answers before tick() looks)."""

    def __init__(self, target, args=(), daemon=None, name=None):
        self.target, self.args = target, args

    def start(self):
        self.target(*self.args)


class HeldThread:
    """Never runs by itself: Claude has not answered. run() lets it answer late."""
    held: list = []

    def __init__(self, target, args=(), daemon=None, name=None):
        self.target, self.args = target, args

    def start(self):
        HeldThread.held.append(self)

    def run(self):
        self.target(*self.args)


RACE = {"current_lap": 10, "fuel_per_lap": 3.0, "laps_to_finish": 30, "tyre_sets_left": 2, "repair_s": 0.0,
        "capacity_l": 90.0, "assume": types.SimpleNamespace(pit_lane_loss_s=30.0)}
PLANS = [{"id": "A", "key": "long", "name": "Run long", "stops": [{"lap": 14}], "est_time_cost_s": 110.0},
         {"id": "B", "key": "now", "name": "Box now", "stops": [{"lap": 10}], "est_time_cost_s": 120.0}]


def follow_for(race):
    """plans.follow_plan's shape: the stop's time is the pit lane, the stand and the repair."""
    def follow(lap, fresh):
        stand = 22.0 if fresh else 10.0
        repair = race["repair_s"]
        rejoin = {"place": 6 + (1 if repair else 0), "class_place": 6, "lo": 6, "hi": 6, "t_s": 300.0 + repair,
                  "ahead": {"number": 12, "gap_s": 2.0}, "behind": {"number": 33, "gap_s": 1.4}}
        first = {"lap": lap, "add_l": 42.0, "energy_to_pct": None, "fuel_ratio": None, "new_tyres": fresh,
                 "est_stop_s": 30.0 + stand + repair, "repair_s": repair, "rejoin": rejoin}
        return {"stops": [first, {"lap": 32}], "est_time_cost_s": 100.0 + stand + repair, "save_pct": 0.0,
                "tyre_risk": not fresh}
    return follow


def calc(race=None, locked=None):
    race = dict(RACE, **(race or {}))
    return bernie.calc_plan(follow_for(race), race, plans=PLANS, recommended="A", locked=locked)


class FakeEngineer:
    """The three things AskBernie.tick asks of the engineer."""

    def __init__(self, plan=None, in_pit=False, lap=None):
        self.plan, self.in_pit, self.payloads, self.lap = plan, in_pit, [], lap

    def ask_in_pit(self):
        return self.in_pit

    def ask_lap(self):
        return self.lap

    def ask_plan(self):
        return self.plan

    def ask_payload(self, plan):
        self.payloads.append(plan)
        return {"box_lap": plan["ask"]["box_lap"], "race": {"fuel_l": 20.0}, "calculated": {"ask": plan["ask"]}}


GOOD = {"fuel_l": 50, "energy_to_pct": None, "corners": ["FL", "RL"], "compound": None, "repair": False,
        "stop_s": 48, "rejoin": {"place": 5, "ahead": "12", "ahead_gap_s": 2.0, "behind": "#33", "behind_gap_s": 1.0},
        "next_stop_lap": 32, "vs_current_s": -8, "headline": "Box next lap, two lefts."}


# The plan's line on the Pit screen, drawBernie's bn-head (PageTests checks the page says exactly this):
#   p ? (p.head || p.box_words || '') + (p.source === 'claude' ? ' (API)' : '') : ''
BN_HEAD_JS = ("$('bn-head').textContent = p ? (p.head || p.box_words || '') + "
              "(p.source === 'claude' ? ' (API)' : '') : '';")


def page_head(p):
    """BN_HEAD_JS in Python, on the "bernie" block's plan (AskBernie.state)."""
    if not p:
        return ""
    return (p.get("head") or p.get("box_words") or "") + (" (API)" if p.get("source") == "claude" else "")


def calc_wets():
    """The app's own plan for the stop fits wets there (the crossover: compound_change)."""
    race = dict(RACE)
    base = follow_for(race)

    def follow(lap, fresh):
        p = base(lap, True)
        p["stops"][0].update(compound="wet", compound_name="Rain", compound_change=True)
        p["stops"][1].update(compound="wet", compound_name="Rain", compound_change=False)
        return p
    return bernie.calc_plan(follow, race, plans=PLANS, recommended="A", locked=None)


def reply(data):
    text = data if isinstance(data, str) else json.dumps(data)
    return types.SimpleNamespace(stop_reason="end_turn", content=[
        types.SimpleNamespace(type="thinking", thinking=""), types.SimpleNamespace(type="text", text=text)])


# --- the tick and the switch ------------------------------------------------------------------------

class KeyTickTests(unittest.TestCase):
    def test_the_states(self):
        self.assertEqual(bernie.key_tick({"status": "ready", "credential": "saved key"}),
                         {"state": "ok", "text": "✓ Key loaded"})
        self.assertEqual(bernie.key_tick({"status": "failed", "credential": "environment"}),
                         {"state": "failing", "text": "Key loaded, link failing"})
        self.assertEqual(bernie.key_tick({"status": "no_key", "credential": None}), {"state": "none", "text": "No key"})
        self.assertEqual(bernie.key_tick({"status": "off", "credential": "saved key"})["state"], "off")
        self.assertEqual(bernie.key_tick(None)["state"], "none")
        # Claude's package missing (run from source without it, or a build without it): grey, and
        # never "No key" while a key is saved (the start window would flip from "Key loaded").
        self.assertEqual(bernie.key_tick({"status": "not_installed", "credential": None}),
                         {"state": "off", "text": "Claude not installed"})
        self.assertEqual(bernie.key_tick({"status": "not_included", "credential": None}),
                         {"state": "off", "text": "Claude not in this build"})

    def test_not_installed_from_the_strategist(self):
        with mock.patch.object(strategist, "load_sdk", return_value=None):
            s = Strategist(store=fake_store(KEY)[0], environ={})
        self.assertIn(s.state, ("not_installed", "not_included"))
        self.assertEqual(bernie.key_tick(s.info())["state"], "off")
        self.assertNotEqual(bernie.key_tick(s.info())["text"], "No key")

    def test_claude_used_only_with_a_working_key(self):
        s = types.SimpleNamespace(enabled=True, available=True, credential="saved key", state="ready")
        self.assertTrue(bernie.claude_usable(s))
        # A link whose last call failed is tried again (FALLBACK_WORDS if it fails again).
        self.assertTrue(bernie.claude_usable(types.SimpleNamespace(**dict(vars(s), state="failed"))))
        for change in ({"state": "no_key"}, {"credential": None}, {"enabled": False}, {"available": False}):
            self.assertFalse(bernie.claude_usable(types.SimpleNamespace(**dict(vars(s), **change))), change)
        self.assertFalse(bernie.claude_usable(None))


class SettingTests(unittest.TestCase):
    def test_saved_for_the_next_start(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "settings.json"
            self.assertIsNone(bernie.saved_ask(path))                     # never chosen: on (run.py)
            path.write_text(json.dumps({"voice": {"on": True}, "launcher": {"port": 8765}}), encoding="utf-8")
            bernie.save_ask(path, False)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIs(data["ask_bernie"], False)
            self.assertIs(data["launcher"]["ask_bernie"], False)          # the start window's tick follows
            self.assertEqual(data["voice"], {"on": True})                 # the rest kept
            self.assertIs(bernie.saved_ask(path), False)
            bernie.save_ask(path, True)
            self.assertIs(bernie.saved_ask(path), True)
            path.write_text(json.dumps({"launcher": {"ask_bernie": False}}), encoding="utf-8")
            self.assertIs(bernie.saved_ask(path), False)                  # the start window's own


# --- the calculated plan --------------------------------------------------------------------------------

class CalculatedPlanTests(unittest.TestCase):
    def test_box_next_lap_and_the_whole_plan(self):
        p = calc()
        a = p["ask"]
        self.assertEqual((p["id"], p["key"], p["name"]), ("Q", "ask", "Bernie's plan"))
        self.assertEqual(a["box_lap"], 11)
        self.assertEqual(a["box_words"], "Box next lap")
        self.assertEqual(a["fuel_l"], 42.0)
        self.assertEqual(a["corners"], ["FL", "FR", "RL", "RR"])          # old tyres would run past the limit
        self.assertEqual(a["stop_s"], 52.0)
        self.assertEqual((a["lane_s"], a["stand_s"]), (30.0, 22.0))
        self.assertEqual(a["rejoin"]["ahead"], {"car": "#12", "gap_s": 2.0})
        self.assertEqual((a["stops_after"], a["next_stop_lap"]), (1, 32))
        self.assertEqual(a["compare"], {"name": "plan A", "delta_s": 12.0, "est_time_cost_s": 110.0})
        words = bernie.plan_words(p)
        self.assertTrue(words.startswith("Box next lap. Fuel, 42 litres. All New Tyres."), words)
        self.assertIn("Stop about 52 seconds.", words)
        self.assertIn("Rejoin P6: #12 2 seconds ahead, #33 1 second behind.", words)
        self.assertIn("One more stop, lap 32.", words)
        self.assertIn("12 seconds slower than plan A.", words)
        self.assertNotIn("Pit", words)

    def test_damage_puts_the_repair_in_the_stop_and_the_rejoin(self):
        clean, hit = calc()["ask"], calc({"repair_s": 30.0})["ask"]
        self.assertFalse(clean["damage"])
        self.assertTrue(hit["damage"] and hit["repair"])
        self.assertEqual(hit["repair_s"], 30.0)
        self.assertEqual(hit["stop_s"], clean["stop_s"] + 30.0)
        self.assertEqual(hit["stand_s"], clean["stand_s"])               # the stand alone, the repair apart
        self.assertEqual(hit["rejoin"]["t_s"], clean["rejoin"]["t_s"] + 30.0)
        self.assertIn("Repair, 30 seconds. Stop about 82 seconds.", bernie.plan_words(calc({"repair_s": 30.0})))

    def test_the_demo_race_with_damage(self):
        """The real sums (Engineer.ask_plan on plans.follow_plan): a repair makes the stop and the
        rejoin later by its time."""
        eng = Engineer(log_dir=None)                                      # no lap log: never the repo's logs
        sim = Simulator(race_minutes=30, speed=1000)
        for _ in range(20000):
            st = eng.update(sim.poll())
            if st["plans"] and st["player"].get("laps_done", 0) >= 2 and not st["player"].get("in_pit"):
                break
        else:
            self.fail("no plans")
        clean = eng.ask_plan()
        self.assertEqual(clean["ask"]["box_lap"], st["player"]["lap"] + 1)
        eng._ask_ctx["race"]["repair_s"] = 30.0
        hit = eng.ask_plan()
        self.assertTrue(hit["ask"]["repair"])
        self.assertAlmostEqual(hit["ask"]["stop_s"], clean["ask"]["stop_s"] + 30.0, delta=0.2)
        self.assertAlmostEqual(hit["ask"]["rejoin"]["t_s"], clean["ask"]["rejoin"]["t_s"] + 30.0, delta=0.5)
        payload = eng.ask_payload(hit)
        for part in ("race", "calculated", "current_plan", "pace", "cars_around", "damage", "weather",
                     "penalty", "track_limits", "team", "pit_times", "time_left_s", "laps_to_finish"):
            self.assertIn(part, payload)
        # Each car's gaps say where they came from (a simulated race: the app's own estimate).
        self.assertTrue(payload["cars_around"])
        self.assertEqual({(c["gap_from"], c["int_from"]) for c in payload["cars_around"]}, {("estimate", "estimate")})
        json.dumps(payload, default=str)                                  # it can be sent

    def test_against_a_locked_plan_that_is_not_a_b_or_c(self):
        # An earlier Ask Bernie locked (or the undercut, the cover): compared with the locked plan as
        # it is followed now (Engineer._guide's race time), and Claude is given that figure.
        race = dict(RACE)
        locked = {"key": "ask", "name": "Bernie's plan"}
        p = bernie.calc_plan(follow_for(race), race, plans=PLANS, recommended="A", locked=locked, locked_cost=95.0)
        self.assertEqual(p["ask"]["compare"], {"name": "the locked plan, Bernie's plan", "delta_s": 27.0,
                                               "est_time_cost_s": 95.0})
        self.assertIn("27 seconds slower than the locked plan, Bernie's plan.", bernie.plan_words(p))
        und = bernie.calc_plan(follow_for(race), race, plans=PLANS, recommended="A",
                               locked={"key": "undercut", "name": "Undercut #12"}, locked_cost=140.0)
        self.assertIn("18 seconds quicker than the locked plan, Undercut #12.", bernie.plan_words(und))
        # No figure for it (not followed yet): no comparison said, as before.
        none = bernie.calc_plan(follow_for(race), race, plans=PLANS, recommended="A", locked=locked)
        self.assertIsNone(none["ask"]["compare"]["delta_s"])

    def test_the_second_ask_after_locking_the_first(self):
        """The real sums: Bernie's plan locked, then asked again: the comparison is with it."""
        eng = Engineer(log_dir=None)
        sim = Simulator(race_minutes=30, speed=1000)
        for _ in range(20000):
            st = eng.update(sim.poll())
            if st["plans"] and st["player"].get("laps_done", 0) >= 2 and not st["player"].get("in_pit"):
                break
        first = eng.ask_plan()
        eng.select_plan(bernie.PLAN_ID, first)
        sim.step(0.5)                                                     # half a second on: the same lap
        st = eng.update(sim.snapshot())
        self.assertEqual(st["guide"]["key"], "ask")
        again = eng.ask_plan()
        c = again["ask"]["compare"]
        self.assertEqual(c["name"], "the locked plan, Bernie's plan")
        self.assertIsNotNone(c["delta_s"])
        self.assertEqual(eng.ask_payload(again)["current_plan"]["est_time_cost_s"], c["est_time_cost_s"])
        self.assertEqual(eng.ask_lap(), st["player"]["lap"])

    def test_nothing_to_plan_from(self):
        self.assertIsNone(bernie.calc_plan(lambda lap, fresh: None, dict(RACE), plans=[], recommended=None,
                                           locked=None))
        self.assertIsNone(bernie.calc_plan(follow_for(RACE), dict(RACE, fuel_per_lap=None), plans=[],
                                           recommended=None, locked=None))


# --- the press, the answer, the lock ---------------------------------------------------------------------

class FlowTests(unittest.TestCase):
    def ask(self, plan=None, **kw):
        self.clock = Clock()
        b = bernie.AskBernie(on=True, strategist=None, clock=self.clock, **kw)
        self.eng = FakeEngineer(plan if plan is not None else calc())
        return b

    def test_checking_then_one_plan_then_the_lock_prompt(self):
        b = self.ask()
        self.assertEqual(b.press(), "ask")
        self.assertEqual(b.state()["phase"], "checking")
        self.assertEqual(b.press(), "ignored")                            # a press while checking
        got = b.tick(self.eng)
        self.assertEqual(got["source"], "calculated")
        self.assertTrue(got["words"].startswith("Box next lap."), got["words"])
        self.assertTrue(got["words"].endswith(bernie.LOCK_PROMPT))
        self.assertEqual(bernie.LOCK_PROMPT, "Press lock within 15 seconds to keep this plan.")
        self.assertEqual(got["words"].count("Box next lap"), 1)
        self.assertIsNone(b.tick(self.eng))                               # said once
        self.assertEqual(b.state()["phase"], "offered")

    def test_lock_within_15_seconds_from_the_end_of_the_words(self):
        b = self.ask()
        b.press()
        b.tick(self.eng)
        b.said(7, True)
        self.clock.t += 40                                                # still being said: no window yet
        self.assertIsNone(b.state()["lock_left_s"])
        b.voice_event(8, "done")                                          # another line: nothing
        self.assertIsNone(b.state()["lock_left_s"])
        b.voice_event(7, "done")
        self.assertEqual(b.state()["lock_left_s"], 15.0)
        self.clock.t += 14
        self.assertEqual(b.state()["lock_left_s"], 1.0)
        self.assertEqual(b.press(), "lock")                               # the second press
        plan = b.lock("key")
        self.assertEqual(plan["id"], "Q")
        self.assertEqual(b.state()["phase"], "idle")
        self.assertEqual(b.state()["last"]["what"], "locked")
        self.assertIsNone(b.lock("key"))                                  # locked once

    def test_a_lapse_is_silent_and_a_press_after_it_asks_again(self):
        b = self.ask()
        b.press()
        b.tick(self.eng)
        b.said(3, False)                                                  # the voice off: the 15 s start now
        self.clock.t += 15.5
        self.assertIsNone(b.tick(self.eng))                               # nothing to say
        self.assertEqual(b.state()["phase"], "idle")
        self.assertEqual(b.take_events(), [{"what": "lapse", "source": "calculated", "box_lap": 11}])
        self.assertIsNone(b.lock("button"))
        self.assertEqual(b.press(), "ask")                                # a new check

    def test_never_said_still_lapses(self):
        b = self.ask()
        b.press()
        b.tick(self.eng)
        b.said(3, True)
        self.clock.t += bernie.SAY_MAX_S + bernie.LOCK_WINDOW_S + 1       # the voice never reported it
        self.assertEqual(b.press(), "ask")
        self.assertEqual(b.take_events()[0]["what"], "lapse")

    def test_the_box_words_follow_the_lap_to_the_lock(self):
        # Worked out on lap 10 (box lap 11), said on lap 11: "Box this lap", the lock too.
        b = self.ask()
        self.eng.lap = 11
        b.press()
        got = b.tick(self.eng)
        self.assertTrue(got["words"].startswith("Box this lap."), got["words"])
        self.assertEqual(b.state(11)["plan"]["box_words"], "Box this lap")
        b.said(1, False)
        self.assertEqual(b.lock("key", 11)["ask"]["box_words"], "Box this lap")

    def test_said_on_one_lap_locked_on_the_next(self):
        b = self.ask()
        self.eng.lap = 10
        b.press()
        self.assertTrue(b.tick(self.eng)["words"].startswith("Box next lap."))
        self.assertEqual(b.state(10)["plan"]["box_words"], "Box next lap")
        self.assertEqual(b.state(11)["plan"]["box_words"], "Box this lap")      # the pages follow the lap
        b.said(1, False)
        plan = b.lock("key", 11)
        self.assertEqual((plan["ask"]["box_words"], plan["ask"]["headline"]), ("Box this lap", "Box this lap."))

    def test_a_box_lap_gone_by_is_never_locked(self):
        b = self.ask()
        b.press()
        b.tick(self.eng)
        b.said(1, False)
        self.assertIsNone(b.lock("key", 12))                              # box lap 11 went by
        self.assertTrue(b.missed())
        self.assertEqual(b.take_events()[-1]["what"], "missed")
        self.assertEqual(b.state()["phase"], "idle")

    def test_a_box_lap_gone_by_while_checking_is_worked_out_again_once(self):
        b = self.ask()
        self.eng.lap = 12                                                 # the plan in hand says lap 11
        b.press()
        self.assertIsNone(b.tick(self.eng))                               # worked out again ...
        self.assertEqual(b.take_events()[0]["what"], "recheck")
        self.assertEqual(b.state()["phase"], "checking")
        self.eng.plan = calc({"current_lap": 12})                         # ... from the lap in progress
        got = b.tick(self.eng)
        self.assertEqual(got["plan"]["ask"]["box_lap"], 13)
        self.assertTrue(got["words"].startswith("Box next lap."), got["words"])
        # Gone by twice: not offered at all.
        b2 = self.ask()
        self.eng.lap = 12
        b2.press()
        b2.tick(self.eng)
        got = b2.tick(self.eng)                                           # the same old plan again
        self.assertEqual((got["source"], got["plan"], got["words"]), ("none", None, bernie.MISSED_WORDS))
        self.assertEqual(b2.state()["phase"], "idle")

    def test_in_the_pits_and_nothing_to_plan(self):
        b = self.ask()
        self.eng.in_pit = True
        b.press()
        got = b.tick(self.eng)
        self.assertEqual((got["source"], got["plan"], got["words"]), ("none", None, bernie.IN_PIT_WORDS))
        self.assertEqual(b.state()["phase"], "idle")

    def test_off_does_nothing(self):
        b = self.ask()
        b.set_on(False)
        self.assertEqual(b.press(), "off")
        self.assertIsNone(b.tick(self.eng))
        self.assertIsNone(b.lock("key"))
        self.assertFalse(b.state()["on"])
        b.set_on(True)
        b.press()
        b.tick(self.eng)
        b.set_on(False)                                                   # off with a plan on offer
        self.assertIsNone(b.state()["plan"])
        self.assertIsNone(b.lock("key"))


class HeadTests(unittest.TestCase):
    """The plan's line on the pages (bernie.head_words): the box words first, then Claude's headline
    with its own word on when to box taken out."""

    def head(self, headline, box_words="Box this lap", source="claude"):
        return bernie.head_words({"box_words": box_words, "headline": headline, "source": source})

    def test_the_box_words_lead(self):
        self.assertEqual(self.head("Box next lap, two lefts."), "Box this lap · Two lefts")
        self.assertEqual(self.head("Box next lap."), "Box this lap")
        self.assertEqual(self.head("Box next lap"), "Box this lap")
        self.assertEqual(self.head("box at the end of next lap: new wets, no repair"),
                         "Box this lap · New wets, no repair")
        self.assertEqual(self.head("Pit next lap for wets."), "Box this lap · For wets")
        self.assertEqual(self.head("Box lap 11, long fill to save a stop."), "Box this lap · Long fill to save a stop")
        self.assertEqual(self.head("Box for wets next lap."), "Box this lap · Box for wets")
        self.assertEqual(self.head("Long fill, skip the last stop."), "Box this lap · Long fill, skip the last stop")
        self.assertEqual(self.head("", box_words="Box next lap"), "Box next lap")
        self.assertEqual(self.head("Box now!"), "Box this lap")

    def test_the_apps_own_plan_is_its_box_words(self):
        for source in ("calculated", "fallback"):
            self.assertEqual(self.head("Box next lap.", source=source), "Box this lap")


def calc_ratio(race=None):
    """The app's plan for a fuel-ratio car (Le Mans Ultimate's GT3): energy to 100%, 30 laps, ratio
    0.82, 82 litres after the stop; 20 litres in now, 2 laps to the stop at 3 a lap (14 in at the stop:
    76 of room in the 90 litre tank)."""
    race = dict(RACE, **dict({"fuel_l": 20.0}, **(race or {})))

    def follow(lap, fresh):
        first = {"lap": lap, "in_laps": 2.0, "add_l": 68.0, "energy_to_pct": 100, "energy_laps": 30.0,
                 "fuel_ratio": 0.82, "fuel_after_l": 82.0, "new_tyres": True, "est_stop_s": 60.0, "repair_s": 0.0,
                 "rejoin": None}
        return {"stops": [first, {"lap": 40}], "est_time_cost_s": 130.0, "save_pct": 0.0, "tyre_risk": False}
    return bernie.calc_plan(follow, race, plans=PLANS, recommended="A", locked=None)


class RatioFuelTests(unittest.TestCase):
    """Ask Bernie's plan says the fuel as the box calls do, in the game's order: energy %, the laps,
    the fuel ratio, the litres; with Claude's own energy target, that energy's laps and litres."""

    def test_the_apps_plan_says_the_litres_after_the_ratio(self):
        words = bernie.plan_words(calc_ratio())
        self.assertTrue(words.startswith("Box next lap. Energy to 100 percent, 30 laps. Fuel ratio 0.82. 82 litres. "
                                         "All New Tyres."), words)

    def test_claudes_energy_gets_its_own_laps_and_litres(self):
        c = calc_ratio()
        plan = bernie.validate(dict(GOOD, fuel_l=None, energy_to_pct=80, corners=list(bernie.WHEELS)), c)
        self.assertIn("Energy to 80 percent, 24 laps. Fuel ratio 0.82. 66 litres. All New Tyres.",
                      bernie.plan_words(plan))
        ts = plan["take_set"]
        self.assertEqual((ts["energy_to_pct"], ts["energy_laps"], ts["fuel_after_l"]), (80.0, 24.0, 65.6))
        # Locked: the stop as followed now (the app's 100%) takes Claude's figures, so the countdown
        # says that energy's laps and litres, not the app's.
        take = bernie.take_stop(c["stops"][0], ts)
        self.assertEqual(take_words(take), "Energy to 80 percent, 24 laps. Fuel ratio 0.82. 66 litres. All New Tyres.")
        # Never less than is in the tank at the stop: 14 litres in, an energy target of 10% is 8.2.
        low = bernie.validate(dict(GOOD, fuel_l=None, energy_to_pct=10, corners=list(bernie.WHEELS)), c)
        self.assertEqual(low["take_set"]["fuel_after_l"], 14.0)
        # The same energy as the app's: the app's own figures stand.
        same = bernie.validate(dict(GOOD, fuel_l=None, energy_to_pct=100, corners=list(bernie.WHEELS)), c)
        self.assertNotIn("fuel_after_l", same["take_set"])
        self.assertIn("Energy to 100 percent, 30 laps. Fuel ratio 0.82. 82 litres.", bernie.plan_words(same))

    def test_litres_not_known_are_left_out(self):
        # No fuel reading (no room at the stop known): Claude's energy has no litres, and the app's 82
        # litres are not said with it.
        c = calc_ratio({"fuel_l": None})
        plan = bernie.validate(dict(GOOD, fuel_l=None, energy_to_pct=80, corners=list(bernie.WHEELS)), c)
        self.assertIn("Energy to 80 percent, 24 laps. Fuel ratio 0.82. All New Tyres.", bernie.plan_words(plan))
        take = bernie.take_stop(c["stops"][0], plan["take_set"])
        self.assertIsNone(take["fuel_after_l"])
        self.assertNotIn("litres", take_words(take))


class TyreKindTests(unittest.TestCase):
    """The kind of tyre Claude's plan takes (validate's take_set, take_stop): the box call and both
    screens name the tyres the plan said."""

    def test_claude_keeps_the_tyres_when_the_app_fits_wets(self):
        c = calc_wets()
        self.assertEqual((c["ask"]["compound"], c["ask"]["corners"]), ("wet", list(bernie.WHEELS)))
        plan = bernie.validate(dict(GOOD, corners=[], compound=None), c)
        self.assertIn("Keep These Tyres.", bernie.plan_words(plan))
        ts = plan["take_set"]
        self.assertEqual((ts["new_tyres"], ts["compound"], ts["compound_change"]), (False, None, False))
        self.assertFalse(plan["stops"][0]["compound_change"])
        # Locked: the plan as followed now still fits wets at that stop; the take is Claude's.
        live = c["stops"][0]
        take = bernie.take_stop(live, ts, {"wet": "Rain"})
        self.assertEqual((take["compound"], take["compound_change"], take["compound_name"], take["new_tyres"]),
                         (None, False, None, False))
        words = take_words(take)
        self.assertIn("Keep These Tyres.", words)
        self.assertNotIn("wets", words)

    def test_claude_fits_wets_when_the_app_does_not(self):
        plan = bernie.validate(dict(GOOD, corners=["RR", "FL", "RL", "FR"], compound="Wet"), calc())
        self.assertIn("All New Wets.", bernie.plan_words(plan))
        ts = plan["take_set"]
        self.assertEqual((ts["corners"], ts["compound"], ts["compound_change"]),
                         (list(bernie.WHEELS), "wet", True))
        live = calc()["stops"][0]                                         # dry: no change of kind there
        self.assertIsNone(live.get("compound_change"))
        take = bernie.take_stop(live, ts, {"wet": "Rain", "dry": "Medium"})
        self.assertEqual((take["compound"], take["compound_change"], take["compound_name"]), ("wet", True, "Rain"))
        self.assertIn("All New Rain Tyres.", take_words(take))

    def test_some_corners_change_no_kind(self):
        plan = bernie.validate(dict(GOOD, compound="wet"), calc_wets())  # two lefts
        self.assertIn("Left Tyres. Keep Rights.", bernie.plan_words(plan))
        ts = plan["take_set"]
        self.assertEqual((ts["compound"], ts["compound_change"]), (None, False))
        take = bernie.take_stop(calc_wets()["stops"][0], ts)
        self.assertIn("Left Tyres. Keep Rights.", take_words(take))
        self.assertNotIn("wets", take_words(take))

    def test_four_corners_of_the_apps_kind_keep_its_name(self):
        plan = bernie.validate(dict(GOOD, corners=list(bernie.WHEELS)), calc_wets())
        ts = plan["take_set"]
        self.assertEqual((ts["compound"], ts["compound_change"]), ("wet", True))
        take = bernie.take_stop(calc_wets()["stops"][0], ts, {})
        self.assertEqual(take["compound_name"], "Rain")
        self.assertIn("All New Rain Tyres.", take_words(take))

    def test_an_older_take_set_leaves_the_kind_alone(self):
        live = calc_wets()["stops"][0]
        take = bernie.take_stop(live, {"lap": live["lap"], "new_tyres": True, "corners": list(bernie.WHEELS)})
        self.assertEqual((take["compound"], take["compound_change"]), ("wet", True))


# --- Claude ------------------------------------------------------------------------------------------

class ClaudeTests(WithSdk):
    def setUp(self):
        super().setUp()
        HeldThread.held = []
        self.s = Strategist(store=fake_store(KEY)[0], environ={})
        self.clock = Clock()
        self.eng = FakeEngineer(calc())

    def bernie(self, thread=SyncThread):
        return bernie.AskBernie(on=True, strategist=self.s, clock=self.clock, thread=thread)

    def run_once(self, b):
        self.assertEqual(b.press(), "ask")
        return b.tick(self.eng)

    def test_ready_with_a_key(self):
        self.assertTrue(bernie.claude_usable(self.s))
        self.assertTrue(self.bernie().state()["claude"])

    def test_a_valid_answer_is_used(self):
        self.sdk.reply = reply(GOOD)
        got = self.run_once(self.bernie())
        self.assertEqual(got["source"], "claude")
        a = got["plan"]["ask"]
        self.assertEqual((a["fuel_l"], a["corners"], a["stop_s"]), (50.0, ["FL", "RL"], 48.0))
        self.assertEqual(a["rejoin"]["ahead"], {"car": "#12", "gap_s": 2.0})
        self.assertEqual(a["compare"]["delta_s"], -8.0)
        self.assertNotIn(bernie.FALLBACK_WORDS, got["words"])
        self.assertIn("Left Tyres. Keep Rights.", got["words"])
        self.assertIn("8 seconds quicker than plan A.", got["words"])
        # The take the pit calls follow once locked: Claude's litres and corners on the first stop.
        self.assertEqual(got["plan"]["take_set"], {"lap": 11, "new_tyres": True, "corners": ["FL", "RL"],
                                                   "compound": None, "compound_change": False,
                                                   "repair": None, "est_stop_s": 48.0, "add_l": 50.0})
        # The request: the strategist's model, the Ask Bernie prompt and shape, at most 20 s.
        req = self.sdk.requests[-1]
        self.assertEqual(req["model"], strategist.MODEL)
        self.assertEqual(req["model"], "claude-opus-5-5")
        self.assertEqual(req["system"], bernie.SYSTEM)
        self.assertEqual(req["output_config"]["format"]["schema"], bernie.SCHEMA)
        self.assertEqual(req["timeout"], 20.0)
        self.assertEqual(json.loads(req["messages"][0]["content"])["box_lap"], 11)
        self.assertNotIn("temperature", req)
        self.assertNotIn("thinking", req)

    def test_claude_asked_on_one_lap_answering_on_the_next(self):
        self.sdk.reply = reply(GOOD)
        b = self.bernie(thread=HeldThread)
        self.eng.lap = 10
        self.assertIsNone(self.run_once(b))                               # asked on lap 10: box lap 11
        self.eng.lap = 11                                                 # the line crossed meanwhile
        HeldThread.held[0].run()
        got = b.tick(self.eng)
        self.assertEqual(got["source"], "claude")
        self.assertTrue(got["words"].startswith("Box this lap."), got["words"])
        self.assertEqual(got["plan"]["ask"]["headline"], GOOD["headline"])   # Claude's own words kept
        # ... but the pages lead with the box words as said, never Claude's "Box next lap".
        self.assertEqual(b.state(11)["plan"]["head"], "Box this lap · Two lefts")

    def test_the_pages_say_box_this_lap_after_the_line(self):
        # Claude answers on lap 10 ("Box next lap, two lefts."); the car then crosses the line. What
        # the Pit screen puts in the plan's line (drawBernie's bn-head) follows the lap, as the voice and
        # the lock do.
        self.sdk.reply = reply(GOOD)
        b = self.bernie()
        self.eng.lap = 10
        got = self.run_once(b)
        self.assertTrue(got["words"].startswith("Box next lap."), got["words"])
        self.assertEqual(page_head(b.state(10)["plan"]), "Box next lap · Two lefts (API)")
        shown = page_head(b.state(11)["plan"])
        self.assertEqual(shown, "Box this lap · Two lefts (API)")
        self.assertNotIn("next lap", shown)
        b.said(1, False)
        self.assertEqual(b.lock("key", 11)["ask"]["box_words"], "Box this lap")

    def test_claude_answering_after_the_box_lap_asks_again(self):
        self.sdk.reply = reply(GOOD)
        b = self.bernie(thread=HeldThread)
        self.eng.lap = 10
        self.run_once(b)
        self.eng.lap = 12                                                 # lap 11 went by while it thought
        HeldThread.held[0].run()
        self.assertIsNone(b.tick(self.eng))                               # not said: worked out again
        self.eng.plan = calc({"current_lap": 12})
        self.assertIsNone(b.tick(self.eng))                               # Claude asked again
        self.assertEqual(len(HeldThread.held), 2)
        HeldThread.held[1].run()
        got = b.tick(self.eng)
        self.assertEqual((got["source"], got["plan"]["ask"]["box_lap"]), ("claude", 13))
        self.assertTrue(got["words"].startswith("Box next lap."), got["words"])

    def test_out_of_range_for_this_race(self):
        """Claude's figures checked against this race, not only the schema: the room in the tank at
        the stop, the field, a stop no shorter than the lane (and the repair), the finish."""
        race = dict(RACE, fuel_l=82.9, laps_to_finish=30)

        def roomy(race):                                                  # 82.9 L, 3 L a lap, 1 lap to the stop
            follow = follow_for(race)

            def at(lap, fresh):
                p = follow(lap, fresh)
                p["stops"][0]["in_laps"] = 1.0
                return p
            return at
        c = bernie.calc_plan(roomy(race), race, plans=PLANS, recommended="A", locked=None, field=20)
        self.assertEqual((c["ask"]["space_l"], c["ask"]["field"], c["ask"]["last_stop_lap"]), (10.1, 20, 41))
        bernie.validate(dict(GOOD, fuel_l=10), c)                         # the room there is: fine
        for bad, why in ((dict(GOOD, fuel_l=80), "more fuel than the tank takes"),
                         (dict(GOOD, fuel_l=10, rejoin=dict(GOOD["rejoin"], place=99)), "rejoin place past the 20 cars"),
                         (dict(GOOD, fuel_l=10, stop_s=29), "stop shorter than the pit lane"),
                         (dict(GOOD, fuel_l=10, next_stop_lap=60), "next stop after the finish")):
            with self.subTest(why=why), self.assertRaises(ValueError) as cm:
                bernie.validate(bad, c)
            self.assertIn(why, str(cm.exception))
        # A repair: the stop is at least the lane and the repair (30 + 30).
        hurt = dict(race, repair_s=30.0)
        hit = bernie.calc_plan(roomy(hurt), hurt, plans=PLANS, recommended="A", locked=None)
        with self.assertRaises(ValueError) as cm:
            bernie.validate(dict(GOOD, fuel_l=10, repair=True, stop_s=31), hit)
        self.assertIn("stop shorter than the pit lane and the repair", str(cm.exception))
        self.assertEqual(bernie.validate(dict(GOOD, fuel_l=10, repair=False, stop_s=31), hit)["ask"]["stop_s"], 31.0)
        self.assertEqual(bernie.validate(dict(GOOD, fuel_l=10, repair=True, stop_s=62), hit)["ask"]["repair"], True)

    def test_a_failed_link_is_tried_again_and_a_timeout_does_not_fail_it(self):
        self.s.state = "failed"                                           # the plan picker's last call failed
        self.sdk.reply = reply(GOOD)
        got = self.run_once(self.bernie())
        self.assertEqual(got["source"], "claude")                        # tried, and it answered
        self.assertEqual(self.s.state, "ready")
        self.sdk.reply = self.sdk.APITimeoutError("slow")                 # Ask Bernie's own 20 s ran out
        got = self.run_once(self.bernie())
        self.assertEqual(got["source"], "fallback")
        self.assertTrue(got["words"].startswith(bernie.FALLBACK_WORDS))
        self.assertEqual(self.s.state, "ready")                           # a slow answer: not a failing link
        self.sdk.reply = self.sdk.APIConnectionError("down")
        self.assertEqual(self.run_once(self.bernie())["source"], "fallback")
        self.assertEqual(self.s.state, "failed")
        self.sdk.reply = self.sdk.APIConnectionError("down")              # failed: still asked, said so
        got = self.run_once(self.bernie())
        self.assertEqual(got["source"], "fallback")
        self.assertTrue(got["words"].startswith(bernie.FALLBACK_WORDS))

    def test_a_headline_about_a_yellow_is_not_said_where_the_game_has_none(self):
        # The headline is read out. Le Mans Ultimate (the race picture's full_course_yellow is None)
        # has no full-course yellow: a headline that counts on a yellow, with or without the word
        # "cheap", or on a caution, is not said; the app's own plan is. iRacing has one (False or
        # True): there the same headline is Claude's to say.
        class Game(FakeEngineer):
            def __init__(self, plan, fcy):
                super().__init__(plan)
                self.fcy = fcy

            def ask_payload(self, plan):
                return dict(super().ask_payload(plan), race={"fuel_l": 20.0, "full_course_yellow": self.fcy})
        for headline in ("Box now under the yellow", "Box now, caution is out", "Box under the safety car",
                         "Box now: yellow saves 15 seconds"):
            with self.subTest(headline=headline):
                self.sdk.reply = reply(dict(GOOD, headline=headline))
                self.eng = Game(calc(), None)
                got = self.run_once(self.bernie())
                self.assertEqual(got["source"], "fallback")
                self.assertTrue(got["words"].startswith(bernie.FALLBACK_WORDS), got["words"])
                self.assertNotIn("yellow", got["words"].lower())
                self.assertNotIn("caution", got["words"].lower())
                self.eng = Game(calc(), False)
                self.assertEqual(self.run_once(self.bernie())["source"], "claude")
        self.sdk.reply = reply(GOOD)                                          # a plain headline: Claude's, in any game
        self.eng = Game(calc(), None)
        self.assertEqual(self.run_once(self.bernie())["source"], "claude")

    def test_invalid_json_gives_the_calculated_plan(self):
        for bad in ("Box next lap, I think", {"fuel_l": 50}, dict(GOOD, fuel_l=-4), dict(GOOD, stop_s=0),
                    dict(GOOD, corners=["XX"]), dict(GOOD, next_stop_lap=5), dict(GOOD, fuel_l=400)):
            with self.subTest(bad=bad):
                self.sdk.reply = reply(bad)
                got = self.run_once(self.bernie())
                self.assertEqual(got["source"], "fallback")
                self.assertTrue(got["words"].startswith(bernie.FALLBACK_WORDS + " Box next lap."), got["words"])
                self.assertEqual(got["plan"]["ask"]["fuel_l"], 42.0)       # the app's own sums
                self.assertEqual(got["words"].count("Box next lap"), 1)     # never both plans

    def test_an_error_gives_the_calculated_plan(self):
        for exc in (self.sdk.APIConnectionError("down"), self.sdk.InternalServerError("boom"),
                    self.sdk.APITimeoutError("slow")):
            with self.subTest(exc=type(exc).__name__):
                self.s.state = "ready"
                self.sdk.reply = exc
                got = self.run_once(self.bernie())
                self.assertEqual(got["source"], "fallback")
                self.assertTrue(got["words"].startswith(bernie.FALLBACK_WORDS))

    def test_no_answer_in_20_seconds(self):
        self.sdk.reply = reply(GOOD)
        b = self.bernie(thread=HeldThread)
        self.assertIsNone(self.run_once(b))                               # asked: waiting
        self.assertEqual(b.press(), "ignored")
        self.clock.t += 19.9
        self.assertIsNone(b.tick(self.eng))
        self.clock.t += 0.2
        got = b.tick(self.eng)
        self.assertEqual(got["source"], "fallback")
        self.assertEqual(got["words"].split(" Box")[0], "Claude didn't answer, here's my own sums.")
        HeldThread.held[0].run()                                          # the answer comes late: dropped
        self.assertIsNone(b.tick(self.eng))
        self.assertEqual(b.state()["source"], "fallback")

    def test_no_key_works_it_out_alone(self):
        s = Strategist(store=fake_store()[0], environ={})
        b = bernie.AskBernie(on=True, strategist=s, clock=self.clock, thread=SyncThread)
        self.assertFalse(b.state()["claude"])
        got = self.run_once(b)
        self.assertEqual(got["source"], "calculated")
        self.assertEqual(self.sdk.requests, [])                           # Claude never asked
        self.assertNotIn(bernie.FALLBACK_WORDS, got["words"])

    def test_claude_switched_off(self):
        b = bernie.AskBernie(on=True, strategist=Strategist(enabled=False), clock=self.clock, thread=SyncThread)
        self.assertEqual(self.run_once(b)["source"], "calculated")
        self.assertEqual(self.sdk.requests, [])


# --- the app: the key, the buttons, the radio log, the key never shown ---------------------------------

class AppTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.settings = self.dir / "settings.json"
        self.app = App(lambda: Simulator(race_minutes=30, speed=1000), log_dir=str(self.dir / "logs"),
                       use_claude=False, strategist=Strategist(enabled=False), voice=False,
                       settings_path=self.settings)
        self.said = []
        self.app.speaker.say = lambda text, urgent=True, even_if_off=False, **kw: self.said.append(str(text)) or True
        self.clock = Clock()
        self.app.bernie.clock = self.clock
        self.log = self.dir / "radio.jsonl"
        self.app.radio_log.live(lambda: (self.log, {"type": "session", "track": "test"}))
        self.addCleanup(lambda: self.app.radio_log.close())               # before the folder goes

    def run_until_plans(self):
        for _ in range(20000):
            state = self.app.engineer.update(self.app.source.poll())
            if state["plans"] and state["player"].get("laps_done", 0) >= 2 and not state["player"].get("in_pit"):
                return state
        self.fail("no plans")

    def post(self, body, origin=None, host="127.0.0.1:8765"):
        data = json.dumps(body).encode()
        headers = {"Content-Length": str(len(data)), "Host": host}
        if origin:
            headers["Origin"] = origin
        return self.app.bernie_post(headers, io.BytesIO(data).read)

    def bernie_lines(self):
        return radio_log.read_bernie(self.log) if self.log.exists() else []

    def test_checking_first_then_the_plan_then_lock_by_key(self):
        self.run_until_plans()
        self.assertEqual(self.app.key_action("ask"), (True, "We are checking."))
        self.assertEqual(self.said, ["We are checking."])                 # at once, before any sums
        self.assertEqual(self.app.ask_bernie("key")[1], "Checking already.")
        self.app._bernie_tick()
        self.assertEqual(len(self.said), 2)
        self.assertTrue(self.said[1].startswith("Box next lap."), self.said[1])
        self.assertTrue(self.said[1].endswith("Press lock within 15 seconds to keep this plan."))
        self.app._bernie_tick()
        self.assertEqual(len(self.said), 2)                              # said once
        cid = self.app.bernie._offer["cid"]
        self.app.bernie.voice_event(cid, "done")
        self.clock.t += 10
        done, words = self.app.key_action("ask")                          # the second press locks
        self.assertTrue(done)
        self.assertEqual(words, "Bernie's plan locked. Box next lap.")
        state = self.app.engineer.update(self.app.source.poll())
        self.assertEqual(state["guide"]["key"], "ask")
        self.assertEqual(state["guide"]["name"], "Bernie's plan")
        whats = [r["what"] for r in self.bernie_lines()]
        self.assertEqual(whats, ["ask", "ignored", "answer", "lock"])
        answer = self.bernie_lines()[2]
        self.assertEqual(answer["source"], "calculated")
        report = radio_log.bernie_report(self.bernie_lines())
        self.assertIn("answer from calculated", report[2])
        self.assertIn("locked (key)", report[3])

    def test_locked_after_the_line_says_box_this_lap(self):
        self.run_until_plans()
        self.app.key_action("ask")
        self.app._bernie_tick()
        self.assertTrue(self.said[-1].startswith("Box next lap."), self.said[-1])
        box_lap = self.app.bernie.offered()["ask"]["box_lap"]
        self.app.bernie.voice_event(self.app.bernie._offer["cid"], "done")
        with mock.patch.object(self.app.engineer, "ask_lap", return_value=box_lap):
            self.assertEqual(self.app.bernie_state()["plan"]["box_words"], "Box this lap")
            self.assertEqual(self.app.key_action("ask"), (True, "Bernie's plan locked. Box this lap."))

    def test_claudes_wets_locked_are_the_box_calls_and_the_screens_tyres(self):
        # Claude's plan fits wets on four corners; the app's own plan (a dry race) changes no kind.
        self.run_until_plans()
        c = self.app.engineer.ask_plan()
        self.assertIsNone(c["ask"]["compound"])
        answer = {"fuel_l": None, "energy_to_pct": None, "corners": list(bernie.WHEELS), "compound": "wet",
                  "repair": False, "stop_s": c["ask"]["stop_s"],
                  "rejoin": {"place": None, "ahead": None, "ahead_gap_s": None, "behind": None, "behind_gap_s": None},
                  "next_stop_lap": None, "vs_current_s": None, "headline": "Box next lap for wets."}
        plan = bernie.validate(answer, c)
        self.assertIn("All New Wets.", bernie.plan_words(plan))
        self.app.engineer.select_plan(bernie.PLAN_ID, plan)
        state = self.app.engineer.update(self.app.source.poll())
        take = state["guide"]["take"]
        self.assertEqual((take["compound"], take["compound_change"], take["new_tyres"]), ("wet", True, True))
        self.assertIn("All New Wets.", take_words(take))                      # the box call's take
        self.assertEqual(self.app.engineer.orders["take"]["compound"], "wet")
        # And Claude keeping the tyres: no new tyres and no change of kind, as said.
        plan = bernie.validate(dict(answer, corners=[], compound=None), self.app.engineer.ask_plan())
        self.app.engineer.select_plan(bernie.PLAN_ID, plan)
        take = self.app.engineer.update(self.app.source.poll())["guide"]["take"]
        self.assertEqual((take["compound_change"], take["new_tyres"]), (False, False))
        self.assertIn("Keep These Tyres.", take_words(take))

    def test_a_stop_gone_by_is_not_locked(self):
        state = self.run_until_plans()
        self.app.key_action("ask")
        self.app._bernie_tick()
        box_lap = self.app.bernie.offered()["ask"]["box_lap"]
        self.app.bernie.voice_event(self.app.bernie._offer["cid"], "done")
        with mock.patch.object(self.app.engineer, "ask_lap", return_value=box_lap + 1):
            status, reply_ = self.post({"action": "lock"})
        self.assertEqual(status, 409)
        self.assertEqual(reply_["said"], bernie.MISSED_WORDS)
        self.assertEqual(self.said[-1], bernie.MISSED_WORDS)
        self.assertEqual(self.bernie_lines()[-1]["what"], "missed")
        self.assertIsNone(self.app.engineer.update(self.app.source.poll())["guide"])   # nothing locked
        self.assertIn("missed", radio_log.bernie_report(self.bernie_lines())[-1])

    def test_lock_by_the_button(self):
        self.run_until_plans()
        status, reply_ = self.post({"action": "lock"})
        self.assertEqual(status, 409)                                     # nothing on offer
        status, reply_ = self.post({"action": "ask"}, origin="http://127.0.0.1:8765")
        self.assertEqual(status, 200)
        self.assertEqual(reply_["said"], "We are checking.")
        self.app._bernie_tick()
        self.assertEqual(self.app.bernie_state()["phase"], "offered")
        status, reply_ = self.post({"action": "lock"})
        self.assertEqual(status, 200, reply_)
        self.assertTrue(reply_["done"])
        state = self.app.engineer.update(self.app.source.poll())
        self.assertEqual(state["guide"]["key"], "ask")
        self.assertEqual(self.bernie_lines()[-1]["how"], "button")

    def test_a_lapse_keeps_the_plan_in_force(self):
        state = self.run_until_plans()
        self.app.engineer.select_plan(state["plans"][0]["id"])            # a plan locked before the ask
        state = self.app.engineer.update(self.app.source.poll())
        before = state["guide"]["key"]
        self.app.ask_bernie("key")
        self.app._bernie_tick()
        self.app.bernie.voice_event(self.app.bernie._offer["cid"], "done")
        n = len(self.said)
        self.clock.t += 15.5
        self.app._bernie_tick()
        self.assertEqual(len(self.said), n)                               # not a word
        state = self.app.engineer.update(self.app.source.poll())
        self.assertEqual(state["guide"]["key"], before)
        self.assertEqual(self.post({"action": "lock"})[0], 409)
        self.assertEqual(self.bernie_lines()[-1]["what"], "lapse")
        self.assertEqual(self.app.key_action("ask"), (True, "We are checking."))   # a new check

    def test_switched_off_the_key_and_buttons_do_nothing(self):
        self.run_until_plans()
        status, reply_ = self.post({"on": False})
        self.assertEqual(status, 200)
        self.assertFalse(reply_["bernie"]["on"])
        self.assertIs(bernie.saved_ask(self.settings), False)             # kept for the next start
        self.assertEqual(self.app.key_action("ask"), (False, "Ask Bernie is off."))
        self.assertEqual(self.said, [])                                   # not even a word
        self.assertEqual(self.post({"action": "ask"})[0], 409)
        self.app._bernie_tick()
        self.assertEqual(self.said, [])
        self.assertEqual(self.post({"on": True})[0], 200)
        self.assertEqual(self.app.key_action("ask"), (True, "We are checking."))

    def test_off_from_the_start(self):
        app = App(lambda: Simulator(race_minutes=30, speed=1000), log_dir=None, use_claude=False,
                  strategist=Strategist(enabled=False), voice=False, ask_bernie=False)
        self.assertFalse(app.bernie_state()["on"])
        self.assertEqual(app.ask_bernie("key"), (False, "Ask Bernie is off."))

    def test_the_post_rules(self):
        self.assertEqual(self.post({"action": "ask"}, origin="http://evil.example")[0], 403)
        self.assertEqual(self.post({"action": "launch"})[0], 400)
        self.assertEqual(self.post({"on": "yes"})[0], 400)
        big = b"x" * 300
        self.assertEqual(self.app.bernie_post({"Content-Length": "300"}, io.BytesIO(big).read)[0], 400)

    def test_no_data_yet(self):
        self.assertEqual(self.app.ask_bernie("key"), (False, "No data yet."))


class KeyNeverShownTests(WithSdk):
    """A key loaded: the state, the health, the buttons' replies say "Key loaded", never the key."""

    def setUp(self):
        super().setUp()
        self.sdk.reply = reply(GOOD)
        self.app = App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None,
                       strategist=Strategist(store=fake_store(KEY)[0], environ={}))
        self.port = free_port()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), make_handler(self.app))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def get(self, path, method="GET", body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method, data=data,
                                     headers={"Content-Type": "application/json"} if data else {})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def test_the_tick_and_never_the_key(self):
        state = json.dumps({"claude": self.app.claude_state(), "bernie": self.app.bernie_state()})
        self.assertNotIn(KEY, state)
        self.assertNotIn(KEY[-12:], state)
        self.assertEqual(self.app.claude_state()["tick"], {"state": "ok", "text": "✓ Key loaded"})
        self.assertTrue(self.app.bernie_state()["claude"])                 # the button's "✓ API"
        for path, method, body in (("/api/health", "GET", None), ("/api/state", "GET", None),
                                   ("/api/claude", "GET", None), ("/api/bernie", "POST", {"on": True}),
                                   ("/api/bernie", "POST", {"action": "ask"})):
            status, raw = self.get(path, method, body)
            with self.subTest(path=path, method=method):
                self.assertNotIn(KEY.encode(), raw)
                self.assertNotIn(KEY[-12:].encode(), raw)
        health = json.loads(self.get("/api/health")[1])
        self.assertEqual(health["claude_key"], {"state": "ok", "text": "✓ Key loaded"})
        self.assertTrue(health["ask_bernie"])
        status, raw = self.get("/bernie.png")
        self.assertEqual(status, 200)
        self.assertEqual(raw[:8], b"\x89PNG\r\n\x1a\n")

    def test_a_failing_link_shows_red(self):
        self.app.strategist.state = "failed"
        self.assertEqual(self.app.claude_state()["tick"]["state"], "failing")
        self.assertTrue(self.app.bernie_state()["claude"])                # still tried: "Claude didn't answer" if not


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main = (ROOT / "race_engineer" / "web" / "index.html").read_text(encoding="utf-8")
        cls.pit = (ROOT / "race_engineer" / "web" / "pit.html").read_text(encoding="utf-8")

    def test_the_pit_screen_has_the_big_button_and_the_lock_and_main_has_neither(self):
        for part in ('id="bn-ask"', 'src="/bernie.png"', "ASK BERNIE", 'id="bn-lock"', "Lock this plan (",
                     "lock_left_s", "'/api/bernie'", "{ action: 'ask' }", "{ action: 'lock' }", "checking…"):
            self.assertIn(part, self.pit)
            self.assertNotIn(part, self.main)                             # Main has the Practice Session button there
        self.assertIn("drawBernie(s.bernie", self.pit)
        self.assertNotIn("drawBernie", self.main)
        self.assertNotIn('id="bn-', self.main)                            # no switch, no chip, no plan on offer
        setup = (ROOT / "race_engineer" / "web" / "setup.html").read_text(encoding="utf-8")
        self.assertIn('id="c-tick"', setup)                               # "✓ Key loaded" in /setup's Claude panel
        self.assertIn("Claude", self.pit[self.pit.index("function drawBernie"):])

    def test_claude_shows_beside_the_button_never_under_it(self):
        # "✓ API" while Claude works the plan out: beside the button's name on Pit (a chip of its own,
        # never in #bn-sub, which has only the state words). Ask Bernie is not on Main.
        self.assertNotIn('id="bn-claude"', self.main)
        # A real display value: the stylesheet hides the chip (#bn-claude{display:none}), so clearing
        # its own style ('') would never show it.
        self.assertIn('<span>ASK BERNIE<span id="bn-claude">&#10003; API</span><small id="bn-sub"></small></span>',
                      self.pit)
        self.assertIn("$('bn-claude').style.display = b.on && b.claude ? 'inline-block' : 'none';", self.pit)
        self.assertIn("#bn-claude{display:none;", self.pit)

    def test_no_idle_line_under_the_button(self):
        # Under ASK BERNIE only the state words (Off, checking, saying the plan, press again to lock);
        # nothing while it waits to be pressed, and the empty line takes no room.
        for page in (self.pit,):
            draw = page[page.index("function drawBernie"):]
            draw = draw[:draw.index("\n}\n")]
            for gone in ("Claude will work it out", "one plan for boxing next lap", "box next lap?", "\\u2713 Claude",
                         "'ck'"):
                self.assertNotIn(gone, draw)
                self.assertNotIn(gone, page[page.index("<body>"):].split("<script>")[0])
            self.assertIn("$('bn-sub').textContent = !b.on ? 'Off' : b.phase === 'checking' ? 'checking…'\n"
                          "    : p ? (left == null ? 'saying the plan…' : 'press again to lock') : '';", draw)
            self.assertIn("#bn-ask small:empty{display:none}", page)

    def test_the_take_shows_claudes_corners_and_repair(self):
        # Locked with Claude's take: a change of some tyres in the voice's words (the state's
        # next_stop.setup.tyres, "Front Mediums. Keep Rears."), the repair or not, its stop time.
        for page, caller in ((self.pit, "takeText(n.take, n.setup ? n.setup.tyres : '')"),
                             (self.main, "takeText(g.take, multiClass(s), su ? su.tyres : '')")):
            take = page[page.index("function takeText"):]
            take = take[:take.index("\n}\n")]
            self.assertIn("if (tyres) bits.push(tyres);", take)
            self.assertIn(caller, page)
            self.assertNotIn("'NEW ' + t.corners", take)
            self.assertNotIn("'New ' + t.corners", take)
            self.assertIn("t.repair === true) bits.push('Repair')", take)
            self.assertIn("t.repair === false) bits.push('No repair')", take)
        self.assertIn("bits.push('about ' + t.est_stop_s + ' s')", self.main)
        # The stop time on the locked stop is Claude's (bernie.validate's take_set).
        plan = bernie.validate(GOOD, calc())
        self.assertEqual(plan["stops"][0]["est_stop_s"], 48.0)
        self.assertEqual(plan["stops"][0]["corners"], ["FL", "RL"])

    def test_the_plans_line_leads_with_the_box_words(self):
        # The Pit screen shows p.head (bernie.head_words: the box words as they stand on the lap in
        # progress, then Claude's headline if it adds something), never Claude's headline on its own.
        for page in (self.pit,):
            draw = page[page.index("function drawBernie"):]
            draw = draw[:draw.index("\n}\n")]
            self.assertIn(BN_HEAD_JS, draw)                               # what page_head() mirrors
            self.assertNotIn("p.headline", draw)

    def test_the_take_names_the_tyres_the_plan_said(self):
        # The tyres as said (next_stop.setup.tyres) win; without them the kind of tyre on the take
        # (compound_change, from Claude's take_set) comes before the corners and the keep-or-new:
        # "Keep These Tyres" when Claude keeps them, "All New Wets" when it fits them.
        for page in (self.pit, self.main):
            take = page[page.index("function takeText"):]
            take = take[:take.index("\n}\n")]
            kind = take.index("if (t.compound_change && t.compound)")
            self.assertLess(take.index("if (tyres) bits.push(tyres);"), kind)
            self.assertLess(kind, take.index("else if (t.new_tyres != null)"))
            self.assertIn("'Keep These Tyres'", take)
        take = self.pit[self.pit.index("function takeText"):]
        self.assertLess(take.index("if (t.compound_change && t.compound)"),
                        take.index("else if (t.new_tyres && t.corners"))

    def test_a_change_to_slicks_is_named_by_the_compound(self):
        # Claude's plan fits slicks on all four: said and shown by the car's own dry compound, never
        # "All New Slicks." (a GT3 in Le Mans Ultimate: Medium and Wet).
        ask = {"corners": ["FL", "FR", "RL", "RR"], "compound": "dry", "tyre_name": "Wet",
               "tyre_list": ["Medium", "Wet"]}
        self.assertEqual(bernie.tyre_words(ask), "All New Mediums.")
        self.assertEqual(bernie.tyre_words(dict(ask, tyre_list=["Soft", "Hard", "Wet"])), "All New Softs.")
        self.assertEqual(bernie.tyre_words(dict(ask, tyre_list=None)), "All New Mediums.")
        self.assertEqual(bernie.tyre_words(dict(ask, compound="wet", tyre_name="Medium")), "All New Wets.")
        shown = bernie.brief({"ask": dict(ask, box_words="Box next lap")})
        self.assertEqual(shown["tyres"], "All New Mediums")
        # The Pit screen shows those words, and its own stand-ins never say "Slicks".
        take = self.pit[self.pit.index("function bernieTake"):]
        self.assertIn("p.tyres ||", take[:take.index("\n}\n")])
        for page in (self.pit, self.main):
            self.assertNotIn("'slicks'", page.replace("CAT_NAME = { dry: 'slicks'", ""))

    def test_the_icon_is_the_stream_decks(self):
        self.assertEqual((ROOT / "race_engineer" / "web" / "bernie.png").read_bytes(),
                         (ROOT / "streamdeck" / "png" / "bernie.png").read_bytes())


if __name__ == "__main__":
    unittest.main()
