"""The Race Day Brief's race: Le Mans Ultimate's online calendar, the Race info link, and the
offline / private race the driver types in.

The calendar is lmuportal.com's public schedule (URL): the daily, weekly and special races of this
week and the next two, each with its track, layout, classes, length and start times. It is fetched
only when the driver presses Refresh (refresh), never while a game is running (the updater's own
game gate), and the last copy is kept in the logs folder (CACHE_NAME) with the time it was fetched,
so the list works offline and says how old it is. Nothing personal is sent: the request is a plain
GET with the app's name and version as its User-Agent.

What the request may do: HTTPS to lmuportal.com only (HOSTS, port 443, checked on every redirect),
gzip or nothing (Accept-Encoding: gzip; any other encoding is refused), JSON only, at most
MAX_BYTES (before and after unpacking), TIMEOUT_S to answer, and If-None-Match with the kept copy's
ETag so an unchanged calendar is not sent again.

What the calendar gives: no tyre rules. lmuportal's schedule has no tyre, multiplier, warmer,
formation-lap or weather field. The race rules are prefilled from the driver's practice data and
the start window's Tyre sets setting (race_rules), each with where it came from, and the driver
checks them. When Le Mans Ultimate is running at the practised track in the car's class, the
game's own session settings (its web API's /rest/sessions, read by the Race Day Brief) fill the
multipliers, the formation laps, the length and whether tyres are limited, where they read plainly
("the game's session"); the driver can still change each. For a race's tyre details there is its
Race info link (info_url): the race's page on lmuschedule.com for its type and level, opened in the
driver's browser, where pressing the arrow on the race shows them (INFO_WORDS). That page is
opened, never fetched or read by the app.

Start times. A week whose times are out (the live week) gives each start (events[]): the next
starts are the ones after now, never the race's own race_starts_at as given (that is the week's
first). A week to come gives, for a daily race, the day's start times only: its starts are marked
"expected", worked out for each day of that week (a week runs from the calendar's weekly change-over
time, its metadata's switchover time of day) after the last start that is out.
A weekly or special race to come with no times says so. Times are kept in UTC and shown in the
driver's local time (when_text, local_text).

Which races: the ones at the practised track (same_track: accents taken off, letters and digits
only, the feed's own names for the track and a small table of other names by the feed's slug) with
the car's class (class_key: the live game's class names; "LMP2 (ELMS)" and "LMP2_ELMS" are LMP2). A
race whose classes are not listed yet is shown, marked so.

The offline / private race (offline_race): a name, a practised track and car (a track or car with no
60 or 90 minute practice session cannot be planned: Practice Track Data Required), the length in
minutes or laps, the tyre sets, the dry tyre and wets, the multipliers, the formation laps and an
optional start time. For offline races, private lobbies, leagues, iRacing, or any race not on the
calendar.

Standard library only. The fetch is the one thing here that touches the network; everything else
is pure, and the tests run it on a saved copy with a fake opener.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import ssl
import threading
import time
import unicodedata
import urllib.error
import urllib.request
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from . import __version__, pitbook, raceday, raceplan

URL = "https://lmuportal.com/api/public-schedule/schedule"
SITE = "lmuportal.com"
HOSTS = ("lmuportal.com", "www.lmuportal.com")
TIMEOUT_S = 10
MAX_BYTES = 5 * 1024 * 1024        # the calendar, sent or unpacked: more than this is refused
MAX_REDIRECTS = 3
ETAG_MAX = 200
CACHE_NAME = "schedule-cache.json"
CACHE_VERSION = 1
MAX_RACES = 400                    # races read from one calendar (it has about 40)
MAX_STARTS = 600                   # starts kept for one race (a week of a daily race is about 210)
SHOWN_STARTS = 50                  # next starts given for one race
OLD_S = 24 * 3600                  # a copy older than this says how many days old it is
WEEK = timedelta(days=7)

TYPES = {"daily": "Daily", "weekly": "Weekly", "special": "Special", "championship": "Championship"}
TIERS = {"beginner": "Beginner", "intermediate": "Intermediate", "advanced": "Advanced"}
# lmuschedule.com's pages, by race type: its menu has CHAMPIONSHIP RACES, DAILY RACES, WEEKLY RACES
# and SPECIAL EVENT, each with BEGINNER, INTERMEDIATE and ADVANCED; /daily-races/beginner is the one
# address seen, the others follow its pattern.
INFO_SITE = "https://www.lmuschedule.com"
INFO_PATHS = {"daily": "daily-races", "weekly": "weekly-races", "special": "special-event",
              "championship": "championship-races"}
INFO_WORDS = ("Race info opens this race's page on lmuschedule.com in your browser. "
              "Press \u25b6 on the race there for its tyre details.")

NO_COPY_WORDS = "No calendar yet: press Refresh (it needs the internet)."
GAME_WORDS = "Not fetched: a game is running. The calendar is only fetched with the game closed."
NO_RACES_WORDS = "No races at this track on the calendar. Use Offline / private race."
NO_TYRE_RULES_WORDS = "The calendar gives no tyre rules: check them with Race info, and on race day."
UNLISTED_WORDS = "Classes not listed yet: check the race's own info."
SWAP_WORDS = "Driver-swap race: this plan covers fuel and tyres only, not driver changes."
NO_STARTS_WORDS = "No starts left this week"
NOT_OUT_WORDS = "expected: times not out yet"

# Where a race rule came from (race_rules, and each saved plan's rules).
SOURCES = ("calendar", "practice", "setting", "typed", "default", "game")
SOURCE_WORDS = {"calendar": "calendar", "practice": "your practice data", "setting": "start window",
                "typed": "you", "default": "not in any feed: check it", "game": "the game's session"}
RULES = ("length", "tyre_sets", "dry_tyre", "wets", "wear_x", "fuel_x", "formation_laps")

# Other names a track goes by, by the calendar's slug: the game's names for it, without accents,
# letters and digits only (see _fold).
TRACK_ALIASES = {
    "algarve-international-circuit": ("portimao", "algarve"),
    "bahrain-international-circuit": ("bahrain", "sakhir"),
    "circuit-de-barcelona-catalunya": ("barcelona", "catalunya"),
    "circuit-de-la-sarthe": ("lemans", "sarthe"),
    "circuit-de-spa-francorchamps": ("spafrancorchamps",),
    "circuit-of-the-americas": ("cota", "americas"),
    "circuit-paul-ricard": ("paulricard", "castellet"),
    "daytona-international-speedway": ("daytona",),
    "fuji-speedway": ("fuji",),
    "imola-circuit": ("imola", "enzoedinoferrari"),
    "indianapolis-motor-speedway": ("indianapolis",),
    "interlagos-circuit": ("interlagos", "josecarlospace"),
    "long-beach-street-circuit": ("longbeach",),
    "lusail-international-circuit": ("lusail", "qatar"),
    "monza-circuit": ("monza",),
    "road-atlanta": ("roadatlanta",),
    "sebring-international-raceway": ("sebring",),
    "silverstone-circuit": ("silverstone",),
    "watkins-glen-international": ("watkinsglen",),
}
MATCH_MIN = 5                      # a name inside another counts from this many letters

_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_WEEK = re.compile(r"^\d{4}-\d\d-\d\d$")
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")
_ID = re.compile(r"^[A-Za-z0-9-]{1,64}$")
_LOCAL = re.compile(r"^\s*(\d{4})-(\d\d)-(\d\d)[ T](\d\d):(\d\d)\s*$")
_LOCK = threading.Lock()           # one cache writer at a time in this program
RETRIES = 5                        # a read or a move Windows refuses (another program holds the file)
RETRY_S = 0.05


class ScheduleError(Exception):
    """The calendar could not be fetched; str() is plain words for the driver."""


# -- small pieces ------------------------------------------------------------------------------------

def _text(v, most: int = 80) -> str | None:
    """Text from the feed as it is shown: no control characters, spaces closed up, at most `most`
    long. None for anything that is not text or is empty."""
    if not isinstance(v, str):
        return None
    kept = "".join(" " if unicodedata.category(ch)[0] == "C" else ch for ch in v)
    kept = " ".join(kept.split())[:most].strip()
    return kept or None


def _fold(v) -> str:
    """A name to compare: accents taken off, then letters and digits only, lower case (pitbook.key)."""
    if not isinstance(v, str):
        return ""
    plain = "".join(ch for ch in unicodedata.normalize("NFKD", v) if not unicodedata.combining(ch))
    return pitbook.key(plain)


def _when(v) -> datetime | None:
    """An ISO time from the feed ("2026-12-18T03:00:00+00:00", "...Z") as a UTC datetime, or None."""
    if not isinstance(v, str) or len(v) > 40:
        return None
    try:
        got = datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if got.tzinfo is None:
        return None
    return got.astimezone(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _now(now) -> datetime:
    if isinstance(now, datetime):
        return now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def class_key(name) -> str:
    """The key a class is matched by: the live game's name for it (pitbook.class_key), brackets and
    underscores read as spaces, so "LMP2 (ELMS)", "LMP2_ELMS" and "LMP2" are all "lmp2". "" for no
    class ("?" or nothing)."""
    if not isinstance(name, str):
        return ""
    plain = " ".join(re.sub(r"[()_]", " ", name).split())
    if plain in ("", "?"):
        return ""
    k = pitbook.class_key(plain, "lmu")
    return "lmp2" if k == "lmp2elms" else k


# -- the calendar ------------------------------------------------------------------------------------

def _race(r: dict, week: str, live: bool, switch: str = "00:00") -> dict | None:
    """One race from the feed, as it is kept: known keys only, each checked. None when it is not a
    race (no name or no track)."""
    name, track = _text(r.get("name")), _text(r.get("track_friendly")) or _text(r.get("track"))
    if not name or not track:
        return None
    kind = r.get("type") if r.get("type") in TYPES else "other"
    slug = r.get("track_slug") if isinstance(r.get("track_slug"), str) and _SLUG.match(r["track_slug"]) else None
    rid = r.get("id") if isinstance(r.get("id"), str) and _ID.match(r["id"]) else f"{_fold(name)}-{_fold(track)}"
    classes = [c for c in (_text(x, 30) for x in (r.get("car_classes") or [])[:12]
                           if isinstance(r.get("car_classes"), list)) if c and class_key(c)]
    cars = [c.replace("_", " ") for c in (_text(x, 60) for x in (r.get("car_restrictions") or [])[:20]
                                          if isinstance(r.get("car_restrictions"), list)) if c]
    minutes = None
    for k in ("race_duration_minutes", "duration_minutes"):
        x = raceplan._num(r.get(k))
        if x is not None and 1 <= x <= 6000:
            minutes = int(x) if x == int(x) else x
            break
    starts: set[datetime] = set()
    for e in (r.get("events") or [])[:MAX_STARTS] if isinstance(r.get("events"), list) else []:
        t = _when(e.get("race_starts_at")) if isinstance(e, dict) else None
        if t is not None:
            starts.add(t)
    if not starts and r.get("times_known") is True:   # times and dates without events: each pair
        days = [d for d in (r.get("dates") or [])[:31] if isinstance(d, str) and _WEEK.match(d)] \
            if isinstance(r.get("dates"), list) else []
        times = [t for t in (r.get("times_utc") or [])[:96] if isinstance(t, str) and _HHMM.match(t)] \
            if isinstance(r.get("times_utc"), list) else []
        for d in days:
            for t in times:
                got = _when(f"{d}T{t}:00+00:00")
                if got is not None:
                    starts.add(got)
    daily = sorted({t for t in (r.get("todays_start_times_utc") or [])[:200]
                    if isinstance(t, str) and _HHMM.match(t)}) \
        if isinstance(r.get("todays_start_times_utc"), list) else []
    setup = r.get("setup") if r.get("setup") in ("open", "fixed") else None
    tier = r.get("tier") if r.get("tier") in TIERS else None
    return {"id": f"{week}:{rid}", "week": week, "week_start": f"{week}T{switch}:00Z", "live": live, "type": kind, "tier": tier, "name": name,
            "track": track, "layout": _text(r.get("track_config"), 40), "slug": slug,
            "official": _text(r.get("track_name_official")), "classes": classes, "cars": cars,
            "minutes": minutes, "setup": setup, "driver_swap": r.get("is_driver_swap") is True,
            "team": r.get("team_event") is True, "starts": [_iso(t) for t in sorted(starts)[:MAX_STARTS]],
            "daily_times": daily, "times_known": r.get("times_known") is True and bool(starts)}


def parse(feed) -> dict | None:
    """lmuportal's schedule (the parsed JSON) as the app uses it: {"weeks": [{"week": "YYYY-MM-DD",
    "status": "live", "upcoming" ...}], "races": [race], "updated": the feed's own last update or
    None}, the weeks oldest first. A race is {"id", "week", "week_start": UTC (the week's day at the
    calendar's change-over time), "live", "type": one of TYPES or "other",
    "tier": one of TIERS or None, "name", "track", "layout", "slug", "official", "classes": [names as
    the calendar gives them], "cars": [car names a race is held to], "minutes", "setup": "open",
    "fixed" or None, "driver_swap", "team", "starts": [UTC times, "YYYY-MM-DDTHH:MM:SSZ"],
    "daily_times": ["HH:MM" UTC], "times_known"}. None when it is not a schedule. Never raises."""
    try:
        weeks = feed.get("weeks") if isinstance(feed, dict) else None
        if not isinstance(weeks, dict):
            return None
        meta = feed.get("metadata") if isinstance(feed.get("metadata"), dict) else {}
        switch = _when(meta.get("switchover_started_at")) or _when(meta.get("switchover_ended_at"))
        switch = f"{switch.hour:02d}:{switch.minute:02d}" if switch else "00:00"
        out_weeks, races = [], []
        for wk in sorted(k for k in weeks if isinstance(k, str) and _WEEK.match(k)):
            w = weeks[wk]
            if not isinstance(w, dict):
                continue
            status = w.get("status") if isinstance(w.get("status"), str) else None
            status = _text(status, 20)
            out_weeks.append({"week": wk, "status": status})
            for r in (w.get("all_races") or []) if isinstance(w.get("all_races"), list) else []:
                if len(races) >= MAX_RACES:
                    break
                got = _race(r, wk, status == "live", switch) if isinstance(r, dict) else None
                if got is not None:
                    races.append(got)
        upd = _when(meta.get("last_updated"))
        if not out_weeks:
            return None
        return {"weeks": out_weeks, "races": races, "updated": _iso(upd) if upd else None}
    except (TypeError, ValueError, AttributeError, KeyError, RecursionError):
        return None


def track_names(race: dict) -> set[str]:
    """Every name the calendar's race goes by, folded (_fold): its track, its official name, its
    slug, and TRACK_ALIASES for the slug."""
    names = {_fold(race.get(k)) for k in ("track", "official", "slug")}
    names.update(TRACK_ALIASES.get(race.get("slug") or "", ()))
    return {n for n in names if n}


def same_track(race: dict, track) -> bool:
    """Is the practised track (the game's name for it, as the car book keeps it) this race's track?
    The same name, or one inside the other (MATCH_MIN letters at least): "Circuit de
    Spa-Francorchamps" is the calendar's "Spa" (slug circuit-de-spa-francorchamps), "Portimao" is
    "Portimão" (accents off), "Sebring" is "Sebring International Raceway"."""
    k = _fold(track)
    if not k:
        return False
    for n in track_names(race):
        if n == k or (len(n) >= MATCH_MIN and n in k) or (len(k) >= MATCH_MIN and k in n):
            return True
    return False


def class_ok(race: dict, cls) -> bool | None:
    """Does the race have the car's class? True, False, or None when its classes are not listed."""
    keys = {class_key(c) for c in race.get("classes") or []} - {""}
    if not keys:
        return None
    return class_key(cls) in keys


def _week_start(race: dict) -> datetime | None:
    """When the race's week begins: its day at the calendar's weekly change-over time."""
    return _when(race.get("week_start")) or _when(f"{race.get('week')}T00:00:00+00:00")


def _expected(race: dict, after: datetime | None) -> list[datetime]:
    """A daily race's starts for each day of its week from its day's times, none before `after`."""
    begin = _week_start(race)
    if begin is None or not race.get("daily_times"):
        return []
    day0 = begin.replace(hour=0, minute=0, second=0, microsecond=0)
    got = []
    for day in range(8):
        for t in race["daily_times"]:
            at = day0 + timedelta(days=day, hours=int(t[:2]), minutes=int(t[3:]))
            if begin <= at < begin + WEEK and (after is None or at > after):
                got.append(at)
    return got


def upcoming(sched: dict | None, *, track=None, cls=None, now=None) -> list[dict]:
    """The races to pick from: at `track` (same_track) with `cls` (class_ok: a race with no classes
    listed is kept, marked "class_ok": None), every race when not given. Each is the race with
    "next": [the next starts, UTC, after now, at most SHOWN_STARTS], "expected": its starts are not
    out yet (worked out from a week to come's daily times, or none at all), "class_ok". A race
    whose week is over is left out; one in this week with no starts left is kept with "next": [].
    Sorted by the next start, those with none last. Never raises."""
    if not isinstance(sched, dict) or not isinstance(sched.get("races"), list):
        return []
    at = _now(now)
    known = [t for t in (_when(s) for r in sched["races"] for s in r.get("starts") or []) if t is not None]
    cutover_by_week: dict = {}
    rows = []
    for r in sched["races"]:
        try:
            if track is not None and not same_track(r, track):
                continue
            ok = class_ok(r, cls) if cls is not None else (None if not r.get("classes") else True)
            if ok is False:
                continue
            begin = _week_start(r)
            if begin is None or begin + WEEK + timedelta(days=1) < at:
                continue
            if r.get("starts"):
                starts, expected = [_when(s) for s in r["starts"]], False
            else:
                wk = r.get("week")
                if wk not in cutover_by_week:   # the last start out before this week ends
                    before = [t for t in known if t < begin + WEEK]
                    cutover_by_week[wk] = max(before) if before else None
                starts, expected = _expected(r, cutover_by_week[wk]), True
            nxt = [s for s in starts if s is not None and s > at][:SHOWN_STARTS]
            if not nxt and not expected and begin + WEEK < at:
                continue
            rows.append(dict(r, next=[_iso(s) for s in nxt], expected=expected, class_ok=ok))
        except (TypeError, ValueError, AttributeError, KeyError):
            continue
    rows.sort(key=lambda x: (not x["next"], x["next"][0] if x["next"] else "", x["name"], x["id"]))
    return rows


# -- the words ---------------------------------------------------------------------------------------

def local_text(when, tz=None) -> str:
    """A UTC time in the driver's local time (`tz`: this PC's when None): "Wed 23 Dec 18:50". The day
    and month names are English whatever the PC's language, as every other word in the app."""
    dt = when if isinstance(when, datetime) else _when(when)
    if dt is None:
        return ""
    loc = dt.astimezone(tz) if tz is not None else dt.astimezone()
    return f"{_DAYS[loc.weekday()]} {loc.day:02d} {_MONTHS[loc.month - 1]} {loc.hour:02d}:{loc.minute:02d}"


def _every(times: list[str]) -> str:
    """How often a daily race starts, from its day's times: "every 48 min", "every hour", "every 2 hours", or
    "24 starts a day" when the gaps differ."""
    mins = sorted(int(t[:2]) * 60 + int(t[3:]) for t in times)
    if len(mins) < 2:
        return "1 start a day"
    gaps = {b - a for a, b in zip(mins, mins[1:])}
    if len(gaps) == 1:
        gap = gaps.pop()
        if gap == 60:
            return "every hour"
        if gap % 60 == 0:
            return f"every {gap // 60} hours"
        return f"every {gap} min"
    return f"{len(mins)} starts a day"


def when_text(row: dict, tz=None) -> str:
    """When the race starts, in local time: "Wed 23 Dec 18:50 (+3 more today)"; a week to come:
    "expected: Tue 22 Dec 10:40, daily, every 1 hour"; with no times: NOT_OUT_WORDS; with no start
    left this week: NO_STARTS_WORDS."""
    nxt = [_when(s) for s in row.get("next") or []]
    nxt = [s for s in nxt if s is not None]
    if not nxt:
        return NOT_OUT_WORDS if row.get("expected") else NO_STARTS_WORDS
    first = local_text(nxt[0], tz)
    if row.get("expected"):
        return f"expected: {first}, daily, {_every(row.get('daily_times') or [])}"
    day = (nxt[0].astimezone(tz) if tz is not None else nxt[0].astimezone()).date()
    more = sum(1 for s in nxt[1:] if (s.astimezone(tz) if tz is not None else s.astimezone()).date() == day)
    return f"{first} (+{more} more today)" if more else first


def row_text(row: dict, tz=None) -> dict:
    """A calendar race as the list shows it: {"when": when_text, "name", "type": "DAILY" ...,
    "detail": "60 min · LMP2 (ELMS) - LMGT3 · Open setup", "notes": [lines], "info": the Race info
    label ("Race info: Daily · Beginner") or None}."""
    bits = []
    if row.get("minutes") is not None:
        bits.append(f"{row['minutes']:.0f} min")
    if row.get("classes"):
        bits.append(" - ".join(row["classes"]))
    if row.get("setup"):
        bits.append(f"{row['setup'].capitalize()} setup")
    if row.get("layout"):
        bits.append(f"layout: {row['layout']}")
    notes = []
    if row.get("class_ok") is None:
        notes.append(UNLISTED_WORDS)
    if row.get("cars"):
        notes.append("Cars: " + ", ".join(row["cars"]))
    if row.get("driver_swap"):
        notes.append(SWAP_WORDS)
    return {"when": when_text(row, tz), "name": row.get("name") or "",
            "type": TYPES.get(row.get("type"), "Other").upper(), "detail": " · ".join(bits), "notes": notes,
            "info": info_label(row)}


def info_url(race) -> str | None:
    """The race's Race info page on lmuschedule.com, by its type and level: daily, weekly, special
    or championship races at beginner, intermediate or advanced. None for a race of another type or
    with no level (an offline race has none)."""
    if not isinstance(race, dict):
        return None
    path, tier = INFO_PATHS.get(race.get("type")), race.get("tier")
    if path is None or tier not in TIERS:
        return None
    return f"{INFO_SITE}/{path}/{tier}"


def info_label(race) -> str | None:
    """"Race info: Daily · Beginner", or None with no Race info page."""
    if info_url(race) is None:
        return None
    return f"Race info: {TYPES[race['type']]} · {TIERS[race['tier']]}"


def info_url_ok(url) -> bool:
    """Is this one of the Race info addresses info_url makes (and nothing else)?"""
    return isinstance(url, str) and url in {f"{INFO_SITE}/{p}/{t}" for p in INFO_PATHS.values() for t in TIERS}


def open_info(race, opener=None) -> bool:
    """Open the race's Race info page in the driver's browser (`opener`: webbrowser.open when None).
    False when the race has none, or the browser could not be opened. The page is never read here."""
    url = info_url(race)
    if url is None or not info_url_ok(url):
        return False
    if opener is None:
        import webbrowser
        opener = webbrowser.open
    try:
        return bool(opener(url))
    except Exception:          # (a browser that cannot start says so its own way: never the app's problem)
        return False


# -- the race rules ----------------------------------------------------------------------------------

def race_rules(race=None, entry=None, tyre_sets=None, game=None) -> dict:
    """The race rules prefilled for a calendar race (decision 2: no tyre rules come from any feed),
    each with where it came from: {"rules": raceday.rules(), "sources": {rule: one of SOURCES},
    "notes": [lines]}. The length is the calendar's (minutes); the tyre sets the start window's Tyre
    sets setting (`tyre_sets`: 0 or None is no limit); the dry tyre and whether wets are allowed are
    from the practice data (`entry`, the car book entry: raceday.tyre_names, so an LMGT3 is Medium);
    the multipliers are the ones the practice was driven at when the car book says
    (raceplan.driven_at), else 1x, and one formation lap is a default, for the driver to check.

    `game`: the session rules the game has loaded for this race (lmu_source.parse_session_rules's,
    from the Race Day Brief when Le Mans Ultimate is running at this track in this class), or None.
    Each one it gives plainly (the multipliers, the formation laps, the race length) is taken from
    it ("game"), but a calendar race keeps the calendar's length: the calendar is that race's own, and
    a game whose session says another length is not in that race's session (said in a note,
    GAME_LENGTH_WORDS, to check the rest by). Its limited tyre rules off is no limit on tyre sets
    ("game"), and its tyre rules are said in a note (game_notes). None: exactly as without it."""
    race = race if isinstance(race, dict) else {}
    names = raceday.tyre_names(entry)
    sets = raceplan._num(tyre_sets)
    sets = int(sets) if sets is not None and sets == int(sets) and 1 <= sets <= raceday.TYRE_SETS_MAX else None
    given = {"minutes": race.get("minutes"), "tyre_sets": sets, "dry_tyre": names["dry"],
             "wets": names["wet"] is not None, "wear_x": 1.0, "fuel_x": 1.0,
             "formation_laps": raceday.FORMATION_DEFAULT}
    from_practice = isinstance(entry, dict) and bool(entry.get("tyres") or entry.get("tyre_name") or entry.get("cls"))
    sources = {"length": "calendar" if race.get("minutes") is not None else "default",
               "tyre_sets": "setting" if sets is not None else "default",
               "dry_tyre": "practice" if from_practice else "default",
               "wets": "practice" if from_practice else "default",
               "wear_x": "default", "fuel_x": "default", "formation_laps": "default"}
    # The multipliers the practice was driven at (its figures are kept at 1x): the race is likely at
    # the same, so a plan from them matches the practice as before multipliers were kept.
    for key, x in raceplan.driven_at(entry).items():
        if x is not None:
            given[key], sources[key] = x, "practice"
    g = game if isinstance(game, dict) else None
    if g is not None:
        for key in ("wear_x", "fuel_x", "formation_laps"):
            if g.get(key) is not None:
                given[key], sources[key] = g[key], "game"
    other = None                                 # the game's length, not taken: the calendar's stays
    if g is not None:
        length = {k: g[k] for k in ("laps", "minutes") if g.get(k) is not None}
        if length and sources["length"] == "calendar":
            if length != {"minutes": raceplan._num(race.get("minutes"))}:
                other = length
        elif length:
            given.pop("minutes", None)
            given.update(length)
            sources["length"] = "game"
        if g.get("limited_tyres") is False:      # the game's limited tyre rules off: no limit on sets
            given["tyre_sets"], sources["tyre_sets"] = None, "game"
    notes = [NO_TYRE_RULES_WORDS, raceday.MULT_WORDS] + game_notes(g, length=sources["length"] == "game")
    if other is not None:
        notes.append(GAME_LENGTH_WORDS.format(_length_words(other), _length_words({"minutes": race.get("minutes")})))
    if race.get("driver_swap"):
        notes.append(SWAP_WORDS)
    if names.get("note"):
        notes.append(names["note"])
    return {"rules": raceday.rules(given), "sources": sources, "notes": notes}


GAME_RULES_WORDS = "From the game's session settings (check them): {}."
GAME_TYRES_WORDS = "The game's tyre rules: {}."
GAME_UNREAD_WORDS = "The game's {} setting reads \"{}\": not used, set it yourself."
GAME_LENGTH_WORDS = ("The game's session is {}, the calendar's race {}: the calendar's kept. The game may "
                     "not be in this race's session: check the rules it gave.")
_GAME_NAMES = (("fuel_x", "fuel use"), ("wear_x", "tyre wear"), ("formation_laps", "formation"))


def _length_words(length: dict) -> str:
    """{"laps": 25} as "25 laps", {"minutes": 45} as "45 min"."""
    if length.get("laps") is not None:
        return f"{length['laps']} laps"
    return f"{raceplan._num(length.get('minutes')) or 0:g} min"


def game_notes(game, length: bool = True) -> list[str]:
    """The notes for the rules the game gave (race_rules' `game`): what was taken ("From the game's
    session settings (check them): fuel use 2x, tyre wear 3x, 1 formation lap, 45 min."; the length
    only when it was taken, `length`), its tyre
    rules ("The game's tyre rules: limited tyres on, tyre warmers off."), and each setting whose
    words did not read ("The game's tyre wear setting reads "Normal": not used, set it yourself.").
    [] for none."""
    if not isinstance(game, dict):
        return []
    said = game.get("said") if isinstance(game.get("said"), dict) else {}
    took = []
    if game.get("fuel_x") is not None:
        took.append(f"fuel use {game['fuel_x']:g}x")
    if game.get("wear_x") is not None:
        took.append(f"tyre wear {game['wear_x']:g}x")
    if game.get("formation_laps") is not None:
        n = game["formation_laps"]
        took.append(f"{n:g} formation lap" + ("" if n == 1 else "s"))
    if length and (game.get("laps") is not None or game.get("minutes") is not None):
        took.append(_length_words(game))
    out = [GAME_RULES_WORDS.format(", ".join(took))] if took else []
    tyres = [f"{words} {'on' if game[key] else 'off'}" for key, words in
             (("limited_tyres", "limited tyres"), ("tyre_warmers", "tyre warmers")) if game.get(key) is not None]
    if tyres:
        out.append(GAME_TYRES_WORDS.format(", ".join(tyres)))
    for key, words in _GAME_NAMES:
        text = said.get(key)
        if game.get(key) is None and isinstance(text, str) and text:
            out.append(GAME_UNREAD_WORDS.format(words, text))
    return out


# -- the offline / private race ----------------------------------------------------------------------

def offline_choices(rows) -> list[dict]:
    """The tracks an offline / private race can be at, from the practice data list
    (raceday.practice_rows): [{"game", "track", "can_plan", "words", "cars": [{"car", "cls",
    "kind", "can_plan", "status"}]}], the tracks in the order the list has them. A track with no 60
    or 90 minute session done for any car says Practice Track Data Required and the sessions to
    do."""
    tracks: dict = {}
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or not r.get("track") or not r.get("car"):
            continue
        t = tracks.setdefault((r.get("game"), r["track"]), {"game": r.get("game"), "track": r["track"], "cars": []})
        t["cars"].append({"car": r["car"], "cls": r.get("cls"), "kind": r.get("kind"),
                          "can_plan": bool(r.get("can_plan")), "status": r.get("status") or ""})
    out = []
    for t in tracks.values():
        t["can_plan"] = any(c["can_plan"] for c in t["cars"])
        t["words"] = "" if t["can_plan"] else need_words(t["track"], t["cars"][0]["car"])
        out.append(t)
    return out


def need_words(track, car=None) -> str:
    """Practice Track Data Required, and the sessions to do: "Practice Track Data Required: do the 60
    and 90-minute practice sessions at Spa in the McLaren 720S GT3 first."."""
    where = f" at {track}" + (f" in the {car}" if car else "")
    return f"{raceday.NO_DATA_WORDS}: do the 60 and 90-minute practice sessions{where} first."


def _box(v):
    """A typed box: its text stripped, None for blank."""
    if v is None:
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v
    s = str(v).strip()
    return s or None


def local_start(text, tz=None) -> str | None:
    """A typed start time ("2026-12-26 14:00", the driver's local time) as UTC
    ("YYYY-MM-DDTHH:MM:SSZ"), or None when it is not one."""
    m = _LOCAL.match(text) if isinstance(text, str) else None
    if not m:
        return None
    try:
        y, mo, d, hh, mm = (int(x) for x in m.groups())
        naive = datetime(y, mo, d, hh, mm)
        loc = naive.replace(tzinfo=tz) if tz is not None else naive.astimezone()
    except (ValueError, OverflowError, OSError):
        return None
    return _iso(loc)


def offline_race(fields, rows, tz=None) -> tuple[dict | None, list[str]]:
    """The offline / private race the driver typed, checked: (the race, []) or (None, [one line for
    each box that is wrong]). `fields`: {"name", "game", "track", "car", "kind" (when the car has
    rows for dry and wet), "minutes" or "laps" (one of them), "tyre_sets" (blank: no limit),
    "dry_tyre", "wets", "wear_x", "fuel_x", "formation_laps", "start" (optional, "YYYY-MM-DD HH:MM"
    local time)}; `rows`: raceday.practice_rows.

    The race is {"from": "offline", "name", "game", "track", "car", "cls", "kind", "start": UTC or
    None, "rules": raceday.rules(), "sources": every rule "typed", "notes"}. Only a practised track
    and car can be planned. The dry tyre must be one the car has (raceday.tyre_names): a GT3 is only
    ever Medium. Never raises."""
    f = fields if isinstance(fields, dict) else {}
    errors: list[str] = []
    name = raceplan.short_name(_box(f.get("name")) or "")
    if not name:
        errors.append("Give the race a name.")
    track, car = _box(f.get("track")), _box(f.get("car"))
    choices = [t for t in offline_choices(rows) if t["track"] == track
               and (f.get("game") is None or t["game"] == f.get("game"))]
    row = None
    if not choices:
        errors.append("Pick a track you have practised.")
    else:
        t = choices[0]
        cars = [c for c in t["cars"] if c["car"] == car and (f.get("kind") is None or c["kind"] == f.get("kind"))]
        if not t["can_plan"]:
            errors.append(t["words"])
        elif not cars:
            errors.append(f"Pick a car you have practised at {track}.")
        elif not any(c["can_plan"] for c in cars):
            errors.append(need_words(track, car))
        else:
            c = next(c for c in cars if c["can_plan"])
            row = next((r for r in rows if isinstance(r, dict) and r.get("track") == track and r.get("car") == car
                        and r.get("kind") == c["kind"] and r.get("game") == t["game"]), None)
    minutes, laps = _box(f.get("minutes")), _box(f.get("laps"))
    given: dict = {}
    if (minutes is None) == (laps is None):
        errors.append("Give the race length in minutes or in laps (one of them).")
    elif minutes is not None:
        x = raceplan._num(_number(minutes))
        lo, hi = raceplan._RACE["minutes"]
        if x is None or not lo <= x <= hi:
            errors.append(f"Minutes: a number from {lo:.0f} to {hi:.0f}.")
        else:
            given["minutes"] = x
    else:
        x = raceplan._num(_number(laps))
        lo, hi = raceplan._RACE["laps"]
        if x is None or x != int(x) or not lo <= x <= hi:
            errors.append(f"Laps: a whole number from {lo:.0f} to {hi:.0f}.")
        else:
            given["laps"] = int(x)
    sets = _box(f.get("tyre_sets"))
    if sets is not None:
        x = raceplan._num(_number(sets))
        if x is None or x != int(x) or not 1 <= x <= raceday.TYRE_SETS_MAX:
            errors.append(f"Tyre sets: a whole number from 1 to {raceday.TYRE_SETS_MAX}, or blank for no limit.")
        else:
            given["tyre_sets"] = int(x)
    for key, words in (("wear_x", "Wear x"), ("fuel_x", "Fuel x")):
        v = _box(f.get(key))
        if v is None:
            continue
        x = raceplan._num(_number(v))
        lo, hi = raceday.MULT_RANGE
        if x is None or not lo <= x <= hi:
            errors.append(f"{words}: a number from {lo:g} to {hi:g} (the race's own: 1 is normal).")
        else:
            given[key] = x
    form = _box(f.get("formation_laps"))
    if form is not None:
        x = raceplan._num(_number(form))
        if x is None or x != int(x) or not 0 <= x <= 5:
            errors.append("Formation laps: a whole number from 0 to 5.")
        else:
            given["formation_laps"] = int(x)
    start = None
    if _box(f.get("start")) is not None:
        start = local_start(str(_box(f.get("start"))), tz)
        if start is None:
            errors.append("Start time: like 2026-12-26 14:00, or blank.")
    entry = {"cls": row.get("cls"), "tyres": row.get("tyres") or [], "tyre_name": row.get("tyre_name")} if row else None
    typed = _box(f.get("dry_tyre"))
    given["wets"] = f.get("wets") is not False
    if row is not None:
        names = raceday.tyre_names(entry, {"dry_tyre": typed, "wets": given["wets"]})
        if typed and names["note"]:
            have = [n for n in names["list"] if raceday._category(n) == "dry"] or [names["dry"] or "its own"]
            if raceday._gt3(row.get("cls")):
                have = ["Medium"]
            errors.append(f"The {car} has no {typed} tyre: pick {' or '.join(have)}.")
        given["dry_tyre"] = names["dry"]
        if given["wets"] and names["wet"] is None:
            given["wets"] = False
    if errors:
        return None, errors
    rules = raceday.rules(given)
    notes = [raceday.MULT_WORDS]
    return {"from": "offline", "name": name, "game": row.get("game"), "track": track, "car": car,
            "cls": row.get("cls"), "kind": row.get("kind"), "start": start, "rules": rules,
            "sources": {k: "typed" for k in RULES}, "notes": notes}, []


def _number(v):
    """A typed number: "1,5" is 1.5 as well (a decimal comma), "" and words are not numbers."""
    if isinstance(v, str):
        v = v.strip().replace(",", ".")
        try:
            return float(v)
        except ValueError:
            return None
    return v


# -- the fetch ---------------------------------------------------------------------------------------

def url_allowed(url) -> bool:
    """May the calendar be fetched from (or sent on to) this address? HTTPS to HOSTS on the standard
    port only, with no name or password in it."""
    if not isinstance(url, str) or len(url) > 2000 or any(ch.isspace() for ch in url):
        return False
    try:
        p = urlsplit(url)
        host = (p.hostname or "").lower()
        port = p.port
    except ValueError:
        return False
    return p.scheme == "https" and host in HOSTS and port in (None, 443) and p.username is None \
        and p.password is None


class _Redirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to an allowed address (url_allowed), checked on every hop."""
    max_redirections = MAX_REDIRECTS

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not url_allowed(newurl):
            try:
                fp.close()
            except Exception:
                pass
            raise ScheduleError("the calendar was sent to another site, so it was not fetched")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def make_opener() -> urllib.request.OpenerDirector:
    """HTTPS only (no http:, file:, ftp: or data:), Windows' certificate store, allowed redirects."""
    op = urllib.request.OpenerDirector()
    for handler in (urllib.request.ProxyHandler(), urllib.request.UnknownHandler(),
                    urllib.request.HTTPDefaultErrorHandler(), _Redirects(), urllib.request.HTTPErrorProcessor(),
                    urllib.request.HTTPSHandler(context=ssl.create_default_context())):
        op.add_handler(handler)
    return op


def _gunzip(raw: bytes) -> bytes:
    d = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        out = d.decompress(raw, MAX_BYTES + 1)
    except zlib.error:
        raise ScheduleError("the calendar came back damaged") from None
    if len(out) > MAX_BYTES or d.unconsumed_tail:
        raise ScheduleError("the calendar is too big")
    if not d.eof:                                  # (cut off part way: never read as a whole calendar)
        raise ScheduleError("the calendar came back damaged")
    return out


def fetch(opener=None, etag: str | None = None) -> tuple[bytes | None, str | None]:
    """The calendar's bytes and its ETag, or (None, etag) when it has not changed since the copy
    with that ETag (304). Raises ScheduleError with plain words when it could not be fetched."""
    op = opener if opener is not None else make_opener()
    headers = {"Accept": "application/json", "Accept-Encoding": "gzip",
               "User-Agent": f"RaceEngineer/{__version__}"}
    if isinstance(etag, str) and etag and len(etag) <= ETAG_MAX and etag.isprintable():
        headers["If-None-Match"] = etag
    if not url_allowed(URL):
        raise ScheduleError("that address is not allowed")
    req = urllib.request.Request(URL, headers=headers, method="GET")
    try:
        resp = op.open(req, timeout=TIMEOUT_S)
    except ScheduleError:
        raise
    except urllib.error.HTTPError as exc:
        code = exc.code
        try:
            exc.close()
        except Exception:
            pass
        if code == 304:
            return None, etag
        raise ScheduleError(f"{SITE} answered {code}") from None
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException):
        raise ScheduleError(f"no answer from {SITE}") from None
    try:
        if not url_allowed(resp.geturl()):
            raise ScheduleError("the calendar was sent to another site, so it was not fetched")
        if getattr(resp, "status", 200) == 304:
            return None, etag
        head = resp.headers
        ctype = (head.get("Content-Type") or "").lower()
        if "json" not in ctype:
            raise ScheduleError("the answer was not a calendar")
        enc = (head.get("Content-Encoding") or "identity").strip().lower()
        if enc not in ("identity", "gzip", ""):
            raise ScheduleError("the calendar came packed in a way this app does not read")
        size = raceplan._num(_number(head.get("Content-Length") or ""))
        if size is not None and size > MAX_BYTES:
            raise ScheduleError("the calendar is too big")
        try:
            raw = resp.read(MAX_BYTES + 1)
        except (OSError, ValueError, http.client.HTTPException):
            raise ScheduleError(f"the answer from {SITE} was cut off") from None
        if len(raw) > MAX_BYTES:
            raise ScheduleError("the calendar is too big")
        if enc == "gzip":
            raw = _gunzip(raw)
        tag = head.get("ETag")
        tag = tag if isinstance(tag, str) and len(tag) <= ETAG_MAX and tag.isprintable() else None
        return raw, tag
    finally:
        try:
            resp.close()
        except Exception:
            pass


# -- the kept copy -----------------------------------------------------------------------------------

def _again(do):
    for left in range(RETRIES, -1, -1):
        try:
            return do()
        except PermissionError:
            if not left:
                raise
            time.sleep(RETRY_S)


def load(folder) -> dict | None:
    """The kept copy in the logs folder `folder`: {"fetched": UTC, "checked": UTC (the last time the
    site said it had not changed, or the fetch), "etag", "schedule": parse()}; None when there is
    none or it cannot be read (it is only a copy: Refresh writes a new one). Never raises."""
    try:
        path = Path(folder) / CACHE_NAME
        raw = _again(path.read_bytes)
    except (OSError, TypeError, ValueError):
        return None
    if len(raw) > 2 * MAX_BYTES:
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or data.get("v") != CACHE_VERSION:
        return None
    sched = parse(data.get("feed"))
    fetched = _when(data.get("fetched"))
    if sched is None or fetched is None:
        return None
    checked = _when(data.get("checked")) or fetched
    tag = data.get("etag") if isinstance(data.get("etag"), str) and len(data["etag"]) <= ETAG_MAX else None
    return {"fetched": _iso(fetched), "checked": _iso(checked), "etag": tag, "schedule": sched,
            "feed": data.get("feed")}


def _write(folder, feed, fetched: datetime, checked: datetime, etag) -> bool:
    """Write the kept copy: to a temporary file of its own, then moved into place, so a reader never
    sees half a file. False when the disk refused."""
    with _LOCK:
        try:
            path = Path(folder) / CACHE_NAME
        except TypeError:
            return False
        tmp = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            body = {"v": CACHE_VERSION, "source": URL, "fetched": _iso(fetched), "checked": _iso(checked),
                    "etag": etag, "feed": feed}
            tmp.write_text(json.dumps(body, separators=(",", ":")), encoding="utf-8")
            _again(lambda: os.replace(tmp, path))
            return True
        except (OSError, TypeError, ValueError):
            try:
                tmp.unlink()
            except OSError:
                pass
            return False


def age_text(cache: dict | None, now=None, tz=None) -> str:
    """Where the list came from and how old it is: "Schedule: lmuportal.com - fetched Tue 22 Dec 09:11
    (your time)", with " - 3 days old" once it is a day old; NO_COPY_WORDS with no copy."""
    if not isinstance(cache, dict) or _when(cache.get("fetched")) is None:
        return NO_COPY_WORDS
    fetched = _when(cache["fetched"])
    words = f"Schedule: {SITE} - fetched {local_text(fetched, tz)} (your time)"
    checked = _when(cache.get("checked")) or fetched
    age = (_now(now) - checked).total_seconds()
    if age >= OLD_S:
        days = int(age // 86400)
        words += f" - {days} day{'s' if days != 1 else ''} old"
    return words


def refresh(folder, *, gate=None, opener=None, now=None) -> tuple[dict | None, str]:
    """Refresh pressed: fetch the calendar and keep it, unless a game is running (`gate`: the
    updater's game_running when None; a gate that cannot tell counts as a game running). Returns
    (the copy to show: the new one, or the one kept before when the fetch failed or was not made,
    or None with none; plain words on what happened). Never raises."""
    kept = load(folder)
    if gate is None:
        from .updater import game_running
        gate = game_running
    try:
        running = bool(gate())
    except Exception:
        running = True
    if running:
        return kept, GAME_WORDS
    at = _now(now)
    try:
        raw, tag = fetch(opener, kept.get("etag") if kept else None)
        if raw is None:                                 # not changed since the kept copy
            if kept is None:
                raise ScheduleError(f"{SITE} sent nothing new and there is no copy kept")
            _write(folder, kept["feed"], _when(kept["fetched"]), at, kept.get("etag"))
            got = load(folder) or dict(kept, checked=_iso(at))
            return got, "The calendar has not changed. " + age_text(got, at)
        try:
            feed = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            raise ScheduleError("the answer was not a calendar") from None
        if parse(feed) is None:
            raise ScheduleError("the answer was not a calendar")
        if not _write(folder, feed, at, at, tag):
            got = {"fetched": _iso(at), "checked": _iso(at), "etag": tag, "schedule": parse(feed), "feed": feed}
            return got, "Fetched, but the copy could not be kept on this PC. " + age_text(got, at)
        got = load(folder)
        return got, "Calendar fetched. " + age_text(got, at)
    except ScheduleError as exc:
        why = f"Could not fetch the calendar: {exc}."
        return kept, why + (f" Showing the copy kept. {age_text(kept, at)}" if kept else " " + NO_COPY_WORDS)
