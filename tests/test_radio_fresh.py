"""Calls worded when they are said, never said late, and the radio log (radio.py, pitcalls.py,
voice.py, radiolog.py, tools/radio_log.py).

A held call keeps the facts of its moment (the lap, what a slide took, which tyre went under which
step) but reads every live figure (gaps, tread, temperatures) again as it is said; one no longer
true is dropped. Info calls go to the voice only when it is free, and a call with live figures
waits at most voice.LIVE_STALE_S in its queue."""
import io
import json
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import radio_log  # noqa: E402
import test_radio as rt  # noqa: E402

from race_engineer.pitcalls import PitCalls  # noqa: E402
from race_engineer.radio import LAP_VARIANTS, Radio  # noqa: E402
from race_engineer.radiolog import RadioLog  # noqa: E402
from race_engineer.voice import INFO, LIVE_STALE_S, URGENT, Announcer, Line, PiperVoice, Speaker  # noqa: E402

AHEAD = {"number": "7", "gap_s": 2.43, "laps_apart": 0, "closing_s_per_lap": 0.31, "in_pit": False}


class Events:
    """A RadioLog that keeps what it would write, in memory."""

    def __init__(self):
        self.log = RadioLog()
        self.rows = []
        self.log._write = self.rows.append

    def kinds(self, cid=None):
        return [r["event"] for r in self.rows if cid is None or r["id"] == cid]


def gap_state(t, gap, number="7"):
    st = rt.state(t, rivals={"ahead": dict(AHEAD, gap_s=gap, number=number), "behind": None})
    return st


class FreshWordsTests(unittest.TestCase):
    def held_gap_call(self, ev=None):
        """The line crossed with a car right behind (the rest of the lap call, the gaps, is held)."""
        r = Radio(log=ev.log if ev else None)
        r._lap_variant = LAP_VARIANTS.index("gaps")
        log = [{"lap": n, "lap_time_s": 110.0, "clean": True, "pitted": False} for n in range(1, 5)]
        me = lambda t: rt.car(1, 0.02 + (t - 100) * 0.0003)                       # noqa: E731
        r.update(rt.snap(100, [me(100), rt.car(2, 0.5)]), gap_state(100, 2.43), log)
        log.append({"lap": 5, "lap_time_s": 109.34, "clean": True, "pitted": False})
        r.update(rt.snap(101, [me(101), rt.car(2, 0.02 + 0.0003 - 0.001)]), gap_state(101, 2.43), log)
        self.assertEqual(rt.said(r), ["Lap 1:49.3, best lap."])
        self.assertEqual([h.tag for h in r._held], ["lap"])
        return r, log, me

    def test_a_held_gap_call_says_the_gaps_of_the_moment_it_goes(self):
        ev = Events()
        r, log, me = self.held_gap_call(ev)
        heard = []
        for t in range(102, 140):                            # the car behind gone; the gap has grown
            r.update(rt.snap(t, [me(t), rt.car(2, 0.5)]), gap_state(t, 2.43 + (t - 101) * 0.05), log)
            heard += [(t, str(c), c.stale_s) for c in r.calls]
        self.assertEqual(len(heard), 1, heard)
        t, words, stale = heard[0]
        self.assertEqual(words, f"Gap ahead {2.43 + (t - 101) * 0.05:.1f} seconds, gained 3 tenths.")
        self.assertNotEqual(words, "Gap ahead 2.4 seconds, gained 3 tenths.")      # not the line's gap
        self.assertEqual(stale, LIVE_STALE_S)
        made = next(x for x in ev.rows if x["event"] == "made" and x.get("tag") == "lap")
        self.assertEqual(made["words"], "Gap ahead 2.4 seconds, gained 3 tenths.")
        self.assertEqual(made["figures"]["gaps"]["ahead"]["gap_s"], 2.43)
        reworded = next(x for x in ev.rows if x["event"] == "reworded")
        self.assertEqual((reworded["id"], reworded["words"]), (made["id"], words))
        self.assertIn("car close", [x.get("why") for x in ev.rows if x["event"] == "held" and x["id"] == made["id"]])

    def test_dropped_when_the_gap_is_no_longer_worth_saying(self):
        for st in (lambda t: gap_state(t, 0.8),                   # closed to under a second
                   lambda t: gap_state(t, 2.5, number="9")):      # another car ahead now
            ev = Events()
            r, log, me = self.held_gap_call(ev)
            heard = []
            for t in range(102, 140):
                r.update(rt.snap(t, [me(t), rt.car(2, 0.5)]), st(t), log)
                heard += rt.said(r)
            self.assertEqual(heard, [])
            self.assertEqual(r._held, [])
            self.assertIn("no longer true", [x.get("why") for x in ev.rows if x["event"] == "dropped"])

    def test_a_held_wear_call_says_the_tread_of_the_moment_it_goes(self):
        r = Radio()
        r.update(rt.snap(100, [rt.car(1, 0.1)]), rt.state(100), [])
        r._wear([75, 82, 69.5, 79], 100, 10)                  # at the line: the rear left under 70
        self.assertEqual(r._held[-1][0], "Rear left tread down to 69 percent. Front left down to 75. "
                                         "Rear right down to 79. Front right 82.")
        r._busy_until = 200.0                                 # a close fight for a while
        live = [73.1, 80.4, 67.2, 77.2]
        for t in range(101, 230):
            st = rt.state(t)
            st["tyres"]["tread_pct"] = live
            r.update(rt.snap(t, [rt.car(1, 0.1 + (t - 100) / 1000)], tread=live), st, [])
            if r.calls:
                break
        self.assertEqual(rt.said(r), ["Rear left tread down to 67 percent. Front left down to 73. "
                                      "Rear right down to 77. Front right 80."])
        self.assertGreaterEqual(t, 200)

    def test_a_held_tyre_call_on_new_tyres_is_dropped(self):
        ev = Events()
        r = Radio(log=ev.log)
        r.update(rt.snap(100, [rt.car(1, 0.1)]), rt.state(100), [])
        r._wear([75, 82, 69.5, 79], 100, 10)
        st = rt.state(101)
        st["tyres"]["tread_pct"] = [99, 99, 99, 99]           # changed (the pit exit missed)
        r.update(rt.snap(101, [rt.car(1, 0.11)], tread=[99] * 4), st, [])
        self.assertEqual(rt.said(r), [])
        self.assertEqual(ev.kinds()[-1], "dropped")

    def test_the_window_call_only_while_all_four_are_in_it(self):
        r = Radio()
        r.update(rt.snap(100, [rt.car(1, 0.1)], temps=[80] * 4, optimal=[85] * 4), rt.state(100), [])
        r._hold(r._window_builder([90] * 4, [80] * 4), 100, 300, "tyres")
        # (the lap's peak: a tyre that goes over 95 is out of the window for the rest of the lap)
        r.update(rt.snap(101, [rt.car(1, 0.11)], temps=[80, 80, 100, 80], optimal=[85] * 4), rt.state(101), [])
        self.assertFalse([w for w in rt.said(r) if w.startswith("Tyres are in the window")])
        self.assertEqual(r._held, [])

    def test_temperature_back_within_five_degrees_is_dropped_unsaid(self):
        r, heard = Radio(), []
        r.update(rt.snap(100, [rt.car(1, 0.1)], track=30, air=20), rt.state(100), [])
        r._busy_until = 150.0
        for t, track in ((101, 23), (120, 26), (160, 26)):
            r.update(rt.snap(t, [rt.car(1, 0.1 + (t - 100) / 1000)], track=track, air=19), rt.state(t), [])
            heard += rt.said(r)
        self.assertEqual(heard, [])


