"""The game a little quieter while the engineer speaks ("ducking"), and back as it was after.

While a call is being said, the running game's own volume in the Windows volume mixer (its audio
sessions, per app) is lowered, by 30% by default (the volume times 0.70), and put back once the
call is over. Only the game: Le Mans Ultimate.exe, iRacingSim64DX11.exe or iRacingSim64.exe, on
every active output device (the game may play on a headset). Discord, music and the engineer's
own voice are never touched, nor the device's own volume.

  - Down quickly when a call starts (DOWN_S, about 150 ms), back up over UP_S (0.5 s) once it
    ends. Calls close together keep it down until the last ends, with a short hold (HOLD_S,
    0.6 s) before it comes back up, so it never pumps.
  - Put back exactly to the volume the driver had. If the driver changes the game's volume
    during a call (the session's volume is no longer the one set here), the driver's value is
    kept and nothing is put back over it. (This is read back, so any other program that changes
    the game's volume during a call, such as Discord's "lower other apps", counts as the driver.)
  - The game may drop its sound session while lowered (it restarts, or re-opens its sound on a
    load or a device change). The old session is put back before it is let go, and a new one
    for the same game on the same device that starts at the lowered volume (Windows remembers
    each program's volume) is taken with the driver's volume from before, so it comes back up
    too. The sessions are looked for at each call's start and again as the volume comes back.
  - A small state file (STATE_NAME, next to settings.json) holds each lowered session's volume
    before it is lowered, and goes once it is put back. If the app stops part way through a call
    (it crashed, or the start window stopped it), the next start puts the volume back, but only
    if that game process is still running and its volume is still the lowered one (or part way
    down the ramp the app was making). Otherwise the file is simply removed.
  - Never in the way of the voice: the voice only hands events to a queue; the mixer is worked
    in this module's own thread (COM in the multithreaded apartment). Any error from Windows
    turns ducking off for the rest of the run, said once; the voice goes on as before.

The mixer is behind a small interface (`sessions()`, `running(pid)`, `close()`; each session
`key`, `pid`, `process`, `device` (optional), `get()`, `set(v)`, `release()`): CoreAudioMixer is Windows' Core Audio
through ctypes, and the tests use a fake. With RACE_ENGINEER_VOICE_DRYRUN set (the tests, a dry
run) the real one is never made. Standard library only.
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import sys
import threading
import time
import uuid
from pathlib import Path

GAMES = ("le mans ultimate.exe", "iracingsim64dx11.exe", "iracingsim64.exe")
DEFAULT_PERCENT = 30                 # how much quieter, in percent of the game's own volume
MAX_PERCENT = 60
DOWN_S = 0.15                        # the ramp down, from the full volume to the lowered one
UP_S = 0.5                           # ... and back up
HOLD_S = 0.6                         # kept down this long after a call, in case another follows
STEP_S = 0.025                       # a ramp moves in steps this far apart
LONGEST_CALL_S = 180.0               # a line whose end is never heard counts as ended after this
                                     # (a safety net only: the voices always report a line's end)
SAME = 0.004                         # volumes this close are the same (the mixer keeps a float)
STATE_NAME = "game-volume.json"
DRYRUN_ENV = "RACE_ENGINEER_VOICE_DRYRUN"
START_EVENTS = ("playing",)
END_EVENTS = ("done", "interrupted", "dropped", "error", "fallback")


def is_game(process: str | None) -> bool:
    """The process's file name is one of the games' ("Le Mans Ultimate.exe", any case)."""
    return bool(process) and process.replace("/", "\\").rsplit("\\", 1)[-1].lower() in GAMES


class SessionGone(Exception):
    """The session's device went away (a headset unplugged): that session is dropped, nothing else."""


# -- the setting ----------------------------------------------------------------------------------

def check_percent(value) -> int:
    """A whole number of percent from 0 to MAX_PERCENT, or ValueError in plain words."""
    if isinstance(value, bool):
        raise ValueError(f"must be a whole number from 0 to {MAX_PERCENT}")
    try:
        number = float(str(value).strip())
    except ValueError:
        raise ValueError(f"must be a whole number from 0 to {MAX_PERCENT}") from None
    if number != int(number) or not 0 <= number <= MAX_PERCENT:
        raise ValueError(f"must be a whole number from 0 to {MAX_PERCENT}")
    return int(number)


def saved(data: dict | None) -> dict:
    """{"on": bool, "percent": int} from settings.json (its "launcher" entry: "duck_game",
    "duck_percent"); the defaults (on, 30) for anything missing or wrong."""
    out = {"on": True, "percent": DEFAULT_PERCENT}
    entry = data.get("launcher") if isinstance(data, dict) else None
    if isinstance(entry, dict):
        if isinstance(entry.get("duck_game"), bool):
            out["on"] = entry["duck_game"]
        if entry.get("duck_percent") is not None:
            try:
                out["percent"] = check_percent(entry["duck_percent"])
            except ValueError:
                pass
    return out


