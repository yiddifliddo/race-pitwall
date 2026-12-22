"""The race plan the engineer follows (Engineer.set_baseline, state["baseline"]).

The driver picks a whole plan before the race: the stop laps and the tyres at each stop. The
engineer follows it through the real update: the next-stop call, the box countdown and the box
call are the plan's, with every fill and ratio worked out live. When the race no longer fits the
plan the same shape is spread again and the driver is told once ("Plan changed. Box lap 16.");
when that cannot be done the plan is let go ("Race plan off. Following the best plan."). A plan the
driver locks comes first, and the plan is back when it is unlocked.

Driven with the simulator, whose driver obeys Engineer.orders: a Hypercar that laps in about 104 s
and goes about 13 laps on a load of energy, in a race that ends at the clock.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import threading
import unittest
from collections import Counter
from unittest import mock
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from race_engineer import engineer as engineer_mod
from race_engineer import raceplan
from race_engineer.engineer import Engineer
from race_engineer.pitcalls import PitCalls, baseline_calls, next_stop, ratio_words, recheck_words, take_words
from race_engineer.plans import Assumptions
from race_engineer.server import App
from race_engineer.simulator import CLASSES as SIM_CLASSES, Simulator
from race_engineer.strategist import Strategist

SHORT_FIRST = {"key": "raceplan", "name": "Short first", "shape": "short_first",
               "stop_laps": [9, 22], "new_tyres": [False, True]}
# Lap 16 is further than the car goes on what it starts with: the race is thirstier than the plan.
TOO_LONG = {"key": "raceplan", "name": "Long first", "shape": "long_first",
            "stop_laps": [16, 28], "new_tyres": [False, False]}
DATA_RUN = {"key": "datarun", "name": "Practice data run", "shape": "even", "stop_laps": [6], "new_tyres": [False]}
LONG_FIRST = {"key": "raceplan", "name": "Long first", "shape": "long_first",
              "stop_laps": [13, 26], "new_tyres": [False, False]}
EVEN_SPLIT = {"key": "raceplan", "name": "Even split", "shape": "even", "stop_laps": [12, 23], "new_tyres": [False, False]}
# Races where nothing happens, by the simulator's seed, and the lap each is driven to (None: to the
# flag). With these seeds the plan used to change: the race read two laps long early on (1), a stint
# was a hundredth of a lap more than a full load on one lap's burn figure (5, 12), and a stop was
# added after the last stop and taken off again (20).
QUIET_SEEDS = {1: 12, 5: None, 12: 15, 20: None}
OFF_NOTE = "Race plan no longer fits: back to the engineer's own plans"
OFF_WORDS = "Race plan off. Following the best plan."


class LinkUp(Strategist):
    """A plan picker link that is up and has not answered: its call says it is waiting."""

    def __init__(self):
        super().__init__(enabled=False)
        self._client, self.state = object(), "ready"

    def maybe_ask(self, summary, plans, trigger):            # nothing is sent anywhere
        pass


def drive(plan=None, *, minutes=60, until_lap=None, practice=False, fuel_ratio=None, obey=None, see=None,
          each=None, seed=3, strategist=None, tune=None, prepare=None, sim_kw=None, advise=False, until=None):
    """A simulated session driven through the real Engineer and PitCalls, the simulated driver doing
    as Engineer.orders say. `plan` is given before the first update. `obey(orders)` changes what the
    driver is told, `see(snap)` what the engineer is shown, `each(eng, state)` runs after every update,
    `tune(sim)` before every step of the simulator, `prepare(eng)` once before the first update.
    `sim_kw`: more for the Simulator (the grid, the weather). `advise`: the simulated driver is told
    what the screen says too (Simulator.advise: with follow_calls and nothing in its orders it boxes
    on the crossover's call). `until(eng, sim)`: True ends the session there (after that update).

    Returns {"rows": one an update, "said": [(lap, words)], "stops": [the car's pit visits]}."""
    kw = {"fuel_ratio": fuel_ratio, "follow_ratio": True} if fuel_ratio else {}
    sim = Simulator(race_minutes=minutes, seed=seed, **kw, **(sim_kw or {}))
    eng, calls = Engineer(log_dir=None, strategist=strategist), PitCalls()
    asked, ask = [], eng.strategist.maybe_ask

    def maybe_ask(*a, **k):                  # the plan picker, counted
        asked.append(1)
        return ask(*a, **k)

    eng.strategist.maybe_ask = maybe_ask
    if prepare is not None:
        prepare(eng)
    if plan is not None:
        eng.set_baseline(plan)
    rows, said, stops, was_pit = [], [], [], False
    while True:
        if tune is not None:
            tune(sim)
        sim.step(0.5)
        snap = sim.snapshot()
        if practice:
            snap = replace(snap, extra={**snap.extra, "session": 1})
        if see is not None:
            snap = see(snap)
        before = len(asked)
        state = eng.update(snap)
        sim.follow(obey(eng.orders) if obey is not None else eng.orders)
        if advise:
            sim.advise(state["next_stop"], crossover=state["crossover"])
        if each is not None:
            each(eng, state)
        p, guide = state["player"], state["guide"]
        said += [(p["lap"], str(w)) for w in calls.update(state)]
        if p["in_pit"] and not was_pit:
            stops.append({"lap": p["lap"], "take": (guide or {}).get("take"), "sets": eng.tyres.sets_used,
                          "tyres": snap.tyre_compound, "t": snap.elapsed_s})
        elif was_pit and not p["in_pit"]:
            stops[-1].update(sets_after=eng.tyres.sets_used, energy_out=snap.energy_pct, fuel_out=snap.fuel_l)
        was_pit = p["in_pit"]
        rows.append({"lap": p["lap"], "t": snap.elapsed_s, "in_pit": p["in_pit"], "base": state["baseline"],
                     "guide": guide, "next_stop": state["next_stop"], "asked": len(asked) > before,
                     "ratio": p.get("ratio_recommended"), "plans": [x["key"] for x in state["plans"]],
                     "note": state["call"].get("note"), "frac": player_of(snap).lap_frac,
                     "headline": state["call"].get("headline"), "crossover": state["crossover"],
                     "orders": eng.orders})
        if state["session"]["finished"] or (until_lap is not None and p["lap"] >= until_lap) \
                or (until is not None and until(eng, sim)):
            return {"rows": rows, "said": said, "stops": stops}
        if len(rows) > minutes * 150:            # (two updates a second: well past the flag)
            raise AssertionError("the simulated session did not end")


def player_of(snap):
    """The player's car in a snapshot."""
    return next(c for c in snap.cars if c.id == snap.player_id)


def over_the_line(lap: int, part: float, wrong):
    """see(): what the engineer is shown is `wrong(snap)` from the last `part` of the lap before `lap`
    to the first `part` of `lap` (0.05 of a lap is about 5 s), and the snapshot as it is otherwise."""
    def see(snap):
        p = player_of(snap)
        on = p.laps + 1
        if (on == lap - 1 and p.lap_frac >= 1.0 - part) or (on == lap and p.lap_frac < part):
            return wrong(snap)
        return snap
    return see


def longer_race(by_s: float):
    """wrong(): the clock shows this much more time to run (the race reads laps longer than it is)."""
    return lambda snap: replace(snap, time_left_s=snap.time_left_s + by_s)


def lap_race(laps: int):
    """see(): the race is run to this many laps, not to the clock (which is given time to spare)."""
    return lambda snap: replace(snap, extra={**snap.extra, "max_laps": laps, "clock_left_s": snap.time_left_s})


def stay_out(lap: int):
    """obey(): the driver stays out on the lap the plan stops."""
    return lambda o: dict(o, stop_lap=99) if o and o.get("stop_lap") == lap else o


def thirstier(share: float = 1.06, from_lap: int = 3):
    """tune(): the player's car burns `share` times the fuel and energy from `from_lap` on."""
    done = []

    def tune(sim):
        if not done and sim.player.laps + 1 >= from_lap:
            done.append(1)
            sim.player.burn *= share
            sim.player.eburn *= share
    return tune


def first(*sees):
    """see(): several of them, one after the other."""
    def see(snap):
        for one in sees:
            snap = one(snap)
        return snap
    return see


def box_calls(said) -> list:
    """The box calls for a lap that were said: (lap, words)."""
    return [(lap, w) for lap, w in said if w.startswith(("Box this lap.", "Box for "))]


def statuses(rows) -> list:
    """The plan's status through the session, each change once (None: no plan in the state)."""
    out = []
    for r in rows:
        s = r["base"]["status"] if r["base"] else None
        if not out or out[-1] != s:
            out.append(s)
    return out


def plan_calls(said) -> list:
    """What was said about the plan itself: the start call, a change, letting it go."""
    return [(lap, w) for lap, w in said if w.startswith(("Race plan", "Plan changed", "Data run plan"))]


def changes(rows) -> list:
    """Each change of the plan the state reported, once, in order."""
    out = []
    for r in rows:
        ch = (r["base"] or {}).get("changed")
        if ch and (not out or out[-1]["n"] != ch["n"]):
            out.append(ch)
    return out


@lru_cache(maxsize=None)
def race(name: str) -> dict:
    """The simulated sessions the tests below read, each run once."""
    if name == "to plan":
        return drive(SHORT_FIRST)
    if name == "thirsty":
        return drive(TOO_LONG)
    if name == "missed":                     # the driver stays out on lap 9
        return drive(SHORT_FIRST, until_lap=13,
                     obey=lambda o: dict(o, stop_lap=99) if o and o.get("stop_lap") == 9 else o)
    if name in ("lock", "long lock"):        # plan A locked on lap 4, unlocked on lap 6 / on lap 12
        done, unlock = set(), 6 if name == "lock" else 12

        def each(eng, state):
            lap = state["player"]["lap"]
            if lap == 4 and "lock" not in done and state["plans"] and eng.select_plan("A"):
                done.add("lock")
            if lap == unlock and "lock" in done and "unlock" not in done:
                done.add("unlock")
                eng.select_plan("")
        return drive(SHORT_FIRST, until_lap=10 if name == "lock" else 14, each=each)
    if name in ("no fuel", "blip"):          # the fuel reads 1 litre for 15 s / for 6 s of lap 4
        end = 345.0 if name == "no fuel" else 336.0
        return drive(SHORT_FIRST, until_lap=6,
                     see=lambda s: replace(s, fuel_l=1.0) if 330.0 <= s.elapsed_s < end else s)
    if name == "added stop":                 # after the plan's one stop the race reads 4 laps longer over a line
        return drive(dict(SHORT_FIRST, shape="even", stop_laps=[8], new_tyres=[False]), minutes=30, until_lap=14,
                     see=over_the_line(12, 0.05, longer_race(400.0)))
    if name == "added mid-race":             # the race reads 4 laps longer over the line of lap 12
        return drive(SHORT_FIRST, until_lap=15, see=over_the_line(12, 0.05, longer_race(400.0)))
    if name == "added twice":                # ... and again, as much, over the line of lap 15; more over lap 18's
        return drive(SHORT_FIRST, until_lap=20,
                     see=first(over_the_line(12, 0.05, longer_race(400.0)), over_the_line(15, 0.05, longer_race(400.0)),
                               over_the_line(18, 0.05, longer_race(700.0))))
    if name == "one bad lap":                # on lap 11 the fuel reads low for 6 s: lap 22 looks out of reach
        return drive(SHORT_FIRST, until_lap=13,
                     see=lambda s: replace(s, fuel_l=s.fuel_l * 0.3) if 1180.0 <= s.elapsed_s < 1186.0 else s)
    if name == "two seconds over a line":    # the race reads 4 laps longer for 2 s, the line of lap 12 in them
        return drive(SHORT_FIRST, until_lap=13, see=over_the_line(12, 0.01, longer_race(400.0)))
    if name == "back late":                  # ... from the end of lap 11 until 10 s before the end of lap 12
        def see(snap):
            p = player_of(snap)
            long = (p.laps + 1 == 11 and p.lap_frac >= 0.95) or (p.laps + 1 == 12 and p.lap_frac < 0.90)
            return longer_race(400.0)(snap) if long else snap
        return drive(SHORT_FIRST, until_lap=15, see=see)
    if name == "quiet long first":           # the stop of lap 26: the race reads a lap shorter during the in-lap
        return drive(LONG_FIRST, seed=2, until_lap=28)
    if name.startswith("quiet "):            # "quiet 5": a race where nothing happens, with that seed
        seed = int(name.split()[1])
        return drive(SHORT_FIRST, seed=seed, until_lap=QUIET_SEEDS[seed])
    if name.startswith("thirstier at the end "):     # "... 18": the car burns 18 % more from lap 23, after its last stop
        return drive(SHORT_FIRST, tune=thirstier(1.0 + int(name.split()[-1]) / 100.0, 23))
    if name.startswith("thirstier "):        # "thirstier 1": the car burns 6 % more from lap 3 on, that seed
        return drive(SHORT_FIRST, seed=int(name.split()[1]), tune=thirstier())
    if name == "lap race":
        # 35 laps, not a time: the last stint is 13 laps, and a full load does 13 and a half. Seed 1:
        # on some laps' burn figures the half lap of margin every fill carries is not quite there.
        return drive(dict(SHORT_FIRST, new_tyres=[False, False]), minutes=100, seed=1, until_lap=24, see=lap_race(35))
    if name == "no fuel on the stop's lap":  # the fuel reads next to nothing for 19 s of lap 9, the box call made
        def see(snap):
            p = player_of(snap)
            return replace(snap, fuel_l=0.2) if p.laps + 1 == 9 and 0.30 <= p.lap_frac < 0.48 else snap
        return drive(SHORT_FIRST, until_lap=11, see=see)
    if name.startswith("missed with tyres "):        # "... 10": new tyres planned for lap 9, none for lap 22
        tyres = [c == "1" for c in name.split()[-1]]
        return drive(dict(SHORT_FIRST, new_tyres=tyres), until_lap=13, obey=stay_out(9))
    if name == "missed, the race reading long":
        # The driver stays out on lap 9, and over the line of lap 10 the race reads 6 laps longer.
        return drive(SHORT_FIRST, until_lap=14, see=over_the_line(10, 0.05, longer_race(600.0)),
                     obey=lambda o: dict(o, stop_lap=99) if o and o.get("stop_lap") == 9 else o)
    if name in ("rain", "rain with a plan", "rain with a lock"):
        # Heavy rain from minute 10: with no plan the engineer says "Box for wets" on lap 10.
        done = set()

        def each(eng, state):                # the driver locks plan A on lap 4 (a stop well after lap 10)
            if name == "rain with a lock" and not done and state["player"]["lap"] == 4 and state["plans"] \
                    and eng.select_plan("A"):
                done.add("lock")
        return drive(None if name == "rain" else EVEN_SPLIT, seed=7, until_lap=14, advise=True, each=each,
                     sim_kw={"weather": "rain-at:10:0.9", "follow_calls": True, "exact_pits": True})
    if name == "drive-through":              # down the pit lane at the end of lap 5, nothing taken
        on = {"lap": 0}
        nothing = {"stop_lap": 5, "take": {"lap": 5, "add_l": 0.0, "energy_to_pct": None, "new_tyres": False},
                   "fuel_target": None}
        return drive(SHORT_FIRST, until_lap=11, each=lambda eng, state: on.update(lap=state["player"]["lap"]),
                     obey=lambda o: nothing if on["lap"] == 5 else o)
    if name == "early stop":                 # the driver boxes at the end of lap 7, two laps before the plan
        on = {"lap": 0}
        return drive(SHORT_FIRST, until_lap=9, each=lambda eng, state: on.update(lap=state["player"]["lap"]),
                     obey=lambda o: dict(o, stop_lap=7) if o and on["lap"] == 7 and o.get("stop_lap") == 9 else o)
    if name == "given on lap 10":            # no plan until lap 10; the car has stopped on lap 9 by then
        on = {"lap": 0}
        stop = {"stop_lap": 9, "take": {"lap": 9, "add_l": 0.0, "energy_to_pct": 100, "new_tyres": False},
                "fuel_target": None}

        def each(eng, state):
            on["lap"] = state["player"]["lap"]
            if on["lap"] >= 10 and not state["player"]["in_pit"] and "given" not in on:
                on["given"] = eng.set_baseline(SHORT_FIRST)       # back on the track after that stop
        return drive(None, until_lap=12, each=each, obey=lambda o: o or (stop if on["lap"] == 9 else None))
    if name == "another session's figure":
        # No lap of this session counts (the fuel and the energy read the same all the time), and the
        # burn figure there is comes from earlier sessions: on it lap 9 is out of reach.
        def prepare(eng):
            eng._history_seed = lambda snap, player, cat=None: {"fuel_per_lap": 3.6, "energy_per_lap": 13.0}
        return drive(SHORT_FIRST, until_lap=6, prepare=prepare,
                     see=lambda s: replace(s, fuel_l=80.0, energy_pct=90.0))
    if name == "ratio":
        return drive(SHORT_FIRST, until_lap=10, fuel_ratio=0.45)
    if name == "data run":
        return drive(DATA_RUN, minutes=30, until_lap=9, practice=True)
    if name == "data run in a race":
        return drive(DATA_RUN, minutes=30, until_lap=3)
    if name == "race plan in practice":
        return drive(SHORT_FIRST, minutes=30, until_lap=3, practice=True)
    if name == "picker link up":
        return drive(SHORT_FIRST, until_lap=3, strategist=LinkUp())
    raise KeyError(name)


class FollowingThePlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.run_ = race("to plan")
        cls.rows, cls.said, cls.stops = cls.run_["rows"], cls.run_["said"], cls.run_["stops"]

    def test_the_car_stops_on_the_planned_laps_and_nowhere_else(self):
        self.assertEqual([s["lap"] for s in self.stops], [9, 22])

    def test_the_planned_tyres_go_on_at_each_stop(self):
        self.assertEqual([s["take"]["new_tyres"] for s in self.stops], [False, True])
        self.assertEqual([s["sets_after"] - s["sets"] for s in self.stops], [0, 1])

    def test_a_plan_given_before_any_lap_is_kept_and_then_followed(self):
        first = self.rows[0]
        self.assertEqual(first["base"], {"key": "raceplan", "name": "Short first", "shape": "short_first",
                                         "status": "waiting", "stop_laps": [9, 22], "next_lap": 9,
                                         "changed": None, "note": None, "n": 1})
        self.assertIsNone(first["guide"])                   # no burn figure yet: nothing to count down to
        followed = next(r for r in self.rows if r["base"]["status"] == "following")
        self.assertLessEqual(followed["lap"], 2)
        self.assertEqual((followed["base"]["stop_laps"], followed["guide"]["stop_lap"]), ([9, 22], 9))

    def test_the_state_says_how_the_plan_stands_at_each_stage(self):
        self.assertEqual(statuses(self.rows), ["waiting", "following", "done"])
        mid = next(r for r in self.rows if r["lap"] == 15)
        self.assertEqual((mid["base"]["stop_laps"], mid["base"]["next_lap"], mid["base"]["changed"]), ([22], 22, None))
        late = next(r for r in self.rows if r["lap"] == 28)
        self.assertEqual((late["base"]["status"], late["base"]["stop_laps"], late["base"]["next_lap"]),
                         ("following", [], None))
        self.assertEqual((late["guide"]["phase"], late["guide"]["headline"]), ("done", "No more stops"))
        last = self.rows[-1]["base"]
        self.assertEqual((last["status"], last["note"]), ("done", None))    # the race is over: not let go

    def test_the_guide_carries_the_plans_name(self):
        guides = [r["guide"] for r in self.rows if r["guide"]]
        self.assertEqual({(g["key"], g["name"]) for g in guides}, {("raceplan", "Race plan: Short first")})
        self.assertTrue(all(r["next_stop"]["plan_name"] == "Race plan: Short first"
                            for r in self.rows if r["guide"]))

    def test_the_next_planned_lap_is_kept_after_a_stop(self):
        # A locked plan turns into "Run long" after its stop; the race plan keeps its next lap.
        after = [r for r in self.rows if 10 <= r["lap"] <= 21 and not r["in_pit"]]
        self.assertEqual({(r["guide"]["stop_lap"], r["guide"]["name"]) for r in after},
                         {(22, "Race plan: Short first")})

    def test_the_car_in_its_box_is_still_at_that_stop(self):
        # The box is past the line: the lap count goes up in the pit lane, and the stop is not "missed".
        in_box = [r for r in self.rows if r["in_pit"] and r["lap"] == 10]
        self.assertTrue(in_box)
        self.assertEqual({(r["base"]["status"], tuple(r["base"]["stop_laps"]), r["guide"]["phase"]) for r in in_box},
                         {("following", (9, 22), "pit")})
        self.assertEqual(changes(self.rows), [])

    def test_the_start_call_is_said_once(self):
        self.assertEqual([w for _, w in plan_calls(self.said)], ["Race plan: short first. First stop lap 9."])
        self.assertLessEqual(plan_calls(self.said)[0][0], 3)

    def test_the_countdown_and_the_box_call_follow_the_plan(self):
        self.assertEqual([lap for lap, w in self.said if w.startswith("Box in 5 laps. ")], [4, 17])
        self.assertEqual([lap for lap, w in self.said if w.startswith("Box in 3 laps. ")], [6, 19])
        self.assertEqual([lap for lap, w in self.said if w.startswith("Box next lap. ")], [8, 21])
        box = [(lap, w) for lap, w in self.said if w.startswith("Box this lap.")]
        self.assertEqual([lap for lap, _ in box], [9, 22])
        self.assertTrue(box[0][1].endswith("Keep These Tyres."), box)
        self.assertTrue(box[1][1].endswith("All New Mediums."), box)
        # Each countdown call says the set-up its box call says.
        for lap, words in box:
            fill = words[len("Box this lap. "):]
            for head, back in (("Box in 5 laps.", 5), ("Box in 3 laps.", 3), ("Box next lap.", 1)):
                self.assertIn((lap - back, f"{head} {fill}"), self.said)

    def test_nothing_is_said_twice(self):
        counted = Counter((lap, w) for lap, w in self.said if w.startswith(("Box this", "Box next", "Box in")))
        self.assertEqual(set(counted.values()), {1})
        self.assertEqual(len(plan_calls(self.said)), 1)

    def test_the_plan_picker_is_not_asked_to_pick_a_plan_while_the_race_plan_is_followed(self):
        self.assertTrue(all(r["asked"] for r in self.rows if r["base"]["status"] == "waiting"))
        self.assertFalse(any(r["asked"] for r in self.rows if r["base"]["status"] == "following"))

    def test_the_strategy_panel_does_not_say_it_is_waiting_while_the_race_plan_is_followed(self):
        rows = race("picker link up")["rows"]
        waiting = {r["note"] for r in rows if r["base"]["status"] == "waiting"}
        self.assertEqual(len(waiting), 1)
        self.assertTrue(next(iter(waiting)).startswith("Waiting for "))      # the link's own note, before
        self.assertEqual({r["note"] for r in rows if r["base"]["status"] == "following"},
                         {"Not asked while the race plan is followed"})

    def test_a_quicker_plan_is_offered_on_the_screen_and_never_said(self):
        offered = {r["guide"]["alt"]["name"] for r in self.rows if r["guide"] and r["guide"]["alt"]}
        self.assertTrue(offered)
        for _, w in self.said:
            self.assertFalse(any(name in w for name in offered), w)
            self.assertNotIn("recommended", w)
            self.assertFalse(w.startswith("Plan A"), w)


class DriftTests(unittest.TestCase):
    def test_a_thirstier_race_than_planned_spreads_the_plan_again_and_says_so_once(self):
        run = race("thirsty")
        rows, said = run["rows"], run["said"]
        self.assertEqual(len(changes(rows)), 1)
        ch = changes(rows)[0]
        self.assertEqual((ch["from"], ch["why"]), ([16, 28], "Cannot reach lap 16 on the energy you have."))
        self.assertLess(ch["to"][0], 16)
        self.assertEqual(ch["at_lap"], next(lap for lap, w in said if w.startswith("Plan changed")))
        # Said once, with the new lap; no start call for a plan that was never followed as given.
        self.assertEqual([w for _, w in plan_calls(said)], [f"Plan changed. Box lap {ch['to'][0]}."])
        # The plan's laps are replaced, and the car stops on the new ones.
        self.assertEqual([s["lap"] for s in run["stops"]], ch["to"])
        after = next(r for r in rows if r["base"]["changed"])
        self.assertEqual((after["base"]["status"], after["base"]["stop_laps"], after["base"]["next_lap"]),
                         ("following", ch["to"], ch["to"][0]))
        self.assertEqual(after["guide"]["warning"], "Plan changed. Cannot reach lap 16 on the energy you have.")

    def test_a_plan_that_does_not_fit_waits_for_the_cars_own_burn_figure(self):
        # Until a lap has been counted the figure is not this session's own: the plan is kept, not spread.
        rows = race("thirsty")["rows"]
        self.assertEqual(statuses(rows)[:2], ["waiting", "following"])
        early = [r for r in rows if r["lap"] == 1]
        self.assertEqual({(r["base"]["status"], tuple(r["base"]["stop_laps"])) for r in early}, {("waiting", (16, 28))})
        self.assertTrue(all(r["guide"] is None for r in early))

    def test_a_missed_stop_spreads_the_plan_again(self):
        run = race("missed")
        rows, said = run["rows"], run["said"]
        self.assertEqual(len(changes(rows)), 1)
        ch = changes(rows)[0]
        self.assertEqual((ch["from"], ch["why"], ch["at_lap"]), ([9, 22], "Missed the stop planned for lap 9.", 10))
        self.assertGreaterEqual(ch["to"][0], 10)
        self.assertEqual(run["stops"][0]["lap"], ch["to"][0])
        told = plan_calls(said)[1:]                          # (after the start call)
        self.assertEqual(len(told), 1)
        self.assertEqual(told[0][0], 10)
        self.assertTrue(told[0][1].startswith(f"Plan changed. Box lap {ch['to'][0]}."), told)

    def test_a_change_for_the_next_lap_says_what_the_car_takes_and_stands_in_for_box_next_lap(self):
        run = race("missed")
        ch = changes(run["rows"])[0]
        self.assertEqual(ch["to"][0], 11)                    # the stop is the lap after the change
        words = next(w for _, w in run["said"] if w.startswith("Plan changed"))
        self.assertRegex(words, r"^Plan changed\. Box lap 11\. Energy to \d+ percent, \d+ laps\. .*Tyres\.$")
        self.assertEqual([lap for lap, w in run["said"] if w.startswith("Box next lap.")], [8])     # (for lap 9: not again)
        self.assertEqual([lap for lap, w in run["said"] if w.startswith("Box this lap.")], [9, 11])

    def test_a_stop_added_after_the_plans_last_stop_is_taken_off_when_it_is_not_needed_after_all(self):
        # The race reads four laps longer from just before the line of lap 12 to just after it.
        run = race("added stop")
        rows, said = run["rows"], run["said"]
        self.assertEqual([s["lap"] for s in run["stops"]], [8])
        added, off = changes(rows)
        self.assertEqual((added["from"], len(added["to"]), added["at_lap"]), ([], 1, 12))
        self.assertEqual((off["from"], off["to"], off["at_lap"]), (added["to"], [], 13))
        self.assertEqual(off["why"], "The stop that was added is not needed after all.")
        told = plan_calls(said)[1:]
        self.assertEqual([w.split(". ")[0] + "." for _, w in told], ["Plan changed.", "Plan changed."])
        self.assertTrue(told[0][1].startswith(f"Plan changed. Box lap {added['to'][0]}."), told)
        self.assertEqual(told[1][1], "Plan changed. No more stops.")
        self.assertEqual(told[1][0], told[0][0] + 1)         # no more than one "Plan changed" a lap
        self.assertEqual(rows[-1]["base"]["stop_laps"], [])

    def test_a_stop_added_mid_race_is_taken_back_when_the_plan_as_it_was_fits_again(self):
        run = race("added mid-race")
        rows, said = run["rows"], run["said"]
        added, back = changes(rows)
        self.assertEqual((added["from"], len(added["to"]), added["at_lap"]), ([22], 2, 12))
        self.assertEqual((back["from"], back["to"], back["why"]),
                         (added["to"], [22], "The stop that was added is not needed after all."))
        self.assertEqual([s["lap"] for s in run["stops"]], [9])               # the added stop was never made
        told = plan_calls(said)[1:]
        self.assertEqual(back["at_lap"], 13)
        self.assertEqual([lap for lap, _ in told], [12, 13])                  # one "Plan changed" a lap
        self.assertTrue(told[0][1].startswith(f"Plan changed. Box lap {added['to'][0]}."), told)
        self.assertEqual(told[1][1], "Plan changed. Box lap 22.")
        self.assertEqual((rows[-1]["base"]["stop_laps"], rows[-1]["guide"]["stop_lap"]), ([22], 22))

    def test_a_plan_is_changed_at_the_first_moment_of_a_lap_and_put_back_at_the_first_moment_of_one(self):
        # The burn figure changes once a lap: a change that can wait is made as the lap begins, before
        # anything is said about the lap. (The first update of a lap is half a second into it at most.)
        rows = race("added mid-race")["rows"]
        for ch in changes(rows):
            at = next(r for r in rows if r["base"]["changed"] and r["base"]["changed"]["n"] == ch["n"])
            self.assertEqual(at["lap"], ch["at_lap"])
            self.assertLess(at["frac"], 0.02, ch)

    def test_a_stop_taken_back_is_not_added_again_unless_the_plan_is_further_from_fitting(self):
        # The race reads four laps longer over the line of lap 12 (a stop is added, and taken back on
        # lap 13), the same four laps over the line of lap 15 (nothing: the driver was told once), and
        # seven laps longer over the line of lap 18 (further off than before: the stop is added).
        run = race("added twice")
        chs = changes(run["rows"])
        self.assertEqual([(c["at_lap"], len(c["from"]), len(c["to"])) for c in chs],
                         [(12, 1, 2), (13, 2, 1), (18, 1, 2), (19, 2, 1)])
        self.assertEqual([lap for lap, w in plan_calls(run["said"]) if w.startswith("Plan changed")], [12, 13, 18, 19])
        between = [r for r in run["rows"] if r["lap"] in (14, 15, 16, 17)]
        self.assertEqual({tuple(r["base"]["stop_laps"]) for r in between}, {(22,)})
        self.assertEqual({r["guide"]["stop_lap"] for r in between}, {22})   # the countdown never left lap 22
        self.assertEqual([s["lap"] for s in run["stops"]], [9])

    def test_a_reading_that_is_wrong_for_a_few_seconds_of_one_lap_changes_nothing(self):
        # On lap 11 the fuel reads low for 6 s: lap 22 looks out of reach, and the plan could be spread
        # again. The car can still go on past this lap, so nothing is done before the next lap, and by
        # then the reading is right.
        run = race("one bad lap")
        low = [r for r in run["rows"] if 1180.0 <= r["t"] < 1186.0]
        self.assertTrue(low)
        self.assertEqual({(r["base"]["status"], tuple(r["base"]["stop_laps"]), r["guide"]["stop_lap"]) for r in low},
                         {("following", (22,), 22)})         # ... and the countdown stays on the plan's lap
        self.assertEqual(changes(run["rows"]), [])
        self.assertEqual(len(plan_calls(run["said"])), 1)    # the start call only
        self.assertEqual(run["rows"][-1]["base"]["stop_laps"], [22])

    def test_a_reading_wrong_for_two_seconds_changes_nothing_even_with_a_lap_line_in_them(self):
        # The race reads four laps longer for about 2 s, the line of lap 12 in the middle of them: the
        # plan could be spread again there, and is not (BASELINE_HOLD_S: the same race over 10 s of a
        # line is the test above, where a stop is added).
        run = race("two seconds over a line")
        self.assertEqual(changes(run["rows"]), [])
        self.assertEqual(len(plan_calls(run["said"])), 1)
        self.assertEqual(run["rows"][-1]["base"]["stop_laps"], [22])

    def test_a_stop_is_put_back_only_when_the_plan_has_fitted_again_for_ten_seconds(self):
        # The race reads long until 10 s before the end of lap 12 (and the count comes down 5 s after
        # that): at the line of lap 13 the plan as it was has fitted for about 5 s, so it is put back a
        # lap later, at the line of lap 14.
        chs = changes(race("back late")["rows"])
        self.assertEqual([(c["at_lap"], c["to"]) for c in chs][1:], [(14, [22])])
        self.assertEqual(chs[0]["at_lap"], 12)

    def test_a_plan_spread_again_with_more_stops_than_are_needed_is_spread_again_to_the_fewest(self):
        # Lap 9's stop is missed, and at the line of lap 10, where the plan is spread again at once,
        # the race reads 6 laps longer than it is: three stops. At the line of lap 11 the race reads
        # right and two stops do it: spread again, one call, and the stop is made on the new lap.
        run = race("missed, the race reading long")
        first, second = changes(run["rows"])
        self.assertEqual((first["at_lap"], first["why"], len(first["to"])), (10, "Missed the stop planned for lap 9.", 3))
        self.assertEqual((second["at_lap"], second["why"]), (11, "Fewer stops are needed now."))
        self.assertEqual(second["from"], first["to"])
        self.assertEqual(len(second["to"]), 2)
        told = [(lap, w) for lap, w in plan_calls(run["said"]) if w.startswith("Plan changed")]
        self.assertEqual([lap for lap, _ in told], [10, 11])
        self.assertTrue(told[1][1].startswith(f"Plan changed. Box lap {second['to'][0]}."), told)
        self.assertEqual([s["lap"] for s in run["stops"]], second["to"][:1])
        # No box call for the stop that went out of the plan (lap 11, when the new first stop is lap 12).
        self.assertEqual([lap for lap, w in run["said"] if w.startswith("Box this lap.")], [9] + second["to"][:1])
        self.assertEqual(run["rows"][-1]["base"]["stop_laps"], second["to"][1:])

    def test_a_plan_spread_again_keeps_the_drivers_tyre_choices(self):
        # Lap 9's stop is missed: the stops move to laps 11 and 24, and each still fits the tyres the
        # driver chose for it, whichever way round they chose. (Lap 24, not 23: the last stint of a
        # plan spread again keeps room for two laps more, raceplan.EXTRA_LAPS, not one.)
        for tyres, words in (("10", "All New Mediums."), ("01", "Keep These Tyres."), ("00", "Keep These Tyres.")):
            with self.subTest(tyres=tyres):
                run = race(f"missed with tyres {tyres}")
                ch, = changes(run["rows"])
                self.assertEqual((ch["from"], ch["to"]), ([9, 22], [11, 24]))
                stop, = run["stops"]
                self.assertEqual((stop["lap"], stop["take"]["new_tyres"]), (11, tyres[0] == "1"))
                self.assertEqual((stop["sets_after"] - stop["sets"]), int(tyres[0]))
                self.assertTrue(plan_calls(run["said"])[-1][1].endswith(words), plan_calls(run["said"]))
                later = [r["guide"]["take"]["new_tyres"] for r in run["rows"] if r["guide"] and r["guide"]["stop_lap"] == 24]
                self.assertGreater(len(later), 50)
                self.assertEqual(set(later), {tyres[1] == "1"})

    def test_a_race_to_the_clock_is_spread_again_for_the_race_a_lap_shorter_first_and_a_lap_race_as_it_is(self):
        # What raceplan.respread is asked: in a race run to the clock the race a lap shorter than it
        # reads first (the reading is long), then, when that cannot be spread, the race as it reads.
        # In a race of so many laps the race as it is, once. The driver's tyre choices go with every
        # one. (`timed` says which race it is; respread gives every race, timed or not, room for
        # raceplan.EXTRA_LAPS laps more with a stop still to make, so a lap race has that room too.)
        real = raceplan.respread

        def asked(see, minutes):
            calls = []

            def respread(shape, **kw):
                first_now = not any(c["at"] == (kw["current_lap"], kw["lap_frac"]) for c in calls)
                calls.append({"at": (kw["current_lap"], kw["lap_frac"]), "to_go": kw["laps_to_finish"],
                              "timed": kw["timed"], "tyres": kw["keep_tyres"]})
                return None if first_now and see is None else real(shape, **kw)
            with mock.patch.object(raceplan, "respread", respread):
                run = drive(dict(SHORT_FIRST, new_tyres=[True, False]), minutes=minutes, until_lap=11,
                            obey=stay_out(9), see=see)
            first = [c for c in calls if c["at"] == calls[0]["at"]]
            return run, first

        run, calls = asked(None, 60)
        self.assertEqual([c["timed"] for c in calls], [True, True])
        self.assertAlmostEqual(calls[0]["to_go"], calls[1]["to_go"] - 1.0)
        self.assertEqual([c["tyres"] for c in calls], [[True, False]] * 2)
        self.assertEqual(calls[0]["at"][0], 10)
        self.assertEqual([c["at_lap"] for c in changes(run["rows"])], [10])      # spread on the second asking
        run, calls = asked(lap_race(34), 100)
        self.assertEqual([(c["timed"], c["tyres"]) for c in calls], [(False, [True, False])])
        self.assertAlmostEqual(calls[0]["to_go"], 25.0, delta=0.05)              # lap 10 of 34, just begun
        self.assertEqual([c["at_lap"] for c in changes(run["rows"])], [10])

    def test_the_stop_of_this_lap_is_made_as_called_whatever_a_reading_then_says(self):
        # "Box this lap" has been said on lap 9, and then the fuel reads next to nothing for 19 s: off
        # the race, with nothing to spread. The stop is made as shown, and the plan goes on after it.
        run = race("no fuel on the stop's lap")
        lap9 = [r for r in run["rows"] if r["lap"] == 9 and not r["in_pit"]]
        self.assertEqual({r["guide"]["phase"] for r in lap9}, {"box"})
        self.assertEqual({(r["guide"]["take"]["energy_to_pct"], r["guide"]["take"]["add_l"]) for r in lap9}, {(100, 0.0)})
        self.assertEqual({r["orders"]["stop_lap"] for r in lap9}, {9})
        self.assertEqual([s["lap"] for s in run["stops"]], [9])
        self.assertEqual(changes(run["rows"]), [])
        self.assertEqual(statuses(run["rows"]), ["waiting", "following"])
        self.assertEqual(len(plan_calls(run["said"])), 1)                         # never "Race plan off."
        self.assertEqual(run["rows"][-1]["base"]["stop_laps"], [22])

    def test_a_plan_that_does_not_fit_on_another_sessions_burn_figure_waits_and_is_not_spread_again(self):
        # No lap of this session has been counted, and on the figure from earlier sessions lap 9 is
        # out of reach, lap after lap: the plan is kept as given, and waits.
        run = race("another session's figure")
        self.assertGreaterEqual(run["rows"][-1]["lap"], 6)
        self.assertEqual(statuses(run["rows"]), ["waiting"])
        self.assertEqual(changes(run["rows"]), [])
        self.assertEqual({tuple(r["base"]["stop_laps"]) for r in run["rows"]}, {(9, 22)})
        self.assertTrue(all(r["guide"] is None for r in run["rows"]))
        self.assertEqual(plan_calls(run["said"]), [])


class SteadyPlanTests(unittest.TestCase):
    """A race in which nothing happens follows the plan as given: no change, no "Plan changed", the
    stops on the planned laps and every box call's fill the fill that went in. With the simulator's
    seeds where the plan used to change (QUIET_SEEDS)."""

    def test_a_race_where_nothing_happens_follows_the_plan_as_given_whatever_the_seed(self):
        for seed, until in QUIET_SEEDS.items():
            with self.subTest(seed=seed):
                run = race(f"quiet {seed}")
                rows, said = run["rows"], run["said"]
                self.assertEqual(changes(rows), [])
                self.assertEqual([w for _, w in plan_calls(said)], ["Race plan: short first. First stop lap 9."])
                made = [s["lap"] for s in run["stops"]]
                self.assertEqual(made, [n for n in (9, 22) if until is None or n < until])
                self.assertEqual([lap for lap, _ in box_calls(said)], made)       # no box call with no stop
                self.assertNotIn("done", statuses(rows)[:-1])
                self.assertTrue(all(r["base"]["note"] is None for r in rows))      # never let go

    def test_a_shortfall_the_fills_own_margin_covers_changes_nothing(self):
        # A race of 35 laps (no clock to read long): the last stint, 13 laps, is inside a full load
        # but not always by the half lap of margin. The margin is the fill's to use.
        run = race("lap race")
        self.assertEqual(changes(run["rows"]), [])
        self.assertEqual([s["lap"] for s in run["stops"]], [9, 22])
        self.assertEqual(len(plan_calls(run["said"])), 1)
        self.assertEqual([lap for lap, _ in box_calls(run["said"])], [9, 22])
        self.assertEqual(run["stops"][-1]["take"]["energy_to_pct"], 100)

    def test_the_countdown_stays_on_the_planned_laps_all_race(self):
        for seed in (5, 20):
            with self.subTest(seed=seed):
                rows = [r for r in race(f"quiet {seed}")["rows"] if r["guide"] and not r["in_pit"]]
                shown = {(r["guide"]["stop_lap"], tuple(r["base"]["stop_laps"])) for r in rows}
                self.assertEqual(shown, {(9, (9, 22)), (22, (22,)), (None, ())})

    def test_every_box_call_says_the_fill_the_car_then_takes(self):
        for name in ("quiet 5", "quiet 20", "quiet long first"):
            with self.subTest(race=name):
                run = race(name)
                self.assertEqual(len(run["stops"]), 2)
                for stop in run["stops"]:
                    called = [w for lap, w in run["said"] if lap == stop["lap"] and w.startswith("Box this lap.")]
                    self.assertEqual(len(called), 1, called)
                    self.assertTrue(called[0].endswith(take_words(stop["take"], "Medium")), (called, stop["take"]))
                    # ... and that is what went in (the car has used a little by the pit exit).
                    target = stop["take"]["energy_to_pct"]
                    self.assertRegex(called[0], rf"Energy to {target:.0f} percent[.,]")
                    self.assertTrue(target - 1.5 <= stop["energy_out"] <= target + 0.5, (target, stop["energy_out"]))

    def test_the_fill_of_a_stop_is_held_through_its_lap_when_the_race_reads_a_lap_shorter(self):
        # Long first, seed 2: during the in-lap of lap 26 the race comes to read a lap shorter, and the
        # fill worked out afresh is 8 percent of energy less. The call said 78 percent: 78 goes in.
        run = race("quiet long first")
        in_lap = [r for r in run["rows"] if r["lap"] == 26 and not r["in_pit"] and r["guide"]["phase"] == "box"]
        self.assertGreater(len(in_lap), 100)
        self.assertEqual(len({(r["guide"]["take"]["energy_to_pct"], r["guide"]["take"]["add_l"]) for r in in_lap}), 1)
        self.assertEqual(changes(run["rows"]), [])
        self.assertEqual([s["lap"] for s in run["stops"]], [13, 26])

    def test_a_race_made_thirstier_changes_the_plan_once_and_the_new_plan_is_followed(self):
        # The car burns 6 % more from lap 3 on: lap 22 to the finish is more than a full load now.
        for seed in (1, 3):
            with self.subTest(seed=seed):
                run = race(f"thirstier {seed}")
                rows, said = run["rows"], run["said"]
                ch, = changes(rows)
                self.assertEqual(ch["from"], [9, 22])
                self.assertIn(ch["at_lap"], (4, 5, 6))       # within three laps, and on a lap's own figure
                told = [(lap, w) for lap, w in plan_calls(said) if not w.startswith("Race plan:")]
                self.assertEqual(len(told), 1, told)
                self.assertEqual(told[0][0], ch["at_lap"])
                self.assertTrue(told[0][1].startswith(f"Plan changed. Box lap {ch['to'][0]}."), told)
                self.assertEqual([s["lap"] for s in run["stops"]], ch["to"])      # followed to the flag
                self.assertEqual([lap for lap, w in said if w.startswith("Box this lap.")], ch["to"])
                self.assertEqual((rows[-1]["base"]["status"], rows[-1]["base"]["note"]), ("done", None))
                for stop in run["stops"]:
                    target = stop["take"]["energy_to_pct"]
                    self.assertTrue(target - 1.5 <= stop["energy_out"] <= target + 0.5, (target, stop["energy_out"]))

    def test_a_car_that_cannot_make_the_finish_after_its_last_stop_is_given_one_more_stop_in_time(self):
        # The last stop made, the car burns more: the finish is out of reach as the race reads, and in
        # reach only if the race is a lap shorter than it reads (a race run to the clock reads long).
        # That is left alone until the car's last chance to stop is this lap or the next, and then one
        # stop is added, once: never added, taken back and added again.
        for more, at in ((18, (32,)), (22, (31, 32))):
            with self.subTest(more=more):
                run = race(f"thirstier at the end {more}")
                ch, = changes(run["rows"])
                self.assertEqual((ch["from"], ch["why"]),
                                 ([], "Not enough energy to reach the finish without another stop."))
                self.assertIn(ch["at_lap"], at)
                self.assertEqual(len(ch["to"]), 1)
                self.assertIn(ch["to"][0] - ch["at_lap"], (0, 1))
                self.assertEqual([s["lap"] for s in run["stops"]], [9, 22] + ch["to"])
                told = [(lap, w) for lap, w in plan_calls(run["said"]) if w.startswith("Plan changed")]
                self.assertEqual([lap for lap, _ in told], [ch["at_lap"]])
                # The stop is this lap or the next, so the call says what the car takes.
                self.assertRegex(told[0][1], rf"^Plan changed\. Box lap {ch['to'][0]}\. Energy to \d+ percent[.,] ")
                self.assertGreater(run["stops"][-1]["energy_out"], run["stops"][-1]["take"]["energy_to_pct"] - 1.5)


LONG_CARS = {"hypercar": ("Hypercar", None), "lmp2": ("LMP2", None), "gt3": ("LMGT3", True)}


@lru_cache(maxsize=None)
def long_race(car: str, shape: str, seed: int, planned: int, more: int, old: tuple | None = None) -> dict:
    """A race of `planned` + `more` laps (the game's lap limit) on the race plan raceplan.spreads
    gives for `planned` laps, in the shape given, worked on the simulated car's own figures (its
    burn, tank and wear, as a practice data run would measure them) and started on the plan's own
    start load: "hypercar" (virtual energy and a fuel item), "lmp2" (litres) or "gt3" (virtual
    energy and a fuel ratio). Every car on the grid is of that class, at the same pace (so the
    player is not lapped and runs every lap of the limit). `old`: the stop laps of a plan made
    before every plan kept room for two laps more, followed in place of the spread's.

    Returns drive()'s, with "plan" (the plan given), "laps" (the laps the car ran) and "low" (the
    fewest laps the car had in hand on fuel or energy at any moment of the race)."""
    cls, ratio = LONG_CARS[car]
    minutes = (planned + more + 8) * SIM_CLASSES[cls][0] * 1.1 / 60.0       # (the clock never ends it)
    p = Simulator(race_minutes=minutes, seed=seed, grid=[(cls, 6)], pace_spread=0.0).player
    fig = {"fuel_per_lap": round(p.burn, 3), "capacity_l": p.tank, "wear_per_lap": round(max(p.wear), 3)}
    if p.eburn:
        fig["energy_per_lap"] = p.eburn
    if ratio:
        fig["fuel_ratio_lap"] = round(p.burn / p.eburn, 3)
    spread = next(s for s in raceplan.spreads(race_laps=planned, fig=fig) if s["key"] == shape)
    plan = {"key": "raceplan", "name": spread["name"], "shape": shape, "stop_laps": list(old or spread["stop_laps"]),
            "new_tyres": list(spread["new_tyres"]) if old is None else [False] * len(old), "start": spread["start"],
            "fig": fig}
    start, low, total, ran = spread["start"], [], planned + more, []

    def tune(sim):                           # the start load the plan says, set once before the start
        car = sim.player
        if not low:
            if car.energy is not None:
                car.energy = float(start["energy_pct"])
            car.fuel = min(car.tank, car.energy * sim.fuel_ratio) if ratio else float(start["fuel_l"])
            low.append(99.0)
        hand = car.fuel / car.burn if car.energy is None else min(car.fuel / car.burn, car.energy / car.eburn)
        low[0] = min(low[0], hand)
        if car.laps >= total - 1:
            # The simulated driver pits when the car cannot do a lap past this one: it does not
            # know the race ends at this lap's line. On the last lap of a lap race it does not.
            car.laps_left = lambda: 99.0

    run = drive(plan, minutes=minutes, seed=seed, fuel_ratio=start["fuel_ratio"] if ratio else None,
                sim_kw={"grid": [(cls, 6)], "pace_spread": 0.0}, see=lap_race(total), tune=tune,
                until=lambda eng, sim: ran.append(sim.player.laps) or sim.player.laps >= total)
    return dict(run, plan=plan, laps=ran[-1], low=low[0])


@lru_cache(maxsize=None)
def clock_race(car: str, shape: str, seed: int, planned: int, aim: int, run_to: int, stops_laps: bool = True) -> dict:
    """A race to the clock on the race plan raceplan.spreads gives for `planned` laps (timed), in
    the shape given, on the simulated car's own figures and started on the plan's own start load,
    as long_race. The clock is set to run out `aim` - 1.5 laps of racing pace past `planned` laps,
    with 70 s on top for each of the plan's stops, so the race reads long by the stops still to come
    until they are made. Driven to the end of lap `run_to` (the simulated driver making no stop on
    that last lap). `stops_laps` False: Engineer._stops_laps counts nothing (the race is taken only a
    lap shorter than it reads).

    Returns drive()'s, with "plan", "low" (the fewest laps the car had in hand on fuel or energy at
    any moment), "clock_s" (when the clock runs out) and "lines" ({laps done: the time the car
    crossed the line of that lap})."""
    cls, ratio = LONG_CARS[car]
    p = Simulator(race_minutes=60, seed=seed, grid=[(cls, 6)], pace_spread=0.0).player
    fig = {"fuel_per_lap": round(p.burn, 3), "capacity_l": p.tank, "wear_per_lap": round(max(p.wear), 3)}
    if p.eburn:
        fig["energy_per_lap"] = p.eburn
    if ratio:
        fig["fuel_ratio_lap"] = round(p.burn / p.eburn, 3)
    spread = next(s for s in raceplan.spreads(race_laps=planned, fig=fig, timed=True) if s["key"] == shape)
    plan = {"key": "raceplan", "name": spread["name"], "shape": shape, "stop_laps": list(spread["stop_laps"]),
            "new_tyres": list(spread["new_tyres"]), "start": spread["start"], "fig": fig, "timed": True}
    start, low, lines = spread["start"], [], {}
    clock_s = (planned + aim - 1.5) * p.pace + 70.0 * len(spread["stop_laps"])

    def tune(sim):
        car_ = sim.player
        if not low:
            if car_.energy is not None:
                car_.energy = float(start["energy_pct"])
            car_.fuel = min(car_.tank, car_.energy * sim.fuel_ratio) if ratio else float(start["fuel_l"])
            low.append(99.0)
        lines.setdefault(car_.laps, sim.t)
        hand = car_.fuel / car_.burn if car_.energy is None else min(car_.fuel / car_.burn, car_.energy / car_.eburn)
        low[0] = min(low[0], hand)
        if car_.laps >= run_to - 1:
            car_.laps_left = lambda: 99.0

    def done(eng, sim) -> bool:
        lines.setdefault(sim.player.laps, sim.t)
        return sim.player.laps >= run_to

    with contextlib.ExitStack() as stack:
        if not stops_laps:
            stack.enter_context(mock.patch.object(Engineer, "_stops_laps", lambda self, race, stop_laps: 0.0))
        run = drive(plan, minutes=(clock_s + 6 * p.pace) / 60.0, seed=seed,
                    fuel_ratio=start["fuel_ratio"] if ratio else None,
                    sim_kw={"grid": [(cls, 6)], "pace_spread": 0.0}, tune=tune,
                    see=lambda snap: replace(snap, time_left_s=max(0.0, clock_s - snap.elapsed_s)),
                    until=done)
    return dict(run, plan=plan, low=low[0], clock_s=clock_s, lines=dict(lines))


class ExtraLapsTests(unittest.TestCase):
    """Races are only ever timed, and run up to two laps longer than planned: every race plan has
    room for that (raceplan.EXTRA_LAPS). A race one or two laps longer than its plan is followed as
    given: no plan changed, no "Plan changed", every box call on its planned lap with a fill that
    is what the car then takes and reaches the real finish. (The same, over 30 seeds of each car
    and shape, was run as a study: see docs/RACE-PLAN-PLAN.md.)"""

    def assertFollowed(self, run):
        planned, said = run["plan"]["stop_laps"], run["said"]
        self.assertEqual(changes(run["rows"]), [])
        self.assertEqual([w for _, w in plan_calls(said) if not w.startswith("Race plan:")], [])
        self.assertEqual([s["lap"] for s in run["stops"]], planned)              # no stop more, none missed
        self.assertEqual([lap for lap, _ in box_calls(said)], planned)           # a box call on each, and no other
        for stop in run["stops"]:
            called = [w for lap, w in said if lap == stop["lap"] and w.startswith("Box this lap.")]
            self.assertTrue(called[-1].endswith(take_words(stop["take"], "Medium")), (called, stop["take"]))
            target = stop["take"]["energy_to_pct"]
            if target is not None:                   # what was called is what went in
                self.assertTrue(target - 1.5 <= stop["energy_out"] <= target + 0.5, (target, stop["energy_out"]))
        self.assertGreater(run["low"], 0.0)          # never dry: the last fill reached the real finish
        self.assertTrue(all(r["base"]["note"] is None for r in run["rows"] if r["base"]))     # never let go

    def test_a_race_two_laps_longer_than_planned_is_followed_as_given_in_each_kind_of_car(self):
        for car, shape, seed, planned in (("hypercar", "short_first", 3, 34), ("lmp2", "even", 5, 58),
                                          ("gt3", "long_first", 7, 40)):
            with self.subTest(car=car, shape=shape):
                run = long_race(car, shape, seed, planned, 2)
                self.assertEqual(run["laps"], planned + 2)
                self.assertFollowed(run)

    def test_a_race_one_lap_longer_or_as_planned_is_followed_as_given(self):
        for car, shape, seed, planned, more in (("gt3", "short_first", 2, 39, 1), ("hypercar", "even", 11, 33, 0)):
            with self.subTest(car=car, shape=shape, more=more):
                run = long_race(car, shape, seed, planned, more)
                self.assertEqual(run["laps"], planned + more)
                self.assertFollowed(run)

    def test_the_race_planned_at_34_laps_that_ran_to_36(self):
        # The fault this is for: short first planned at 34 laps had its stops at laps 9 and 22, and
        # in a race of 36 laps it was spread again ("Plan changed. Box lap ..."). The plan now has
        # its stops at laps 11 and 24, and the race of 36 laps goes as planned.
        self.assertEqual(long_race("hypercar", "short_first", 3, 34, 2)["plan"]["stop_laps"], [11, 24])
        old = long_race("hypercar", "short_first", 3, 34, 2, old=(9, 22))
        self.assertEqual(len(changes(old["rows"])), 1)
        self.assertTrue(any(w.startswith("Plan changed. Box lap") for _, w in plan_calls(old["said"])))


class ClockReadsLongTests(unittest.TestCase):
    """A race run to the clock reads long by the time of the stops still to come (its length is
    counted at racing pace): the plan is taken to fit the race shorter by that too
    (Engineer._stops_laps), so a plan with room for two laps more is not spread again early."""

    def test_the_stops_to_come_are_counted_in_laps_of_the_race(self):
        eng = Engineer(log_dir=None)
        eng._base_lap_s = 100.0
        race = {"assume": Assumptions(), "current_lap": 5, "lap_frac": 0.0, "laps_to_finish": 46.0,
                "fuel_per_lap": 3.0, "energy_per_lap": None, "capacity_l": 90.0}
        # Stop at lap 10: 32 s of pit lane, 8 s of hose, 20 laps of fuel (60 L at 2.2 L a second);
        # at lap 30: the same, and 19 laps to the finish (the race read a lap shorter, lap 49):
        # 133.2 s, 1.33 laps of 100 s, so 1 whole lap (it may take 1 lap off the race or 2).
        self.assertEqual(eng._stops_laps(race, [10, 30]), 1.0)
        eng._base_lap_s = 66.0                       # 2.02 laps of 66 s
        self.assertEqual(eng._stops_laps(race, [10, 30]), 2.0)
        # A fill is no more than a full tank (40 + 22.7 s: 0.95 of a 66 s lap, so none), and the
        # energy takes as long as it takes (40 + 40 s: 1.21 laps, so 1).
        self.assertEqual(eng._stops_laps(dict(race, capacity_l=50.0), [30]), 0.0)
        self.assertEqual(eng._stops_laps(dict(race, energy_per_lap=7.0), [30]), 1.0)
        eng._base_lap_s = 100.0
        # Nothing with no stop to come, no lap time or no race length.
        self.assertEqual(eng._stops_laps(race, []), 0.0)
        self.assertEqual(eng._stops_laps(dict(race, laps_to_finish=None), [30]), 0.0)
        eng._base_lap_s = None
        self.assertEqual(eng._stops_laps(race, [10, 30]), 0.0)

    def test_a_race_that_reads_long_by_its_stops_is_not_spread_again_on_lap_3(self):
        # A Hypercar, short first for 64 laps: five stops. The clock runs out on lap 66, two laps
        # more than planned (room the plan has). On lap 3 the race reads 69 laps, the time of five
        # stops still to come: taken a lap shorter and shorter again by those stops (3 laps of
        # time), it is 65 laps, which the plan fits. Followed as given to the flag. Counted only a
        # lap shorter (68 laps), it did not fit, and on lap 3 the plan was spread again with a
        # short stop added on lap 6 ("Plan changed. Box lap 6.").
        run = clock_race("hypercar", "short_first", 201, 64, 2, 66)
        planned = [3, 15, 28, 41, 54]
        self.assertEqual(run["plan"]["stop_laps"], planned)
        self.assertEqual(changes(run["rows"]), [])
        self.assertEqual([w for _, w in plan_calls(run["said"])], ["Race plan: short first. First stop lap 3."])
        self.assertLess(run["lines"][65], run["clock_s"])                # the clock runs out on lap 66
        self.assertGreaterEqual(run["lines"][66], run["clock_s"])
        self.assertEqual([s["lap"] for s in run["stops"]], planned)
        self.assertEqual([lap for lap, _ in box_calls(run["said"])], planned)
        self.assertGreater(run["low"], 0.0)
        bare = clock_race("hypercar", "short_first", 201, 64, 2, 4, stops_laps=False)
        self.assertEqual([(c["at_lap"], c["to"][:2]) for c in changes(bare["rows"])], [(3, [3, 6])])

    def test_a_fill_before_the_last_keeps_its_margin_in_a_race_that_reads_long(self):
        # An LMP2, short first for 46 laps: stops at laps 3 and 25, and a race to the clock that
        # runs to lap 48 (two more) and reads longer still until the stops are made. On lap 3 the
        # plan fits the race as it reads only with the margin cut, and the race a lap shorter less
        # the stops with the full margin. The fill at lap 3 is for the stint to lap 25, which the
        # race's length does not change, so it keeps the full margin: the car reaches lap 25 with
        # 0.6 lap in hand. (Tried the other way round, the margin was cut on that fill too, and the
        # car reached lap 25 with 0.12 lap in hand.)
        run = clock_race("lmp2", "short_first", 203, 46, 3, 26)
        self.assertEqual(run["plan"]["stop_laps"], [3, 25])
        self.assertEqual(changes(run["rows"]), [])
        self.assertEqual([s["lap"] for s in run["stops"]], [3, 25])
        self.assertGreater(run["low"], 0.5)


class RainTests(unittest.TestCase):
    """Heavy rain from minute 10 of a race planned dry. With no plan the engineer says "Box for wets"
    on lap 10; a race plan that is followed with nothing locked gives way to that call."""

    def test_the_box_call_for_wets_goes_through_as_it_does_with_no_plan(self):
        none, plan = race("rain"), race("rain with a plan")
        wets = [(lap, w) for lap, w in none["said"] if w.startswith("Box for wets.")]
        self.assertEqual(len(wets), 1)
        self.assertEqual(wets[0][0], 10)
        self.assertEqual([(lap, w) for lap, w in plan["said"] if w.startswith("Box for wets.")], wets)
        self.assertIn("All New Wets.", wets[0][1])
        # The stop is made on that lap, at the same moment as with no plan, two laps before the plan's.
        self.assertEqual([(s["lap"], s["t"], s["tyres"]) for s in plan["stops"]],
                         [(s["lap"], s["t"], s["tyres"]) for s in none["stops"]])
        self.assertEqual([s["lap"] for s in plan["stops"]], [10])

    def test_the_screen_shows_the_stop_for_wets_this_lap_while_the_call_is_on(self):
        rows = [r for r in race("rain with a plan")["rows"]
                if r["crossover"] and r["crossover"]["call"] == "box" and not r["in_pit"] and r["lap"] == 10]
        self.assertTrue(rows)
        for r in rows:
            g = r["guide"]
            self.assertEqual((g["phase"], g["stop_lap"], g["headline"]), ("box", 10, "BOX THIS LAP"))
            self.assertEqual((g["take"]["lap"], g["take"]["compound_change"]), (10, True))
            self.assertEqual(r["headline"], "BOX FOR WETS")
            self.assertEqual((r["orders"]["stop_lap"], r["orders"]["take"]), (10, g["take"]))
            self.assertEqual(r["base"]["stop_laps"], [12, 23])                    # the plan itself is not changed yet

    def test_after_the_stop_for_wets_the_plan_is_spread_again_and_says_so_once(self):
        run = race("rain with a plan")
        ch, = changes(run["rows"])
        self.assertEqual((ch["from"], ch["why"], ch["at_lap"]), ([12, 23], "Stopped for wets on lap 10.", 11))
        self.assertTrue(ch["to"] and ch["to"][0] > 12, ch)
        told = [(lap, w) for lap, w in plan_calls(run["said"]) if w.startswith("Plan changed")]
        self.assertEqual(told, [(11, f"Plan changed. Box lap {ch['to'][0]}.")])
        last = run["rows"][-1]
        self.assertEqual((last["base"]["status"], last["base"]["stop_laps"], last["guide"]["stop_lap"]),
                         ("following", ch["to"], ch["to"][0]))

    def test_a_plan_nobody_locked_is_never_called_a_locked_plan(self):
        run = race("rain with a plan")
        self.assertFalse([w for _, w in run["said"] if "ocked plan" in w])
        self.assertFalse([r for r in run["rows"] if r["crossover"] and r["crossover"].get("locked_stop_lap") is not None])

    def test_a_plan_the_driver_locked_still_comes_before_the_call_for_wets(self):
        run = race("rain with a lock")
        stop = run["stops"][0]["lap"]
        self.assertGreater(stop, 10)                         # the lock's own lap, not the crossover's
        news = [(lap, w) for lap, w in run["said"] if w.startswith("Wets quicker.")]
        self.assertEqual(news, [(10, f"Wets quicker. Locked plan stops lap {stop}.")])
        self.assertFalse([lap for lap, w in run["said"] if w.startswith("Box for wets.") and lap < stop])
        self.assertIn("suspended", statuses(run["rows"]))


class PitVisitTests(unittest.TestCase):
    def test_a_trip_down_the_pit_lane_with_nothing_taken_is_not_one_of_the_plans_stops(self):
        run = race("drive-through")
        self.assertEqual([s["lap"] for s in run["stops"]], [5, 9])
        after = [r for r in run["rows"] if r["lap"] in (6, 7, 8) and not r["in_pit"]]
        self.assertTrue(after)
        self.assertEqual({(tuple(r["base"]["stop_laps"]), r["guide"]["stop_lap"]) for r in after}, {((9, 22), 9)})
        self.assertEqual(changes(run["rows"]), [])
        self.assertEqual(run["rows"][-1]["base"]["stop_laps"], [22])               # lap 9's stop was the plan's

    def test_a_car_first_seen_in_its_box_has_not_made_one_of_the_plans_stops(self):
        # The app is started while the car stands in its box at the end of lap 4, taking energy: the
        # plan's stop of lap 5 is still to make when the car drives out.
        sim = Simulator(race_minutes=60, seed=3)
        sim.follow({"stop_lap": 4, "take": {"lap": 4, "add_l": 0.0, "energy_to_pct": 100, "new_tyres": False},
                    "fuel_target": None})
        for _ in range(2000):                                # (bounded: lap 4 ends after about 420 s)
            sim.step(0.5)
            if sim.player.in_pit:
                break
        self.assertTrue(sim.player.in_pit)
        sim.follow(None)
        eng = Engineer(log_dir=None)
        eng.set_baseline(dict(SHORT_FIRST, stop_laps=[5, 22]))
        seen = []
        for _ in range(400):
            sim.step(0.5)
            state = eng.update(sim.snapshot())
            seen.append((state["player"]["in_pit"], state["player"]["lap"], state["baseline"]["stop_laps"]))
            if not state["player"]["in_pit"] and len([s for s in seen if not s[0]]) > 20:
                break
        self.assertTrue(seen[0][0])                          # first seen in the pit lane
        out = [s for s in seen if not s[0]]
        self.assertGreater(len(out), 20)                     # ... and seen to drive out
        self.assertEqual({(lap, tuple(laps)) for _, lap, laps in out}, {(5, (5, 22))})

    def test_a_stop_made_before_its_lap_is_worked_out_as_a_stop_on_that_lap(self):
        # The driver boxes two laps early: what is shown in the pit lane is a stop on lap 7 (a full
        # load, to go as far as it can), not the fill worked out for lap 9; and it is the plan's first
        # stop made.
        run = race("early stop")
        self.assertEqual(run["stops"][0]["lap"], 7)
        in_box = [r for r in run["rows"] if r["in_pit"]]
        self.assertTrue(in_box)
        self.assertEqual({(r["guide"]["phase"], r["guide"]["take"]["lap"], r["guide"]["take"]["energy_to_pct"])
                          for r in in_box}, {("pit", 7, 100)})
        out = [r for r in run["rows"] if r["lap"] == 8 and not r["in_pit"]]
        self.assertTrue(out)
        self.assertEqual({tuple(r["base"]["stop_laps"]) for r in out}, {(22,)})
        self.assertFalse([w for _, w in run["said"] if "Missed" in w])

    def test_a_plan_taken_up_after_its_first_lap_has_gone_says_nothing_about_that_stop(self):
        # The plan is given on lap 10, the car having stopped on lap 9: lap 22 is followed. No "missed
        # the stop", no "Plan changed".
        run = race("given on lap 10")
        rows = [r for r in run["rows"] if r["base"]]
        self.assertTrue(rows)
        self.assertEqual(statuses(rows), ["following"])
        self.assertEqual({(tuple(r["base"]["stop_laps"]), r["guide"]["stop_lap"], r["guide"]["warning"]) for r in rows},
                         {((22,), 22, None)})
        self.assertEqual(changes(rows), [])
        self.assertEqual([w for _, w in plan_calls(run["said"])], ["Race plan: short first. First stop lap 22."])

    def test_a_new_plan_gives_its_own_orders_from_its_first_update(self):
        sim, eng = Simulator(race_minutes=60, seed=3), Engineer(log_dir=None)
        eng.set_baseline(SHORT_FIRST)
        orders = []
        for i in range(700):                                 # (bounded: into lap 4)
            sim.step(0.5)
            state = eng.update(sim.snapshot())
            sim.follow(eng.orders)
            if state["player"]["lap"] == 4 and not orders:
                self.assertEqual(eng.orders["stop_lap"], 9)
                eng.set_baseline(dict(SHORT_FIRST, stop_laps=[12, 23]))
                orders.append(None)
            elif orders:
                orders.append(eng.orders)
                if len(orders) > 10:
                    break
        self.assertGreater(len(orders), 10)
        self.assertEqual({o and o["stop_lap"] for o in orders[1:]}, {12})
        self.assertEqual({o and o["take"]["lap"] for o in orders[1:]}, {12})


class OfferTests(unittest.TestCase):
    def test_a_plan_less_than_ten_seconds_quicker_is_not_offered(self):
        # On laps 2 and 3 the engineer's "Run long" is 15 s quicker than the race plan, and is offered.
        rows = [r for r in race("to plan")["rows"] if r["guide"] and r["guide"]["alt"]]
        self.assertTrue(rows)
        self.assertEqual({r["guide"]["alt"]["gain_s"] for r in rows}, {15})
        # The race plan worked 7 s quicker than it is: "Run long" is 8 s quicker, and is not offered.
        # Worked 3 s quicker: 12 s, and it is.
        real = engineer_mod.fixed_plan
        for less, gains in ((7.0, set()), (3.0, {12})):
            def quicker(**kw):
                got = real(**kw)
                return got and dict(got, est_time_cost_s=got["est_time_cost_s"] - less)
            with mock.patch.object(engineer_mod, "fixed_plan", quicker):
                rows = drive(SHORT_FIRST, until_lap=4)["rows"]
            self.assertTrue(any(r["guide"] for r in rows))
            self.assertEqual({r["guide"]["alt"]["gain_s"] for r in rows if r["guide"] and r["guide"]["alt"]}, gains, less)


class LettingGoTests(unittest.TestCase):
    def test_a_plan_that_cannot_fit_is_dropped_once_with_its_words(self):
        run = race("no fuel")
        rows, said = run["rows"], run["said"]
        self.assertEqual(statuses(rows), ["waiting", "following", "done"])
        self.assertEqual([w for _, w in plan_calls(said)][1:], [OFF_WORDS])
        done = [r for r in rows if r["base"]["status"] == "done"]
        self.assertEqual({(r["base"]["note"], r["base"]["next_lap"]) for r in done}, {(OFF_NOTE, None)})
        self.assertTrue(all(r["guide"] is None for r in done))
        # It was held first: one bad reading is not a race that has changed.
        self.assertGreaterEqual(done[0]["t"], 330.0 + engineer_mod.BASELINE_DROP_S)

    def test_the_engineers_own_plans_take_over_from_a_dropped_plan(self):
        rows = race("no fuel")["rows"]
        after = [r for r in rows if r["base"]["status"] == "done" and r["t"] >= 360.0]
        self.assertTrue(after)
        self.assertTrue(all(r["plans"] and r["next_stop"]["source"] == "recommended" for r in after))
        self.assertTrue(all(r["asked"] for r in after))      # the plan picker is asked again

    def test_a_stop_this_lap_reached_on_less_than_the_reserve_keeps_the_plan_and_its_fill_is_said_again(self):
        # Long first, the car burning 10 % more from lap 10: on lap 13, the stop's own lap, the pits
        # are reached on less than the reserve and the stint to lap 26 is more than a full load. The
        # plan used to be let go there ("Race plan off."), its stop made all the same. It is spread
        # again with the stop on this lap kept, and the box call said again with the new fill.
        run = drive(LONG_FIRST, tune=thirstier(1.10, 10), until_lap=15)
        rows, said = run["rows"], run["said"]
        self.assertNotIn(OFF_WORDS, [w for _, w in said])
        self.assertEqual(statuses(rows), ["waiting", "following"])
        ch, = changes(rows)
        self.assertEqual((ch["at_lap"], ch["from"], ch["to"][0]), (13, [13, 26], 13))
        told = [(lap, w) for lap, w in plan_calls(said) if w.startswith("Plan changed")]
        self.assertEqual([lap for lap, _ in told], [13])
        self.assertTrue(told[0][1].startswith("Plan changed. Box lap 13. Energy to "), told)
        self.assertEqual([s["lap"] for s in run["stops"]], [13])
        stop = run["stops"][0]
        self.assertTrue(told[0][1].endswith(take_words(stop["take"], "Medium")), (told, stop["take"]))
        target = stop["take"]["energy_to_pct"]
        self.assertTrue(target - 1.5 <= stop["energy_out"] <= target + 0.5, (target, stop["energy_out"]))

    def test_a_plan_stop_on_lap_one_gets_its_box_call_on_lap_one(self):
        # The car starts on 16 % of energy and 12 L, and the plan stops at the end of lap 1. There is no
        # lap's burn figure yet on lap 1: the car's own figures stand in for one, and the stop is called
        # and made. (It was not called, and the car went by.)
        def light(sim):
            if sim.t == 0.0:
                sim.player.energy, sim.player.fuel = 16.0, 12.0

        # (The figures the plan was made on, as the planner gives them: the simulator's Hypercar.)
        plan = {"key": "raceplan", "name": "Short first", "shape": "short_first", "stop_laps": [1, 13, 25],
                "new_tyres": [False, False, False], "timed": True,
                "fig": {"lap_s": 105.9, "fuel_per_lap": 3.53, "energy_per_lap": 7.4, "capacity_l": 90.0}}
        run = drive(plan, tune=light, until_lap=3)
        called = box_calls(run["said"])
        self.assertTrue(called and called[0][0] == 1 and called[0][1].startswith("Box this lap. Energy to "), called)
        self.assertEqual([s["lap"] for s in run["stops"]], [1])
        self.assertIsNotNone(run["stops"][0]["take"])
        self.assertNotIn(OFF_WORDS, [w for _, w in run["said"]])

    def test_a_bad_reading_shorter_than_the_hold_changes_nothing(self):
        run = race("blip")
        self.assertEqual(statuses(run["rows"]), ["waiting", "following"])
        self.assertEqual(changes(run["rows"]), [])
        self.assertEqual(len(plan_calls(run["said"])), 1)    # the start call only
        self.assertEqual(run["rows"][-1]["base"]["stop_laps"], [9, 22])


class DriverInChargeTests(unittest.TestCase):
    def test_a_locked_plan_suspends_the_race_plan_and_unlocking_returns_to_it(self):
        run = race("lock")
        rows = run["rows"]
        self.assertEqual(statuses(rows), ["waiting", "following", "suspended", "following"])
        held = [r for r in rows if r["base"]["status"] == "suspended"]
        self.assertEqual({r["lap"] for r in held}, {4, 5, 6})
        self.assertTrue(all(r["guide"]["key"] != "raceplan" and r["base"]["stop_laps"] == [9, 22] for r in held))
        back = [r for r in rows if r["base"]["status"] == "following" and r["lap"] >= 6 and not r["in_pit"]]
        self.assertEqual({(r["guide"]["name"], r["guide"]["stop_lap"]) for r in back if r["lap"] <= 9},
                         {("Race plan: Short first", 9)})
        self.assertEqual([s["lap"] for s in run["stops"]], [9])
        self.assertEqual(changes(rows), [])
        self.assertEqual(len(plan_calls(run["said"])), 1)    # the start call: nothing new to say

    def test_unlocking_after_the_planned_lap_has_passed_spreads_the_plan_from_where_the_race_is(self):
        run = race("long lock")
        rows = run["rows"]
        self.assertEqual(statuses(rows), ["waiting", "following", "suspended", "following"])
        ch, = changes(rows)
        self.assertEqual((ch["from"], ch["at_lap"], ch["why"]),
                         ([9, 22], 12, "Lap 9 went by with another plan locked."))
        self.assertGreaterEqual(ch["to"][0], 12)
        self.assertEqual([s["lap"] for s in run["stops"]], [ch["to"][0]])
        told = plan_calls(run["said"])[1:]
        self.assertEqual(len(told), 1)
        self.assertTrue(told[0][1].startswith(f"Plan changed. Box lap {ch['to'][0]}."), told)


class RatioCarTests(unittest.TestCase):
    def test_the_box_call_and_the_ratio_check_give_the_same_ratio(self):
        run = race("ratio")
        boxing = [r for r in run["rows"] if r["guide"] and r["guide"]["phase"] == "box"]
        self.assertTrue(boxing)
        ratio = boxing[0]["guide"]["take"]["fuel_ratio"]
        self.assertIsNotNone(ratio)
        self.assertEqual({(r["guide"]["take"]["fuel_ratio"], r["ratio"]) for r in boxing}, {(ratio, ratio)})
        box = next(w for _, w in run["said"] if w.startswith("Box this lap."))
        self.assertIn(f"Fuel ratio {ratio_words(ratio)}.", box)
        low = [w for _, w in run["said"] if w.startswith("Fuel ratio too low")]
        self.assertEqual(low, [f"Fuel ratio too low. Set {ratio_words(ratio)}."])
        self.assertEqual([s["lap"] for s in run["stops"]], [9])


class DataRunTests(unittest.TestCase):
    def test_a_data_run_plan_in_practice_makes_its_one_stop(self):
        run = race("data run")
        rows = run["rows"]
        self.assertEqual(statuses(rows), ["waiting", "following"])
        self.assertEqual({(r["base"]["key"], r["base"]["name"]) for r in rows}, {("datarun", "Practice data run")})
        self.assertEqual([s["lap"] for s in run["stops"]], [6])
        self.assertEqual(run["stops"][0]["take"]["new_tyres"], False)
        self.assertEqual((rows[-1]["base"]["stop_laps"], rows[-1]["guide"]["phase"]), ([], "done"))
        self.assertEqual({r["guide"]["name"] for r in rows}, {"Practice data run"})

    def test_a_data_run_says_no_start_call(self):
        self.assertEqual(plan_calls(race("data run")["said"]), [])

    def test_the_practice_plans_and_the_plan_picker_are_quiet_while_a_data_run_is_on(self):
        rows = race("data run")["rows"]
        self.assertEqual({r["next_stop"]["source"] for r in rows}, {"locked"})   # never the "box for fuel" plan
        self.assertFalse(any(r["asked"] for r in rows))
        first = rows[0]                                       # waiting for a burn figure: on, with no stop yet
        self.assertEqual((first["base"]["status"], first["guide"]["stop_lap"], first["next_stop"]["lap"]),
                         ("waiting", None, None))

    def test_a_data_run_plan_is_ignored_in_a_race(self):
        rows = race("data run in a race")["rows"]
        self.assertEqual(statuses(rows), [None])
        self.assertTrue(all(r["guide"] is None for r in rows))
        self.assertTrue(any(r["next_stop"]["source"] == "recommended" for r in rows))

    def test_a_race_plan_is_ignored_in_practice(self):
        run = race("race plan in practice")
        self.assertEqual(statuses(run["rows"]), [None])
        self.assertTrue(all(r["guide"] is None for r in run["rows"]))
        self.assertEqual(plan_calls(run["said"]), [])


class SetBaselineTests(unittest.TestCase):
    def test_what_is_not_a_plan_is_refused_and_changes_nothing(self):
        eng = Engineer(log_dir=None)
        kept = eng.set_baseline(SHORT_FIRST)
        self.assertEqual((kept["key"], kept["stop_laps"], kept["new_tyres"]), ("raceplan", [9, 22], [False, True]))
        for bad in ({}, "plan", [9, 22], dict(SHORT_FIRST, key="best"), dict(SHORT_FIRST, stop_laps=[22, 9]),
                    dict(SHORT_FIRST, stop_laps=[9, 9]), dict(SHORT_FIRST, stop_laps=[9.5]),
                    dict(SHORT_FIRST, stop_laps=[True]), dict(SHORT_FIRST, stop_laps="9"),
                    dict(SHORT_FIRST, stop_laps=[0, 5]), dict(SHORT_FIRST, stop_laps=None)):
            self.assertIsNone(eng.set_baseline(bad), bad)
        sim = Simulator(race_minutes=60, seed=3)
        sim.step(0.5)
        self.assertEqual(eng.update(sim.snapshot())["baseline"]["stop_laps"], [9, 22])

    def test_the_plan_is_kept_as_a_copy_with_a_tyre_choice_for_every_stop(self):
        given = {"key": "raceplan", "shape": "no such shape", "stop_laps": [9, 22], "new_tyres": [True],
                 "start": {"energy_pct": 100, "note": "x"}, "fig": {"lap_s": 104.0, "bad": "x"}}
        eng = Engineer(log_dir=None)
        kept = eng.set_baseline(given)
        given["stop_laps"].append(30)
        self.assertEqual(kept, {"key": "raceplan", "name": "Even split", "shape": "even", "stop_laps": [9, 22],
                                "new_tyres": [True, None], "start": {"energy_pct": 100}, "fig": {"lap_s": 104.0},
                                "timed": False})
        sim = Simulator(race_minutes=60, seed=3)
        sim.step(0.5)
        self.assertEqual(eng.update(sim.snapshot())["baseline"]["stop_laps"], [9, 22])

    def test_the_plan_given_back_is_a_copy_too(self):
        # What set_baseline returns can be changed by whoever asked: the engineer's plan is its own.
        eng = Engineer(log_dir=None)
        kept = eng.set_baseline(dict(SHORT_FIRST, start={"energy_pct": 100}, fig={"lap_s": 104.0}))
        kept["stop_laps"].append(30)
        kept["new_tyres"][0] = True
        kept["start"]["energy_pct"] = 5
        kept["fig"]["lap_s"] = 1.0
        sim = Simulator(race_minutes=60, seed=3)
        sim.step(0.5)
        self.assertEqual(eng.update(sim.snapshot())["baseline"]["stop_laps"], [9, 22])
        mine = eng._baseline
        self.assertEqual((mine["stop_laps"], mine["new_tyres"], mine["start"], mine["fig"]),
                         ([9, 22], [False, True], {"energy_pct": 100}, {"lap_s": 104.0}))

    def test_a_plan_says_whether_its_race_is_run_to_the_clock(self):
        eng = Engineer(log_dir=None)
        self.assertIs(eng.set_baseline(dict(SHORT_FIRST, timed=True))["timed"], True)
        for not_true in (False, None, 1, "yes"):             # only True counts
            self.assertIs(eng.set_baseline(dict(SHORT_FIRST, timed=not_true))["timed"], False)

    def test_a_shape_that_is_not_text_is_refused_and_nothing_is_raised(self):
        eng = Engineer(log_dir=None)
        self.assertIsNotNone(eng.set_baseline(SHORT_FIRST))
        for shape in ([], ["even"], {}, {"even": 1}, {"even"}, 3, 2.5, ("even",), b"even"):
            self.assertIsNone(eng.set_baseline(dict(SHORT_FIRST, shape=shape)), shape)
        self.assertEqual(eng.set_baseline({k: v for k, v in SHORT_FIRST.items() if k != "shape"})["shape"], "even")
        sim = Simulator(race_minutes=60, seed=3)             # the plan before the refused ones... is the last kept
        sim.step(0.5)
        self.assertEqual(eng.update(sim.snapshot())["baseline"]["shape"], "even")


class StandBookGuardTests(unittest.TestCase):
    """What the stand book (pitbook.py) gives is checked where it is read: a figure that cannot be
    used raises there, inside the guard, and today's figures stay."""

    class View:
        def __init__(self, fuel=None, model=None):
            self.fuel, self.given = fuel, model

        def stint(self, cls, race_min):
            return {"fuel": self.fuel}

        def model(self, cls, today):
            return self.given

    def test_a_stint_length_under_half_a_lap_is_refused(self):
        good = {"laps": 12, "lo": 11.0, "hi": 13.5}
        self.assertEqual(Engineer._checked_stint(self.View(good), "Hypercar", 60.0),
                         {"laps": 12.0, "lo": 11.0, "hi": 13.5})
        self.assertEqual(Engineer._checked_stint(self.View(dict(good, lo=0.5)), "Hypercar", 60.0)["lo"], 0.5)
        for bad in (5e-324, 1e-310, 0.0, 0.49, -3.0):
            for key in ("laps", "lo", "hi"):
                with self.assertRaises(ValueError, msg=(key, bad)):
                    Engineer._checked_stint(self.View(dict(good, **{key: bad})), "Hypercar", 60.0)

    def test_a_stint_length_next_to_nothing_stays_inside_the_guard(self):
        eng = Engineer(log_dir=None)
        eng._view = self.View({"laps": 5e-324, "lo": 5e-324, "hi": 5e-324})
        with contextlib.redirect_stderr(io.StringIO()):      # (the guard prints the error's trace)
            got = eng._book_read(lambda view: eng._checked_stint(view, "Hypercar", 60.0))
        self.assertIsNone(got)
        self.assertIn("ValueError", eng._book_problem)

    def test_a_model_part_that_cannot_be_sent_to_the_screens_is_refused(self):
        from race_engineer.stopwatch import PitModel
        today = PitModel()
        good = replace(today, parts=(("tyres4", "learnt", 197, "online"), ("base", "learnt", None, None)))
        self.assertIs(Engineer._checked_model(self.View(model=good), "Hypercar", today), good)
        json.dumps(good.shown(), allow_nan=False)
        for part in (("tyres4", "learnt", {1, 2}, "online"), ("tyres4", "learnt", [197], "online"),
                     ("tyres4", "learnt", float("nan"), "online"), ("tyres4", "learnt", True, "online"),
                     ("tyres4", {"learnt"}, 197, "online"), ("tyres4", "learnt", 197, {"online"}),
                     ("tyres4", "learnt", 197, 3)):
            with self.assertRaises(TypeError, msg=part):
                Engineer._checked_model(self.View(model=replace(today, parts=(part,))), "Hypercar", today)
        eng = Engineer(log_dir=None)
        eng._view = self.View(model=replace(today, parts=(("tyres4", "learnt", {1, 2}, "online"),)))
        with contextlib.redirect_stderr(io.StringIO()):
            kept = eng._book_read(lambda view: eng._checked_model(view, "Hypercar", today), today)
        self.assertIs(kept, today)                           # today's model stays, and says so
        self.assertIn("TypeError", eng._book_problem)


class NoPlanTests(unittest.TestCase):
    def test_none_takes_the_plan_away(self):
        eng, sim = Engineer(log_dir=None), Simulator(race_minutes=60, seed=3)
        eng.set_baseline(SHORT_FIRST)
        sim.step(0.5)
        self.assertEqual(eng.update(sim.snapshot())["baseline"]["n"], 1)
        self.assertIsNone(eng.set_baseline(None))
        sim.step(0.5)
        state = eng.update(sim.snapshot())
        self.assertIsNone(state["baseline"])
        self.assertIsNone(state["guide"])

    def test_no_plan_means_no_baseline_in_the_state(self):
        eng, sim = Engineer(log_dir=None), Simulator(race_minutes=60, seed=3)
        sim.step(0.5)
        self.assertIsNone(eng.update(sim.snapshot())["baseline"])


def call_state(base=None, *, lap=5, frac=0.2, t=100.0, guide=None, in_pit=False, race_session=True):
    """As little of the engineer's state as PitCalls reads, with a race plan in it."""
    state = {"session": {"elapsed_s": t, "finished": False, "race": race_session},
             "player": {"id": 1, "lap": lap, "in_pit": in_pit}, "cars": [{"id": 1, "frac": frac}],
             "plans": [], "call": {}, "guide": guide, "tyres": None, "baseline": base}
    state["next_stop"] = next_stop(state)
    return state


def base_state(**kw) -> dict:
    return {"key": "raceplan", "name": "Long first", "shape": "long_first", "status": "following",
            "stop_laps": [29, 58], "next_lap": 29, "changed": None, "note": None, "n": 1, **kw}


def stop_guide(stop_lap: int, lap: int) -> dict:
    take = {"lap": stop_lap, "add_l": 0.0, "energy_to_pct": 85, "fuel_ratio": 0.84, "new_tyres": True}
    return {"key": "raceplan", "name": "Race plan: Long first", "phase": "box" if stop_lap <= lap else "run",
            "stop_lap": stop_lap, "laps_until": max(0, stop_lap - lap), "take": take, "then": [], "stop_count": 1,
            "tyre_risk": None, "warning": None, "save": None}


STOP_GUIDE_SAID = "{} Energy to 85 percent. Fuel ratio 0.84. All New Tyres."      # a countdown call for stop_guide


def changed(n: int, to: list, at_lap: int = 5) -> dict:
    return {"n": n, "at_lap": at_lap, "why": "Cannot reach lap 29 on the fuel you have.", "from": [29, 58], "to": to}


class PlanWordsTests(unittest.TestCase):
    def words(self, base, **kw) -> list:
        return list(baseline_calls(call_state(base, **kw)).values())

    def test_the_start_call_names_the_plan_and_its_first_stop(self):
        self.assertEqual(self.words(base_state()), ["Race plan: long first. First stop lap 29."])
        self.assertEqual(self.words(base_state(stop_laps=[], next_lap=None, name="No stop", shape="no_stop")),
                         ["Race plan: no stop."])

    def test_no_start_call_while_the_plan_waits_or_is_suspended_or_outside_a_race(self):
        self.assertEqual(self.words(base_state(status="waiting")), [])
        self.assertEqual(self.words(base_state(status="suspended")), [])
        self.assertEqual(self.words(base_state(), race_session=False), [])
        self.assertEqual(self.words(base_state(key="datarun", name="Practice data run"), race_session=False), [])
        self.assertEqual(self.words(None), [])

    def test_a_change_names_the_new_lap(self):
        self.assertEqual(self.words(base_state(stop_laps=[16, 40], next_lap=16, changed=changed(1, [16, 40]))),
                         ["Plan changed. Box lap 16."])
        self.assertEqual(self.words(base_state(stop_laps=[], next_lap=None, changed=changed(1, []))),
                         ["Plan changed. No more stops."])

    def test_a_change_for_this_lap_or_the_next_says_what_the_car_takes(self):
        base = base_state(stop_laps=[16, 40], next_lap=16, changed=changed(1, [16, 40], at_lap=15))
        full = "Plan changed. Box lap 16. Energy to 85 percent. Fuel ratio 0.84. All New Tyres."
        self.assertEqual(self.words(base, lap=15, guide=stop_guide(16, 15)), [full])
        self.assertEqual(self.words(base, lap=16, guide=stop_guide(16, 16)), [full])
        self.assertEqual(self.words(base, lap=14, guide=stop_guide(16, 14)), ["Plan changed. Box lap 16."])

    def test_a_plan_let_go_has_its_own_words_and_a_finished_race_has_none(self):
        self.assertEqual(self.words(base_state(status="done", next_lap=None, note=OFF_NOTE)), [OFF_WORDS])
        self.assertEqual(self.words(base_state(status="done", next_lap=None)), [])
        self.assertEqual(self.words(base_state(key="datarun", status="done", next_lap=None, note="x"),
                                    race_session=False), ["Data run plan off. Following the best plan."])


class PlanCallTests(unittest.TestCase):
    def run_calls(self, calls, base, t, **kw) -> list:
        """The same situation for five seconds of session time; everything said."""
        said = []
        for i in range(11):
            said += [str(w) for w in calls.update(call_state(base, t=t + i * 0.5, **kw))]
        return said

    def test_the_start_call_is_said_once_and_not_again_after_a_stop(self):
        calls = PitCalls()
        self.assertEqual(self.run_calls(calls, base_state(), 100.0, lap=2),
                         ["Race plan: long first. First stop lap 29."])
        self.assertEqual(self.run_calls(calls, base_state(), 200.0, lap=3), [])
        self.run_calls(calls, base_state(), 3000.0, lap=29, frac=0.99, in_pit=True)
        after = base_state(stop_laps=[58], next_lap=58)
        self.assertEqual(self.run_calls(calls, after, 3100.0, lap=30), [])

    def test_a_change_is_said_at_once_and_never_twice(self):
        calls = PitCalls()
        self.run_calls(calls, base_state(), 100.0, lap=2)
        moved = base_state(stop_laps=[16, 40], next_lap=16, changed=changed(1, [16, 40]))
        first = [str(w) for w in calls.update(call_state(moved, t=600.0, lap=5))]
        self.assertEqual(first, ["Plan changed. Box lap 16."])           # no settling wait: it was held already
        self.assertEqual(self.run_calls(calls, moved, 600.5, lap=5), [])
        self.assertEqual(self.run_calls(calls, moved, 700.0, lap=6), [])
        self.run_calls(calls, moved, 1700.0, lap=16, frac=0.99, in_pit=True)
        self.assertEqual(self.run_calls(calls, dict(moved, stop_laps=[40], next_lap=40), 1800.0, lap=17), [])

    def test_no_more_than_one_plan_changed_a_lap(self):
        calls = PitCalls()
        one = base_state(stop_laps=[16, 40], next_lap=16, changed=changed(1, [16, 40]))
        two = base_state(stop_laps=[17, 41], next_lap=17, changed=changed(2, [17, 41]))
        self.assertEqual(self.run_calls(calls, one, 600.0, lap=5), ["Plan changed. Box lap 16."])
        self.assertEqual(self.run_calls(calls, two, 610.0, lap=5), [])               # the same lap: held
        self.assertEqual(self.run_calls(calls, two, 700.0, lap=6), ["Plan changed. Box lap 17."])

    def test_a_change_back_to_what_was_said_is_not_said_again(self):
        calls = PitCalls()
        one = base_state(stop_laps=[16, 40], next_lap=16, changed=changed(1, [16, 40]))
        two = base_state(stop_laps=[17, 41], next_lap=17, changed=changed(2, [17, 41]))
        back = base_state(stop_laps=[16, 40], next_lap=16, changed=changed(3, [16, 40]))
        self.assertEqual(self.run_calls(calls, one, 600.0, lap=5), ["Plan changed. Box lap 16."])
        self.assertEqual(self.run_calls(calls, two, 610.0, lap=5), [])
        self.assertEqual(self.run_calls(calls, back, 620.0, lap=5), [])
        self.assertEqual(self.run_calls(calls, back, 700.0, lap=6), [])

    def test_a_change_for_this_lap_is_the_box_call_for_the_lap(self):
        calls = PitCalls()
        base = base_state(stop_laps=[16, 40], next_lap=16, changed=changed(1, [16, 40], at_lap=16))
        said = self.run_calls(calls, base, 1600.0, lap=16, frac=0.1, guide=stop_guide(16, 16))
        self.assertEqual(said, ["Plan changed. Box lap 16. Energy to 85 percent. Fuel ratio 0.84. All New Tyres."])

    def test_the_countdown_runs_to_the_new_lap_after_a_change(self):
        calls = PitCalls()
        self.assertIn(STOP_GUIDE_SAID.format("Box in 3 laps."),
                      self.run_calls(calls, base_state(stop_laps=[8, 30], next_lap=8), 500.0, lap=5, guide=stop_guide(8, 5)))
        moved = base_state(stop_laps=[12, 30], next_lap=12, changed=changed(1, [12, 30], at_lap=6))
        self.assertEqual(self.run_calls(calls, moved, 600.0, lap=6, guide=stop_guide(12, 6)),
                         ["Plan changed. Box lap 12."])
        self.assertEqual(self.run_calls(calls, moved, 900.0, lap=9, guide=stop_guide(12, 9)),
                         [STOP_GUIDE_SAID.format("Box in 3 laps.")])
        self.assertEqual(self.run_calls(calls, moved, 1100.0, lap=11, guide=stop_guide(12, 11)),
                         [STOP_GUIDE_SAID.format("Box next lap.")])

    def test_letting_go_is_said_once(self):
        calls = PitCalls()
        gone = base_state(status="done", next_lap=None, note=OFF_NOTE)
        self.assertEqual([str(w) for w in calls.update(call_state(gone, t=600.0, lap=5))], [OFF_WORDS])
        self.assertEqual(self.run_calls(calls, gone, 600.5, lap=5), [])
        self.assertEqual(self.run_calls(calls, gone, 900.0, lap=8), [])

    def test_the_box_call_is_said_again_when_what_the_car_takes_changes_after_it(self):
        calls = PitCalls()
        base = base_state(stop_laps=[16, 40], next_lap=16)
        self.run_calls(calls, base, 100.0, lap=2)            # (the start call)
        first = "Box this lap. Energy to 85 percent. Fuel ratio 0.84. All New Tyres."
        self.assertEqual(self.run_calls(calls, base, 1600.0, lap=16, frac=0.1, guide=stop_guide(16, 16)), [first])
        self.assertEqual(self.run_calls(calls, base, 1606.0, lap=16, frac=0.2, guide=stop_guide(16, 16)), [])
        less = stop_guide(16, 16)
        less["take"] = dict(less["take"], energy_to_pct=70, fuel_ratio=0.8)
        # A moment of it is not enough (it settles like any box call) ...
        self.assertEqual([str(w) for w in calls.update(call_state(base, t=1612.0, lap=16, frac=0.3, guide=less))], [])
        self.assertEqual(self.run_calls(calls, base, 1612.5, lap=16, frac=0.3, guide=stop_guide(16, 16)), [])
        # ... and once it has stood, it is said once: the fill the driver heard last is the fill taken.
        again = "Box this lap. Energy to 70 percent. Fuel ratio 0.80. All New Tyres."
        self.assertEqual(self.run_calls(calls, base, 1620.0, lap=16, frac=0.4, guide=less), [again])
        self.assertEqual(self.run_calls(calls, base, 1626.0, lap=16, frac=0.5, guide=less), [])
        # Back to what was said first: that is news again, once.
        self.assertEqual(self.run_calls(calls, base, 1632.0, lap=16, frac=0.6, guide=stop_guide(16, 16)), [first])
        self.assertEqual(self.run_calls(calls, base, 1638.0, lap=16, frac=0.7, guide=stop_guide(16, 16)), [])

    def test_a_change_for_this_lap_that_said_the_fill_is_followed_by_the_box_call_when_the_fill_changes(self):
        calls = PitCalls()
        base = base_state(stop_laps=[16, 40], next_lap=16, changed=changed(1, [16, 40], at_lap=16))
        self.assertEqual(self.run_calls(calls, base, 1600.0, lap=16, frac=0.1, guide=stop_guide(16, 16)),
                         ["Plan changed. Box lap 16. Energy to 85 percent. Fuel ratio 0.84. All New Tyres."])
        less = stop_guide(16, 16)
        less["take"] = dict(less["take"], energy_to_pct=70)
        self.assertEqual(self.run_calls(calls, base, 1610.0, lap=16, frac=0.3, guide=less),
                         ["Box this lap. Energy to 70 percent. Fuel ratio 0.84. All New Tyres."])

    def test_a_locked_plans_box_call_is_not_said_again_for_a_fill_that_moves(self):
        # Only the race plan's stop: a plan the driver locked keeps its one box call, as before.
        calls = PitCalls()
        locked = dict(stop_guide(16, 16), key="long", name="Run long")
        self.assertEqual(len(self.run_calls(calls, None, 1600.0, lap=16, frac=0.1, guide=locked)), 1)
        less = dict(locked, take=dict(locked["take"], energy_to_pct=70))
        self.assertEqual(self.run_calls(calls, None, 1610.0, lap=16, frac=0.3, guide=less), [])

    def test_a_recheck_with_the_race_plan_followed_does_not_call_it_a_locked_plan(self):
        state = call_state(base_state(), guide=stop_guide(29, 5))
        state["incident"] = {"n": 1, "kind": "spin", "open": False}
        self.assertEqual(recheck_words(state, 1), "Plans re-checked after the spin. Race plan still followed.")
        state["guide"] = dict(state["guide"], key="datarun")
        self.assertEqual(recheck_words(state, 1), "Plans re-checked after the spin. Data run plan still followed.")
        state["guide"] = dict(state["guide"], key="long")    # a plan the driver locked: as before
        self.assertEqual(recheck_words(state, 1), "Plans re-checked after the spin. Locked plan still recommended.")


class _EndLoop(BaseException):
    """Ends App.run_forever in a test (it only catches Exception)."""


class AppTests(unittest.TestCase):
    """server.App keeps the saved race plan and hands it to each new Engineer of a race at the
    plan's game and track. No port is opened: the app's loop is run on this thread."""

    def run_app(self, saved, steps):
        """An App over a simulated race with `saved` as logs\\race-plan.json, run until a step ends
        it. `steps`: {poll number: do(app, source)}, each run on the loop's thread before that poll.
        Returns the race-plan file's text before and after."""
        sim = Simulator(race_minutes=60, seed=3)
        failed = []

        class Source:
            n = 0
            session_id = 1
            extra: dict = {}

            def poll(self):
                self.n += 1
                if self.n in steps:
                    try:
                        steps[self.n](app, self)
                    except Exception as exc:                  # the loop would catch it and never end
                        failed.append(exc)
                        raise _EndLoop from exc
                if self.n > max(steps) + 5:
                    raise _EndLoop                            # never a loop without an end
                sim.step(2.0)
                snap = sim.snapshot()
                return replace(snap, extra={**snap.extra, **self.extra})

            def track_outline(self):
                return sim.track_outline()

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            path = Path(tmp) / raceplan.FILE_NAME
            if saved is not None:
                self.assertIsNotNone(raceplan.save(tmp, saved))
            before = path.read_text(encoding="utf-8") if path.exists() else None
            app = App(Source, log_dir=tmp, use_claude=False, hz=1000.0)
            try:
                with self.assertRaises(_EndLoop):
                    app.run_forever()
            finally:
                app.close()                                   # the radio log's file, in the temporary folder
            if failed:
                raise failed[0]
            return before, path.read_text(encoding="utf-8") if path.exists() else None

    @staticmethod
    def saved_plan(**kw) -> dict:
        track = Simulator(race_minutes=60, seed=3).snapshot().track_name
        return {"game": "sim", "track": track, "car": "Hypercar", "cls": "Hypercar", "race": {"minutes": 60},
                "shape": "short_first", "stop_laps": [9, 22], "new_tyres": [False, True],
                "fig": {"lap_s": 104.0, "fuel_per_lap": 3.6, "capacity_l": 90.0}, **kw}

    @staticmethod
    def baseline(app):
        return json.loads(app.state_json).get("baseline")

    @staticmethod
    def end(app, source):
        raise _EndLoop

    def test_the_saved_plan_goes_to_the_engineer_of_a_race_at_its_game_and_track(self):
        seen = {}

        def look(app, source):
            seen["base"], seen["kept"] = self.baseline(app), app.engineer._baseline
            raise _EndLoop

        before, after = self.run_app(self.saved_plan(), {4: look})
        self.assertEqual({k: seen["base"][k] for k in ("key", "name", "shape", "status", "stop_laps", "next_lap")},
                         {"key": "raceplan", "name": "Short first", "shape": "short_first", "status": "waiting",
                          "stop_laps": [9, 22], "next_lap": 9})
        self.assertEqual(seen["kept"]["new_tyres"], [False, True])
        self.assertEqual(seen["kept"]["fig"], {"lap_s": 104.0, "fuel_per_lap": 3.6, "capacity_l": 90.0})
        self.assertEqual(before, after)                       # nothing is written by this part

    def test_a_new_engineer_for_a_new_session_gets_the_plan_again(self):
        seen = {}

        def new_session(app, source):
            seen["first"], seen["engineer"] = self.baseline(app), app.engineer
            source.session_id = 2                              # the game loaded another session

        def look(app, source):
            seen["second"], seen["new"] = self.baseline(app), app.engineer is not seen["engineer"]
            raise _EndLoop

        self.run_app(self.saved_plan(), {4: new_session, 7: look})
        self.assertTrue(seen["new"])
        self.assertEqual((seen["first"]["stop_laps"], seen["second"]["stop_laps"]), ([9, 22], [9, 22]))
        self.assertEqual(seen["second"]["n"], 1)               # the new Engineer's first plan

    def test_set_race_plan_gives_and_takes_the_plan_from_another_thread(self):
        seen = {}

        def from_a_thread(app, plan):
            t = threading.Thread(target=app.set_race_plan, args=(plan,))
            t.start()
            t.join()

        def give(app, source):
            seen["none"] = self.baseline(app)
            from_a_thread(app, self.saved_plan(stop_laps=[10, 23]))

        def clear(app, source):
            seen["given"] = self.baseline(app)
            from_a_thread(app, None)

        def look(app, source):
            seen["cleared"] = self.baseline(app)
            seen["not a plan"] = app.set_race_plan({"shape": "no such shape"})
            raise _EndLoop

        before, after = self.run_app(None, {4: give, 7: clear, 10: look})
        self.assertIsNone(seen["none"])
        self.assertEqual((seen["given"]["key"], seen["given"]["stop_laps"]), ("raceplan", [10, 23]))
        self.assertIsNone(seen["cleared"])
        self.assertIsNone(seen["not a plan"])
        self.assertEqual((before, after), (None, None))        # no file written here

    def test_a_plan_for_another_track_or_game_or_a_practice_session_is_not_given(self):
        seen = {}

        def other_track(app, source):
            seen["match"] = self.baseline(app)
            app.set_race_plan(self.saved_plan(track="Another Circuit"))

        def other_game(app, source):
            seen["other track"] = self.baseline(app)
            app.set_race_plan(self.saved_plan(game="lmu"))

        def practice(app, source):
            seen["other game"] = self.baseline(app)
            source.extra = {"session": 1}
            app.set_race_plan(self.saved_plan())

        def look(app, source):
            seen["practice"] = self.baseline(app)
            raise _EndLoop

        self.run_app(self.saved_plan(), {4: other_track, 7: other_game, 10: practice, 13: look})
        self.assertEqual(seen["match"]["stop_laps"], [9, 22])
        self.assertIsNone(seen["other track"])
        self.assertIsNone(seen["other game"])
        self.assertIsNone(seen["practice"])

    def test_a_plan_another_part_gave_the_engineer_is_not_taken_away(self):
        # The practice data run's plan is given to the Engineer directly: no saved race plan clears it.
        seen = {}

        def give(app, source):
            source.extra = {"session": 1}
            app.engineer.set_baseline(DATA_RUN)

        def clear(app, source):                              # each of these is looked at again by the loop
            seen["given"] = self.baseline(app)
            self.assertIsNone(app.set_race_plan(None))

        def other_track(app, source):
            seen["after a clear"] = self.baseline(app)
            self.assertIsNotNone(app.set_race_plan(self.saved_plan(track="Another Circuit")))

        def this_track(app, source):                         # a race plan for here: not for a practice session
            seen["after another track's"] = self.baseline(app)
            self.assertIsNotNone(app.set_race_plan(self.saved_plan()))

        def look(app, source):
            seen["after this track's"] = self.baseline(app)
            raise _EndLoop

        self.run_app(None, {3: give, 6: clear, 9: other_track, 12: this_track, 15: look})
        for when in ("given", "after a clear", "after another track's", "after this track's"):
            self.assertIsNotNone(seen[when], when)
            self.assertEqual((seen[when]["key"], seen[when]["stop_laps"], seen[when]["n"]), ("datarun", [6], 1), when)

    def test_a_plan_saved_for_a_race_in_minutes_is_handed_over_as_a_race_run_to_the_clock(self):
        seen = {}

        def look(app, source):
            seen[len(seen)] = app.engineer._baseline["timed"]
            if len(seen) == 1:
                app.set_race_plan(self.saved_plan(race={"laps": 34}))
            else:
                raise _EndLoop

        self.run_app(self.saved_plan(), {4: look, 7: look})    # ("race": {"minutes": 60}, then 34 laps)
        self.assertEqual(seen, {0: True, 1: False})

    def test_the_plans_key_says_the_race_plan_is_followed_not_that_a_plan_is_locked(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            app = App(lambda: Simulator(race_minutes=60, seed=3), log_dir=tmp, use_claude=False,
                      strategist=Strategist(enabled=False), voice=False)
            try:
                said = []
                app.speaker.say = lambda text, urgent=True, even_if_off=False, **kw: said.append(str(text)) or True
                app.engineer.set_baseline(SHORT_FIRST)
                state = None
                for _ in range(600):                         # (bounded: the plan is followed from lap 2)
                    app.source.step(0.5)
                    state = app.engineer.update(app.source.snapshot())
                    if state["guide"] and state["plans"]:
                        break
                self.assertEqual(state["guide"]["key"], "raceplan")
                done, words = app.key_action("plans")
                self.assertTrue(done)
                self.assertTrue(words.startswith("Race plan followed. Plan A, "), words)
                self.assertNotIn("locked", words)
                self.assertEqual(said[-1], words)
                # The practice data run's plan, followed the same way.
                app.engineer._last_state = dict(state, guide=dict(state["guide"], key="datarun"))
                self.assertTrue(app.key_action("plans")[1].startswith("Data run. Plan A, "))
                # A plan the driver locked is still said to be locked.
                self.assertTrue(app.engineer.select_plan("A"))
                app.source.step(0.5)
                state = app.engineer.update(app.source.snapshot())
                self.assertNotEqual(state["guide"]["key"], "raceplan")
                self.assertTrue(app.key_action("plans")[1].startswith("Plan A is locked. "))
            finally:
                app.close()


if __name__ == "__main__":
    unittest.main()
