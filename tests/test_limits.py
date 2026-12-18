"""Track limits points (limits.py; Le Mans Ultimate's mTrackLimitsSteps, mTrackLimitsStepsPerPoint and
mTrackLimitsStepsPerPenalty): the sums, the figures not known, the state block, the radio's call when
the points go up (radio.py), the "Track limits now" key (keys.py "limits", server.py), the radio log's
"limits" lines, the screens and the docs. No game, no real keyboard, nothing played (the voice is off,
its say() replaced)."""
import io
import json
import re
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import radio_log  # noqa: E402
import test_radio as rt  # noqa: E402

from race_engineer import keys, limits, voice  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.radio import HELD_ORDER, LIVE_TAGS, Radio  # noqa: E402
from race_engineer.radiolog import RadioLog  # noqa: E402
from race_engineer.server import LAP_KEYS, RADIO_CALLS, App  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402
from race_engineer.strategist import Strategist  # noqa: E402
from race_engineer.voice import INFO, LIVE_STALE_S, spoken  # noqa: E402

WEB = ROOT / "race_engineer" / "web"
BLOCK_KEYS = {"known", "points", "limit", "steps", "steps_per_point", "steps_per_penalty", "left", "level",
              "next_penalty", "over"}


def raw(steps, per_point, per_penalty):
    return {"track_limits_steps": steps, "track_limits_steps_per_point": per_point,
            "track_limits_steps_per_penalty": per_penalty}


class SumsTests(unittest.TestCase):
    def test_points_and_the_limit(self):
        b = limits.status((5, 2, 8))                 # half points: 2.5 of 4
        self.assertEqual(set(b), BLOCK_KEYS)
        self.assertEqual((b["known"], b["points"], b["limit"], b["left"]), (True, 2.5, 4.0, 1.5))
        self.assertEqual((b["steps"], b["steps_per_point"], b["steps_per_penalty"]), (5, 2, 8))
        self.assertEqual((b["level"], b["next_penalty"], b["over"]), ("", False, False))
        b = limits.status((3, 1, 5))                 # whole points: 3 of 5
        self.assertEqual((b["points"], b["limit"], b["left"]), (3.0, 5.0, 2.0))
        b = limits.status((7, 3, 12))                # thirds: 2.33 of 4
        self.assertEqual((b["points"], b["limit"]), (2.333, 4.0))
        self.assertEqual(limits.status((0, 4, 16))["points"], 0.0)

    def test_figures(self):
        for x, words in ((3.0, "3"), (2.5, "2.5"), (2.25, "2.25"), (7 / 3, "2.33"), (0.0, "0"), (10.0, "10"),
                         (4.5, "4.5")):
            self.assertEqual(limits.figure(x), words)

    def test_the_colour_with_whole_points(self):
        # A point is one step: one point before the penalty is the last step (red), so amber is at two.
        want = {0: "", 1: "", 2: "amber", 3: "red", 4: "red", 5: "red"}
        for steps, level in want.items():
            b = limits.status((steps, 1, 4))
            self.assertEqual(b["level"], level, steps)
            self.assertEqual(b["next_penalty"], steps == 3, steps)
            self.assertEqual(b["over"], steps >= 4, steps)
        self.assertEqual(limits.status((5, 1, 4))["left"], 0.0)          # never below nothing

    def test_the_colour_with_fractional_points(self):
        # Half points, 4 to the penalty: amber from 3 (one point before), red at 3.5 (the last step).
        want = {4: "", 5: "", 6: "amber", 7: "red", 8: "red"}
        for steps, level in want.items():
            b = limits.status((steps, 2, 8))
            self.assertEqual(b["level"], level, steps)
            self.assertEqual(b["next_penalty"], steps in (6, 7), steps)
        # Quarter points: amber from one point before, red at the last quarter.
        want = {11: "", 12: "amber", 14: "amber", 15: "red", 16: "red"}
        for steps, level in want.items():
            self.assertEqual(limits.status((steps, 4, 16))["level"], level, steps)
        self.assertFalse(limits.status((11, 4, 16))["next_penalty"])
        self.assertTrue(limits.status((12, 4, 16))["next_penalty"])

    def test_not_known(self):
        for r in (None, (0, 0, 0), (3, 0, 8), (3, 2, 0), (1, 4, 2)):     # limits off; a penalty under a point
            b = limits.status(r)
            self.assertFalse(b["known"], r)
            self.assertEqual((b["points"], b["limit"], b["level"], b["next_penalty"]), (None, None, "", False))
        self.assertEqual(limits.status((0, 0, 0))["steps"], 0)              # the raw figures are kept
        for extra in ({}, None, raw(None, 2, 8), raw(2, True, 8), raw(-1, 2, 8), raw("2", 2, 8), raw(2.0, 2, 8),
                      {"track_limits_steps": 2, "track_limits_steps_per_point": 2}):
            self.assertIsNone(limits.read_raw(extra), extra)
        self.assertEqual(limits.read_raw(raw(2, 2, 8)), (2, 2, 8))
        self.assertEqual(limits.read_raw(raw(0, 0, 0)), (0, 0, 0))

    def test_words(self):
        self.assertEqual(limits.call_words(limits.status((2, 1, 4))), "Track limits, 2 of 4.")
        self.assertEqual(limits.call_words(limits.status((3, 1, 4))), "Track limits, 3 of 4. Next one is a penalty.")
        self.assertEqual(limits.call_words(limits.status((5, 2, 8))), "Track limits, 2.5 of 4.")
        self.assertEqual(limits.call_words(limits.status((6, 2, 8))), "Track limits, 3 of 4. Next one is a penalty.")
        self.assertEqual(limits.call_words(limits.status((4, 1, 4))), "")            # the penalty call says it
        self.assertEqual(limits.call_words(limits.status((0, 0, 0))), "")
        self.assertEqual(limits.key_words(limits.status((5, 2, 8)))[0], "Track limits, 2.5 of 4.")
        self.assertEqual(limits.key_words(limits.status((0, 2, 8)))[0], "Track limits, 0 of 4.")
        self.assertEqual(limits.key_words(limits.status((7, 2, 8)))[0], "Track limits, 3.5 of 4. Next one is a penalty.")
        self.assertEqual(limits.key_words(limits.status((8, 2, 8)))[0], "Track limits, 4 of 4. Penalty reached.")
        self.assertEqual(limits.key_words(limits.status(None)), ("Track limits not known.", None))
        self.assertEqual(limits.key_words(None), ("Track limits not known.", None))
        self.assertEqual(limits.key_words(limits.status((5, 2, 8)))[1],
                         {"points": 2.5, "limit": 4.0, "steps": 5, "steps_per_point": 2, "steps_per_penalty": 8})
        self.assertEqual(spoken("Track limits, 2.5 of 4."), "Track limits, two point five of four.")


