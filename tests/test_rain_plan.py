"""Bernie in changing weather with a saved race plan (Race Day Brief plan, section 6: phases 7, 8, 9).

- The calls (pitcalls.PitCalls): "Wets at the next stop." taken back once when the lap times turn
  back ("No wets after all. Box lap 17. Keep These Tyres."), and said again if wets come back; "You're
  still on Mediums." when a stop called for wets left the car on its slicks; the late reminder and
  the pit menu line name the compound ("Box, box. All New Mediums.", "Set Mediums in the pit menu."),
  never "Slicks", and so do the crossover's calls back to the dry kind ("Mediums at the next stop.",
  "No Mediums after all."); a plan made dry on a wet start says so once.
- The sums (engineer._crossover, crossover.py): weighed against the race plan's own stops while it
  is followed; wets at a stop this lap or next when class rivals are already on them in the rain; a
  plan as saved drops a stop it no longer needs once the weather has changed.
- The re-work after a change of tyre kind (engineer._base_spread): the new kind's own wear, burn and
  lap time until the new set has its own, never the plan's dry wear.
- Tyres that will not last (engineer._tyres_last_lap, _base_tyre_stop): when the set on the car will
  not reach the plan's next tyre stop or the flag inside the wear limit at its measured wear (wets
  kept on a drying track), the plan is changed so it does, and the crossover weighs boxing for the
  dry compound now against that stop; while that box call is on its way the plan is not first
  changed to new tyres of the kind on the car (_xo_tyres_coming).

The simulated races are driven as tests/test_baseline.py drives them (the simulated driver doing as
the engineer says). The simulator's weather times are race minutes ("rain-at:5:0.6" is rain from
minute 5, building to 0.6). Nothing here plays a sound or writes a file.
"""
from __future__ import annotations

import sys
import unittest
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from race_engineer.engineer import Engineer
from race_engineer.pitcalls import PitCalls, WET_START_WORDS, baseline_calls, kind_noun, kind_word, next_stop
from race_engineer.weather import Weather
import test_baseline
from test_baseline import SHORT_FIRST, drive

# -- the calls, on states made by hand -------------------------------------------------------------

GT3 = {"player": {"name": "Medium", "cat": "dry"}, "available": ["Medium", "Wet"]}
ON_WETS = {"player": {"name": "Wet", "cat": "wet"}, "available": ["Medium", "Wet"]}
NEXT = {"status": "next_stop", "call": None, "to": "wet", "to_word": "wets", "episode": 1, "gain_s_per_lap": 2.0,
        "evidence": "rivals", "thin": False, "menu_warning": None}
WATCH = dict(NEXT, status="watch")


def call_state(*, lap=7, frac=0.2, t=100.0, in_pit=False, stop_lap=12, xo=None, take=None, compounds=GT3,
               baseline=None, race=True):
    """One update's state as PitCalls reads it: plan A stops on `stop_lap` with `take`."""
    stop = {"lap": stop_lap, "in_laps": 3.0, "add_l": 20.0, "energy_to_pct": 90, "new_tyres": False,
            "est_stop_s": 40, **(take or {})}
    plans = [{"id": "A", "key": "long", "name": "Run long", "stop_count": 1, "tyre_risk": False,
              "stops": [dict(stop)] if stop_lap else []}]
    state = {"session": {"elapsed_s": t, "finished": False, "race": race},
             "player": {"id": 1, "lap": lap, "in_pit": in_pit},
             "cars": [{"id": 1, "frac": frac}], "plans": plans, "call": {"recommended": "A"}, "guide": None,
             "tyres": None, "crossover": xo, "weather": None, "compounds": compounds, "baseline": baseline}
    state["next_stop"] = next_stop(state)
    return state


def run_calls(calls, t0=100.0, seconds=6.0, countdown=False, **kw):
    """The calls said over a few seconds of the same state (it settles first); the "Box in N laps."
    countdown left out unless `countdown`."""
    said, t = [], t0
    while t <= t0 + seconds:
        said += [str(c) for c in calls.update(call_state(t=t, **kw))]
        t += 0.5
    return said if countdown else [w for w in said if not w.startswith("Box in ")]


WETS_AT_STOP = {"new_tyres": True, "compound": "wet", "compound_name": "Wet", "compound_change": True}


