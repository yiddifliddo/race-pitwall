"""Track Guide Mode: Bernie talks the driver round a circuit, corner by corner, and says nothing else.

The mode is chosen in the start window. This module is the mode's own logic and nothing more: it
reads a snapshot (model.Snapshot) on every update and gives back what the screens show and the lines
to say. It opens no file, makes no request and says nothing itself: the corner data of the layout
comes in as a plain dict (one "layouts" entry of race_engineer/web/track-corners.json, with its "key"
and its "title"), from a `lookup(track_name, length_m)` the caller gives, and the lines go to the
voice through the server (App._say(src="guide")). Standard library only.

The rules (the driver's own):

- It works in Le Mans Ultimate only for now (extra["game"] "lmu"), in practice (session 1 to 4) or on a
  test day (session 0), with no other car on track. Another car seen on track (out of the pits and
  its garage) at any moment, another kind of session or another game: the mode is DISABLED for the
  rest of that session and she says "Track Guide Mode disabled." once. (The other car has to be
  there on three updates running, about a third of a second, so one bad reading does not cost the
  session.) A new session is a new TrackGuide (the server builds one with each engineer).
- The opening call, each time the car leaves the garage or the pits to start a run (as it starts to
  move away; at once if the app starts with the car already on track): "Out lap and then 3 laps
  before we start. Warm up slowly. Don't push until the tyres are warm. I'll guide you through the
  rest of the track after lap 3." A layout with no corner data: the same without the last sentence,
  and "No track guide for this layout yet."
- The warm-up is the out-lap and 3 full laps: the app counts the car's own crossings of the start
  line on track (never the game's lap number), and the guide starts at the 4th ("Track guide on.").
  The line crossed in the pit lane is not a crossing, and nor is one before the car has been round
  to the middle of the lap (a pit exit that joins before the line), nor one after the car has rolled
  back over the line the wrong way.
- Back to the garage with Esc (the garage flag comes on in a visit the car did not drive into, or
  as the car leaves the track; the car is suddenly in the pits standing still; or the driver is at
  the garage screen with the car in the pits): the count goes back to zero and the opening call is
  said again at the next exit. A pit stop driven into does not reset anything. No tip is said in
  the pit lane.
- The corner guide: a short tip before each corner, "<name or Turn n>. <tip>", one line a lap for
  each corner, going through the corner's tips lap by lap (those for the car's class first, then
  those for any car). A corner with no tip is only named: "Turn 6, left."

Where the corners are. The research places are 20 to 100 m out and the game's zero is not the real
timing line, so the corners are learnt from the driver's own laps and the research only names them:

- SpeedRecorder keeps the car's speed in pieces of about 5 m round the lap, only while it is driven
  on track, and the last three full laps, each made whole (the middle value of them is the trace,
  so one slow lap of the three changes nothing).
- find_slowdowns() finds each slow-down in the trace: its slowest point, and where the slowing
  starts (the braking point), with the lap's wrap at the line guarded.
- line_up() scales the research places to the game's lap length and finds the one shift that fits
  them to the slow-downs. It is accepted only with at least 60% of the layout's key corners matched;
  until then the guide is silent ("learning"). A matched corner is spoken before its braking point;
  a corner with no slow-down (a flat kink) keeps its shifted research place and is spoken only if
  it has a tip.

When a tip is said: so that it ENDS at least 1.5 s before the braking point (it starts when the time
to the braking point is down to the line's length at 2.6 words a second plus 2 s; the time is the
distance over the car's speed now, or the learnt laps' time for that stretch less 15% if that is
sooner, which it is while the car is still gaining speed; less again, down to 0.7 of it, for a car
going quicker now than the learnt laps did at the same place, as on the first laps after a slow
warm-up; and the learnt laps' time alone for a corner that lies beyond another corner's slow-down,
where the speed now says nothing). One that could no longer end 1 s before the braking point is
dropped, never said late; its `until` and `stale_s` make the voice's queue drop a late one too. Two
corners too close for both lines: the key corner's is said, else the earlier one's. Never more than
one line in an update, and no tip below 30 km/h, in the pits, at the monitor, with the AI driving,
during the warm-up or while disabled. A corner counts as passed once a lap, so a spin at it does
not move its tips on.
"""
from __future__ import annotations

import math
import re
import unicodedata
from bisect import bisect_left
from collections import deque
from functools import lru_cache
from statistics import median

from .model import not_driven
from .voice import number_words, plain, spoken

# -- the words ----------------------------------------------------------------------------------------

WARMUP_WORDS = "Out lap and then 3 laps before we start. Warm up slowly. Don't push until the tyres are warm."
AFTER_WORDS = "I'll guide you through the rest of the track after lap 3."
NO_DATA_WORDS = "No track guide for this layout yet."
OPENING = f"{WARMUP_WORDS} {AFTER_WORDS}"
OPENING_NO_DATA = f"{WARMUP_WORDS} {NO_DATA_WORDS}"
DISABLED_WORDS = "Track Guide Mode disabled."
ON_WORDS = "Track guide on."

# Why the mode is disabled, in plain words for the screen.
WHY_GAME = "It works in Le Mans Ultimate only for now."
WHY_SESSION = "It works only in practice or a test day."
WHY_CARS = "Another car is on track."

TAG = "guide"                # every line's tag: a newer guide line replaces one still waiting in the voice
GAME = "lmu"
SESSIONS = (0, 1, 2, 3, 4)   # Le Mans Ultimate's test day and practice 1 to 4
DIR_WORDS = {"l": "left", "r": "right", "kink": "kink", "chicane": "chicane",
             "r-l": "right then left", "l-r": "left then right"}

# -- the figures --------------------------------------------------------------------------------------

