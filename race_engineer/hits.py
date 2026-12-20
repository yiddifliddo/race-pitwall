"""The player's own incidents: a spin, a crash or a lock-up that takes tread off the tyres (often
unevenly) or damages the car.

incidents.py watches the other cars; this watches the player's car, and only for what a hit does
to the race: the tread it took and the damage it did. Le Mans Ultimate measures the tread of every
tyre live (Snapshot.tyre_tread_pct, FL FR RL RR, 100 = new) and gives a damage level
(extra["damage"], 0 to 16). iRacing measures the tread only in the pit stall
(extra["tread_live"] False), so there a hit is seen only from the incident points the game gives
(extra["incident_points"]) and no tyre loss is claimed.

How a hit is seen. The last WINDOW_S seconds of (time, laps run, tread) are kept. A wheel's
excess is the tread it has lost since the oldest of those, less what ordinary wear would have
taken over the distance run (its wear rate, or DEFAULT_RATE a lap while there is none). Any
wheel's excess of HIT_PCT or more opens a hit, if most of it (QUICK_SHARE) came in the last
QUICK_S seconds: a lump comes at once, while a tyre that simply wears faster than its rate says
(wets on a drying track, a tyre with no rate yet) loses it evenly over the whole window and opens
nothing. A rise in the damage level opens one too; so, on iRacing, do incident points going up by
POINTS_HIT or more within POINTS_SPAN_S seconds (two separate 1x off-tracks are not a spin), or by
one point with the car stopped on track. A lock-up that flat-spots a tyre by a percent or so is
ordinary racing and opens nothing. Nothing opens in the pit lane, before the racing starts (or
under a full-course yellow), or when the tread went up (new tyres); a pit stop starts the window
again.

A hit stays open while it is still going and closes once it has settled: the tread lost (all
wheels together) grew by less than CHANGE_PCT, plus RATE_SLACK times what ordinary wear takes in
that time (the rates are estimates), over the last SETTLE_S seconds, and nothing else (damage,
points) changed in that time. A spin across a gravel trap is one hit, not three. Whatever it is
doing, a hit is closed MAX_OPEN_S seconds after it opened, or at the line once it has been open
SETTLE_S, with the figures as they stand then: a hit never stays open for good. The record is
returned once, on the update it closes. It says what kind of hit it was: "spin" if the car stopped
on track (below STOP_KPH) while the hit was open or in the STOP_BEFORE_S seconds before, else
"contact" if the damage rose (or, on iRacing, POINTS_CONTACT or more points came within
POINTS_SPAN_S), else "tyres".

A rise in the damage is only called contact when something was hit. Le Mans Ultimate records the
car's last impact (extra["impact_s"], the session time, and extra["impact_force"], its size). When
the source gives that reading, a rise in the damage with no impact recorded in the IMPACT_NEAR_S
seconds before it or while the hit is open, and with no tread lost (no wheel TREAD_LOST_PCT down),
is kind "damage", not "contact". The case: at Barcelona on 18 December 2026 the dent reading went
from 0 to 1 just after a pit stop with nothing touched and no tread lost, and the app said
"Contact." and held its warning up for the stint. An impact of any size counts. The game gives only
its LAST impact and the app reads it ten times a second, so a real hit followed within a tenth of a
second by a scrape along the wall leaves only the scrape to read: a floor on the size would call
that hit "no contact seen". The pit-stop log's contact in the pit lane is the same rule (any
new impact, pitlog.py). The record says "impact" (True or False; None when the source gives no
impact reading: then a rise is "contact", as before) and "minor": True for a "damage" hit of one
point on a car with no damage before it, which the driving screen shows for about a minute only.
On a car that already carries damage it is not minor: the record replaces the one of the hit that
did the damage, and the warning must stay up until the repair (a car with 3 points from real
contact whose reading went to 4 had "repair +44 s" dropped from the driving screen a minute later).
The repair is planned and shown with the plans all the same.

The latest record stays current while the car is on the same tyres and, if the hit did damage,
until it is repaired; then it is None again. Repaired: the damage level went down; or, for a hit
that closed with a repair to make (extra["pit_repair_s"] > 0), the repair time reads 0; or, on
iRacing, the car has been in the pit since the hit closed and the repair time is 0 or not given.
"""
from __future__ import annotations