class TakeBackTests(unittest.TestCase):
    """"Wets at the next stop." said, then the lap times turn back before the stop: taken back once."""

    def test_the_call_is_taken_back_once_with_the_stop_as_it_now_stands(self):
        calls = PitCalls()
        self.assertEqual(run_calls(calls, xo=NEXT, take=WETS_AT_STOP), ["Wets at the next stop."])
        said = run_calls(calls, t0=120.0, xo=WATCH)
        self.assertEqual(said, ["No wets after all. Box lap 12. Keep These Tyres."])
        self.assertEqual(run_calls(calls, t0=140.0, xo=WATCH), [])                       # once
        self.assertEqual(run_calls(calls, t0=160.0, xo=None), [])

    def test_a_flicker_takes_nothing_back(self):
        calls = PitCalls()
        run_calls(calls, xo=NEXT)
        self.assertEqual(calls.update(call_state(t=120.0, xo=WATCH)), [])
        self.assertEqual(calls.update(call_state(t=121.0, xo=NEXT)), [])
        self.assertEqual(run_calls(calls, t0=122.0, xo=NEXT), [])

    def test_the_pit_menu_line_is_taken_back_too(self):
        calls = PitCalls()
        menu = dict(NEXT, menu_warning="Pit menu: set New Wet")
        self.assertEqual(run_calls(calls, xo=menu), ["Wets at the next stop.", "Set wets in the pit menu."])
        self.assertEqual(run_calls(calls, t0=120.0, xo=WATCH),
                         ["No wets after all. Box lap 12. Keep These Tyres. Set Mediums in the pit menu."])

    def test_wets_due_again_are_said_again(self):
        calls = PitCalls()
        run_calls(calls, xo=NEXT)
        run_calls(calls, t0=120.0, xo=WATCH)
        # The same shower (the same episode): said again, not put back without a word.
        self.assertEqual(run_calls(calls, t0=140.0, xo=NEXT), ["Wets at the next stop."])
        self.assertEqual(run_calls(calls, t0=160.0, xo=NEXT), [])
        self.assertEqual(run_calls(calls, t0=180.0, xo=WATCH), ["No wets after all. Box lap 12. Keep These Tyres."])

    def test_nothing_is_taken_back_after_the_stop(self):
        calls = PitCalls()
        run_calls(calls, xo=NEXT)
        run_calls(calls, t0=120.0, lap=12, frac=0.99, in_pit=True, xo=NEXT, stop_lap=None)
        self.assertEqual(run_calls(calls, t0=140.0, lap=13, xo=WATCH, stop_lap=25), [])

    def test_nothing_is_taken_back_once_the_tyres_have_changed(self):
        calls = PitCalls()
        run_calls(calls, xo=NEXT)
        self.assertEqual(run_calls(calls, t0=120.0, xo=dict(WATCH, episode=2, to="dry", to_word="slicks"),
                                   compounds=ON_WETS), [])

    def test_with_no_stop_left_the_words_say_only_that(self):
        calls = PitCalls()
        run_calls(calls, xo=NEXT)
        self.assertEqual(run_calls(calls, t0=120.0, xo=WATCH, stop_lap=None), ["No wets after all."])


class StillOnTests(unittest.TestCase):
    """A stop whose call was All New Wets, and the car left the pits on its Mediums."""

    def stop(self, calls, *, after, box_take=WETS_AT_STOP, lap=12):
        """The box call for lap 12, the stop, and the first seconds back on the track."""
        out = run_calls(calls, lap=lap, frac=0.2, stop_lap=lap, take=box_take)
        out += run_calls(calls, t0=200.0, seconds=20.0, lap=lap + 1, in_pit=True, stop_lap=None)
        out += run_calls(calls, t0=230.0, seconds=8.0, lap=lap + 1, frac=0.05, stop_lap=26, compounds=after)
        return out

    def test_said_once_at_the_pit_exit(self):
        calls = PitCalls()
        said = self.stop(calls, after=GT3)
        self.assertTrue(said[0].startswith("Box this lap.") and said[0].endswith("All New Wets."), said)
        self.assertEqual(said[-1], "You're still on Mediums.")
        self.assertEqual(run_calls(calls, t0=250.0, lap=13, frac=0.2, stop_lap=26), [])

    def test_not_when_the_wets_went_on(self):
        self.assertNotIn("You're still on Mediums.", self.stop(PitCalls(), after=ON_WETS))

    def test_not_after_a_stop_that_kept_the_kind(self):
        said = self.stop(PitCalls(), after=GT3, box_take={"new_tyres": True})
        self.assertFalse([w for w in said if w.startswith("You're still on")], said)

    def test_not_after_wets_were_taken_back_on_the_stop_lap(self):
        # "Wets at the next stop.", the box call for lap 12 with All New Wets, then the lap times
        # turn back on that lap: "No wets after all. Box lap 12. Keep These Tyres." The car stops
        # and keeps its Mediums, as now called: nothing more.
        calls = PitCalls()
        self.assertEqual(run_calls(calls, lap=7, xo=NEXT, take=WETS_AT_STOP), ["Wets at the next stop."])
        said = run_calls(calls, t0=150.0, lap=12, frac=0.2, stop_lap=12, xo=NEXT, take=WETS_AT_STOP)
        self.assertTrue(said and said[0].endswith("All New Wets."), said)
        said = run_calls(calls, t0=170.0, lap=12, frac=0.4, stop_lap=12, xo=WATCH, take={"new_tyres": False})
        self.assertIn("No wets after all. Box lap 12. Keep These Tyres.", said)
        said = run_calls(calls, t0=200.0, seconds=20.0, lap=13, in_pit=True, stop_lap=None, xo=WATCH)
        said += run_calls(calls, t0=230.0, seconds=8.0, lap=13, frac=0.05, stop_lap=26, xo=WATCH)
        self.assertFalse([w for w in said if w.startswith("You're still on")], said)