class TrackerTests(unittest.TestCase):
    def test_each_change_of_the_raw_figures_is_kept_for_the_radio_log(self):
        t = limits.TrackLimits()
        self.assertFalse(t.update({})["known"])                  # iRacing, the simulator: nothing
        self.assertEqual(t.take_events(), [])
        t.update(raw(0, 0, 0))                                   # limits off: recorded all the same
        t.update(raw(0, 0, 0))
        t.update(raw(0, 2, 8))
        t.update(raw(3, 2, 8))
        self.assertEqual(t.state()["points"], 1.5)
        ev = t.take_events()
        self.assertEqual([(e["steps"], e["per_point"], e["per_penalty"], e["known"]) for e in ev],
                         [(0, 0, 0, False), (0, 2, 8, True), (3, 2, 8, True)])
        self.assertEqual((ev[-1]["points"], ev[-1]["limit"]), (1.5, 4.0))
        self.assertEqual(t.take_events(), [])
        t.update(raw(3, 2, 8))
        self.assertEqual(t.take_events(), [])                    # no change, no line
        for n in range(200):                                     # never read: kept small
            t.update(raw(n % 9, 2, 8))
        self.assertLessEqual(len(t.take_events()), 50)

    def test_a_moment_with_no_figures_is_not_a_change(self):
        t = limits.TrackLimits()
        t.update(raw(3, 2, 8))
        self.assertFalse(t.update({})["known"])                  # no player telemetry for an update
        self.assertTrue(t.update(raw(3, 2, 8))["known"])
        self.assertEqual(len(t.take_events()), 1)                # the same figures after it: no new line
        t.update(raw(0, 0, 0))                                   # a real change (zeros) and back: two lines
        t.update(raw(3, 2, 8))
        self.assertEqual([(e["steps"], e["known"]) for e in t.take_events()], [(0, False), (3, True)])

    def test_the_engineer_sends_the_block(self):
        sim, eng = Simulator(race_minutes=10, seed=1), Engineer(log_dir=None)
        for _ in range(40):
            sim.step(0.5)
            st = eng.update(sim.snapshot())
        self.assertEqual(set(st["track_limits"]), BLOCK_KEYS)
        self.assertFalse(st["track_limits"]["known"])            # the simulator gives none
        for _ in range(5):
            sim.step(0.5)
            snap = sim.snapshot()
            st = eng.update(replace(snap, extra=dict(snap.extra, **raw(5, 2, 8))))
        self.assertEqual((st["track_limits"]["points"], st["track_limits"]["limit"]), (2.5, 4.0))
        self.assertEqual(len(eng.limits.take_events()), 1)
        json.dumps(st["track_limits"])                           # goes to the pages as it is

    def test_a_new_session_starts_again(self):
        # A new session (track, session or car, or a restart) gets a new Engineer, and a new Radio.
        app = App(lambda: Simulator(race_minutes=10, speed=1000, seed=1), log_dir=None, use_claude=False,
                  strategist=Strategist(enabled=False), voice=False)
        self.addCleanup(app.radio_log.close)
        app.engineer.limits.update(raw(5, 2, 8))
        app.radio._limits_seen = ((2, 8), 5)
        app._new_engineer()
        self.assertIsNone(app.engineer.limits.raw)
        self.assertIsNone(app.radio._limits_seen)
        self.assertTrue(app.radio.limits_calls)


