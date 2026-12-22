"""The game quieter while the engineer speaks (race_engineer/ducking.py): the ramps and the hold
with a fake clock, calls close together, the driver's own change kept, the state file put back
after a stop part way through a call (and when it is not), an error turning it off quietly, the
settings (the start window, run.py, settings.json) and the voice's events reaching it.

Only fake mixers: the real one (Windows' volume mixer) is never made here, and no volume on this
PC is read or changed."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import ducking, launcher  # noqa: E402
from race_engineer.ducking import Ducker  # noqa: E402


class Clock:
    def __init__(self, t: float = 100.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


class FakeSession:
    """One game sound session in the fake mixer. `volume` is the mixer's own value; set() and
    get() go through it, as the real ISimpleAudioVolume does (kept as a 32-bit float there)."""

    def __init__(self, key, pid=4321, process="Le Mans Ultimate.exe", volume=0.8, device="speakers"):
        self.key, self.pid, self.process, self.volume, self.device = key, pid, process, volume, device
        self.sets: list[float] = []
        self.handles = 0              # handles given out and not yet released
        self.fail_on = None           # "get" or "set": raise an error from Windows there
        self.gone = False

    def handle(self):
        self.handles += 1
        return _Handle(self)


class _Handle:
    def __init__(self, s: FakeSession):
        self.s, self.key, self.pid, self.process, self.device = s, s.key, s.pid, s.process, s.device
        self.released = False

    def get(self) -> float:
        if self.s.gone:
            raise ducking.SessionGone("GetMasterVolume")
        if self.s.fail_on == "get":
            raise OSError("GetMasterVolume failed (0x80004005)")
        return self.s.volume

    def set(self, v: float) -> None:
        if self.s.gone:
            raise ducking.SessionGone("SetMasterVolume")
        if self.s.fail_on == "set":
            raise OSError("SetMasterVolume failed (0x80004005)")
        self.s.volume = v
        self.s.sets.append(v)

    def release(self) -> None:
        if not self.released:
            self.released = True
            self.s.handles -= 1


class FakeMixer:
    def __init__(self, *sessions, running=None):
        self.list = list(sessions)
        self.running_names = running            # pid -> name; None: every session's process runs
        self.closed = False
        self.fail_list = False
        self.calls = 0

    def sessions(self):
        self.calls += 1
        if self.fail_list:
            raise OSError("EnumAudioEndpoints failed (0x80004005)")
        return [s.handle() for s in self.list]

    def running(self, pid):
        if self.running_names is not None:
            return self.running_names.get(pid)
        return next((s.process for s in self.list if s.pid == pid), None)

    def close(self):
        self.closed = True


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.state = self.dir / ducking.STATE_NAME
        self.clock = Clock()
        self.notes: list = []

    def ducker(self, mixer, percent=30, **kw) -> Ducker:
        return Ducker(lambda: mixer, percent=percent, state_path=self.state, clock=self.clock,
                      note=lambda what, **f: self.notes.append((what, f)), thread=False, **kw)

    def at(self, d: Ducker, t: float):
        """The fake clock to `t` seconds after the start, then one step."""
        self.clock.t = 100.0 + t
        return d.pump()

    def run_to(self, d: Ducker, t_end: float, step: float = 0.025):
        """Step the fake clock in small steps, as the thread would, to t_end."""
        t = self.clock.t - 100.0
        while t < t_end - 1e-9:
            t = min(t_end, t + step)
            self.at(d, t)

    def what(self):
        return [w for w, _f in self.notes]


class RampTests(Base):
    def test_down_in_150_ms_hold_then_up_over_half_a_second_exactly_back(self):
        s = FakeSession("a", volume=0.8)
        d = self.ducker(FakeMixer(s))
        self.at(d, 0.0)
        d.voice_event(1, "queued")                    # only "playing" starts it
        self.at(d, 0.0)
        self.assertEqual(s.sets, [])
        d.voice_event(1, "playing")
        self.at(d, 0.0)
        self.assertAlmostEqual(s.volume, 0.8)
        self.at(d, 0.075)
        self.assertAlmostEqual(s.volume, 0.8 * 0.85, places=6)   # half way down
        wait = self.at(d, 0.15)
        self.assertAlmostEqual(s.volume, 0.8 * 0.70, places=6)   # down in 150 ms
        self.assertEqual(wait, 1.0)                               # nothing to do while the call lasts
        self.assertEqual(self.notes[0], ("down", {"percent": 30, "sessions": 1}))
        d.voice_event(1, "done")
        self.at(d, 2.0)
        self.at(d, 2.59)
        self.assertAlmostEqual(s.volume, 0.56, places=6)          # held 0.6 s
        self.at(d, 2.605)
        self.at(d, 2.855)
        self.assertAlmostEqual(s.volume, 0.8 * 0.85, places=6)   # half way up after 0.25 s
        self.at(d, 3.2)
        self.assertEqual(s.volume, 0.8)                           # exactly the driver's volume
        self.assertEqual(self.notes[-1], ("up", {"held_s": 3.2}))
        self.assertEqual(s.handles, 0)                             # every handle released
        self.assertFalse(self.state.exists())
        self.assertIsNone(self.at(d, 4.0))                        # idle

    def test_every_game_session_is_lowered_on_every_device(self):
        a = FakeSession("lmu-speakers", volume=1.0)
        b = FakeSession("lmu-headset", volume=0.5)
        c = FakeSession("iracing", pid=99, process="iRacingSim64DX11.exe", volume=0.9)
        d = self.ducker(FakeMixer(a, b, c), percent=50)
        d.voice_event(7, "playing")
        self.run_to(d, 0.2)
        self.assertEqual([round(x.volume, 6) for x in (a, b, c)], [0.5, 0.25, 0.45])
        d.voice_event(7, "interrupted")
        self.run_to(d, 2.0)
        self.assertEqual([x.volume for x in (a, b, c)], [1.0, 0.5, 0.9])

    def test_the_ramp_moves_in_small_steps(self):
        s = FakeSession("a", volume=1.0)
        d = self.ducker(FakeMixer(s))
        d.voice_event(1, "playing")
        waits = [self.at(d, 0.0)]
        self.assertLessEqual(waits[0], ducking.STEP_S)
        self.run_to(d, 0.15)
        self.assertGreaterEqual(len(s.sets), 6)
        self.assertEqual(s.sets, sorted(s.sets, reverse=True))     # only ever down

    def test_no_game_running_nothing_happens(self):
        m = FakeMixer()
        d = self.ducker(m)
        d.voice_event(1, "playing")
        self.at(d, 0.0)
        d.voice_event(1, "done")
        self.assertIsNone(self.at(d, 1.0))
        self.assertEqual(self.notes, [])
        self.assertFalse(self.state.exists())
        self.assertEqual(m.calls, 1)                               # looked once, at the call's start

    def test_sessions_are_looked_for_again_at_each_call(self):
        """The game may have been restarted between calls: its new session is found."""
        old = FakeSession("old", volume=0.8)
        m = FakeMixer(old)
        d = self.ducker(m)
        d.voice_event(1, "playing")
        self.run_to(d, 0.2)
        d.voice_event(1, "done")
        self.run_to(d, 2.0)
        self.assertEqual(old.volume, 0.8)
        new = FakeSession("new", pid=5555, volume=0.6)
        m.list = [new]
        d.voice_event(2, "playing")
        self.run_to(d, 2.2)
        self.assertAlmostEqual(new.volume, 0.42, places=6)
        self.assertEqual(old.handles, 0)

    def test_a_line_whose_end_never_comes_is_let_go(self):
        s = FakeSession("a", volume=0.8)
        d = self.ducker(FakeMixer(s))
        d.voice_event(1, "playing")
        self.run_to(d, 0.2)
        self.at(d, ducking.LONGEST_CALL_S + 1)
        self.run_to(d, ducking.LONGEST_CALL_S + 2, step=0.1)
        self.assertEqual(s.volume, 0.8)


class OverlapTests(Base):
    def test_calls_close_together_keep_it_down_until_the_last_ends(self):
        s = FakeSession("a", volume=1.0)
        d = self.ducker(FakeMixer(s))
        d.voice_event(1, "playing")
        self.run_to(d, 0.2)
        d.voice_event(2, "playing")                    # the Windows voice and Piper, or a queued line
        self.run_to(d, 0.5)
        d.voice_event(1, "done")
        self.run_to(d, 2.0)
        self.assertAlmostEqual(s.volume, 0.7, places=6)   # line 2 still going
        d.voice_event(2, "done")
        self.run_to(d, 2.4)                            # in the hold
        d.voice_event(3, "playing")                    # the next call within the hold
        self.run_to(d, 3.5)
        d.voice_event(3, "done")
        self.run_to(d, 5.0)
        after_down = s.sets[s.sets.index(min(s.sets)):]
        rises = [i for i in range(1, len(after_down)) if after_down[i] > after_down[i - 1] + 1e-9]
        # Never pumped: once down it stays down until the very last call, then goes up once.
        self.assertTrue(rises)
        self.assertTrue(all(after_down[i] >= after_down[i - 1] - 1e-9 for i in range(rises[0], len(after_down))))
        self.assertEqual(s.volume, 1.0)
        self.assertEqual(self.what(), ["down", "up"])

    def test_a_call_during_the_ramp_up_turns_it_back_down_from_where_it_is(self):
        s = FakeSession("a", volume=1.0)
        d = self.ducker(FakeMixer(s))
        d.voice_event(1, "playing")
        self.run_to(d, 0.2)
        d.voice_event(1, "done")
        self.run_to(d, 0.2 + ducking.HOLD_S + 0.25)    # about half way up
        part_way = s.volume
        self.assertTrue(0.75 < part_way < 0.95, part_way)
        d.voice_event(2, "playing")
        self.at(d, 1.05)
        # Down from where it is, in its share of the 150 ms (about half of it here).
        self.at(d, 1.05 + ducking.DOWN_S * (part_way - 0.7) / 0.3 + 0.001)
        self.assertAlmostEqual(s.volume, 0.7, places=6)
        self.assertEqual(self.what(), ["down"])        # one lowering, not two

    def test_ends_of_lines_never_started_change_nothing(self):
        s = FakeSession("a", volume=1.0)
        d = self.ducker(FakeMixer(s))
        d.voice_event(5, "dropped")
        d.voice_event(5, "fallback")
        self.assertIsNone(self.at(d, 0.0))
        self.assertEqual(s.sets, [])

    def test_voice_off_lets_it_up_at_once(self):
        s = FakeSession("a", volume=0.9)
        d = self.ducker(FakeMixer(s))
        d.voice_event(1, "playing")
        self.run_to(d, 0.2)
        d.release()
        self.run_to(d, 0.2 + ducking.UP_S + 0.05)      # no hold
        self.assertEqual(s.volume, 0.9)


class DriverTests(Base):
    def test_the_driver_changing_the_game_volume_during_a_call_is_kept(self):
        s = FakeSession("a", volume=0.8)
        d = self.ducker(FakeMixer(s))
        d.voice_event(1, "playing")
        self.run_to(d, 0.5)
        s.volume = 0.3                                 # the driver, in the volume mixer
        d.voice_event(1, "done")
        self.run_to(d, 3.0)
        self.assertEqual(s.volume, 0.3)                # never put back over it
        self.assertIn(("kept", {"process": "Le Mans Ultimate.exe", "volume": 0.3}), self.notes)
        self.assertEqual(s.handles, 0)
        self.assertFalse(self.state.exists())

    def test_the_driver_raising_it_part_way_up_is_kept(self):
        s = FakeSession("a", volume=0.8)
        other = FakeSession("b", volume=0.6)
        d = self.ducker(FakeMixer(s, other))
        d.voice_event(1, "playing")
        self.run_to(d, 0.2)
        d.voice_event(1, "done")
        self.run_to(d, 0.2 + ducking.HOLD_S + 0.2)
        s.volume = 1.0
        self.run_to(d, 3.0)
        self.assertEqual(s.volume, 1.0)
        self.assertEqual(other.volume, 0.6)            # the other session back as it was

    def test_the_state_file_forgets_a_session_the_driver_took(self):
        s, other = FakeSession("a", volume=0.8), FakeSession("b", volume=0.6)
        d = self.ducker(FakeMixer(s, other))
        d.voice_event(1, "playing")
        self.run_to(d, 0.2)
        self.assertEqual({r["key"] for r in json.loads(self.state.read_text())["sessions"]}, {"a", "b"})
        d.voice_event(2, "playing")
        self.run_to(d, 0.25)
        s.volume = 0.2                                 # the driver, while line 2 is said
        d.voice_event(3, "playing")                    # a call start sets once more: the change is seen
        self.run_to(d, 0.3)
        self.assertEqual([r["key"] for r in json.loads(self.state.read_text())["sessions"]], ["b"])
        self.assertEqual(s.volume, 0.2)
        # The next lowering starts from the driver's new volume, and goes back to it.
        for i in (1, 2, 3):
            d.voice_event(i, "done")
        self.run_to(d, 2.0)
        self.assertEqual((s.volume, other.volume), (0.2, 0.6))
        d.voice_event(4, "playing")
        self.run_to(d, 2.3)
        self.assertAlmostEqual(s.volume, 0.14, places=6)
        d.voice_event(4, "done")
        self.run_to(d, 4.0)
        self.assertEqual(s.volume, 0.2)


class SessionChangeTests(Base):
    """The game drops its sound session while lowered (it restarts, or re-opens its sound on a load
    or a device change): never left lowered for good."""

    def lowered(self, s, m):
        d = self.ducker(m)
        d.voice_event(1, "playing")
        self.run_to(d, 0.3)
        self.assertAlmostEqual(s.volume, 0.56, places=6)
        return d

    def test_replaced_while_lowered_then_another_call_both_come_back(self):
        old = FakeSession("old", volume=0.8)
        m = FakeMixer(old)
        d = self.lowered(old, m)
        new = FakeSession("new", volume=old.volume)    # Windows gives it the remembered lowered volume
        m.list = [new]
        d.voice_event(2, "playing")
        self.run_to(d, 0.6)
        self.assertEqual(old.volume, 0.8)              # put back before it was let go
        self.assertEqual(old.handles, 0)
        self.assertAlmostEqual(new.volume, 0.56, places=6)
        rows = json.loads(self.state.read_text())["sessions"]
        self.assertEqual([(r["key"], r["original"]) for r in rows], [("new", 0.8)])
        d.voice_event(1, "done")
        d.voice_event(2, "done")
        self.run_to(d, 3.0)
        self.assertEqual(new.volume, 0.8)              # the driver's volume, not the lowered one
        self.assertEqual(new.handles, 0)
        self.assertFalse(self.state.exists())
        self.assertEqual(self.what(), ["down", "up"])

    def test_game_restarted_mid_call_comes_back_as_the_call_ends(self):
        old = FakeSession("old", pid=100, volume=0.8)
        m = FakeMixer(old)
        d = self.lowered(old, m)
        new = FakeSession("new", pid=200, volume=old.volume)
        m.list = [new]                                 # the game restarted: a new process
        d.voice_event(1, "done")
        self.run_to(d, 3.0)
        self.assertEqual(old.volume, 0.8)
        self.assertEqual(new.volume, 0.8)
        self.assertEqual((old.handles, new.handles), (0, 0))
        self.assertFalse(self.state.exists())

    def test_gone_session_with_nothing_new_is_put_back_at_the_next_call(self):
        old = FakeSession("old", volume=0.8)
        m = FakeMixer(old)
        d = self.lowered(old, m)
        m.list = []
        d.voice_event(2, "playing")
        self.at(d, 0.4)
        self.assertEqual(old.volume, 0.8)
        self.assertFalse(self.state.exists())
        self.assertEqual(self.what(), ["down", "up"])

    def test_a_new_session_at_another_volume_is_taken_as_it_is(self):
        old = FakeSession("old", volume=0.8)
        m = FakeMixer(old)
        d = self.lowered(old, m)
        new = FakeSession("new", volume=0.9)           # not the lowered volume: the driver's own
        m.list = [new]
        d.voice_event(2, "playing")
        self.run_to(d, 0.6)
        self.assertAlmostEqual(new.volume, 0.63, places=6)
        d.voice_event(1, "done")
        d.voice_event(2, "done")
        self.run_to(d, 3.0)
        self.assertEqual(new.volume, 0.9)

    def test_a_new_session_on_another_device_or_another_game_is_not_carried(self):
        for other in (dict(device="headset"), dict(process="iRacingSim64DX11.exe")):
            with self.subTest(**other):
                self.notes.clear()
                old = FakeSession("old", volume=0.8)
                m = FakeMixer(old)
                d = self.lowered(old, m)
                new = FakeSession("new", volume=old.volume, **other)
                m.list = [new]
                d.voice_event(1, "done")
                self.run_to(d, 3.0)
                self.assertEqual(old.volume, 0.8)
                self.assertAlmostEqual(new.volume, 0.56, places=6)   # never lowered here: not touched
                self.assertEqual(new.sets, [])
                self.assertEqual(new.handles, 0)
                self.clock.t = 100.0

    def test_a_gone_session_the_driver_changed_is_not_put_back(self):
        old = FakeSession("old", volume=0.8)
        m = FakeMixer(old)
        d = self.lowered(old, m)
        old.volume = 0.3                               # the driver's, just before it went
        m.list = []
        d.voice_event(1, "done")
        self.run_to(d, 3.0)
        self.assertEqual(old.volume, 0.3)

    def test_a_gone_session_that_cannot_be_reached_is_just_let_go(self):
        old = FakeSession("old", volume=0.8)
        m = FakeMixer(old)
        d = self.lowered(old, m)
        old.gone = True
        m.list = []
        d.voice_event(1, "done")
        self.run_to(d, 3.0)
        self.assertIsNone(d.disabled)
        self.assertEqual(old.handles, 0)
        self.assertFalse(self.state.exists())


class StateFileTests(Base):
    def crash_mid_call(self, s: FakeSession):
        """Lowered, then the app gone without a word (the thread killed with it)."""
        self.clock.t = 100.0
        d = self.ducker(FakeMixer(s))
        d.voice_event(1, "playing")
        self.run_to(d, 0.2)
        return json.loads(self.state.read_text(encoding="utf-8"))

    def test_written_before_lowering_and_removed_after(self):
        s = FakeSession("k1", pid=4321, volume=0.8)
        data = self.crash_mid_call(s)
        self.assertEqual(data, {"sessions": [{"key": "k1", "pid": 4321, "process": "Le Mans Ultimate.exe",
                                              "original": 0.8, "ducked": 0.56}]})
        self.assertNotIn("\\", self.state.read_text(encoding="utf-8"))   # no folder names in it

    def test_the_next_start_puts_it_back(self):
        s = FakeSession("k1", volume=0.8)
        self.crash_mid_call(s)
        self.assertAlmostEqual(s.volume, 0.56, places=6)
        self.notes.clear()
        d2 = self.ducker(FakeMixer(s))
        self.at(d2, 10.0)
        self.assertEqual(s.volume, 0.8)
        self.assertFalse(self.state.exists())
        self.assertEqual(self.notes, [("restored", {"sessions": 1})])
        self.assertEqual(s.handles, 1)                 # only the crashed app's, never released

    def test_part_way_down_the_ramp_is_put_back_too(self):
        s = FakeSession("k1", volume=0.8)
        self.crash_mid_call(s)
        s.volume = 0.7                                 # between 0.56 and 0.8: the app's ramp
        d2 = self.ducker(FakeMixer(s))
        self.at(d2, 10.0)
        self.assertEqual(s.volume, 0.8)

    def test_not_put_back_when_the_game_has_closed(self):
        s = FakeSession("k1", volume=0.8)
        self.crash_mid_call(s)
        d2 = self.ducker(FakeMixer())                  # no game session any more
        self.at(d2, 10.0)
        self.assertFalse(self.state.exists())          # the file goes either way
        self.assertEqual(self.notes[-1][0], "down")    # no "restored"

    def test_not_put_back_when_the_process_is_not_the_game_any_more(self):
        s = FakeSession("k1", volume=0.8)
        self.crash_mid_call(s)
        d2 = self.ducker(FakeMixer(s, running={4321: "notepad.exe"}))
        self.at(d2, 10.0)
        self.assertAlmostEqual(s.volume, 0.56, places=6)
        self.assertFalse(self.state.exists())

    def test_not_put_back_when_the_pid_differs(self):
        s = FakeSession("k1", volume=0.8)
        self.crash_mid_call(s)
        s.pid = 9999
        d2 = self.ducker(FakeMixer(s))
        self.at(d2, 10.0)
        self.assertAlmostEqual(s.volume, 0.56, places=6)

    def test_not_put_back_over_the_drivers_own_volume(self):
        for theirs in (0.3, 0.9, 0.8):
            s = FakeSession("k1", volume=0.8)
            self.crash_mid_call(s)
            s.volume = theirs                          # changed since (0.8: already as it was)
            s.sets.clear()
            d2 = self.ducker(FakeMixer(s))
            self.at(d2, 10.0)
            self.assertEqual((s.volume, s.sets), (theirs, []), theirs)
            self.assertFalse(self.state.exists())

    def test_a_broken_state_file_is_removed(self):
        self.state.write_text("{not json", encoding="utf-8")
        m = FakeMixer(FakeSession("k1"))
        d = self.ducker(m)
        self.at(d, 0.0)
        self.assertFalse(self.state.exists())
        self.assertEqual(m.calls, 0)

    def test_no_state_file_no_work_at_start(self):
        m = FakeMixer(FakeSession("k1"))
        d = self.ducker(m)
        self.at(d, 0.0)
        self.assertEqual(m.calls, 0)

    def test_closing_mid_call_puts_it_back_at_once(self):
        s = FakeSession("k1", volume=0.8)
        m = FakeMixer(s)
        d = self.ducker(m)
        d.voice_event(1, "playing")
        self.at(d, 0.0)
        self.run_to(d, 0.2)
        d.close()
        self.at(d, 0.21)
        self.assertEqual(s.volume, 0.8)
        self.assertFalse(self.state.exists())
        self.assertTrue(m.closed and d.finished)
        self.assertEqual(s.handles, 0)
        self.assertEqual(self.notes[-1], ("up", {"held_s": 0.21, "why": "app stopping"}))
        d.voice_event(2, "playing")                    # after closing: nothing
        self.assertIsNone(d.pump())
        self.assertEqual(s.volume, 0.8)

    def test_closing_keeps_the_drivers_change(self):
        s = FakeSession("k1", volume=0.8)
        d = self.ducker(FakeMixer(s))
        d.voice_event(1, "playing")
        self.run_to(d, 0.2)
        s.volume = 0.4
        d.close()
        self.at(d, 0.3)
        self.assertEqual(s.volume, 0.4)


class FailureTests(Base):
    def test_an_error_turns_it_off_quietly_and_puts_back_what_it_can(self):
        a, b = FakeSession("a", volume=0.8), FakeSession("b", volume=0.6)
        d = self.ducker(FakeMixer(a, b))
        d.voice_event(1, "playing")
        self.run_to(d, 0.2)
        b.fail_on = "set"
        d.voice_event(1, "done")
        self.run_to(d, 1.5)
        self.assertEqual(a.volume, 0.8)                # put back
        self.assertTrue(d.disabled)
        self.assertEqual([n for n in self.notes if n[0] == "off"], [("off", {"why": "OSError"})])
        self.assertTrue(self.state.exists())           # b could not be put back: the next start may
        for i in range(2, 6):                          # later calls: nothing, and no more notes
            d.voice_event(i, "playing")
            d.voice_event(i, "done")
            self.run_to(d, 1.5 + i)
        self.assertEqual(self.what().count("off"), 1)
        self.assertEqual(a.volume, 0.8)

    def test_the_mixer_failing_to_open_turns_it_off(self):
        def broken():
            raise OSError("CoCreateInstance(MMDeviceEnumerator) failed (0x80040154)")
        d = Ducker(broken, state_path=self.state, clock=self.clock, thread=False,
                   note=lambda what, **f: self.notes.append((what, f)))
        d.voice_event(1, "playing")
        self.assertIsNone(d.pump())
        self.assertEqual(self.notes, [("off", {"why": "OSError"})])
        d.voice_event(2, "playing")                    # off: nothing is even queued
        self.assertTrue(d._q.empty())

    def test_a_note_left_by_the_last_run_is_kept_when_the_mixer_cannot_open(self):
        self.state.write_text(json.dumps({"sessions": [{"key": "k", "pid": 1, "process": "Le Mans Ultimate.exe",
                                                        "original": 0.8, "ducked": 0.56}]}), encoding="utf-8")

        def broken():
            raise OSError("CoInitializeEx failed (0x80004005)")
        d = Ducker(broken, state_path=self.state, clock=self.clock, thread=False)
        d.pump()
        d.close()
        d.pump()
        self.assertTrue(self.state.exists())           # the next start can still put it back

    def test_listing_failing_turns_it_off(self):
        m = FakeMixer(FakeSession("a"))
        m.fail_list = True
        d = self.ducker(m)
        d.voice_event(1, "playing")
        self.assertIsNone(self.at(d, 0.0))
        self.assertTrue(d.disabled)

    def test_a_session_that_goes_is_dropped_not_an_error(self):
        a, b = FakeSession("a", volume=0.8), FakeSession("b", volume=0.6)
        d = self.ducker(FakeMixer(a, b))
        d.voice_event(1, "playing")
        self.run_to(d, 0.2)
        b.gone = True                                  # its headset unplugged
        d.voice_event(1, "done")
        self.run_to(d, 2.0)
        self.assertIsNone(d.disabled)
        self.assertEqual(a.volume, 0.8)
        self.assertEqual(b.handles, 0)

    def test_voice_events_never_raise_or_wait(self):
        d = self.ducker(FakeMixer())
        start = time.perf_counter()
        for i in range(2000):
            d.voice_event(i, "playing")
            d.voice_event(i, "done")
        self.assertLess(time.perf_counter() - start, 1.0)
        d._q = None                                    # even a broken queue never reaches the voice
        d.voice_event(1, "playing")

    def test_the_thread_lowers_and_puts_back(self):
        """The real thread (with a fake mixer, made in that thread)."""
        s = FakeSession("a", volume=0.8)
        made_in = []

        def make():
            made_in.append(threading.current_thread().name)
            return FakeMixer(s)
        d = Ducker(make, state_path=self.state)
        d.start()
        d.voice_event(1, "playing")
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and abs(s.volume - 0.56) > 1e-6:
            time.sleep(0.02)
        self.assertAlmostEqual(s.volume, 0.56, places=6)
        d.voice_event(1, "done")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and s.volume != 0.8:
            time.sleep(0.05)
        self.assertEqual(s.volume, 0.8)
        d.close()
        self.assertTrue(d.finished)
        self.assertEqual(made_in, ["game-volume"])


class WindowsPartsTests(unittest.TestCase):
    """The parts of the real mixer that need no Windows call: no COM is started here."""

    def test_the_name_from_a_session_identifier(self):
        ident = ("{0.0.0.00000000}.{11111111-2222-3333-4444-555555555555}|\\Device\\HarddiskVolume3"
                 "\\Games\\Le Mans Ultimate\\Le Mans Ultimate.exe%b{00000000-0000-0000-0000-000000000000}")
        self.assertEqual(ducking.name_from_identifier(ident), "Le Mans Ultimate.exe")
        self.assertTrue(ducking.is_game(ducking.name_from_identifier(ident)))
        for none in ("", None, "{0.0.0.00000000}.{x}|#%b{y}", "no bar at all"):
            self.assertIsNone(ducking.name_from_identifier(none), none)

    def bare_mixer(self, error):
        m = ducking.CoreAudioMixer.__new__(ducking.CoreAudioMixer)
        m.ctypes = mock.Mock(get_last_error=mock.Mock(return_value=error))
        m.wintypes = mock.Mock()
        m.kernel32 = mock.Mock(OpenProcess=mock.Mock(return_value=0))
        m.named_from_session, m.unnamed, m._said_unnamed = {}, set(), False
        return m

    def test_a_process_windows_will_not_open_is_named_from_its_session(self):
        import contextlib
        import io
        m = self.bare_mixer(ducking.ERROR_ACCESS_DENIED)
        ident = "{0.0.0.00000000}.{x}|\\Device\\HarddiskVolume3\\G\\iRacingSim64DX11.exe%b{y}"
        with mock.patch.object(m, "_string", return_value=ident), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(m._name(77, object()), "iRacingSim64DX11.exe")
            self.assertEqual(m._name(78, object()), "iRacingSim64DX11.exe")
        self.assertEqual(out.getvalue().count("would not open"), 1)   # said once
        self.assertEqual(m.running(77), "iRacingSim64DX11.exe")       # running: access denied
        gone = self.bare_mixer(87)                                     # no such process
        gone.named_from_session = {77: "iRacingSim64DX11.exe"}
        self.assertIsNone(gone.running(77))

    def test_closing_the_console_window_puts_the_game_back(self):
        calls = []
        handler = ducking.console_close_handler(lambda: calls.append("close"))
        for event in (0, 1):                           # Ctrl+C, Ctrl+Break: left to Python
            self.assertFalse(handler(event))
        self.assertEqual(calls, [])
        for event in (ducking.CTRL_CLOSE_EVENT, ducking.CTRL_LOGOFF_EVENT, ducking.CTRL_SHUTDOWN_EVENT):
            self.assertFalse(handler(event))
        self.assertEqual(calls, ["close"] * 3)
        broken = ducking.console_close_handler(mock.Mock(side_effect=OSError("boom")))
        self.assertFalse(broken(ducking.CTRL_CLOSE_EVENT))

    def test_the_console_close_never_hangs_past_the_grace_windows_gives(self):
        # Windows ends the process a few seconds after the close: what the handler runs is waited
        # for CONSOLE_CLOSE_WAIT_S at most (well inside them), then Windows is let go on.
        self.assertLess(ducking.CONSOLE_CLOSE_WAIT_S, 5.0)
        release = threading.Event()
        handler = ducking.console_close_handler(lambda: release.wait(10.0), wait_s=0.2)
        began = time.monotonic()
        self.assertFalse(handler(ducking.CTRL_CLOSE_EVENT))
        self.assertLess(time.monotonic() - began, 2.0)
        release.set()
        # One that is quick is waited for to its end.
        done = []
        ducking.console_close_handler(lambda: (time.sleep(0.1), done.append(1)))(ducking.CTRL_CLOSE_EVENT)
        self.assertEqual(done, [1])

    def test_closing_the_console_with_a_real_thread_lowered(self):
        s = FakeSession("a", volume=0.8)
        d = Ducker(lambda: FakeMixer(s), state_path=None)
        d.start()
        d.voice_event(1, "playing")
        deadline = time.monotonic() + 3
        while abs(s.volume - 0.56) > 1e-6 and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertAlmostEqual(s.volume, 0.56, places=6)
        ducking.console_close_handler(d.close)(ducking.CTRL_CLOSE_EVENT)
        self.assertEqual(s.volume, 0.8)
        self.assertTrue(d.finished)

    def test_the_handler_is_registered_outside_a_dry_run_with_the_apps_console_close(self):
        # With or without a ducker: the console close also writes a data run to the car book.
        from race_engineer import server
        for ducker, dry, registered in ((mock.Mock(), "", True), (mock.Mock(), "x", False), (None, "", True),
                                        (None, "x", False)):
            app = mock.MagicMock()
            app.ducker = ducker
            app.speaker.engine, app.speaker.speed = "windows", 1.0
            app.waiting = None
            fake = mock.Mock()
            fake.serve_forever.side_effect = KeyboardInterrupt
            with mock.patch.object(server, "_Server", return_value=fake), \
                    mock.patch.object(server, "keys_line", return_value=""), \
                    mock.patch.object(server.netinfo, "startup_lines", return_value=[]), \
                    mock.patch.object(ducking, "watch_console_close", return_value="cb") as watch, \
                    mock.patch.dict(os.environ, {ducking.DRYRUN_ENV: dry}), \
                    mock.patch("builtins.print"):
                server.serve(app, "127.0.0.1", 8779)
            self.assertEqual(watch.called, registered, (ducker, dry))
            if registered:
                watch.assert_called_once_with(app.console_close)
            app.close.assert_called_once_with()


class SettingTests(unittest.TestCase):
    def test_percent_limits(self):
        for good, want in ((0, 0), (30, 30), (60, 60), ("45", 45), (" 5 ", 5), (40.0, 40)):
            self.assertEqual(ducking.check_percent(good), want)
        for bad in (61, -1, 2.5, "x", "", True, None, "100"):
            with self.assertRaises(ValueError, msg=bad):
                ducking.check_percent(bad)

    def test_saved_in_settings_json(self):
        self.assertEqual(ducking.saved({}), {"on": True, "percent": 30})          # default on, 30%
        self.assertEqual(ducking.saved(None), {"on": True, "percent": 30})
        self.assertEqual(ducking.saved({"launcher": {"duck_game": False, "duck_percent": "45"}}),
                         {"on": False, "percent": 45})
        self.assertEqual(ducking.saved({"launcher": {"duck_game": "no", "duck_percent": 90}}),
                         {"on": True, "percent": 30})

    def test_off_or_nought_makes_no_ducker(self):
        def boom():
            raise AssertionError("no mixer may be made")
        for setting in (None, {"on": False, "percent": 30}, {"on": True, "percent": 0}):
            self.assertIsNone(ducking.make(setting, state_path=None, make_mixer=boom))
        d = ducking.make({"on": True, "percent": 45}, state_path=None, make_mixer=boom)
        self.assertEqual((d.percent, round(d.target, 2)), (45, 0.55))

    def test_the_start_up_line(self):
        self.assertEqual(ducking.words(None), "Game volume during calls: unchanged")
        self.assertEqual(ducking.words({"on": False, "percent": 30}), "Game volume during calls: unchanged")
        self.assertEqual(ducking.words({"on": True, "percent": 30}, dry_run=True),
                         "Game volume during calls: 30% quieter (dry run: not touched)")

    def test_only_the_games(self):
        for name in ("Le Mans Ultimate.exe", "le mans ultimate.EXE", "iRacingSim64DX11.exe", "iRacingSim64.exe",
                     r"C:\Games\LMU\Le Mans Ultimate.exe"):
            self.assertTrue(ducking.is_game(name), name)
        for name in ("Discord.exe", "Spotify.exe", "python.exe", "RaceEngineerVoice.exe", "powershell.exe",
                     "iRacingUI.exe", "", None):
            self.assertFalse(ducking.is_game(name), name)


class LauncherTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "settings.json"
        patcher = mock.patch.object(launcher, "SETTINGS", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_default_on_30(self):
        s = launcher.load()
        self.assertEqual((s["duck_game"], s["duck_percent"]), (True, 30))
        args = launcher.arguments(s)
        self.assertEqual(args[args.index("--duck-game") + 1], "on")
        self.assertEqual(args[args.index("--duck-percent") + 1], "30")

    def test_switched_off_and_amount_kept(self):
        launcher.save(dict(launcher.DEFAULTS, duck_game=False, duck_percent="45"))   # the window's text box
        s = launcher.load()
        self.assertEqual((s["duck_game"], s["duck_percent"]), (False, 45))
        self.assertEqual(json.loads(self.path.read_text())["launcher"]["duck_percent"], "45")
        self.assertEqual(ducking.saved(json.loads(self.path.read_text())), {"on": False, "percent": 45})
        args = launcher.arguments(s)
        self.assertEqual(args[args.index("--duck-game") + 1], "off")

    def test_amount_checked(self):
        for bad in ("61", "-5", "x", "12.5"):
            problems = launcher.check(dict(launcher.DEFAULTS, duck_percent=bad))
            self.assertEqual(problems, ["Game quieter during calls must be a whole number from 0 to 60."], bad)
        self.assertEqual(launcher.check(dict(launcher.DEFAULTS, duck_percent="0")), [])

    def test_numbers_typed_in_the_window_are_loaded_again(self):
        """The window keeps its boxes as text: "8770" is loaded back as 8770, not lost."""
        launcher.save(dict(launcher.DEFAULTS, port="8770", tyre_sets="2", sim_speed="5"))
        s = launcher.load()
        self.assertEqual((s["port"], s["tyre_sets"], s["sim_speed"]), (8770, 2, 5.0))
        launcher.save(dict(launcher.DEFAULTS, port="abc"))
        self.assertEqual(launcher.load()["port"], 8765)
        launcher.save(dict(launcher.DEFAULTS, duck_percent="35.0", tyre_sets=3.0))
        s = launcher.load()
        self.assertEqual((s["duck_percent"], s["tyre_sets"]), (35, 3))
        for bad in ("12.5", "nan", "inf", 12.5):
            launcher.save(dict(launcher.DEFAULTS, duck_percent=bad))
            self.assertEqual(launcher.load()["duck_percent"], 30, bad)

    def test_stopping_with_no_note_does_nothing(self):
        launcher.Engine(state_path=Path(self.path).with_name(ducking.STATE_NAME)).stop()


class RunOptionTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.settings = Path(d.name) / "settings.json"

    def parse(self, argv):
        import run
        with mock.patch.object(sys, "argv", ["run.py", "--source", "sim", "--no-claude", "--voice", "off", *argv]), \
                mock.patch.object(run, "serve", side_effect=SystemExit(0)), \
                mock.patch.object(run, "settings_path", return_value=self.settings), \
                mock.patch.object(run, "App") as app:
            with self.assertRaises(SystemExit) as cm:
                run.main()
        return cm.exception.code, app.call_args

    def test_default_and_flags(self):
        code, call = self.parse([])
        self.assertEqual((code, call.kwargs["ducking_setting"]), (0, {"on": True, "percent": 30}))
        code, call = self.parse(["--duck-game", "off"])
        self.assertEqual(call.kwargs["ducking_setting"], {"on": False, "percent": 30})
        code, call = self.parse(["--duck-percent", "50"])
        self.assertEqual(call.kwargs["ducking_setting"], {"on": True, "percent": 50})

    def test_settings_json_for_the_packaged_app_and_flags_winning(self):
        self.settings.write_text(json.dumps({"launcher": {"duck_game": False, "duck_percent": 20}}), encoding="utf-8")
        code, call = self.parse([])
        self.assertEqual(call.kwargs["ducking_setting"], {"on": False, "percent": 20})
        code, call = self.parse(["--duck-game", "on"])
        self.assertEqual(call.kwargs["ducking_setting"], {"on": True, "percent": 20})

    def test_amount_out_of_range_refused(self):
        import contextlib
        import io
        with contextlib.redirect_stderr(io.StringIO()) as err:
            code, _call = self.parse(["--duck-percent", "70"])
        self.assertEqual(code, 2)
        self.assertIn("--duck-percent must be a whole number from 0 to 60", err.getvalue())


class NoRealMixerTests(unittest.TestCase):
    """The real mixer (Windows' volume mixer) is never made in tests or in a dry run."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)

    def test_dry_run_makes_no_ducker_and_restores_nothing(self):
        state = self.dir / ducking.STATE_NAME
        state.write_text(json.dumps({"sessions": [{"key": "k", "pid": 1, "process": "Le Mans Ultimate.exe",
                                                   "original": 0.8, "ducked": 0.56}]}), encoding="utf-8")
        with mock.patch.dict(os.environ, {ducking.DRYRUN_ENV: str(self.dir)}), \
                mock.patch.object(ducking, "CoreAudioMixer", side_effect=AssertionError("real mixer made")):
            self.assertIsNone(ducking.make({"on": True, "percent": 30}, state_path=state))
            self.assertEqual(ducking.restore_after_stop(state), 0)
        self.assertTrue(state.exists())                # left for a real run

    def test_the_test_run_is_a_dry_run(self):
        """The suite is run with RACE_ENGINEER_VOICE_DRYRUN set (docs/DEVELOPMENT.md), so an app any
        test starts never makes the real mixer."""
        # A failure, not a skip: without it a test that starts run.py would make the real mixer.
        self.assertTrue(os.environ.get(ducking.DRYRUN_ENV),
                        "run the tests with RACE_ENGINEER_VOICE_DRYRUN set (docs/DEVELOPMENT.md)")
        self.assertIsNone(ducking.make({"on": True, "percent": 30}, state_path=None))

    def test_the_app_with_ducking_on_in_a_dry_run(self):
        from race_engineer.server import App
        from race_engineer.simulator import Simulator
        with mock.patch.dict(os.environ, {ducking.DRYRUN_ENV: str(self.dir)}), \
                mock.patch.object(ducking, "CoreAudioMixer", side_effect=AssertionError("real mixer made")):
            app = App(lambda: Simulator(race_minutes=30, speed=1000), log_dir=None, use_claude=False,
                      ducking_setting={"on": True, "percent": 30}, settings_path=self.dir / "settings.json")
            self.assertIsNone(app.ducker)
            app.close()


class AppTests(unittest.TestCase):
    """The voice's events reach the ducker; voice off and stopping the app let the game up."""

    def make_app(self, ducker):
        from race_engineer.server import App
        from race_engineer.simulator import Simulator
        return App(lambda: Simulator(race_minutes=30, speed=1000), log_dir=None, use_claude=False, ducker=ducker)

    def test_voice_events_voice_off_and_close(self):
        from race_engineer.voice import Line
        seen = []

        class Fake:
            def voice_event(self, line_id, status):
                seen.append((line_id, status))

            def release(self):
                seen.append("release")

            def close(self):
                seen.append("close")

            def start(self):
                seen.append("start")

        app = self.make_app(Fake())
        app._voice_event(Line("Box this lap.", True, 0.0, id=7), "playing", {})
        app._voice_event(Line("Box this lap.", True, 0.0, id=7), "done", {})
        self.assertEqual(seen, [(7, "playing"), (7, "done")])
        seen.clear()
        status, _reply = app.set_voice({"on": False})
        self.assertEqual((status, seen), (200, ["release"]))
        app.speaker.on = True
        with mock.patch.object(app.speaker, "say", return_value=True):
            app.key_action("voice")                    # voice off by key
        self.assertIn("release", seen)
        seen.clear()
        app.close()
        self.assertEqual(seen, ["close"])

    def test_the_radio_log_notes_down_and_up(self):
        app = self.make_app(None)
        rows = []
        app.radio_log.event = lambda kind, cid, **f: rows.append((kind, cid, f))
        app._duck_note("down", percent=30, sessions=2)
        app._duck_note("up", held_s=3.1)
        self.assertEqual(rows, [("duck", None, {"what": "down", "percent": 30, "sessions": 2}),
                                ("duck", None, {"what": "up", "held_s": 3.1})])

    def test_with_a_real_ducker_and_fake_mixer_through_the_app(self):
        from race_engineer.voice import Line
        s = FakeSession("a", volume=0.8)
        clock = Clock()
        d = Ducker(lambda: FakeMixer(s), clock=clock, thread=False)
        app = self.make_app(d)
        app._voice_event(Line("Box.", True, 0.0, id=1), "playing", {"voice": "piper"})
        for i in range(10):
            clock.t += 0.025
            d.pump()
        self.assertAlmostEqual(s.volume, 0.56, places=6)
        app.close()
        d.pump()
        self.assertEqual(s.volume, 0.8)


if __name__ == "__main__":
    unittest.main()