class CompoundNameTests(unittest.TestCase):
    """The tyres by the compound's own name: never "Slicks", never a compound the car does not have."""

    def test_the_kind_by_its_compound(self):
        self.assertEqual(kind_noun({"compounds": GT3}, "dry"), "Mediums")
        self.assertEqual(kind_noun({"compounds": GT3}, "wet"), "Wets")
        self.assertEqual(kind_noun({"compounds": {"available": ["Hard", "Wet"]}}, "dry"), "Hards")
        self.assertEqual(kind_noun({"compounds": ON_WETS}, "dry"), "Mediums")
        self.assertEqual(kind_noun({}, "dry"), "Mediums")                 # as the plans fit it with no list
        take = {"compound_change": True, "compound": "dry", "compound_name": "Soft"}
        self.assertEqual(kind_noun({"compounds": GT3}, "dry", take), "Softs")
        # The car's own compound first when it is that kind: on Mediums, with Softs in the list.
        hyper = {"player": {"name": "Medium", "cat": "dry"}, "available": ["Soft", "Medium", "Hard", "Wet"]}
        self.assertEqual(kind_noun({"compounds": hyper}, "dry"), "Mediums")
        self.assertEqual(kind_noun({"compounds": dict(hyper, player={"name": "Wet", "cat": "wet"})}, "dry"), "Softs")

    def test_the_late_reminder_after_a_change_back_to_slicks(self):
        calls = PitCalls()
        to_mediums = {"new_tyres": True, "compound": "dry", "compound_name": "Medium", "compound_change": True}
        said = run_calls(calls, lap=10, frac=0.2, stop_lap=10, take=to_mediums, compounds=ON_WETS)
        self.assertTrue(said[0].endswith("All New Mediums."), said)
        self.assertEqual(run_calls(calls, t0=120.0, lap=10, frac=0.8, stop_lap=10, take=to_mediums, compounds=ON_WETS),
                         ["Box, box. All New Mediums."])

    def test_the_pit_menu_line_for_slicks(self):
        # The call names the car's dry compound too: "Mediums at the next stop.", never "Slicks".
        calls = PitCalls()
        xo = dict(NEXT, to="dry", to_word="Mediums", menu_warning="Pit menu: set New Medium")
        self.assertEqual(run_calls(calls, xo=xo, compounds=ON_WETS),
                         ["Mediums at the next stop.", "Set Mediums in the pit menu."])

    def test_the_dry_kind_taken_back_by_its_compound(self):
        calls = PitCalls()
        xo = dict(NEXT, to="dry", to_word="Mediums")
        self.assertEqual(run_calls(calls, xo=xo, compounds=ON_WETS), ["Mediums at the next stop."])
        self.assertEqual(run_calls(calls, t0=120.0, xo=dict(xo, status="watch"), compounds=ON_WETS),
                         ["No Mediums after all. Box lap 12. Keep These Tyres."])

    def test_slicks_only_when_the_dry_compound_is_not_known(self):
        calls = PitCalls()
        xo = dict(NEXT, to="dry", to_word="slicks")
        self.assertEqual(run_calls(calls, xo=xo, compounds={"player": {"name": None, "cat": "wet"}}),
                         ["Slicks at the next stop."])
        self.assertEqual(kind_word({"compounds": ON_WETS}, "dry"), "Mediums")
        self.assertEqual(kind_word({"compounds": {"available": ["Hard", "Wet"]}}, "dry"), "Hards")
        self.assertEqual(kind_word({}, "dry"), "slicks")
        self.assertEqual(kind_word({"compounds": ON_WETS}, "wet"), "wets")


class WetStartWordsTests(unittest.TestCase):
    def base(self, **kw):
        return {"key": "raceplan", "name": "ELMS Super 60 Spa", "shape": "long_first", "status": "waiting",
                "stop_laps": [17], "next_lap": 17, "changed": None, "note": None, "n": 1, "kind": "dry",
                "wet_start": True, **kw}

    def test_a_dry_plan_on_a_wet_start_says_so(self):
        state = call_state(lap=1, baseline=self.base())
        self.assertEqual(baseline_calls(state), {("plan_wet", 1): WET_START_WORDS})
        self.assertEqual(WET_START_WORDS, "Race plan was made dry. Stops will be re-worked as it goes.")
        followed = baseline_calls(call_state(lap=2, baseline=self.base(status="following")))
        self.assertEqual(followed, {("plan_start", 1): "Race plan: ELMS Super 60 Spa. First stop lap 17.",
                                    ("plan_wet", 1): WET_START_WORDS})

    def test_not_without_a_wet_start_nor_outside_a_race(self):
        self.assertEqual(baseline_calls(call_state(lap=1, baseline=self.base(wet_start=False))), {})
        self.assertEqual(baseline_calls(call_state(lap=1, baseline=self.base(), race=False)), {})
        self.assertEqual(baseline_calls(call_state(lap=1, baseline=self.base(key="datarun"))), {})

    def test_said_once(self):
        calls = PitCalls()
        said = run_calls(calls, lap=1, baseline=self.base(), stop_lap=17)
        self.assertEqual(said, [WET_START_WORDS])
        self.assertEqual(run_calls(calls, t0=120.0, lap=1, baseline=self.base(), stop_lap=17), [])


