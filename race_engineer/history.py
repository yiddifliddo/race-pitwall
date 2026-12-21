"""Read saved lap logs back: for the review page (per track, per session, lap by lap), and for the
plans (a lap time, fuel, energy and tyre wear from earlier sessions in similar conditions).

Each lap entry records the conditions it was driven in (rain, wetness, temperatures, the kind of
tyre). Logs written before that have none of them: they read as a dry lap (rain 0, wetness 0) on
the kind of tyre their compound name says, else on slicks ("assumed dry").
"""
from __future__ import annotations

import json
import re
import statistics
from pathlib import Path

from . import pitlog
from .weather import band, compound_category

_SAFE = re.compile(r"^[a-z0-9][a-z0-9\-]*$")
_SAFE_FILE = re.compile(r"^[0-9]{8}-[0-9]{6}\.jsonl$")

SEED_TEMP_C = 10.0          # dry laps match when the track is within this much of now
SEED_MAX_LAPS = 30
SEED_MAX_SESSIONS = 5
SEED_MIN_LAPS = 3           # a session counts only with this many matching clean laps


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
            if not isinstance(row, dict):
                continue
            if row.get("type") == "session":
                header = row
            else:
                laps.append(row)
    return header, laps


def _avg(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 3) if values else None


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def lap_band(lap: dict) -> str:
    """The wetness band a logged lap was driven in ("dry" for a log without conditions)."""
    return band(_num(lap.get("wetness")) or 0.0)


def lap_cat(lap: dict) -> str:
    """The kind of tyre a logged lap was driven on. A log without it: from the compound's name,
    else slicks (an old log from before rain was recorded is taken as a dry one)."""
    cat = lap.get("compound_cat")
    if cat in ("dry", "inter", "wet"):
        return cat
    cat = compound_category(lap.get("compound"))
    return "dry" if cat == "unknown" else cat


def _session_stats(laps: list[dict]) -> dict:
    clean = [l for l in laps if l.get("clean")]
    wear = [[l["tyre_wear"][i] for l in clean if l.get("tyre_wear") and l["tyre_wear"][i] is not None]
            for i in range(4)]
    times = [l["lap_time_s"] for l in clean if l.get("lap_time_s")]
    wet = sum(1 for l in laps if lap_band(l) != "dry")
    return {
        "laps": len(laps), "clean_laps": len(clean),
        "best_lap_s": min(times) if times else None,
        "avg_lap_s": _avg(times),
        "fuel_per_lap": _avg([l["fuel_used_l"] for l in clean if l.get("fuel_used_l")]),
        "energy_per_lap": _avg([l["energy_used"] for l in clean if l.get("energy_used")]),
        "wear_per_lap": [_avg(w) for w in wear],
        "tyre_sets": max((l.get("tyre_set") or 1 for l in laps), default=1),
        "pit_laps": sum(1 for l in laps if l.get("pitted")),
        # Dry, wet or mixed: laps in a wetness band other than dry are wet laps.
        "conditions": "dry" if not wet else "wet" if wet == len(laps) else "mixed",
        "wet_laps": wet,
    }


def session_word(header: dict) -> str | None:
    """The kind of session a saved log is from, for the Review page: the word its header carries
    ("Practice", "Qualifying", "Warm-up", "Race", "Test day": model.session_kind, logged since
    December 2026), else, for an older log that only says race or not, "Race" or "Not a race"."""
    word = header.get("session_kind")
    if isinstance(word, str) and word:
        return word[:20]
    race = header.get("race")
    return "Race" if race is True else "Not a race" if race is False else None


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
                             "cls": header.get("cls"), "game": header.get("game"),
                             "kind": session_word(header), **_session_stats(laps)})
            all_laps.extend(laps)
        if sessions:
            tracks.append({"slug": folder.name, "track": name, "sessions": sessions,
                           "totals": _session_stats(all_laps)})
    return tracks


def _sessions(log_dir: str | Path, slug: str, skip_file: str | None = None):
    """(file name, header, laps) for each session at this track, newest first."""
    folder = Path(log_dir) / slug
    if not _SAFE.match(slug) or not folder.is_dir():
        return
    for file in sorted(folder.glob("*.jsonl"), reverse=True):
        if not _SAFE_FILE.match(file.name) or file.name == skip_file:
            continue
        try:
            header, laps = _read(file)
        except OSError:
            continue
        yield file.name, header, laps


def _matches(lap: dict, cat: str | None, band_: str) -> bool:
    return lap_band(lap) == band_ and (cat is None or lap_cat(lap) == cat)


