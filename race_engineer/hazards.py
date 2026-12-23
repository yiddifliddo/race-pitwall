"""Stopped or slow car ahead: "Stopped car ahead, on the left." / "Slow car ahead, off track on the right."

Up to 0.7.5 a car that stopped on the track was only logged (incidents.py: the list on Main and the
summary for Claude): nothing was said, the log has no distance to the player, and a car crawling
round at 20 to 35 mph (30 to 60 km/h) with a puncture or damage was never in it. A car stopped just over a crest or
round a blind corner is the biggest danger a second-screen engineer can warn about, so Bernie now
says so once, as the player comes up to it. The rules and the code here are this app's own.

What is watched (CarsAhead, fed by the engineer every update): every other car on the road ahead of
the player within AHEAD_M (400 m: the road distance round the lap, over the line if need be, whatever
lap either is on). Never the player's own car, never a car in the pit lane or its garage (CarSnap.
in_pit, the garage flag in pit_detail), never a car out of the race.

- Stopped: under STOPPED_KPH (6 mph, 10 km/h) for HOLD_S.
- Slow: for HOLD_S, under SLOW_SHARE (55%) of the speed normally done at that point of the lap AND at
  least SLOW_BY_KPH (31 mph, 50 km/h) under it. "Normally done at that point" is never the player's
  speed now (every car braking for a hairpin while the player is still flat out 300 m back would be
  called): it is the speed the player's own car does there, learnt from its laps (SpotSpeeds: the
  lap in SPOT_BINS pieces, each the median of its last SPOT_LAPS passes on the track, in racing
  conditions; the lowest of the piece and the pieces either side, so the fast end of a piece running
  into a hairpin is not taken for the speed at its slow end), else the player's lap profile (lapprofile.py, once it is learnt from laps: the time
  each stretch takes at the player's best lap). Where neither knows the spot (the first lap of a
  session) no car is called slow: a stopped car still is. A car of a slower class is well inside
  55% of a faster one's speed (a GT3 does 85 to 90% of a Hypercar's).
  Never slow: a car that has asked for a stop or is on its way into the pit lane (Le Mans Ultimate's
  mPitState 1 or 2, iRacing's "approaching pits" surface), a car that came out of the pit lane less
  than OUT_OF_PITS_S ago (it is getting up to speed), and any car under a full-course yellow (iRacing's
  caution: the field is slowed; Le Mans Ultimate has no safety car and no working full-course yellow).
- Where it is across the road, for the words (CarSnap.side and .off_track): Le Mans Ultimate gives
  each car's mPathLateral (how far from the middle of the road, metres) and mTrackEdge (where the
  edge of the road is on that side): beyond the edge is off the track, the sign is the side (positive
  right, as rFactor has it), within MIDDLE_SHARE of the edge is the middle (track_place). iRacing
  gives no side, only whether the car is off the track (CarIdxTrackSurface OffTrack). NOT YET SEEN
  LIVE: the side in Le Mans Ultimate (the game calls its middle "very approximate").
- Due (said now): between NEAR_M (40 m: the driver sees it, too late to help) and AHEAD_M, with the
  player closing on it at 3 m/s or more and due to reach it within REACH_S (8 s) at that rate.

What is said (HazardWatch, in the pit calls: urgent, ahead of every info call, never later than
STALE_S after it was made):
    "Stopped car ahead, on the left."          "Stopped car ahead, in the middle."
    "Slow car ahead, off track on the right."  "Stopped car ahead, off track."   (iRacing: no side)
    "Stopped car ahead."                       (the side not known)
    "Stopped cars ahead, on the left."         several at once: one call (stopped if any is; the side
                                               when they share it), the ones due and any stopped or
                                               slow within GROUP_M (100 m) beyond the nearest
- Once for each car: the same car again only COOLDOWN_S (30 s) after, and a car that stays stopped off
  the track where it was said is not said again (it is parked: lap after lap it would be noise). A
  car stopped ON the track is said again as the player comes round to it, 30 s on at least.
- Slow then stopped: a car said slow that stops is said again at once, "Stopped car ahead, ...", once.
- Never with the player in the pit lane, the car not driven live (at the monitor, the AI driving),
  the player slower than MIN_PLAYER_KPH (a spin of its own), before the race is under way (the grid,
  the formation lap, the first seconds: no_racing), with most of the field slow at once (a grid, a
  stopped session: incidents.py's rule), in Lone Qualify (extra["lone_qualify"]: iRacing's session of
  that name, the car alone on the track; Le Mans Ultimate gives no such sign), and never once the flag
  is out or the car has finished (pitcalls.py makes no calls then).
- Cars just beyond AHEAD_M (up to GROUP_M more) are shown, never due, only said with a nearer one.

The app only reads the game for it, as for everything else. Standard library only. NOT YET SEEN
LIVE: the call.
"""
from __future__ import annotations