# -- the engineer --------------------------------------------------------------------------------

def weather_at(wetness: float):
    return SimpleNamespace(now=Weather(rain=0.0, wetness=wetness))


class WetStartEngineerTests(unittest.TestCase):
    def start(self, *, weather, kind="dry", lap=1):
        eng = Engineer(log_dir=None)
        eng.weather = SimpleNamespace(now=Weather(rain=0.0, wetness=weather), episodes={})
        plan = dict(SHORT_FIRST, kind=kind) if kind else dict(SHORT_FIRST)
        eng.set_baseline(plan)
        eng._base_give(eng._base_in[0])
        b = eng._baseline
        eng._base_wet_start(b, {"current_lap": lap})
        return b

    def test_the_plan_keeps_its_conditions(self):
        eng = Engineer(log_dir=None)
        self.assertEqual(eng.set_baseline(dict(SHORT_FIRST, kind="dry"))["kind"], "dry")
        self.assertEqual(eng.set_baseline(dict(SHORT_FIRST, kind="wet"))["kind"], "wet")
        for bad in ("Dry", "inter", 1, None):
            self.assertNotIn("kind", eng.set_baseline(dict(SHORT_FIRST, kind=bad)))

    def test_decided_once_on_the_first_lap(self):
        self.assertIs(self.start(weather=0.5)["wet_start"], True)
        self.assertIs(self.start(weather=0.10)["wet_start"], True)
        self.assertIs(self.start(weather=0.05)["wet_start"], False)
        self.assertIs(self.start(weather=0.5, kind="wet")["wet_start"], False)    # made wet
        self.assertIs(self.start(weather=0.5, kind=None)["wet_start"], False)     # does not say
        self.assertIs(self.start(weather=0.5, lap=3)["wet_start"], False)         # taken up later


class RacePlanKindAppTests(unittest.TestCase):
    """server.App hands the saved plan's conditions ("kind") to the Engineer with the plan."""

    # (test_baseline.AppTests' own helpers; the class itself is not imported, so its tests are not run here.)
    run_app = test_baseline.AppTests.run_app
    saved_plan = staticmethod(test_baseline.AppTests.saved_plan)
    baseline = staticmethod(test_baseline.AppTests.baseline)

    def given(self, **kw):
        seen = {}

        def look(app, source):
            seen["base"], seen["kept"] = self.baseline(app), app.engineer._baseline
            raise test_baseline._EndLoop

        self.run_app(self.saved_plan(**kw), {4: look})
        return seen

    def test_the_kind_goes_with_the_plan(self):
        seen = self.given(kind="dry")
        self.assertEqual(seen["kept"]["kind"], "dry")
        self.assertEqual((seen["base"]["kind"], seen["base"]["wet_start"]), ("dry", False))   # the sim starts dry

    def test_a_plan_that_does_not_say_has_none(self):
        seen = self.given()
        self.assertNotIn("kind", seen["kept"])
        self.assertNotIn("kind", seen["base"])


# -- simulated races -------------------------------------------------------------------------------

def plan_of(laps, *, shape="even", tyres=None, name="Rain plan", **more) -> dict:
    return {"key": "raceplan", "name": name, "shape": shape, "stop_laps": list(laps),
            "new_tyres": list(tyres) if tyres else [False] * len(laps), "kind": "dry", **more}


