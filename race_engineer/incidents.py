"""Spot cars that stop or crawl on track and remember where it happened.

The game does not report crash locations, so this infers them: a car that is
not in the pits and stays below `stop_kph` for `min_s` seconds is logged as an
incident at the place it first slowed.

Three things are never incidents:
- the player's own car: the driver knows, and their own spin is not a place to
  be warned about;
- a car in the pit lane or the garage;
- any car in iRacing's Lone Qualify (extra["lone_qualify"]): the other cars there are on their own
  track, never on the player's (CrewChief V4 makes no yellow or stopped-car call there);
- the field going slowly together (a grid, a formation lap, the pack bunched
  under a full-course yellow or behind iRacing's pace car, a stopped session). The source says so when it knows
  (extra["no_racing"]), and the detector also sees it for itself: when more
  than half the cars on track are below racing speed, nothing is logged.
"""
from __future__ import annotations

from .model import Snapshot


class IncidentDetector:
    def __init__(self, stop_kph: float = 25.0, resume_kph: float = 60.0,
                 min_s: float = 3.0, grace_s: float = 20.0, bin_width: float = 0.05):
        self.stop_kph = stop_kph
        self.resume_kph = resume_kph
        self.min_s = min_s
        self.grace_s = grace_s          # ignore the standing start
        self.bin_width = bin_width
        self.incidents: list[dict] = []
        self._slow: dict[int, dict] = {}     # car id -> where/when it first slowed
        self._open: dict[int, dict] = {}     # car id -> incident still in progress

    def update(self, snap: Snapshot) -> None:
        if snap.finished or snap.elapsed_s < self.grace_s or snap.extra.get("no_racing"):
            return
        if snap.extra.get("lone_qualify") is True:
            self._slow.clear()          # no car stopped on the player's track: there is none on it
            return
        if self._field_is_slow(snap):
            self._slow.clear()          # whoever is still stopped when racing resumes is timed from then
            return
        ends = snap.extra.get("sector_ends") or (1 / 3, 2 / 3)    # real boundaries if the source knows them
        for car in snap.cars:
            if car.id == snap.player_id:
                continue                # the driver's own trouble is not news to the driver
            if car.in_pit or car.speed_kph >= self.resume_kph:
                self._slow.pop(car.id, None)
                inc = self._open.pop(car.id, None)
                if inc:
                    inc["open"] = False
                continue
            if car.speed_kph >= self.stop_kph:
                continue
            first = self._slow.setdefault(car.id, {
                "t": snap.elapsed_s, "frac": car.lap_frac, "x": car.x, "y": car.y, "lap": car.laps + 1})
            duration = snap.elapsed_s - first["t"]
            inc = self._open.get(car.id)
            if inc:
                inc["duration_s"] = round(duration, 1)
            elif duration >= self.min_s:
                inc = {
                    "n": len(self.incidents) + 1, "t": round(first["t"], 1), "lap": first["lap"],
                    "car_id": car.id, "number": car.number, "driver": car.driver, "cls": car.cls,
                    "frac": round(first["frac"], 4), "x": round(first["x"], 1), "y": round(first["y"], 1),
                    "sector": 1 if first["frac"] < ends[0] else 2 if first["frac"] < ends[1] else 3,
                    "duration_s": round(duration, 1), "open": True,
                }
                self.incidents.append(inc)
                self._open[car.id] = inc

    def _field_is_slow(self, snap: Snapshot) -> bool:
        """Most of the cars on track below racing speed at once: a start, a formation lap or a
        stopped session, not a set of incidents. (Three or more, so two cars tangling in a
        small field still count.)"""
        on_track = [c for c in snap.cars if not c.in_pit]
        slow = sum(1 for c in on_track if c.speed_kph < self.resume_kph)
        return slow >= 3 and slow * 2 > len(on_track)

    def hot_spots(self, min_count: int = 2) -> list[dict]:
        """Stretches of track with repeated incidents, busiest first."""
        bins: dict[int, list[dict]] = {}
        for inc in self.incidents:
            bins.setdefault(int(inc["frac"] / self.bin_width), []).append(inc)
        out = []
        for items in bins.values():
            if len(items) >= min_count:
                out.append({
                    "count": len(items),
                    "frac": round(sum(i["frac"] for i in items) / len(items), 4),
                    "x": round(sum(i["x"] for i in items) / len(items), 1),
                    "y": round(sum(i["y"] for i in items) / len(items), 1),
                    "sector": items[0]["sector"],
                })
        return sorted(out, key=lambda h: -h["count"])