def reference_lap(log_dir: str | Path, slug: str, cls: str, skip_file: str | None = None,
                  min_clean_laps: int = 3, band: str = "dry", cat: str | None = None) -> float | None:
    """A lap time to expect at this track in this class, from the newest earlier session that
    has enough clean laps in these conditions (the wetness `band`, and the kind of tyre `cat`
    when given): the average of those laps. None if there is no such session. A wet lap never
    becomes the dry reference.

    The logs record the track and the class, not the exact car or the fuel load, so this is a
    starting figure only: the engineer drops it as soon as the driver has a clean lap in the
    session being run.
    """
    for _name, header, laps in _sessions(log_dir, slug, skip_file):
        times = [l["lap_time_s"] for l in laps if l.get("clean") and l.get("lap_time_s") and _matches(l, cat, band)]
        if header.get("cls") == cls and len(times) >= min_clean_laps:
            return sum(times) / len(times)
    return None


# The sessions that are practice ("Practice Track Data Required" asks for one): a practice session
# or a test day, and an older log that only says it was not a race (logged before the kind of session
# was kept).
PRACTICE_WORDS = ("Practice", "Test day", "Not a race")


def has_practice(log_dir: str | Path, slug: str, cls: str | None, game: str | None = None,
                 skip_file: str | None = None, min_laps: int = SEED_MIN_LAPS) -> bool:
    """Whether the lap logs hold a practice session (PRACTICE_WORDS) at this track in this class
    with `min_laps` clean laps or more: practice data the plans can start from. With `game`, a
    session logged in another game is left out (a log that does not say which game is kept). False
    without a class. Reads the logs; nothing is written."""
    if not cls:
        return False
    for _name, header, laps in _sessions(log_dir, slug, skip_file):
        if header.get("cls") != cls or (game and header.get("game") and header.get("game") != game):
            continue
        if session_word(header) not in PRACTICE_WORDS:
            continue
        if sum(1 for l in laps if l.get("clean")) >= min_laps:
            return True
    return False


def seed(log_dir: str | Path, slug: str, cls: str, cat: str, band: str, track_temp_c: float | None = None,
         skip_file: str | None = None, max_sessions: int = SEED_MAX_SESSIONS,
         min_laps: int = SEED_MIN_LAPS, game: str | None = None) -> dict | None:
    """Fuel, energy, tyre wear and a lap time from earlier sessions in similar conditions: the
    same track and class, the same kind of tyre, the same wetness band and, for dry-band laps, a
    track temperature within SEED_TEMP_C of now (a lap with no temperature, or no temperature now,
    passes that check). Clean laps only, the newest sessions first: at most `max_sessions`
    sessions that each have `min_laps` matching laps, and at most SEED_MAX_LAPS laps. Each figure
    is the median over the matching laps. None when no session qualifies. With `game`, a session
    logged in another game is left out (a log that does not say which game is kept)."""
    picked: list[dict] = []
    sessions, checked = 0, False
    for _name, header, laps in _sessions(log_dir, slug, skip_file):
        if header.get("cls") != cls or (game and header.get("game") and header.get("game") != game):
            continue
        match = []
        for l in laps:
            if not l.get("clean") or not _matches(l, cat, band):
                continue
            temp = _num(l.get("track_temp_c"))
            if band == "dry" and temp is not None and track_temp_c is not None:
                checked = True
                if abs(temp - track_temp_c) > SEED_TEMP_C:
                    continue
            match.append(l)
        if len(match) < min_laps:
            continue
        sessions += 1
        picked.extend(match[:SEED_MAX_LAPS - len(picked)])
        if sessions >= max_sessions or len(picked) >= SEED_MAX_LAPS:
            break
    if not picked:
        return None

    def med(values):
        values = [v for v in values if v is not None and v > 0]
        return round(statistics.median(values), 4) if values else None

    wear = [med([_num((l.get("tyre_wear") or [None] * 4)[i]) if len(l.get("tyre_wear") or []) > i else None
                 for l in picked]) for i in range(4)]
    return {"fuel_per_lap": med([_num(l.get("fuel_used_l")) for l in picked]),
            "energy_per_lap": med([_num(l.get("energy_used")) for l in picked]),
            "wear_per_lap": wear, "lap_s": med([_num(l.get("lap_time_s")) for l in picked]),
            "sessions": sessions, "laps": len(picked), "temp_checked": checked, "cat": cat, "band": band}