@lru_cache(maxsize=None)
def wet_race(name: str) -> dict:
    """The simulated races the tests below read, each run once."""
    kw = {"advise": True}
    if name == "shower":
        # 40 minutes, one stop planned on lap 12. Rain from minute 5, stopping at minute 10: wets are
        # called for that stop on lap 8, then the lap times turn back before it.
        return drive(plan_of([12]), minutes=40, seed=7, until_lap=14,
                     sim_kw={"weather": "rain-at:5:0.6,dry-at:10", "follow_calls": True, "exact_pits": True}, **kw)
    if name == "wet start":
        return drive(dict(SHORT_FIRST, name="ELMS Super 60 Spa", kind="dry"), seed=7,
                     sim_kw={"weather": "start-wet:0.5", "follow_calls": True, "exact_pits": True}, **kw)
    if name == "rivals on wets":
        # Rain from minute 10; the plan's stop is on lap 10, class rivals go to wets during lap 9.
        return drive(plan_of([10, 22]), seed=3, until_lap=14,
                     sim_kw={"weather": "rain-at:10:0.4", "follow_calls": True, "exact_pits": True}, **kw)
    if name in ("three stops", "three stops, dry"):
        # 60 minutes, a plan with a stop more than the race needs (three, every 10 laps). Rain from
        # minute 5, heavy: the laps get slower, the race run to the clock gets shorter.
        sim = {"follow_calls": True, "exact_pits": True}
        if name == "three stops":
            sim["weather"] = "rain-at:5:0.9"
        return drive(plan_of([10, 20, 30]), seed=7, until_lap=9, sim_kw=sim, **kw)
    if name in ("drying, short first", "drying, even split"):
        # 60 minutes, rain from minute 10 to 30: wets at the first stop, the track dry again before the
        # flag. Every update's worst tyre is kept: (lap, set, lowest tread %, laps to the wear limit,
        # wear a lap of that wheel, laps to the flag as the fuel goes by them and as most likely).
        tyres = []

        def each(eng, state):
            t, p = state.get("tyres") or {}, state["player"]
            if t.get("tread_pct") and not p["in_pit"] and not p.get("finished"):
                worst = t["wheels"].index(t["worst_wheel"]) if t.get("worst_wheel") else None
                tyres.append((p["lap"], t["sets_used"], min(t["tread_pct"]), t.get("laps_left"),
                              None if worst is None else t["wear_per_lap"][worst],
                              p.get("laps_to_finish"), p.get("laps_to_finish_likely")))
        plan, seed = (dict(SHORT_FIRST, kind="dry"), 1) if name == "drying, short first" \
            else (dict(test_baseline.EVEN_SPLIT, kind="dry"), 3)
        run = drive(plan, seed=seed, each=each,
                    sim_kw={"weather": "rain-at:10,dry-at:30", "follow_calls": True, "exact_pits": True}, **kw)
        run["tyres"] = tyres
        return run
    if name == "base":
        # What the crossover's sums are weighed against, up to the plan's first stop.
        seen = []

        def prepare(eng):
            assess = eng.crossover.assess

            def spy(*a, **k):
                base = k.get("base")
                seen.append(None if base is None else (base.get("key"), [s["lap"] for s in base["stops"]]))
                return assess(*a, **k)
            eng.crossover.assess = spy
        run = drive(SHORT_FIRST, seed=7, until_lap=7, prepare=prepare,
                    sim_kw={"weather": "rain-at:3:0.3", "follow_calls": True, "exact_pits": True}, **kw)
        run["bases"] = seen
        return run
    raise KeyError(name)


class TakeBackRaceTests(unittest.TestCase):
    """Wets called for the plan's stop, then the rain stops and the lap times turn back first."""

    def test_wets_called_then_taken_back_once_and_the_countdown_agrees(self):
        run = wet_race("shower")
        said = [(lap, w) for lap, w in run["said"]]
        nxt = [i for i, (_lap, w) in enumerate(said) if w == "Wets at the next stop."]
        back = [i for i, (_lap, w) in enumerate(said) if w.startswith("No wets after all.")]
        self.assertEqual(len(nxt), 1, said)
        self.assertEqual(len(back), 1, said)
        self.assertLess(nxt[0], back[0])
        self.assertEqual(said[back[0]][1], "No wets after all. Box lap 12. Keep These Tyres.")
        # After it nothing says wets: the countdown keeps the tyres, the stop is made on its lap.
        later = [w for _lap, w in said[back[0] + 1:]]
        self.assertFalse([w for w in later if "Wets" in w or "wets" in w], later)
        self.assertTrue([w for w in later if w.startswith("Box this lap.") and w.endswith("Keep These Tyres.")])
        self.assertEqual([s["lap"] for s in run["stops"]], [12])
        self.assertFalse(run["stops"][0]["take"].get("compound_change"))

    def test_main_shows_no_wets_after_all_for_a_lap(self):
        run = wet_race("shower")
        back_lap = next(lap for lap, w in run["said"] if w.startswith("No wets after all."))
        shown = sorted({r["lap"] for r in run["rows"]
                        if (r["guide"] or {}).get("warning") == "No wets after all."})
        self.assertTrue(shown, "never shown")
        self.assertIn(back_lap, shown)
        self.assertLessEqual(shown[-1] - shown[0], 1, shown)              # the lap it came and the next
        self.assertFalse([r for r in run["rows"] if r["lap"] > 12
                          and (r["guide"] or {}).get("warning") == "No wets after all."])   # not after the stop


class WetStartRaceTests(unittest.TestCase):
    """A plan made dry, a race that starts on a wet track with every car on wets."""

    def test_the_wet_start_line_once_and_the_plan_followed(self):
        run = wet_race("wet start")
        words = [w for _lap, w in run["said"]]
        self.assertEqual(words.count(WET_START_WORDS), 1)
        self.assertEqual(run["said"][0], (1, WET_START_WORDS))
        self.assertEqual({r["base"]["status"] for r in run["rows"] if 2 <= r["lap"] < SHORT_FIRST["stop_laps"][-1]},
                         {"following"})
        self.assertEqual([s["lap"] for s in run["stops"]], SHORT_FIRST["stop_laps"])
        # The plan's first stop changes to slicks, said by the compound's name.
        self.assertEqual(run["stops"][0]["take"]["compound"], "dry")
        self.assertIn("Box, box. All New Mediums.", words)

    def test_never_slicks_as_a_compound(self):
        for _lap, w in wet_race("wet start")["said"]:
            self.assertNotIn("New Slicks", w)
            self.assertNotIn("Set slicks", w)


