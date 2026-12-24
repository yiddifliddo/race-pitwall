"""The Race Day Brief's saved plans: as many named race plans as the driver likes, kept in the logs
folder (FILE_NAME), each with its own copy of the race and the race rules and where each rule came
from, so a plan still works when the calendar changes later.

The file is {"v": FILE_VERSION, "plans": [plan, ...]}. A plan is (clean):

    {"id": 12 hex digits, "name": "ELMS Super 60 Spa - Plan A", "saved": "YYYY-MM-DD HH:MM",
     "game": "lmu", "iracing", "sim" or None, "track", "car", "cls", "kind": "dry" or "wet" (the
     conditions practised),
     "race": {"from": "calendar" or "offline", "series": the race's name, "type": daily, weekly,
              special, championship or None, "tier": beginner, intermediate, advanced or None,
              "start": UTC "YYYY-MM-DDTHH:MM:SSZ" or None, "layout", "driver_swap", "info_url": the
              race's lmuschedule.com page (schedule.info_url) or None, "calendar_id"},
     "rules": raceday.rules() (the length, tyre sets, dry tyre, wets, multipliers, formation laps),
     "sources": {rule: where it came from: schedule.SOURCES},
     "tyre_name": the dry tyre's name, "tyres": the car's compounds,
     "plan": {"letter": "A", "B", "C" or None (changed past its letter it keeps it), "shape": one of
              raceplan.NAMES or None, "stop_laps": [box laps], "tyres": [[corners changed] for each
              stop], "start": {"energy_pct", "energy_laps", "fuel_ratio", "fuel_l", "fuel_laps"},
              "fig": the figures the plan was worked on, the multipliers in ({name: number}, and
              "corners": [FL, FR, RL, RR] or None, "fade_measured": the practice measured the fade
              (it counts in the tyre choice), "tyres2_s": the learnt box time for one or two tyres
              or None: raceday.plan_fig), "wet_fig": the car book's wet figures for the
              same car and track, the multipliers in ({name: number}), or None: its brief's "if
              wet" fills are then worked on them, not estimated}}

Written safely, by the start window (and, later, any program that saves a plan):
  - every write is to a temporary file of its own, then moved into place (os.replace), so a reader
    (the race engineer reading the file) never sees half a file;
  - every change reads the file again first under a lock held across programs (LOCK_NAME, made
    with create-only; a lock left by a program that died is taken after LOCK_STALE_S), so two
    programs saving at once both keep their plans;
  - a damaged file, one too big, or one from a newer version is never written over: saving is
    refused and says why. A damaged one can be put aside (put_aside, when the driver asks), never
    a newer one;
  - a plan in the file this version cannot read (from a newer version, or edited by hand) is kept
    in the file as it is when other plans are saved, and is not listed.

Standard library only. No clock but the "saved" stamp, no network.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

from . import raceday, raceplan, schedule

FILE_NAME = "race-plans.json"
FILE_VERSION = 1
LOCK_NAME = FILE_NAME + ".lock"
BAD_NAME = "race-plans.bad.json"
MAX_BYTES = 8 * 1024 * 1024        # a file bigger than this is not read, and never written over
MAX_PLANS = 1000                   # plans in one file (a plan is about 2 KB)
LOCK_WAIT_S = 3.0                  # wait this long for another program's write
LOCK_POLL_S = 0.02
LOCK_STALE_S = 30.0                # a lock this old was left by a program that stopped: it is taken
RETRIES = 10                       # a read or a move Windows refuses (another program holds the file)
RETRY_S = 0.03
KINDS = ("dry", "wet")
_ID = re.compile(r"^[0-9a-f]{12}$")
_CAL_ID = re.compile(r"^[A-Za-z0-9:-]{1,120}$")
_UTC = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
_STAMP = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d$")
_THREADS = threading.Lock()        # one writer at a time in this program (the file lock is per program)

STATUS_WORDS = {
    "ok": "",
    "none": "No saved plans yet.",
    "damaged": "The saved plans file is damaged, so it is left as it is and nothing can be saved to it. "
               "Put it aside to start a new one.",
    "newer": "The saved plans file is from a newer version of the app: it is left as it is. "
             "Update the app to use it.",
    "toobig": "The saved plans file is too big to read, so it is left as it is.",
    "unreadable": "The saved plans file could not be opened just now: try again.",
}
BUSY_WORDS = "The saved plans file is busy: try again."


class _Busy(Exception):
    pass


# -- one plan ----------------------------------------------------------------------------------------

def new_id() -> str:
    """A new plan's id: 12 hex digits, random."""
    return uuid.uuid4().hex[:12]