import math
import statistics
from collections import deque

STOPPED_KPH = 10.0       # a car slower than this is stopped
SLOW_SHARE = 0.55        # slower than this share of the speed normally done at that spot ...
SLOW_BY_KPH = 50.0       # ... and at least this much under it: slow
HOLD_S = 0.5             # stopped or slow for this long before it counts (one odd reading is nothing)
AHEAD_M = 400.0          # cars this far ahead on the road are watched
NEAR_M = 40.0            # closer than this, nothing is said: the driver sees it
REACH_S = 8.0            # said once the player would reach it within this, at the rate it is closing
MIN_CLOSING_MS = 3.0     # metres a second the player must be closing on it
MIN_PLAYER_KPH = 50.0    # the player slower than this: nothing said (its own spin, a crawl)
OUT_OF_PITS_S = 10.0     # a car out of the pit lane this recently is getting up to speed: never slow
MIDDLE_SHARE = 0.3       # within this share of the way to the edge: the middle of the road
COOLDOWN_S = 30.0        # the same car is not said again within this
GROUP_M = 100.0          # stopped or slow cars this far beyond the nearest one due are in its call
PARKED_M = 30.0          # a car stopped off the track still within this of where it was said: parked
STALE_S = 1.5            # the call is dropped if not started within this (it would be too late)
SPOT_BINS = 100          # the lap in this many pieces for the speed normally done at each spot
SPOT_LAPS = 5            # each piece the median of its last this many passes
FIELD_SLOW_KPH = 60.0    # most of the field under this at once: a grid or a stopped session
SHOWN = 4                # cars in state["car_ahead"]["cars"]


def _num(x) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else None


def track_place(lateral, edge) -> tuple[str | None, bool | None]:
    """Where a car is across the road from Le Mans Ultimate's mPathLateral (metres from the middle of
    the road, positive to the right) and mTrackEdge (the edge on the same side): ("left" / "right" /
    "middle", off the track). (None, None) when either is not a number or the edge is not given."""
    lat, e = _num(lateral), _num(edge)
    if lat is None or e is None or abs(e) < 1.0:
        return None, None
    off = abs(lat) > abs(e)
    if not off and abs(lat) < MIDDLE_SHARE * abs(e):
        return "middle", False
    return ("right" if lat > 0 else "left"), off


def where_words(side: str | None, off_track: bool | None) -> str:
    """", on the left", ", off track on the right", ", off track", ", in the middle", or ""."""
    if off_track:
        return f", off track on the {side}" if side in ("left", "right") else ", off track"
    if side in ("left", "right"):
        return f", on the {side}"
    if side == "middle":
        return ", in the middle"
    return ""