def lstate(t, steps=None, per_point=2, per_penalty=8, **kw):
    st = rt.state(t, **kw)
    st["track_limits"] = limits.status(None if steps is None else (steps, per_point, per_penalty))
    return st


class Events:
    def __init__(self):
        self.log = RadioLog()
        self.rows = []
        self.log._write = self.rows.append


class RadioCallTests(unittest.TestCase):
    def run_steps(self, r, seq, t0=100, every=20, **kw):
        """Each figure in turn, `every` seconds apart (past the spacing between calls): what was said."""
        heard = []
        for i, steps in enumerate(seq):
            t = t0 + i * every
            pp = kw.get("per_point", 2)
            r.update(rt.snap(t, [rt.car(1, 0.1 + i * 0.01)]), lstate(t, steps, per_point=pp,
                                                                     per_penalty=kw.get("per_penalty", 8)), [])
            heard += [(steps, str(c)) for c in r.calls]
        return heard

    def test_said_only_when_the_points_go_up(self):
        r = Radio()
        heard = self.run_steps(r, [2, 2, 4, 4, 4, 5])
        self.assertEqual(heard, [(4, "Track limits, 2 of 4."), (5, "Track limits, 2.5 of 4.")])

    def test_the_first_figures_are_not_news(self):
        self.assertEqual(self.run_steps(Radio(), [5, 5]), [])            # the app started mid-race

    def test_next_one_is_a_penalty(self):
        heard = self.run_steps(Radio(), [4, 6, 7], per_point=2, per_penalty=8)
        self.assertEqual([w for _, w in heard], ["Track limits, 3 of 4. Next one is a penalty.",
                                                 "Track limits, 3.5 of 4. Next one is a penalty."])
        heard = self.run_steps(Radio(), [1, 2, 3], per_point=1, per_penalty=4)
        self.assertEqual([w for _, w in heard], ["Track limits, 2 of 4.", "Track limits, 3 of 4. Next one is a penalty."])

    def test_never_with_the_penalty(self):
        # Reaching the penalty: the penalty call says it (pitcalls.py), not this one.
        self.assertEqual(self.run_steps(Radio(), [6, 8, 9], per_point=2, per_penalty=8), [])
        self.assertEqual(self.run_steps(Radio(), [3, 4], per_point=1, per_penalty=4), [])

    def test_a_count_going_down_is_not_said_and_up_again_is(self):
        heard = self.run_steps(Radio(), [4, 0, 0, 2], per_point=2, per_penalty=8)
        self.assertEqual(heard, [(2, "Track limits, 1 of 4.")])

    def test_new_rules_and_not_known(self):
        r = Radio()
        self.assertEqual(self.run_steps(r, [2]), [])
        self.assertEqual(self.run_steps(r, [3], t0=200, per_point=1, per_penalty=5), [])   # new rules: baseline
        self.assertEqual(self.run_steps(r, [None, None], t0=300, per_point=1, per_penalty=5), [])   # not known
        self.assertEqual(self.run_steps(r, [0, 0, 0], t0=400, per_point=0, per_penalty=0), [])   # limits off
        self.assertEqual(self.run_steps(r, [1, 1], t0=500, per_point=2, per_penalty=6), [])   # new rules again
        r = Radio()
        for t in (100, 120):                                     # iRacing: no block at all
            r.update(rt.snap(t, [rt.car(1, 0.1)]), rt.state(t), [])
            self.assertEqual(r.calls, [])

    def test_a_gap_keeps_the_count_last_known(self):
        # The telemetry missing for an update (no block, or known false): the next rise is still said.
        r = Radio()
        self.assertEqual(self.run_steps(r, [2, None, 4], per_point=2, per_penalty=8), [(4, "Track limits, 2 of 4.")])
        self.assertEqual(r._limits_seen, ((2, 8), 4))
        t = 200
        r.update(rt.snap(t, [rt.car(1, 0.5)]), rt.state(t), [])          # no block at all for an update
        self.assertEqual(r._limits_seen, ((2, 8), 4))
        heard = self.run_steps(r, [6], t0=220)
        self.assertEqual(heard, [(6, "Track limits, 3 of 4. Next one is a penalty.")])
        # The same count back after a gap: nothing (no change); a lower one: nothing either.
        self.assertEqual(self.run_steps(r, [None, 6, None, 2], t0=300), [])

    def test_a_waiting_call_is_dropped_if_still_not_known_when_said(self):
        r = Radio()
        r.update(rt.snap(100, [rt.car(1, 0.1)]), lstate(100, 2), [])
        r._quiet_until = 160.0
        r.update(rt.snap(110, [rt.car(1, 0.2)]), lstate(110, 4), [])
        r.update(rt.snap(120, [rt.car(1, 0.3)]), lstate(120, None), [])  # a gap: the call still waits
        self.assertEqual([h.tag for h in r._held], ["limits"])
        heard = []
        for t in range(170, 200, 10):                            # its moment comes while not known
            r.update(rt.snap(t, [rt.car(1, 0.4)]), lstate(t, None), [])
            heard += rt.said(r)
        self.assertEqual(heard, [])
        r = Radio()
        r.update(rt.snap(100, [rt.car(1, 0.1)]), lstate(100, 2), [])
        r._quiet_until = 160.0
        r.update(rt.snap(110, [rt.car(1, 0.2)]), lstate(110, 4), [])
        r.update(rt.snap(120, [rt.car(1, 0.3)]), lstate(120, None), [])
        heard = []
        for t in range(170, 200, 10):                            # known again by then: said
            r.update(rt.snap(t, [rt.car(1, 0.4)]), lstate(t, 4), [])
            heard += rt.said(r)
        self.assertEqual(heard, ["Track limits, 2 of 4."])

    def test_the_setting_switches_it_off(self):
        self.assertEqual(self.run_steps(Radio(limits_calls=False), [2, 4, 6]), [])
        self.assertEqual(Radio().limits_calls, True)

    def test_info_level_live_figures_and_the_radio_log(self):
        ev = Events()
        r = Radio(log=ev.log)
        before = time.time()
        self.run_steps(r, [2])
        r.update(rt.snap(140, [rt.car(1, 0.3)]), lstate(140, 4), [])
        call = r.calls[0]
        self.assertEqual((call.priority, call.stale_s, call.tag), (INFO, LIVE_STALE_S, "limits"))
        self.assertGreaterEqual(call.worded_at, before)
        self.assertIn("limits", LIVE_TAGS)
        self.assertLess(HELD_ORDER["limits"], HELD_ORDER["lap"])       # after an incident, before the lap call
        made = next(x for x in ev.rows if x["event"] == "made" and x.get("tag") == "limits")
        self.assertEqual(made["figures"], {"steps": 4, "points": 2.0, "limit": 4.0, "steps_per_point": 2,
                                           "steps_per_penalty": 8})
        self.assertEqual(made["src"], "radio")

    def test_worded_when_said_with_the_figures_of_that_moment(self):
        ev = Events()
        r = Radio(log=ev.log)
        r.update(rt.snap(100, [rt.car(1, 0.1)]), lstate(100, 2), [])
        r._quiet_until = 160.0                                   # another call just said: this one waits
        r.update(rt.snap(110, [rt.car(1, 0.2)]), lstate(110, 4), [])
        self.assertEqual(r.calls, [])
        self.assertEqual([h.tag for h in r._held], ["limits"])
        build = r._held[0].build
        ctx = lambda steps: {"state": lstate(0, steps)}           # noqa: E731
        self.assertEqual(build(ctx(5))[0], "Track limits, 2.5 of 4.")                 # a later figure
        self.assertEqual(build(ctx(6))[0], "Track limits, 3 of 4. Next one is a penalty.")
        self.assertEqual(build(ctx(3))[0], "")                   # gone down (a reset): dropped
        self.assertEqual(build(ctx(8))[0], "")                   # the penalty: its own call
        self.assertEqual(build({"state": lstate(0, None)})[0], "")
        self.assertEqual(build({"state": lstate(0, 4, per_point=1, per_penalty=8)})[0], "")   # new rules
        self.assertEqual(build(None)[0], "Track limits, 2 of 4.")
        # Held, then the count goes down before it can be said: dropped, never said.
        r.update(rt.snap(120, [rt.car(1, 0.3)]), lstate(120, 0), [])
        self.assertEqual(r._held, [])
        for t in (170, 200):
            r.update(rt.snap(t, [rt.car(1, 0.4)]), lstate(t, 0), [])
            self.assertEqual(r.calls, [])
        self.assertIn("count went down", [x.get("why") for x in ev.rows if x["event"] == "dropped"])

    def test_a_newer_count_replaces_a_waiting_call(self):
        r = Radio()
        r.update(rt.snap(100, [rt.car(1, 0.1)]), lstate(100, 2), [])
        r._quiet_until = 160.0
        r.update(rt.snap(110, [rt.car(1, 0.2)]), lstate(110, 4), [])
        r.update(rt.snap(120, [rt.car(1, 0.3)]), lstate(120, 6), [])
        self.assertEqual(len(r._held), 1)
        heard = []
        for t in range(130, 200, 10):
            r.update(rt.snap(t, [rt.car(1, 0.4)]), lstate(t, 6), [])
            heard += rt.said(r)
        self.assertEqual(heard, ["Track limits, 3 of 4. Next one is a penalty."])   # once, never repeated

    def test_reaching_the_penalty_drops_a_waiting_call(self):
        r = Radio()
        r.update(rt.snap(100, [rt.car(1, 0.1)]), lstate(100, 2), [])
        r._quiet_until = 160.0
        r.update(rt.snap(110, [rt.car(1, 0.2)]), lstate(110, 6), [])
        r.update(rt.snap(120, [rt.car(1, 0.3)]), lstate(120, 8), [])
        heard = []
        for t in range(130, 200, 10):
            r.update(rt.snap(t, [rt.car(1, 0.4)]), lstate(t, 8), [])
            heard += rt.said(r)
        self.assertEqual(heard, [])

    def test_not_after_the_finish_and_not_in_the_pits(self):
        r = Radio()
        r.update(rt.snap(100, [rt.car(1, 0.1)]), lstate(100, 2), [])
        st = lstate(120, 4)
        st["player"]["finished"] = True
        r.update(rt.snap(120, [rt.car(1, 0.2)]), st, [])
        self.assertEqual((r.calls, r._held), ([], []))
        r = Radio()
        r.update(rt.snap(100, [rt.car(1, 0.1)]), lstate(100, 2), [])
        r.update(rt.snap(120, [rt.car(1, 0.2, in_pit=True)]), lstate(120, 4), [])
        self.assertEqual(r.calls, [])                            # waits for the pit exit
        r.update(rt.snap(130, [rt.car(1, 0.25)]), lstate(130, 4), [])
        self.assertEqual(rt.said(r), ["Track limits, 2 of 4."])

    def test_a_restart_starts_again(self):
        r = Radio()
        r.update(rt.snap(500, [rt.car(1, 0.1)]), lstate(500, 2), [])
        r.update(rt.snap(10, [rt.car(1, 0.1)]), lstate(10, 4), [])     # the clock went back: a restart
        self.assertEqual((r.calls, r._held), ([], []))
        self.assertTrue(r.limits_calls)