def _short(v, most: int = raceplan.NAME_MAX) -> str | None:
    got = raceplan.short_name(v)
    return got[:most].strip() or None if got else None


def _corners(v) -> list[str] | None:
    """A stop's tyres: the corners changed, FL FR RL RR order; True is all four, False or None none.
    None when it is not a change the driver's wording has (three tyres, a diagonal)."""
    if v is True:
        return list(raceday.WHEELS)
    if v is False or v is None:
        return []
    if not isinstance(v, (list, tuple)) or len(v) > 4 or any(not isinstance(c, str) for c in v):
        return None
    got = [c for c in raceday.WHEELS if c in v]
    if len(got) != len(set(v)) or frozenset(got) not in raceday._ALLOWED:
        return None
    return got


def _race_part(r) -> dict:
    r = r if isinstance(r, dict) else {}
    start = r.get("start") if isinstance(r.get("start"), str) and _UTC.match(r["start"]) else None
    url = r.get("info_url") if schedule.info_url_ok(r.get("info_url")) else None
    cal = r.get("calendar_id") if isinstance(r.get("calendar_id"), str) and _CAL_ID.match(r["calendar_id"]) else None
    return {"from": r.get("from") if r.get("from") in ("calendar", "offline") else "offline",
            "series": _short(r.get("series")), "type": r.get("type") if r.get("type") in schedule.TYPES else None,
            "tier": r.get("tier") if r.get("tier") in schedule.TIERS else None, "start": start,
            "layout": _short(r.get("layout"), 40), "driver_swap": r.get("driver_swap") is True,
            "info_url": url, "calendar_id": cal}


def _plan_part(p) -> dict | None:
    p = p if isinstance(p, dict) else {}
    laps = p.get("stop_laps")
    if not isinstance(laps, list) or len(laps) > raceplan.MAX_STOPS:
        return None
    if any(isinstance(x, bool) or not isinstance(x, int) or not 1 <= x <= raceplan.MAX_LAP for x in laps) \
            or any(b <= a for a, b in zip(laps, laps[1:])):
        return None
    given = p.get("tyres") if isinstance(p.get("tyres"), list) else []
    tyres = []
    for i in range(len(laps)):
        got = _corners(given[i]) if i < len(given) else []
        if got is None:
            return None
        tyres.append(got)
    fig = {k: v for k, v in raceplan.values(p.get("fig")).items() if v is not None}
    corners = (p.get("fig") or {}).get("corners") if isinstance(p.get("fig"), dict) else None
    lo, hi = raceplan.CORNER_RANGE
    if isinstance(corners, list) and len(corners) == 4 and all(
            raceplan._num(c) is not None and lo <= raceplan._num(c) <= hi for c in corners):
        fig["corners"] = [raceplan._num(c) for c in corners]
    else:
        fig["corners"] = None
    given = p.get("fig") if isinstance(p.get("fig"), dict) else {}
    fig["fade_measured"] = given.get("fade_measured") is True
    two = raceplan._num(given.get("tyres2_s"))
    fig["tyres2_s"] = two if two is not None and raceday.TWO_RANGE[0] <= two <= raceday.TWO_RANGE[1] else None
    start = raceplan._numbers(p.get("start"), raceplan._START)
    wet = {k: v for k, v in raceplan.values(p.get("wet_fig")).items() if v is not None}
    return {"letter": p.get("letter") if p.get("letter") in raceday.LETTERS else None,
            "shape": p.get("shape") if p.get("shape") in raceplan.NAMES else None,
            "stop_laps": list(laps), "tyres": tyres, "start": {k: start.get(k) for k in raceplan._START},
            "fig": fig, "wet_fig": wet or None}