OTHERS_UPDATES = 3           # another car on track on this many updates running: disabled
WARMUP_CROSSINGS = 4         # the out-lap and 3 laps
MOVE_KPH = 5.0               # the car is moving away (the opening call)
TELEPORT_KPH = 5.0           # into the pits slower than this: put there, not driven in (rejoin.STANDING_KPH)
LINE_LO, LINE_HI = 0.1, 0.9  # a crossing counts only after the car has been between these shares of the lap
BIN_M = 5.0                  # the recorder's piece of the lap
MAX_BINS = 4000
KEEP_LAPS = 3
FULL_LAP = 0.95              # this share of the pieces filled: a full lap
MAX_STEP_M = 60.0            # two readings further apart than this are not joined up
SPOIL_KPH = 15.0             # this slow on track: not a clean lap (a spin, a stop)
SMOOTH_M = 25.0
DROP_KPH = 12.0              # a slow-down loses at least this much...
DROP_SHARE = 0.06            # ...and this share of the speed before it
BRAKE_SHARE = 0.02           # the braking point: the last place still within this of that speed
SEARCH_M = 400.0             # the start line may be this far from the research's
STEP_M = 5.0
NEAR_M = 120.0               # a slow-down and a research corner this close are the same corner
KEY_SHARE = 0.6              # of the key corners must be matched
MIN_MATCHED = 3
WORDS_PER_S = 2.6            # the voice's pace (radio.WORDS_PER_S)
END_BEFORE_S = 1.5           # a tip ends this long before the braking point...
START_SLACK_S = 0.5          # ...so it starts this much earlier still
LATEST_END_S = 1.0           # one that cannot end this long before the braking point is dropped
GAP_S = 0.4                  # between two guide lines
MIN_STALE_S = 0.25           # the least a tip may wait in the voice's queue
MIN_TIP_KPH = 30.0           # no tips to a car going slower than this (stopped, spun)
OPENING_STALE_S = 20.0
ON_STALE_S = 3.0
FLOOR_KPH = 20.0             # the slowest speed the lap's time table counts with
PACE_MARGIN = 0.85           # the driver may be this much quicker than the laps the time table is from
PACE_LEAST = 0.7             # ...and, going quicker than them where the car is now, down to this share more
PACE_SPARE = 0.05


def _num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _whole(x) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def _on_track(car) -> bool:
    """The car is out of the pits and its garage, as far as the snapshot says (not known: it is not)."""
    in_pit = getattr(car, "in_pit", None)
    return in_pit is not None and not in_pit


@lru_cache(maxsize=1024)
def _said_words(text: str) -> int:
    return len(spoken(plain(text)).split())


def speech_s(words) -> float:
    """About how long the voice takes to say `words`, at WORDS_PER_S: by the words she really says
    (voice.spoken), so a figure counts as it is said ("150" is "one hundred and fifty", four words)
    and a tip with a number in it is not timed shorter than it is."""
    return _said_words(str(words)) / WORDS_PER_S


# -- one line to say ----------------------------------------------------------------------------------

class GuideLine(str):
    """One guide line for App._say(src="guide"): the words themselves (a str), and with them `text`,
    `until` (the moment it stops being true in the voice's queue: voice.over), `stale_s` (how long it
    may wait there; None: the voice's usual rule), `tag` and `kind` ("opening", "disabled", "on" or
    "tip"). It is never urgent (`urgent` False, `priority` 0: the info level). The same fields can be
    read by name like a dict's (line["text"], line.get("until"), **line)."""
    FIELDS = ("text", "until", "stale_s", "tag", "kind", "urgent", "priority")

    def __new__(cls, text, *, kind: str = "tip", until: dict | None = None, stale_s: float | None = None,
                tag: str = TAG):
        line = super().__new__(cls, text)
        line.text = str.__str__(line)
        line.kind, line.until, line.stale_s, line.tag = kind, until, stale_s, tag
        line.urgent, line.priority = False, 0
        return line

    def keys(self):
        return self.FIELDS

    def __getitem__(self, key):
        if isinstance(key, str):
            if key in self.FIELDS:
                return getattr(self, key)
            raise KeyError(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        return getattr(self, key) if key in self.FIELDS else default

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.FIELDS}


# -- the layout's corners and their lines ----------------------------------------------------------------

def class_group(cls) -> str | None:
    """Which tips a car class hears: "gt" (LMGT3, GTE), "proto" (Hypercar, LMP2, LMP3 and anything
    else prototype-like), or None for a class not known (then only the tips for any car)."""
    if not isinstance(cls, str):
        return None
    k = "".join(ch for ch in cls.lower() if ch.isalnum())
    if not k or k == "unknown":
        return None
    if k in ("gtp", "dpi") or k.startswith(("lmp", "hyper", "lmh", "lmdh", "proto")) or "prototype" in k:
        return "proto"
    if "gt" in k:
        return "gt"
    return None


def layout_corners(layout) -> list:
    """The layout's corners, in lap order (its "c"); [] when it has none."""
    rows = layout.get("c") if isinstance(layout, dict) else None
    return [c for c in rows if isinstance(c, dict)] if isinstance(rows, (list, tuple)) else []


def layout_ok(layout) -> bool:
    """The layout can be guided: checked ("sure" is "ok", not a guess), with a length, and with at
    least one corner that has a place."""
    if not isinstance(layout, dict) or layout.get("sure") != "ok":
        return False
    if not _num(layout.get("len")) or layout["len"] <= 0:
        return False
    return any(_num(c.get("pos")) for c in layout_corners(layout))


def layout_title(layout) -> str | None:
    """The circuit and layout in words, for the screen."""
    if not isinstance(layout, dict):
        return None
    for k in ("title", "key"):
        v = layout.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def dir_word(d) -> str:
    """The corner's direction as it is said: "left", "right", "kink", "chicane", "right then left";
    "" when the data gives none."""
    return DIR_WORDS.get(d.strip().lower(), "") if isinstance(d, str) else ""


def corner_number(c) -> str:
    """The corner's number as it is said ("1", "8A"), "" when it has none (or "?")."""
    n = c.get("n") if isinstance(c, dict) else None
    if _whole(n):
        n = str(n)
    n = n.strip() if isinstance(n, str) else ""
    return n if any(ch.isalnum() for ch in n) else ""


def corner_label(c) -> str:
    """What the corner is called aloud: its short name ("say"), else "Turn <n>", else ""."""
    say = c.get("say") if isinstance(c, dict) else None
    if isinstance(say, str) and say.strip():
        return say.strip().rstrip(".").strip()
    n = corner_number(c)
    return f"Turn {n}" if n else ""