def conditions_laps(log_dir: str | Path, slug: str, cls: str, cat: str, band: str,
                    skip_file: str | None = None, max_sessions: int = SEED_MAX_SESSIONS) -> dict:
    """The clean laps of earlier sessions at this track and class on this kind of tyre in this
    wetness band, newest sessions first, each with its session's dry reference lap (the median of
    that session's clean dry laps on slicks, None with fewer than 3): {"laps": [{lap_time_s,
    sectors_s, wetness, file, session_dry_ref_s}], "dry_ref_s": the median of those sessions' dry
    references, or None}. For comparing lap times across conditions (the crossover)."""
    out, refs, sessions = [], [], 0
    for name, header, laps in _sessions(log_dir, slug, skip_file):
        if header.get("cls") != cls:
            continue
        match = [l for l in laps if l.get("clean") and l.get("lap_time_s") and _matches(l, cat, band)]
        if not match:
            continue
        dry = [l["lap_time_s"] for l in laps if l.get("clean") and l.get("lap_time_s") and _matches(l, "dry", "dry")]
        ref = round(statistics.median(dry), 3) if len(dry) >= 3 else None
        if ref is not None:
            refs.append(ref)
        out += [{"lap_time_s": l["lap_time_s"], "sectors_s": l.get("sectors_s"), "wetness": l.get("wetness"),
                 "file": name, "session_dry_ref_s": ref} for l in match]
        sessions += 1
        if sessions >= max_sessions:
            break
    return {"laps": out, "dry_ref_s": round(statistics.median(refs), 3) if refs else None}


RACE_LENGTH_SHARE = 0.25    # an earlier race this much longer or shorter is another kind of race
TANK_LAPS_SHARE = 0.15      # ... and so is one whose laps on a tank differ by this share (another fuel rate)


def _other_race(header: dict, laps: list[dict], race_s: float | None, tank_laps: float | None) -> bool:
    """An earlier race that is not this kind of race: its length (the session's length, as the
    header has it) or its laps on a full tank (the player's car's, as its lap rows have them)
    too far from now. A log without the figure is not ruled out by it."""
    then = _num(header.get("race_s"))
    if race_s and then and abs(then - race_s) > RACE_LENGTH_SHARE * race_s:
        return True
    tanks = [_num(l.get("tank_laps")) for l in laps if _num(l.get("tank_laps"))]
    if tank_laps and tanks and abs(statistics.median(tanks) - tank_laps) > TANK_LAPS_SHARE * tank_laps:
        return True
    return False


def class_stops(log_dir: str | Path, slug: str, cls: str, skip_file: str | None = None,
                game: str | None = None, max_sessions: int = SEED_MAX_SESSIONS,
                race_s: float | None = None, tank_laps: float | None = None) -> dict | None:
    """When the cars of a class stopped in earlier races at this track: {"first": the laps of their
    first stops (cars seen from the start), "lengths": their stint lengths, "stands": the seconds
    they stood still, "sessions": how many races}, from the "field_stops" each lap row of a race
    carries ({class: {"first": [laps], "lengths": [laps], "stands": [s]}}, the other cars' stops
    made on that lap, never the player's own nor one made under a full-course yellow: engineer.py).
    The newest `max_sessions` races with any; with `game`, a race logged in another game is left
    out, and so is one of another length (`race_s`, the session's length in seconds) or another
    fuel rate (`tank_laps`, the player's laps on a full tank: _other_race). None when none has any
    (logs from before this was recorded have none). For the rival-stop model (undercut.rival_stop)
    when the class's own stops this session do not say yet."""
    first, lengths, stands, sessions = [], [], [], 0
    for _name, header, laps in _sessions(log_dir, slug, skip_file):
        if header.get("race") is False or (game and header.get("game") and header.get("game") != game):
            continue
        if _other_race(header, laps, race_s, tank_laps):
            continue
        f, n, s = [], [], []
        for l in laps:
            got = (l.get("field_stops") or {}).get(cls) if isinstance(l.get("field_stops"), dict) else None
            if isinstance(got, dict):
                f += [int(x) for x in got.get("first") or [] if isinstance(x, int) and x > 0]
                n += [int(x) for x in got.get("lengths") or [] if isinstance(x, int) and x > 0]
                s += [float(x) for x in got.get("stands") or [] if _num(x) is not None and 0 < x < 600]
        if not f and not n:
            continue
        first += f
        lengths += n
        stands += s
        sessions += 1
        if sessions >= max_sessions:
            break
    if not sessions:
        return None
    return {"first": sorted(first), "lengths": sorted(lengths), "stands": sorted(stands), "sessions": sessions}


def session(log_dir: str | Path, slug: str, file: str) -> dict | None:
    if not _SAFE.match(slug) or not _SAFE_FILE.match(file):
        return None
    path = Path(log_dir) / slug / file
    if not path.is_file():
        return None
    header, laps = _read(path)
    return {"header": header, "laps": laps, "stats": _session_stats(laps), "stops": pitlog.session_stops(laps)}