def clean(plan) -> dict | None:
    """A saved plan as it is kept (see the module's notes): the known keys only, each checked. None
    when it is not one: no name, no race length, box laps that are not whole laps in order, or a
    stop's tyres not in the driver's wording. Never raises."""
    try:
        if not isinstance(plan, dict):
            return None
        name = _short(plan.get("name"))
        if not name:
            return None
        g = plan.get("rules") if isinstance(plan.get("rules"), dict) else {}
        if raceplan._num(g.get("laps")) is None and raceplan._num(g.get("minutes")) is None:
            return None
        rules = raceday.rules(g)
        if "laps" not in rules and "minutes" not in rules:
            return None
        part = _plan_part(plan.get("plan"))
        if part is None:
            return None
        src = plan.get("sources") if isinstance(plan.get("sources"), dict) else {}
        tyres = [t for t in (_short(x, 30) for x in (plan.get("tyres") or [])[:12]
                             if isinstance(plan.get("tyres"), list)) if t]
        pid = plan.get("id")
        saved = plan.get("saved")
        return {"id": pid if isinstance(pid, str) and _ID.match(pid) else None, "name": name,
                "saved": saved if isinstance(saved, str) and _STAMP.match(saved) else None,
                "game": plan.get("game") if plan.get("game") in raceplan.GAMES else None,
                "track": _short(plan.get("track")), "car": _short(plan.get("car")), "cls": _short(plan.get("cls")),
                "kind": plan.get("kind") if plan.get("kind") in KINDS else "dry",
                "race": _race_part(plan.get("race")), "rules": rules,
                "sources": {k: src.get(k) if src.get(k) in schedule.SOURCES else "typed" for k in schedule.RULES},
                "tyre_name": _short(plan.get("tyre_name"), 30), "tyres": tyres, "plan": part}
    except (TypeError, ValueError, AttributeError, KeyError, RecursionError):
        return None


def make(name, *, card, race=None, rules=None, sources=None, entry=None, fig=None, wet_fig=None) -> dict | None:
    """A saved plan from the Race Day Brief: `card` a plan of raceday.plan_race (or as check gave it
    back after a change), `race` the calendar race picked (a row of schedule.upcoming) or the
    offline race typed (schedule.offline_race), `rules` and `sources` the race rules as checked
    (schedule.race_rules' or the offline race's), `entry` the practice data's row or car book
    entry (game, track, car, class, kind, tyres), `fig` plan_race's figures, `wet_fig` the car
    book's wet figures for the same car and track the same way (None: none). Cleaned (clean), with
    no id yet (save gives it one); None when it is not a plan. Never raises."""
    race = race if isinstance(race, dict) else {}
    entry = entry if isinstance(entry, dict) else {}
    card = card if isinstance(card, dict) else {}
    if race.get("from") == "offline":
        part = {"from": "offline", "series": race.get("name"), "start": race.get("start")}
    elif race:
        part = {"from": "calendar", "series": race.get("name"), "type": race.get("type"), "tier": race.get("tier"),
                "start": (race.get("next") or [None])[0], "layout": race.get("layout"),
                "driver_swap": race.get("driver_swap"), "info_url": schedule.info_url(race),
                "calendar_id": race.get("id")}
    else:
        part = {"from": "offline"}
    names = raceday.tyre_names(entry, rules if isinstance(rules, dict) else None)
    plan = {"name": name, "game": entry.get("game", race.get("game")), "track": entry.get("track", race.get("track")),
            "car": entry.get("car", race.get("car")), "cls": entry.get("cls", race.get("cls")),
            "kind": entry.get("kind", race.get("kind")), "race": part,
            "rules": rules if isinstance(rules, dict) else race.get("rules"),
            "sources": sources if isinstance(sources, dict) else race.get("sources"),
            "tyre_name": names["dry"], "tyres": names["list"],
            "plan": {"letter": card.get("letter"), "shape": card.get("shape"), "stop_laps": card.get("stop_laps"),
                     "tyres": card.get("tyres"), "start": card.get("start"), "fig": fig, "wet_fig": wet_fig}}
    return clean(plan)


