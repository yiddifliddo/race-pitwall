"""Lost calls said again (voice.py, radio.py, pitcalls.py, traffic.py, radiolog.py, server.py,
tools/radio_log.py): a call counts as said only once the voice has said it to the end. One cut off
part way or dropped unsaid behind another line is said again once the radio is free, if it is still
true and fresh; a warning only while it is still current; anything no longer true or stale is
dropped, never said late; one retry per call, never a loop.

Nothing here makes a sound: the players are fakes.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import radio_log  # noqa: E402
import test_radio as rt  # noqa: E402

from race_engineer import radio as radiomod  # noqa: E402
from race_engineer.pitcalls import PitCalls  # noqa: E402
from race_engineer.radio import LAP_VARIANTS, RETRY_FRESH_S, TYRE_KEEP_S, Radio  # noqa: E402
from race_engineer.radiolog import RadioLog  # noqa: E402
from race_engineer.server import App  # noqa: E402
from race_engineer.traffic import Traffic  # noqa: E402
from race_engineer.voice import INFO, LIVE_STALE_S, Announcer, Line, lost_line  # noqa: E402
import test_late_calls as late  # noqa: E402
from test_pitcalls import make_state  # noqa: E402
from test_radio_fresh import pit_only  # noqa: E402
from test_traffic import car as tcar, snap as tsnap  # noqa: E402

AHEAD = {"number": "7", "gap_s": 2.43, "laps_apart": 0, "closing_s_per_lap": 0.31, "in_pit": False}
TEMPS = [80.0, 80.0, 80.0, 80.0]


class Events:
    """A RadioLog that keeps what it would write, in memory."""

    def __init__(self):
        self.log = RadioLog()
        self.rows = []
        self.log._write = self.rows.append

    def of(self, cid):
        return [r for r in self.rows if r["id"] == cid]

    def kinds(self, cid):
        return [r["event"] for r in self.of(cid)]

    def why(self, cid, kind):
        return [r.get("why") for r in self.of(cid) if r["event"] == kind]


class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


class FakePlayer:
    """Plays nothing: 'plays' a line for 1 s of the fake clock per word."""

    def __init__(self, clock):
        self.clock = clock
        self.started, self.until = [], 0.0

    def prepare(self, line):
        return line

    def start(self, line):
        self.started.append(line.text)
        self.until = self.clock() + len(line.text.split())

    def busy(self):
        return self.clock() < self.until

    def stop(self):
        self.until = 0.0


class Radioman:
    """The radio and a voice (an Announcer with a fake player) wired as the app wires them: the
    radio's calls go to the voice only when it is free, and the voice's reports go back to the radio."""

    def __init__(self, radio):
        self.clock = Clock()
        self.player = FakePlayer(self.clock)
        self.radio = radio
        self.ann = Announcer(self.player, clock=self.clock, thread=False, on_event=self._event)

    def _event(self, line, status, info):
        if line.cid is not None:
            self.radio.voice_event(line.cid, status, (info or {}).get("why"))

    def urgent(self, text):
        self.ann.add(Line(text, True, self.clock()))
        self.ann.pump()

    def step(self, t):
        self.clock.t = t
        self.ann.pump()
        self.radio.update(rt.snap(t, [rt.car(1, 0.1)], temps=TEMPS), rt.state(t), [], voice_free=self.ann.idle())
        calls = list(self.radio.calls)
        for c in calls:
            self.ann.add(Line(str(c), False, self.clock(), priority=c.priority, stale_s=c.stale_s, tag=c.tag,
                              cid=c.cid))
        self.ann.pump()
        return calls


WORN = [75, 82, 69.5, 79]


def worn(t, frac):
    """An update on worn tyres: the snapshot and the state with the same tread."""
    st = rt.state(t)
    st["tyres"]["tread_pct"] = list(WORN)
    return rt.snap(t, [rt.car(1, frac)], tread=WORN), st


def held_report(r, t=100.0):
    """A tyre report due and held (as the line every 12 laps makes it)."""
    r._report_due = True
    r._hold(r._report_builder([90] * 4, TEMPS, TEMPS, "GT3", "dry"), t, TYRE_KEEP_S, "tyre_report", again=True)
    return r._held[-1].cid


class RuleTests(unittest.TestCase):
    def test_what_counts_as_lost(self):
        self.assertTrue(lost_line("interrupted", "an urgent call came"))
        self.assertTrue(lost_line("interrupted"))
        for why in ("stale", "an urgent call came", "a traffic call came", "a more urgent call came"):
            self.assertTrue(lost_line("dropped", why))
        # Replaced, no longer true, or a new session: nothing to say again.
        for why in ("a newer call came", "past the pit entry", "the car is in the pit lane",
                    "the lap it was for is over", "session over", "no voice", None):
            self.assertFalse(lost_line("dropped", why), why)
        for status in ("done", "playing", "queued", "error", "fallback"):
            self.assertFalse(lost_line(status, "stale"))

    def test_the_piper_helper_cutting_its_info_lines_for_the_other_voice_loses_them(self):
        # An urgent call said by the Windows voice: the helper stops its info line and drops the
        # waiting ones (voice_helper.py drop_info), and both are lost, to be said again.
        tl = late.HelperServeTests()
        out, _player = tl.serve([
            tl.line(1, "one two three four five six seven eight", urgent=False),
            tl.started(1),
            tl.line(2, "Gap ahead 2.4 seconds.", urgent=False),
            {"drop_info": True},
        ])
        status = {(m.get("id"), m.get("status")): m for m in out if m.get("status") in ("interrupted", "dropped")}
        self.assertEqual(set(status), {(1, "interrupted"), (2, "dropped")})
        for (_i, st), m in status.items():
            self.assertTrue(lost_line(st, m.get("why")), m)


class RadioLostTests(unittest.TestCase):
    def test_a_tyre_report_cut_off_by_an_urgent_call_is_said_again_after_it(self):
        ev = Events()
        rm = Radioman(Radio(log=ev.log))
        r = rm.radio
        rm.step(100.0)
        cid = held_report(r)
        (call,) = rm.step(101.0)
        self.assertTrue(str(call).startswith("Tyre report."))
        self.assertEqual(r.unfinished(), [cid])
        self.assertFalse(r._report_due)
        rm.clock.t = 104.0
        rm.urgent("Box this lap.")                          # cuts the report off part way
        rm.step(104.0)
        self.assertIn("retry", ev.kinds(cid))
        self.assertEqual(ev.why(cid, "retry"), ["cut off (an urgent call came)"])
        self.assertTrue(r._report_due)                      # not said: still due
        self.assertEqual([h.tag for h in r._held], ["tyre_report"])
        again = []
        for t in range(105, 170):
            again += [(t, c) for c in rm.step(float(t))]
        self.assertEqual(len(again), 1, again)
        t, c = again[0]
        self.assertEqual(c.cid, cid)                        # the same call, said again
        self.assertEqual(c.stale_s, LIVE_STALE_S)           # at once or not at all
        self.assertLess(t - 104.0, RETRY_FRESH_S)
        self.assertEqual(rm.player.started, [str(call), "Box this lap.", str(c)])   # after the urgent call
        self.assertEqual(r.unfinished(), [])                # said to the end this time
        self.assertFalse(r._report_due)

    def test_a_call_is_not_marked_said_until_it_finished(self):
        r = Radio()
        r.update(rt.snap(100, [rt.car(1, 0.1)]), rt.state(100), [])
        r._wear(list(WORN), 100, 10)                 # the rear left under 70
        steps = set(r._wear_pending)
        r.update(*worn(101, 0.11), [])
        (call,) = r.calls
        self.assertEqual(r.unfinished(), [call.cid])        # handed over: not said yet
        r.voice_event(call.cid, "playing")
        r.update(*worn(102, 0.12), [], voice_free=False)
        self.assertEqual(r.unfinished(), [call.cid])        # being said: still not said
        r.voice_event(call.cid, "done")
        r.update(*worn(103, 0.13), [], voice_free=False)
        self.assertEqual(r.unfinished(), [])                 # said to the end
        self.assertTrue(steps <= r._wear_said)
        r.voice_event(call.cid, "interrupted", "an urgent call came")   # too late: it was said
        r.update(*worn(104, 0.14), [])
        self.assertEqual((r.calls, r._held), ([], []))

    def test_a_call_cut_off_is_not_said_so_its_steps_are_due_again(self):
        ev = Events()
        r = Radio(log=ev.log)
        r.update(rt.snap(100, [rt.car(1, 0.1)]), rt.state(100), [])
        r._wear(list(WORN), 100, 10)
        steps = set(r._wear_pending)
        r.update(*worn(101, 0.11), [])
        (call,) = r.calls
        self.assertTrue(steps <= r._wear_said)               # counted as said while it is said ...
        r.voice_event(call.cid, "dropped", "stale")
        r.update(*worn(102, 0.12), [], voice_free=False)
        self.assertFalse(steps & r._wear_said)               # ... and not once the voice lost it
        self.assertEqual(r._wear_pending, steps)
        self.assertEqual(ev.why(call.cid, "retry"), ["dropped (stale)"])

    def test_one_retry_at_most(self):
        ev = Events()
        rm = Radioman(Radio(log=ev.log))
        r = rm.radio
        rm.step(100.0)
        cid = held_report(r)
        heard = []
        for t in range(101, 200):
            for c in rm.step(float(t)):
                heard.append(t)
                rm.clock.t = t + 1.0
                rm.urgent("Box this lap.")                  # cut off every time it goes
        self.assertEqual(len(heard), 2, heard)               # said, and said again once: no loop
        self.assertEqual(ev.kinds(cid).count("retry"), 1)
        self.assertEqual(ev.why(cid, "dropped"), ["lost again: cut off (an urgent call came); said again once at most"])
        self.assertEqual((r._held, r.unfinished()), ([], []))

    def test_a_call_replaced_or_no_longer_true_in_the_queue_is_not_said_again(self):
        for why in ("a newer call came", "past the pit entry", "session over"):
            r = Radio()
            r.update(rt.snap(100, [rt.car(1, 0.1)], temps=TEMPS), rt.state(100), [])
            held_report(r)
            r.update(rt.snap(101, [rt.car(1, 0.11)], temps=TEMPS), rt.state(101), [])
            (call,) = r.calls
            r.voice_event(call.cid, "dropped", why)
            r.update(rt.snap(102, [rt.car(1, 0.12)], temps=TEMPS), rt.state(102), [])
            self.assertEqual((r.calls, r._held, r.unfinished()), ([], [], []), why)

    def held_gap_call(self, ev):
        """The line crossed with a car right behind (the rest of the lap call, the gaps, is held),
        then the road clear: the gap call goes."""
        r = Radio(log=ev.log)
        r._lap_variant = LAP_VARIANTS.index("gaps")
        log = [{"lap": n, "lap_time_s": 110.0, "clean": True, "pitted": False} for n in range(1, 5)]
        me = lambda t: rt.car(1, 0.02 + (t - 100) * 0.0003)                       # noqa: E731
        st = lambda t, gap=2.43: rt.state(t, rivals={"ahead": dict(AHEAD, gap_s=gap), "behind": None})  # noqa: E731
        r.update(rt.snap(100, [me(100), rt.car(2, 0.5)]), st(100), log)
        log.append({"lap": 5, "lap_time_s": 109.34, "clean": True, "pitted": False})
        r.update(rt.snap(101, [me(101), rt.car(2, 0.02 + 0.0003 - 0.001)]), st(101), log)
        for t in range(102, 140):
            r.update(rt.snap(t, [me(t), rt.car(2, 0.5)]), st(t), log)
            gap = [c for c in r.calls if c.tag == "lap"]
            if gap:
                return r, log, me, st, t, gap[0]
        self.fail("the gap call never went")

    def test_a_gap_call_that_went_stale_is_not_said_again(self):
        ev = Events()
        r, log, me, st, t0, call = self.held_gap_call(ev)
        self.assertTrue(str(call).startswith("Gap ahead"))
        r.voice_event(call.cid, "interrupted", "an urgent call came")
        heard = []
        for t in range(t0 + 1, t0 + 45):                    # a car right behind all that time
            r.update(rt.snap(t, [me(t), rt.car(2, me(t).lap_frac - 0.001)]), st(t), log)
            heard += [str(c) for c in r.calls]
        for t in range(t0 + 45, t0 + 60):                   # then the road is clear: too late
            r.update(rt.snap(t, [me(t), rt.car(2, 0.5)]), st(t), log)
            heard += [str(c) for c in r.calls]
        self.assertEqual(heard, [])
        self.assertIn("retry", ev.kinds(call.cid))
        self.assertTrue(any(w in ("too old to say again", "too old") for w in ev.why(call.cid, "dropped")))
        self.assertEqual(r._held, [])

    def test_a_gap_call_no_longer_true_is_not_said_again(self):
        ev = Events()
        r, log, me, st, t0, call = self.held_gap_call(ev)
        r.voice_event(call.cid, "dropped", "stale")
        heard = []
        for t in range(t0 + 1, t0 + 30):                    # the gap has closed to under a second
            r.update(rt.snap(t, [me(t), rt.car(2, 0.5)]), st(t, gap=0.8), log)
            heard += [str(c) for c in r.calls]
        self.assertEqual(heard, [])
        self.assertIn("no longer true", ev.why(call.cid, "dropped"))

    def test_a_lost_gap_call_is_said_again_with_the_gaps_of_then(self):
        ev = Events()
        r, log, me, st, t0, call = self.held_gap_call(ev)
        r.voice_event(call.cid, "interrupted", "an urgent call came")
        heard = []
        for t in range(t0 + 1, t0 + 25):
            r.update(rt.snap(t, [me(t), rt.car(2, 0.5)]), st(t, gap=3.1), log)
            heard += [(t, c) for c in r.calls]
        self.assertEqual(len(heard), 1, heard)
        self.assertEqual(str(heard[0][1]), "Gap ahead 3.1 seconds, gained 3 tenths.")
        self.assertEqual(heard[0][1].cid, call.cid)

    def test_a_lost_warning_is_said_again_only_while_still_current(self):
        for still in (True, False):
            ev = Events()
            r = Radio(log=ev.log)
            r.update(rt.snap(100, [rt.car(1, 0.1)]), rt.state(100), [])
            hot = ["cooking", "cooking", "ok", "ok"]
            r._brake_lap = {"lap": 5, "peak_c": [1050, 1080, 600, 610], "states": list(hot)}
            r._hold("Front brakes very hot, peak 1050, 1080.", 100, 60.0, "brakes",
                    figures={"lap": 5, "states": list(hot)})
            r.update(rt.snap(101, [rt.car(1, 0.11)]), rt.state(101), [])
            (call,) = r.calls
            self.assertEqual(r._brake_warned, tuple(hot))
            r.voice_event(call.cid, "dropped", "an urgent call came")
            if not still:                                    # the next lap's brakes all in the window
                r._brake_lap = {"lap": 6, "peak_c": [700, 710, 600, 610], "states": ["ok"] * 4}
            heard = []
            for t in range(102, 130):
                r.update(rt.snap(t, [rt.car(1, 0.1 + (t - 100) / 1000)]), rt.state(t), [])
                heard += [str(c) for c in r.calls]
                stale = [c.stale_s for c in r.calls]
                if stale:                                    # (brakes: no live figures, but a retry
                    self.assertEqual(stale, [LIVE_STALE_S])  # goes at once or not at all)
            if still:
                self.assertEqual(heard, ["Front brakes very hot, peak 1050, 1080."])
            else:
                self.assertEqual(heard, [])
                self.assertIn("no longer true", ev.why(call.cid, "dropped"))

    def test_the_lap_time_cut_off_at_the_line_is_said_again_while_fresh(self):
        r = Radio()
        r.update(rt.snap(100, [rt.car(1, 0.1)]), rt.state(100), [])
        r.calls = []
        call = r._now_call("Lap 1:49.3.", INFO, radiomod.LAP_TIME_STALE_S, "lap_time", {"lap": 5},
                           keep=radiomod.LAP_TIME_STALE_S, now=100.0)
        self.assertEqual(r.unfinished(), [call.cid])
        r.voice_event(call.cid, "interrupted", "an urgent call came")
        heard = []
        for t in range(101, 130):
            r.update(rt.snap(t, [rt.car(1, 0.1 + (t - 100) / 1000)]), rt.state(t), [])
            heard += [(t, str(c)) for c in r.calls]
        self.assertEqual([w for _t, w in heard], ["Lap 1:49.3."])
        self.assertLessEqual(heard[0][0] - 100, radiomod.LAP_TIME_STALE_S)

    def test_the_track_limits_call_is_as_it_was(self):
        r = Radio()
        r.update(rt.snap(100, [rt.car(1, 0.1)]), rt.state(100), [])
        r._hold("Track limits, 3 of 4.", 100, radiomod.LIMITS_KEEP_S, "limits")
        r.update(rt.snap(101, [rt.car(1, 0.11)]), rt.state(101), [])
        (call,) = r.calls
        self.assertEqual(r.unfinished(), [])                 # said once handed over, as always
        r.voice_event(call.cid, "interrupted", "an urgent call came")
        for t in range(102, 130):
            r.update(rt.snap(t, [rt.car(1, 0.1 + (t - 100) / 1000)]), rt.state(t), [])
            self.assertEqual(r.calls, [])

    def test_a_session_over_forgets_the_calls_with_the_voice(self):
        r = Radio()
        r.update(rt.snap(100, [rt.car(1, 0.1)], temps=TEMPS), rt.state(100), [])
        held_report(r)
        r.update(rt.snap(101, [rt.car(1, 0.11)], temps=TEMPS), rt.state(101), [])
        (call,) = r.calls
        r.forget("session over")
        r.voice_event(call.cid, "interrupted", "an urgent call came")
        r.update(rt.snap(102, [rt.car(1, 0.12)], temps=TEMPS), rt.state(102), [])
        self.assertEqual((r.calls, r._held, r.unfinished()), ([], [], []))

    def test_a_lost_tyre_report_kept_waiting_past_30_s_is_not_said_again(self):
        # The report may wait 300 s for its moment when first made; lost, only RETRY_FRESH_S.
        ev = Events()
        r = Radio(log=ev.log)
        me = lambda t: rt.car(1, 0.1 + (t - 100) * 0.0003)                        # noqa: E731
        r.update(rt.snap(100, [me(100)], temps=TEMPS), rt.state(100), [])
        cid = held_report(r)
        r.update(rt.snap(101, [me(101)], temps=TEMPS), rt.state(101), [])
        (call,) = r.calls
        r.voice_event(call.cid, "interrupted", "an urgent call came")
        heard = []
        end = 102 + int(RETRY_FRESH_S) + 5
        for t in range(102, end):                          # a car right behind all that time
            r.update(rt.snap(t, [me(t), rt.car(2, me(t).lap_frac - 0.001)], temps=TEMPS), rt.state(t), [])
            heard += [str(c) for c in r.calls]
        for t in range(end, end + 20):                     # then the road is clear: too late
            r.update(rt.snap(t, [me(t), rt.car(2, 0.6)], temps=TEMPS), rt.state(t), [])
            heard += [str(c) for c in r.calls]
        self.assertEqual(heard, [])
        self.assertEqual(ev.kinds(cid).count("retry"), 1)
        self.assertEqual(ev.why(cid, "dropped"), ["too old to say again"])
        self.assertEqual(r._held, [])

    def test_a_lost_temperature_warning_is_said_again_only_while_each_tyre_is_still_out_that_way(self):
        hot = ["ok", "hot", "ok", "ok"]
        for live, want in (([80.0, 100.0, 80.0, 80.0], ["Tyre temperatures. Front right hot, 100."]),
                           ([80.0, 50.0, 80.0, 80.0], []),      # cold now: "hot, 50" would be wrong
                           ([80.0, 85.0, 80.0, 80.0], [])):     # back in the window
            ev = Events()
            r = Radio(log=ev.log)
            r.update(rt.snap(100, [rt.car(1, 0.1)], temps=live), rt.state(100), [])
            r._hold(r._warn_builder([80.0, 100.0, 80.0, 80.0], hot), 100, radiomod.TEMP_WARN_KEEP_S, "tyre_temps")
            cid = r._held[-1].cid
            r.update(rt.snap(101, [rt.car(1, 0.101)], temps=live), rt.state(101), [])
            self.assertEqual([c.cid for c in r.calls], [cid], live)
            r.voice_event(cid, "interrupted", "an urgent call came")
            heard = []
            for t in range(102, 130):
                r.update(rt.snap(t, [rt.car(1, 0.1 + (t - 100) / 1000)], temps=live), rt.state(t), [])
                heard += [str(c) for c in r.calls]
            self.assertEqual(heard, want, live)
            if not want:
                self.assertIn("no longer true", ev.why(cid, "dropped"))

    def test_a_call_held_back_then_lost_has_what_its_second_hand_over_changed_undone(self):
        # Handed over, held back for an urgent pit call, handed over again a moment later and then cut
        # off: what the second hand-over counted as said (the gaps' time, here) is undone.
        ev = Events()
        r, log, me, st, t0, call = RadioLostTests.held_gap_call(self, ev)
        self.assertTrue(r.hold_back("a pit call goes first"))
        was = r._gaps_said_at
        again = []
        for t in range(t0 + 1, t0 + 10):
            r.update(rt.snap(t, [me(t), rt.car(2, 0.5)]), st(t), log)
            again = [c for c in r.calls if c.cid == call.cid]
            if again:
                break
        self.assertTrue(again)
        self.assertNotEqual(r._gaps_said_at, was)
        r.voice_event(call.cid, "interrupted", "an urgent call came")
        r.update(rt.snap(t + 1, [me(t + 1), rt.car(2, 0.5)]), st(t + 1), log, voice_free=False)
        self.assertEqual(r._gaps_said_at, was)
        self.assertIn("retry", ev.kinds(call.cid))


def rain_state(t, raining=True):
    st = make_state(t=t, stop_lap=None)
    st["weather"] = {"raining": raining, "episodes": {"rain": 1}}
    return st


class PitCallsLostTests(unittest.TestCase):
    def test_a_rain_call_cut_off_is_said_again_once_the_voice_is_free(self):
        ev = Events()
        pc = PitCalls(log=ev.log)
        (call,) = pc.update(rain_state(100.0))
        self.assertEqual(str(call), "Rain starting.")
        self.assertEqual(pc.unfinished(), [call.cid])
        pc.voice_event(call.cid, "interrupted", "an urgent call came")
        self.assertEqual(pc.update(rain_state(101.0), voice_free=False), [])     # the urgent call is said
        self.assertIn("retry", ev.kinds(call.cid))
        (again,) = pc.update(rain_state(105.0))
        self.assertEqual((str(again), again.cid), ("Rain starting.", call.cid))
        pc.voice_event(again.cid, "done")
        self.assertEqual(pc.update(rain_state(106.0)), [])
        self.assertEqual(pc.unfinished(), [])

    def test_one_retry_at_most(self):
        ev = Events()
        pc = PitCalls(log=ev.log)
        heard = []
        for t in range(100, 140):
            for c in pc.update(rain_state(float(t))):
                heard.append(str(c))
                pc.voice_event(c.cid, "dropped", "an urgent call came")
        self.assertEqual(heard, ["Rain starting.", "Rain starting."])
        cid = next(r["id"] for r in ev.rows if r["event"] == "made")
        self.assertEqual(ev.why(cid, "dropped"), ["lost again: dropped (an urgent call came); said again once at most"])

    def test_a_lost_call_too_old_or_no_longer_true_is_dropped(self):
        ev = Events()
        pc = PitCalls(log=ev.log)
        (call,) = pc.update(rain_state(100.0))
        pc.voice_event(call.cid, "interrupted", "an urgent call came")
        for t in range(101, 100 + int(RETRY_FRESH_S) + 3):     # the voice busy all that time
            self.assertEqual(pc.update(rain_state(float(t)), voice_free=False), [])
        self.assertEqual(pc.update(rain_state(140.0)), [])
        self.assertIn("too old to say again", ev.why(call.cid, "dropped"))
        # No longer raining when the voice is free: not said either.
        ev = Events()
        pc = PitCalls(log=ev.log)
        (call,) = pc.update(rain_state(100.0))
        pc.voice_event(call.cid, "dropped", "stale")
        self.assertEqual(pc.update(rain_state(101.0, raining=False)), [])
        self.assertEqual(pc.update(rain_state(102.0)), [])
        self.assertIn("no longer true or too late", ev.why(call.cid, "dropped"))

    def test_the_recheck_answer_cut_off_is_said_again(self):
        # Claude's re-check answer is latched until the voice has said it to the end, so a cut-off
        # one goes again (once, with its number); said to the end, the latch goes.
        ev = Events()
        pc = PitCalls(gap_calls=False, sector_calls=False, log=ev.log)
        plans = [{"id": "A", "key": "long"}, {"id": "B", "key": "now"}]
        claude = {"recommended": "B", "source": "claude", "incident": 1, "checked_incident": 1}
        calc = {"recommended": "A", "source": "calculated", "checked_incident": 1}
        inc = {"n": 1, "kind": "spin", "open": False}
        heard, lost = [], False
        for t in range(100, 160):
            st = pit_only(t, plans=plans, guide={"key": "long"}, incident=inc, call=claude if t == 100 else calc)
            for c in pc.update(st):
                heard.append((str(c), c.cid))
                pc.voice_event(c.cid, "done" if lost else "interrupted", None if lost else "an urgent call came")
                lost = True
        words = "Plans re-checked after the spin. Claude now suggests plan B."
        self.assertEqual([w for w, _cid in heard], [words, words])
        self.assertEqual(heard[0][1], heard[1][1])
        self.assertEqual(ev.kinds(heard[0][1]).count("retry"), 1)
        self.assertIsNone(pc._recheck)
        self.assertEqual(pc.unfinished(), [])

    def test_said_to_the_end_or_not_lost_is_not_said_again(self):
        for status, why in (("done", None), ("dropped", "a newer call came"), ("dropped", "session over")):
            pc = PitCalls()
            (call,) = pc.update(rain_state(100.0))
            pc.voice_event(call.cid, status, why)
            self.assertEqual(pc.update(rain_state(101.0)), [], (status, why))
            self.assertEqual(pc.unfinished(), [])
        # Another session's line with the same number: not this session's call.
        pc = PitCalls()
        (call,) = pc.update(rain_state(100.0))
        pc.voice_event(call.cid, "interrupted", "an urgent call came", ours=False)
        self.assertEqual(pc.update(rain_state(101.0)), [])


class TrafficLostTests(unittest.TestCase):
    def test_the_blue_flag_dropped_twice_is_said_again_only_once(self):
        ev = Events()
        tr = Traffic()
        tr.log = ev.log
        cars = [tcar(1, "GT3", 0.5, 120.0)]
        heard = []
        for i in range(6):
            tr.update(tsnap(100 + i, cars, blue_flag=True))
            for c in tr.calls:
                c.cid = 10 + i
                heard.append((c.cid, str(c), c.retry))
                tr.voice_event(c.cid, "dropped", "stale")
        self.assertEqual(heard, [(10, "Blue flag.", False), (11, "Blue flag.", True)])
        self.assertEqual(ev.why(10, "retry"), ["dropped (stale)"])
        self.assertEqual(ev.why(11, "dropped"), ["lost again: dropped (stale); said again once at most"])


class WiringTests(unittest.TestCase):
    def test_the_app_passes_the_voice_reports_of_this_session_to_the_radio_and_pit_calls(self):
        got = {"radio": [], "calls": [], "traffic": []}
        log = RadioLog()
        log._write = lambda row: None
        app = SimpleNamespace(
            radio_log=log,
            radio=SimpleNamespace(voice_event=lambda cid, st, why=None: got["radio"].append((cid, st, why))),
            calls=SimpleNamespace(voice_event=lambda cid, st, why=None, ours=True: got["calls"].append(
                (cid, st, why, ours))),
            traffic=SimpleNamespace(voice_event=lambda cid, st, why=None: got["traffic"].append((cid, st, why))))
        App._voice_event(app, Line("Rain starting.", False, 0.0, cid=7, owner=log), "interrupted",
                         {"why": "an urgent call came", "voice": "windows"})
        App._voice_event(app, Line("Gap.", False, 0.0, cid=8, owner=RadioLog()), "dropped", {"why": "stale"})
        self.assertEqual(got["radio"], [(7, "interrupted", "an urgent call came")])
        self.assertEqual(got["calls"], [(7, "interrupted", "an urgent call came", True), (8, "dropped", "stale", False)])
        self.assertEqual(got["traffic"], [])                 # (dropped only, and only this session's)


class RadioLogToolTests(unittest.TestCase):
    def test_a_call_said_after_a_retry(self):
        base = {"wall": "2026-12-16T21:03:04.123", "t": 1.0, "lap": 3, "frac": 0.5, "id": 4}
        rows = [dict(base, event="made", words="Rain starting.", src="pit", tag="rain"),
                dict(base, event="queued"), dict(base, event="started"),
                dict(base, event="cut", why="an urgent call came"),
                dict(base, event="retry", why="cut off (an urgent call came)")]
        pending = radio_log.summarise({"id": 4, "events": list(rows)})
        self.assertEqual(pending["outcome"], "waiting after a retry")
        self.assertFalse(pending["said"])
        rows += [dict(base, event="queued"), dict(base, event="started"), dict(base, event="finished")]
        done = radio_log.summarise({"id": 4, "events": rows})
        self.assertEqual(done["outcome"], "said after a retry")
        self.assertTrue(done["said"])


if __name__ == "__main__":
    unittest.main()
