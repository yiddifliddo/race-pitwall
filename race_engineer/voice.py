"""The engineer's voice: how a call is worded aloud, the order calls are said in, and which voice
says them.

Two voices, behind one Speaker:
  - Piper ("en_GB-vctk-medium", a neural British voice) runs in voice_helper.py, a separate
    process that loads the voice once and keeps it loaded. This module never imports the speech
    engine: it talks to the helper over its stdin and stdout, one JSON object a line.
  - Windows' own voice, through a hidden PowerShell process, as before.
Only the voice chosen in the settings speaks: neither ever takes over from the other. While the
Piper helper is loading or has stopped, its lines are kept (Speaker._held, the same rules as a
waiting line below) and said by it once it is back; it is started again by itself.

The order calls are said in (Announcer, the same rules for both voices). Three levels:
urgent (2: anything about the stop or the tyres), traffic (1: a faster car behind, a blue flag,
traffic.py) and info (0: gaps, sectors, the weather).
  - an urgent call cuts off an info line being said and drops the info lines waiting;
  - an urgent call never cuts off another urgent call, nor a traffic call: it waits its turn,
    but goes ahead of every traffic and info line still waiting;
  - a traffic call cuts off an info line being said (the waiting ones stay, behind it), goes
    ahead of waiting info lines, and never cuts off an urgent call;
  - a line may carry its own stale limit: a traffic call not started within it is dropped
    rather than said late ("Hypercar, 1 second." a second late is wrong);
  - a line may carry a tag: a new line with the same tag drops the one still waiting (the 1 s
    call replaces a 3 s call that has not been said yet);
  - an info line more than 8 seconds old when its turn comes is dropped; an info call with live
    figures in it (the gaps, the tread, the temperatures: radio.py, pitcalls.py) carries a stale
    limit of LIVE_STALE_S (3 s) instead, so it is dropped rather than said with old figures. The
    app hands those calls over only when the voice is free (Speaker.free(): nothing being said,
    nothing waiting), so the limit is for an urgent or traffic call that comes in front of one.
    The limit is checked when a line's turn comes and again once its speech is made, just before
    it starts (making it takes a moment);
  - an urgent line with no limit of its own may wait URGENT_STALE_S (30 s), then it is dropped:
    nothing is said that late;
  - a line may carry the moment it stops being true (`until`, over()): a box call is for the
    car's way to the pit entry of its lap ({"at": lap + the pit entry's share of the lap, "track":
    True}), a countdown line for the lap it was made on ({"lap": 12}). The app tells the voice
    where the car is every update (Speaker.set_moment: the lap, the share of it and the pit lane)
    and a line waiting past its moment is dropped then, and again checked when its turn comes and
    just before it starts: "Box, box." is never said after the pit entry, nor "Box next lap."
    after the line. A line already being said is never cut off for it;
  - a new session drops every line still waiting (Speaker.clear): none of the last session's
    calls is said in the new one. A line being said is let finish;
  - a line counts as said only once it has been said to the end ("done"). One cut off part way
    ("interrupted") or dropped unsaid behind another line (LOST_WHY: stale, a more urgent call)
    is lost (lost_line()): the part of the app that made it hears so (the radio log's owner, through
    the app) and says it again once, if it is still true and fresh then (radio.py, pitcalls.py,
    traffic.py). A line replaced by a newer one, no longer true, or dropped for a new session is
    not lost.

Each line may carry the call's number in the session (`cid`), when its figures were read
(`worded_at`, the PC's clock) and the radio log it belongs to (`owner`): Speaker.on_event(line,
status, info) reports "queued", "playing", "done", "interrupted", "dropped", "error" and "held"
(kept until the Piper voice is back) for every line, from either voice, with "voice": "piper" or
"windows", the voice that has it (the radio log, radiolog.py).

Numbers are worded for speech only when said (spoken()): "Fuel ratio 0.60." is said "Fuel ratio
nought point sixty." (both places, as the game's menu shows it); the screens and the API keep the
text as it was.

RACE_ENGINEER_VOICE_DRYRUN=<folder>: nothing is played. Each line is written to that folder as a
WAV file instead, by whichever voice says it. Standard library only.
"""
from __future__ import annotations

import base64
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

DRYRUN_ENV = "RACE_ENGINEER_VOICE_DRYRUN"
VOICE_NAME = "en_GB-vctk-medium"
# The VCTK speakers offered in the start window and on /setup (any VCTK id in the voice works from the
# command line).
SPEAKERS = {"p254": "Surrey male", "p226": "Surrey male", "p232": "Southern English male",
            "p228": "Southern English female"}
SPEEDS = (0.75, 0.85, 1.0)            # offered on /setup
# What "Test voice" says (POST /api/voice {"test": true}, the pit screen, /setup and the start window).
TEST_LINE = "Race engineer voice check. Box this lap."
SPEED_MIN, SPEED_MAX = 0.6, 1.3
DEFAULT_SPEAKER, DEFAULT_SPEED = "p254", 0.85
ENGINES = ("piper", "windows")
SPEAKER_ID = re.compile(r"^p\d{3}$")
STALE_S = 8.0                          # an info line older than this when its turn comes is dropped
LIVE_STALE_S = 3.0                     # ... or this, for a call with live figures (gaps, tread, temperatures)
URGENT_STALE_S = 30.0                  # an urgent line with no limit of its own, waiting longer than this: dropped
# Why a line was dropped when it was lost rather than no longer wanted: it waited past its limit
# behind another line, or a more urgent call took its place. A line replaced by a newer one about
# the same thing ("a newer call came"), no longer true at the car's moment (over()), or dropped for
# a new session is not lost: nothing is to be said again for it.
LOST_WHY = ("stale", "an urgent call came", "a traffic call came", "a more urgent call came",
            "an urgent call went to the other voice")   # (the Piper helper's, voice_helper.py drop_info)
UNSAYABLE = "the voice could not say it"   # a line the Piper helper failed, or stopped on, TRIES times
TRIES = 3
CHANGED = "another voice was chosen"        # the helper gives back the lines it has not begun (give_back)


def lost_line(status: str, why: str | None = None) -> bool:
    """A voice's report on a line (on_event) says it was lost: cut off part way ("interrupted"), or
    dropped unsaid for one of LOST_WHY. The callers that made it (radio.py, pitcalls.py, traffic.py)
    count it as not said, and say it again once if it is still true and fresh."""
    return status == "interrupted" or (status == "dropped" and why in LOST_WHY)


# -- how numbers are said -------------------------------------------------------------------------