def step(app, steps=None, where=False):
    """One update as App.run_forever makes it, with the game's track limits figures put in (`where`:
    the session is live for the radio log, as run_forever's _log_where makes it)."""
    snap = app.source.poll()
    if steps is not None:
        snap = replace(snap, extra=dict(snap.extra, **raw(*steps)))
    st = app.engineer.update(snap)
    if where:
        app._log_where(snap, st)
    app._log_limits()
    app.radio.note_laps(snap)
    app.radio.update(snap, st, app.engineer.lap_log)
    return st


class AppKeyTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.app = App(lambda: Simulator(race_minutes=30, speed=1000, seed=1), log_dir=d.name, use_claude=False,
                       strategist=Strategist(enabled=False), voice=False,
                       key_settings={"on": True, "game_only": True, "bind": dict(keys.DEFAULT_BIND)})
        self.addCleanup(self.app.radio_log.close)
        self.said = []
        self.app.speaker.say = lambda text, **kw: self.said.append((text, kw)) or True

    def test_the_key(self):
        self.assertEqual(keys.ACTIONS["limits"], "Track limits now")
        self.assertEqual(LAP_KEYS["limits"], "limits_key")
        self.assertEqual(self.app.key_action("limits"), (False, "No data yet."))     # no update yet
        step(self.app)
        self.assertEqual(self.app.key_action("limits"), (True, "Track limits not known."))   # the simulator
        step(self.app, (5, 2, 8))
        made = []
        real = self.app.radio_log.event
        self.app.radio_log.event = lambda kind, cid, **f: (made.append((kind, f)), real(kind, cid, **f))
        before = time.time()
        self.assertEqual(self.app.key_action("limits"), (True, "Track limits, 2.5 of 4."))
        text, kw = self.said[-1]
        self.assertEqual((kw["priority"], kw["urgent"], kw["stale_s"], kw["tag"]),
                         (voice.TRAFFIC, False, voice.LIVE_STALE_S, "limits_key"))
        self.assertGreaterEqual(kw["worded_at"], before)
        self.assertEqual(made[-1][1]["figures"]["steps"], 5)
        self.assertEqual(made[-1][1]["src"], "key")
        step(self.app, (7, 2, 8))                                 # the figures of the moment, not the last press
        self.assertEqual(self.app.key_action("limits")[1], "Track limits, 3.5 of 4. Next one is a penalty.")

    def test_old_figures_are_never_said(self):
        step(self.app, (5, 2, 8))
        self.app.engineer.car_seen_at -= 5.0
        self.assertEqual(self.app.key_action("limits"), (False, "No data yet."))
        step(self.app, (5, 2, 8))
        self.app.waiting = "Waiting for the game"
        self.assertEqual(self.app.key_action("limits"), (False, "No data yet."))

    def test_the_key_over_the_api(self):
        step(self.app, (5, 2, 8))
        data = json.dumps({"action": "limits"}).encode()
        status, reply = self.app.key_post("127.0.0.1", {"Content-Length": str(len(data))}, io.BytesIO(data).read, 8765)
        self.assertEqual((status, reply["ok"], reply["said"]), (200, True, "Track limits, 2.5 of 4."))

    def test_the_call_setting(self):
        self.assertIn("limits", RADIO_CALLS)
        app = App(lambda: Simulator(race_minutes=10, speed=1000, seed=1), log_dir=None, use_claude=False,
                  strategist=Strategist(enabled=False), voice=False, radio_calls={"limits": False})
        self.addCleanup(app.radio_log.close)
        self.assertFalse(app.radio.limits_calls)
        self.assertTrue(app.radio.pace_calls)

    def test_the_raw_figures_go_in_the_radio_log(self):
        rows = []
        self.app.radio_log._write = rows.append
        self.app.radio_log.path = Path("opened-radio.jsonl")     # as if its first call had opened it
        step(self.app)                                            # none from the simulator: no line
        step(self.app, (0, 0, 0))
        step(self.app, (0, 0, 0))
        step(self.app, (2, 2, 8))
        step(self.app)                                            # a moment with no figures: no line
        step(self.app, (2, 2, 8))
        lines = [r for r in rows if r["event"] == "limits"]
        self.assertEqual([(r["steps"], r["per_point"], r["per_penalty"], r["known"]) for r in lines],
                         [(0, 0, 0, False), (2, 2, 8, True)])
        self.assertTrue(all(r["id"] is None for r in lines))     # no call: the game's own figures
        # tools/radio_log.py lists them.
        text = "\n".join(radio_log.limits_report(lines))
        self.assertIn("steps 0, a point 0, a penalty 0 -> not known", text)
        self.assertIn("steps 2, a point 2, a penalty 8 -> 1 of 4", text)

    def test_the_figures_do_not_open_the_radio_log(self):
        # A session spent in the menus leaves no radio log: it still opens at its first call, and its
        # first "limits" line has the figures as they are then.
        log_dir = Path(self.app.engineer._log_dir)
        self.app.radio.update = lambda *a, **k: {}               # no radio call (the demo race's cold
        #                                                          tyres would open the log at once)
        for figs in ((0, 0, 0), (0, 2, 8), (2, 2, 8)):
            step(self.app, figs, where=True)
        self.assertEqual(list(log_dir.rglob("*-radio.jsonl")), [])
        self.assertTrue(self.app.radio_log.is_live)
        self.app.radio_log.event("made", self.app.radio_log.new_id(), words="Box this lap.")   # its first call
        path = self.app.radio_log.path
        self.assertIsNotNone(path)
        step(self.app, (2, 2, 8), where=True)                     # no change: the figures as they are now
        step(self.app, (2, 2, 8), where=True)
        step(self.app, (4, 2, 8), where=True)
        self.app.radio_log.close()
        rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
        lines = [r for r in rows if r.get("event") == "limits"]
        self.assertEqual([(r["steps"], r["per_point"], r["per_penalty"]) for r in lines], [(2, 2, 8), (4, 2, 8)])
        self.assertLess(rows.index(lines[0]), rows.index(next(r for r in rows if r.get("event") == "made")) + 2)

    def test_the_radio_log_tool_reads_the_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "x-radio.jsonl"
            log = RadioLog()
            log.live(lambda: (path, {"track": "Test"}))
            log.at(12.5, 2, 0.4)
            log.event("limits", None, steps=4, per_point=2, per_penalty=8, known=True, points=2.0, limit=4.0)
            log.close()
            self.assertEqual(len(radio_log.read_limits(path)), 1)
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(radio_log.main([str(path)]), 0)
            self.assertIn("lap 2 at 12.5 s: steps 4, a point 2, a penalty 8 -> 2 of 4", out.getvalue())