def words(setting: dict | None, dry_run: bool = False) -> str:
    """The start-up line about it."""
    if not setting or not setting.get("on") or not setting.get("percent"):
        return "Game volume during calls: unchanged"
    text = f"Game volume during calls: {setting['percent']}% quieter"
    if dry_run:
        return text + " (dry run: not touched)"
    if sys.platform != "win32":
        return "Game volume during calls: unchanged (Windows only)"
    return text


# -- the ducker -----------------------------------------------------------------------------------

class _Held:
    """A game session lowered by the ducker: its volume before, and the one last set here."""
    __slots__ = ("session", "original", "last")

    def __init__(self, session, original: float):
        self.session, self.original, self.last = session, original, original


class Ducker:
    """Lowers the game while lines are being said. `voice_event(line_id, status)` is all the voice
    calls (the Speaker's "playing", "done", ...); it only queues. The mixer is made, used and
    closed in this ducker's own thread (thread=False: by pump(), for tests with a fake clock).
    `note(what, **fields)` hears "down", "up", "kept" (the driver changed the volume), "restored"
    (put back at start-up after a stop part way through a call) and "off" (an error: off for the
    rest of the run)."""

    def __init__(self, make_mixer, *, percent: int = DEFAULT_PERCENT, state_path: Path | None = None,
                 clock=time.monotonic, note=None, thread: bool = True):
        self.make_mixer, self.clock, self.note_to = make_mixer, clock, note
        self.percent = check_percent(percent)
        self.target = 1.0 - self.percent / 100.0
        self.state_path = Path(state_path) if state_path is not None else None
        self.mixer = None
        self.disabled: str | None = None       # why ducking is off for the rest of the run
        self.factor = 1.0                      # the share of the driver's volume set now (1: not lowered)
        self._held: dict[str, _Held] = {}
        self._active: dict[object, float] = {}  # line id -> when it started
        self._ramp: tuple | None = None        # (from, to, started, duration)
        self._release_at: float | None = None
        self._down_at: float | None = None
        self._q: queue.SimpleQueue = queue.SimpleQueue()
        self._wake = threading.Event()
        self._opened = self._closing = self.finished = False
        self._thread = None
        if thread:
            self._thread = threading.Thread(target=self._run, daemon=True, name="game-volume")

    # -- from other threads -----------------------------------------------------------------------
    def start(self) -> None:
        if self._thread is not None and not self._thread.is_alive() and not self.finished:
            self._thread.start()

    def voice_event(self, line_id, status: str) -> None:
        """A voice's report on a line. Never blocks, never raises."""
        if self.disabled or self.finished:
            return
        if status in START_EVENTS:
            self._put(("start", line_id))
        elif status in END_EVENTS:
            self._put(("end", line_id))

    def release(self) -> None:
        """The voice was switched off: back up now, whatever was being said."""
        self._put(("release", None))

    def close(self, wait_s: float = 2.0) -> None:
        """The app stops: put the volume back at once and end the thread."""
        self._put(("close", None))
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(wait_s)

    def _put(self, cmd) -> None:
        try:
            self._q.put_nowait(cmd)
            self._wake.set()
        except Exception:                      # noqa: BLE001 - never in the voice's way
            pass

    # -- the thread -------------------------------------------------------------------------------
    def _run(self) -> None:
        try:
            while not self.finished:
                wait = self.pump()
                if self.finished:
                    break
                self._wake.wait(1.0 if wait is None else max(0.0, wait))
                self._wake.clear()
        except Exception as exc:               # noqa: BLE001 - the thread must never take the app down
            self._fail(exc)
        finally:
            self._shut()

    def pump(self) -> float | None:
        """One step: open the mixer the first time, take the queued events, move the ramp. Returns
        how long until the next step is needed (None: nothing to do until an event comes)."""
        if not self._opened:
            self._open()
        while True:
            try:
                cmd = self._q.get_nowait()
            except queue.Empty:
                break
            self._command(*cmd)
        if self._closing:
            self._shut()
            return None
        if self.disabled:
            return None
        return self._step(self.clock())

    def _open(self) -> None:
        self._opened = True
        try:
            self.mixer = self.make_mixer()
        except Exception as exc:               # noqa: BLE001
            self._fail(exc)
            return
        try:
            self._restore_leftover()
        except Exception as exc:               # noqa: BLE001
            self._fail(exc)

    def _command(self, kind: str, line_id) -> None:
        if kind == "close":
            self._closing = True
            return
        if self.disabled or self._closing:
            return
        now = self.clock()
        if kind == "start":
            self._active[line_id] = now
            self._release_at = None
            self._down(now)
        elif kind == "end":
            if self._active.pop(line_id, None) is not None and not self._active and self._engaged():
                self._release_at = now + HOLD_S
        elif kind == "release":
            self._active.clear()
            if self._engaged():
                self._release_at = now

    def _engaged(self) -> bool:
        return bool(self._held) or self.factor < 1.0

    def _down(self, now: float) -> None:
        fresh = not self._engaged()
        try:
            self._refresh()
        except SessionGone:
            pass
        except Exception as exc:               # noqa: BLE001
            self._fail(exc)
            return
        if not self._held:
            # No game playing sound: nothing to lower (and if the game's sessions went while it
            # was lowered, they were put back as they went: it is up again).
            self._up(now)
            return
        self._write_state()
        self._start_ramp(now, self.target, DOWN_S)
        if fresh:
            self._down_at = now
            self._note("down", percent=self.percent, sessions=len(self._held))

    def _refresh(self, adopt_new: bool = True) -> None:
        """The game's sessions now (the game may have restarted, or re-opened its sound). One held
        here that is no longer listed is put back (if its volume is still the one set here) and
        let go. A new one is taken with its volume as it is (adopt_new), unless it is the same
        game on the same device starting at the volume a session that went was lowered to
        (Windows remembers each program's volume): then that session's volume from before is
        carried over, so the new one comes back up to the driver's level too."""
        listed = list(self.mixer.sessions())
        seen, fresh = set(), []
        try:
            while listed:
                s = listed.pop(0)
                if s.key in seen or s.key in self._held:
                    seen.add(s.key)
                    s.release()                # held already: the one in hand is kept
                    continue
                seen.add(s.key)
                fresh.append(s)
        finally:
            for s in listed:                   # after an error: the rest are let go too
                s.release()
        gone = []
        for key in [k for k in self._held if k not in seen]:
            h = self._held.pop(key)
            self._let_go(h)
            gone.append(h)
        try:
            while fresh:
                s = fresh.pop(0)
                try:
                    v = s.get()
                except SessionGone:
                    s.release()
                    continue
                except Exception:
                    s.release()
                    raise
                donor = _donor(s, v, gone)
                if donor is not None:
                    gone.remove(donor)
                    h = _Held(s, donor.original)
                    h.last = v
                    self._held[s.key] = h
                elif adopt_new:
                    self._held[s.key] = _Held(s, v)
                else:
                    s.release()                # not the ducker's: it was not lowered here
        finally:
            for s in fresh:                    # after an error: the rest are let go too
                s.release()

    @staticmethod
    def _let_go(h: _Held) -> None:
        """A held session that went from the listing: back to its volume before if it is still
        the one set here (an expired session may still take it; Windows then remembers it for
        the game), then released. Errors here are not the ducker's to fail on."""
        try:
            if abs(h.last - h.original) > SAME and abs(h.session.get() - h.last) <= SAME:
                h.session.set(h.original)
        except Exception:                      # noqa: BLE001 - gone is gone
            pass
        try:
            h.session.release()
        except Exception:                      # noqa: BLE001
            pass

    def _start_ramp(self, now: float, to: float, full_s: float) -> None:
        span = 1.0 - self.target
        if abs(self.factor - to) < 1e-9 or span <= 0:
            # There already: set once more, so a session found at this call is lowered too and a
            # change the driver made since is seen.
            self._ramp = None
            self._apply(to)
            if to >= 1.0 and not self.disabled:
                self._up(now)
            return
        self._ramp = (self.factor, to, now, full_s * abs(self.factor - to) / span)

    def _step(self, now: float) -> float | None:
        for line_id, at in list(self._active.items()):
            if now - at > LONGEST_CALL_S:      # its end was never heard
                del self._active[line_id]
                if not self._active and self._engaged() and self._release_at is None:
                    self._release_at = now
        if self._release_at is not None and now >= self._release_at and not self._active:
            self._release_at = None
            self._recheck()
            if self.disabled:
                return None
            self._start_ramp(now, 1.0, UP_S)
        if self._ramp is not None:
            f0, f1, t0, dur = self._ramp
            x = 1.0 if dur <= 0 else min(1.0, max(0.0, (now - t0) / dur))
            self._apply(f0 + (f1 - f0) * x if x < 1.0 else f1)
            if self.disabled:
                return None
            if x >= 1.0:
                self._ramp = None
                if f1 >= 1.0:
                    self._up(now)
            else:
                return min(STEP_S, t0 + dur - now)
        if self._release_at is not None:
            return max(0.0, self._release_at - now)
        if self._active:
            return 1.0
        return None

    def _recheck(self) -> None:
        """Before coming back up: the game's sessions looked for again, so one that went while
        lowered is put back and its replacement brought up with the rest (no new ones taken)."""
        if not self._held:
            return
        try:
            self._refresh(adopt_new=False)
        except SessionGone:
            pass
        except Exception as exc:               # noqa: BLE001
            self._fail(exc)
            return
        if self._held:
            self._write_state()

    def _apply(self, factor: float) -> None:
        """Each held session to its volume before times `factor` (exactly it at 1), unless the
        driver has moved it since it was last set here: then it is theirs."""
        dropped = False
        for key, h in list(self._held.items()):
            try:
                now_v = h.session.get()
                if abs(now_v - h.last) > SAME:
                    self._held.pop(key)
                    h.session.release()
                    dropped = True
                    self._note("kept", process=h.session.process, volume=round(now_v, 3))
                    continue
                want = h.original if factor >= 1.0 else h.original * factor
                h.session.set(want)
                h.last = want
            except SessionGone:
                self._held.pop(key, None)
                h.session.release()
                dropped = True
            except Exception as exc:           # noqa: BLE001
                self._fail(exc)
                return
        self.factor = factor
        if dropped:
            if self._held:
                self._write_state()
            elif factor < 1.0 or self._ramp is not None:
                self._ramp = None
                self._up(self.clock(), quiet=True)

    def _up(self, now: float, quiet: bool = False) -> None:
        """Back to the driver's volume: let the sessions go and the state file with them."""
        for h in self._held.values():
            h.session.release()
        self._held.clear()
        self.factor, self._ramp, self._release_at = 1.0, None, None
        self._remove_state()
        if self._down_at is not None and not quiet:
            self._note("up", held_s=round(now - self._down_at, 2))
        self._down_at = None

    # -- stopping and failing ---------------------------------------------------------------------
    def _put_back(self) -> bool:
        """Every held session straight back to its volume before (not one the driver moved).
        True if all of them were."""
        ok = True
        for h in list(self._held.values()):
            try:
                if abs(h.session.get() - h.last) <= SAME:
                    h.session.set(h.original)
            except SessionGone:
                pass
            except Exception:                  # noqa: BLE001
                ok = False
            try:
                h.session.release()
            except Exception:                  # noqa: BLE001
                pass
        self._held.clear()
        return ok

    def _shut(self) -> None:
        if self.finished:
            return
        self.finished = True
        was_down, had = self._engaged(), bool(self._held)
        # The state file goes only with sessions put back here (one left by an earlier run that
        # could not be read is not this run's to remove).
        if self._put_back() and had:
            self._remove_state()
        if was_down and self._down_at is not None:
            self._note("up", held_s=round(self.clock() - self._down_at, 2), why="app stopping")
        self.factor, self._ramp, self._active = 1.0, None, {}
        if self.mixer is not None:
            try:
                self.mixer.close()
            except Exception:                  # noqa: BLE001
                pass
            self.mixer = None

    def _fail(self, exc: Exception) -> None:
        """An error from Windows: put back what can be, and off for the rest of the run (said once)."""
        if self.disabled:
            return
        self.disabled = f"{type(exc).__name__}: {exc}"[:120]
        had = bool(self._held)
        if self._put_back() and had:
            self._remove_state()
        self.factor, self._ramp, self._release_at, self._active = 1.0, None, None, {}
        self._note("off", why=type(exc).__name__)

    def _note(self, what: str, **fields) -> None:
        if self.note_to is not None:
            try:
                self.note_to(what, **fields)
            except Exception:                  # noqa: BLE001
                pass

    # -- the state file ---------------------------------------------------------------------------
    def _write_state(self) -> None:
        if self.state_path is None:
            return
        rows = [{"key": k, "pid": h.session.pid, "process": h.session.process,
                 "original": round(h.original, 6), "ducked": round(h.original * self.target, 6)}
                for k, h in self._held.items()]
        try:
            tmp = self.state_path.with_suffix(".tmp-duck")
            tmp.write_text(json.dumps({"sessions": rows}) + "\n", encoding="utf-8")
            os.replace(tmp, self.state_path)
        except OSError:
            pass                               # no file: a crash then leaves it lowered, nothing worse

    def _remove_state(self) -> None:
        if self.state_path is None:
            return
        try:
            self.state_path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass

    def _restore_leftover(self) -> None:
        """At start-up: a state file means the app stopped part way through a call. Each session in
        it is put back if its game process is still running and its volume is still the lowered
        one (or on the ramp between). The file goes either way."""
        restored = restore_leftover(self.mixer, self.state_path)
        if restored:
            self._note("restored", sessions=restored)