def default_name(series, track, letter=None) -> str:
    """The name a new plan is offered: "ELMS Super 60 Spa - Plan A" (the race's name, the track
    when the race's name does not have it, and the plan's letter)."""
    series, track = _short(series) or "", _short(track) or ""
    head = series if track and schedule._fold(track) in schedule._fold(series) else " ".join(x for x in (series, track) if x)
    tail = f" - Plan {letter}" if letter in raceday.LETTERS else ""
    return (_short(head[:raceplan.NAME_MAX - len(tail)] + tail) or "Race plan")


def summary(plan: dict) -> str:
    """A saved plan in a line, for a list: "1 stop: box lap 17. Start 100%, ratio 0.92" ("No stop.
    Start 60 L" for a car on litres)."""
    part = plan.get("plan") if isinstance(plan, dict) else None
    if not isinstance(part, dict):
        return ""
    laps = part.get("stop_laps") or []
    n = len(laps)
    head = "No stop" if not n else f"{n} stop{'s' if n != 1 else ''}: box lap{'s' if n != 1 else ''} " \
        + ", ".join(str(x) for x in laps)
    st = part.get("start") or {}
    if st.get("energy_pct") is not None:
        tail = f"Start {st['energy_pct']:.0f}%" + (f", ratio {st['fuel_ratio']:.2f}" if st.get("fuel_ratio") is not None else "")
    elif st.get("fuel_l") is not None:
        tail = f"Start {st['fuel_l']:.0f} L"
    else:
        tail = ""
    return f"{head}. {tail}" if tail else f"{head}."


# -- the file ----------------------------------------------------------------------------------------

_pause = time.sleep


def _again(do):
    """`do()`, tried again while Windows refuses it because another program holds the file."""
    for left in range(RETRIES, -1, -1):
        try:
            return do()
        except PermissionError:
            if not left:
                raise
            _pause(RETRY_S)


def _path(folder) -> Path | None:
    try:
        return Path(folder) / FILE_NAME
    except TypeError:
        return None


def _once(do):
    return do()


def _read_raw(path: Path | None, wait: bool = True) -> tuple[list | None, str]:
    """(the file's plans as they are in it, what the file was: one of STATUS_WORDS' keys). `wait`
    False: a read Windows refuses is "unreadable" at once, with no second try and no pause."""
    if path is None:
        return None, "none"
    tried = _again if wait else _once
    try:
        size = tried(path.stat).st_size
    except FileNotFoundError:
        return None, "none"
    except OSError:
        return None, "unreadable"
    if size > MAX_BYTES:
        return None, "toobig"
    try:
        raw = tried(path.read_bytes)
    except FileNotFoundError:
        return None, "none"
    except OSError:
        return None, "unreadable"
    if len(raw) > MAX_BYTES:
        return None, "toobig"
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return None, "damaged"
    v = data.get("v") if isinstance(data, dict) else None
    if isinstance(v, bool) or not isinstance(v, int) or v < 1:
        return None, "damaged"
    if v > FILE_VERSION:
        return None, "newer"
    if not isinstance(data.get("plans"), list):
        return None, "damaged"
    return data["plans"], "ok"