def words(cars: list[dict]) -> str:
    """The call for the cars due (nearest first): "Stopped car ahead, on the left.", "Slow cars ahead."."""
    stopped = any(c.get("kind") == "stopped" for c in cars)
    head = ("Stopped" if stopped else "Slow") + (" cars ahead" if len(cars) > 1 else " car ahead")
    places = {(c.get("side"), c.get("off_track")) for c in cars}
    where = where_words(*places.pop()) if len(places) == 1 else ""
    return head + where + "."


def phrases() -> tuple[str, ...]:
    """Every call this module can make, for the voice to make beforehand (voice.Speaker.precache): it
    must start at once, or it is too late."""
    places = [(None, None), ("left", False), ("right", False), ("middle", False), ("left", True),
              ("right", True), (None, True)]
    return tuple(words([{"kind": kind, "side": side, "off_track": off}] * n)
                 for kind in ("stopped", "slow") for n in (1, 2) for side, off in places)


class SpotSpeeds:
    """The speed the player's car normally does at each point of the lap: the lap in `bins` pieces,
    each the median of the mean speed of its last `keep` passes. note() every update with `ok` False
    for anything that is not a racing lap (the pit lane, the car not driven live, the formation lap, a
    full-course yellow): such a pass is not kept. One spin is out-voted once there are three passes."""

    def __init__(self, bins: int = SPOT_BINS, keep: int = SPOT_LAPS):
        self.bins = bins
        self._passes: list[deque] = [deque(maxlen=keep) for _ in range(bins)]
        self._cur: tuple | None = None           # (bin, laps, speed sum, samples) of the pass going on

    def note(self, frac, speed_kph, laps: int, ok: bool) -> None:
        f, v = _num(frac), _num(speed_kph)
        if not ok or f is None or v is None:
            self._cur = None                     # this pass is not a racing one: none of it kept
            return
        b = min(self.bins - 1, max(0, int(f * self.bins)))
        cur = self._cur
        if cur is not None and (cur[0], cur[1]) == (b, laps):
            self._cur = (b, laps, cur[2] + v, cur[3] + 1)
            return
        if cur is not None:
            self._passes[cur[0]].append(cur[2] / cur[3])
        self._cur = (b, laps, v, 1)

    def usual(self, frac) -> float | None:
        """km/h normally done at `frac` round the lap (None: not learnt there yet): the lowest of the
        piece it is in and the pieces either side that are learnt. A piece is a mean over its length, so
        one that runs from the end of a straight into a hairpin is well above the speed at its slow end;
        the piece after it is not (on a long lap a piece is over 100 m, the whole of a hard stop)."""
        f = _num(frac)
        if f is None:
            return None
        b = min(self.bins - 1, max(0, int(f * self.bins)))
        if not self._passes[b]:
            return None
        return min(statistics.median(seen) for seen in
                   (self._passes[(b + k) % self.bins] for k in (-1, 0, 1)) if seen)

    def known(self) -> bool:
        return any(self._passes)


def profile_speed(profile, frac: float, lap_s, length) -> float | None:
    """km/h done at `frac` by the lap profile (lapprofile.py), only once it is learnt from laps: the
    time the stretch round `frac` takes at a lap of `lap_s`, the lowest of that stretch and the ones
    either side (as SpotSpeeds.usual: a stretch from a straight into a hairpin is a mean well above
    its slow end). None without one."""
    lap_s, length = _num(lap_s), _num(length)
    if profile is None or getattr(profile, "source", None) != "laps" or not lap_s or not length \
            or lap_s <= 0 or length <= 0:
        return None
    half = 0.5 / max(1, int(getattr(profile, "bins", 64)))
    got = []
    for mid in (frac - 2 * half, frac, frac + 2 * half):
        a, b = (mid - half) % 1.0, (mid + half) % 1.0
        share = profile.time_fraction(b) - profile.time_fraction(a)
        if share <= 0:
            share += 1.0
        secs = share * lap_s
        if secs > 0:
            got.append(2 * half * length / secs * 3.6)
    return min(got) if got else None


