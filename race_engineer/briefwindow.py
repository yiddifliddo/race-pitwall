"""The Race Day Brief: the start window's dialog that turns the practice data into a saved race plan,
before the race engineer is started (or while it runs: the dialog only reads the car book, and
writes only the saved plans file).

Four steps, each one page of a big grey window (open_dialog):

  1 Practice  the car book's rows (datarun.read_book, read only: never written, renamed or put
              aside), one for each game, track, car and conditions practised, with the 60 and 90
              minute sessions done and when, the track temperature, and the tyre wear kept (each
              corner, or the worst tyre only for a row from before the corners were kept). A row
              with neither session says Practice Track Data Required and cannot be planned. The
              saved plans are listed here too.
  2 Race      the races at that track for that car's class on Le Mans Ultimate's calendar
              (schedule.py: fetched only on Refresh, never with a game running, the last copy
              kept with its age), the Race info link, or Offline / private race typed in. Under
              it the race rules, each with where its value came from, and the tick "I have
              checked these rules against the race's own info" that Next needs. When Le Mans
              Ultimate is running at the row's track in its class (game_rules: shared memory read,
              then one GET of the game's web API /rest/sessions, on a worker thread), the game's
              session settings fill the multipliers, the formation laps, the length and the tyre
              rules where they read plainly ("the game's session"), each still the driver's to
              change; with no game the rules are filled as ever. The multipliers are the race's
              own: the car book keeps the practice figures at 1x.
  3 Plans     Plan A, B and C (raceday.plan_race) drawn as strategy lines on a canvas: one line
              for each plan from lap 1 to the flag, a circle at each box lap with a small car seen
              from above whose new tyres are white, the box lap and its window above, the fuel
              in the game's order (energy, laps, fuel ratio, litres), each corner's tread LEFT
              ("Tyres left" over "FL 59%  FR 57%": every tyre figure is % left, a new tyre 100%,
              as the game shows it) and then the tyre call below with why those tyres ("Rears 70%
              left: kept" over "55% left at the flag"), then why the stop is on that lap when
              the tyres placed it ("Lap 13: both front sets do 13 to 14 laps"), under them the stop's "if wet" fill in teal (marked "(estimate)" unless the
              car book has wet figures), and the plan's letter and name on the right with the
              tyres at the flag, saying which are new since the last stop ("Flag: new fronts FL
              92% FR 91%" over "rears RL 61% RR 55%"). With Le Mans Ultimate in the race's own
              session, the game's race forecast marks the stints that may need wets ("Forecast
              rain 40% from lap 18" over that stop's "if wet" fill, and under the start for the
              first stint), and the notes say it is the game's forecast; with no forecast nothing
              is marked (game_forecast, raceday.mark_forecast). The plans
              are worked with the box time for two tyres the pit-time learning has for the class
              (the stand book in the logs folder, read only: pitbook.tyre_times), when it has one. "Ask Bernie to check these plans" (optional: the Claude link,
              claudecheck.check_plans) shows which plan Bernie would run and why, and what to
              watch, in words only: it never changes a number, and when it fails the calculated
              plans stand.
  4 Save      the plan picked, changed as the driver likes: each stop's box lap - / +, its tyres
              (any change in the fixed wording), the start energy (litres for a car on litres),
              a stop added or taken away; under each stop why its tyres and its "if wet" fill. Every change is
              worked out again (raceday.check): a change that does not work says why in one red
              line and Save stays greyed out. Then a name and Save (savedplans.py, with the car
              book's wet figures when there are some, so the brief's wet fills are not
              estimates), and the saved plans list: open, save as new, delete (asked first).

The pure parts (the rows, the rules boxes read back, the plan being changed, the strategy lines'
layout) are separate from the window so the tests can use them without a screen. The window's
disk reads, the calendar fetch and the sums run on worker threads; their answers come back to the
window's own thread through a queue it reads with after(), stopped when the dialog closes.

No plan counts on a cheap stop: Le Mans Ultimate has no safety car and no working full-course
yellow. Standard library only (tkinter, loaded only when the window opens).
"""
from __future__ import annotations

import math
import queue
import threading
from pathlib import Path

from . import claudecheck, datarun, pitbook, raceday, raceplan, savedplans, schedule, tyreleft
from . import weather as wx

TITLE = "Race Day Brief"
STEPS = ("Practice", "Race", "Plans", "Save")
SIZE = (1220, 960)              # (as tall as the screen allows: see fit_size)
MIN_SIZE = (1060, 740)
MEASURED_WORDS = "Measured: lap time, fuel, energy, tyre wear (each corner), pit lane and stop time."
CHECKED_WORDS = "I have checked these rules against the race's own info"
CALCULATED_WORDS = "Calculated plan (no API)"
PICK_ROW_WORDS = "Pick the practice data for the race: a row with the 60 or 90 minute session done."
PICK_RACE_WORDS = "Pick a race from the list, or press Offline / private race."
TICK_WORDS = "Tick the box once you have checked the race rules against the race's own info."
NOT_LMU_WORDS = "The calendar is for Le Mans Ultimate only: use Offline / private race."
NO_ENTRY_WORDS = ("No practice data on this PC for this plan's track and car: it can be deleted, "
                  "but not opened. Do the 60 and 90-minute practice sessions there first.")
BOOK_WORDS = {
    "ok": "",
    "none": "No practice data yet: do the 60 and 90-minute practice sessions at the track first "
            "(Practice Session on the Main screen).",
    "damaged": "The car book could not be read: the race engineer puts it aside and starts a new one "
               "next time it runs.",
    "version": "The car book is from another version of the app.",
    "unreadable": "The car book could not be opened just now: close this and try again.",
}
GAME_NAMES = {"lmu": "Le Mans Ultimate", "iracing": "iRacing", "sim": "Demo race"}
KIND_WORDS = {"dry": "Dry", "wet": "Wet"}
# The rules boxes, with the words beside each: also the order of the race rules panel.
RULE_ROWS = (("length", "Race length"), ("tyre_sets", "Tyre sets"), ("dry_tyre", "Dry tyre"),
             ("wets", "Wets allowed"), ("wear_x", "Tyre wear x"), ("fuel_x", "Fuel use x"),
             ("formation_laps", "Formation laps"))
OTHER_DRY = ("Soft", "Medium", "Hard")     # a car with no tyre list kept (not a GT3): pick the one you race on
WORN_LIMIT = 100.0 - raceday.TYRE_LIMIT_PCT

# The strategy lines: the look of the mock-up the driver chose (dark, one colour for each plan).
BG = "#0d1117"
COLOURS = {"A": "#3fb950", "B": "#58a6ff", "C": "#d2a8ff"}
LINE_AFTER = "#e6edf3"          # the line after the first stop
WHITE, LIGHT, MUTED, RED = "#ffffff", "#c9d1d9", "#8b949e", "#ff7b72"
WET = "#56d4dd"                 # a stop's "if wet" fill: teal, apart from the plans' own colours
WHY = "#b1bac4"                 # why a stop takes the tyres it does: quieter than the tyre call
WET_ON_GREY = "#0b6e75"         # the same on the window's grey (step 4's stop rows)
CAR_BODY, CAR_EDGE = "#30363d", "#8b949e"
FONTS = {"title": ("Segoe UI", 17, "bold"), "sub": ("Segoe UI", 13), "box": ("Segoe UI", 15, "bold"),
         "window": ("Segoe UI", 11), "tyre": ("Segoe UI", 13, "bold"), "fuel": ("Segoe UI", 11),
         "wear": ("Segoe UI", 11), "letter": ("Segoe UI", 24, "bold"), "name": ("Segoe UI", 12, "bold"),
         "tag": ("Segoe UI", 11), "start": ("Segoe UI", 11, "bold"), "reason": ("Segoe UI", 12, "bold")}
CHAR_PX = {"title": 11.0, "sub": 7.5, "box": 10.5, "window": 6.4, "tyre": 8.3, "fuel": 6.6, "wear": 6.6,
           "letter": 16.0, "name": 8.0, "tag": 6.6, "start": 7.2, "reason": 7.6}
TOP = 66                        # the title and the car's line, above the first plan
RIGHT = 250                     # the flag, then the plan's letter and name, right of the line
LEFT = 40                       # the start's load, left of the line (from LEFT - 20)
GAP = 14                        # room between two stops' texts on one level
RIGHT_DY = (-6, 20, 40, 60, 78)  # the right of a plan's line: letter, name, tag, then the tyres left at the flag
RADIUS = 26


# -- the practice data -------------------------------------------------------------------------------

def practice(folder) -> dict:
    """Step 1's list, from the car book in the logs folder (read only): {"rows": raceday's
    practice rows, newest first, each with its car book "entry" and "tyre_times" (the box time for
    two tyres and four the pit-time learning has for its class, read only from the stand book
    there: pitbook.tyre_times, or None), "words": the car book's state in plain words ("" when it
    was read)}. Never raises."""
    entries, was = datarun.read_book(folder)
    entries = [e for e in entries if isinstance(e, dict)]
    rows = raceday.practice_rows(entries)
    learnt: dict = {}
    for row, e in zip(rows, entries):
        row["entry"] = e
        k = (e.get("game"), e.get("cls"))
        if k not in learnt:
            learnt[k] = pitbook.tyre_times(folder, *k) if folder is not None else None
        row["tyre_times"] = learnt[k]
    words = BOOK_WORDS.get(was, BOOK_WORDS["unreadable"])
    if was == "ok" and not rows:
        words = BOOK_WORDS["none"]
    return {"rows": rows, "words": words}


def _day(text) -> str:
    """"2026-12-20" as "20 Dec"; "" when it is not a date."""
    if not isinstance(text, str) or len(text) < 10:
        return ""
    try:
        y, m, d = int(text[:4]), int(text[5:7]), int(text[8:10])
    except ValueError:
        return ""
    if not (1 <= m <= 12 and 1 <= d <= 31 and y > 2000):
        return ""
    return f"{d:02d} {schedule._MONTHS[m - 1]}"


def row_title(row: dict) -> str:
    """"Spa-Francorchamps · McLaren 720S GT3 · Dry", with the game for one that is not LMU."""
    bits = [row.get("track") or "?", row.get("car") or "?", KIND_WORDS.get(row.get("kind"), "Dry")]
    if row.get("game") and row["game"] != "lmu":
        bits.append(GAME_NAMES.get(row["game"], row["game"]))
    return " · ".join(bits)


def practice_lines(row: dict) -> dict:
    """A practice row as step 1 shows it: {"title", "s60", "s90": "DONE 20 Dec" or "not done",
    "temp": "track 24 C" or "", "status": only what is still to do ("90 minute session still to
    do"; "" when both are done), "done": what is done, shown big and green as Main shows it ("60
    minute session done", "" for none), "todo": the same words as Main's yellow line, "level":
    "need" (Practice Track Data Required: red), "part" (one session: amber) or "", "wear": the tyre
    wear line, "tyres": "Tyres: Medium, Wet" or ""}."""
    ses = row.get("sessions") or {}
    done_words, todo_words = datarun.sessions_lines(ses)

    def done(k: str) -> str:
        return f"DONE {_day(ses.get(k))}".strip() if ses.get(k) else "not done"
    temp = row.get("track_temp_c")
    level = "need" if not row.get("can_plan") else "part" if row.get("status") else ""
    status = todo_words if row.get("status") else ""
    if level == "need":
        status = f"{raceday.NO_DATA_WORDS.upper()} (no 60 or 90 yet)"
    return {"title": row_title(row), "s60": done("60"), "s90": done("90"), "done": done_words, "todo": todo_words,
            "temp": f"track {temp:.0f} C" if isinstance(temp, (int, float)) and not isinstance(temp, bool) else "",
            "status": status, "level": level, "wear": row.get("wear_words") or "",
            "tyres": "Tyres: " + ", ".join(row["tyres"]) if row.get("tyres") else ""}


def wet_entry(rows, row) -> dict | None:
    """The car book's wet entry for the same game, track and car as a dry row (its wet fills are
    then worked on wet figures); None for a wet row or with none."""
    if not isinstance(row, dict) or row.get("kind") == "wet":
        return None
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict) and r.get("kind") == "wet" and r.get("can_plan") and \
                (r.get("game"), r.get("track"), r.get("car")) == (row.get("game"), row.get("track"), row.get("car")):
            return r.get("entry")
    return None


# -- the race ----------------------------------------------------------------------------------------

def calendar(cache, row, now=None, tz=None) -> dict:
    """Step 2's calendar list for a practice row: {"races": [{"race": the calendar race
    (schedule.upcoming's row), "text": schedule.row_text}], "words": a line when there is nothing
    to show, "age": where the list came from and how old it is}. Le Mans Ultimate only."""
    age = schedule.age_text(cache, now, tz)
    if not isinstance(row, dict) or row.get("game") != "lmu":
        return {"races": [], "words": NOT_LMU_WORDS, "age": age if isinstance(cache, dict) else ""}
    if not isinstance(cache, dict):
        return {"races": [], "words": schedule.NO_COPY_WORDS, "age": ""}
    got = schedule.upcoming(cache.get("schedule"), track=row.get("track"), cls=row.get("cls"), now=now)
    races = [{"race": r, "text": schedule.row_text(r, tz)} for r in got]
    return {"races": races, "words": "" if races else schedule.NO_RACES_WORDS, "age": age}