class RacePlanBaseTests(unittest.TestCase):
    def test_the_change_is_weighed_against_the_race_plans_own_stops(self):
        run = wet_race("base")
        followed = [b for b in run["bases"] if b and b[0] == "raceplan"]
        self.assertTrue(followed)
        for key, laps in followed:
            self.assertTrue(set(laps) <= set(SHORT_FIRST["stop_laps"]), laps)
        # Never the engineer's own recommended plan while the race plan is followed.
        firsts = {laps[0] for _key, laps in followed if laps}
        self.assertEqual(firsts, {9})


class FewerStopsRaceTests(unittest.TestCase):
    """A plan as saved (never spread again) is spread to fewer stops once the weather has changed:
    before, only a plan already spread again was."""

    def test_rain_drops_a_stop_the_plan_no_longer_needs(self):
        run = wet_race("three stops")
        before = [r for r in run["rows"] if r["base"] and not r["in_pit"] and r["lap"] < 8]
        changed = [r["base"]["changed"] for r in before if r["base"]["changed"]]
        self.assertTrue(changed, "no change before the wets stop")
        first = changed[0]
        self.assertEqual(first["why"], "Fewer stops are needed now.")
        self.assertEqual(first["from"], [10, 20, 30])
        self.assertEqual(len(first["to"]), 2)

    def test_not_in_the_dry(self):
        run = wet_race("three stops, dry")
        self.assertEqual({tuple(r["base"]["stop_laps"]) for r in run["rows"] if r["base"]}, {(10, 20, 30)})


class WetFiguresTests(unittest.TestCase):
    """The re-work after a change of tyre kind uses the new kind's own figures (phase 9)."""

    RACE = {"energy_pct": 60.0, "fuel_per_lap": 3.0, "capacity_l": 100.0, "energy_per_lap": 7.0,
            "fuel_ratio_lap": None, "tyre_threshold": 70.0, "fuel_ratio_max": None, "tyre_tread": 90.0,
            "tyre_rate": 2.0, "laps_to_finish": 20.0, "current_lap": 10, "lap_frac": 0.1, "fuel_l": 50.0,
            "tyre_sets_left": None,
            "assume": SimpleNamespace(pit_lane_loss_s=25.0, stationary_s=5.0, refuel_l_per_s=2.0,
                                      energy_pct_per_s=2.5, tyre_change_s=20.0)}

    def spread(self, *, other, burn_laps=False, rates=None, tyres=None):
        import race_engineer.engineer as engineer_mod
        eng = Engineer(log_dir=None)
        if tyres is not None:
            eng.tyres = tyres
        eng._base_other_kind = lambda b: other
        eng._rate_for = lambda cat, snap=None, player=None: ({"wet": 6.5} if rates is None else rates).get(cat)
        eng._kind_burn_laps = lambda cat: burn_laps
        eng._new_kind_burn = lambda snap, player, cat: (3.4, 7.9)
        eng._expect = lambda cat, now, i: 118.0
        eng._base_at = (SimpleNamespace(elapsed_s=900.0), None)
        b = {"shape": "even", "new_tyres": [False], "kind": "dry",
             "fig": {"lap_s": 104.0, "wear_per_lap": 2.0, "wear_fl": 2.0, "wear_rr": 1.8}}
        seen = {}

        def respread(shape, **kw):
            seen.update(kw)
            return None
        real, engineer_mod.raceplan.respread = engineer_mod.raceplan.respread, respread
        try:
            eng._base_spread(b, dict(self.RACE), worked=lambda laps, tyres: None, timed=True)
        finally:
            engineer_mod.raceplan.respread = real
        return seen

    def test_on_wets_the_wets_wear_burn_and_lap(self):
        seen = self.spread(other="wet")
        fig = seen["fig"]
        self.assertEqual(fig["wear_per_lap"], 6.5)                   # never the plan's dry wear
        self.assertNotIn("wear_fl", fig)
        self.assertNotIn("wear_rr", fig)
        self.assertEqual((fig["fuel_per_lap"], fig["energy_per_lap"], fig["lap_s"]), (3.4, 7.9, 118.0))

    def test_once_the_wets_have_their_own_burn_it_is_used(self):
        fig = self.spread(other="wet", burn_laps=True)["fig"]
        self.assertEqual((fig["fuel_per_lap"], fig["energy_per_lap"]), (3.0, 7.0))

    def test_the_out_lap_is_not_a_lap_on_the_new_tyres(self):
        # Just out on wets: the lap in progress began on slicks, so the rate from "laps" is the
        # slicks' (condition "dry-wet"). The wets' own rate is used, and with none known, none.
        out_lap = SimpleNamespace(wear_from="laps", condition="dry-wet", set_laps=0)
        fig = self.spread(other="wet", tyres=out_lap)["fig"]
        self.assertEqual(fig["wear_per_lap"], 6.5)
        fig = self.spread(other="wet", tyres=out_lap, rates={})["fig"]
        self.assertNotIn("wear_per_lap", fig)                         # not the slicks' 2.0

    def test_the_new_tyres_own_laps_are_used_once_there_are_some(self):
        on_wets = SimpleNamespace(wear_from="laps", condition="wet-wet", set_laps=4)
        seen = self.spread(other="wet", tyres=on_wets)
        self.assertEqual(seen["fig"]["wear_per_lap"], 2.0)            # the race's own rate, on the wets
        self.assertAlmostEqual(seen["tyre_laps"], 5.0)

    def test_on_the_plans_own_kind_nothing_changes(self):
        seen = self.spread(other=None)
        fig = seen["fig"]
        self.assertEqual((fig["wear_per_lap"], fig["wear_fl"], fig["lap_s"], fig["fuel_per_lap"]), (2.0, 2.0, 104.0, 3.0))
        self.assertAlmostEqual(seen["tyre_laps"], 5.0)               # (100 - 90) / 2.0


