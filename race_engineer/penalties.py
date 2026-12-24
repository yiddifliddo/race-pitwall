"""Penalties given to the player: when one arrives, what kind it is (where the game says), whether it
was served in the pit lane or cleared, and the words the voice says about it.

The sources put in Snapshot.extra:
  "penalties"       the player's outstanding penalties now (int), or None when the game does not say
                    (the simulator: then nothing here is shown);
  "penalty_kind"    "drive-through", "stop-go", "black flag" (iRacing) or None (not known);
  "penalty_reason"  the game's reason, e.g. "speeding", or None;
  "penalty_stop_s"  a stop-and-go's seconds, or None.
Le Mans Ultimate: the count is the player's mNumPenalties; the kind and reason are read from the
game's scoring stream (the results lines), NOT YET SEEN LIVE: without them it says "Penalty".
iRacing: the black flag in the player's CarIdxSessionFlags (a drive-through or stop-and-go to serve;
the telemetry does not say which), only when it is not furled.

  "slow_down"       iRacing only: a furled black flag is out for the player (True), the warning for a
                    cut or a blocking move: slow down or give the place back, no stop (False: none;
                    absent or None: the game does not say). Never a penalty to serve, never "box":
                    SlowDownWatch below, and pitcalls says "Slow down. Give the place back or lose
                    the time." once a warning and "Slow-down cleared." when it goes. Read as
                    CrewChief reads it (a stop only for Black without Furled, a slow-down for
                    Furled outside qualifying); in qualifying it is never a slow-down.
"""
from __future__ import annotations

KIND_WORDS = {"drive-through": "Drive-through", "stop-go": "Stop-and-go", "black flag": "Black flag"}
SERVED_WINDOW_S = 45.0          # a count that falls this soon after the pit lane: served there
SLOW_DOWN_WORDS = "Slow down. Give the place back or lose the time."
SLOW_DOWN_DONE_WORDS = "Slow-down cleared."
SLOW_CLEAR_S = 2.0              # a furled flag gone this long: that warning is over (a new one is a new call)


def penalty_words(kind: str | None, reason: str | None = None, stop_s: float | None = None) -> str:
    """ "Drive-through penalty for speeding." / "Stop-and-go penalty, 10 seconds." / "Black flag." """
    if kind == "black flag":
        return "Black flag."
    head = f"{KIND_WORDS.get(kind or '', '')} penalty".strip().capitalize() if kind in KIND_WORDS else "Penalty"
    if kind == "stop-go" and stop_s:
        head += f", {stop_s:g} seconds"
    if reason:
        head += f" for {reason.strip().rstrip('.').lower()}"
    return head + "."


def short_words(kind: str | None) -> str:
    """The once-a-lap reminder's name for it: "Drive-through.", "Penalty." """
    return f"{KIND_WORDS[kind]}." if kind in KIND_WORDS else "Penalty."


class PenaltyTracker:
    def __init__(self):
        self.known = False                     # the source gives a count at all
        self.outstanding = 0
        self.events: list[dict] = []           # every penalty this session, oldest first
        self._last_pit_s: float | None = None  # session time the car was last in the pit lane
        self._lap_given = 0                    # penalties given on the lap in progress
        self._lap_served = False

    def update(self, snap, player, lap: int) -> None:
        now = snap.elapsed_s
        if player.in_pit:
            self._last_pit_s = now
        n = snap.extra.get("penalties")
        if n is None or isinstance(n, bool) or not isinstance(n, int) or n < 0:
            return
        self.known = True
        kind, reason = snap.extra.get("penalty_kind"), snap.extra.get("penalty_reason")
        stop_s = snap.extra.get("penalty_stop_s")
        if n > self.outstanding:
            for _ in range(n - self.outstanding):
                self.events.append({"kind": kind, "reason": reason, "stop_s": stop_s, "lap": lap,
                                    "at_s": round(now, 1), "served_lap": None, "served_s": None,
                                    "how": None})
                self._lap_given += 1
        elif n < self.outstanding:
            open_ = [e for e in self.events if e["how"] is None]
            in_lane = self._last_pit_s is not None and now - self._last_pit_s <= SERVED_WINDOW_S
            for e in open_[:self.outstanding - n]:     # the oldest first
                e.update(served_lap=lap, served_s=round(now, 1), how="served" if in_lane else "cleared")
                self._lap_served = self._lap_served or in_lane
        else:
            # The kind and reason can come a moment after the count (Le Mans Ultimate's stream).
            for e in self.events:
                if e["how"] is None and e["kind"] is None and kind:
                    e.update(kind=kind, reason=reason, stop_s=stop_s)
        self.outstanding = n

    def current(self) -> dict | None:
        """The oldest penalty still to serve, or None."""
        return next((e for e in self.events if e["how"] is None), None) if self.outstanding else None

    def state(self, lap: int) -> dict | None:
        """For the screens and the voice: None when the game says nothing about penalties."""
        if not self.known:
            return None
        cur = self.current()
        return {"outstanding": self.outstanding,
                "kind": cur["kind"] if cur else None, "reason": cur["reason"] if cur else None,
                "stop_s": cur["stop_s"] if cur else None,
                "words": penalty_words(cur["kind"], cur["reason"], cur["stop_s"]) if cur else None,
                "since_lap": cur["lap"] if cur else None,
                "laps_since": lap - cur["lap"] if cur else None,
                "events": [dict(e, n=i) for i, e in enumerate(self.events)]}

    def lap_fields(self) -> dict:
        """For the lap just completed, in the lap log: penalties given on it, one served on it, and
        how many were still to serve at the line. Then starts the next lap."""
        out = {"penalties_given": self._lap_given, "penalty_served": self._lap_served,
               "penalties_outstanding": self.outstanding if self.known else None}
        self._lap_given, self._lap_served = 0, False
        return out


class SlowDownWatch:
    """iRacing's furled black flag (extra["slow_down"]): each warning once, as it comes, and when it
    has gone. A flag that drops for less than SLOW_CLEAR_S and comes back is the same warning."""

    def __init__(self):
        self.known = False                     # the source says at all
        self.n = 0                             # warnings this session
        self.on = False
        self.done: int | None = None           # the last warning that has gone
        self._since: float | None = None       # when the warning in progress came
        self._clear_at: float | None = None    # when the flag was last seen to drop

    def update(self, snap) -> None:
        v = (getattr(snap, "extra", None) or {}).get("slow_down")
        if not isinstance(v, bool):
            return
        self.known = True
        now = snap.elapsed_s
        if v:
            if not self.on:
                self.n += 1
                self.on, self._since = True, now
            self._clear_at = None
        elif self.on:
            if self._clear_at is None:
                self._clear_at = now
            elif now - self._clear_at >= SLOW_CLEAR_S:
                self.on, self.done, self._clear_at = False, self.n, None

    def state(self) -> dict | None:
        """{"on": a warning out now, "n": its number (the last one's when none is), "done": the last
        warning that has gone, "since_s"}; None when the game says nothing about it."""
        if not self.known:
            return None
        return {"on": self.on, "n": self.n, "done": self.done,
                "since_s": None if self._since is None else round(self._since, 1)}