def _donor(s, volume: float, gone: list) -> _Held | None:
    """The held session that went which a new session `s` replaces: the same game (process name)
    on the same device, lowered when it went, and `s` starting at the volume it was lowered to."""
    process = str(getattr(s, "process", "") or "").lower()
    device = getattr(s, "device", None)
    for h in gone:
        if (str(getattr(h.session, "process", "") or "").lower() == process
                and getattr(h.session, "device", None) == device
                and h.last < h.original - SAME and abs(volume - h.last) <= SAME):
            return h
    return None


def restore_leftover(mixer, state_path: Path | None) -> int:
    """The state file's sessions put back (see Ducker._restore_leftover). Returns how many."""
    if state_path is None or not Path(state_path).is_file():
        return 0
    path = Path(state_path)
    try:
        rows = json.loads(path.read_text(encoding="utf-8")).get("sessions") or []
    except (OSError, ValueError, AttributeError):
        rows = []
    restored = 0
    sessions = mixer.sessions() if rows else []
    try:
        by_key = {s.key: s for s in sessions}
        for row in rows:
            if not isinstance(row, dict):
                continue
            s = by_key.get(row.get("key"))
            try:
                original, ducked = float(row["original"]), float(row["ducked"])
            except (KeyError, TypeError, ValueError):
                continue
            if s is None or s.pid != row.get("pid"):
                continue                       # that game process is not running any more
            name = mixer.running(s.pid)
            if not name or name.lower() != str(row.get("process", "")).lower():
                continue
            v = s.get()
            # The lowered volume, or part way along the ramp the app was making (never the
            # driver's own volume, nor anything above it or below the lowered one).
            on_ramp = ducked < original - SAME and ducked - SAME <= v < original - SAME
            if abs(v - ducked) <= SAME or on_ramp:
                s.set(original)
                restored += 1
    finally:
        for s in sessions:
            try:
                s.release()
            except Exception:                  # noqa: BLE001
                pass
    try:
        path.unlink()
    except OSError:
        pass
    return restored