def dry_choices(entry) -> list[str]:
    """The dry tyres the Dry tyre box offers: never one the car does not have. An LMGT3 only ever
    Medium; else the car's dry tyres as the practice read them, or (a row from before they were
    kept) Soft, Medium and Hard for the driver to pick the one raced on."""
    entry = entry if isinstance(entry, dict) else {}
    if raceday._gt3(entry.get("cls")):
        return ["Medium"]
    listed = [n for n in entry.get("tyres") or [] if isinstance(n, str) and raceday._category(n) == "dry"]
    return listed or list(OTHER_DRY)


def _plain(x) -> str:
    """A number as a box shows it: 1.0 as "1", 1.5 as "1.5"."""
    return f"{x:g}" if isinstance(x, (int, float)) and not isinstance(x, bool) else ""


def rule_boxes(rules: dict | None) -> dict:
    """The rules boxes' text for checked race rules (raceday.rules): {"minutes", "laps",
    "tyre_sets" ("" for no limit), "dry_tyre", "wets": bool, "wear_x", "fuel_x",
    "formation_laps"}."""
    r = rules if isinstance(rules, dict) else {}
    return {"minutes": _plain(r.get("minutes")), "laps": _plain(r.get("laps")),
            "tyre_sets": _plain(r.get("tyre_sets")) if r.get("tyre_sets") else "",
            "dry_tyre": r.get("dry_tyre") or "", "wets": r.get("wets") is not False,
            "wear_x": _plain(r.get("wear_x", 1.0)), "fuel_x": _plain(r.get("fuel_x", 1.0)),
            "formation_laps": _plain(r.get("formation_laps", raceday.FORMATION_DEFAULT))}


def _same_length(a: dict, b: dict) -> bool:
    if "laps" in a or "laps" in b:
        return a.get("laps") == b.get("laps")
    return a.get("minutes") == b.get("minutes")


def read_rules(boxes: dict, row: dict, rows, prefilled: dict | None = None) -> tuple:
    """The race rules boxes read back for a calendar race, checked as an offline race's are
    (schedule.offline_race, for the practised track and car of `row`): (rules, sources, []) or
    (None, None, [one line for each box that is wrong]). A rule left as `prefilled`
    (schedule.race_rules) keeps its source; one changed is "typed"."""
    b = boxes if isinstance(boxes, dict) else {}
    row = row if isinstance(row, dict) else {}
    fields = {k: b.get(k) for k in ("minutes", "laps", "tyre_sets", "dry_tyre", "wear_x", "fuel_x",
                                    "formation_laps")}
    fields.update(name="race", game=row.get("game"), track=row.get("track"), car=row.get("car"),
                  kind=row.get("kind"), wets=b.get("wets") is not False, start=None)
    got, errors = schedule.offline_race(fields, rows)
    if got is None:
        return None, None, errors
    rules = got["rules"]
    return rules, rule_sources(rules, prefilled), []


def rule_sources(rules: dict, prefilled: dict | None) -> dict:
    """Where each race rule came from: a rule left as `prefilled` (schedule.race_rules: {"rules",
    "sources"}) keeps its source; one changed, or with nothing prefilled, is "typed" (you)."""
    if not isinstance(prefilled, dict) or not isinstance(prefilled.get("rules"), dict):
        return {k: "typed" for k in schedule.RULES}
    pre, src = prefilled["rules"], prefilled.get("sources") or {}
    sources = {}
    for k in schedule.RULES:
        same = _same_length(rules, pre) if k == "length" else rules.get(k) == pre.get(k)
        sources[k] = src.get(k, "typed") if same else "typed"
    return sources


def box_rule(box: str) -> str:
    """The race rule a rules box is for: the minutes and laps boxes are both the race length."""
    return "length" if box in ("minutes", "laps", "len") else box


def rules_text(rules: dict, key: str) -> str:
    """One race rule as the panel says it: "60 min", "26 laps", "3" or "no limit", "Medium",
    "yes", "1x", "1 lap"."""
    if key == "length":
        return f"{rules['laps']} laps" if "laps" in rules else f"{rules.get('minutes', 0):g} min"
    if key == "tyre_sets":
        return str(rules["tyre_sets"]) if rules.get("tyre_sets") else "no limit"
    if key == "dry_tyre":
        return rules.get("dry_tyre") or "the car's own"
    if key == "wets":
        return "yes" if rules.get("wets") else "no"
    if key in ("wear_x", "fuel_x"):
        return f"{rules.get(key, 1.0):g}x"
    n = rules.get("formation_laps", raceday.FORMATION_DEFAULT)
    return f"{n:g} lap" + ("" if n == 1 else "s")


def source_words(source) -> str:
    """Where a rule came from, as the panel says it ("calendar", "your practice data", "you")."""
    return schedule.SOURCE_WORDS.get(source, "you")


def game_rules(row, live) -> dict | None:
    """The race rules the game gives for a practice row's race (schedule.race_rules' `game`): the
    session rules of `live` (lmu_source.live_session_rules: the session Le Mans Ultimate has loaded)
    when the row is Le Mans Ultimate's and the game's session is at the row's track with the row's
    class; None otherwise (no game, another track or class, another game). So the game fills a
    race's rules only from that race's own session."""
    if not isinstance(row, dict) or row.get("game") != "lmu" or not isinstance(live, dict):
        return None
    rules = live.get("rules")
    track = schedule._fold(raceplan.short_name(live.get("track")))
    if not isinstance(rules, dict) or not track or track != schedule._fold(row.get("track")):
        return None
    mine, theirs = schedule.class_key(row.get("cls")), schedule.class_key(live.get("cls"))
    if mine and theirs and mine != theirs:
        return None
    return rules


def game_forecast(row, live) -> list | None:
    """The game's forecast for a practice row's race: the race session's points of `live`
    (lmu_source.live_session_rules' "forecast") when the game's session is that race's own, as
    game_rules decides it; None otherwise, and with no forecast. Only ever marks stints as the game's
    forecast (raceday.mark_forecast): it never changes a plan."""
    if game_rules(row, live) is None:
        return None
    got = (live.get("forecast") or {}).get("race") if isinstance(live.get("forecast"), dict) else None
    return list(got) if isinstance(got, list) and got else None


def offline_row(rows, race: dict | None) -> dict | None:
    """The practice row an offline / private race is planned on (its track, car and conditions)."""
    if not isinstance(race, dict):
        return None
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict) and r.get("can_plan") and (r.get("game"), r.get("track"), r.get("car"), r.get("kind")) \
                == (race.get("game"), race.get("track"), race.get("car"), race.get("kind")):
            return r
    return None


# -- the saved plans ---------------------------------------------------------------------------------

def saved_line(plan: dict) -> dict:
    """A saved plan as the list shows it: {"name", "where": "Spa · McLaren 720S GT3", "summary",
    "saved"}."""
    where = " · ".join(x for x in (plan.get("track"), plan.get("car")) if x)
    return {"name": plan.get("name") or "", "where": where, "summary": savedplans.summary(plan),
            "saved": plan.get("saved") or ""}


def plan_row(rows, plan: dict) -> dict | None:
    """The practice row a saved plan is worked out again on: the same game, track, car and
    conditions, with a 60 or 90 minute session done. None when this PC has none."""
    if not isinstance(plan, dict):
        return None
    track = schedule._fold(plan.get("track"))
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or not r.get("can_plan"):
            continue
        if plan.get("game") not in (None, r.get("game")) or schedule._fold(r.get("track")) != track:
            continue
        if raceplan.short_name(r.get("car")) == plan.get("car") and r.get("kind") == plan.get("kind"):
            return r
    return None


def race_from_saved(plan: dict) -> dict:
    """A saved plan's race, as the dialog keeps a race picked: a calendar race (the fields
    savedplans.make reads back) or an offline / private race."""
    r = plan.get("race") or {}
    if r.get("from") == "calendar":
        return {"name": r.get("series"), "type": r.get("type"), "tier": r.get("tier"),
                "next": [r["start"]] if r.get("start") else [], "layout": r.get("layout"),
                "driver_swap": r.get("driver_swap"), "id": r.get("calendar_id"),
                "minutes": (plan.get("rules") or {}).get("minutes"), "classes": [], "saved": True}
    return {"from": "offline", "name": r.get("series") or plan.get("name"), "start": r.get("start"),
            "game": plan.get("game"), "track": plan.get("track"), "car": plan.get("car"), "cls": plan.get("cls"),
            "kind": plan.get("kind"), "rules": plan.get("rules"), "sources": plan.get("sources"),
            "notes": [raceday.MULT_WORDS]}


def fig_for(entry, rules, tyre_times=None) -> dict | None:
    """The figures a plan is worked on, the race's multipliers in (as plan_race gives them:
    raceday.plan_fig, with whether the fade was measured and the learnt two-tyre time), for a plan
    kept with them."""
    return raceday.plan_fig(entry, rules, tyre_times)


# -- the plan being changed (step 4) -----------------------------------------------------------------

def tyre_choices(name: str | None) -> list[tuple[str, tuple]]:
    """Every tyre change a stop may have, in the fixed wording, with the corners it changes:
    "All New Mediums", "Keep These Tyres", the fronts, the rears, each side, then each tyre alone
    ("Just Front Left.")."""
    order = (raceday.OPTIONS[1], raceday.OPTIONS[0]) + raceday.OPTIONS[2:]
    return [(raceday.tyre_words(c, name), tuple(c)) for c in order]


class Draft:
    """The plan the driver is changing: its stops' box laps, the tyres at each (the corners
    changed), the start energy (litres for a car on litres) held, the name. Every change is worked
    out again with raceday.check (`result`): the fills are never typed, a tyre choice is never
    swapped. `letter` and `shape` stay the plan's it began as."""

    def __init__(self, *, row: dict, rules: dict, sources: dict, race: dict | None, card: dict,
                 wet: dict | None = None, name: str = "", plan_id: str | None = None, forecast=None):
        self.row, self.entry, self.tyre_times = row, row.get("entry"), row.get("tyre_times")
        self.rules, self.sources, self.race, self.wet = rules, sources, race, wet
        self.forecast = forecast                        # the game's race forecast (game_forecast), or None
        self.letter = card.get("letter") if card.get("letter") in raceday.LETTERS else None
        self.shape = card.get("shape")
        self.stop_laps = [int(x) for x in card.get("stop_laps") or []]
        self.tyres = [list(t) for t in card.get("tyres") or []]
        start = card.get("start") or {}
        self.litres = start.get("energy_pct") is None and start.get("fuel_l") is not None
        self.start = start.get("fuel_l") if self.litres else start.get("energy_pct")
        self.name, self.plan_id = name, plan_id
        self.fig = fig_for(self.entry, rules, self.tyre_times)
        self.result = card if card.get("stops") is not None and card.get("ok") is not None else None
        if self.result is None:
            self.recheck()

    # the sums
    def recheck(self) -> dict:
        """Work the plan out again as it is now (raceday.check)."""
        e = self.start if not self.litres else None
        f = self.start if self.litres else None
        tyres = [list(t) for t in self.tyres] if len(self.tyres) == len(self.stop_laps) else None
        self.result = raceday.check(self.entry, self.rules, stop_laps=list(self.stop_laps), tyres=tyres,
                                    start_energy_pct=e, start_fuel_l=f, wet_entry=self.wet,
                                    tyre_times=self.tyre_times, forecast=self.forecast)
        if tyres is None and self.result.get("tyres") is not None:
            self.tyres = [list(t) for t in self.result["tyres"]]
        if self.start is None and isinstance(self.result.get("start"), dict):
            st = self.result["start"]
            self.start = st.get("fuel_l") if self.litres else st.get("energy_pct")
        return self.result

    # the changes
    def move(self, i: int, by: int) -> dict:
        """Stop i's box lap moved `by` laps (its - / +)."""
        self.stop_laps = raceday.move_stop(self.stop_laps, i, by)
        return self.recheck()

    def set_tyres(self, i: int, corners) -> dict:
        """Stop i's tyres: the corners changed."""
        if 0 <= i < len(self.tyres):
            self.tyres[i] = [c for c in raceday.WHEELS if c in (corners or ())]
        return self.recheck()

    def set_start(self, text) -> str | None:
        """The start energy (or litres) typed: None when taken (and worked out again), else why not."""
        x = _number(text)
        if x is None:
            return "The start energy is a number: 1 to 100." if not self.litres \
                else "The start fuel is a number of litres."
        self.start = round(x) if not self.litres else round(x, 1)
        self.recheck()
        return None

    def nudge_start(self, by: float) -> dict:
        """The start energy (or litres) - / +."""
        if self.start is not None:
            top = 100 if not self.litres else 500
            self.start = max(1, min(top, self.start + by))
        return self.recheck()

    def add_stop(self) -> str | None:
        """One stop more, every stint about the same length (the tyres and start load chosen
        afresh): None when done, else why not."""
        laps = raceday.add_stop(self.entry, self.rules, self.stop_laps)
        if laps is None:
            return f"No more stops: at most {raceday.MORE_STOPS} more than the race needs."
        self._restop(laps)
        return None

    def remove_stop(self) -> str | None:
        """One stop fewer, laid out evenly: None when done, else why not."""
        if not self.stop_laps:
            return "This plan has no stop."
        laps = raceday.remove_stop(self.entry, self.rules, self.stop_laps)
        if laps is None:
            return "No fewer stops: this is the fewest the race needs."
        self._restop(laps)
        return None

    def _restop(self, laps) -> None:
        self.stop_laps, self.tyres, self.start = list(laps), [], None
        self.recheck()

    # what it shows
    @property
    def ok(self) -> bool:
        return bool(self.result and self.result.get("ok"))

    def reason(self) -> str:
        """Why it does not work, in one line ("" when it works)."""
        got = (self.result or {}).get("reasons") or []
        if got:
            return got[0]
        if self.result and self.result.get("risk"):
            return "A tyre goes past the wear limit on this plan: add a stop or change the tyres."
        return "" if self.ok else "This plan does not work out."

    def can_save(self, name) -> bool:
        return self.ok and bool(raceplan.short_name(name or ""))

    def view(self) -> dict:
        """The plan as the strategy line draws it: the worked plan, or (a change that could not be
        worked out at all) its box laps and tyres only, with the reason."""
        base = {"letter": self.letter or "A", "name": raceday.PLAN_NAMES.get(self.letter, "Your plan"),
                "recommended": False, "vs_best_s": None, "same_as": None}
        r = self.result or {}
        if r.get("stops") is not None:
            return dict(r, **base)
        dry = raceday.tyre_names(self.entry, self.rules)["dry"]
        stops = [{"n": i + 1, "lap": lap, "window": None, "corners": list(self.tyres[i]) if i < len(self.tyres) else [],
                  "tyres": raceday.tyre_words(self.tyres[i] if i < len(self.tyres) else (), dry), "wear": None,
                  "left": None}
                 for i, lap in enumerate(self.stop_laps)]
        return dict(base, ok=False, reasons=r.get("reasons") or [self.reason()], stop_laps=list(self.stop_laps),
                    stops=stops, start=None, flag=None, stop_count=len(stops))

    def saved_plan(self, name: str, *, as_new: bool = False) -> dict | None:
        """The plan to save (savedplans.make), keeping the opened plan's id unless `as_new`."""
        card = dict(self.result or {}, letter=self.letter, shape=self.shape)
        wet_fig = fig_for(self.wet, self.rules) if isinstance(self.wet, dict) else None
        if isinstance(wet_fig, dict):
            wet_fig.pop("corners", None)
        plan = savedplans.make(name, card=card, race=self.race, rules=self.rules, sources=self.sources,
                               entry=self.entry, fig=self.fig, wet_fig=wet_fig)
        if plan is not None and self.plan_id and not as_new:
            plan["id"] = self.plan_id
        return plan