class TyresLastLapTests(unittest.TestCase):
    """engineer._tyres_last_lap and _base_tyre_stop, on figures made by hand: the front left 60 %
    left, wearing 6 % a lap on wets on a drying track (measured), the limit 25, lap 26 just begun,
    7 laps to the flag. It reaches the end of lap 30 inside the limit (25 + 35 / 6 = 30.8)."""

    RACE = {"tyre_tread": 60.0, "tyre_rate": 6.0, "tyre_threshold": 25.0, "current_lap": 26, "lap_frac": 0.0,
            "laps_to_finish": 7.0}

    def eng(self, *, wear_from="laps", set_laps=4, condition="wet-dry", cat="wet"):
        eng = Engineer(log_dir=None)
        eng.tyres = SimpleNamespace(wear_from=wear_from, set_laps=set_laps, condition=condition,
                                    worst=lambda: (0, 60.0, 6.0))
        eng.compounds = SimpleNamespace(player_cat=cat)
        return eng

    @staticmethod
    def plan(*stops):
        return {"stops": [dict({"lap": n, "new_tyres": True}, **kw) for n, kw in stops]}

    def test_the_last_lap_they_reach(self):
        eng = self.eng()
        self.assertEqual(eng._tyres_last_lap(self.RACE, self.plan()), 30)                    # to the flag
        self.assertEqual(eng._tyres_last_lap(self.RACE, self.plan((31, {}))), 30)            # to lap 31
        self.assertIsNone(eng._tyres_last_lap(self.RACE, self.plan((30, {}))))               # they reach it
        # A stop that keeps them, or changes corners without that wheel, is not the stop they need.
        self.assertEqual(eng._tyres_last_lap(self.RACE, self.plan((29, {"new_tyres": False}))), 30)
        self.assertEqual(eng._tyres_last_lap(self.RACE, self.plan((29, {"corners": ["RL", "RR"]}))), 30)
        self.assertIsNone(eng._tyres_last_lap(self.RACE, self.plan((29, {"corners": ["FL", "FR"]}))))
        # The flag as it most likely is: 4 laps to go, they reach it.
        eng._likely_to_go = 4.0
        self.assertIsNone(eng._tyres_last_lap(self.RACE, self.plan()))
        # Worn past the limit already: this lap.
        eng._likely_to_go = None
        self.assertEqual(eng._tyres_last_lap(dict(self.RACE, tyre_tread=24.0), self.plan()), 26)

    def test_only_on_this_sets_measured_wear(self):
        for kw in ({"wear_from": "other conditions"}, {"wear_from": "history"}, {"set_laps": 1},
                   {"condition": "wet-dry", "cat": "dry"}):          # just out on Mediums, the lap begun on wets
            with self.subTest(**kw):
                self.assertIsNone(self.eng(**kw)._tyres_last_lap(self.RACE, self.plan()))

    def test_the_stop_by_that_lap(self):
        eng = self.eng()
        tried = []

        def worked(laps, tyres):
            tried.append((list(laps), list(tyres)))
            return None if laps == [30, 40] else {"stops": [{"lap": n, "new_tyres": t} for n, t in zip(laps, tyres)]}

        def stop(laps, tyres):
            got = eng._base_tyre_stop({}, self.RACE, laps, tyres, 30, worked)
            return None if got is None else (got["laps"], got["tyres"])
        self.assertEqual(stop([], []), ([30], [True]))                                 # added
        self.assertEqual(stop([33], [False]), ([30], [True]))                          # brought forward
        self.assertEqual(stop([28, 33], [False, False]), ([28, 33], [True, False]))    # new tyres at lap 28
        self.assertEqual(stop([33, 40], [False, True]), ([30, 33, 40], [True, False, True]))   # (moved: too long)

    def test_not_new_wets_first_while_box_for_mediums_is_on_its_way(self):
        # The crossover's change to the dry kind sees to the tyres: it says box, or it is watching
        # and boxing now already pays (its hold still running) while the tyres reach past this lap.
        eng = self.eng()
        watch = {"to": "dry", "status": "watch", "call": None, "worth_s": 12.0}
        self.assertTrue(eng._xo_tyres_coming(watch, 26, 30))
        self.assertTrue(eng._xo_tyres_coming(dict(watch, status="box", call="box"), 26, 26))
        self.assertFalse(eng._xo_tyres_coming(watch, 26, 26))                    # they must stop this lap
        self.assertFalse(eng._xo_tyres_coming(dict(watch, worth_s=-3.0), 26, 30))  # it does not pay
        self.assertFalse(eng._xo_tyres_coming(dict(watch, worth_s=None), 26, 30))
        self.assertFalse(eng._xo_tyres_coming(dict(watch, to="wet"), 26, 30))      # the kind on the car
        self.assertFalse(eng._xo_tyres_coming(None, 26, 30))