def make(setting: dict | None, *, state_path: Path | None, note=None, make_mixer=None) -> Ducker | None:
    """The app's ducker, or None: off, 0%, not Windows, or a dry run (the tests: the real mixer is
    never made then). `make_mixer` is for tests."""
    if not setting or not setting.get("on") or not setting.get("percent"):
        return None
    if make_mixer is None:
        if os.environ.get(DRYRUN_ENV) or sys.platform != "win32":
            return None
        make_mixer = CoreAudioMixer
    return Ducker(make_mixer, percent=setting["percent"], state_path=state_path, note=note)


def restore_after_stop(state_path: Path | None, wait_s: float = 3.0) -> int:
    """The start window stopped the app (it is ended at once, part way through a call perhaps):
    put a lowered game back from the state file, as the next start would. Only when there is a
    state file, never in a dry run. Returns how many sessions were put back."""
    if state_path is None or not Path(state_path).is_file() or os.environ.get(DRYRUN_ENV) \
            or sys.platform != "win32":
        return 0
    result = [0]

    def work():
        mixer = None
        try:
            mixer = CoreAudioMixer()
            result[0] = restore_leftover(mixer, Path(state_path))
        except Exception:                      # noqa: BLE001
            pass
        finally:
            if mixer is not None:
                mixer.close()
    t = threading.Thread(target=work, daemon=True, name="game-volume-restore")
    t.start()
    t.join(wait_s)
    return result[0]