class KeyChoiceTests(unittest.TestCase):
    def test_shift_8(self):
        self.assertEqual(keys.SUGGESTED["limits"], "Shift+8")
        self.assertEqual(keys.DEFAULT_BIND["limits"], "Shift+8")
        self.assertEqual(keys.parse_combo("Shift+8"), (frozenset({"Shift"}), keys.VK["8"]))
        self.assertEqual(keys.problems(keys.SUGGESTED), [])
        # Keys saved before this key existed: it comes on with its default; a driver's Shift+8 stays theirs.
        saved = {a: c for a, c in keys.SUGGESTED.items() if a != "limits"}
        self.assertEqual(keys.load({"keys": {"bind": saved}})["bind"]["limits"], "Shift+8")
        got = keys.load({"keys": {"bind": {"repeat": "Shift+8"}}})
        self.assertEqual((got["bind"]["repeat"], got["bind"]["limits"]), ("Shift+8", ""))
        # A watcher with the suggested keys runs it, in the game window only.
        w = keys.KeyWatcher(keys.SUGGESTED, lambda a: None, foreground=lambda: "Le Mans Ultimate.exe")
        w.key_down(keys.VK["8"], frozenset({"Shift"}))
        w.key_up(keys.VK["8"])
        self.assertEqual(w._jobs.get_nowait(), "limits")
        # Not Shift+1 to 4 or 6 (Le Mans Ultimate binds those figures), not Alt+1 to 5 (iRacing pit macros).
        for combo in [f"Shift+{n}" for n in (1, 2, 3, 4, 6)] + [f"Alt+{n}" for n in range(1, 6)]:
            self.assertNotEqual(keys.SUGGESTED["limits"], combo)


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pit = (WEB / "pit.html").read_text(encoding="utf-8")
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")

    def test_every_field_the_pages_read_is_in_the_block(self):
        for page, name in ((self.pit, "pit"), (self.main, "main")):
            fields = set(re.findall(r"(?<![\w#-])tl\.([a-z_]+)\b", page))      # not the CSS #h-tl.warn
            self.assertTrue({"known", "points", "limit", "level", "next_penalty", "over", "left"} <= fields, name)
            self.assertLessEqual(fields, BLOCK_KEYS, name)

    def test_hidden_when_not_known(self):
        self.assertIn('<div class="gauge" id="g-limits" style="display:none">', self.pit)
        self.assertIn("g.style.display = tl && tl.known ? '' : 'none';", self.pit)
        self.assertIn("#h-tl{display:none", self.main)
        self.assertIn("h.style.display = tl && tl.known ? 'inline-flex' : 'none';", self.main)

    def test_the_flag_is_black_and_white_split_corner_to_corner(self):
        for page in (self.pit, self.main):
            flag = re.search(r'<svg[^>]*viewBox="0 0 36 24"[^>]*>(.*?)</svg>', page).group(1)
            self.assertIn('<path d="M1 1H35V23Z" fill="#fff"/>', flag)        # top right half white
            self.assertIn('<path d="M1 1V23H35Z" fill="#000"/>', flag)        # bottom left half black
        self.assertIn('aria-label="Track limits flag"', self.pit)
        self.assertIn('aria-label="Track limits"', self.main)

    def test_the_top_bar_has_no_words_beside_the_flag(self):
        # The flag and "2.5 / 4" only, so the main page's top bar stays on one row at 1280 px; the
        # tooltip spells it out.
        bar = re.search(r'<span id="h-tl"[^>]*>(.*?)</span></span>', self.main).group(1)
        self.assertNotIn('class="lbl"', bar)
        self.assertNotIn(">Track limits<", bar)
        self.assertIn('<span class="big" id="h-tl-v">', bar)
        self.assertIn("h.title = 'Track limits: ' + (", self.main)
        self.assertIn("v.style.fontSize = t.length > 8 ? '20px' : '';", self.main)   # "12.25 / 20" fits

    def test_the_colours(self):
        for page in (self.pit, self.main):
            self.assertIn("{ amber: 'warn', red: 'crit' }[tl.level] || ''", page)
            self.assertIn("fig(tl.points)", page)
            self.assertIn("fig(tl.limit)", page)
        self.assertIn("#g-limits .v{color:var(--text2)", self.pit)                # grey normally
        self.assertIn("#g-limits.warn .v{color:var(--warn)} #g-limits.crit .v{color:var(--crit)}", self.pit)
        self.assertIn("#h-tl.warn .big{color:var(--warn)} #h-tl.crit .big{color:var(--crit)}", self.main)
        self.assertIn("'Next one is a penalty'", self.pit)
        self.assertIn("drawLimits(s);", self.pit)                    # before the gauges' early returns
        self.assertLess(self.pit.index("drawLimits(s);"), self.pit.index("if (!t) return gauge('g-tyres'"))
        self.assertIn("grid-auto-flow:column", self.pit)              # four gauges fit when it shows
        self.assertIn("v.style.fontSize = n > 4 ? Math.max(.55, 4 / n) + 'em' : '';", self.pit)   # "4.75 / 5" fits

    def test_no_page_uses_inner_html(self):
        for page in (self.pit, self.main):
            self.assertNotIn("innerHTML", page)