class VoiceFreeTests(unittest.TestCase):
    def test_radio_info_waits_for_the_voice(self):
        ev = Events()
        r = Radio(log=ev.log)
        r.update(rt.snap(100, [rt.car(1, 0.1)]), rt.state(100), [])
        r._hold("Car #7 is out.", 100, 180)
        for t in range(101, 106):
            r.update(rt.snap(t, [rt.car(1, 0.1 + (t - 100) / 100)]), rt.state(t), [], voice_free=False)
            self.assertEqual(rt.said(r), [])
        self.assertEqual([x.get("why") for x in ev.rows if x["event"] == "held"], ["voice busy"])    # once
        r.update(rt.snap(106, [rt.car(1, 0.16)]), rt.state(106), [], voice_free=True)
        self.assertEqual(rt.said(r), ["Car #7 is out."])

    def pit_state(self, t, gap):
        st = gap_state(t, gap)
        st.update(player=dict(st["player"], lap=6), cars=[{"id": 1, "frac": 0.1, "pit_stops": 0}],
                  radio={"busy": False}, session=dict(st["session"], elapsed_s=t))
        return st

    def test_the_pit_calls_gap_waits_for_the_voice_and_says_the_gaps_then(self):
        ev = Events()
        pc = PitCalls(gap_calls=True, log=ev.log)
        st = self.pit_state(100, 2.4)
        st["player"]["lap"] = 5
        pc.update(st)                                         # lap 5 seen
        out = []
        for t in range(101, 110):
            st = self.pit_state(t, 2.4 + (t - 101) * 0.3)
            out += [(t, str(c), c.stale_s) for c in pc.update(st, voice_free=t >= 108)]
        self.assertEqual(out, [(108, "Gap ahead 4.5 seconds.", LIVE_STALE_S)])
        made = next(x for x in ev.rows if x["event"] == "made")
        self.assertEqual(made["words"], "Gap ahead 2.4 seconds.")
        self.assertIn("voice busy", [x.get("why") for x in ev.rows if x["event"] == "held"])
        self.assertEqual(next(x for x in ev.rows if x["event"] == "reworded")["words"], "Gap ahead 4.5 seconds.")

    def test_a_live_call_waiting_behind_speech_is_dropped_not_said_late(self):
        clock = [1000.0]
        events = []

        class Player:
            until = 0.0

            def prepare(self, line):
                return line

            def start(self, line):
                self.until = clock[0] + len(line.text.split())

            def busy(self):
                return clock[0] < self.until

            def stop(self):
                self.until = 0.0

        ann = Announcer(Player(), clock=lambda: clock[0], thread=False,
                        on_event=lambda line, status, info: events.append((line.text, status, info.get("why"))))
        ann.add(Line("box this lap fuel sixty litres new tyres", True, clock[0]))
        ann.pump()                                                    # 7 s of urgent speech
        ann.add(Line("gap ahead four seconds", False, clock[0], stale_s=LIVE_STALE_S))
        while clock[0] < 1010:
            clock[0] += 0.25
            ann.pump()
        self.assertIn(("gap ahead four seconds", "dropped", "stale"), events)
        self.assertNotIn(("gap ahead four seconds", "playing", None), events)

    def test_speaker_free(self):
        class Win:
            available = True

            def __init__(self):
                self.until = 0.0

            def set_speed(self, s):
                pass

            def prepare(self, line):
                return line

            def start(self, line):
                self.until = time.monotonic() + 0.3

            def busy(self):
                return time.monotonic() < self.until

            def stop(self):
                self.until = 0.0

        sp = Speaker(on=True, windows=Win(), piper=PiperVoice(None))
        self.assertTrue(sp.free())
        sp.say("Box this lap.")
        self.assertFalse(sp.free())
        end = time.monotonic() + 5
        while not sp.free() and time.monotonic() < end:
            time.sleep(0.02)
        self.assertTrue(sp.free())
        sp.close()


class RadioLogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def rows(self, path):
        return [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]

    def test_the_voice_events_with_the_data_age(self):
        class Win:
            available = True
            until = 0.0

            def set_speed(self, s):
                pass

            def prepare(self, line):
                return line

            def start(self, line):
                self.until = time.monotonic() + 0.1

            def busy(self):
                return time.monotonic() < self.until

            def stop(self):
                self.until = 0.0

        log = RadioLog()
        path = self.dir / "test" / "20261216-210304-radio.jsonl"
        log.live(lambda: (path, {"track": "Test", "lap_log": "20261216-210304.jsonl"}))
        log.at(1234.5, 7, 0.25)
        sp = Speaker(on=True, windows=Win(), piper=PiperVoice(None))
        sp.on_event = log.voice_event
        cid = log.new_id()
        log.event("made", cid, src="radio", tag="lap", words="Gap ahead 2.4 seconds.", figures={"gap_s": 2.4})
        log.event("held", cid, why="not on a straight")
        sp.say("Gap ahead 2.4 seconds.", urgent=False, stale_s=LIVE_STALE_S, cid=cid, worded_at=time.time() - 1.5)
        end = time.monotonic() + 5
        while not sp.free() and time.monotonic() < end:
            time.sleep(0.02)
        time.sleep(0.1)
        sp.say("Box this lap.", urgent=True)                  # no call id: not this log's
        sp.close()
        log.close()
        rows = self.rows(path)
        self.assertEqual(rows[0]["type"], "session")
        self.assertEqual(rows[0]["lap_log"], "20261216-210304.jsonl")
        mine = [r for r in rows[1:] if r["id"] == cid]
        self.assertEqual([r["event"] for r in mine], ["made", "held", "queued", "started", "finished"])
        started = mine[3]
        self.assertEqual((started["voice"], started["t"], started["lap"], started["frac"]), ("windows", 1234.5, 7, 0.25))
        self.assertGreaterEqual(started["data_age_s"], 1.5)
        self.assertLess(started["data_age_s"], 4.0)
        self.assertEqual(mine[2]["stale_s"], LIVE_STALE_S)
        for r in rows[1:]:
            self.assertRegex(r["wall"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}$")
        self.assertEqual(rows[-1]["event"], "end")

    def test_nothing_without_a_session(self):
        log = RadioLog()
        cid = log.new_id()
        log.event("made", cid, words="Box this lap.")
        log.close()
        self.assertIsNone(log.path)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_a_write_error_never_raises(self):
        blocker = self.dir / "a-file"
        blocker.write_text("x")
        log = RadioLog()
        log.live(lambda: (blocker / "sub" / "x-radio.jsonl", {}))     # cannot be made
        log.event("made", log.new_id(), words="Box this lap.")
        log.event("queued", 1)

        class Full:
            def write(self, text):
                raise OSError(28, "No space left on device")

            def close(self):
                raise OSError(28, "No space left on device")

        log2 = RadioLog()
        log2._file = Full()
        log2.event("made", log2.new_id(), words="Box this lap.")
        log2.close()
        log3 = RadioLog()
        log3.live(lambda: 1 / 0)
        log3.event("made", log3.new_id(), words="Box this lap.")

    def test_the_app_pairs_it_with_the_lap_log(self):
        from race_engineer.server import App
        from race_engineer.simulator import Simulator
        from race_engineer.strategist import Strategist
        app = App(lambda: Simulator(race_minutes=20, speed=1000), log_dir=str(self.dir), use_claude=False,
                  strategist=Strategist(enabled=False), voice=False)
        for _ in range(6000):
            snap = app.source.poll()
            st = app.engineer.update(snap)
            app._log_where(snap, st)
            st["radio"] = app.radio.update(snap, st, app.engineer.lap_log, voice_free=app.speaker.free())
            for c in app.calls.update(st, voice_free=app.speaker.free()):
                app._say(c, src="pit", urgent=c.urgent, stale_s=c.stale_s)
            for c in app.radio.calls:
                app._say(c, src="radio", urgent=False, priority=c.priority, stale_s=c.stale_s, tag=c.tag)
            if app.engineer._log_file is not None and app.engineer._log_file.exists():
                break
        lap_log = app.engineer._log_file
        self.assertIsNotNone(lap_log)
        radio = app.radio_log.path
        self.assertIsNotNone(radio)
        self.assertEqual(radio.parent, lap_log.parent)
        self.assertEqual(radio.name, lap_log.stem + "-radio.jsonl")
        app.radio_log.close()
        rows = self.rows(radio)
        self.assertEqual(rows[0]["lap_log"], lap_log.name)
        kinds = {r["event"] for r in rows[1:]}
        self.assertTrue({"made", "dropped"} <= kinds, kinds)
        self.assertIn("voice off", {r.get("why") for r in rows})          # the demo with the voice off
        self.assertTrue(any(r.get("src") == "radio" and r["event"] == "made" for r in rows))
        # The review page and the plans read lap logs only: the radio log is not one of them.
        from race_engineer import history
        self.assertEqual([s["file"] for t in history.overview(self.dir) for s in t["sessions"]], [lap_log.name])


class ToolTests(unittest.TestCase):
    def test_the_tool_on_a_sample(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "20261216-210304-radio.jsonl"
        w = lambda s: f"2026-12-16T21:03:{s:06.3f}"                 # noqa: E731
        rows = [{"type": "session", "track": "Test", "lap_log": "20261216-210304.jsonl", "started": "x"},
                {"wall": w(1), "t": 100, "lap": 5, "frac": 0.0, "id": 1, "event": "made", "src": "radio",
                 "tag": "lap", "words": "Gap ahead 2.4 seconds.", "priority": INFO},
                {"wall": w(2), "t": 101, "lap": 5, "frac": 0.01, "id": 1, "event": "held", "why": "car close"},
                {"wall": w(9), "t": 108, "lap": 5, "frac": 0.08, "id": 1, "event": "reworded",
                 "words": "Gap ahead 3.0 seconds."},
                {"wall": w(9.1), "t": 108, "lap": 5, "frac": 0.08, "id": 1, "event": "queued", "voice": "piper"},
                {"wall": w(9.6), "t": 108, "lap": 5, "frac": 0.08, "id": 1, "event": "started", "voice": "piper",
                 "data_age_s": 0.6},
                {"wall": w(11), "t": 110, "lap": 5, "frac": 0.1, "id": 1, "event": "finished"},
                {"wall": w(12), "t": 111, "lap": 5, "frac": 0.11, "id": 2, "event": "made", "src": "pit",
                 "words": "Box this lap.", "priority": URGENT},
                {"wall": w(12.1), "t": 111, "lap": 5, "frac": 0.11, "id": 2, "event": "queued", "voice": "piper"},
                {"wall": w(15.5), "t": 114, "lap": 5, "frac": 0.14, "id": 2, "event": "started", "voice": "windows",
                 "data_age_s": 3.5},
                {"wall": w(17), "t": 116, "lap": 5, "frac": 0.16, "id": 2, "event": "finished"},
                {"wall": w(20), "t": 119, "lap": 5, "frac": 0.2, "id": 3, "event": "made", "src": "radio",
                 "words": "Tyre report."},
                {"wall": w(50), "t": 150, "lap": 5, "frac": 0.5, "id": 3, "event": "dropped", "why": "too old"},
                "not json"]
        path.write_text("\n".join(r if isinstance(r, str) else json.dumps(r) for r in rows) + "\n{\"half", encoding="utf-8")
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(radio_log.main([str(path), "--all"]), 0)
        text = out.getvalue()
        self.assertIn("Gap ahead 3.0 seconds.", text)                  # the words as said
        self.assertIn("8.1s", text)
        self.assertIn("dropped (too old)", text)
        self.assertIn("Calls: 3. Said: 2. Dropped: 1.", text)
        self.assertIn("dropped, too old: 1", text)
        self.assertIn("Data age when said: median", text)
        self.assertIn("largest 3.5 s", text)
        out = io.StringIO()
        with redirect_stdout(out):
            radio_log.main([str(path)])                                # --late 2 by default
        listed = [x for x in out.getvalue().splitlines() if x.startswith("lap ")]
        self.assertEqual(len(listed), 1)
        self.assertIn("Box this lap.", listed[0])



# -- one call at a time across an urgent call; the review's findings ------------------------------

def pit_only(t, **kw):
    st = {"session": {"elapsed_s": t, "race": True, "finished": False},
          "player": {"id": 1, "lap": 6, "laps_done": 5, "in_pit": False, "finished": False},
          "cars": [{"id": 1, "frac": 0.4, "pit_stops": 0}], "next_stop": {}, "tyres": {},
          "radio": {"busy": False}}
    st.update(kw)
    return st


class _End(BaseException):
    pass


class UrgentFirstTests(unittest.TestCase):
    def test_an_info_call_waits_for_the_update_after_an_urgent_call(self):
        # The tyre warning goes at 103 (once settled); the rain call is not handed over with it (it
        # would wait behind it and be dropped as stale): it goes on the next update.
        ev = Events()
        pc = PitCalls(gap_calls=False, sector_calls=False, log=ev.log)
        out = []
        for t in range(100, 106):
            st = pit_only(t, tyres={"laps_left": 1.5, "worst_wheel": "RL", "sets_used": 1},
                          weather={"raining": True, "episodes": {"rain": 1}})
            out += [(t, str(c), c.urgent) for c in pc.update(st)]
        self.assertEqual(out, [(103, "Tyre warning. The rear left is nearly at the wear limit.", True),
                               (104, "Rain starting.", False)])
        rain = next(x["id"] for x in ev.rows if x["event"] == "made" and x.get("tag") == "rain")
        self.assertIn("a pit call goes first", [x.get("why") for x in ev.rows if x["id"] == rain])

    def held_wear(self, ev):
        r = Radio(log=ev.log)
        r.update(rt.snap(100, [rt.car(1, 0.1)]), rt.state(100), [])
        r._wear([75, 82, 69.5, 79], 100, 10)
        return r

    def test_hold_back_puts_the_call_back_and_undoes_what_saying_it_changed(self):
        ev = Events()
        r = self.held_wear(ev)
        before = (set(r._wear_said), set(r._wear_pending), r._quiet_until)
        st = rt.state(101)
        st["tyres"]["tread_pct"] = [75, 82, 69.5, 79]
        r.update(rt.snap(101, [rt.car(1, 0.11)], tread=[75, 82, 69.5, 79]), st, [])
        self.assertEqual([c.tag for c in r.calls], ["wear"])
        self.assertNotEqual(set(r._wear_said), before[0])          # said: its steps count as said
        self.assertTrue(r.hold_back("a pit call goes first"))
        self.assertEqual(r.calls, [])
        self.assertEqual((set(r._wear_said), set(r._wear_pending), r._quiet_until), before)
        self.assertEqual([h.tag for h in r._held], ["wear"])
        self.assertEqual(r.state["held"], 1)
        self.assertFalse(r.hold_back("again"))                       # nothing handed over now
        # The next free update: said, worded again from the tread of then.
        st = rt.state(102)
        st["tyres"]["tread_pct"] = [74, 81, 68.2, 78]
        r.update(rt.snap(102, [rt.car(1, 0.12)], tread=[74, 81, 68.2, 78]), st, [])
        self.assertEqual(rt.said(r), ["Rear left tread down to 68 percent. Front left down to 74. "
                                      "Rear right down to 78. Front right 81."])
        cid = next(x["id"] for x in ev.rows if x["event"] == "made")
        self.assertIn("a pit call goes first", [x.get("why") for x in ev.rows if x["id"] == cid])

    def test_spacing_runs_from_an_info_call_to_its_end_and_the_pause_after(self):
        # Radio.spacing: what the server hands the slower classes ahead call (traffic.py).
        from race_engineer.radio import SPACING_S, speech_s
        r = Radio()
        self.assertFalse(r.spacing())                                  # no update yet
        r.update(rt.snap(100, [rt.car(1, 0.1)]), rt.state(100), [])
        self.assertFalse(r.spacing())
        r.spoke("GT3 ahead, 3 seconds.")
        end = 100 + speech_s("GT3 ahead, 3 seconds.") + SPACING_S
        self.assertTrue(r.spacing())
        self.assertTrue(r.spacing(end - 0.1))
        self.assertFalse(r.spacing(end + 0.1))

    def app(self, radio_calls, pit_calls, traffic_calls=(), traffic_priority=None, radio_spacing=None):
        from race_engineer.server import App
        from race_engineer.simulator import Simulator
        from race_engineer.voice import TRAFFIC
        from race_engineer.radio import RadioCall
        from race_engineer.traffic import TrafficCall
        sim, heard, seen = Simulator(race_minutes=30, seed=3), [], {}

        class Source:
            n = 0

            def poll(self):
                self.n += 1
                if self.n > 2:
                    raise _End
                sim.step(2.0)
                return sim.snapshot()

            def track_outline(self):
                return sim.track_outline()

        class FakeRadio:
            held_back = []

            def __init__(self):
                self.calls = []

            def note_laps(self, snap):
                pass

            def update(self, snap, state, log, voice_free=True):
                seen["radio_free"] = voice_free
                self.calls = [RadioCall(w, INFO, LIVE_STALE_S, "wear") for w in radio_calls] if voice_free else []
                return {"busy": False}

            def hold_back(self, why):
                self.held_back.append(why)
                had, self.calls = bool(self.calls), []
                return had

            def spoke(self, words, now=None):
                seen.setdefault("spoken", []).append(str(words))

            def forget(self, why):
                pass

        if radio_spacing is not None:              # the radio's pause after its last info call
            FakeRadio.spacing = lambda self, now=None: seen.setdefault("spacing_at", now) is not None and radio_spacing

        class FakeCalls:
            def update(self, state, voice_free=True, speaker_free=None):
                seen["pit_free"] = voice_free
                return list(pit_calls)

            def forget(self, why):
                pass

        class FakeTraffic:
            calls = []

            def update(self, snap, state, profile, voice_free=True, info_spaced=False, urgent_busy=False):
                seen["traffic_free"], seen["traffic_spaced"] = voice_free, info_spaced
                seen["traffic_urgent_busy"] = urgent_busy
                self.calls = [TrafficCall(w, 3.0, "traffic", priority=TRAFFIC if traffic_priority is None else traffic_priority)
                              for w in traffic_calls]
                return {}

            def hold_back(self, why):
                seen.setdefault("traffic_held_back", []).append(why)
                had, self.calls = bool(self.calls), [c for c in self.calls if c.priority != INFO]
                return had

            def phrases(self):
                return []

        class Ear(Speaker):
            def __init__(self):
                super().__init__(on=False, piper=PiperVoice(None))

            def say(self, text, urgent=True, even_if_off=False, **kw):
                heard.append((str(text), urgent))
                return True

            def free(self):
                return True

        app = App(Source, log_dir=None, use_claude=False, hz=1000.0)
        self.addCleanup(app.close)
        app.speaker, app.radio, app.calls, app.traffic = Ear(), FakeRadio(), FakeCalls(), FakeTraffic()
        with self.assertRaises(_End):
            app.run_forever()
        return heard, app.radio.held_back, seen, TRAFFIC

    def test_the_app_holds_the_radio_back_when_an_urgent_pit_call_goes(self):
        from race_engineer.pitcalls import Call
        heard, held_back, seen, _ = self.app(["Rear left tread down to 69 percent."], [Call("Box this lap.")])
        self.assertEqual(heard, [("Box this lap.", True)])
        self.assertEqual(held_back, ["a pit call goes first"])
        heard, held_back, seen, _ = self.app(["Rear left tread down to 69 percent."], [])
        self.assertEqual(heard, [("Rear left tread down to 69 percent.", False)])
        self.assertEqual(held_back, [])

    def test_no_info_call_in_the_same_update_as_a_traffic_call(self):
        heard, held_back, seen, _ = self.app(["Rear left tread down to 69 percent."], [], ["Hypercar, 2 seconds."])
        self.assertEqual(heard, [("Hypercar, 2 seconds.", False)])
        self.assertEqual((seen["radio_free"], seen["pit_free"]), (False, False))

    def test_the_slower_cars_call_is_told_the_voice_and_spaces_the_radio(self):
        # The traffic calls are told whether the voice is free (the slower classes ahead are made
        # only then), and one at the info level counts for the radio's spacing (Radio.spoke); a
        # faster car's call (the traffic level) does not.
        heard, _held, seen, _ = self.app([], [], ["GT3 ahead, 3 seconds."], traffic_priority=INFO)
        self.assertEqual(heard, [("GT3 ahead, 3 seconds.", False)])
        self.assertIs(seen["traffic_free"], True)
        self.assertEqual(seen.get("spoken"), ["GT3 ahead, 3 seconds."])
        heard, _held, seen, _ = self.app([], [], ["Hypercar, 2 seconds."])
        self.assertEqual(heard, [("Hypercar, 2 seconds.", False)])
        self.assertIsNone(seen.get("spoken"))

    def test_the_slower_cars_call_is_told_the_radio_spacing(self):
        # The radio's pause after its last info call (Radio.spacing, at the session time) is handed
        # to the traffic calls, so the slower classes ahead wait for it as the radio's own calls do.
        for spacing in (True, False):
            _heard, _held, seen, _ = self.app([], [], ["GT3 ahead, 3 seconds."], traffic_priority=INFO,
                                              radio_spacing=spacing)
            self.assertIs(seen["traffic_spaced"], spacing)
            self.assertIsInstance(seen["spacing_at"], float)
        _heard, _held, seen, _ = self.app([], [], [])               # a radio without it: no pause
        self.assertIs(seen["traffic_spaced"], False)

    def test_an_urgent_pit_call_holds_the_slower_cars_call_back(self):
        # In the same update as an urgent pit call the slower-cars call would wait behind it and be
        # dropped as stale: it is taken back (Traffic.hold_back), and the radio is not spaced for it.
        from race_engineer.pitcalls import Call
        heard, _held, seen, _ = self.app([], [Call("Box this lap.")], ["GT3 ahead, 3 seconds."], traffic_priority=INFO)
        self.assertEqual(heard, [("Box this lap.", True)])
        self.assertEqual(seen.get("traffic_held_back"), ["pit"])
        self.assertIsNone(seen.get("spoken"))


class FindingsTests(unittest.TestCase):
    def test_the_recheck_call_says_the_plan_locked_when_it_goes(self):
        # Latched with plan A locked and Claude recommending B; the driver locks B; the call waits
        # (the radio busy) and then says the plan locked at that moment.
        pc = PitCalls(gap_calls=False, sector_calls=False)
        plans = [{"id": "A", "key": "long"}, {"id": "B", "key": "now"}]
        claude = {"recommended": "B", "source": "claude", "incident": 1, "checked_incident": 1}
        calc = {"recommended": "A", "source": "calculated", "checked_incident": 1}
        inc = {"n": 1, "kind": "spin", "open": False}
        out = []
        for t in range(100, 220):
            guide = {"key": "long"} if t < 150 else {"key": "now"}
            st = pit_only(t, plans=plans, guide=guide, incident=inc, call=claude if t == 100 else calc,
                          radio={"busy": t < 205})
            out += [str(c) for c in pc.update(st)]
        self.assertEqual(out, ["Plans re-checked after the spin. Locked plan still recommended."])
        # Still plan A locked: Claude's B (latched), not the calculated A of the moment.
        pc = PitCalls(gap_calls=False, sector_calls=False)
        out = []
        for t in range(100, 120):
            st = pit_only(t, plans=plans, guide={"key": "long"}, incident=inc, call=claude if t == 100 else calc,
                          radio={"busy": t < 110})
            out += [str(c) for c in pc.update(st)]
        self.assertEqual(out, ["Plans re-checked after the spin. Claude now suggests plan B."])

    def test_an_incident_call_waits_while_a_newer_incident_is_open(self):
        r = Radio()
        r.update(rt.snap(100, [rt.car(1, 0.1)]), rt.state(100), [])
        r._hold("Spin. Tread now 61.", 100, 300, "incident")
        st = rt.state(101)
        st["incident"] = {"n": 2, "open": True, "kind": "contact"}
        r.update(rt.snap(101, [rt.car(1, 0.11)]), st, [])
        self.assertEqual(rt.said(r), [])
        self.assertEqual([h.why for h in r._held], ["incident settling"])

    def test_the_cold_tyres_call_is_said_at_once_or_not_at_all(self):
        r = Radio()
        r.update(rt.snap(100, [rt.car(1, 0.1)], temps=[40] * 4, optimal=[85] * 4), rt.state(100), [])
        cold = [c for c in r.calls if str(c).startswith("Tyres are cold")]
        self.assertEqual([c.stale_s for c in cold], [LIVE_STALE_S])

    def test_a_line_whose_speech_takes_it_past_its_limit_is_dropped(self):
        clock, events = [1000.0], []

        class Slow:
            started = []

            def prepare(self, line):
                clock[0] += 4.0                                   # making the speech took 4 s
                return line

            def start(self, line):
                self.started.append(line.text)

            def busy(self):
                return False

            def stop(self):
                pass

        player = Slow()
        ann = Announcer(player, clock=lambda: clock[0], thread=False,
                        on_event=lambda line, status, info: events.append((line.text, status, info.get("why"))))
        ann.add(Line("gap ahead four seconds", False, clock[0], stale_s=LIVE_STALE_S))
        ann.pump()
        self.assertEqual(events, [("gap ahead four seconds", "dropped", "stale")])
        self.assertEqual(player.started, [])
        ann.add(Line("box this lap", True, clock[0]))             # urgent: no limit
        ann.pump()
        self.assertEqual(player.started, ["box this lap"])

    def test_no_windows_voice_reports_the_line_dropped(self):
        class NoWin:
            available = False

        events = []
        sp = Speaker(on=True, windows=NoWin(), piper=PiperVoice(["voice"], popen=lambda *a, **k: (_ for _ in ()).throw(OSError("no"))))
        sp.set_engine("piper")
        sp.on_event = lambda line, status, info: events.append((status, info.get("voice"), info.get("why")))
        sp.say("Box this lap.", cid=1)
        self.assertEqual(events, [("dropped", "windows", "no voice")])

    def test_queued_names_the_voice_that_takes_the_line(self):
        events = []

        class Win:
            available = True

            def set_speed(self, s):
                pass

            def prepare(self, line):
                return line

            def start(self, line):
                pass

            def busy(self):
                return False

            def stop(self):
                pass

        # Piper chosen but not ready (it cannot start): the Windows voice takes the line.
        piper = PiperVoice(["voice"], popen=lambda *a, **k: (_ for _ in ()).throw(OSError("no")))
        sp = Speaker(on=True, windows=Win(), piper=piper)
        sp.set_engine("piper")
        sp.on_event = lambda line, status, info: events.append((status, info.get("voice")))
        sp.say("Box this lap.", cid=1)
        end = time.monotonic() + 5
        while ("done", "windows") not in events and time.monotonic() < end:
            time.sleep(0.02)
        sp.close()
        self.assertEqual(events[0], ("queued", "windows"))
        self.assertNotIn(("queued", "piper"), events)

    def test_the_voices_reasons_are_short_and_hold_nothing_of_the_pc(self):
        from race_engineer.radiolog import short_reason
        ev = Events()
        line = Line("Box this lap.", True, 0.0, cid=3)
        ev.log.voice_event(line, "fallback", {"why": "the voice helper failed: cannot load the voice from "
                                                    "C:\\Users\\someone\\Downloads\\voice: bad file"})
        ev.log.voice_event(line, "error", {"error": "OSError: [Errno 2] C:\\Users\\someone\\x.wav"})
        self.assertEqual([r.get("why") or r.get("error") for r in ev.rows], ["the voice helper failed", "OSError"])
        self.assertNotIn("Users", json.dumps(ev.rows))
        self.assertEqual(short_reason("stale"), "stale")
        self.assertEqual(short_reason("cannot open \\\\pc\\voice"), "voice error")


class SessionLogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def rows(self, path):
        return [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]

    def make_app(self):
        from race_engineer.server import App
        from race_engineer.simulator import Simulator
        from race_engineer.strategist import Strategist
        app = App(lambda: Simulator(race_minutes=20, speed=20), log_dir=str(self.dir), use_claude=False,
                  strategist=Strategist(enabled=False), voice=False)
        snap = app.source.poll()
        st = app.engineer.update(snap)
        app._log_where(snap, st)
        return app

    def test_closed_when_the_game_goes_away_and_on_exit(self):
        app = self.make_app()
        app._say("Box this lap.", src="pit", urgent=True)
        path = app.radio_log.path
        self.assertIsNotNone(path)
        app._wait("Waiting for Le Mans Ultimate.")
        self.assertEqual(self.rows(path)[-1]["event"], "end")
        n = len(self.rows(path))
        app._say("No data yet.", src="key", urgent=True)         # waiting for a game: nothing written
        self.assertEqual(len(self.rows(path)), n)
        self.assertIs(app.radio.log, app.radio_log)
        self.assertIs(app.calls.log, app.radio_log)
        # The same session comes back: the same file goes on, the numbers go on.
        snap = app.source.poll()
        app._log_where(snap, app.engineer.update(snap))
        app._say("Box next lap.", src="pit", urgent=True)
        rows = self.rows(path)
        self.assertEqual(rows[n]["type"], "session")
        ids = [r["id"] for r in rows if r.get("event") == "made"]
        self.assertEqual(len(ids), len(set(ids)), ids)
        app.close()
        self.assertEqual(self.rows(path)[-1]["event"], "end")

    def test_a_line_from_the_last_session_is_not_written_into_the_new_log(self):
        from race_engineer.server import _voice_event
        app = self.make_app()
        app._say("Box this lap.", src="pit", urgent=True)
        old_log = app.radio_log
        old = Line("Gap ahead 2.4 seconds.", False, 0.0, cid=1, owner=old_log)
        app._new_engineer()                                       # a new session (practice to qualifying)
        self.assertIsNot(app.radio_log, old_log)
        new_rows = []
        app.radio_log._write = new_rows.append
        _voice_event(old, "playing", {"voice": "windows"})        # the old line is said now
        self.assertEqual(new_rows, [])
        self.assertEqual(self.rows(old_log.path)[-1]["event"], "end")    # and the old log took nothing after its end

    def test_the_held_calls_are_dropped_session_over(self):
        app = self.make_app()
        app.radio._hold("Car #7 is out.", 0.0, 180)
        path = app.radio_log.path
        app._new_engineer()                                       # a new session
        rows = [r for r in self.rows(path) if r.get("id") is not None]
        self.assertEqual([(x["event"], x.get("why")) for x in rows][-2:],
                         [("made", None), ("dropped", "session over")])

    def test_the_repeat_keeps_the_data_age_of_the_call_it_repeats(self):
        app = self.make_app()
        rows = []
        app.radio_log._write = rows.append
        app.speaker.last, app.speaker.last_worded_at = "Gap ahead 2.4 seconds.", time.time() - 60
        sent = []
        app.speaker.say = lambda text, **kw: sent.append(kw) or True
        app.key_action("repeat")
        made = next(r for r in rows if r["event"] == "made")
        self.assertTrue(made["repeat"])
        self.assertLess(sent[0]["worded_at"], time.time() - 59)

    def test_the_launcher_test_uses_a_temporary_logs_folder(self):
        text = (ROOT / "tests" / "test_launcher.py").read_text(encoding="utf-8")
        self.assertIn('["--logs", logs.name]', text)
        self.assertIn("real_logs()", text)


class ToolLayoutTests(unittest.TestCase):
    def test_the_columns_line_up_for_a_call_never_said(self):
        from datetime import datetime
        said = {"lap": 5, "made_at": datetime(2026, 12, 16, 21, 3, 4), "said_at": datetime(2026, 12, 16, 21, 3, 5),
                "data_age_s": 0.4, "held_s": 1.0, "outcome": "said", "words": "Box this lap.", "made": {}}
        never = dict(said, said_at=None, data_age_s=None, outcome="dropped (traffic as the sector ended)",
                     words="Sector 2, 31.4.")
        a, b = radio_log.line(said), radio_log.line(never)
        for col in ("age ", "held "):
            self.assertEqual(a.index(col), b.index(col), (a, b))
        self.assertEqual(a.index("Box this lap."), b.index("Sector 2, 31.4."))


if __name__ == "__main__":
    unittest.main()