# -- Windows' Core Audio, through ctypes ----------------------------------------------------------
#
# The vtable slots, in the order the Windows SDK headers declare the methods (mmdeviceapi.h,
# audiopolicy.h, audioclient.h); IUnknown's QueryInterface, AddRef and Release are 0, 1 and 2.

CLSID_MMDeviceEnumerator = "BCDE0395-E52F-467C-8E3D-C4579291692E"
IID_IMMDeviceEnumerator = "A95664D2-9614-4F35-A746-DE8DB63617E6"
IID_IAudioSessionManager2 = "77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F"
IID_IAudioSessionControl2 = "BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D"
IID_ISimpleAudioVolume = "87CE5498-68D6-44E5-9215-6DA47EF883D8"
# The event context passed with every change made here, so the app's own changes can be told apart.
EVENT_CONTEXT = "6C1A4B0E-5D2F-4E7A-9B3C-2F8D0E1A7C55"

QUERY_INTERFACE, RELEASE = 0, 2
ENUM_AUDIO_ENDPOINTS = 3             # IMMDeviceEnumerator: EnumAudioEndpoints, GetDefaultAudioEndpoint, GetDevice, ...
COLLECTION_GET_COUNT, COLLECTION_ITEM = 3, 4          # IMMDeviceCollection
DEVICE_ACTIVATE, DEVICE_GET_ID = 3, 5                 # IMMDevice: Activate, OpenPropertyStore, GetId, GetState
MANAGER2_GET_SESSION_ENUMERATOR = 5  # IAudioSessionManager: GetAudioSessionControl, GetSimpleAudioVolume; then 2's
SESSIONS_GET_COUNT, SESSIONS_GET_SESSION = 3, 4       # IAudioSessionEnumerator
CONTROL_GET_STATE = 3                # IAudioSessionControl: GetState, GetDisplayName, ... (3 to 11)
CONTROL2_GET_SESSION_ID = 12         # IAudioSessionControl2: GetSessionIdentifier, then:
CONTROL2_GET_INSTANCE_ID, CONTROL2_GET_PROCESS_ID = 13, 14   # GetSessionInstanceIdentifier, GetProcessId
VOLUME_SET_MASTER, VOLUME_GET_MASTER = 3, 4           # ISimpleAudioVolume: Set/GetMasterVolume, Set/GetMute

E_RENDER, DEVICE_STATE_ACTIVE, CLSCTX_ALL = 0, 1, 0x17
COINIT_MULTITHREADED = 0
RPC_E_CHANGED_MODE = -2147417850     # 0x80010106
AUDCLNT_E_DEVICE_INVALIDATED = -2004287484   # 0x88890004
SESSION_EXPIRED = 2                  # AudioSessionStateExpired
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
ERROR_ACCESS_DENIED = 5
CTRL_CLOSE_EVENT, CTRL_LOGOFF_EVENT, CTRL_SHUTDOWN_EVENT = 2, 5, 6
# Windows ends a process whose console window is being closed about 5 seconds after it tells it; the
# close handler waits at most this long for what it runs, then lets Windows go on.
CONSOLE_CLOSE_WAIT_S = 4.0