_ONES = ["nought", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
         "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
         "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def number_words(n: int) -> str:
    """A whole number in British words: 0 "nought", 14 "fourteen", 85 "eighty-five", 120 "one
    hundred and twenty", 1005 "one thousand and five". A million or more is said digit by digit."""
    if n < 0:
        return "minus " + number_words(-n)
    if n < 20:
        return _ONES[n]
    if n < 100:
        tens, ones = divmod(n, 10)
        return _TENS[tens] + ("-" + _ONES[ones] if ones else "")
    if n < 1000:
        hundreds, rest = divmod(n, 100)
        return _ONES[hundreds] + " hundred" + (" and " + number_words(rest) if rest else "")
    if n < 1_000_000:
        thousands, rest = divmod(n, 1000)
        tail = "" if not rest else (" and " if rest < 100 else " ") + number_words(rest)
        return number_words(thousands) + " thousand" + tail
    return " ".join(_ONES[int(d)] for d in str(n))


def decimal_words(whole: str, frac: str) -> str:
    """"0", "95" -> "nought point nine five"; "31", "42" -> "thirty-one point four two". The digits
    after the point are said one by one; a nought inside them is said ("1.05" "one point nought
    five") but trailing noughts are not, as on race radio ("8.0" "eight", "1.20" "one point two",
    "9.50" "nine point five")."""
    frac = frac.rstrip("0")
    if not frac:
        return number_words(int(whole))
    return number_words(int(whole)) + " point " + " ".join(_ONES[int(d)] for d in frac)


def ratio_words(whole: str, tens: str, units: str) -> str:
    """A fuel ratio as the game's menu shows it, two places, said as a driver reads it: "0", "6", "0"
    -> "nought point sixty", "0", "9", "5" -> "nought point ninety-five", "1", "0", "5" -> "one point
    nought five"."""
    if tens == "0":
        return number_words(int(whole)) + " point nought " + _ONES[int(units)]
    return number_words(int(whole)) + " point " + number_words(int(tens + units))


def spoken(text: str) -> str:
    """A call worded for the voice, British style, numbers in words:
        "Fuel ratio 0.60."              -> "Fuel ratio nought point sixty." (ratio_words: in a line
                                           about the fuel ratio, the 0.xx or 1.xx after "ratio",
                                           "Set" or "are on" keeps both places)
        "Burn 0.95 seconds."            -> "Burn nought point nine five seconds."
        "Rejoin P14."                   -> "Rejoin P fourteen."
        "Fastest sector 2, 1 minute 2.35." -> "Fastest sector two, one minute two point three five."
        "Energy to 85 percent." / "85%" -> "Energy to eighty-five percent."
        "#93" / "car #93"               -> "car ninety-three"
        "Gap behind 8.0 seconds."       -> "Gap behind eight seconds."
        "Lap 1:49.3." / "1:05.2"        -> "Lap one forty-nine point three." / "one oh five point two"
        "2:00.4"                        -> "two oh oh point four"
    Only for saying: the screens and the API keep the text as it was."""
    # A lap time, minutes:seconds: "1:49.3" is said "one forty-nine point three", "1:05.2" "one oh five...".
    # "2:00.4" "two oh oh point four". Not a clock time with seconds ("1:59:53"): that is left as it is.
    def _lap(m):
        tens, units, frac = m.group(2), m.group(3), m.group(4) or ""
        if tens == "0" and units == "0":
            return f"{m.group(1)} oh oh" + (f" point {frac[1:]}" if frac else "")
        if tens == "0":
            return f"{m.group(1)} oh {units}{frac}"
        return f"{m.group(1)} {tens}{units}{frac}"
    text = re.sub(r"(?<![:\d])(\d+):(\d)(\d)(\.\d+)?(?![:\d])", _lap, text)
    text = re.sub(r"(?i)\b(car)\s*#\s*(?=\d)", r"\1 ", text)                   # "car #93": "car" once
    text = re.sub(r"#\s*(?=\d)", "car ", text)
    text = re.sub(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", " ", text)      # P14 -> P 14
    text = re.sub(r"(\d)\s*%", r"\1 percent", text)
    text = re.sub(r"(?<![\w.])-(?=\d)", "minus ", text)
    if re.search(r"(?i)ratio", text):            # the fuel ratio, as the menu shows it: "nought point sixty"
        # Only the figure that follows "ratio", "Set" or "are on" ("Fuel ratio 0.82.", "Fuel ratio too
        # low. Set 0.82.", the data run's "This car needs fuel ratio 0.82. You are on 0.60: ..."): any
        # other figure in the line is said as ever.
        text = re.sub(r"(?i)(\b(?:ratio|set|are on)\b\D{0,16}?)(?<![\d.])([01])\.(\d)(\d)(?!\d|\.\d)",
                      lambda m: m.group(1) + ratio_words(*m.groups()[1:]), text)
    text = re.sub(r"(?<![\d.])(\d+)\.(\d+)(?!\d)", lambda m: decimal_words(m.group(1), m.group(2)), text)
    text = re.sub(r"\d+", lambda m: number_words(int(m.group())), text)
    return re.sub(r"\s+", " ", text).strip()


def plain(text: str) -> str:
    """Only plain words and figures reach a voice: nothing a shell or the helper could read as code."""
    return re.sub(r"[^A-Za-z0-9.,:%+'#-]+", " ", text).strip()


def windows_rate(speed: float) -> int:
    """The Windows voice's Rate (-10 to 10) for a speed. The default speed (0.85) is Rate 1, the
    rate it always had; a Rate step is about 11.6% (Rate 10 is three times as fast as Rate 0)."""
    return max(-10, min(10, 1 + round(10 * math.log(speed / DEFAULT_SPEED) / math.log(3))))


# -- the order calls are said in ------------------------------------------------------------------

URGENT, TRAFFIC, INFO = 2, 1, 0      # the three levels (see the module's notes)


@dataclass
class Line:
    text: str                          # as it is to be said (worded)
    urgent: bool
    at: float                          # when it was asked for (the Announcer's clock)
    id: int = 0
    speaker: str | None = None
    speed: float | None = None
    extra: dict = field(default_factory=dict)
    priority: int | None = None        # URGENT, TRAFFIC or INFO; None: from `urgent`
    stale_s: float | None = None       # dropped if not started this long after `at` (None: the usual rule)
    tag: str | None = None             # a new line with the same tag drops this one while it waits
    cid: int | None = None             # the call's number in the session (the radio log)
    worded_at: float | None = None     # when the figures in its words were read (time.time())
    owner: object = None               # the radio log of the session that made it (its events go there)
    until: dict | None = None          # the moment it stops being true (over()); None: only its time limit

    @property
    def rank(self) -> int:
        if self.priority in (URGENT, TRAFFIC, INFO):
            return self.priority
        return URGENT if self.urgent else INFO


def _num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def line_limit(line: Line, stale_s: float = STALE_S) -> float:
    """How long a line may wait before it starts: its own limit, else URGENT_STALE_S for an urgent
    line and the info limit (8 s) for the others."""
    if line.stale_s is not None:
        return line.stale_s
    return URGENT_STALE_S if line.rank == URGENT else stale_s


def clean_until(until) -> dict | None:
    """A line's `until` with only what is valid in it (None: nothing valid). "lap": the lap the line
    is for (a whole number), "at": the place round the race it is true until (laps, the lap number
    plus the share of the lap), "track": true while the car is out of the pit lane."""
    if not isinstance(until, dict):
        return None
    out: dict = {}
    if isinstance(until.get("lap"), int) and not isinstance(until["lap"], bool):
        out["lap"] = until["lap"]
    if _num(until.get("at")):
        out["at"] = float(until["at"])
    if until.get("track") is True:
        out["track"] = True
    return out or None


def clean_moment(moment) -> dict | None:
    """Where the car is (Speaker.set_moment), only what is valid: "lap" (the lap in progress),
    "frac" (the share of it done, 0 to 1), "in_pit" (in the pit lane). None: nothing known."""
    if not isinstance(moment, dict):
        return None
    out: dict = {}
    if isinstance(moment.get("lap"), int) and not isinstance(moment["lap"], bool):
        out["lap"] = moment["lap"]
    if _num(moment.get("frac")) and 0.0 <= moment["frac"] <= 1.0:
        out["frac"] = float(moment["frac"])
    if isinstance(moment.get("in_pit"), bool):
        out["in_pit"] = moment["in_pit"]
    return out or None


def over(until: dict | None, moment: dict | None) -> str | None:
    """Why a line is no longer true at this moment, or None (still true, or not known): the car
    is in the pit lane ("track"), the lap it was for is over ("lap"), or the car has reached the
    place it was true until ("at": the pit entry of the lap the box call was for)."""
    if not until or not moment:
        return None
    if until.get("track") and moment.get("in_pit"):
        return "the car is in the pit lane"
    lap = moment.get("lap")
    if "lap" in until and lap is not None and lap != until["lap"]:
        return "the lap it was for is over"
    if "at" in until and lap is not None and moment.get("frac") is not None \
            and lap + moment["frac"] >= until["at"]:
        return "past the pit entry"
    return None


class Announcer:
    """Says lines one at a time through a player, urgent ones first (see the module's rules).

    The player: prepare(line) -> handle (may take a while: the speech is made here, outside the
    lock), start(handle) (starts it and returns at once), busy() -> bool, stop(). `on_event(line,
    status, info)` hears "playing", "done", "interrupted", "dropped" and "error" for each line; it
    is called with the lock held and must not call back into the Announcer. `gate()`, if given,
    says whether the next line may start: False while another voice is talking (the line waits).
    thread=False leaves the stepping to the caller (pump()), for tests with a fake clock.
    `moment`: where the car is (set_moment), for the lines that carry an `until` (over()).
    """

    def __init__(self, player, *, clock=time.monotonic, stale_s: float = STALE_S, on_event=None,
                 thread: bool = True, gate=None):
        self.player, self.clock, self.stale_s = player, clock, stale_s
        self.on_event = on_event
        self.gate = gate
        self.queue: deque = deque()
        self.current: Line | None = None
        self.lock = threading.Lock()
        self.moment: dict | None = None
        self._preparing: Line | None = None
        self._superseded: str | None = None      # why the line being made is not to be started
        self._wake = threading.Event()
        self._closed = False
        if thread:
            threading.Thread(target=self._run, daemon=True, name="announcer").start()

    def _event(self, line: Line, status: str, **info) -> None:
        if self.on_event:
            try:
                self.on_event(line, status, info)
            except Exception:                    # noqa: BLE001 - a report must never stop the voice
                pass

    def add(self, line: Line) -> None:
        with self.lock:
            rank = line.rank
            if rank == URGENT:
                self._cut_info("an urgent call came")
            elif rank == TRAFFIC:
                self._cut_info("a traffic call came", drop_waiting=False)
            if line.tag is not None:             # the newer line about the same thing replaces a waiting one
                keep = deque()
                for old in self.queue:
                    if old.tag == line.tag:
                        self._event(old, "dropped", why="a newer call came")
                    else:
                        keep.append(old)
                self.queue = keep
            # Ahead of every waiting line of a lower level, behind those of its own level and above.
            at = len(self.queue)
            for i, old in enumerate(self.queue):
                if old.rank < rank:
                    at = i
                    break
            self.queue.insert(at, line)
        self._wake.set()

    def cut_info(self, why: str = "an urgent call came", drop_waiting: bool = True) -> None:
        """Stop an info line being said and drop the waiting ones (an urgent call went elsewhere).
        drop_waiting=False: only the one being said (a traffic call went elsewhere)."""
        with self.lock:
            self._cut_info(why, drop_waiting)

    def _cut_info(self, why: str, drop_waiting: bool = True) -> None:
        cur = self.current
        if cur is not None and cur.rank == INFO:
            try:
                self.player.stop()
            except Exception:                    # noqa: BLE001
                pass
            self.current = None
            self._event(cur, "interrupted", why=why)
        if drop_waiting:
            keep = deque()
            for line in self.queue:
                if line.rank > INFO:
                    keep.append(line)
                else:
                    self._event(line, "dropped", why=why)
            self.queue = keep
        if self._preparing is not None and self._preparing.rank == INFO:
            self._superseded = "a more urgent call came"

    def set_moment(self, moment: dict | None) -> None:
        """Where the car is now (clean_moment): the lines waiting that are no longer true then are
        dropped (over()); the one being said is let finish. Kept for the lines still to come."""
        with self.lock:
            self.moment = clean_moment(moment)
            keep = deque()
            for line in self.queue:
                why = over(line.until, self.moment)
                if why is None:
                    keep.append(line)
                else:
                    self._event(line, "dropped", why=why)
            self.queue = keep
            if self._preparing is not None and over(self._preparing.until, self.moment):
                self._superseded = over(self._preparing.until, self.moment)
        self._wake.set()

    def clear(self, why: str = "session over") -> None:
        """Drop every line still waiting (a new session): the one being said is let finish (an urgent
        line is never cut off), the one being made is not started."""
        with self.lock:
            for line in self.queue:
                self._event(line, "dropped", why=why)
            self.queue.clear()
            if self._preparing is not None:
                self._superseded = why
            self.moment = None

    def take_waiting(self) -> list:
        """The lines waiting, no longer this voice's: another voice was chosen (Speaker.configure)."""
        with self.lock:
            lines = list(self.queue)
            self.queue.clear()
        return lines

    def urgent_busy(self) -> bool:
        """An urgent line is being said, made or waiting (a traffic call would wait behind it)."""
        with self.lock:
            return any(line is not None and line.rank == URGENT
                       for line in (self.current, self._preparing, *self.queue))

    def _past(self, line: Line) -> str | None:
        """Why the line is not to be started now (None: it may be): past its time limit, or no
        longer true at the car's moment."""
        if self.clock() - line.at > line_limit(line, self.stale_s):
            return "stale"
        return over(line.until, self.moment)

    def pump(self) -> float | None:
        """One step: end the current line if it is over, start the next. Returns how long to wait
        before the next step (None: nothing to do until a line is added)."""
        free = True
        if self.gate is not None:                # asked outside the lock: the gate has a lock of its own
            try:
                free = bool(self.gate())
            except Exception:                    # noqa: BLE001 - a broken gate must never silence a call
                free = True
        with self.lock:
            if self.current is not None:
                if self.player.busy():
                    return 0.05
                self._event(self.current, "done")
                self.current = None
            if self.queue and not free:
                return 0.05                      # the other voice is still talking: wait for it
            line = None
            while self.queue:
                cand = self.queue.popleft()
                why = self._past(cand)
                if why is not None:
                    self._event(cand, "dropped", why=why)
                    continue
                line = cand
                break
            if line is None:
                return None
            self._preparing, self._superseded = line, None
        try:
            handle = self.player.prepare(line)
        except Exception as exc:                 # noqa: BLE001 - reported, the next line goes on
            with self.lock:
                self._preparing = None
                self._event(line, "error", error=f"{type(exc).__name__}: {exc}")
            return 0.0
        with self.lock:
            self._preparing = None
            if self._superseded:
                self._event(line, "dropped", why=self._superseded)
                return 0.0
            why = self._past(line)
            if why is not None:
                # Making the speech took it past its limit, or past its moment: dropped rather than
                # said late.
                self._event(line, "dropped", why=why)
                return 0.0
            try:
                self.player.start(handle)
            except Exception as exc:             # noqa: BLE001
                self._event(line, "error", error=f"{type(exc).__name__}: {exc}")
                return 0.0
            self.current = line
            self._event(line, "playing", **(handle.get("info", {}) if isinstance(handle, dict) else {}))
            return 0.05

    def _run(self) -> None:
        while not self._closed:
            wait = self.pump()
            if wait == 0.0:
                continue
            self._wake.wait(1.0 if wait is None else wait)
            self._wake.clear()

    def idle(self) -> bool:
        with self.lock:
            return self.current is None and not self.queue and self._preparing is None

    def close(self) -> None:
        self._closed = True
        with self.lock:
            self.queue.clear()
            if self.current is not None:
                try:
                    self.player.stop()
                except Exception:                # noqa: BLE001
                    pass
                self.current = None
        self._wake.set()


# -- Windows' own voice ---------------------------------------------------------------------------

# PowerShell 5.1. Commands on stdin: "say <id> <words>", "stop", "rate <n>". Prints "done <id>"
# when a line has been said (or cut off) and "error <id> <message>". Reads stdin without blocking
# so it can watch the speech; ends when stdin closes. In dry-run each line goes to a WAV file.
WINDOWS_SCRIPT = r"""
Add-Type -AssemblyName System.Speech
$v = New-Object System.Speech.Synthesis.SpeechSynthesizer
$v.Rate = 1
$dry = $env:RACE_ENGINEER_VOICE_DRYRUN
if ($dry) { $v.SetOutputToNull() }
$in =New-Object System.IO.StreamReader([Console]::OpenStandardInput())
$out = [Console]::Out
$task = $in.ReadLineAsync()
$cur = $null
$prompt = $null
while ($true) {
  if ($task.Wait(40)) {
    $line = $task.Result
    if ($null -eq $line) { break }
    $task = $in.ReadLineAsync()
    $p = $line.Split(' ', 3)
    try {
      if ($p[0] -eq 'rate') { $v.Rate = [int]$p[1] }
      elseif ($p[0] -eq 'stop') { $v.SpeakAsyncCancelAll() }
      elseif ($p[0] -eq 'say' -and $p.Count -eq 3) {
        $v.SpeakAsyncCancelAll()
        if ($dry) {
          if ($null -ne $prompt) { while (-not $prompt.IsCompleted) { Start-Sleep -Milliseconds 10 } }
          $v.SetOutputToWaveFile((Join-Path $dry ('windows-' + $p[1] + '.wav')))
        }
        $cur = $p[1]
        $prompt = $v.SpeakAsync($p[2])
      }
    } catch {
      $out.WriteLine('error ' + $p[1] + ' ' + $_.Exception.Message)
      $out.Flush()
    }
  }
  if ($null -ne $cur -and $prompt.IsCompleted) {
    if ($dry) { $v.SetOutputToNull() }
    $out.WriteLine('done ' + $cur)
    $out.Flush()
    $cur = $null
  }
}
"""


class WindowsPlayer:
    """Windows' own voice (System.Speech) through one hidden PowerShell process, started the first
    time something is said. A player for the Announcer; `popen` is there for the tests."""

    def __init__(self, *, popen=subprocess.Popen, clock=time.monotonic):
        self.popen, self.clock = popen, clock
        self.available = sys.platform == "win32"
        self.rate = windows_rate(DEFAULT_SPEED)
        self._proc = None
        self._playing: int | None = None
        self._deadline = 0.0
        self._lock = threading.Lock()

    def set_speed(self, speed: float) -> None:
        rate = windows_rate(speed)
        if rate != self.rate:
            self.rate = rate
            with self._lock:
                if self._proc is not None and self._proc.poll() is None:
                    self._write(f"rate {rate}")

    def _start(self):
        script = base64.b64encode(WINDOWS_SCRIPT.encode("utf-16-le")).decode("ascii")
        return self.popen(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", script],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))   # nothing may pop up over the game

    def _ensure(self) -> None:
        if self._proc is None or self._proc.poll() is not None:
            self._proc = self._start()
            if getattr(self._proc, "stdout", None) is not None:
                threading.Thread(target=self._read, args=(self._proc,), daemon=True, name="windows-voice").start()
            self._write(f"rate {self.rate}")

    def _write(self, cmd: str) -> None:
        self._proc.stdin.write((cmd + "\n").encode("ascii", "ignore"))
        self._proc.stdin.flush()

    def _read(self, proc) -> None:
        for raw in proc.stdout:
            bits = raw.decode("ascii", "ignore").split(" ", 2)
            if len(bits) >= 2 and bits[0] in ("done", "error"):
                try:
                    done = int(bits[1])
                except ValueError:
                    continue
                with self._lock:
                    if self._playing == done:
                        self._playing = None

    def warm(self) -> None:
        """Start the PowerShell process now, so the first traffic call is not kept waiting for it."""
        with self._lock:
            if not self.available:
                return
            try:
                self._ensure()
            except OSError:
                self._proc = None

    def prepare(self, line: Line) -> Line:
        return line

    def start(self, line: Line) -> None:
        with self._lock:
            for attempt in (1, 2):
                try:
                    self._ensure()
                    self._write(f"say {line.id} {line.text}")
                    break
                except OSError:
                    self._proc = None
                    if attempt == 2:
                        raise
            self._playing = line.id
            # In case "done" never comes: about 3 words a second, and a margin.
            self._deadline = self.clock() + 5.0 + 0.5 * len(line.text.split())

    def busy(self) -> bool:
        with self._lock:
            if self._playing is not None and self.clock() > self._deadline:
                self._playing = None
            return self._playing is not None

    def stop(self) -> None:
        with self._lock:
            self._playing = None
            if self._proc is not None and self._proc.poll() is None:
                try:
                    self._write("stop")
                except OSError:
                    self._proc = None

    def close(self) -> None:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                try:
                    self._proc.stdin.close()
                except OSError:
                    pass
            self._proc = None


# -- the Piper voice, in its helper process ---------------------------------------------------------

def voice_files_ok(voice_dir: Path) -> bool:
    """The converted voice is all there: the model, its tokens, its config and espeak-ng's data."""
    return (voice_dir / f"{VOICE_NAME}.onnx").is_file() and (voice_dir / "tokens.txt").is_file() \
        and (voice_dir / f"{VOICE_NAME}.onnx.json").is_file() and (voice_dir / "espeak-ng-data").is_dir()


def find_piper(home: Path, packaged: bool) -> tuple[list[str] | None, str]:
    """The command that starts the Piper helper, or (None, why not).

    Packaged: voice\\RaceEngineerVoice.exe next to RaceEngineer.exe, the voice in
    voice\\en_GB-vctk-medium. From source: the project's .venv-voice and voices\\en_GB-vctk-medium,
    both made by python tools/setup_voice.py."""
    if packaged:
        exe, voice_dir = home / "voice" / "RaceEngineerVoice.exe", home / "voice" / VOICE_NAME
        if not exe.is_file():
            return None, "the Piper voice is not in this build"
        if not voice_files_ok(voice_dir):
            return None, f"the Piper voice files are missing from {voice_dir}"
        return [str(exe), "--voice-dir", str(voice_dir)], ""
    root = Path(__file__).resolve().parent.parent
    python = root / ".venv-voice" / "Scripts" / "python.exe"
    voice_dir = root / "voices" / VOICE_NAME
    if not python.is_file() or not voice_files_ok(voice_dir):
        return None, "the Piper voice is not set up (run: python tools/setup_voice.py)"
    return [str(python), "-I", str(root / "race_engineer" / "voice_helper.py"), "--voice-dir", str(voice_dir)], ""


def speaker_ids(command: list[str] | None) -> set[str]:
    """The VCTK speaker ids the installed voice has (empty when it cannot be read)."""
    if not command or "--voice-dir" not in command:
        return set()
    path = Path(command[command.index("--voice-dir") + 1]) / f"{VOICE_NAME}.onnx.json"
    try:
        return set(json.loads(path.read_text(encoding="utf-8")).get("speaker_id_map", {}))
    except (OSError, ValueError):
        return set()


class PiperVoice:
    """The client side of the Piper helper (voice_helper.py): starts it, sends it lines, and hears
    back. A line it could not say (stopped, no answer, failed) is handed back to `on_lost(line,
    why)`: the Speaker keeps it and gives it to the helper again.

    Watched all the time (a thread, every half second: check(), then `on_tick`): it must be ready
    within 30 s, take each line within 5 s, and keep saying the lines it took. While it has lines to
    say, the next one must start or end within 12 s of the line before ending (or of being sent, when
    it was quiet), or within 8 s while it has an urgent or traffic line; a line being said is given
    its own length first. If not, it is stopped. A helper that has stopped is started again by
    itself while `keep` is set (the Piper voice is the one chosen): at once the first time, then 5,
    15 and 60 s after its last start if it stops again with no line said to the end (RETRY_S).

    Why that patient: on a PC short of processor time while a game loads, a line that takes half a
    second to make can take several, and stopping a helper that is only slow makes the call later."""
    READY_TIMEOUT_S = 30.0
    ACK_TIMEOUT_S = 5.0
    STALL_S = 8.0                                      # with an urgent or a traffic line to say
    STALL_INFO_S = 12.0                                # with nothing but info lines to say
    LOCK_TIMEOUT_S = 2.0         # the lock is never held this long, unless a write to the helper is stuck
    WATCH_EVERY_S = 0.5
    RETRY_S = (0.0, 5.0, 15.0, 60.0)                   # after its last start, by failures in a row

    def __init__(self, command: list[str] | None, *, why_missing: str = "", popen=subprocess.Popen,
                 clock=time.monotonic, on_lost=None, timers: bool = True):
        self.command = command
        self.popen, self.clock, self.on_lost, self.timers = popen, clock, on_lost, timers
        self.on_event = None                           # (line, status, info): what became of each line
        self.on_tick = None                            # called when it gets ready and at every check
        self.on_back = None                            # called with a line given back (give_back)
        self.keep = True                               # start it again by itself when it stops
        self.state = "off" if command else "missing"   # missing, off, starting, ready, failed
        self.reason: str | None = None if command else (why_missing or "the Piper voice is not installed")
        self.info: dict = {}
        self.generation = 0                            # one more each time a helper is started
        self.cached = 0                                # phrases the helper says it has ready (cache())
        self._proc = None
        self._started_at: float | None = None
        self._pending: dict[int, dict] = {}            # id -> {"line", "sent", "acked"}
        self._failures = 0                             # in a row, with no line said to the end since
        self._watching = False
        self._progress_at = 0.0                        # when it last started, ended or dropped a line
        self._busy_until = 0.0                         # when the line it is saying should end
        self._lock = threading.RLock()
        self._stderr: deque = deque(maxlen=5)
        self._moment: dict | None = None               # where the car is (set_moment) ...
        self._moment_sent: dict | None = None          # ... and as this helper was last told

    # starting and stopping
    def start(self) -> bool:
        """Start the helper unless it is running, or stopped too short a while ago (RETRY_S). The
        program is started with the lock free: that can take a moment on a busy PC."""
        with self._lock:
            if self.command is None or self.state in ("starting", "ready"):
                return self.state in ("starting", "ready")
            self._ensure_watch()
            if self.state == "failed" and self.clock() < self._retry_at():
                return False
            self._started_at = self.clock()
            self.generation += 1
            gen = self.generation
            self.state, self.reason, self._proc = "starting", "the voice helper is loading", None
            self.cached = 0
            self._moment_sent = None                   # a new helper knows nothing of where the car is
        try:
            proc = self.popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            self._fail(f"the voice helper did not start: {exc}", gen=gen)
            return False
        with self._lock:
            wanted = self.generation == gen and self.state == "starting"
            if wanted:
                self._proc = proc
        if not wanted:                                 # closed, or given up on, while it was being started
            try:
                proc.kill()
            except OSError:
                pass
            return False
        threading.Thread(target=self._read, args=(proc,), daemon=True, name="piper-out").start()
        if getattr(proc, "stderr", None) is not None:
            threading.Thread(target=self._read_err, args=(proc,), daemon=True, name="piper-err").start()
        return True

    def _retry_at(self) -> float:
        """When a helper that has stopped may be started again (RETRY_S)."""
        if self._started_at is None or not self._failures:
            return -math.inf
        return self._started_at + self.RETRY_S[min(self._failures, len(self.RETRY_S)) - 1]

    def _ensure_watch(self) -> None:
        """The watch thread runs (the lock held)."""
        if self.timers and not self._watching:
            self._watching = True
            threading.Thread(target=self._watch, daemon=True, name="piper-watch").start()

    def _watch(self) -> None:
        """check() and `on_tick`, every half second for as long as the helper runs or is wanted."""
        while True:
            time.sleep(self.WATCH_EVERY_S)
            try:
                self.check()
            except Exception:                          # noqa: BLE001 - the watch must keep going
                pass
            self._tick()
            with self._lock:
                if not self.keep and self.state not in ("starting", "ready"):
                    self._watching = False
                    return

    def _tick(self) -> None:
        if self.on_tick is not None:
            try:
                self.on_tick()
            except Exception:                          # noqa: BLE001 - the watch must keep going
                pass

    def talking(self) -> bool:
        """The helper still has lines to say."""
        with self._lock:
            return bool(self._pending)

    def close(self) -> None:
        with self._lock:
            self.keep = False
            proc, self._proc = self._proc, None
            if self.state != "missing":
                self.state = "off"
            self._pending.clear()
        if proc is not None:
            try:
                proc.stdin.close()
            except OSError:
                pass

    def _fail(self, why: str, proc=None, gen: int | None = None) -> None:
        with self._lock:
            if proc is not None and proc is not self._proc or gen is not None and gen != self.generation \
                    or self.state not in ("starting", "ready"):
                return                                 # an old helper's last words, or closed
            old, self._proc = self._proc, None
            self.state, self.reason = "failed", why
            self._failures += 1
            lost = [p["line"] for p in self._pending.values()]
            self._pending.clear()
        if old is not None:
            try:
                old.kill()
            except OSError:
                pass
        for line in lost:
            self._lost(line, why)

    def _lost(self, line: Line, why: str) -> None:
        if self.on_lost:
            self.on_lost(line, why)

    # the conversation
    def send(self, line: Line) -> bool:
        """Hand a line to the helper. False if it is not ready (the caller keeps the line). One that
        has waited for the helper already is sent with what is left of its time limit."""
        with self._lock:
            if self.state != "ready" or self._proc is None:
                return False
            req = {"id": line.id, "say": line.text, "speaker": line.speaker, "speed": line.speed,
                   "urgent": line.urgent}
            # The traffic level, its stale limit, its tag and the moment it stops being true
            # (voice_helper.py; an older helper ignores them and says the line as an info line).
            for key in ("priority", "stale_s", "tag", "until"):
                if getattr(line, key) is not None:
                    req[key] = getattr(line, key)
            waited = self.clock() - line.at
            if waited > 0.5:
                req["stale_s"] = round(max(0.1, line_limit(line) - waited), 2)
            try:
                if line.until is not None and self._moment != self._moment_sent:
                    self._write_moment()             # where the car is, before the line that needs it
                self._proc.stdin.write((json.dumps(req) + "\n").encode("utf-8"))
                self._proc.stdin.flush()
            except (OSError, ValueError):
                proc = self._proc
            else:
                now = self.clock()
                if not self._pending:                  # it was quiet: the clock for this line starts now
                    self._progress_at = self._busy_until = now
                self._pending[line.id] = {"line": line, "sent": now, "acked": False}
                proc = None
        if proc is not None:
            self._fail("the voice helper stopped", proc)
            return False
        return True

    def cache(self, texts: list[str], speaker: str, speed: float) -> bool:
        """Ask the helper to make these lines now and keep them, so they start at once when said
        (the traffic calls). Nothing is played. False if it is not ready."""
        with self._lock:
            if self.state != "ready" or self._proc is None or not texts:
                return False
            try:
                self._proc.stdin.write((json.dumps({"cache": list(texts), "speaker": speaker, "speed": speed})
                                        + "\n").encode("utf-8"))
                self._proc.stdin.flush()
            except (OSError, ValueError):
                return False
            return True

    def _write_moment(self) -> None:
        """Send where the car is (the lock held, the helper ready); OSError and ValueError are the caller's."""
        self._proc.stdin.write((json.dumps({"moment": self._moment}) + "\n").encode("utf-8"))
        self._proc.stdin.flush()
        self._moment_sent = self._moment

    def set_moment(self, moment: dict | None) -> None:
        """Where the car is now (clean_moment): sent to the helper only while it has a line that
        stops being true at some moment (`until`), and only when it has changed. A line sent with an
        `until` gets the moment first (send)."""
        with self._lock:
            self._moment = clean_moment(moment)
            if self.state != "ready" or self._proc is None or self._moment == self._moment_sent:
                return
            if not any(p["line"].until is not None for p in self._pending.values()):
                return
            try:
                self._write_moment()
            except (OSError, ValueError):
                pass                                   # the next line, or the watch, finds it stopped

    def clear(self, why: str = "session over") -> None:
        """A new session: the helper drops every line still waiting (the one being said finishes)."""
        with self._lock:
            self._moment = self._moment_sent = None
            for p in self._pending.values():           # should it stop now: not to be said again (_lost)
                p["line"].extra["over"] = why
            if self.state == "ready" and self._proc is not None and self._pending:
                try:
                    self._proc.stdin.write((json.dumps({"clear": why}) + "\n").encode("utf-8"))
                    self._proc.stdin.flush()
                except (OSError, ValueError):
                    pass

    def give_back(self) -> None:
        """Another voice, speaker or speed was chosen: the helper drops every line it has not begun, and
        each comes back by `on_back` as it says so. (Only the helper knows which one it has begun: one
        that is starting now is never said twice.) From one that has stopped they come back by _lost."""
        with self._lock:
            if self.state != "ready" or self._proc is None or not self._pending:
                return
            try:
                self._proc.stdin.write((json.dumps({"clear": CHANGED}) + "\n").encode("utf-8"))
                self._proc.stdin.flush()
            except (OSError, ValueError):
                return
            self._moment_sent = None                   # (a clear forgets where the car is)

    def urgent_pending(self) -> bool:
        """The helper has an urgent line it is saying or still to say."""
        with self._lock:
            return any(p["line"].rank == URGENT for p in self._pending.values())

    def drop_info(self) -> None:
        """An urgent call is being said by the other voice: the helper stops its gap or sector line."""
        with self._lock:
            if self.state == "ready" and self._proc is not None:
                try:
                    self._proc.stdin.write(b'{"drop_info": true}\n')
                    self._proc.stdin.flush()
                except (OSError, ValueError):
                    pass

    def check(self) -> None:
        """Timeouts: not ready within 30 s, a line not taken within 5 s, or lines taken but not
        being said (nothing started or ended for 12 s after the line being said should have ended;
        for 8 s with an urgent or traffic line to say, counted from when that line was sent if later).
        A helper that has stopped is started again once it is due.
        One that no longer reads can leave a write to it waiting for ever, with the lock held: it is
        killed, which ends that write, and _read then finds it stopped."""
        if not self._lock.acquire(timeout=self.LOCK_TIMEOUT_S):
            proc = self._proc
            if proc is not None:
                try:
                    proc.kill()
                except OSError:
                    pass
            return
        try:
            now = self.clock()
            again = self.keep and self.state == "failed" and now >= self._retry_at()
            if again:
                why = None
            elif self.state == "starting" and self._started_at is not None \
                    and now - self._started_at > self.READY_TIMEOUT_S:
                why = f"the voice helper was not ready within {self.READY_TIMEOUT_S:.0f} s"
            elif self.state == "ready" and any(not p["acked"] and now - p["sent"] > self.ACK_TIMEOUT_S
                                               for p in self._pending.values()):
                why = "the voice helper stopped answering"
            elif self.state == "ready" and self._stalled(now):
                why = "the voice helper stopped saying the lines it was given"
            else:
                return
            gen = self.generation
        finally:
            self._lock.release()
        if again:
            self.start()
        else:
            self._fail(why, gen=gen)

    def _stalled(self, now: float) -> bool:
        """Lines taken but not being said for too long (check(); the lock held)."""
        if not self._pending:
            return False
        quiet_since = max(self._progress_at, self._busy_until)
        sooner = [p["sent"] for p in self._pending.values() if p["line"].rank > INFO]
        return now > quiet_since + self.STALL_INFO_S \
            or bool(sooner) and now > max(quiet_since, min(sooner)) + self.STALL_S

    def _read(self, proc) -> None:
        for raw in proc.stdout:
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            if isinstance(msg, dict):
                self._heard(msg, proc)
        if proc is self._proc:
            err = " ".join(self._stderr)
            self._fail("the voice helper stopped" + (f": {err[-200:]}" if err else ""), proc)

    def _read_err(self, proc) -> None:
        for raw in proc.stderr:
            text = raw.decode("utf-8", "replace").strip()
            if text:
                self._stderr.append(text)

    def _heard(self, msg: dict, proc) -> None:
        if msg.get("ready"):
            with self._lock:
                if proc is not self._proc:
                    return
                self.state, self.reason, self.info = "ready", None, msg
            self._tick()                               # the lines kept for it go now
            return
        lost, report, back = None, None, None
        with self._lock:
            if proc is not self._proc:
                return
            # Phrases made and kept (cache()). A line's own "playing" says "cached": true when it was one of
            # them: that is news of the line, not a count.
            if "id" not in msg and isinstance(msg.get("cached"), int):
                self.cached = msg["cached"]
                return
            if msg.get("fatal"):
                lost = "fatal"
            else:
                p = self._pending.get(msg.get("id"))
                status = msg.get("status")
                if p is None:
                    return
                if status in ("playing", "done", "dropped", "interrupted", "error"):
                    now = self.clock()
                    self._progress_at = now
                    if status == "playing":
                        try:
                            audio_s = min(60.0, max(0.0, float(msg.get("audio_s") or 0.0)))
                        except (TypeError, ValueError):
                            audio_s = 0.0
                        self._busy_until = now + audio_s
                    elif status in ("done", "interrupted"):
                        self._busy_until = now
                        self._failures = 0
                if status == "dropped" and msg.get("why") == CHANGED:
                    back = p["line"]
                elif status in ("playing", "done", "dropped", "interrupted", "error"):
                    report = (p["line"], status, {k: v for k, v in msg.items() if k not in ("id", "status")})
                if status in ("queued", "playing"):
                    p["acked"] = True
                elif status in ("done", "dropped", "interrupted"):
                    del self._pending[msg["id"]]
                elif status == "error":
                    del self._pending[msg["id"]]
                    lost = p["line"]
        if report is not None and self.on_event is not None:
            try:
                self.on_event(*report)
            except Exception:                          # noqa: BLE001 - a report must never stop the voice
                pass
        if back is not None and self.on_back is not None:
            self.on_back(back)
        if lost == "fatal":
            self._fail(f"the voice helper failed: {msg.get('error', 'unknown error')}", proc)
        elif lost is not None:
            self._lost(lost, f"the voice helper could not say a line: {msg.get('error', 'unknown error')}")


# -- the one Speaker the app uses -----------------------------------------------------------------

class Speaker:
    """Speaks the calls on this PC's default sound device, with the voice chosen (Piper or Windows)
    and never the other one. While the Piper helper is loading or has stopped, its lines are kept
    (`_held`) and handed to it, in order, once it is ready; a kept line follows the rules of any
    waiting one (its time limit, its `until`, its tag, an urgent call dropping the info lines)."""

    def __init__(self, on: bool = True, *, engine: str = "windows", speaker: str = DEFAULT_SPEAKER,
                 speed: float = DEFAULT_SPEED, piper_command: list[str] | None = None,
                 piper_reason: str = "", clock=time.monotonic, windows=None, piper=None):
        self.on = on
        self.clock = clock
        self.last: str | None = None
        self.last_worded_at: float | None = None    # when the last line's figures were read (the repeat key)
        self.moment: dict | None = None             # where the car is (set_moment)
        self.speaker, self.speed = speaker, speed
        self._lock = threading.RLock()
        self._next_id = 0
        self._held: list[Line] = []                 # the Piper voice's lines, waiting for its helper
        self._closed = False
        self.windows_player = windows if windows is not None else WindowsPlayer(clock=clock)
        self._windows: Announcer | None = None
        self.piper = piper if piper is not None else PiperVoice(piper_command, why_missing=piper_reason,
                                                                clock=clock)
        self.piper.on_lost = self._lost
        self.piper.on_back = self._back
        self.piper.on_tick = self._flush
        self.piper.on_event = lambda line, status, info: self._report(line, status, dict(info, voice="piper"))
        # (line, status, info) for every line, from either voice: the radio log (radiolog.py).
        self.on_event = None
        self.engine = "windows"
        self._cached: tuple | None = None        # (helper generation, speaker, speed, phrases) last sent
        if engine == "piper" and self.piper.command is None:
            self.engine = "piper"                # chosen, and not there: no voice, never the other one
        else:
            self.set_engine(engine)

    @property
    def available(self) -> bool:
        """The voice chosen can speak on this PC."""
        if self.engine == "piper":
            return self.piper.command is not None
        return bool(getattr(self.windows_player, "available", False))

    def engines(self) -> list[str]:
        return [e for e, ok in (("piper", self.piper.command is not None),
                                ("windows", getattr(self.windows_player, "available", False))) if ok]

    def set_engine(self, engine: str) -> None:
        """"piper", "windows" or "auto" (Piper when it is installed)."""
        if engine == "auto":
            engine = "piper" if self.piper.command is not None else "windows"
        if engine not in ENGINES:
            raise ValueError(f"unknown voice engine {engine!r}")
        if engine == "piper" and self.piper.command is None:
            raise ValueError(self.piper.reason or "the Piper voice is not installed")
        self.engine = engine
        self.piper.keep = engine == "piper"

    def configure(self, engine: str | None = None, speaker: str | None = None, speed: float | None = None) -> None:
        with self._lock:
            before = (self.engine, self.speaker, self.speed)
            if engine is not None:
                self.set_engine(engine)
            if speaker is not None:
                self.speaker = speaker
            if speed is not None:
                self.speed = speed
                if hasattr(self.windows_player, "set_speed"):
                    self.windows_player.set_speed(speed)
            if (self.engine, self.speaker, self.speed) != before:
                # Every line not being said yet is the new choice's now, in the same order.
                if self._windows is not None:
                    self._held += self._windows.take_waiting()
                self.piper.give_back()
        if self.engine == "piper":
            self.warm()
        self._flush()

    def warm(self) -> None:
        """Start the Piper helper now, so the voice is loaded before the first call."""
        if self.engine == "piper":
            self.piper.start()

    def precache(self, texts) -> None:
        """Lines that will be wanted at a moment's notice (the traffic calls): Piper makes them now
        and keeps them, so they start as soon as they are said; the Windows voice's process is
        started now. Cheap to call every update: only a new set of lines, a new helper, or a new
        voice or speed is sent again."""
        if not self.on or not texts:
            return
        with self._lock:
            if self.engine == "windows":
                if self._cached != ("windows",) and hasattr(self.windows_player, "warm"):
                    self._cached = ("windows",)
                    self.windows_player.warm()
                return
            worded = tuple(dict.fromkeys(spoken(plain(t)) for t in texts if plain(t)))
            key = (self.piper.generation, self.speaker, self.speed, worded)
            if key != self._cached and self.piper.state == "ready" \
                    and self.piper.cache(list(worded), self.speaker, self.speed):
                self._cached = key

    def free(self) -> bool:
        """Nothing being said and nothing waiting, by either voice: an info call with live figures
        may be handed over now (and is said at once, with the figures it was worded from). Not
        while the Piper voice is loading or has stopped: the app keeps its call till it is back."""
        if self.on and self.engine == "piper" and self.piper.state in ("starting", "failed"):
            return False
        return not self._held and not self.piper.talking() and not self._windows_talking()

    def _report(self, line: Line, status: str, info: dict) -> None:
        if self.on_event is not None:
            try:
                self.on_event(line, status, info)
            except Exception:                      # noqa: BLE001 - a report must never stop the voice
                pass

    def say(self, text: str, urgent: bool = True, even_if_off: bool = False, *, priority: int | None = None,
            stale_s: float | None = None, tag: str | None = None, cid: int | None = None,
            worded_at: float | None = None, owner: object = None, until: dict | None = None) -> bool:
        """Queue one line to be said. Returns False if it was not sent. `priority` (TRAFFIC),
        `stale_s`, `tag` and `until` (the moment it stops being true: over()): see the Announcer's
        rules at the top of this module. `cid`, `worded_at` and `owner`: the call's number, when its
        figures were read and the radio log it belongs to. "queued" is reported with the voice that
        takes it."""
        text = plain(text)
        if not text:
            return False
        self.last, self.last_worded_at = text, worded_at
        if self._closed or not self.available or not (self.on or even_if_off):
            return False
        with self._lock:
            self._next_id += 1
            line = Line(spoken(text), urgent, self.clock(), self._next_id, self.speaker, self.speed,
                        priority=priority, stale_s=stale_s, tag=tag, cid=cid, worded_at=worded_at, owner=owner,
                        until=clean_until(until))
            if even_if_off:
                line.extra["even_if_off"] = True
            if self.engine == "piper":
                if self.piper.state == "off":
                    self.piper.start()
                if line.rank > INFO and self._windows is not None:    # (Windows was the choice a moment ago)
                    self._windows.cut_info(drop_waiting=line.rank == URGENT)
                self._held.append(line)
                self._flush()
                if any(h is line for h in self._held):
                    self._report(line, "held", {"voice": "piper", "why": self.piper.reason or "the voice is busy"})
            else:
                self._to_windows(line)
            return True

    def _flush(self) -> None:
        """The lines kept for the Piper voice go to its helper as soon as it is ready (and the Windows
        voice, if it was the choice a moment ago, is quiet: one voice at a time). With the Windows
        voice chosen meanwhile, they are its lines now."""
        if not self._held:
            return
        with self._lock:
            if self.engine == "windows" and self._windows is not None:
                self._held += self._windows.take_waiting()   # put in order with them: the newer call wins
            self._tidy_held()
            if self.engine == "windows":
                held, self._held = self._held, []
                for line in held:
                    self._to_windows(line)
                return
            while self._held and self.piper.state == "ready" and not self._windows_talking():
                line = self._held.pop(0)
                line.speaker, line.speed = self.speaker, self.speed      # as chosen now
                # Reported before it is sent: the helper may answer "playing" at once.
                self._report(line, "queued", {"voice": "piper"})
                if not self.piper.send(line):
                    self._held.append(line)
                    self._tidy_held()
                    self._report(line, "held", {"voice": "piper", "why": self.piper.reason or "the voice helper stopped"})
                    return

    def _tidy_held(self) -> None:
        """The lines kept, by the rules of waiting lines (the Announcer's), in the order they are to
        be said; those no longer to be said are reported dropped (the lock held)."""
        urgent = max((h.id for h in self._held if h.rank == URGENT), default=0)
        newest: dict = {}
        for h in self._held:
            if h.tag is not None:
                newest[h.tag] = max(newest.get(h.tag, 0), h.id)
        now, keep = self.clock(), []
        for h in self._held:
            if not self.on and not h.extra.get("even_if_off"):
                why = "voice off"
            elif h.tag is not None and h.id < newest[h.tag]:
                why = "a newer call came"
            elif h.rank == INFO and h.id < urgent:
                why = "an urgent call came"
            elif now - h.at > line_limit(h):
                why = "stale"
            else:
                why = over(h.until, self.moment)
            if why is None:
                keep.append(h)
            else:
                self._report(h, "dropped", {"why": why, "voice": "piper"})
        self._held = sorted(keep, key=lambda h: (-h.rank, h.id))

    def set_moment(self, moment: dict | None) -> None:
        """Where the car is now, every update (the app: {"lap", "frac", "in_pit"}; None: not known):
        a line waiting that is no longer true then (its `until`: over()) is dropped, by either voice."""
        self.moment = clean_moment(moment)
        if self._windows is not None:
            self._windows.set_moment(self.moment)
        self.piper.set_moment(self.moment)
        self._flush()                            # (a line kept for the Piper voice, the same)

    def clear(self, why: str = "session over") -> None:
        """A new session: every line still waiting is dropped, by both voices (reported "dropped"
        with `why`). A line being said is let finish: an urgent line is never cut off."""
        self.moment = None
        with self._lock:
            held, self._held = self._held, []
            for line in held:
                self._report(line, "dropped", {"why": why, "voice": "piper"})
        if self._windows is not None:
            self._windows.clear(why)
        self.piper.clear(why)

    def urgent_busy(self) -> bool:
        """An urgent line is being said or waits, by either voice: a traffic call made now would wait
        behind it (traffic.py holds its warning until it is over)."""
        if any(h.rank == URGENT for h in list(self._held)):
            return True
        return self.piper.urgent_pending() or (self._windows is not None and self._windows.urgent_busy())

    def _windows_talking(self) -> bool:
        """The Windows voice is saying a line, or has lines waiting."""
        return self._windows is not None and not self._windows.idle()

    def _to_windows(self, line: Line) -> None:
        if line.urgent:
            self.piper.drop_info()                 # the helper must not keep it waiting with a gap line
        self._say_windows(line)

    def _say_windows(self, line: Line) -> None:
        if not getattr(self.windows_player, "available", False):
            self._report(line, "dropped", {"why": "no voice", "voice": "windows"})
            return
        self._report(line, "queued", {"voice": "windows"})
        if self._windows is None:
            if hasattr(self.windows_player, "set_speed"):
                self.windows_player.set_speed(self.speed)
            # It waits while the helper is still saying lines it was given, so the two voices
            # never talk at once (an urgent line here has already told the helper to drop its
            # info line; an urgent line the helper is saying is never cut off).
            self._windows = Announcer(self.windows_player, clock=self.clock,
                                      gate=lambda: not self.piper.talking(),
                                      on_event=lambda line, status, info: self._report(
                                          line, status, dict(info, voice="windows")))
            self._windows.moment = self.moment
        self._windows.add(line)

    def _lost(self, line: Line, why: str) -> None:
        """The helper could not say a line: it is kept for it, and said once the helper is back,
        unless its session is over or it has been tried TRIES times (it could be the line that stops
        the helper). (With the Windows voice chosen meanwhile, that voice says it.)"""
        with self._lock:
            line.extra["tries"] = line.extra.get("tries", 0) + 1
            gone = line.extra.get("over") or (UNSAYABLE if line.extra["tries"] >= TRIES else None)
            if gone or self._closed:
                self._report(line, "dropped", {"why": gone or "closed", "voice": "piper"})
                return
            self._report(line, "held", {"voice": "piper", "why": why})
            self._held.append(line)
            self._flush()

    def _back(self, line: Line) -> None:
        """A line the helper had not begun when another voice was chosen: the one chosen now says it."""
        with self._lock:
            if line.extra.get("over") or self._closed:
                self._report(line, "dropped", {"why": line.extra.get("over") or "closed", "voice": "piper"})
                return
            self._held.append(line)
            self._flush()

    def close(self) -> None:
        self._closed = True
        self.piper.close()
        self._held = []
        if self._windows is not None:
            self._windows.close()
        if hasattr(self.windows_player, "close"):
            self.windows_player.close()

    def status(self) -> dict:
        with self._lock:
            helper = self.piper.state
            waiting = None                             # why the voice chosen is not saying its lines now
            if self.engine == "piper" and (helper == "failed" or helper == "starting" and self._held):
                waiting = self.piper.reason
        return {"on": self.on, "available": self.available, "last": self.last,
                "engine": self.engine, "speaker": self.speaker, "speed": self.speed,
                "engines": self.engines(), "helper": helper, "waiting": waiting,
                "piper_problem": self.piper.reason if helper in ("missing", "failed") else None}


# -- the saved choice -----------------------------------------------------------------------------

def load_settings(path: Path | None) -> dict:
    """settings.json, next to the logs folder: {} if there is none or it cannot be read."""
    if path is None:
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def saved_voice(path: Path | None) -> dict:
    """The voice chosen on the page last time, only the values that are valid."""
    v = load_settings(path).get("voice")
    if not isinstance(v, dict):
        return {}
    out = {}
    if v.get("engine") in ENGINES + ("auto",):
        out["engine"] = v["engine"]
    if isinstance(v.get("speaker"), str) and SPEAKER_ID.match(v["speaker"]):
        out["speaker"] = v["speaker"]
    if isinstance(v.get("speed"), (int, float)) and not isinstance(v.get("speed"), bool) \
            and SPEED_MIN <= v["speed"] <= SPEED_MAX:
        out["speed"] = float(v["speed"])
    return out


def save_voice(path: Path | None, **chosen) -> None:
    """Keep what was chosen on the page (engine, speaker and/or speed) for the next start. Only
    those are written, on top of what was kept before; other settings are left as they are."""
    if path is None or not chosen:
        return
    path = Path(path)
    data = load_settings(path)
    kept = data.get("voice")
    data["voice"] = {**(kept if isinstance(kept, dict) else {}),
                     **{k: v for k, v in chosen.items() if k in ("engine", "speaker", "speed")}}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