class DocsTests(unittest.TestCase):
    def text(self, name):
        return (ROOT / name).read_text(encoding="utf-8")

    def test_every_suggested_key_is_in_the_key_tables(self):
        manual, deck = self.text("docs/USER-MANUAL.md"), self.text("streamdeck/README.md")
        for action, combo in keys.SUGGESTED.items():
            with self.subTest(action=action):
                if combo == "`":                     # Ask Bernie's backtick: written `` ` `` in Markdown
                    self.assertIn("**`` ` ``** (backtick", manual)
                    self.assertIn("| `` ` `` (backtick, alone", deck)
                    continue
                self.assertTrue(f"**{combo}**" in manual or f"**`{combo}`**" in manual, combo)
                self.assertTrue(f"| {combo} |" in deck or f"| `{combo}` |" in deck, combo)
        self.assertIn("png/limits.png", deck)
        self.assertTrue((ROOT / "streamdeck" / "png" / "limits.png").exists())
        self.assertTrue((ROOT / "streamdeck" / "svg" / "limits.svg").exists())

    def test_the_docs_say_it(self):
        for name in ("README.md", "CHANGELOG.md", "docs/USER-MANUAL.md", "docs/API.md", "docs/ARCHITECTURE.md",
                     "docs/LE-MANS-ULTIMATE.md", "packaging/READ ME.txt"):
            with self.subTest(name):
                self.assertIn("Track limits", self.text(name))
        self.assertIn("track_limits", self.text("docs/API.md"))
        self.assertIn("mTrackLimitsStepsPerPenalty", self.text("docs/LE-MANS-ULTIMATE.md"))
        self.assertIn("--limits-calls", self.text("docs/USER-MANUAL.md"))


if __name__ == "__main__":
    unittest.main()
