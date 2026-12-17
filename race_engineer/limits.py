"""Track limits points (Le Mans Ultimate): how many the player has, where the penalty comes, and the
words the radio and the "Track limits now" key say about them.

Le Mans Ultimate's shared memory (InternalsPlugin.hpp, December 2026) gives, in steps:
  telemetry mTrackLimitsSteps            the player's points, "normalized": points x steps a point
  scoring   mTrackLimitsStepsPerPoint    steps in one point
  scoring   mTrackLimitsStepsPerPenalty  steps that make a penalty
so points = steps / steps a point, and the penalty comes at steps a penalty / steps a point points.
lmu_source.py puts the three in Snapshot.extra as "track_limits_steps", "track_limits_steps_per_point"
and "track_limits_steps_per_penalty". NOT YET SEEN LIVE: the radio log has a "limits" line each time
one of them changes, so the first session shows what the game really sends (docs/LE-MANS-ULTIMATE.md).

Not known (nothing shown or said; the key says "Track limits not known."): a source without them
(iRacing, the simulator), and figures that make no sense, as an offline session with track limits off
may give: no steps a point or a penalty (zero), or a penalty under one point.

The colour (state "level"): "" (grey), "amber" from one point before the penalty, "red" at the last
step before it (and at or past it). When a point is one step (whole points), one point before the
penalty is the last step, so amber starts at two points before it there: amber always comes before red.
"Next one is a penalty." (state "next_penalty") is said with one point or less left. Standard library
only.
"""
from __future__ import annotations

KEYS = ("track_limits_steps", "track_limits_steps_per_point", "track_limits_steps_per_penalty")
NOT_KNOWN = "Track limits not known."


def _count(v) -> int | None:
    """A whole number of steps from the game (a uint8), or None."""
    if isinstance(v, bool) or not isinstance(v, int) or v < 0:
        return None
    return v


def read_raw(extra: dict | None) -> tuple[int, int, int] | None:
    """(steps, steps a point, steps a penalty) as the source gave them; None when it gives none."""
    extra = extra or {}
    vals = [_count(extra.get(k)) for k in KEYS]
    return None if any(v is None for v in vals) else (vals[0], vals[1], vals[2])


def figure(x: float) -> str:
    """Points as said and shown: 3, 2.5, 2.25 (no more than two decimals, no trailing zeros)."""
    return f"{round(x, 2):.2f}".rstrip("0").rstrip(".")


def status(raw: tuple[int, int, int] | None) -> dict:
    """The state's "track_limits" block from (steps, steps a point, steps a penalty)."""
    out = {"known": False, "points": None, "limit": None, "steps": None, "steps_per_point": None,
           "steps_per_penalty": None, "left": None, "level": "", "next_penalty": False, "over": False}
    if raw is None:
        return out
    steps, per_point, per_penalty = raw
    out.update(steps=steps, steps_per_point=per_point, steps_per_penalty=per_penalty)
    if per_point <= 0 or per_penalty < per_point:
        return out                               # zeros, or a penalty under one point: not known
    left = per_penalty - steps                   # steps still to go before the penalty
    over = left <= 0
    level = "red" if left <= 1 else "amber" if left <= max(per_point, 2) else ""
    out.update(known=True, points=round(steps / per_point, 3), limit=round(per_penalty / per_point, 3),
               left=round(max(0, left) / per_point, 3), level=level,
               next_penalty=not over and left <= per_point, over=over)
    return out


def call_words(block: dict) -> str:
    """The radio's call when the points go up: "Track limits, 3 of 4." and, with one point or less
    left, "Track limits, 3 of 4. Next one is a penalty." "" when not known or at the penalty (the
    penalty call says that)."""
    if not block or not block.get("known") or block.get("over"):
        return ""
    words = f"Track limits, {figure(block['points'])} of {figure(block['limit'])}."
    return words + " Next one is a penalty." if block.get("next_penalty") else words


def key_words(block: dict | None) -> tuple[str, dict | None]:
    """The "Track limits now" key (keys.py "limits"): (words, figures for the radio log)."""
    if not block or not block.get("known"):
        return NOT_KNOWN, None
    figs = {k: block.get(k) for k in ("points", "limit", "steps", "steps_per_point", "steps_per_penalty")}
    words = f"Track limits, {figure(block['points'])} of {figure(block['limit'])}."
    if block.get("over"):
        return words + " Penalty reached.", figs
    return (words + " Next one is a penalty." if block.get("next_penalty") else words), figs


class TrackLimits:
    """The player's track limits this session (a new session gets a new Engineer, and with it a new
    one of these). Each change of the game's three raw figures is kept for the radio log
    (take_events()), so the first live session shows what the game sends. An update with no figures
    (no player telemetry for a moment) is not a change: the same figures after it make no new line."""

    def __init__(self):
        self.raw: tuple[int, int, int] | None = None
        self._logged: tuple[int, int, int] | None = None    # the figures of the last line kept
        self._events: list[dict] = []

    def update(self, extra: dict | None) -> dict:
        raw = read_raw(extra)
        if raw is not None and raw != self._logged:
            self._logged = raw
            block = status(raw)
            self._events.append({"steps": raw[0], "per_point": raw[1], "per_penalty": raw[2],
                                 "known": block["known"], "points": block["points"], "limit": block["limit"]})
            if len(self._events) > 50:           # never read (no server): keep it small
                del self._events[:-50]
        self.raw = raw
        return self.state()

    def state(self) -> dict:
        return status(self.raw)

    def take_events(self) -> list[dict]:
        out, self._events = self._events, []
        return out