class CarsAhead:
    """The stopped and slow cars on the road ahead (see the module notes). update() gives
    state["car_ahead"]."""

    def __init__(self) -> None:
        self.spots = SpotSpeeds()
        self._stopped_since: dict[int, float] = {}
        self._slow_since: dict[int, float] = {}
        self._pit_at: dict[int, float] = {}      # car id -> session time last seen in the pit lane
        self._last_t: float | None = None

    def update(self, snap, *, profile=None, lap_s=None, live: bool = True, fcy: bool = False) -> dict:
        now = snap.elapsed_s
        if self._last_t is not None and now < self._last_t - 1.0:
            self._stopped_since.clear()          # the session clock went back: a restart
            self._slow_since.clear()
            self._pit_at.clear()
        self._last_t = now
        extra = snap.extra or {}
        me = next((c for c in snap.cars if c.id == snap.player_id), None)
        length = _num(snap.track_length_m)
        racing = not (extra.get("no_racing") or fcy)
        if me is not None:
            self.spots.note(me.lap_frac, me.speed_kph, me.laps, ok=live and racing and not me.in_pit)
        for c in snap.cars:
            if c.in_pit or (c.pit_detail or {}).get("garage"):
                self._pit_at[c.id] = now
        quiet = self._quiet(snap, me, live, length)
        cars = []
        if me is not None and length and math.isfinite(me.lap_frac):
            for c in snap.cars:
                rec = self._judge(c, me, now, length, profile, lap_s, fcy)
                if rec is not None:
                    cars.append(rec)
        for d in (self._stopped_since, self._slow_since):
            for gone in set(d) - {c.id for c in snap.cars}:
                del d[gone]
        cars.sort(key=lambda r: r["dist_m"])
        if quiet is not None:
            for r in cars:
                r["due"] = False
        return {"watch": quiet is None, "quiet": quiet, "cars": cars[:SHOWN], "length_m": length,
                "usual_from": "laps" if self.spots.known() else
                ("profile" if getattr(profile, "source", None) == "laps" else None)}

    def _judge(self, c, me, now: float, length: float, profile, lap_s, fcy: bool) -> dict | None:
        """One car: its record if it is stopped or slow within AHEAD_M ahead, else None (and its
        stopped or slow time starts again)."""
        detail = c.pit_detail or {}
        speed = _num(c.speed_kph)
        if c.id == me.id or c.in_pit or detail.get("garage") or c.out or speed is None \
                or not math.isfinite(c.lap_frac):
            self._stopped_since.pop(c.id, None)
            self._slow_since.pop(c.id, None)
            return None
        dist = ((c.lap_frac - me.lap_frac) % 1.0) * length
        usual = self.spots.usual(c.lap_frac)
        if usual is None:
            usual = profile_speed(profile, c.lap_frac, lap_s, length)
        stopped = speed < STOPPED_KPH
        slow = usual is not None and speed < usual * SLOW_SHARE and usual - speed >= SLOW_BY_KPH
        if not stopped:
            self._stopped_since.pop(c.id, None)
        if not (stopped or slow):
            self._slow_since.pop(c.id, None)
            return None
        slow_at = self._slow_since.setdefault(c.id, now)
        stopped_at = self._stopped_since.setdefault(c.id, now) if stopped else None
        if dist > AHEAD_M + GROUP_M:             # (just beyond AHEAD_M: shown, and said with a nearer one)
            return None
        kind = None
        if stopped_at is not None and now - stopped_at >= HOLD_S:
            kind = "stopped"
        elif now - slow_at >= HOLD_S:
            # Slow (or stopped only a moment ago, after crawling): never a car on its way into the pits
            # or just out of them, nor under a full-course yellow.
            pitting = detail.get("pit_state") in (1, 2) or bool(detail.get("approaching_pits"))
            fresh = c.id in self._pit_at and 0.0 <= now - self._pit_at[c.id] < OUT_OF_PITS_S
            if not (pitting or fresh or fcy):
                kind = "slow"
        if kind is None:
            return None
        closing = (_num(me.speed_kph) or 0.0) / 3.6 - speed / 3.6
        reach = dist / closing if closing >= MIN_CLOSING_MS else None
        due = NEAR_M <= dist <= AHEAD_M and reach is not None and reach <= REACH_S
        return {"id": c.id, "number": c.number, "cls": c.cls, "kind": kind, "dist_m": round(dist),
                "lap_frac": round(c.lap_frac, 4), "speed_kph": round(speed, 1),
                "usual_kph": None if usual is None else round(usual, 1),
                "side": getattr(c, "side", None), "off_track": getattr(c, "off_track", None),
                "reach_s": None if reach is None else round(reach, 1), "due": due}

    @staticmethod
    def _quiet(snap, me, live: bool, length) -> str | None:
        """Why nothing is said now (None: the call may be made)."""
        extra = snap.extra or {}
        if me is None or not length:
            return "no car"
        if snap.finished or extra.get("player_finished"):
            return "finished"
        if me.in_pit:
            return "pit"
        if not live:
            return "not driven"
        if extra.get("lone_qualify") is True:
            return "lone qualify"
        if extra.get("no_racing"):
            return "start"
        speed = _num(me.speed_kph)
        if speed is None or speed < MIN_PLAYER_KPH:
            return "slow"
        on_track = [c for c in snap.cars if not c.in_pit]
        slow = sum(1 for c in on_track if (_num(c.speed_kph) or 0.0) < FIELD_SLOW_KPH)
        if slow >= 3 and slow * 2 > len(on_track):
            return "field slow"
        return None