from collections import deque

WHEELS = ("FL", "FR", "RL", "RR")
WINDOW_S = 15.0         # seconds of readings kept to compare against
HIT_PCT = 2.0           # a wheel losing this much more than its wear in that time is a hit
QUICK_S = 5.0           # ... if most of it came in the last this many seconds
QUICK_SHARE = 0.6       # ... this share of it
DEFAULT_RATE = 3.0      # wear per lap to allow for while a wheel has no rate of its own
SETTLE_S = 8.0          # a hit closes once nothing changed for this long
CHANGE_PCT = 0.3        # tread lost going up by more than this (all wheels together) is a change
RATE_SLACK = 1.5        # ... plus this many times the ordinary wear in that time (the rate is an estimate)
MAX_OPEN_S = 40.0       # a hit is closed this long after it opened, whatever it is doing
STOP_KPH = 25.0         # slower than this on track: the car stopped (as incidents.py)
STOP_BEFORE_S = 10.0    # a stop this long before the hit opened still makes it a spin
POINTS_HIT = 2          # iRacing: incident points going up by this many opens a hit
POINTS_SPAN_S = 3.0     # ... within this many seconds
STOP_POINT_S = 5.0      # a single point and a stop on track this close together: a spin
POINTS_CONTACT = 4      # ... and this many within that span, without a stop, is contact (iRacing's 4x)
NEW_SET_PCT = 5.0       # tread going up by more than this on any wheel is a new set (as tyres.py)
IMPACT_NEAR_S = 5.0     # the game's last impact this long before the damage rose is what did it
                        # (whatever its size: the module notes). A guess: NOT YET MEASURED in the game.
TREAD_LOST_PCT = 1.0    # a wheel that lost this much in the hit lost tread (as the pages and the call name it)
LINE_PCT = 0.5          # the lap before the line took this much of the lump: it is not a wear sample either