def name_from_identifier(identifier: str | None) -> str | None:
    """The program's file name from a session identifier (GetSessionIdentifier), which is
    "{device}|<the program's path>%b{...}": "Le Mans Ultimate.exe". None if it has none (the
    system sounds)."""
    if not identifier or "|" not in identifier:
        return None
    path = identifier.split("|", 2)[1].split("%b", 1)[0]
    name = path.replace("/", "\\").rsplit("\\", 1)[-1].strip()
    return name if name.lower().endswith(".exe") else None


def console_close_handler(close, wait_s: float = CONSOLE_CLOSE_WAIT_S):
    """For SetConsoleCtrlHandler: when the console window is closed (or Windows logs off or shuts
    down), `close()` runs first (the app's console_close: a lowered game back up, a data run
    written to the car book, the radio log closed). It runs on a thread of its own and is waited
    for `wait_s` seconds at most, so the close never hangs past the grace Windows gives. Ctrl+C is
    left to Python (it stops the app through its normal finish). Always lets Windows carry on as
    usual."""
    def run() -> None:
        try:
            close()
        except Exception:                      # noqa: BLE001 - the window is closing whatever happens
            pass

    def handler(event) -> bool:
        if event in (CTRL_CLOSE_EVENT, CTRL_LOGOFF_EVENT, CTRL_SHUTDOWN_EVENT):
            try:
                t = threading.Thread(target=run, name="console-close", daemon=True)
                t.start()
                t.join(max(0.0, wait_s))
            except Exception:                  # noqa: BLE001 - (no thread: nothing more to do)
                pass
        return False
    return handler


def watch_console_close(close):
    """Register console_close_handler(close) with Windows (server.serve gives it the app's
    console_close). Returns the callback (keep it: if it is collected Windows calls freed memory),
    or None (not Windows, or refused)."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        handler_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)
        callback = handler_type(console_close_handler(close))
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.SetConsoleCtrlHandler.argtypes = (handler_type, wintypes.BOOL)
        kernel32.SetConsoleCtrlHandler.restype = wintypes.BOOL
        return callback if kernel32.SetConsoleCtrlHandler(callback, True) else None
    except (OSError, AttributeError):
        return None


class ComError(OSError):
    def __init__(self, hr: int, what: str):
        super().__init__(f"{what} failed (0x{hr & 0xFFFFFFFF:08X})")
        self.hr = hr


def _com():
    """ctypes, the GUID structure and our own handles on ole32 and kernel32 (not the shared windll
    ones, so other modules' argument types are never changed)."""
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16), ("Data3", ctypes.c_uint16),
                    ("Data4", ctypes.c_ubyte * 8)]

    ole32 = ctypes.WinDLL("ole32")
    ole32.CoInitializeEx.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoUninitialize.argtypes = ()
    ole32.CoUninitialize.restype = None
    ole32.CoCreateInstance.argtypes = (ctypes.POINTER(GUID), ctypes.c_void_p, ctypes.c_uint32,
                                       ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))
    ole32.CoCreateInstance.restype = ctypes.c_long
    ole32.CoTaskMemFree.argtypes = (ctypes.c_void_p,)
    ole32.CoTaskMemFree.restype = None
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                    ctypes.POINTER(wintypes.DWORD))
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    return ctypes, wintypes, GUID, ole32, kernel32


class _CoreSession:
    """One game session's ISimpleAudioVolume, held while it is lowered."""

    def __init__(self, mixer: "CoreAudioMixer", volume_ptr, key: str, pid: int, process: str,
                 device: str | None = None):
        self._m, self._ptr = mixer, volume_ptr
        self.key, self.pid, self.process, self.device = key, pid, process, device

    def get(self) -> float:
        c = self._m.ctypes
        level = c.c_float()
        self._m.call(self._ptr, VOLUME_GET_MASTER, "GetMasterVolume", (c.POINTER(c.c_float),), c.byref(level))
        return float(level.value)

    def set(self, value: float) -> None:
        c = self._m.ctypes
        self._m.call(self._ptr, VOLUME_SET_MASTER, "SetMasterVolume", (c.c_float, c.POINTER(self._m.GUID)),
                     max(0.0, min(1.0, float(value))), c.byref(self._m.event_context))

    def release(self) -> None:
        if self._ptr:
            self._m.release(self._ptr)
            self._ptr = None