class TyreWarningRaceTests(unittest.TestCase):
    """The tyre warning only when the tyres really will pass the wear limit before the stop or the
    flag, and otherwise the tyres changed in time ("rain-at:10,dry-at:30" with a saved plan: the
    wets go on at the first stop, and wear fast once the track is dry)."""

    def test_not_said_when_the_tyres_last_to_the_flag(self):
        run = wet_race("drying, short first")
        self.assertFalse([w for _lap, w in run["said"] if w.startswith("Tyre warning")], run["said"])
        # The count the fuel goes by read a lap more than the race most likely runs on the last laps
        # (the leader against the clock, too close to call): that lap was the warning's, before.
        self.assertTrue([r for r in run["tyres"] if r[5] is not None and r[6] is not None and r[5] - r[6] >= 0.99])
        # ... and the set on at the flag is still above the limit there (the simulator ends the race at
        # the clock: the rest of the lap to the flag at the wheel's own wear).
        _lap, _set, tread, _left, rate, _held, likely = run["tyres"][-1]
        self.assertGreater(tread - likely * rate, 25.0)

    def test_box_for_mediums_when_they_will_not(self):
        # The plan keeps the wets at its stop on lap 22, sized on the wear the wets have on a wet
        # track; on the dry track from lap 25 they wear four times as fast. Before, the front left
        # went past the limit before the flag and only the warning was said (lap 28). Now, as soon as
        # the wets' measured wear says they will not reach the flag (lap 26), boxing for the dry
        # compound is weighed against the stop for tyres they need anyway (not against no stop), it
        # pays, and the crossover says "Box for Mediums.": the Mediums go on at once. The plan is not
        # first changed to new wets on a dry track ("Plan changed. Box lap 31. ... All New Wets." and
        # then "Box for Mediums." in the same lap: two calls that said opposite things).
        run = wet_race("drying, even split")
        self.assertFalse([w for _lap, w in run["said"] if w.startswith("Tyre warning")], run["said"])
        self.assertEqual([s["lap"] for s in run["stops"]][:2], [11, 22])
        last = run["stops"][-1]
        self.assertGreater(last["lap"], 22)
        self.assertEqual((last["take"]["compound"], last["take"]["compound_change"]), ("dry", True))
        words = [w for _lap, w in run["said"]]
        self.assertTrue([w for w in words if w.startswith("Box for Mediums. Mediums ")], words)
        self.assertFalse([w for w in words if "slicks" in w.lower()], words)
        after = [w for lap, w in run["said"] if 22 < lap <= last["lap"]]
        self.assertFalse([w for w in after if "All New Wets" in w or w.startswith("Plan changed")], after)
        # Weighed against the tyre stop: at the first box call the tyres on the car would not have
        # reached the flag, and boxing now paid against stopping a few laps later all the same.
        box = next(r["crossover"] for r in run["rows"] if (r["crossover"] or {}).get("status") == "box")
        self.assertGreater(box["worth_s"], 0.0)
        self.assertLess(box["extra_stop_s"], 15.0, box)                  # (not a whole extra stop)
        # The wets were never run below the limit, and the set on at the flag is well above it.
        wets = run["tyres"][-1][1] - 1
        self.assertFalse([r for r in run["tyres"] if r[1] == wets and r[2] < 25.0])
        self.assertGreater(run["tyres"][-1][2], 25.0)
        # The headline said the dry compound by name.
        self.assertIn("BOX FOR MEDIUMS", {r["headline"] for r in run["rows"]})


class RivalsOnWetsRaceTests(unittest.TestCase):
    """The plan's stop comes as class rivals go to wets in the rain, none of their laps clean yet:
    wets go on at that stop. Before, it went by on slicks and "Box for wets." came a lap later, a
    stop of its own."""

    def test_wets_at_the_planned_stop_and_no_extra_stop(self):
        run = wet_race("rivals on wets")
        self.assertEqual([s["lap"] for s in run["stops"]], [10])
        self.assertEqual(run["stops"][0]["take"]["compound"], "wet")
        self.assertTrue(run["stops"][0]["take"]["compound_change"])
        box = [w for lap, w in run["said"] if lap == 10 and w.startswith("Box this lap.")]
        self.assertTrue(box and box[0].endswith("All New Wets."), run["said"])
        self.assertFalse([w for _lap, w in run["said"] if w.startswith("Box for wets.")])
        xo = next(r["crossover"] for r in run["rows"] if r["lap"] == 10 and not r["in_pit"])
        self.assertEqual((xo["status"], xo["to"], xo["evidence"], xo["thin"]), ("next_stop", "wet", "switched", True))


if __name__ == "__main__":
    unittest.main()