def read(folder, *, wait: bool = True) -> tuple[list[dict], str]:
    """(the saved plans this version can read, newest saved first; what the file was: "ok", "none",
    "damaged", "newer", "toobig" or "unreadable", with STATUS_WORDS for each). Takes no lock: every
    write moves a whole file into place, so a reader never sees half of one. Nothing is changed.
    Never raises. `wait` False (the server's update loop, which must never pause): a file another
    program holds is "unreadable" at once, not tried again for a moment first."""
    raw, was = _read_raw(_path(folder), wait)
    if was != "ok":
        return [], was
    got = [p for p in (clean(x) for x in raw) if p is not None and p["id"]]
    got.sort(key=lambda p: p["saved"] or "", reverse=True)
    return got, "ok"


def get(folder, plan_id) -> dict | None:
    """The saved plan with this id, or None."""
    return next((p for p in read(folder)[0] if p["id"] == plan_id), None)


class _FileLock:
    """The lock held across programs while the file is read and written again: LOCK_NAME, made
    create-only, removed after. A lock older than LOCK_STALE_S was left by a program that stopped
    and is taken. Raises _Busy when another program holds it longer than LOCK_WAIT_S."""

    def __init__(self, folder):
        self.path = Path(folder) / LOCK_NAME
        self.held = False

    def __enter__(self):
        _THREADS.acquire()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            end = time.monotonic() + LOCK_WAIT_S
            while True:
                try:
                    fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
                    try:
                        os.write(fd, str(os.getpid()).encode("ascii"))
                    finally:
                        os.close(fd)
                    self.held = True
                    return self
                except FileExistsError:
                    try:
                        if time.time() - self.path.stat().st_mtime > LOCK_STALE_S:
                            self.path.unlink()
                            continue
                    except FileNotFoundError:
                        continue
                    except OSError:
                        pass
                except PermissionError:          # (Windows: the lock is being removed this instant)
                    pass
                if time.monotonic() > end:
                    raise _Busy()
                _pause(LOCK_POLL_S)
        except BaseException:
            _THREADS.release()
            raise

    def __exit__(self, *exc):
        try:
            if self.held:
                try:
                    _again(self.path.unlink)
                except OSError:
                    pass
        finally:
            self.held = False
            _THREADS.release()
        return False


def _write(path: Path, plans: list) -> bool:
    """The file with these plans: a temporary file of its own, flushed to the disk, then moved into
    place. False when the disk refused or the file would be too big."""
    body = json.dumps({"v": FILE_VERSION, "plans": plans}, separators=(",", ":"), ensure_ascii=True)
    if len(body) > MAX_BYTES:
        return False
    tmp = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    try:
        with open(tmp, "w", encoding="ascii", newline="") as f:
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        _again(lambda: os.replace(tmp, path))
        return True
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        return False


def _change(folder, do) -> tuple[object, str]:
    """Read the file again under the lock, `do(raw plans)` -> (the plans to write or None to write
    nothing, the answer, words), write them. (answer, words); (None, words) when the file may not be
    written (STATUS_WORDS) or the lock could not be had."""
    path = _path(folder)
    if path is None:
        return None, "No logs folder."
    try:
        with _FileLock(path.parent):
            raw, was = _read_raw(path)
            if was not in ("ok", "none"):
                return None, STATUS_WORDS[was]
            plans, answer, words = do(list(raw or []))
            if plans is not None and not _write(path, plans):
                return None, "The saved plans could not be written to the disk."
            return answer, words
    except _Busy:
        return None, BUSY_WORDS
    except OSError:
        return None, "The saved plans could not be written to the disk."