def corner_tips(c, group: str | None) -> list[str]:
    """The corner's tips for a class group, in the order they are said lap by lap: the class's own
    first, then those for any car."""
    tips = c.get("tips") if isinstance(c, dict) else None
    if not isinstance(tips, dict):
        return []
    out: list[str] = []
    for k in ((group,) if group in ("gt", "proto") else ()) + ("all",):
        rows = tips.get(k)
        for tip in rows if isinstance(rows, (list, tuple)) else ():
            if isinstance(tip, str) and tip.strip() and tip.strip() not in out:
                out.append(tip.strip())
    return out


# -- a line as the voice takes it ------------------------------------------------------------------------

_ORDINAL = re.compile(r"(?<![A-Za-z0-9])(\d{1,4})(?:st|nd|rd|th)(?![A-Za-z0-9])", re.IGNORECASE)
_ORDINAL_WORDS = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth",
                  "nine": "ninth", "twelve": "twelfth"}
_MARKS = {0x2018: "'", 0x2019: "'", 0x2013: "-", 0x2014: "-"}      # curly quotes and long dashes


def ordinal_words(n: int) -> str:
    """A place in words: 1 "first", 13 "thirteenth", 21 "twenty-first", 100 "one hundredth"."""
    words = number_words(n)
    i = max(words.rfind(" "), words.rfind("-")) + 1
    last = words[i:]
    if last in _ORDINAL_WORDS:
        last = _ORDINAL_WORDS[last]
    elif last.endswith("y"):
        last = last[:-1] + "ieth"
    else:
        last += "th"
    return words[:i] + last


def said(text) -> str:
    """A guide line as it is given to the voice. The voice takes plain letters, figures and a few
    marks only (voice.plain) and puts a space for anything else, with no pause, and it reads a
    figure and the letters after it apart (voice.spoken). So, in the said line only (the corner's
    name and its tip on the screen stay as they are written):

    - accents come off ("Portim\u00e3o" is said "Portimao", not "Portim o");
    - ";" becomes "," and "?" and "!" become ".", so the two halves of a tip keep their pause;
    - a place written in figures is put in words ("13th Corner" is "Thirteenth Corner", not
      "thirteen th Corner")."""
    text = unicodedata.normalize("NFKD", str(text))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).translate(_MARKS)
    text = re.sub(r"\s*;\s*", ", ", text)
    text = re.sub(r"\s*[?!]+", ".", text)

    def worded(m):
        n = int(m.group(1))
        if n < 1:
            return m.group(0)
        words = ordinal_words(n)
        starts = not m.start() or text[:m.start()].rstrip().endswith(".")
        return words.capitalize() if starts else words
    text = _ORDINAL.sub(worded, text)
    return re.sub(r"\s+", " ", text).strip()


def corner_lines(c, group: str | None) -> list[str]:
    """Every line the corner can say for a class group, in lap order: "<label>. <tip>" for each tip;
    with no tip the corner is only named ("Turn 6, left."). [] when there is nothing to say. Each
    line is as the voice takes it (said()), so the line said, the line made ahead and the line
    timed are the same words."""
    label = corner_label(c)
    tips = corner_tips(c, group)
    if tips:
        done = [t if t[-1] in ".!?" else t + "." for t in tips]
        return [said(f"{label}. {t}" if label else t) for t in done]
    word = dir_word(c.get("dir")) if isinstance(c, dict) else ""
    if label and word:
        return [said(f"{label}, {word}.")]
    if label:
        return [said(f"{label}.")]
    return [word.capitalize() + "."] if word else []


def warmup_label(crossings: int) -> str:
    """The warm-up's place in words: "Out lap", "Lap 1 of 3" ... "Lap 3 of 3", then "Done"."""
    if crossings <= 0:
        return "Out lap"
    if crossings < WARMUP_CROSSINGS:
        return f"Lap {crossings} of {WARMUP_CROSSINGS - 1}"
    return "Done"


# -- the speed recorder --------------------------------------------------------------------------------

class SpeedRecorder:
    """The car's speed by lap distance, in pieces of about `bin_m`. note() takes each reading while
    the car is driven on track; lap_done() at each crossing of the line keeps the lap if it is full
    (FULL_LAP of the pieces filled and not spoilt), with its few empty pieces joined up from the
    pieces either side, so every kept lap is whole; trace() is the middle value of the kept laps
    (the last `keep`), piece by piece. drop_lap() throws the lap in progress away (the pits, the
    monitor).

    Every kept lap is whole so that the middle value is always taken over all of them: were a piece
    missing from one lap, the middle of the other two would be half way between them, and one slow
    lap would then show as a slow-down that is not there."""

    def __init__(self, length_m, bin_m: float = BIN_M, keep: int = KEEP_LAPS):
        ok = _num(length_m) and length_m > 0 and _num(bin_m) and bin_m > 0
        self.length_m = float(length_m) if ok else 0.0
        self.n = max(1, min(MAX_BINS, round(self.length_m / bin_m))) if ok else 0
        self.bin_m = self.length_m / self.n if self.n else 0.0      # the pieces cover the lap exactly
        self.laps: deque = deque(maxlen=max(1, int(keep) if _whole(keep) else KEEP_LAPS))
        self._cur: list = [None] * self.n
        self._filled = 0
        self._last: tuple | None = None
        self._spoilt = False

    def note(self, dist_m, speed_kph) -> None:
        if not self.n or not _num(dist_m) or not _num(speed_kph) or speed_kph < 0:
            return
        m = float(dist_m) % self.length_m
        b = min(self.n - 1, int(m / self.bin_m))
        if self._last is not None:
            was_m, was_v, was_b = self._last
            step = (m - was_m) % self.length_m
            if 0 < step <= MAX_STEP_M:
                k = (b - was_b) % self.n
                for j in range(1, k):                  # the pieces passed between two readings
                    # Over the line, only the pieces after it: those before it are the end of the
                    # lap just done, and here they would stay as this lap's until it got back there.
                    if was_b + j >= self.n or b > was_b:
                        self._set((was_b + j) % self.n, was_v + (speed_kph - was_v) * j / k)
            elif step > self.length_m / 2 and self.length_m - step > 2.0:
                self._spoilt = True                    # the car went back: no clean lap
        if speed_kph < SPOIL_KPH:
            self._spoilt = True
        self._set(b, float(speed_kph))
        self._last = (m, float(speed_kph), b)

    def _set(self, i: int, v: float) -> None:
        if self._cur[i] is None:
            self._filled += 1
        self._cur[i] = v

    def spoil(self) -> None:
        self._spoilt = True

    def coverage(self) -> float:
        return self._filled / self.n if self.n else 0.0

    def drop_lap(self) -> None:
        if self._filled or self._last is not None or self._spoilt:
            self._cur = [None] * self.n
            self._filled, self._last, self._spoilt = 0, None, False

    def lap_done(self) -> bool:
        """The car crossed the line: keep the lap if it is a full clean one. True when it was kept."""
        full = bool(self.n) and not self._spoilt and self.coverage() >= FULL_LAP
        if full:
            whole = _filled(self._cur)
            self.laps.append(whole if whole is not None else self._cur)
        last = self._last
        self._cur = [None] * self.n
        self._filled, self._spoilt = 0, False
        self._last = last                              # the next lap joins on to this one's last reading
        return full

    def trace(self) -> list | None:
        """The speed in each piece: the middle value of the kept laps (None: a piece no lap filled).
        None when no lap is kept."""
        if not self.laps:
            return None
        out = []
        for i in range(self.n):
            seen = [lap[i] for lap in self.laps if lap[i] is not None]
            out.append(median(seen) if seen else None)
        return out


