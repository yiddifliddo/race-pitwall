"""Read saved lap logs back for the review page: per track, per session, lap by lap."""
from __future__ import annotations

import json
import re
from pathlib import Path

_SAFE = re.compile(r"^[a-z0-9][a-z0-9\-]*$")
_SAFE_FILE = re.compile(r"^[0-9]{8}-[0-9]{6}\.jsonl$")


def _read(path: Path) -> tuple[dict, list[dict]]:
    header, laps = {}, []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue                      # a half-written last line while a race is running
            if row.get("type") == "session":
                header = row
            else:
                laps.append(row)
    return header, laps


def _avg(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 3) if values else None


def _session_stats(laps: list[dict]) -> dict:
    clean = [l for l in laps if l.get("clean")]
    wear = [[l["tyre_wear"][i] for l in clean if l.get("tyre_wear") and l["tyre_wear"][i] is not None]
            for i in range(4)]
    times = [l["lap_time_s"] for l in clean if l.get("lap_time_s")]
    return {
        "laps": len(laps), "clean_laps": len(clean),
        "best_lap_s": min(times) if times else None,
        "avg_lap_s": _avg(times),
        "fuel_per_lap": _avg([l["fuel_used_l"] for l in clean if l.get("fuel_used_l")]),
        "energy_per_lap": _avg([l["energy_used"] for l in clean if l.get("energy_used")]),
        "wear_per_lap": [_avg(w) for w in wear],
        "tyre_sets": max((l.get("tyre_set") or 1 for l in laps), default=1),
        "pit_laps": sum(1 for l in laps if l.get("pitted")),
    }


def overview(log_dir: str | Path) -> list[dict]:
    """Every track with its sessions (newest first) and averages across them."""
    root = Path(log_dir)
    tracks = []
    if not root.is_dir():
        return tracks
    for folder in sorted(p for p in root.iterdir() if p.is_dir() and _SAFE.match(p.name)):
        sessions, all_laps = [], []
        name = folder.name
        for file in sorted(folder.glob("*.jsonl"), reverse=True):
            if not _SAFE_FILE.match(file.name):
                continue
            header, laps = _read(file)
            if not laps:
                continue
            name = header.get("track", name)
            sessions.append({"file": file.name, "started": header.get("started", file.stem),
                             "cls": header.get("cls"), **_session_stats(laps)})
            all_laps.extend(laps)
        if sessions:
            tracks.append({"slug": folder.name, "track": name, "sessions": sessions,
                           "totals": _session_stats(all_laps)})
    return tracks


def reference_lap(log_dir: str | Path, slug: str, cls: str, skip_file: str | None = None,
                  min_clean_laps: int = 3) -> float | None:
    """A lap time to expect at this track in this class, from the newest earlier session that
    has enough clean laps: the average of those laps. None if there is no such session.

    The logs record the track and the class, not the exact car, the weather or the fuel
    load, so this is a starting figure only: the engineer drops it as soon as the driver
    has a clean lap in the session being run.
    """
    folder = Path(log_dir) / slug
    if not _SAFE.match(slug) or not folder.is_dir():
        return None
    for file in sorted(folder.glob("*.jsonl"), reverse=True):
        if not _SAFE_FILE.match(file.name) or file.name == skip_file:
            continue
        try:
            header, laps = _read(file)
        except OSError:
            continue
        times = [l["lap_time_s"] for l in laps if l.get("clean") and l.get("lap_time_s")]
        if header.get("cls") == cls and len(times) >= min_clean_laps:
            return sum(times) / len(times)
    return None


def session(log_dir: str | Path, slug: str, file: str) -> dict | None:
    if not _SAFE.match(slug) or not _SAFE_FILE.match(file):
        return None
    path = Path(log_dir) / slug / file
    if not path.is_file():
        return None
    header, laps = _read(path)
    return {"header": header, "laps": laps, "stats": _session_stats(laps)}