def draft_from_saved(plan: dict, rows) -> tuple[Draft | None, str]:
    """A saved plan opened: worked out again on this PC's practice data with its own box laps,
    tyres and start load. (the draft, "") or (None, why not)."""
    row = plan_row(rows, plan)
    if row is None:
        return None, NO_ENTRY_WORDS
    part = plan.get("plan") or {}
    card = {"letter": part.get("letter"), "shape": part.get("shape"), "stop_laps": part.get("stop_laps"),
            "tyres": part.get("tyres"), "start": part.get("start")}
    d = Draft(row=row, rules=plan.get("rules"), sources=plan.get("sources"), race=race_from_saved(plan),
              card=card, wet=wet_entry(rows, row), name=plan.get("name") or "", plan_id=plan.get("id"))
    return d, ""


# -- the strategy lines ------------------------------------------------------------------------------

def blend(colour: str, into: str = BG, amount: float = 0.35) -> str:
    """`colour` laid over `into` at `amount` (a canvas has no see-through fill)."""
    a = [int(colour[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(into[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x * amount + y * (1 - amount)):02x}" for x, y in zip(a, b))


def _measure(text: str, font: str) -> float:
    return len(text) * CHAR_PX.get(font, 7.0)


def tag_words(p: dict) -> str:
    """The line under a plan's name: "1 STOP · RECOMMENDED", "2 STOPS · +38 s"."""
    n = p.get("stop_count", len(p.get("stops") or []))
    bits = ["NO STOP" if not n else f"{n} STOP" + ("" if n == 1 else "S")]
    if p.get("recommended"):
        bits.append("RECOMMENDED")
    elif p.get("vs_best_s") is not None:
        bits.append(f"+{p['vs_best_s']:.0f} s")
    if p.get("ok") is False:
        bits.append("DOES NOT WORK")
    return " · ".join(bits)


def _wear_colour(wear) -> str:
    if isinstance(wear, dict) and any(isinstance(v, (int, float)) and v > WORN_LIMIT + 1e-9 for v in wear.values()):
        return RED
    return MUTED


def fuel_lines(load: dict | None) -> list[str]:
    """A start or a stop's fuel in two short lines, in the game's order: ["Energy 50% · 10 laps",
    "Ratio 0.92 · 46 L"]; a car on litres only: ["46 L · 14 laps"]."""
    if not isinstance(load, dict):
        return []
    if load.get("energy_pct") is not None:
        first = f"Energy {load['energy_pct']:.0f}%"
        if load.get("energy_laps") is not None:
            first += f" · {math.floor(load['energy_laps'] + 1e-9):.0f} laps"
        second = [f"Ratio {load['fuel_ratio']:.2f}"] if load.get("fuel_ratio") is not None else []
        if load.get("fuel_l") is not None:
            second.append(f"{load['fuel_l']:.0f} L")
        return [first] + ([" · ".join(second)] if second else [])
    text = raceday.fuel_text(load)
    return [text] if text else []


TYRES_LEFT_HEAD = "Tyres left"     # over a stop's tyre figures: they are % LEFT, as the game shows tread


def wear_lines(wear: dict | None, head: str = TYRES_LEFT_HEAD) -> list[str]:
    """The tyres when you box as % LEFT, a new tyre 100% (`wear` is % worn: tyreleft.py), labelled,
    then as the car is laid out: ["Tyres left", "FL 59%  FR 57%", "RL 70%  RR 69%"], or ["Tyres 57%
    left (worst tyre)"]; [] with no wear figure. `head` "": no label line."""
    left = tyreleft.left_view(wear)
    if left is None:
        return []
    if "worst" in left:
        text = raceday.wear_text(wear)
        return [text] if text else []
    if all(left.get(c) is None for c in raceday.WHEELS):
        return []

    def one(c: str) -> str:
        return f"{c} {'-' if left.get(c) is None else str(left[c]) + '%'}"
    return ([head] if head else []) + [f"{one('FL')}  {one('FR')}", f"{one('RL')}  {one('RR')}"]


def flag_lines(wear: dict | None, text: str | None = None) -> list[str]:
    """The tyres at the flag, for the right of a plan's line. With the flag's line (raceday's
    flag "text": which tyres are new since the last stop) on two lines at its " · ": ["Flag: new
    fronts FL 92% FR 91%", "rears RL 61% RR 55%"] (["Flag: all four new", "FL 92% FR 91% RL 95%
    RR 94%"] when all four or none are new); else from the wear: ["Flag, tyres left:", "FL
    92%  FR 91%  RL 95%  RR 94%"], or ["Flag: tyres 57% left (worst tyre)"]; [] with no wear figure."""
    if isinstance(text, str) and text:
        if " · " in text:
            return [t for t in text.split(" · ") if t]
        head, sep, tail = text.partition(" FL ")         # (all four new, or none: the corners on the second line)
        return [head, "FL " + tail] if sep else [text]
    left = tyreleft.left_view(wear)
    if left is None:
        return []
    if "worst" in left:
        return [] if left["worst"] is None else [f"Flag: tyres {left['worst']}% left (worst tyre)"]
    lines = wear_lines(wear, head="")
    return ["Flag, tyres left:", "  ".join(lines)] if lines else []


def wet_lines(wet: dict | None, rain: dict | None = None) -> list[str]:
    """A stop's "if wet" fill in short lines, in the game's order, marked unless it was worked on wet
    figures: ["If wet: Energy 55% · 11 laps", "Ratio 0.92 · 50 L (estimate)"]; a car on litres
    only: ["If wet: 50 L · 14 laps (estimate)"]; [] with none (raceday.wet_text says it in one line).
    A stint the game's forecast marks (`rain`, the stop's "rain") has its line first: "Forecast rain
    40% from lap 18"."""
    mark = [wx.rain_text(rain)] if wx.rain_text(rain) else []
    lines = fuel_lines(wet)
    if not lines:
        return mark
    lines[0] = f"{raceday.WET_HEAD} {lines[0]}"
    if wet.get("estimate") is not False:
        lines[-1] += f" {raceday.ESTIMATE_WORDS}"
    return mark + lines


def tyre_lines(words: str) -> list[str]:
    """A stop's tyres on one or two lines: "Front Mediums." over "Keep Rears."."""
    words = words or ""
    head, dot, tail = words.partition(". ")
    return [head + dot.strip(), tail] if tail else [words]


def layout(plans, *, total_laps, width: int, title: str = "", sub: str = "", measure=None) -> dict:
    """Where everything of the strategy lines goes on a canvas `width` wide (pure: the canvas draws
    it with draw()). `plans`: raceday's plans (or one Draft.view()). Each plan is a line from lap 1
    (x0) to the flag (x1), the start's load and tyres left of it and the plan's letter and name
    right of it; a stop sits at its box lap, the box lap and its window above, the fuel (in the
    game's order), each corner's tread left ("Tyres left" over "FL 59%  FR 57%", "RL 70%  RR 69%")
    and then the tyres below, then why those tyres (raceday's "why", one clause a line: "Rears 70%
    left: kept" over "55% left at the flag"), and under them its "if
    wet" fill in teal (after the tyres, so the tyre call is never read as the wet one). A stop whose texts
    would run into the stop's before it goes a level further from the line. `measure(text, font)`:
    a text's width in pixels (an estimate when None).

    {"width", "height", "title", "sub", "x0", "x1", "rows": [{"letter", "colour", "y" (the line),
    "same": the "No different strategy" words or None, "right": [(text, font, colour)], "segments":
    [(xa, xb, colour)], "stops": [{"x", "lap", "corners", "window": (xa, xb) or None}], "texts":
    [{"x", "y", "text", "font", "colour", "anchor"}], "reasons": [lines], "reason_y"}]}."""
    measure = measure or _measure
    plans = [p for p in plans if isinstance(p, dict)] if isinstance(plans, list) else []
    # The start's load in the game's order (energy, laps, ratio, litres), then its tyres.
    # A first stint the game's forecast marks: its line under the tyres, in teal.
    starts = {id(p): ([(t, "fuel", LIGHT) for t in fuel_lines(p.get("start"))]
                      + [((p.get("start") or {}).get("tyres") or "", "tyre", WHITE)]
                      + [(t, "fuel", WET) for t in [wx.rain_text((p.get("start") or {}).get("rain"))] if t])
              if isinstance(p.get("start"), dict) else [] for p in plans}
    widest = max([measure(t, f) for lines in starts.values() for t, f, _ in lines if t] + [90])
    x0 = int(min(max(LEFT + widest + 28, 170), width * 0.32))
    x1 = max(x0 + 200, width - RIGHT)
    total = max(1, int(total_laps or 1))

    def x(lap) -> float:
        return x0 + (x1 - x0) * min(max(lap, 0), total) / total

    rows, cursor = [], TOP + 10
    for p in plans:
        letter = p.get("letter") or "A"
        colour = COLOURS.get(letter, COLOURS["A"])
        right = [(f"PLAN {letter}", "letter", colour), ((p.get("name") or "").upper(), "name", WHITE),
                 (tag_words(p), "tag", RED if p.get("ok") is False else MUTED)]
        if p.get("same_as"):
            y = cursor + 34
            rows.append({"letter": letter, "colour": colour, "y": y, "right": right[:2],
                         "same": f"{raceday.SAME_WORDS} (as Plan {p['same_as']}).", "segments": [], "stops": [],
                         "texts": [], "reasons": [], "reason_y": y})
            cursor = y + 56
            continue
        flag = p.get("flag") if isinstance(p.get("flag"), dict) else {}
        at_flag = flag_lines(flag.get("wear"), flag.get("text"))     # (the tyres left at the flag: never "% worn")
        right += [(t, "wear", _wear_colour(flag.get("wear"))) for t in at_flag]
        stops = p.get("stops") or []
        pts = [0] + [s.get("lap", 0) for s in stops] + [total]
        segments = [(x(a), x(b), colour if i == 0 else LINE_AFTER) for i, (a, b) in enumerate(zip(pts, pts[1:]))]
        texts = []
        # The start, left of the line.
        lines = starts[id(p)]
        if lines:
            texts.append({"x": LEFT - 20, "y": -24, "text": "START", "font": "window", "colour": MUTED, "anchor": "sw"})
            ty = -20
            for t, f, c in lines:
                texts.append({"x": LEFT - 20, "y": ty, "text": t, "font": f, "colour": c, "anchor": "nw"})
                ty += 21 if f == "tyre" else 18
        # Each stop: above, the box lap and its window; below, in the game's order, the fuel (energy,
        # laps, ratio, litres), then the wear when you box, then the tyres changed and why, then the
        # "if wet" fill in teal. A block
        # that would run into one placed before it moves further from the line, past that one.
        placed_below: list = []
        placed_above: list = []
        up, down = RADIUS + 6, max(RADIUS + 6, 60 if lines else 0)

        def place(placed: list, left: float, right: float, start: float, height: float) -> float:
            at = start
            moved = True
            while moved:
                moved = False
                for (l2, r2, t2, b2) in placed:
                    if left < r2 + GAP and l2 < right + GAP and at < b2 + 4 and t2 < at + height + 4:
                        at, moved = b2 + 6, True
            placed.append((left, right, at, at + height))
            return at

        def high(lines_: list) -> float:
            return sum(21 if f == "tyre" else 25 if f == "box" else 18 for t, f, _ in lines_ if t)

        on_lap = p.get("placed") if isinstance(p.get("placed"), list) else []
        for i, s in enumerate(stops):
            above = [(f"BOX LAP {s.get('lap')}", "box", WHITE)]
            if s.get("window"):
                a, b = s["window"]
                above.append((f"window lap {a} to {b}" if a != b else f"box lap {a} only", "window", MUTED))
            below = [(t, "fuel", LIGHT) for t in fuel_lines(s)]
            below += [(t, "wear", _wear_colour(s.get("wear"))) for t in wear_lines(s.get("wear"))]
            below += [(t, "tyre", WHITE) for t in tyre_lines(s.get("tyres") or "")]
            below += [(t, "fuel", WHY) for t in raceday.why_lines(s.get("why"))]
            # Why the stop is on this lap, when the tyres placed it ("Lap 13: both front sets do 13 to 14 laps").
            below += [(t, "fuel", WHY) for t in raceday.why_lines(on_lap[i] if i < len(on_lap) else "")]
            below += [(t, "fuel", WET) for t in wet_lines(s.get("wet"), s.get("rain"))]
            cx = x(s.get("lap", 0))
            for side, blk, placed in (("below", below, placed_below), ("above", above, placed_above)):
                w = max([measure(t, f) for t, f, _ in blk if t] + [2 * RADIUS])
                left = min(max(cx - w / 2, x0 - 16), x1 + 16 - w)
                tx = left + w / 2
                # (above the line, distances are counted upwards from it)
                at = place(placed, left, left + w, RADIUS + (8 if side == "below" else 6), high(blk))
                if side == "below":
                    ty = at
                    for t, f, c in blk:
                        if t:
                            texts.append({"x": tx, "y": ty, "text": t, "font": f, "colour": c, "anchor": "n"})
                        ty += 21 if f == "tyre" else 18
                    down = max(down, ty)
                else:
                    ty = -at
                    for t, f, c in reversed(blk):
                        texts.append({"x": tx, "y": ty, "text": t, "font": f, "colour": c, "anchor": "s"})
                        ty -= 25 if f == "box" else 18
                    up = max(up, -ty)
        reasons = list(p.get("reasons") or []) if p.get("ok") is False else []
        if p.get("ok") is False and not reasons and p.get("risk"):
            reasons = ["A tyre goes past the wear limit on this plan."]
        reasons = reasons[:3]
        down = max(down, 56 + 18 * len(at_flag))          # (the plan's letter, name and the tyres at the flag)
        y = cursor + max(up, 40)
        for t in texts:
            t["y"] += y
        rows.append({"letter": letter, "colour": colour, "y": y, "right": right, "same": None,
                     "segments": segments, "stops": [{"x": x(s.get("lap", 0)), "lap": s.get("lap"),
                                                      "corners": list(s.get("corners") or []),
                                                      "window": (x(s["window"][0]), x(s["window"][1]))
                                                      if s.get("window") else None} for s in stops],
                     "texts": texts, "reasons": reasons, "reason_y": y + down + 10})
        cursor = y + down + 22 * len(reasons) + 8
    return {"width": width, "height": cursor + 4, "title": title, "sub": sub, "x0": x0, "x1": x1, "rows": rows}


def car_rects(cx: float, cy: float, corners, k: float = 1.0) -> list[tuple]:
    """The small car seen from above at (cx, cy): [(x0, y0, x1, y1, fill, outline)], the body
    first, then each wheel FL FR RL RR, white when it is new at this stop."""
    out = [(cx - 9 * k, cy - 16 * k, cx + 9 * k, cy + 16 * k, CAR_BODY, CAR_EDGE)]
    for c, (dx, dy) in (("FL", (-14, -11)), ("FR", (14, -11)), ("RL", (-14, 11)), ("RR", (14, 11))):
        fill = WHITE if c in (corners or ()) else BG
        out.append((cx + (dx - 4) * k, cy + (dy - 7) * k, cx + (dx + 4) * k, cy + (dy + 7) * k, fill, WHITE))
    return out


def draw(canvas, lay: dict, fonts: dict | None = None) -> None:
    """Draw layout() on a tkinter Canvas (cleared first)."""
    fonts = fonts or FONTS
    canvas.delete("all")
    w, h = lay["width"], max(lay["height"], 120)
    canvas.configure(scrollregion=(0, 0, w, h), background=BG)
    canvas.create_rectangle(0, 0, w, h, fill=BG, outline=BG)
    if lay.get("title"):
        canvas.create_text(20, 22, text=lay["title"], fill=WHITE, font=fonts["title"], anchor="w")
    if lay.get("sub"):
        canvas.create_text(20, 48, text=lay["sub"], fill=MUTED, font=fonts["sub"], anchor="w")
    for r in lay["rows"]:
        y = r["y"]
        for (t, f, c), dy in zip(r["right"], RIGHT_DY):
            canvas.create_text(w - 20, y + dy, text=t, fill=c, font=fonts[f], anchor="e")
        if r["same"]:
            canvas.create_text(lay["x0"], y, text=r["same"], fill=MUTED, font=fonts["sub"], anchor="w")
            continue
        for xa, xb, c in r["segments"]:
            canvas.create_line(xa, y, xb, y, fill=c, width=4)
        if r["segments"]:                                # the flag at the end of the line: a small chequer
            fx = r["segments"][-1][1] + 4
            for i in range(4):
                for j in range(3):
                    canvas.create_rectangle(fx + i * 5, y - 14 + j * 5, fx + i * 5 + 5, y - 9 + j * 5,
                                            fill=WHITE if (i + j) % 2 == 0 else BG, outline="")
            canvas.create_line(fx, y - 14, fx, y + 6, fill=WHITE, width=2)
        for s in r["stops"]:
            if s["window"]:
                canvas.create_rectangle(s["window"][0], y - 6, max(s["window"][1], s["window"][0] + 2), y + 6,
                                        fill=blend(r["colour"]), outline="")
        for s in r["stops"]:
            canvas.create_oval(s["x"] - RADIUS, y - RADIUS, s["x"] + RADIUS, y + RADIUS, fill=BG, outline=r["colour"],
                               width=3)
            for i, (a, b, c, d, fill, edge) in enumerate(car_rects(s["x"], y, s["corners"], 1.15)):
                canvas.create_rectangle(a, b, c, d, fill=fill, outline=edge, width=1 if i == 0 else 1.5)
        for t in r["texts"]:
            canvas.create_text(t["x"], t["y"], text=t["text"], fill=t["colour"], font=fonts[t["font"]],
                               anchor=t["anchor"])
        ry = r["reason_y"]
        for line in r["reasons"]:
            canvas.create_text(lay["x0"], ry, text=line, fill=RED, font=fonts["reason"], anchor="w")
            ry += 22


def headline(race: dict | None, row: dict | None) -> tuple[str, str]:
    """The strategy lines' title and the words on its right: ("ELMS SUPER 60 · SPA-FRANCORCHAMPS |
    POSSIBLE RACE STRATEGIES", "McLaren 720S GT3")."""
    name = (race or {}).get("name") or "Race"
    track = (row or {}).get("track") or ""
    head = name if not track or schedule._fold(track) in schedule._fold(name) else f"{name} · {track}"
    return f"{head.upper()} | POSSIBLE RACE STRATEGIES", (row or {}).get("car") or ""


# -- the window --------------------------------------------------------------------------------------

class _Jobs:
    """Work off the window's thread: run(tag, work, done) runs work() on a worker thread and then
    done(result, error) on the window's thread (read from a queue with after()). Only the last job
    of each tag is answered; nothing is answered once closed."""

    def __init__(self, widget, every_ms: int = 60):
        self.widget, self.every = widget, every_ms
        self.q: queue.Queue = queue.Queue()
        self.seq: dict = {}
        self.busy: set = set()
        self.closed = False
        self.after_id = widget.after(every_ms, self._tick)

    def run(self, tag: str, work, done) -> None:
        self.seq[tag] = n = self.seq.get(tag, 0) + 1
        self.busy.add(tag)

        def go():
            try:
                got, err = work(), None
            except Exception as exc:                   # noqa: BLE001 - said in the window, never lost
                got, err = None, exc
            self.q.put((tag, n, got, err, done))
        threading.Thread(target=go, daemon=True, name=f"brief-{tag}").start()

    def _tick(self) -> None:
        if self.closed:
            return
        while True:
            try:
                tag, n, got, err, done = self.q.get_nowait()
            except queue.Empty:
                break
            if n != self.seq.get(tag):
                continue
            self.busy.discard(tag)
            try:
                done(got, err)
            except Exception:                           # noqa: BLE001 - the dialog carries on
                pass
        self.after_id = self.widget.after(self.every, self._tick)

    def close(self) -> None:
        self.closed = True
        try:
            self.widget.after_cancel(self.after_id)
        except Exception:                               # noqa: BLE001 - the widget may be gone already
            pass


def fit_size(screen_w, screen_h) -> tuple[int, int]:
    """The dialog's size on a screen: SIZE, made smaller to leave room for the taskbar and the
    title bar, never under MIN_SIZE."""
    try:
        w, h = int(screen_w) - 40, int(screen_h) - 100
    except (TypeError, ValueError):
        return SIZE
    return max(MIN_SIZE[0], min(SIZE[0], w)), max(MIN_SIZE[1], min(SIZE[1], h))


def _number(text):
    try:
        x = float(str(text).strip().replace(",", "."))
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def open_dialog(root, *, folder, tyre_sets=None, gate=None, opener=None, modal: bool = True, claude=None,
                game=None):
    """Open the Race Day Brief over the start window `root`. `folder`: the logs folder (the car
    book is read from it, the calendar copy and the saved plans kept in it); `tyre_sets()`: the
    start window's Tyre sets box now (its text; 0 or blank is no limit); `gate()`: is a game
    running (the updater's own check when None; the calendar is never fetched then); `opener`:
    opens the Race info page (the browser when None); `claude()`: the Claude link for "Ask Bernie
    to check these plans" (a strategist.Strategist), or None when the start window's "Ask Claude to
    pick between the plans" tick is off; called on a worker thread, only when that button is
    pressed (None: no link); `game()`: the session Le Mans Ultimate has loaded and its rules
    (lmu_source.live_session_rules when None: shared memory read, then one GET of the web API),
    called on a worker thread as step 2 opens for a Le Mans Ultimate row. Returns the dialog (a
    Toplevel)."""
    return BriefDialog(root, folder=folder, tyre_sets=tyre_sets, gate=gate, opener=opener, modal=modal,
                       claude=claude, game=game).top


class BriefDialog:
    """The Race Day Brief's window. Its state: the practice row picked, the race, the race rules and
    their sources, the plans worked out, and the Draft being changed."""

    def __init__(self, root, *, folder, tyre_sets=None, gate=None, opener=None, modal=True, claude=None,
                 game=None):
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk = tk, ttk
        self.folder = Path(folder) if folder is not None else None
        self.tyre_sets = tyre_sets or (lambda: "")
        self.gate, self.opener = gate, opener
        if game is None:
            from . import lmu_source
            game = lmu_source.live_session_rules
        self.read_game = game                           # the game's session and its rules (game_rules)
        self.game = None                                # ... for the row picked: None with no game there
        self.forecast = None                            # ... and its race forecast (game_forecast), or None
        self._typed = False                             # a rules box changed since the rules were filled
        self.claude = claude                            # the Claude link, made when first needed (check_link)
        self._link = None
        self.checked = None                             # Bernie's check of the plans shown (claudecheck.check_plans)
        self.rows: list = []
        self.book_words = ""
        self.row = None
        self.cache = None
        self.cal = {"races": [], "words": "", "age": ""}
        self.race = None
        self.prefilled = None
        self.offline = False
        self.rules = self.sources = None
        self.result = None
        self.draft: Draft | None = None
        self.saved: list = []
        self.saved_words = ""
        self.saved_state = "none"
        self.step = 0
        top = self.top = tk.Toplevel(root)
        top.title(TITLE)
        top.geometry("{}x{}".format(*fit_size(top.winfo_screenwidth(), top.winfo_screenheight())))
        top.minsize(*MIN_SIZE)
        top.resizable(True, True)
        if modal:
            try:
                top.transient(root)
            except tk.TclError:
                pass
        self._styles()
        self.jobs = _Jobs(top)
        top.protocol("WM_DELETE_WINDOW", self.close)
        top.bind("<Escape>", lambda _e: self.close())
        top.race_day_brief = self                       # (the tests find it here)

        head = ttk.Frame(top, padding=(18, 12, 18, 4))
        head.pack(fill="x")
        ttk.Label(head, text="RACE DAY BRIEF", style="BriefHead.TLabel").pack(side="left")
        self.step_label = ttk.Label(head, text="", style="BriefStep.TLabel")
        self.step_label.pack(side="right")
        self.sub = ttk.Label(top, text="", style="BriefSub.TLabel", padding=(18, 0, 18, 6))
        self.sub.pack(fill="x")
        ttk.Separator(top).pack(fill="x")
        foot = ttk.Frame(top, padding=(18, 8, 18, 12))
        foot.pack(side="bottom", fill="x")
        ttk.Separator(top).pack(side="bottom", fill="x")
        self.msg = ttk.Label(foot, text="", style="BriefRed.TLabel", wraplength=640, justify="left")
        self.msg.pack(side="left", fill="x", expand=True)
        self.next_btn = ttk.Button(foot, text="Next >", style="BriefPri.TButton", command=self.next)
        self.next_btn.pack(side="right")
        self.back_btn = ttk.Button(foot, text="< Back", style="Brief.TButton", command=self.back)
        self.back_btn.pack(side="right", padx=8)
        self.close_btn = ttk.Button(foot, text="Close", style="Brief.TButton", command=self.close)
        self.close_btn.pack(side="right", padx=(0, 8))
        self.body = ttk.Frame(top, padding=(18, 10, 18, 4))
        self.body.pack(fill="both", expand=True)
        self.pages = [self._page_practice(), self._page_race(), self._page_plans(), self._page_save()]
        self.show(0)
        self.load_practice()
        self.load_saved()
        if modal:
            try:
                top.grab_set()
            except tk.TclError:                          # (a window not shown yet cannot take it)
                pass

    # -- looks -------------------------------------------------------------------------------------
    def _styles(self) -> None:
        st = self.ttk.Style(self.top)
        base = ("Segoe UI", 13)
        st.configure("Brief.TLabel", font=base)
        st.configure("BriefHead.TLabel", font=("Segoe UI", 22, "bold"))
        st.configure("BriefStep.TLabel", font=("Segoe UI", 16, "bold"), foreground="#1f5f99")
        st.configure("BriefSub.TLabel", font=("Segoe UI", 14, "bold"))
        st.configure("BriefH2.TLabel", font=("Segoe UI", 16, "bold"))
        st.configure("BriefMuted.TLabel", font=("Segoe UI", 12), foreground="#555555")
        st.configure("BriefWet.TLabel", font=("Segoe UI", 12), foreground=WET_ON_GREY)
        st.configure("BriefRed.TLabel", font=("Segoe UI", 13, "bold"), foreground="#c62828")
        st.configure("BriefAmber.TLabel", font=("Segoe UI", 13, "bold"), foreground="#b35c00")
        st.configure("BriefOk.TLabel", font=("Segoe UI", 13, "bold"), foreground="#1a7f37")
        # A practice session done (step 1): big and green, as Main shows it.
        st.configure("BriefDone.TLabel", font=("Segoe UI", 16, "bold"), foreground="#1a7f37")
        st.configure("Brief.TButton", font=("Segoe UI", 13), padding=(14, 6))
        st.configure("BriefPri.TButton", font=("Segoe UI", 14, "bold"), padding=(18, 8))
        st.configure("BriefSmall.TButton", font=("Segoe UI", 14, "bold"), padding=(6, 2))
        st.configure("Brief.TCheckbutton", font=base)
        st.configure("BriefBig.TCheckbutton", font=("Segoe UI", 13, "bold"))
        st.configure("Brief.TRadiobutton", font=base)
        st.configure("Brief.Treeview", font=base, rowheight=32)
        st.configure("Brief.Treeview.Heading", font=("Segoe UI", 12, "bold"))
        st.configure("Brief.TLabelframe.Label", font=("Segoe UI", 13, "bold"))

    def _tree(self, parent, columns, heights=6):
        ttk = self.ttk
        frame = ttk.Frame(parent)
        tree = ttk.Treeview(frame, columns=[c for c, _, _ in columns], show="headings", height=heights,
                            style="Brief.Treeview", selectmode="browse")
        for c, words, width in columns:
            tree.heading(c, text=words, anchor="w")
            tree.column(c, width=width, anchor="w", stretch=c == columns[0][0] or width >= 300)
        bar = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        tree.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        tree.tag_configure("need", foreground="#c62828")
        tree.tag_configure("part", foreground="#b35c00")
        return frame, tree

    def say(self, words: str, colour: str = "red") -> None:
        style = {"red": "BriefRed.TLabel", "ok": "BriefOk.TLabel", "amber": "BriefAmber.TLabel"}.get(colour)
        self.msg.config(text=words or "", style=style or "BriefRed.TLabel")

    # -- the steps ---------------------------------------------------------------------------------
    def show(self, step: int) -> None:
        for p in self.pages:
            p.pack_forget()
        self.step = step
        self.pages[step].pack(fill="both", expand=True)
        self.step_label.config(text=f"Step {step + 1} of 4: {STEPS[step]}")
        self.back_btn.state(["disabled"] if step == 0 else ["!disabled"])
        self.next_btn.config(text="Next >")
        self.l_btns.pack_forget()
        if step == 2:
            self.l_btns.pack(side="right", padx=(8, 0), before=self.back_btn)
        if step >= 2:                                   # (a plan is picked, then saved, with its own buttons)
            self.next_btn.pack_forget()
        elif not self.next_btn.winfo_manager():
            self.next_btn.pack(side="right", before=self.back_btn)
        self.say("")
        self._show_sub()

    def _show_sub(self) -> None:
        bits = []
        if self.row:
            bits.append(f"{self.row.get('track')} - {self.row.get('car')} ({self.row.get('cls') or '?'}) · "
                        f"{KIND_WORDS.get(self.row.get('kind'), 'Dry')}")
        if self.race and self.step >= 1:
            bits.append(self.race.get("name") or "")
        self.sub.config(text="   |   ".join(b for b in bits if b))

    def next(self) -> None:
        if self.step == 0:
            row = self.selected_row()
            if row is None or not row.get("can_plan"):
                self.say(schedule.need_words(row["track"], row["car"]) if row else PICK_ROW_WORDS)
                return
            if row is not self.row:
                self.row = row
                self.race = self.prefilled = self.rules = self.sources = None
                self.offline = False
            self.enter_race()
            self.show(1)
        elif self.step == 1:
            self.finish_race()
        elif self.step == 2:
            self.say("Pick a plan: press Use Plan A, B or C.", "amber")

    def back(self) -> None:
        if self.step == 3 and self.result is None:
            self.enter_race()
            self.show(1)
        elif self.step > 0:
            if self.step == 2:
                self.enter_race()
            self.show(self.step - 1)

    def close(self) -> None:
        self.jobs.close()
        try:
            self.top.grab_release()
        except self.tk.TclError:
            pass
        try:
            self.top.destroy()
        except self.tk.TclError:
            pass

    # -- step 1: the practice data -----------------------------------------------------------------
    def _page_practice(self):
        ttk = self.ttk
        page = ttk.Frame(self.body)
        ttk.Label(page, text="Load your practice data", style="BriefH2.TLabel").pack(anchor="w")
        frame, self.p_tree = self._tree(page, (("what", "Track · car · conditions", 430), ("s60", "60 min", 130),
                                               ("s90", "90 min", 130), ("temp", "Track", 100),
                                               ("status", "", 420)), heights=7)
        frame.pack(fill="both", expand=True, pady=(6, 4))
        self.p_tree.bind("<<TreeviewSelect>>", lambda _e: self.show_row())
        self.p_tree.bind("<Double-1>", lambda _e: self.next())
        # The selected row's sessions done, big and green; below it what is still to do and the rest.
        self.p_done = ttk.Label(page, text="", style="BriefDone.TLabel", wraplength=1100, justify="left")
        self.p_done.pack(anchor="w")
        self.p_detail = ttk.Label(page, text="", style="Brief.TLabel", wraplength=1100, justify="left")
        self.p_detail.pack(anchor="w")
        self.p_words = ttk.Label(page, text=MEASURED_WORDS, style="BriefMuted.TLabel", wraplength=1100, justify="left")
        self.p_words.pack(anchor="w", pady=(2, 8))
        self._saved_panel(page, "p").pack(fill="x")
        return page

    def load_practice(self) -> None:
        self.p_words.config(text="Reading your practice data...")
        self.jobs.run("practice", lambda: practice(self.folder), self.got_practice)

    def got_practice(self, got, err) -> None:
        if err is not None or not isinstance(got, dict):
            self.rows, self.book_words = [], BOOK_WORDS["unreadable"]
        else:
            self.rows, self.book_words = got["rows"], got["words"]
        tree = self.p_tree
        tree.delete(*tree.get_children())
        first = None
        for i, r in enumerate(self.rows):
            v = practice_lines(r)
            tree.insert("", "end", iid=str(i), values=(v["title"], v["s60"], v["s90"], v["temp"], v["status"]),
                        tags=(v["level"],) if v["level"] else ())
            if first is None and r.get("can_plan"):
                first = str(i)
        if first is not None:
            tree.selection_set(first)
            tree.see(first)
        self.p_words.config(text=self.book_words or MEASURED_WORDS)
        self.show_row()

    def selected_row(self) -> dict | None:
        sel = self.p_tree.selection()
        if not sel:
            return None
        try:
            return self.rows[int(sel[0])]
        except (ValueError, IndexError):
            return None

    def show_row(self) -> None:
        row = self.selected_row()
        if row is None:
            self.p_done.config(text="")
            self.p_detail.config(text="")
            return
        v = practice_lines(row)
        self.p_done.config(text=v["done"])
        bits = [v["wear"]] + ([v["tyres"]] if v["tyres"] else [])
        if v["level"] == "need":
            bits = [schedule.need_words(row.get("track"), row.get("car"))]
        elif v["level"] == "part":
            bits.insert(0, v["status"])
        self.p_detail.config(text="   ".join(bits))

    # -- the saved plans (step 1 and step 4) --------------------------------------------------------
    def _saved_panel(self, parent, key: str):
        ttk = self.ttk
        box = ttk.LabelFrame(parent, text="Saved plans", style="Brief.TLabelframe", padding=(8, 4))
        frame, tree = self._tree(box, (("name", "Name", 330), ("where", "Track · car", 280),
                                       ("summary", "Plan", 330), ("saved", "Saved", 150)), heights=4)
        frame.pack(fill="both", expand=True)
        row = ttk.Frame(box)
        row.pack(fill="x", pady=(6, 0))
        ttk.Button(row, text="Open", style="Brief.TButton", command=lambda: self.open_saved(tree)).pack(side="left")
        ttk.Button(row, text="Delete", style="Brief.TButton",
                   command=lambda: self.delete_saved(tree)).pack(side="left", padx=8)
        words = ttk.Label(row, text="", style="BriefMuted.TLabel", wraplength=560, justify="left")
        words.pack(side="left", padx=8)
        aside = ttk.Button(row, text="Put the damaged file aside", style="Brief.TButton", command=self.put_aside)
        tree.bind("<Double-1>", lambda _e: self.open_saved(tree))
        setattr(self, f"{key}_saved", (tree, words, aside))
        return box

    def load_saved(self) -> None:
        self.jobs.run("saved", lambda: savedplans.read(self.folder), self.got_saved)

    def got_saved(self, got, err) -> None:
        plans, state = got if err is None and got else ([], "unreadable")
        self.saved, self.saved_state = plans, state
        self.saved_words = savedplans.STATUS_WORDS.get(state, "")
        for key in ("p", "s"):
            tree, words, aside = getattr(self, f"{key}_saved")
            tree.delete(*tree.get_children())
            for p in plans:
                v = saved_line(p)
                tree.insert("", "end", iid=p["id"], values=(v["name"], v["where"], v["summary"], v["saved"]))
            words.config(text=self.saved_words)
            if state in ("damaged", "toobig"):
                aside.pack(side="right")
            else:
                aside.pack_forget()
        self._save_state()

    def _picked_saved(self, tree) -> dict | None:
        sel = tree.selection()
        return next((p for p in self.saved if sel and p["id"] == sel[0]), None)

    def open_saved(self, tree) -> None:
        plan = self._picked_saved(tree)
        if plan is None:
            self.say("Pick a saved plan first.", "amber")
            return
        draft, why = draft_from_saved(plan, self.rows)
        if draft is None:
            self.say(why)
            return
        self.row, self.race = draft.row, draft.race
        self.offline = draft.race.get("from") == "offline"
        self.rules, self.sources = draft.rules, draft.sources
        self.prefilled = {"rules": draft.rules, "sources": draft.sources} if not self.offline else None
        self.result = None
        self.start_draft(draft)
        self.say(f"Opened: {plan['name']}. Change it, then Save (or Save as new).", "ok")

    def delete_saved(self, tree) -> None:
        from tkinter import messagebox
        plan = self._picked_saved(tree)
        if plan is None:
            self.say("Pick a saved plan first.", "amber")
            return
        if not messagebox.askyesno("Delete the plan", f"Delete the saved plan {plan['name']}? It cannot be undone.",
                                   parent=self.top):
            return
        pid = plan["id"]

        def done(got, err):
            ok, words = got if err is None and got else (False, "The plan could not be deleted.")
            if ok and self.draft is not None and self.draft.plan_id == pid:
                self.draft.plan_id = None               # (saving it now makes a new plan)
            self.say(words, "ok" if ok else "red")
            self.load_saved()
        self.jobs.run("delete", lambda: savedplans.delete(self.folder, pid), done)

    def put_aside(self) -> None:
        from tkinter import messagebox
        if not messagebox.askyesno("Saved plans", "Put the damaged saved plans file aside (it is renamed, "
                                   "not deleted) and start a new one?", parent=self.top):
            return

        def done(got, err):
            ok, words = got if err is None and got else (False, "The file could not be put aside.")
            self.say(words, "ok" if ok else "red")
            self.load_saved()
        self.jobs.run("aside", lambda: savedplans.put_aside(self.folder), done)

    # -- step 2: the race and its rules ------------------------------------------------------------
    def _page_race(self):
        tk, ttk = self.tk, self.ttk
        page = ttk.Frame(self.body)
        # The calendar
        self.r_cal = ttk.Frame(page)
        frame, self.r_tree = self._tree(self.r_cal, (("when", "Next start (your time)", 400), ("name", "Race", 260),
                                                     ("type", "", 100), ("detail", "", 400)), heights=5)
        frame.pack(fill="both", expand=True)
        self.r_tree.bind("<<TreeviewSelect>>", lambda _e: self.pick_race())
        self.r_note = ttk.Label(self.r_cal, text="", style="BriefMuted.TLabel", wraplength=1100, justify="left")
        self.r_note.pack(anchor="w", pady=(2, 0))
        # The offline / private race: its own boxes (the rules are the panel below)
        self.r_off = ttk.Frame(page)
        ttk.Label(self.r_off, text="Offline / private race", style="BriefH2.TLabel").grid(
            row=0, column=0, columnspan=4, sticky="w")
        self.o_vars = {k: tk.StringVar() for k in ("name", "track", "car", "start")}
        ttk.Label(self.r_off, text="Name", style="Brief.TLabel").grid(row=1, column=0, sticky="w", pady=3)
        ttk.Entry(self.r_off, textvariable=self.o_vars["name"], width=44, font=("Segoe UI", 13)).grid(
            row=1, column=1, columnspan=3, sticky="w")
        ttk.Label(self.r_off, text="Track", style="Brief.TLabel").grid(row=2, column=0, sticky="w", pady=3)
        self.o_track = ttk.Combobox(self.r_off, textvariable=self.o_vars["track"], state="readonly", width=30,
                                    font=("Segoe UI", 13))
        self.o_track.grid(row=2, column=1, sticky="w")
        self.o_track.bind("<<ComboboxSelected>>", lambda _e: self.offline_cars())
        ttk.Label(self.r_off, text="Car", style="Brief.TLabel").grid(row=2, column=2, sticky="w", padx=(18, 6))
        self.o_car = ttk.Combobox(self.r_off, textvariable=self.o_vars["car"], state="readonly", width=34,
                                  font=("Segoe UI", 13))
        self.o_car.grid(row=2, column=3, sticky="w")
        self.o_car.bind("<<ComboboxSelected>>", lambda _e: self.offline_car())
        ttk.Label(self.r_off, text="Start time", style="Brief.TLabel").grid(row=3, column=0, sticky="w", pady=3)
        ttk.Entry(self.r_off, textvariable=self.o_vars["start"], width=18, font=("Segoe UI", 13)).grid(
            row=3, column=1, sticky="w")
        ttk.Label(self.r_off, text="optional, your time: 2026-12-26 14:00", style="BriefMuted.TLabel").grid(
            row=3, column=2, columnspan=2, sticky="w", padx=(18, 0))
        self.o_words = ttk.Label(self.r_off, text="", style="BriefRed.TLabel", wraplength=1100, justify="left")
        self.o_words.grid(row=4, column=0, columnspan=4, sticky="w")
        # The buttons and the calendar's age
        self.r_btns = ttk.Frame(page)
        self.r_refresh = ttk.Button(self.r_btns, text="Refresh", style="Brief.TButton", command=self.refresh)
        self.r_refresh.pack(side="left")
        self.r_info = ttk.Button(self.r_btns, text="Race info", style="Brief.TButton", command=self.race_info)
        self.r_info.pack(side="left", padx=8)
        self.r_mode = ttk.Button(self.r_btns, text="Offline / private race", style="BriefPri.TButton",
                                 command=self.toggle_offline)
        self.r_mode.pack(side="left")
        self.r_age = ttk.Label(self.r_btns, text="", style="BriefMuted.TLabel", wraplength=560, justify="left")
        self.r_age.pack(side="left", padx=12)
        # The race rules
        rf = ttk.LabelFrame(page, text="RACE RULES", style="Brief.TLabelframe", padding=(10, 4))
        self.rules_box = rf
        self.b_vars = {k: tk.StringVar() for k in ("minutes", "laps", "tyre_sets", "dry_tyre", "wear_x", "fuel_x",
                                                    "formation_laps")}
        self.b_wets = tk.BooleanVar(value=True)
        self.b_len = tk.StringVar(value="minutes")
        self.b_from = {}
        ttk.Label(rf, text="FROM", style="BriefMuted.TLabel").grid(row=0, column=2, sticky="w", padx=(16, 0))
        for i, (key, words) in enumerate(RULE_ROWS, start=1):
            ttk.Label(rf, text=words, style="Brief.TLabel").grid(row=i, column=0, sticky="w", pady=1, padx=(0, 10))
            cell = ttk.Frame(rf)
            cell.grid(row=i, column=1, sticky="w")
            if key == "length":
                ttk.Radiobutton(cell, text="minutes", value="minutes", variable=self.b_len, style="Brief.TRadiobutton",
                                command=self._length_boxes).pack(side="left")
                self.b_min = ttk.Entry(cell, textvariable=self.b_vars["minutes"], width=6, font=("Segoe UI", 13))
                self.b_min.pack(side="left", padx=(4, 14))
                ttk.Radiobutton(cell, text="laps", value="laps", variable=self.b_len, style="Brief.TRadiobutton",
                                command=self._length_boxes).pack(side="left")
                self.b_laps = ttk.Entry(cell, textvariable=self.b_vars["laps"], width=6, font=("Segoe UI", 13))
                self.b_laps.pack(side="left", padx=4)
            elif key == "dry_tyre":
                self.b_dry = ttk.Combobox(cell, textvariable=self.b_vars["dry_tyre"], state="readonly", width=12,
                                          font=("Segoe UI", 13))
                self.b_dry.pack(side="left")
            elif key == "wets":
                ttk.Checkbutton(cell, text="the car's wets may be used", variable=self.b_wets,
                                style="Brief.TCheckbutton").pack(side="left")
            else:
                ttk.Entry(cell, textvariable=self.b_vars[key], width=6, font=("Segoe UI", 13)).pack(side="left")
                hint = {"tyre_sets": "blank = no limit (the dry sets, the one you start on too)",
                        "wear_x": "the race's own (1 = normal)", "fuel_x": "the race's own (1 = normal)",
                        "formation_laps": "0 to 5"}.get(key, "")
                ttk.Label(cell, text=hint, style="BriefMuted.TLabel").pack(side="left", padx=8)
            self.b_from[key] = ttk.Label(rf, text="", style="BriefMuted.TLabel")
            self.b_from[key].grid(row=i, column=2, sticky="w", padx=(16, 0))
        self.b_notes = ttk.Label(rf, text="", style="BriefMuted.TLabel", wraplength=1080, justify="left")
        self.b_notes.grid(row=len(RULE_ROWS) + 1, column=0, columnspan=3, sticky="w", pady=(2, 0))
        self.b_tick = tk.BooleanVar(value=False)
        ttk.Checkbutton(rf, text=CHECKED_WORDS, variable=self.b_tick, style="BriefBig.TCheckbutton").grid(
            row=len(RULE_ROWS) + 2, column=0, columnspan=3, sticky="w", pady=(4, 2))
        for k, var in self.b_vars.items():
            var.trace_add("write", lambda *_, key=k: self._mark_typed(key))
        self.b_wets.trace_add("write", lambda *_: self._mark_typed("wets"))
        self.b_len.trace_add("write", lambda *_: self._mark_typed("len"))
        self.r_cal.pack(fill="both", expand=True)
        self.r_btns.pack(fill="x", pady=(6, 6))
        rf.pack(fill="x")
        return page

    def _length_boxes(self) -> None:
        on, off = (self.b_min, self.b_laps) if self.b_len.get() == "minutes" else (self.b_laps, self.b_min)
        on.state(["!disabled"])
        off.state(["disabled"])

    def _fill_rules(self, rules: dict | None, sources: dict | None, notes=()) -> None:
        boxes = rule_boxes(rules)
        self._filling = True
        try:
            for k, var in self.b_vars.items():
                var.set(boxes[k])
            self.b_wets.set(boxes["wets"])
            self.b_len.set("laps" if boxes["laps"] and not boxes["minutes"] else "minutes")
        finally:
            self._filling = False
        self._length_boxes()
        entry = (self.row or {}).get("entry")
        self.b_dry.config(values=dry_choices(entry))
        for k, label in self.b_from.items():
            label.config(text=source_words((sources or {}).get(k)) if sources else "you")
        self.b_notes.config(text="  ".join(n for n in notes if n))
        self.b_tick.set(False)
        self._typed = False

    def _mark_typed(self, box: str | None = None) -> None:
        if getattr(self, "_filling", False):
            return
        self._typed = True
        self.b_tick.set(False)                          # (a rule changed: check them again)
        label = self.b_from.get(box_rule(box)) if box else None
        if label is not None:
            label.config(text=source_words("typed"))    # (a rule you change is yours from now on)

    def _boxes(self) -> dict:
        got = {k: v.get() for k, v in self.b_vars.items()}
        got["wets"] = bool(self.b_wets.get())
        if self.b_len.get() == "minutes":
            got["laps"] = ""
        else:
            got["minutes"] = ""
        return got

    def enter_race(self) -> None:
        """Step 2 as it was left, or afresh for a new practice row."""
        self.r_age.config(text="")
        self._race_mode()
        self.load_game()
        if self.offline:
            self.offline_fill()
        else:
            self.show_calendar()
            self.load_calendar()
        if self.rules is not None:
            notes = (self.race or {}).get("notes") or (self.prefilled or {}).get("notes") or []
            self._fill_rules(self.rules, self.sources, notes)
        elif not self.offline:
            self._fill_rules(None, None)
            self.b_notes.config(text=PICK_RACE_WORDS)

    def _race_mode(self) -> None:
        if self.offline:
            self.r_cal.pack_forget()
            self.r_off.pack(fill="x", before=self.r_btns)
            self.r_mode.config(text="Back to the calendar")
            self.r_refresh.state(["disabled"])
            self.r_info.state(["disabled"])
        else:
            self.r_off.pack_forget()
            self.r_cal.pack(fill="both", expand=True, before=self.r_btns)
            self.r_mode.config(text="Offline / private race")
            self.r_refresh.state(["!disabled"] if (self.row or {}).get("game") == "lmu" else ["disabled"])
            self.r_info.state(["!disabled"] if schedule.info_url(self.race) else ["disabled"])

    def toggle_offline(self) -> None:
        self.offline = not self.offline
        self.race = self.prefilled = self.rules = self.sources = None
        self.say("")
        self._race_mode()
        if self.offline:
            self.offline_fill()
        else:
            self.show_calendar()
            self._fill_rules(None, None)
            self.b_notes.config(text=PICK_RACE_WORDS)
        self._show_sub()

    def load_game(self) -> None:
        """The game's session rules for the row picked (game_rules), asked on a worker thread for a
        Le Mans Ultimate row: with no game nothing comes back and the rules are filled as ever."""
        self.game = self.forecast = None
        row = self.row
        if (row or {}).get("game") != "lmu":
            return
        read = self.read_game

        def ask():
            live = read()
            return game_rules(row, live), game_forecast(row, live)
        self.jobs.run("game", ask, lambda got, err: self.got_live(row, got, err))

    def got_live(self, row, got, err) -> None:
        """The game's session came back (load_game): its race forecast kept for the row it was asked
        for, then its rules as got_game takes them."""
        rules, forecast = got if isinstance(got, tuple) and len(got) == 2 else (None, None)
        if err is None and row is self.row:
            self.forecast = forecast
        self.got_game(row, rules, err)

    def got_game(self, row, got, err) -> None:
        """The game's rules came back: kept for the row they were asked for, and the rules boxes
        filled again with them only while they are still the prefilled ones: nothing typed in them,
        the tick not ticked and the rules not taken on with Next (the driver's own always stay)."""
        if err is not None or got is None or row is not self.row:
            return
        self.game = got
        if self._typed or self.b_tick.get():
            return
        if self.offline:
            if (self.race or {}).get("from") != "offline":
                self.offline_rules()                    # (the rules only: the name, track and start stay)
        elif self.race is not None and not self.race.get("from") and not self.race.get("saved") \
                and self.prefilled is not None and self.rules is self.prefilled.get("rules"):
            self._prefill(self.race, self.prefilled.get("text_notes") or [])

    def _prefill(self, race: dict, text_notes: list) -> None:
        """A calendar race's rules prefilled (schedule.race_rules, with the game's when it gave them)."""
        self.prefilled = schedule.race_rules(race, (self.row or {}).get("entry"), _number(self.tyre_sets()),
                                             game=self.game)
        self.rules, self.sources = self.prefilled["rules"], self.prefilled["sources"]
        self.prefilled["notes"] = list(text_notes) + self.prefilled["notes"]
        self.prefilled["text_notes"] = list(text_notes)
        self._fill_rules(self.rules, self.sources, self.prefilled["notes"])

    def load_calendar(self) -> None:
        if (self.row or {}).get("game") != "lmu":
            self.cache = None
            self.show_calendar()
            return
        self.jobs.run("calendar", lambda: schedule.load(self.folder), self.got_cache)

    def got_cache(self, got, err) -> None:
        self.cache = got if err is None else None
        self.show_calendar()

    def refresh(self) -> None:
        self.r_refresh.state(["disabled"])
        self.r_age.config(text="Fetching the calendar...")
        self.jobs.run("refresh", lambda: schedule.refresh(self.folder, gate=self.gate), self.got_refresh)

    def got_refresh(self, got, err) -> None:
        self.r_refresh.state(["!disabled"])
        if err is not None or not got:
            self.say("Could not fetch the calendar.")
            return
        cache, words = got
        self.cache = cache
        self.show_calendar()
        self.say(words, "ok" if words.startswith(("Calendar fetched", "The calendar has not")) else "amber")

    def show_calendar(self) -> None:
        self.cal = calendar(self.cache, self.row)
        tree = self.r_tree
        tree.delete(*tree.get_children())
        picked = None
        for i, r in enumerate(self.cal["races"]):
            t = r["text"]
            tree.insert("", "end", iid=str(i), values=(t["when"], t["name"], t["type"], t["detail"]))
            if self.race and not self.race.get("from") and r["race"].get("id") == self.race.get("id"):
                picked = str(i)
        if picked is not None:
            self._picking = True
            tree.selection_set(picked)
            tree.see(picked)
            self._picking = False
        self.r_age.config(text=self.cal["age"])
        note = self.cal["words"]
        if self.race and not self.race.get("from") and picked is None and self.race.get("saved"):
            note = f"Saved race: {self.race.get('name')} (not on the calendar now). " + (note or "")
        self.r_note.config(text=note)

    def pick_race(self) -> None:
        if getattr(self, "_picking", False):
            return
        sel = self.r_tree.selection()
        if not sel:
            return
        try:
            got = self.cal["races"][int(sel[0])]
        except (ValueError, IndexError):
            return
        race, text = got["race"], got["text"]
        if self.offline or (self.race is not None and self.rules is not None and not self.race.get("from")
                            and race.get("id") == self.race.get("id")):
            return                                      # (the list picking it again: the rules typed stay)
        self.race = race
        self._prefill(race, text["notes"])
        self.r_note.config(text="  ".join([x for x in (text.get("info"),) if x] + text["notes"]))
        self.r_info.state(["!disabled"] if schedule.info_url(race) else ["disabled"])
        self._show_sub()

    def race_info(self) -> None:
        if not schedule.open_info(self.race, self.opener):
            self.say("This race has no Race info page.", "amber")
        else:
            self.say(schedule.INFO_WORDS, "ok")

    def offline_fill(self) -> None:
        """The offline boxes: the practised tracks and cars, prefilled from step 1's row."""
        rows = [r for r in self.rows if r.get("game") == (self.row or {}).get("game")]
        self.o_choices = schedule.offline_choices(rows)
        self.o_track.config(values=[t["track"] for t in self.o_choices])
        race = self.race if (self.race or {}).get("from") == "offline" else None
        self.o_vars["name"].set((race or {}).get("name") or "")
        self.o_vars["track"].set((race or self.row or {}).get("track") or "")
        start = (race or {}).get("start")
        self.o_vars["start"].set(_local_box(start) if start else "")
        self.offline_cars(keep=(race or self.row or {}).get("car"))
        self.offline_rules()
        self.o_words.config(text="")

    def offline_rules(self) -> None:
        """The offline race's rules boxes: a saved offline race's own, else prefilled as for a calendar
        race (with the game's session rules when it gave them: got_game)."""
        race = self.race if (self.race or {}).get("from") == "offline" else None
        rules, sources = (race or {}).get("rules"), (race or {}).get("sources")
        if rules is None:
            # Prefilled as for a calendar race (the tyre sets from the start window, the tyres from
            # the practice data, the rest defaults), the length yours to type.
            pre = schedule.race_rules(None, (self.row or {}).get("entry"), _number(self.tyre_sets()),
                                      game=self.game)
            rules, sources = pre["rules"], dict(pre["sources"])
            if sources.get("length") != "game":
                sources["length"] = "typed"
            notes = [n for n in pre["notes"] if n != schedule.NO_TYRE_RULES_WORDS]
        else:
            notes = [raceday.MULT_WORDS]
        sources = sources if isinstance(sources, dict) else {k: "typed" for k in schedule.RULES}
        self.o_prefilled = {"rules": rules, "sources": sources}
        self._fill_rules(rules, sources, notes)

    def offline_cars(self, keep=None) -> None:
        t = next((t for t in getattr(self, "o_choices", []) if t["track"] == self.o_vars["track"].get()), None)
        if t is None:
            self.o_car.config(values=[])
            self.o_words.config(text="")
            return
        cars = [c["car"] for c in t["cars"]]
        self.o_car.config(values=list(dict.fromkeys(cars)))
        if keep in cars:
            self.o_vars["car"].set(keep)
        elif self.o_vars["car"].get() not in cars:
            self.o_vars["car"].set(next((c["car"] for c in t["cars"] if c["can_plan"]), cars[0] if cars else ""))
        self.o_words.config(text=t["words"])
        self.offline_car()

    def offline_car(self) -> None:
        row = next((r for r in self.rows if r.get("track") == self.o_vars["track"].get()
                    and r.get("car") == self.o_vars["car"].get() and r.get("can_plan")
                    and r.get("game") == (self.row or {}).get("game")), None)
        if row is None:
            self.o_words.config(text=schedule.need_words(self.o_vars["track"].get(), self.o_vars["car"].get()))
            return
        self.o_words.config(text="")
        self.b_dry.config(values=dry_choices(row.get("entry")))
        if self.b_vars["dry_tyre"].get() not in dry_choices(row.get("entry")):
            self._filling = True                        # (the car's own tyre: not a rule you typed)
            try:
                self.b_vars["dry_tyre"].set(raceday.tyre_names(row.get("entry"))["dry"] or "")
            finally:
                self._filling = False

    def finish_race(self) -> None:
        """Next on step 2: the race and its rules checked, then the plans worked out."""
        if self.offline:
            fields = dict(self._boxes(), name=self.o_vars["name"].get(), game=(self.row or {}).get("game"),
                          track=self.o_vars["track"].get(), car=self.o_vars["car"].get(), start=self.o_vars["start"].get())
            race, errors = schedule.offline_race(fields, self.rows)
            if race is None:
                self.say(" ".join(errors))
                return
            row = offline_row(self.rows, race)
            if row is None:
                self.say(schedule.need_words(race["track"], race["car"]))
                return
            if not self.b_tick.get():
                self.say(TICK_WORDS)
                return
            race["sources"] = rule_sources(race["rules"], getattr(self, "o_prefilled", None))
            self.row, self.race, self.rules, self.sources = row, race, race["rules"], race["sources"]
            for k, label in self.b_from.items():
                label.config(text=source_words(self.sources.get(k)))
        else:
            if self.race is None:
                self.say(PICK_RACE_WORDS)
                return
            rules, sources, errors = read_rules(self._boxes(), self.row, self.rows, self.prefilled)
            if rules is None:
                self.say(" ".join(errors))
                return
            if not self.b_tick.get():
                self.say(TICK_WORDS)
                return
            self.rules, self.sources = rules, sources
            for k, label in self.b_from.items():
                label.config(text=source_words(sources.get(k)))
        self.make_plans()

    # -- step 3: the plans -------------------------------------------------------------------------
    def _page_plans(self):
        tk, ttk = self.tk, self.ttk
        page = ttk.Frame(self.body)
        self.l_notes = ttk.Label(page, text="", style="BriefAmber.TLabel", wraplength=1120, justify="left")
        self.l_notes.pack(anchor="w")
        # Ask Bernie to check these plans (optional: the Claude link): her pick and why, in words only.
        crow = ttk.Frame(page)
        crow.pack(fill="x", pady=(4, 0))
        self.l_check = ttk.Button(crow, text=claudecheck.CHECK_BUTTON, style="Brief.TButton", command=self.ask_check)
        self.l_check.pack(side="left", anchor="n")
        self.l_said = ttk.Label(crow, text="", style="Brief.TLabel", wraplength=860, justify="left")
        self.l_said.pack(side="left", fill="x", expand=True, padx=(12, 0))
        holder = ttk.Frame(page)
        holder.pack(fill="both", expand=True, pady=(4, 4))
        self.l_canvas = tk.Canvas(holder, background=BG, highlightthickness=0, height=470)
        bar = ttk.Scrollbar(holder, orient="vertical", command=self.l_canvas.yview)
        self.l_canvas.configure(yscrollcommand=bar.set)
        self.l_canvas.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        self.l_canvas.bind("<Configure>", lambda _e: self.draw_plans())
        # The mouse wheel scrolls the lines too (a plan with many stops can be taller than the window).
        self.l_canvas.bind("<MouseWheel>",
                           lambda e: self.l_canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        # Use Plan A, B, C: in the bottom row on this step (where Next is on the others)
        self.l_btns = ttk.Frame(self.next_btn.master)
        self.l_use = {}
        for letter in raceday.LETTERS:
            b = ttk.Button(self.l_btns, text=f"Use Plan {letter}", style="BriefPri.TButton",
                           command=lambda x=letter: self.use_plan(x))
            b.pack(side="left", padx=(0, 8))
            self.l_use[letter] = b
        return page

    def make_plans(self) -> None:
        self.say("Working out Plans A, B and C...", "amber")
        self.next_btn.state(["disabled"])
        entry, rules, wet = (self.row or {}).get("entry"), dict(self.rules), wet_entry(self.rows, self.row)
        times = (self.row or {}).get("tyre_times")
        forecast = self.forecast
        self.jobs.run("plans", lambda: raceday.plan_race(entry, rules, wet, times, forecast), self.got_plans)

    def got_plans(self, got, err) -> None:
        self.next_btn.state(["!disabled"])
        if err is not None or not isinstance(got, dict):
            self.say("The plans could not be worked out.")
            return
        if not got.get("ok"):
            self.say(got.get("why") or "No plan could be made for this race.")
            return
        self.result = got
        self.checked = None
        self.l_said.config(text="", style="Brief.TLabel")
        self.l_check.state(["!disabled"])
        self.show(2)
        notes = list(got.get("notes") or [])
        if (self.row or {}).get("kind") == "wet":
            notes.append("These figures are from wet practice.")
        notes.append(got.get("rain_words") or raceday.RAIN_WORDS)
        seen = got.get("forecast") if isinstance(got.get("forecast"), dict) else None
        if seen:                                        # the game's forecast, said to be the game's
            notes.append(f"{seen['text']}." + (f" {wx.FORECAST_NOTE}" if seen.get("peak") else ""))
        notes.append(CALCULATED_WORDS + ".")
        self.l_notes.config(text="  ".join(notes))
        made = {p["letter"]: p for p in got["plans"]}
        for b in self.l_use.values():
            b.pack_forget()
        for letter, b in self.l_use.items():
            p = made.get(letter)
            if p is not None and not p.get("same_as"):
                b.pack(side="left", padx=(0, 8))
                b.config(text=f"Use Plan {letter}" + (" (recommended)" if p.get("recommended") else ""))
        self.draw_plans()

    def check_link(self):
        """The Claude link for Bernie's check (on the worker thread): None with the start window's tick off."""
        if self.claude is None:
            return None
        if self._link is None:
            self._link = self.claude()
        return self._link

    def ask_check(self) -> None:
        """Ask Bernie to check these plans: Claude's pick and why, shown under the notes. The plans are
        never changed by it; a failure says so and the calculated plans stand."""
        result = self.result
        if not result or not result.get("plans") or "check" in self.jobs.busy:
            return
        if self.claude is None:
            self.l_said.config(text=claudecheck.NO_LINK_WORDS, style="BriefAmber.TLabel")
            return
        self.l_said.config(text=claudecheck.CHECKING_WORDS, style="BriefAmber.TLabel")
        self.l_check.state(["disabled"])
        race, row = self.race, self.row
        self.jobs.run("check", lambda: claudecheck.check_plans(self.check_link(), result, race, row),
                      lambda got, err: self.got_check(result, got, err))

    def got_check(self, result, got, err) -> None:
        self.l_check.state(["!disabled"])
        if result is not self.result:                   # the plans were worked out again meanwhile
            return
        if err is not None or not isinstance(got, dict):
            got = {"ok": False, "words": claudecheck.CHECK_FAIL_WORDS}
        self.checked = got
        self.l_said.config(text=got.get("words") or claudecheck.CHECK_FAIL_WORDS,
                           style="BriefOk.TLabel" if got.get("ok") else "BriefAmber.TLabel")

    def draw_plans(self) -> None:
        if not self.result or not self.result.get("plans"):
            return
        width = max(self.l_canvas.winfo_width(), 900)
        title, sub = headline(self.race, self.row)
        lay = layout(self.result["plans"], total_laps=self.result.get("race_laps"), width=width, title=title,
                     sub=f"{sub} · {self.result.get('race_laps')} LAPS".strip(" ·"), measure=self._measure)
        draw(self.l_canvas, lay, self._fonts())

    def _fonts(self) -> dict:
        if not hasattr(self, "_font_objs"):
            from tkinter import font as tkfont
            self._font_objs = {}
            for k, (family, size, *weight) in FONTS.items():
                self._font_objs[k] = tkfont.Font(root=self.top, family=family, size=size,
                                                 weight=weight[0] if weight else "normal")
        return self._font_objs

    def _measure(self, text: str, font: str) -> float:
        try:
            return float(self._fonts()[font].measure(text))
        except Exception:                               # noqa: BLE001 - an estimate does
            return _measure(text, font)

    def use_plan(self, letter: str) -> None:
        p = next((p for p in (self.result or {}).get("plans") or [] if p["letter"] == letter), None)
        if p is None or p.get("same_as"):
            return
        name = savedplans.default_name((self.race or {}).get("name"), (self.row or {}).get("track"), letter)
        d = Draft(row=self.row, rules=self.rules, sources=self.sources, race=self.race, card=p,
                  wet=wet_entry(self.rows, self.row), name=name, forecast=self.forecast)
        self.start_draft(d)

    # -- step 4: change it, name it, save it -------------------------------------------------------
    def _page_save(self):
        tk, ttk = self.tk, self.ttk
        page = ttk.Frame(self.body)
        self.s_head = ttk.Label(page, text="", style="BriefH2.TLabel")
        self.s_head.pack(anchor="w")
        self.s_canvas = tk.Canvas(page, background=BG, highlightthickness=0, height=230)
        self.s_canvas.pack(fill="x", pady=(4, 6))
        self.s_canvas.bind("<Configure>", lambda _e: self.draw_draft())
        # The mouse wheel scrolls the line when it is taller than its room (many stops, the wet fills).
        self.s_canvas.bind("<MouseWheel>",
                           lambda e: self.s_canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        cols = ttk.Frame(page)
        cols.pack(fill="both", expand=True)
        left = ttk.Frame(cols)
        left.pack(side="left", fill="both", expand=True)
        # The stops, in a frame that scrolls (a long race may have many)
        holder = ttk.Frame(left)
        holder.pack(fill="both", expand=True)
        self.s_scroll = tk.Canvas(holder, highlightthickness=0, height=150)
        bar = ttk.Scrollbar(holder, orient="vertical", command=self.s_scroll.yview)
        self.s_scroll.configure(yscrollcommand=bar.set)
        self.s_scroll.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        self.s_rows = ttk.Frame(self.s_scroll)
        self.s_scroll.create_window((0, 0), window=self.s_rows, anchor="nw")
        self.s_rows.bind("<Configure>", lambda _e: self.s_scroll.configure(scrollregion=self.s_scroll.bbox("all")))
        more = ttk.Frame(left)
        more.pack(fill="x", pady=(4, 0))
        ttk.Button(more, text="+ Add a stop", style="Brief.TButton", command=self.add_stop).pack(side="left")
        ttk.Button(more, text="- Remove a stop", style="Brief.TButton",
                   command=self.remove_stop).pack(side="left", padx=8)
        self.s_reason = ttk.Label(left, text="", style="BriefRed.TLabel", wraplength=640, justify="left")
        self.s_reason.pack(anchor="w", pady=(4, 0))
        name = ttk.Frame(left)
        name.pack(fill="x", pady=(6, 0))
        ttk.Label(name, text="Name", style="Brief.TLabel").pack(side="left")
        self.s_name = tk.StringVar()
        self.s_name.trace_add("write", lambda *_: self._save_state())
        ttk.Entry(name, textvariable=self.s_name, width=40, font=("Segoe UI", 13)).pack(side="left", padx=8)
        self.s_save = ttk.Button(name, text="Save", style="BriefPri.TButton", command=lambda: self.save())
        self.s_save.pack(side="left")
        self.s_save_new = ttk.Button(name, text="Save as new", style="Brief.TButton",
                                     command=lambda: self.save(as_new=True))
        right = ttk.Frame(cols)
        right.pack(side="left", fill="both", padx=(12, 0))
        self._saved_panel(right, "s").pack(fill="both", expand=True)
        tree = self.s_saved[0]
        for c, w in (("name", 220), ("where", 0), ("summary", 230), ("saved", 0)):
            tree.column(c, width=w, minwidth=0, stretch=False)
        tree.configure(displaycolumns=("name", "summary"))
        return page

    def start_draft(self, d: Draft) -> None:
        self.draft = d
        self.s_name.set(d.name)
        self.show(3)
        self.s_save_new.pack_forget()
        if d.plan_id:
            self.s_save_new.pack(side="left", padx=8)
        self.show_draft()

    def show_draft(self) -> None:
        d = self.draft
        if d is None:
            return
        ttk = self.ttk
        letter = d.letter or "A"
        self.s_head.config(text=f"Plan {letter} · {raceday.PLAN_NAMES.get(letter, '')}"
                                + ("" if not d.plan_id else f"   (saved: {d.name})"))
        for w in self.s_rows.winfo_children():
            w.destroy()
        r = d.result or {}
        dry = raceday.tyre_names(d.entry, d.rules)["dry"]
        choices = tyre_choices(dry)
        self.s_vars = []                                # (held: Tk forgets a variable no one holds)
        # The start: the energy (litres for a car on litres) - / +, then what that load is.
        st = r.get("start") if isinstance(r.get("start"), dict) else {}
        row = ttk.Frame(self.s_rows)
        row.pack(fill="x", pady=(2, 0))
        ttk.Label(row, text="Start", style="BriefH2.TLabel", width=7).pack(side="left")
        ttk.Label(row, text="Litres" if d.litres else "Energy %", style="Brief.TLabel", width=8).pack(side="left")
        ttk.Button(row, text="-", style="BriefSmall.TButton", width=2,
                   command=lambda: self.change(lambda: d.nudge_start(-1))).pack(side="left", padx=(6, 2))
        start_var = self.tk.StringVar(value=_plain(d.start) if d.start is not None else "")
        self.s_vars.append(start_var)
        box = ttk.Entry(row, textvariable=start_var, width=5, font=("Segoe UI", 14, "bold"), justify="center")
        box.pack(side="left")
        box.bind("<Return>", lambda _e: self.typed_start(start_var.get()))
        box.bind("<FocusOut>", lambda _e: start_var.get() != _plain(d.start) and self.typed_start(start_var.get()))
        self.s_start_box = box
        ttk.Button(row, text="+", style="BriefSmall.TButton", width=2,
                   command=lambda: self.change(lambda: d.nudge_start(1))).pack(side="left", padx=(2, 10))
        # Under it, in the game's order: the load (energy, laps, ratio, litres), then the tyres.
        under = ttk.Frame(self.s_rows)
        under.pack(anchor="w", padx=(96, 0))
        ttk.Label(under, text=raceday.fuel_text(st), style="BriefMuted.TLabel").pack(side="left", padx=(0, 12))
        ttk.Label(under, text=st.get("tyres") or raceday.tyre_words(raceday.OPTIONS[1], dry),
                  style="BriefSub.TLabel").pack(side="left")
        # Each stop: its box lap - / +, its tyres (every change in the fixed wording), then what it is.
        stops = r.get("stops") or []
        for i, lap in enumerate(d.stop_laps):
            s = stops[i] if i < len(stops) else {}
            row = ttk.Frame(self.s_rows)
            row.pack(fill="x", pady=(6, 0))
            ttk.Label(row, text=f"Stop {i + 1}", style="BriefH2.TLabel", width=7).pack(side="left")
            ttk.Label(row, text="Box lap", style="Brief.TLabel", width=8).pack(side="left")
            ttk.Button(row, text="-", style="BriefSmall.TButton", width=2,
                       command=lambda n=i: self.change(lambda: d.move(n, -1))).pack(side="left", padx=(6, 2))
            ttk.Label(row, text=str(lap), style="BriefH2.TLabel", width=4, anchor="center").pack(side="left")
            ttk.Button(row, text="+", style="BriefSmall.TButton", width=2,
                       command=lambda n=i: self.change(lambda: d.move(n, 1))).pack(side="left", padx=(2, 10))
            tyre_var = self.tk.StringVar(value=raceday.tyre_words(d.tyres[i] if i < len(d.tyres) else (), dry))
            self.s_vars.append(tyre_var)
            combo = ttk.Combobox(row, textvariable=tyre_var, values=[w for w, _ in choices], state="readonly",
                                 width=26, font=("Segoe UI", 13))
            combo.pack(side="left")
            combo.bind("<<ComboboxSelected>>",
                       lambda _e, n=i, v=tyre_var: self.change(lambda: d.set_tyres(n, dict(choices).get(v.get(), ()))))
            bits = [raceday.fuel_text(s), raceday.wear_text(s.get("wear"))]     # (the window is on the line)
            ttk.Label(self.s_rows, text="   ".join(x for x in bits if x), style="BriefMuted.TLabel").pack(
                anchor="w", padx=(96, 0))
            if s.get("why"):                                   # why those tyres, as on the line
                ttk.Label(self.s_rows, text=s["why"], style="BriefMuted.TLabel").pack(anchor="w", padx=(96, 0))
            placed = (r.get("placed") or [])[i] if i < len(r.get("placed") or []) else ""
            if placed:                                         # why this lap, when the tyres placed it
                ttk.Label(self.s_rows, text=placed, style="BriefMuted.TLabel").pack(anchor="w", padx=(96, 0))
            wet = raceday.wet_text(s.get("wet"), s.get("rain"))
            if wet:
                ttk.Label(self.s_rows, text=wet, style="BriefWet.TLabel").pack(anchor="w", padx=(96, 0))
        self.s_scroll.yview_moveto(0)
        self.s_reason.config(text=d.reason())
        self._save_state()
        self.draw_draft()

    def draw_draft(self) -> None:
        d = self.draft
        if d is None:
            return
        total = ((d.result or {}).get("flag") or {}).get("lap") or (self.result or {}).get("race_laps")
        if not total:
            s = raceday._setup(d.entry, raceday.rules(d.rules))[0]
            total = s.total if s else max(d.stop_laps or [1]) + 1
        width = max(self.s_canvas.winfo_width(), 900)
        title, sub = headline(d.race, d.row)
        lay = layout([d.view()], total_laps=total, width=width, title=title.split(" | ")[0],
                     sub=f"{sub} · {total} LAPS".strip(" ·"), measure=self._measure)
        lay["height"] = max(lay["height"], 200)
        draw(self.s_canvas, lay, self._fonts())
        self.s_canvas.configure(height=min(lay["height"], 385))

    def change(self, do) -> None:
        """A change to the plan: worked out (raceday.check is quick: on this thread, so the button
        and the plan never disagree), then shown."""
        if self.draft is None:
            return
        do()
        self.show_draft()

    def typed_start(self, text) -> None:
        if self.draft is None:
            return
        why = self.draft.set_start(text)
        if why:
            self.s_reason.config(text=why)
            self._save_state(force_off=True)
            return
        self.show_draft()

    def add_stop(self) -> None:
        if self.draft is not None:
            why = self.draft.add_stop()
            self.show_draft()
            if why:
                self.say(why, "amber")

    def remove_stop(self) -> None:
        if self.draft is not None:
            why = self.draft.remove_stop()
            self.show_draft()
            if why:
                self.say(why, "amber")

    def _save_state(self, force_off: bool = False) -> None:
        if not hasattr(self, "s_save"):
            return
        ok = not force_off and self.draft is not None and self.draft.can_save(self.s_name.get()) \
            and self.saved_state in ("ok", "none") and "save" not in self.jobs.busy
        for b in (self.s_save, self.s_save_new):
            b.state(["!disabled"] if ok else ["disabled"])

    def save(self, as_new: bool = False) -> None:
        from tkinter import messagebox
        d = self.draft
        name = raceplan.short_name(self.s_name.get() or "")
        if d is None or not d.can_save(name):
            self._save_state()
            return
        mine = None if as_new else d.plan_id
        clash = next((p for p in self.saved if p["name"].casefold() == name.casefold() and p["id"] != mine), None)
        overwrite = False
        if clash is not None:
            if not messagebox.askyesno("Save the plan", f"There is a saved plan called {name} already. Replace it?",
                                       parent=self.top):
                return
            overwrite = True
        plan = d.saved_plan(name, as_new=as_new)
        if plan is None:
            self.say("This plan cannot be saved.")
            return

        def done(got, err):
            kept, words = got if err is None and got else (None, "The plan could not be saved.")
            if kept is not None:
                d.plan_id, d.name = kept["id"], kept["name"]
                self.s_save_new.pack_forget()
                self.s_save_new.pack(side="left", padx=8)
                self.s_head.config(text=f"Plan {d.letter or 'A'} · {raceday.PLAN_NAMES.get(d.letter or 'A', '')}"
                                        f"   (saved: {d.name})")
            self.say(words, "ok" if kept is not None else "red")
            self.load_saved()
        self.jobs.run("save", lambda: savedplans.save(self.folder, plan, overwrite=overwrite), done)
        self._save_state()


def _local_box(start) -> str:
    """A UTC start as the Start time box shows it: "2026-12-26 14:00", your time."""
    dt = schedule._when(start)
    if dt is None:
        return ""
    loc = dt.astimezone()
    return f"{loc.year:04d}-{loc.month:02d}-{loc.day:02d} {loc.hour:02d}:{loc.minute:02d}"