def _filled(trace) -> list | None:
    """The trace with its holes joined up round the lap (straight lines between the readings either
    side); None when under half of it is known."""
    if not isinstance(trace, (list, tuple)) or len(trace) < 8:
        return None
    n = len(trace)
    vals = [float(v) if _num(v) and v >= 0 else None for v in trace]
    known = [i for i, v in enumerate(vals) if v is not None]
    if len(known) < n / 2:
        return None
    if len(known) == n:
        return vals
    for a, b in zip(known, known[1:] + [known[0] + n]):
        gap = b - a
        for j in range(1, gap):
            vals[(a + j) % n] = vals[a] + (vals[b % n] - vals[a]) * j / gap
    return vals


def _smooth(vals: list, width: int) -> list:
    """A running mean round the lap, `width` pieces wide (odd)."""
    n = len(vals)
    half = max(0, min(width // 2, (n - 1) // 2))
    if not half:
        return list(vals)
    span = 2 * half + 1
    out = [0.0] * n
    for i in range(n):
        out[i] = sum(vals[(i + k) % n] for k in range(-half, half + 1)) / span
    return out


# -- the slow-downs --------------------------------------------------------------------------------------

def find_slowdowns(trace, bin_m, *, drop_kph: float = DROP_KPH, drop_share: float = DROP_SHARE,
                   brake_share: float = BRAKE_SHARE, smooth_m: float = SMOOTH_M) -> list[dict]:
    """The slow-downs of a lap's speed trace (the speed in km/h in each piece of `bin_m` metres, None
    for a piece not known), in lap order: for each, "min_m" and "min_kph" (its slowest point),
    "top_m" and "top_kph" (the fastest point before it), "brake_m" (where the slowing starts: the
    last place before the slowest point still within `brake_share` of that top speed) and "drop_kph".
    A slow-down counts only when it loses at least `drop_kph` and at least `drop_share` of the top
    speed: a small lift is not a corner. The lap is read from its fastest point round, so a
    slow-down across the start line is found whole."""
    vals = _filled(trace)
    if vals is None or not _num(bin_m) or bin_m <= 0:
        return []
    n = len(vals)
    sm = _smooth(vals, max(1, round(smooth_m / bin_m)) | 1)
    start = max(range(n), key=sm.__getitem__)
    row = sm[start:] + sm[:start] + [sm[start]]

    def need(v: float) -> float:
        return max(drop_kph, drop_share * v)

    found = []
    hi_i, hi_v = 0, row[0]
    lo_i, lo_v = 0, row[0]
    falling = False
    for i, v in enumerate(row):
        if not falling:
            if v > hi_v:
                hi_i, hi_v = i, v
            elif hi_v - v >= need(hi_v):
                falling, lo_i, lo_v = True, i, v
        elif v < lo_v:
            lo_i, lo_v = i, v
        elif v - lo_v >= need(v):
            found.append((hi_i, hi_v, lo_i, lo_v))
            falling, hi_i, hi_v = False, i, v

    def at(i: int) -> float:
        return round((((start + i) % n) + 0.5) * bin_m, 1)

    out = []
    for hi_i, hi_v, lo_i, lo_v in found:
        brake = hi_i
        for i in range(lo_i, hi_i - 1, -1):
            if row[i] >= (1.0 - brake_share) * hi_v:
                brake = i
                break
        out.append({"min_m": at(lo_i), "min_kph": round(lo_v, 1), "top_m": at(hi_i), "top_kph": round(hi_v, 1),
                    "brake_m": at(brake), "drop_kph": round(hi_v - lo_v, 1)})
    out.sort(key=lambda s: s["min_m"])
    return out


def lap_times(trace, bin_m) -> list | None:
    """A time table of the lap from its speed trace: the time (s) at the start of each piece, and
    the lap's time last. None when the trace is too thin. For how long the car takes from one place
    to another (travel_s)."""
    vals = _filled(trace)
    if vals is None or not _num(bin_m) or bin_m <= 0:
        return None
    out = [0.0]
    for v in vals:
        out.append(out[-1] + bin_m / (max(v, FLOOR_KPH) / 3.6))
    return out


def travel_s(times, bin_m, from_m, dist_m) -> float | None:
    """How long the lap's time table gives the car from `from_m` over the next `dist_m` metres
    (under one lap). None when it cannot say."""
    if not isinstance(times, list) or len(times) < 2 or not _num(bin_m) or bin_m <= 0 \
            or not _num(from_m) or not _num(dist_m) or dist_m < 0:
        return None
    n = len(times) - 1
    length = n * bin_m

    def at(m: float) -> float:
        m %= length
        b = min(n - 1, int(m / bin_m))
        return times[b] + (times[b + 1] - times[b]) * (m - b * bin_m) / bin_m

    a, b = at(from_m), at(from_m + min(dist_m, length * 0.999))
    return b - a if b >= a else b - a + times[n]


# -- the line-up -----------------------------------------------------------------------------------------

def _apart(a: float, b: float, length: float) -> float:
    """How far apart two places are round the lap (the short way)."""
    d = abs(a - b) % length
    return min(d, length - d)


def _score(places: list, mins: list, length: float, near_m: float) -> tuple:
    """How well shifted research places fit the slow-downs' slowest points: (corners matched, the
    middle error). Each slow-down goes to the nearest corner within `near_m`."""
    ps = sorted(places)
    n = len(ps)
    best: dict = {}
    for m in mins:
        j = bisect_left(ps, m)
        for k in (j - 1, j):
            p = ps[k % n]
            d = _apart(p, m, length)
            if d <= near_m and d < best.get(p, near_m + 1.0):
                best[p] = d
    return (len(best), median(best.values()) if best else float("inf"))


def _pairs(places: list, mins: list, length: float, near_m: float) -> dict:
    """Which research corner is which slow-down, in lap order (no pair crosses another): the most
    pairs within `near_m`, and of those the smallest errors. `places` and `mins` are lists of
    (metres, id); returns {corner id: (slow-down id, error m)}. The lap is cut open in the longest
    gap between corners, where no pair can lie across the cut."""
    if not places or not mins:
        return {}
    ps = sorted(p for p, _ in places)
    gaps = [((ps[(k + 1) % len(ps)] - p) % length or length, p) for k, p in enumerate(ps)]
    gap, after = max(gaps)
    cut = (after + gap / 2.0) % length
    a = sorted(((p - cut) % length, i) for p, i in places)
    b = sorted(((m - cut) % length, j) for m, j in mins)
    n, m = len(a), len(b)
    table = [[(0, 0.0)] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            best = max(table[i + 1][j], table[i][j + 1])
            d = abs(a[i][0] - b[j][0])
            if d <= near_m:
                c, e = table[i + 1][j + 1]
                best = max(best, (c + 1, e - d))
            table[i][j] = best
    out: dict = {}
    i = j = 0
    while i < n and j < m:
        d = abs(a[i][0] - b[j][0])
        c, e = table[i + 1][j + 1]
        if d <= near_m and table[i][j] == (c + 1, e - d):
            out[a[i][1]] = (b[j][1], d)
            i, j = i + 1, j + 1
        elif table[i][j] == table[i + 1][j]:
            i += 1
        else:
            j += 1
    return out


def line_up(corners, research_len_m, game_len_m, slowdowns, *, search_m: float = SEARCH_M,
            step_m: float = STEP_M, near_m: float = NEAR_M, key_share: float = KEY_SHARE) -> dict | None:
    """Fit the layout's research corners to the slow-downs found on the driver's laps.

    The research places ("pos", metres from the research's line) are scaled by game length over
    research length, then one shift (within `search_m` either way, round the lap) is looked for that
    puts the most corners within `near_m` of a slow-down's slowest point (ties: the smallest middle
    error, then the smallest shift). Corners and slow-downs are then paired in lap order.

    Returns None when there is nothing to fit (no length, no corner with a place); else a dict:
    "ok" (accepted: at least `key_share` of the key corners matched, all the placed corners when none
    is marked key, and at least MIN_MATCHED corners in all), "shift_m", "scale", "matched",
    "key_matched", "key_total", "median_err_m", and "corners", one row for each corner with a place,
    in lap order from the game's line: {"i" (its index in `corners`), "pos_m" (where the corner is,
    game metres), "at_m" (the place to speak before: the braking point), "matched"}. A corner with
    no slow-down keeps its shifted research place for both."""
    if not (_num(research_len_m) and research_len_m > 0 and _num(game_len_m) and game_len_m > 0):
        return None
    length = float(game_len_m)
    scale = length / float(research_len_m)
    rows = [(i, (c["pos"] * scale) % length) for i, c in enumerate(corners if isinstance(corners, (list, tuple)) else ())
            if isinstance(c, dict) and _num(c.get("pos"))]
    if not rows:
        return None
    slow = [s for s in (slowdowns if isinstance(slowdowns, (list, tuple)) else ())
            if isinstance(s, dict) and _num(s.get("min_m"))]
    mins = [float(s["min_m"]) % length for s in slow]
    step = float(step_m) if _num(step_m) and step_m > 0 else STEP_M
    steps = int(max(0.0, search_m) // step) if _num(search_m) else 0
    best_key, shift = None, 0.0
    for q in range(-steps, steps + 1):
        s = q * step
        count, err = _score([(p + s) % length for _, p in rows], mins, length, near_m)
        key = (count, -err, -abs(s))
        if best_key is None or key > best_key:
            best_key, shift = key, s
    placed = [((p + shift) % length, i) for i, p in rows]
    pairs = _pairs(placed, [(m, j) for j, m in enumerate(mins)], length, near_m)
    keys = [i for i, _ in rows if corners[i].get("key") is True] or [i for i, _ in rows]
    key_hit = sum(1 for i in keys if i in pairs)
    ok = key_hit >= max(1, math.ceil(key_share * len(keys) - 1e-9)) and len(pairs) >= min(MIN_MATCHED, len(rows))
    out = []
    for p, i in placed:
        if i in pairs:
            s = slow[pairs[i][0]]
            pos = float(s["min_m"]) % length
            at = float(s["brake_m"]) % length if _num(s.get("brake_m")) else pos
        else:
            pos = at = p
        out.append({"i": i, "pos_m": round(pos, 1), "at_m": round(at, 1), "matched": i in pairs})
    out.sort(key=lambda r: r["pos_m"])
    errs = [d for _, d in pairs.values()]
    return {"ok": ok, "shift_m": shift, "scale": scale, "matched": len(pairs), "key_matched": key_hit,
            "key_total": len(keys), "median_err_m": round(median(errs), 1) if errs else None, "corners": out}


# -- the mode ------------------------------------------------------------------------------------------

class TrackGuide:
    """Track Guide Mode for one session. `mode_on` False: update() gives (None, []) and nothing else
    happens (race engineer mode). `lookup(track_name, length_m)` gives the layout's dict or None (it
    is asked once for each track name and length); or the layout itself is given (`layout`).

    update(snap, state) -> (state["track_guide"], lines): the dict for the pages and the GuideLines
    to say now, in order, each for App._say(src="guide"). It never raises: a fault is kept in
    `fault` and the last dict is given again."""

    def __init__(self, mode_on: bool = True, *, lookup=None, layout: dict | None = None, data=None):
        self.on = bool(mode_on)
        if data is not None and lookup is None and layout is None:      # either, under the spec's name
            lookup, layout = (data, None) if callable(data) else (None, data)
        self._lookup = lookup if callable(lookup) else None
        self._fixed = isinstance(layout, dict)
        self._layout: dict | None = layout if self._fixed else None
        self._data = layout_ok(self._layout)
        self._asked: tuple | None = None
        self.fault: str | None = None
        self._why: str | None = None          # why it is disabled (latched for the session)
        self._told = False                    # "Track Guide Mode disabled." has been said
        self._others = 0                      # updates running with another car on track
        self._armed = True                    # the opening call is owed at the next exit
        self._run = False                     # a run is on: the car has left the pits
        self._crossings = 0
        self._guiding = False                 # "Track guide on." has been said this run
        self._line_ready = False              # the car has been round to the middle of the lap
        self._drove_in = False                # this visit to the pits was driven into
        self._prev: dict | None = None
        self._rec: SpeedRecorder | None = None
        self._fit: dict | None = None
        self._times: list | None = None
        self._places: list = []
        self._lines: dict = {}
        self._group: str | None = None
        self._passes: dict = {}               # corner -> times passed since the guide came on
        self._far: dict = {}                  # corner -> the car has been well away from it since it was passed
        self._handled: dict = {}              # corner -> its line for this pass is said or dropped
        self._ahead: dict = {}
        self._clock = 0.0
        self._busy_until = float("-inf")
        self._last: str | None = None
        self._next: dict | None = None
        self._state: dict | None = self._publish() if self.on else None

    # -- what the server reads ---------------------------------------------------------------------

    def last_line(self) -> str | None:
        """The last guide line given to be said (the repeat key), or None."""
        return self._last

    def lines_to_premake(self, limit: int | None = None) -> tuple:
        """The lines this layout can say for the car's class, for the voice to make ahead: the fixed
        calls first, then every corner's first line, then every corner's second, and so on (so a
        `limit` keeps the ones heard first). () when the mode is off or disabled."""
        if not self.on or self._why:
            return ()
        out = [OPENING, ON_WORDS, DISABLED_WORDS] if self._data else [OPENING_NO_DATA, DISABLED_WORDS]
        if self._data:
            rows = [corner_lines(c, self._group) for c in layout_corners(self._layout) if _num(c.get("pos"))]
            for k in range(max((len(r) for r in rows), default=0)):
                for r in rows:
                    if k < len(r) and r[k] not in out:
                        out.append(r[k])
        if _whole(limit) and limit >= 0:
            out = out[:limit]
        return tuple(out)

    def update(self, snap, state=None) -> tuple:
        if not self.on:
            return None, []
        try:
            lines = self._update(snap, state if isinstance(state, dict) else {})
        except Exception as exc:              # noqa: BLE001 - a fault here must never stop the loop
            self.fault = f"{type(exc).__name__}: {exc}"
            return self._state, []
        for line in lines:
            self._last = line.text
            self._busy_until = self._clock + speech_s(line) + GAP_S
        if lines and self._state is not None:
            self._state["last"] = self._last
        return self._state, lines

    # -- one update ---------------------------------------------------------------------------------

    def _update(self, snap, state: dict) -> list:
        if snap is None:
            return []
        lines: list = []
        extra = getattr(snap, "extra", None)
        extra = extra if isinstance(extra, dict) else {}
        cars = getattr(snap, "cars", None)
        cars = [c for c in cars if c is not None] if isinstance(cars, (list, tuple)) else []
        pid = getattr(snap, "player_id", None)
        me = next((c for c in cars if getattr(c, "id", None) == pid), None) if pid is not None else None
        self._tick(getattr(snap, "elapsed_s", None))

        if self._why is None:
            self._why = self._not_allowed(extra, cars, me, pid)
        if self._why:
            if not self._told:
                self._told = True
                lines.append(GuideLine(DISABLED_WORDS, kind="disabled", stale_s=OPENING_STALE_S))
            self._next = None
            self._state = self._publish()
            return lines

        length = getattr(snap, "track_length_m", None)
        length = float(length) if _num(length) and length > 0 else None
        self._find_layout(getattr(snap, "track_name", None), length)
        if me is None:
            # No car for now. Where it last was (on track, in the pits) is kept, so a car that comes
            # back standing in the pits is still seen as put there; its place on the lap is not, so
            # no crossing is read across the gap.
            self._break()
            if self._prev is not None:
                self._prev = dict(self._prev, live=False, frac=None, laps=None)
            self._state = self._publish()
            return lines

        player = state.get("player") if isinstance(state.get("player"), dict) else {}
        group = class_group(getattr(me, "cls", None)) or class_group(player.get("cls"))
        if group != self._group and group is not None:
            self._group, self._lines = group, {}
        driven = not_driven(snap) is None if isinstance(getattr(snap, "extra", None), dict) else True
        in_pit = not _on_track(me)
        detail = getattr(me, "pit_detail", None)
        garage = isinstance(detail, dict) and detail.get("garage") is True
        speed = getattr(me, "speed_kph", None)
        speed = float(speed) if _num(speed) and speed >= 0 else 0.0
        frac = getattr(me, "lap_frac", None)
        frac = float(frac) if _num(frac) and 0.0 <= frac <= 1.0 else None
        laps = getattr(me, "laps", None)
        laps = laps if _whole(laps) else None
        away = in_pit and extra.get("in_realtime") is False        # at the garage screen
        prev = self._prev
        if not in_pit:
            self._drove_in = False
        elif prev and not prev["in_pit"]:
            # Into the pit lane at speed: driven in. Straight from the track into the garage is never
            # driven, whatever the speed reads at that moment.
            self._drove_in = speed >= TELEPORT_KPH and not garage

        # Back in the garage (Esc): the count starts again, and the opening call is owed. Three
        # signs: the garage flag comes on in a visit the car did not drive into (in a stop driven
        # into, the flag is the car at its own box), the car is suddenly in the pits standing still,
        # or the driver is at the garage screen with the car in the pits.
        back = bool((garage and not self._drove_in and not (prev and prev["garage"]))
                    or (prev and not prev["in_pit"] and in_pit and speed < TELEPORT_KPH)
                    or (away and not (prev and prev["away"])))
        if back:
            self._to_garage()

        # Leaving to start a run: the opening call (never in the update that put the car in the garage).
        if self._armed and not back and driven and (not in_pit or speed > MOVE_KPH):
            self._armed, self._run, self._crossings, self._guiding = False, True, 0, False
            lines.append(GuideLine(OPENING if self._data else OPENING_NO_DATA, kind="opening",
                                   stale_s=OPENING_STALE_S))

        live = driven and not in_pit and frac is not None
        if live and length is not None:
            if self._rec is None or abs(self._rec.length_m - length) > 0.5:
                # Another lap length: what was learnt is of no use, and the guide has to line up again.
                self._rec, self._fit, self._times, self._places = SpeedRecorder(length), None, None, []
                self._guiding = False
            if prev and prev["live"] and prev["frac"] < LINE_LO and frac > LINE_HI:
                self._line_ready = False                       # back over the line the wrong way
            if prev and prev["live"] and self._line_ready and (
                    (prev["frac"] > LINE_HI and frac < LINE_LO)
                    or (laps is not None and prev["laps"] is not None and laps > prev["laps"]
                        and (frac < LINE_LO or prev["frac"] > LINE_HI))):
                self._line_ready = False
                self._crossed(length, lines)
            if LINE_LO <= frac <= LINE_HI:
                self._line_ready = True
            self._rec.note(frac * length, speed)
        else:
            self._line_ready = False
            if self._rec is not None:
                self._rec.drop_lap()

        self._next = None
        if live and length is not None and self._guiding and self._places:
            tip = self._tip(frac * length, speed, length, state, pid, laps, frac)
            if tip is not None:
                lines.append(tip)
        else:
            self._break()
        self._prev = {"in_pit": in_pit, "garage": garage, "away": away, "live": live, "frac": frac, "laps": laps}
        self._state = self._publish()
        return lines

    def _tick(self, elapsed) -> None:
        now = float(elapsed) if _num(elapsed) else self._clock + 0.1
        if now < self._clock - 5.0:               # the clock went back: nothing is being said any more
            self._busy_until = float("-inf")
        self._clock = now

    def _not_allowed(self, extra: dict, cars: list, me, pid) -> str | None:
        if extra.get("game") != GAME:
            return WHY_GAME
        n = extra.get("session")
        if not _whole(n) or n not in SESSIONS:
            return WHY_SESSION
        # Another car on track: any car but the player's out of the pits and its garage. It has to be
        # seen there on OTHERS_UPDATES updates running, so that one bad reading of a car's pit flag
        # (a session loading) does not switch the mode off for the whole session.
        if me is not None and any(getattr(c, "id", None) != pid and _on_track(c) for c in cars):
            self._others += 1
            if self._others >= OTHERS_UPDATES:
                return WHY_CARS
        else:
            self._others = 0
        return None

    def _find_layout(self, name, length) -> None:
        if self._fixed or self._lookup is None or length is None or not isinstance(name, str) or not name.strip():
            return
        key = (name, round(length))
        if key == self._asked:
            return
        self._asked = key
        try:
            found = self._lookup(name, length)
        except Exception:                         # noqa: BLE001 - no data is no guide, never a fault
            found = None
        self._layout = found if isinstance(found, dict) else None
        self._data = layout_ok(self._layout)
        self._fit, self._places, self._lines, self._guiding = None, [], {}, False

    def _to_garage(self) -> None:
        self._armed, self._run, self._crossings, self._guiding = True, False, 0, False
        self._line_ready = False
        self._passes, self._far = {}, {}
        self._break()
        if self._rec is not None:
            self._rec.drop_lap()

    def _break(self) -> None:
        """The car is not being followed round the lap now (the pits, the monitor, no car)."""
        self._ahead, self._handled, self._next = {}, {}, None

    def _crossed(self, length: float, lines: list) -> None:
        """The car crossed the start line on track."""
        if self._run:
            self._crossings += 1
        if self._rec is not None and self._rec.lap_done() and self._data:
            self._learn(length)
        if self._run and self._crossings >= WARMUP_CROSSINGS and self._data and self._places and not self._guiding:
            self._guiding, self._passes, self._far = True, {}, {}
            self._break()
            lines.append(GuideLine(ON_WORDS, kind="on", stale_s=ON_STALE_S, until={"track": True}))
            # She is saying it from now: no tip in this same update, and none until it is done.
            self._busy_until = self._clock + speech_s(ON_WORDS) + GAP_S

    def _learn(self, length: float) -> None:
        """A full lap is in: find the slow-downs and line the research corners up with them. A fit
        that is not accepted leaves the last accepted one in place."""
        trace = self._rec.trace()
        times = lap_times(trace, self._rec.bin_m)
        if times is not None:
            self._times = times
        corners = layout_corners(self._layout)
        fit = line_up(corners, self._layout.get("len"), length, find_slowdowns(trace, self._rec.bin_m))
        if not fit or not fit["ok"]:
            return
        self._fit, self._lines = fit, {}
        self._places = [{"i": r["i"], "c": corners[r["i"]], "pos_m": r["pos_m"], "at_m": r["at_m"],
                         "matched": r["matched"], "key": corners[r["i"]].get("key") is True}
                        for r in fit["corners"]]

    def _lines_for(self, place: dict) -> list:
        """What this corner can say: its tips, or its name alone when a slow-down was found for it
        (a flat kink with no tip is never spoken)."""
        i = place["i"]
        if i not in self._lines:
            rows = corner_lines(place["c"], self._group)
            if not place["matched"] and not corner_tips(place["c"], self._group):
                rows = []
            self._lines[i] = rows
        return self._lines[i]

    def _eta(self, car_m: float, dist: float, mps: float, length: float, *, ahead: bool = False) -> float:
        """Seconds until the car is `dist` metres on. For the corner it is coming to: the sooner of
        distance over its speed now and the learnt lap's time for that stretch. `ahead` (a corner
        beyond the next braking zone): the learnt lap's time, since the car will slow before it.
        The learnt time is cut by PACE_MARGIN: the laps it comes from were the warm-up's, driven
        slowly, and a tip a little early is right where one a little late is not. A car going quicker
        now than those laps did at this same place (the first laps after "Warm up slowly.") is taken
        to stay that much quicker to the corner, down to PACE_LEAST of the learnt time."""
        now = dist / mps if mps > 0 else float("inf")
        rec = self._rec
        learnt = travel_s(self._times, rec.bin_m, car_m, dist) if rec is not None and self._times else None
        if learnt is None:
            return now
        here = travel_s(self._times, rec.bin_m, car_m, rec.bin_m)     # the learnt laps' time over this piece
        if here and mps > 0:
            learnt *= max(PACE_LEAST, min(1.0, rec.bin_m / here / mps + PACE_SPARE))
        return learnt * PACE_MARGIN if ahead else min(now, learnt * PACE_MARGIN)

    def _tip(self, car_m: float, speed: float, length: float, state: dict, pid, laps, frac) -> GuideLine | None:
        """The tip to say now, if one is due. Also notes each corner passed and the next corner for
        the screen."""
        nearest = None
        for p in self._places:
            i = p["i"]
            gap = (p["pos_m"] - car_m) % length
            was = self._ahead.get(i)
            if 0.25 * length < gap < 0.75 * length:
                self._far[i] = True
            if was is not None and gap - was > length / 2:       # the car has just passed it
                # Once a lap: a car that spins there, or rolls back over the place and comes on
                # again, has not done another lap, and the corner's next tip waits for the next lap.
                if self._far.get(i, True):
                    self._passes[i] = self._passes.get(i, 0) + 1
                    self._far[i] = False
                self._handled.pop(i, None)
            self._ahead[i] = gap
            if nearest is None or gap < nearest[0]:
                nearest = (gap, p)
        if nearest is not None:
            gap, p = nearest
            rows = self._lines_for(p)
            c = p["c"]
            tips = corner_tips(c, self._group)
            name = c.get("name") if isinstance(c.get("name"), str) and c.get("name").strip() else None
            self._next = {"n": corner_number(c) or None, "name": name, "say": corner_label(c) or None,
                          "dir": dir_word(c.get("dir")) or None,
                          "tip": tips[self._passes.get(p["i"], 0) % len(tips)] if tips else None,
                          "line": rows[self._passes.get(p["i"], 0) % len(rows)] if rows else None,
                          "dist_m": int(round(gap)), "key": p["key"]}
        if speed < MIN_TIP_KPH:
            return None
        mps = speed / 3.6
        todo = []
        for p in self._places:
            i = p["i"]
            rows = self._lines_for(p)
            if not rows or self._handled.get(i):
                continue
            dist = (p["at_m"] - car_m) % length
            text = rows[self._passes.get(i, 0) % len(rows)]
            todo.append({"p": p, "dist": dist, "text": text, "dur": speech_s(text)})
        todo.sort(key=lambda r: r["dist"])
        # A corner with another slow-down's slowest point still to come before its own braking point
        # is beyond that braking zone, whether or not that other corner's line has been said: the
        # car's speed now says nothing about how long it takes to get there.
        slowest = [(p["pos_m"] - car_m) % length for p in self._places if p["matched"]]
        for r in todo:
            r["t"] = self._eta(car_m, r["dist"], mps, length, ahead=any(g < r["dist"] - 1.0 for g in slowest))
            r["latest"] = r["t"] - r["dur"] - LATEST_END_S       # seconds until it must have started
        busy = max(0.0, self._busy_until - self._clock)
        for r in todo:
            i = r["p"]["i"]
            if r["latest"] < 0:                                  # it could no longer end in time
                self._handled[i] = True
                continue
            if r["t"] > r["dur"] + END_BEFORE_S + START_SLACK_S:
                continue                                         # not due yet
            if busy > r["latest"]:                               # the line before it will not be done in time
                self._handled[i] = True
                continue
            if busy > 0:
                return None                                      # wait for the line before it
            if any(self._beats(o, r) for o in todo
                   if o is not r and not self._handled.get(o["p"]["i"]) and r["dur"] + GAP_S > o["latest"] >= 0):
                self._handled[i] = True                          # both will not fit, and the other wins
                continue
            self._handled[i] = True
            wait = max(MIN_STALE_S, r["latest"])
            until = {"track": True}
            lap, at = self._moment(state, pid, laps, frac)
            if lap is not None:
                until["at"] = round(lap + at + wait * mps / length, 5)
            return GuideLine(r["text"], kind="tip", stale_s=round(wait, 2), until=until)
        return None

    @staticmethod
    def _beats(other: dict, this: dict) -> bool:
        """Of two corners whose lines cannot both be said, `other` wins: the key corner, else the
        earlier one."""
        if other["p"]["key"] != this["p"]["key"]:
            return other["p"]["key"]
        return other["dist"] < this["dist"]

    @staticmethod
    def _moment(state: dict, pid, laps, frac) -> tuple:
        """The car's lap and share of it as the voice counts them (pitcalls.car_moment: the engineer's
        lap in progress and the car's row), else the snapshot's own."""
        player = state.get("player") if isinstance(state.get("player"), dict) else {}
        lap = player.get("lap")
        if not _whole(lap):
            lap = laps + 1 if laps is not None else None
        rows = state.get("cars") if isinstance(state.get("cars"), (list, tuple)) else ()
        row = next((c for c in rows if isinstance(c, dict) and c.get("id") == pid), None)
        at = (row or {}).get("frac")
        return lap, float(at) if _num(at) and 0.0 <= at <= 1.0 else frac

    def _status(self) -> str:
        if self._why:
            return "disabled"
        if not self._data:
            return "no_data"
        if not self._run:
            return "waiting"
        if self._crossings < WARMUP_CROSSINGS:
            return "warmup"
        return "guiding" if self._guiding else "learning"

    def _publish(self) -> dict:
        status = self._status()
        crossings = min(self._crossings, WARMUP_CROSSINGS)
        return {"on": True, "status": status,
                "reason": self._why if status == "disabled" else NO_DATA_WORDS if status == "no_data" else None,
                "warmup": {"crossings": crossings, "label": warmup_label(crossings)},
                "layout": layout_title(self._layout),
                "next": self._next if status == "guiding" else None,
                "last": self._last,
                "corners": len(self._places)}