class HitTracker:
    def __init__(self) -> None:
        self.count = 0                          # hits this session
        self.incident: dict | None = None       # the latest record
        self.current = False                    # ... and whether it still describes the car
        self.lap_hit = False                    # a hit was open at some moment of the lap in progress
        self.opened_now = False                 # a hit opened on this update
        self.spans_line = False                 # ... and part of it came before the line just crossed
        self._open: dict | None = None          # working figures of the hit in progress
        self._samples: deque = deque()          # (time, distance, tread or None, damage, points)
        self._laps: int | None = None
        self._line_dist: float | None = None    # distance (laps) at the last line crossing
        self._slow_at: float | None = None      # last time the car was stopped on track
        self._damage: int | None = None         # the damage level last update
        self._last_tread: list[float] | None = None
        self._repair_at_close: float | None = None
        self._repair_last: float | None = None  # the last repair time the game gave
        self._pitted_since_close = False        # the car has been in the pit since the latest hit closed
        self._impact_given = False              # the source gives the game's last-impact reading
        self._impact_at: float | None = None    # when the game's last impact was (any size)
        self._now = 0.0

    # -- the one entry ------------------------------------------------------
    def update(self, snap, player, *, laps: int, lap_frac: float, in_pit: bool, racing: bool,
               rates: list[float | None], lap_s: float | None, now_s: float) -> dict | None:
        """Feed one update. Returns the hit's record on the update it closes, else None."""
        self._now = now_s
        self.opened_now = self.spans_line = False
        extra = snap.extra or {}
        tread = snap.tyre_tread_pct
        tread = list(tread) if tread is not None and len(tread) == 4 else None
        tread_live = extra.get("tread_live", True) is not False
        live = tread is not None and tread_live
        damage = extra.get("damage")
        damage = int(damage) if isinstance(damage, (int, float)) and not isinstance(damage, bool) else None
        points = extra.get("incident_points")
        points = int(points) if isinstance(points, (int, float)) and not isinstance(points, bool) else None
        repair = extra.get("pit_repair_s")
        repair = float(repair) if isinstance(repair, (int, float)) and not isinstance(repair, bool) else None
        self._note_impact(extra)
        dist = laps + lap_frac

        crossed = self._laps is not None and laps != self._laps
        if crossed:                             # over the line
            self._line_dist = float(laps)
        self._laps = laps

        # A new set: the tread went up. The window starts again and the latest hit is history.
        new_set = (tread is not None and self._last_tread is not None
                   and any(n > o + NEW_SET_PCT for n, o in zip(tread, self._last_tread)))
        if tread is not None:
            self._last_tread = tread
        if new_set:
            self._samples.clear()
            self.current = False
        if in_pit and self.incident is not None and not self.incident["open"]:
            self._pitted_since_close = True
        self._check_repaired(damage, repair, tread_live, extra.get("repair_set"))
        if repair is not None:
            self._repair_last = repair

        if in_pit:
            self._samples.clear()               # a stop starts the window again
        else:
            if speed_of(player) < STOP_KPH and racing:
                self._slow_at = now_s
            self._samples.append((now_s, dist, tread if live else None, damage, points))
            while len(self._samples) > 1 and now_s - self._samples[0][0] > WINDOW_S:
                self._samples.popleft()

        closed = None
        if self._open is not None:
            closed = self._follow(tread if live else None, damage, points, dist, rates, in_pit, now_s, crossed)
        elif not in_pit and racing and not new_set:
            self._maybe_open(snap, laps, dist, live, tread, damage, points, rates, now_s)
        if damage is not None:
            self._damage = damage
        if crossed:
            # The lap that begins here is a hit lap if a hit is still open as it begins (one closed
            # at the line, all of it before, leaves the new lap clean).
            self.lap_hit = self._open is not None
        if self._open is not None:
            self.lap_hit = True
        if closed is not None:
            self._repair_at_close = repair if repair is not None else self._repair_last
            self._pitted_since_close = False
        return closed

    def state(self) -> dict | None:
        """The latest record while it is current (the open one included), else None."""
        if self.incident is None or not self.current:
            return None
        out = dict(self.incident)
        out["ago_s"] = round(max(0.0, self._now - out["at_s"]), 1)
        out["current"] = True
        return out

    # -- opening ------------------------------------------------------------
    def _maybe_open(self, snap, laps, dist, live, tread, damage, points, rates, now_s) -> None:
        if not self._samples:
            return
        old = self._samples[0]
        excess = None
        hit_tread = False
        if live and old[2] is not None:
            excess = _excess(old[2], tread, rates, dist - old[1])
            # Most of it in the last few seconds: a lump, not a tyre wearing faster than its rate.
            ref = _latest_before(self._samples, now_s - QUICK_S, lambda s: s[2] is not None) or old
            recent = _excess(ref[2], tread, rates, dist - ref[1])
            hit_tread = any(e >= HIT_PCT and r >= QUICK_SHARE * e for e, r in zip(excess, recent))
        hit_damage = damage is not None and self._damage is not None and damage > self._damage
        old_points = next((s[4] for s in self._samples if s[4] is not None), None)
        span = _latest_before(self._samples, now_s - POINTS_SPAN_S, lambda s: s[4] is not None)
        span_points = span[4] if span is not None else old_points
        hit_points = points is not None and span_points is not None and points - span_points >= POINTS_HIT
        # A single point (an off-track) with the car stopped on track within a few seconds of it: a spin.
        stop_base = _latest_before(self._samples, now_s - STOP_POINT_S, lambda s: s[4] is not None)
        stop_points = stop_base[4] if stop_base is not None else old_points
        hit_stop = (points is not None and stop_points is not None and points - stop_points >= 1
                    and self._slow_at == now_s)
        if not (hit_tread or hit_damage or hit_points or hit_stop):
            return
        points_before = span_points if hit_points else old_points
        self.count += 1
        # The tread just before the hit: the oldest reading less ordinary wear up to the reading
        # before this one (the lump may have begun before the excess reached HIT_PCT; it is still
        # counted, as it is not ordinary wear).
        prev = self._samples[-2] if len(self._samples) >= 2 else old
        before = None
        if live and old[2] is not None:
            before = [o - w for o, w in zip(old[2], _wear(rates, prev[1] - old[1]))]
        lost_now = sum(_excess(before, tread, rates, dist - prev[1])) if before is not None else 0.0
        points_hist = deque((s[0], s[4]) for s in self._samples if s[4] is not None)
        self._open = {
            "before": before, "before_dist": prev[1], "damage_before": self._damage if hit_damage else (
                damage if damage is not None else None),
            "points_before": points_before, "last_change": now_s, "opened": now_s,
            "lost_hist": deque([(now_s, dist, lost_now)]), "points_hist": points_hist,
            "damage_max": damage, "points_max": points,
            "contact_points": hit_points and not hit_damage and points - span_points >= POINTS_CONTACT,
            "tread_lost": hit_tread,            # a wheel lost a lump (kept once seen)
        }
        self.incident = {
            "n": self.count, "open": True, "kind": "tyres", "lap": laps + 1, "at_s": round(now_s, 1),
            "ago_s": 0.0, "before_pct": None if before is None else [round(t, 1) for t in before],
            "after_pct": None, "lost_pct": None,
            "damage_before": self._open["damage_before"], "damage_after": damage,
            "points": None if points is None or points_before is None else points - points_before,
            "uneven_pct": _uneven(tread) if live else None,
            "stops_before": {}, "current": True,
            # The game recorded an impact with it (None: no such reading), and a rise of one point
            # with nothing hit and no tread lost (the module notes): both set by _set_kind.
            "impact": None, "minor": False,
        }
        self._set_kind(hit_damage)
        self.current = True
        self.opened_now = True
        # Part of the lump before the line just crossed: the lap before is no ordinary lap either.
        if (live and old[2] is not None and self._line_dist is not None and old[1] < self._line_dist <= dist):
            at_line = next((s for s in self._samples if s[1] >= self._line_dist and s[2] is not None), None)
            if at_line is not None:
                part = _excess(old[2], at_line[2], rates, at_line[1] - old[1])
                self.spans_line = max(part) >= LINE_PCT
        self._restart_window()                  # the open hit has its own "before": never counted twice

    # -- while open ---------------------------------------------------------
    def _follow(self, tread, damage, points, dist, rates, in_pit, now_s, crossed) -> dict | None:
        o, rec = self._open, self.incident
        settled_tread = True
        if not in_pit:
            if tread is not None and o["before"] is not None:
                each = _excess(o["before"], tread, rates, dist - o["before_dist"])
                lost = sum(each)
                if max(each) >= TREAD_LOST_PCT:
                    o["tread_lost"] = True
                hist = o["lost_hist"]
                hist.append((now_s, dist, lost))
                # Keep the last SETTLE_S of it and the reading just before.
                while len(hist) > 2 and hist[1][0] <= now_s - SETTLE_S:
                    hist.popleft()
            if damage is not None and (o["damage_max"] is None or damage > o["damage_max"]):
                if o["damage_max"] is not None or rec["damage_before"] is not None:
                    o["last_change"] = now_s
                o["damage_max"] = damage
                rec["damage_after"] = damage
            if points is not None:
                o["points_hist"].append((now_s, points))
                if o["points_max"] is None or points > o["points_max"]:
                    o["last_change"] = now_s
                    o["points_max"] = points
                    if o["points_before"] is not None:
                        rec["points"] = points - o["points_before"]
                    base = _latest_before(o["points_hist"], now_s - POINTS_SPAN_S, lambda s: True)
                    base = base[1] if base is not None else o["points_before"]
                    if base is not None and points - base >= POINTS_CONTACT:
                        o["contact_points"] = True
        if o["before"] is not None:
            # Settled when, over the last SETTLE_S, the tread lost grew by no more than ordinary wear
            # could be off by (RATE_SLACK x the wear in that time) plus CHANGE_PCT.
            hist = o["lost_hist"]
            ref = _latest_before(hist, now_s - SETTLE_S, lambda s: True)
            if ref is None:
                settled_tread = False
            else:
                last = hist[-1]
                allow = CHANGE_PCT + RATE_SLACK * sum(_wear(rates, last[1] - ref[1]))
                settled_tread = last[2] - ref[2] < allow
        rose = (rec["damage_after"] is not None and rec["damage_before"] is not None
                and rec["damage_after"] > rec["damage_before"])
        self._set_kind(rose)
        if tread is not None:
            rec["uneven_pct"] = _uneven(tread)
        open_s = now_s - o["opened"]
        forced = open_s >= MAX_OPEN_S or (crossed and open_s >= SETTLE_S)
        if not forced and (now_s - o["last_change"] < SETTLE_S or not settled_tread):
            return None
        # Closed: the figures as they stand now.
        if o["before"] is not None and tread is not None:
            lost = _excess(o["before"], tread, rates, dist - o["before_dist"])
            rec["after_pct"] = [round(t, 1) for t in tread]
            rec["lost_pct"] = [round(max(0.0, x), 1) for x in lost]
        rec["open"] = False
        self._open = None
        self._restart_window()                  # what this hit took is not the start of the next
        return rec

    def _restart_window(self) -> None:
        """Keep only the latest reading: the next hit is measured from here."""
        while len(self._samples) > 1:
            self._samples.popleft()

    def _note_impact(self, extra: dict) -> None:
        """The game's record of the car's last impact, when the source gives one (Le Mans Ultimate;
        the key is there with None until something has been hit): when it was. Its size is not
        looked at. Only the last impact is given, so the big first hit of a crash has been written
        over by a small scrape by the time it is read; leaving out the small ones would call a
        real hit "no contact seen"."""
        if "impact_s" not in extra:
            return
        self._impact_given = True
        at = extra.get("impact_s")
        if not isinstance(at, (int, float)) or isinstance(at, bool):
            return
        self._impact_at = float(at)

    def _set_kind(self, damage_rose: bool) -> None:
        rec, o = self.incident, self._open
        stopped = self._slow_at is not None and self._slow_at >= rec["at_s"] - STOP_BEFORE_S
        # Something was hit: the game's last impact came just before the hit opened, or since.
        impact = None
        if self._impact_given:
            impact = self._impact_at is not None and self._impact_at >= rec["at_s"] - IMPACT_NEAR_S
        rec["impact"] = impact
        tread_lost = bool(o is not None and o.get("tread_lost"))
        if stopped:
            rec["kind"] = "spin"
        elif damage_rose and impact is False and not tread_lost:
            # The damage level rose with nothing hit and no tread gone: not contact (the module notes).
            rec["kind"] = "damage"
        elif damage_rose or (o is not None and o.get("contact_points")):
            rec["kind"] = "contact"
        else:
            rec["kind"] = "tyres"
        rise = (rec.get("damage_after") or 0) - (rec.get("damage_before") or 0)
        # Minor: one point, nothing hit, on a car with no damage before it (the module notes).
        rec["minor"] = rec["kind"] == "damage" and rise <= 1 and not (rec.get("damage_before") or 0)

    def _check_repaired(self, damage, repair, tread_live, repair_set) -> None:
        """A hit that did damage stops being current once it is repaired."""
        rec = self.incident
        if rec is None or not self.current or rec["open"]:
            return
        after, before = rec.get("damage_after"), rec.get("damage_before") or 0
        if after is not None and after > before:
            if damage is not None and damage < after:
                self.current = False            # the damage level went down: repaired
            return
        if (self._repair_at_close or 0) <= 0:
            return
        if repair is not None and repair <= 0 and (repair_set is True or not tread_live):
            self.current = False                # the repair to make reads 0: done (on Le Mans Ultimate
                                                # only once the menu is read as set to repair: its
                                                # estimate reads 0 too when set not to)
        elif not tread_live and self._pitted_since_close and (repair is None or repair <= 0):
            self.current = False                # iRacing: in the pit since, and no repair left to make


def speed_of(player) -> float:
    v = getattr(player, "speed_kph", None)
    return float(v) if isinstance(v, (int, float)) else 999.0


def _latest_before(rows, cutoff: float, ok):
    """The latest of `rows` (oldest first, time first) at or before `cutoff` that `ok` accepts, else None."""
    found = None
    for row in rows:
        if row[0] > cutoff:
            break
        if ok(row):
            found = row
    return found


def _wear(rates, laps_run: float) -> list[float]:
    """Ordinary wear per wheel over `laps_run` laps: its rate, or DEFAULT_RATE without one."""
    run = max(0.0, laps_run)
    return [(rates[i] if rates and i < len(rates) and rates[i] else DEFAULT_RATE) * run for i in range(4)]


def _excess(before: list[float], now: list[float], rates, laps_run: float) -> list[float]:
    """Tread lost per wheel beyond ordinary wear over `laps_run` laps."""
    return [b - n - w for b, n, w in zip(before, now, _wear(rates, laps_run))]


def _uneven(tread: list[float] | None) -> float | None:
    return None if not tread else round(max(tread) - min(tread), 1)