class CoreAudioMixer:
    """The Windows volume mixer: every audio session on every active output device. Made, used
    and closed on one thread (COM is started there, multithreaded apartment)."""

    def __init__(self):
        if sys.platform != "win32":
            raise OSError("the volume mixer is Windows only")
        self.ctypes, self.wintypes, self.GUID, self.ole32, self.kernel32 = _com()
        hr = self.ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
        if hr < 0 and hr != RPC_E_CHANGED_MODE:
            raise ComError(hr, "CoInitializeEx")
        self._uninit = hr >= 0
        self.event_context = self.guid(EVENT_CONTEXT)
        # Programs Windows would not open (anti-cheat can refuse it), named from their sound
        # session's identifier instead: pid -> name, filled in by each listing.
        self.named_from_session: dict[int, str] = {}
        self.unnamed: set[int] = set()
        self._said_unnamed = False
        self._enum = self.ctypes.c_void_p()
        try:
            hr = self.ole32.CoCreateInstance(self.ctypes.byref(self.guid(CLSID_MMDeviceEnumerator)), None,
                                             CLSCTX_ALL, self.ctypes.byref(self.guid(IID_IMMDeviceEnumerator)),
                                             self.ctypes.byref(self._enum))
            if hr < 0:
                raise ComError(hr, "CoCreateInstance(MMDeviceEnumerator)")
        except Exception:
            self.close()
            raise

    # plumbing
    def guid(self, text: str):
        return self.GUID.from_buffer_copy(uuid.UUID(text).bytes_le)

    def call(self, ptr, index: int, what: str, argtypes: tuple, *args) -> int:
        c = self.ctypes
        vtable = c.cast(ptr, c.POINTER(c.POINTER(c.c_void_p))).contents
        fn = c.WINFUNCTYPE(c.c_long, c.c_void_p, *argtypes)(vtable[index])
        hr = fn(ptr, *args)
        if hr == AUDCLNT_E_DEVICE_INVALIDATED:
            raise SessionGone(what)
        if hr < 0:
            raise ComError(hr, what)
        return hr

    def release(self, ptr) -> None:
        c = self.ctypes
        if not ptr:
            return
        vtable = c.cast(ptr, c.POINTER(c.POINTER(c.c_void_p))).contents
        c.WINFUNCTYPE(c.c_ulong, c.c_void_p)(vtable[RELEASE])(ptr)

    def _out_ptr(self, ptr, index: int, what: str, *args, argtypes: tuple = ()):
        c = self.ctypes
        out = c.c_void_p()
        self.call(ptr, index, what, argtypes + (c.POINTER(c.c_void_p),), *args, c.byref(out))
        return out

    def _query(self, ptr, iid: str, what: str):
        c = self.ctypes
        return self._out_ptr(ptr, QUERY_INTERFACE, what, c.byref(self.guid(iid)),
                             argtypes=(c.POINTER(self.GUID),))

    def _string(self, ptr, index: int, what: str) -> str:
        c = self.ctypes
        out = c.c_void_p()
        self.call(ptr, index, what, (c.POINTER(c.c_void_p),), c.byref(out))
        try:
            return c.wstring_at(out.value) if out.value else ""
        finally:
            if out.value:
                self.ole32.CoTaskMemFree(out)

    def running(self, pid: int) -> str | None:
        """The process's file name ("Le Mans Ultimate.exe") if it is running, else None. A process
        Windows will not open (access denied: it is running) has the name its sound session gave
        in the last listing, if any."""
        c, w = self.ctypes, self.wintypes
        if not pid:
            return None
        handle = self.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            if c.get_last_error() == ERROR_ACCESS_DENIED:
                return self.named_from_session.get(pid)
            return None
        try:
            buf = c.create_unicode_buffer(1024)
            size = w.DWORD(len(buf))
            if not self.kernel32.QueryFullProcessImageNameW(handle, 0, buf, c.byref(size)):
                return None
            return buf.value.replace("/", "\\").rsplit("\\", 1)[-1]
        finally:
            self.kernel32.CloseHandle(handle)

    # the sessions
    def _each_session(self):
        """(device number, device id, IAudioSessionControl2 pointer) for every session on every
        active output device. The caller releases each control; the rest is released here."""
        c = self.ctypes
        devices = self._out_ptr(self._enum, ENUM_AUDIO_ENDPOINTS, "EnumAudioEndpoints", E_RENDER,
                                DEVICE_STATE_ACTIVE, argtypes=(c.c_int, c.c_uint32))
        try:
            count = c.c_uint32()
            self.call(devices, COLLECTION_GET_COUNT, "IMMDeviceCollection.GetCount",
                      (c.POINTER(c.c_uint32),), c.byref(count))
            for d in range(count.value):
                device = self._out_ptr(devices, COLLECTION_ITEM, "IMMDeviceCollection.Item", d,
                                       argtypes=(c.c_uint32,))
                manager = sessions = None
                try:
                    device_id = self._string(device, DEVICE_GET_ID, "IMMDevice.GetId")
                    try:
                        manager = self._out_ptr(device, DEVICE_ACTIVATE, "IMMDevice.Activate",
                                                c.byref(self.guid(IID_IAudioSessionManager2)), CLSCTX_ALL, None,
                                                argtypes=(c.POINTER(self.GUID), c.c_uint32, c.c_void_p))
                    except (ComError, SessionGone):
                        continue               # a device with no sessions to give (it went, or it never has)
                    sessions = self._out_ptr(manager, MANAGER2_GET_SESSION_ENUMERATOR, "GetSessionEnumerator")
                    n = c.c_int()
                    self.call(sessions, SESSIONS_GET_COUNT, "IAudioSessionEnumerator.GetCount",
                              (c.POINTER(c.c_int),), c.byref(n))
                    for i in range(n.value):
                        control = self._out_ptr(sessions, SESSIONS_GET_SESSION, "GetSession", i,
                                                argtypes=(c.c_int,))
                        try:
                            control2 = self._query(control, IID_IAudioSessionControl2,
                                                   "QueryInterface(IAudioSessionControl2)")
                        finally:
                            self.release(control)
                        yield d, device_id, control2
                finally:
                    for p in (sessions, manager, device):
                        if p is not None:
                            self.release(p)
        finally:
            self.release(devices)

    def _name(self, pid: int, control2) -> str | None:
        """The session's program: from the process itself, else from the session's identifier
        (the process could not be opened). Said once on the console when that happens for a game."""
        name = self.running(pid)
        if name:
            return name
        name = self._session_name(control2)
        if not name:
            self.unnamed.add(pid)
            return None
        self.named_from_session[pid] = name
        if is_game(name) and not self._said_unnamed:
            self._said_unnamed = True
            print(f"Game volume: Windows would not open {name} (process {pid}); "
                  "it is named from its sound session instead", flush=True)
        return name

    def _session_name(self, control2) -> str | None:
        """The program as the session's identifier names it, or None (none in it, or unreadable:
        a session that cannot be named is simply not the game's)."""
        try:
            return name_from_identifier(self._string(control2, CONTROL2_GET_SESSION_ID, "GetSessionIdentifier"))
        except (ComError, SessionGone):
            return None

    def _describe(self, control2) -> tuple[int, int, str]:
        """(pid, state, instance identifier) of a session."""
        c = self.ctypes
        pid, state = c.c_uint32(), c.c_int()
        self.call(control2, CONTROL2_GET_PROCESS_ID, "GetProcessId", (c.POINTER(c.c_uint32),), c.byref(pid))
        self.call(control2, CONTROL_GET_STATE, "GetState", (c.POINTER(c.c_int),), c.byref(state))
        instance = self._string(control2, CONTROL2_GET_INSTANCE_ID, "GetSessionInstanceIdentifier")
        return int(pid.value), int(state.value), instance

    def sessions(self) -> list:
        """The game's sessions (not expired), each holding its ISimpleAudioVolume."""
        out = []
        self.named_from_session, self.unnamed = {}, set()
        each = self._each_session()
        try:
            for _d, device_id, control2 in each:
                try:
                    pid, state, instance = self._describe(control2)
                    if state == SESSION_EXPIRED or not pid:
                        continue
                    name = self._name(pid, control2)
                    if not is_game(name):
                        continue
                    volume = self._query(control2, IID_ISimpleAudioVolume, "QueryInterface(ISimpleAudioVolume)")
                    # The key: a hash of the session's own identifier (which has the game's folder in
                    # it), so the state file holds no folder names.
                    key = hashlib.sha1(f"{device_id}|{instance}".encode("utf-8")).hexdigest()[:16]
                    device = hashlib.sha1(device_id.encode("utf-8")).hexdigest()[:12]
                    out.append(_CoreSession(self, volume, key, pid, name, device))
                finally:
                    self.release(control2)
        except Exception:
            for s in out:
                s.release()
            raise
        finally:
            each.close()                       # the devices and enumerators are released now
        return out

    def all_sessions(self) -> list[dict]:
        """Every session on every active output device, read only: {"device", "pid", "process",
        "state", "volume", "session_name"} (session_name: the program as its session identifier
        names it, the fallback for a process Windows will not open). For the check tool
        (tools/game_volume_check.py); nothing is set."""
        c = self.ctypes
        rows = []
        self.named_from_session, self.unnamed = {}, set()
        each = self._each_session()
        try:
            for d, _device_id, control2 in each:
                try:
                    pid, state, _instance = self._describe(control2)
                    session_name = self._session_name(control2)
                    volume = self._query(control2, IID_ISimpleAudioVolume, "QueryInterface(ISimpleAudioVolume)")
                    try:
                        level = c.c_float()
                        self.call(volume, VOLUME_GET_MASTER, "GetMasterVolume", (c.POINTER(c.c_float),),
                                  c.byref(level))
                    finally:
                        self.release(volume)
                    rows.append({"device": d, "pid": pid, "session_name": session_name,
                                 "process": "System sounds" if not pid else (self._name(pid, control2) or "?"),
                                 "state": {0: "inactive", 1: "active", 2: "expired"}.get(state, str(state)),
                                 "volume": round(float(level.value), 3)})
                finally:
                    self.release(control2)
        finally:
            each.close()                       # the devices and enumerators are released now
        return rows

    def close(self) -> None:
        if getattr(self, "_enum", None) is not None and self._enum.value:
            self.release(self._enum)
            self._enum = self.ctypes.c_void_p()
        if getattr(self, "_uninit", False):
            self._uninit = False
            self.ole32.CoUninitialize()