def save(folder, plan, *, saved: str | None = None, overwrite: bool = False) -> tuple[dict | None, str]:
    """Keep `plan` (cleaned: see clean) in the saved plans, stamped `saved` ("YYYY-MM-DD HH:MM"; the
    local time now when not given). A plan with the id of a saved one replaces it (open a plan, change
    it, save it again); without one it is a new plan with a new id. A name another saved plan has is
    refused unless `overwrite`, when that plan is replaced by this one. (the plan as kept, words) or
    (None, why not). Never raises."""
    kept = clean(plan)
    if kept is None:
        return None, "This plan cannot be saved: it has no name, no race length, or a stop that does not work."
    kept["saved"] = saved if isinstance(saved, str) and _STAMP.match(saved) else time.strftime("%Y-%m-%d %H:%M")

    if not kept["id"]:
        kept["id"] = new_id()

    def do(raw: list):
        folded = kept["name"].casefold()
        clash = {i for i, x in enumerate(raw) if isinstance(x, dict) and x.get("id") != kept["id"]
                 and isinstance(x.get("name"), str) and (_short(x["name"]) or "").casefold() == folded}
        if clash and not overwrite:
            return None, None, f"There is a saved plan called {kept['name']} already: give this one another name."
        if any((clean(raw[i]) or {}).get("id") is None for i in clash):   # (one not listed: never dropped)
            return None, None, (f"There is a saved plan called {kept['name']} from a newer version of the app: "
                                "give this one another name.")
        out = [x for i, x in enumerate(raw) if i not in clash]
        at = next((i for i, x in enumerate(out) if isinstance(x, dict) and x.get("id") == kept["id"]), None)
        if at is None:
            if len(out) >= MAX_PLANS:
                return None, None, f"There are {MAX_PLANS} saved plans: delete some first."
            out.append(kept)
        else:
            out[at] = kept
        return out, kept, f"Saved: {kept['name']}."

    return _change(folder, do)


def delete(folder, plan_id) -> tuple[bool, str]:
    """Delete the saved plan with this id (the dialog asks the driver first). (True, words) when it
    is gone (or was not there), (False, why) when the file may not be written."""
    if not isinstance(plan_id, str) or not _ID.match(plan_id):
        return False, "No such saved plan."

    def do(raw: list):
        out = [x for x in raw if not (isinstance(x, dict) and x.get("id") == plan_id)]
        if len(out) == len(raw):
            return None, True, "That plan was not there."
        return out, True, "Deleted."
    got, words = _change(folder, do)
    return bool(got), words


def put_aside(folder) -> tuple[bool, str]:
    """A damaged saved plans file (or one too big to read), put aside when the driver asks: renamed
    to BAD_NAME (race-plans.bad-2.json and so on when there is one already: none is ever written
    over), so a new file can be begun. A newer version's file is never put aside. (True, words) or
    (False, why not)."""
    path = _path(folder)
    if path is None:
        return False, "No logs folder."
    try:
        with _FileLock(path.parent):
            _, was = _read_raw(path)
            if was == "none":
                return True, STATUS_WORDS["none"]
            if was not in ("damaged", "toobig"):
                return False, "Only a damaged saved plans file is put aside." if was != "newer" else STATUS_WORDS["newer"]
            for n in range(1, 1000):
                aside = path.with_name(BAD_NAME if n == 1 else BAD_NAME.replace(".json", f"-{n}.json"))
                if aside.exists():
                    continue
                try:
                    _again(lambda: os.rename(path, aside))    # (rename never replaces a file that is there)
                except FileExistsError:
                    continue
                return True, f"The damaged file was put aside as {aside.name}. New plans can be saved now."
            return False, "The damaged file could not be put aside."
    except _Busy:
        return False, BUSY_WORDS
    except OSError:
        return False, "The damaged file could not be put aside."


# -- which plans for a session -----------------------------------------------------------------------

def matching(plans, *, game=None, track=None, cls=None) -> list[dict]:
    """The saved plans for this game, track and class (Execute Race Plan's picker); every plan when
    none is given (no session yet). The track is the same name with accents and marks off; the
    class is the live game's name for it (schedule.class_key)."""
    out = []
    for p in plans if isinstance(plans, list) else []:
        if not isinstance(p, dict):
            continue
        if game is not None and p.get("game") not in (None, game):
            continue
        if track is not None and schedule._fold(p.get("track")) != schedule._fold(track):
            continue
        if cls is not None and schedule.class_key(p.get("cls")) != schedule.class_key(cls):
            continue
        out.append(p)
    return out