class HazardWatch:
    """The calls, from one update to the next (see the module notes). update() gives (words, the cars
    said) due now, or None."""

    def __init__(self) -> None:
        self._said: dict[int, dict] = {}         # car id -> {"t", "kind", "lap_frac", "off_track"} last said
        self._last_t: float | None = None

    def update(self, now: float, ahead: dict | None) -> tuple[str, list[dict]] | None:
        """`now`: session time; `ahead`: state["car_ahead"] (CarsAhead.update)."""
        if self._last_t is not None and now < self._last_t - 1.0:
            self._said.clear()                   # a restart
        self._last_t = now
        if not ahead or not ahead.get("watch"):
            return None
        cars, length = ahead.get("cars") or [], ahead.get("length_m")
        due = [c for c in cars if c.get("due") and self._may(c, now, length)]
        if not due:
            return None
        # Others just beyond the nearest one, stopped or slow too, are in the same call.
        near = min(c["dist_m"] for c in due)
        due += [c for c in cars if c not in due and not c.get("due") and near < c["dist_m"] <= near + GROUP_M
                and self._may(c, now, length)]
        due.sort(key=lambda c: c["dist_m"])
        for c in due:
            self._said[c["id"]] = {"t": now, "kind": c["kind"], "lap_frac": c.get("lap_frac"),
                                   "off_track": c.get("off_track")}
        if len(self._said) > 64:                 # only the last few matter
            self._said = {k: v for k, v in self._said.items() if now - v["t"] < 600.0}
        return words(due), due

    def _may(self, c: dict, now: float, length) -> bool:
        last = self._said.get(c["id"])
        if last is None:
            return True
        if last["kind"] == "slow" and c["kind"] == "stopped":
            return True                          # slow, then stopped: said again at once
        if now - last["t"] < COOLDOWN_S:
            return False
        if c["kind"] == "stopped" and last["kind"] == "stopped" and c.get("off_track") and last.get("off_track"):
            a, b, m = _num(c.get("lap_frac")), _num(last.get("lap_frac")), _num(length)
            if a is not None and b is not None and m:
                apart = min((a - b) % 1.0, (b - a) % 1.0) * m
                if apart <= PARKED_M:
                    return False                 # parked off the track where it was said: not again
        return True
