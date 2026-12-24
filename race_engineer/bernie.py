"""Ask Bernie: one press, one plan for boxing next lap, and 15 seconds to lock it.

The driver presses the Ask Bernie key (the backtick, `, alone: keys.py), a Stream Deck key that
sends it, or the ASK BERNIE button on the main or pit page. The engineer says "We are checking."
at once, then works the whole race out again as if the car boxes at the end of next lap
(Engineer.ask_plan, from the same live numbers as the plans: plans.follow_plan, the rejoin, the
stop time) and says one plan:

    Box next lap. Fuel, 42 litres. All New Mediums. Repair, 25 seconds. Stop about 58 seconds.
    Rejoin P7: #12 2 seconds ahead, #33 1 second behind. One more stop, lap 40.
    8 seconds quicker than plan B. Press lock within 15 seconds to keep this plan.

The comparison is with the plan in force: the plan the driver locked, else the race plan picked with
Execute Race Plan while it is followed, by its own name ("8 seconds quicker than your race plan, ELMS
Super 60 Spa."), else the recommended one of the engineer's own Plans A, B and C.

Claude's answer never names a tyre the car does not have (a GT3 in Le Mans Ultimate has Mediums and Wets
only: an answer with Inters is refused, and the app's own plan is said), and its tyres are one of the
changes the box calls can say in their fixed words: all four, none, the two fronts, the two rears, the
two lefts, the two rights, or one tyre ("Front Mediums. Keep Rears.", "Just Front Left."). Three tyres,
or two across the car, are refused the same way.

Who works it out:
    claude      a Claude key is loaded and the link is not switched off (--no-claude); a link whose
                last call failed is tried again (claude_usable):
                Claude gets the whole race picture (Engineer.ask_payload) and the app's own sums for
                the same stop, and answers in a small JSON shape (SCHEMA), checked here (validate)
                before a word of it is said. Claude makes the call, every number comes from the app:
                it gives only its choices (the fill or the energy, the corners, the kind of tyre, the
                repair, the next stop's lap) with a headline and a short reason. The stop's time, where
                the car rejoins (its range kept), the cars and gaps around it and the time against the
                plan in force are the app's own sums for those choices (app_sums: plans.fixed_plan and
                the rejoin field, Engineer.ask_sums), never figures of Claude's. Choices that are the
                app's own keep the app's figures as they are.
    calculated  no key, the link switched off or not working: the app's own sums.
    fallback    Claude did not answer within CLAUDE_WAIT_S, or its answer was unusable or an error:
                the app's own sums, said after FALLBACK_WORDS. Never both plans.

The box lap is said as it stands when the plan is said and when it is locked ("Box this lap" once
the car has crossed the line into the lap of the stop). A plan whose box lap went by while it was
worked out (Claude can take 20 s) is worked out again once from the lap in progress; a lock after
the box lap has gone by locks nothing (MISSED_WORDS).

An answer that no longer fits: when Claude's answer (or the app's own sums for a failed or late one)
is ready, the car is looked at again (Engineer.ask_situation, situation_changes). If since Claude was
asked it has gone into the pit lane or made a stop, or has new damage (the damage level or the repair
seconds up, a new puncture, a wheel or the bodywork off), that answer is dropped ("changed" in the
radio log, with what changed) and the app's own plan is worked out again on the car as it is now and
said as the app's own, with nothing said about Claude (FALLBACK_WORDS are for a failed Claude call
only); in the pit lane, IN_PIT_WORDS, as a press there would say.

Quiet while it answers: from the press until the plan (or the app's own, FALLBACK_WORDS) is handed to the
voice, at most CLAUDE_WAIT_S from the moment Claude is asked (answering(); QUIET_SLACK_S more, so the
app's own sums at 20 s are handed over before it ends), the routine calls wait (the
gaps, the lap times, the tyre reports, the pace: server.py holds them, QUIET_WHY in the radio log), so
none starts that the plan would cut off. The safety calls still go at once: traffic and faster cars,
flags, penalties, the box countdown and box calls, the pit limiter, punctures, damage. Once the plan has
been said, the held calls go on if still true and fresh; one too old by then is dropped, never said late.

Then the offer: the 15 s (LOCK_WINDOW_S) start once the plan has been said (the voice reports the
line finished, cut, dropped or failed; with the voice off, at once; never later than SAY_MAX_S after
it was handed over). A second press of the key, the page's "Lock this plan" button or
POST /api/bernie {"action": "lock"} within that time locks it through the usual lock
(Engineer.select_plan "Q"): the pit calls then follow it (box next lap, the take). Not locked in
time, the offer lapses without a word and the plan in force stays. A press while checking is
ignored; a press after a lapse asks again.

The switch (on by default): the start window's "Ask Bernie" tick, the main page's switch and
`--ask-bernie on|off`, kept in settings.json ("ask_bernie", top level and the start window's).
Off, the key and the buttons do nothing.

key_tick() is the "Key loaded" tick the start window and the Claude panel on the Setup page (/setup)
show: never any part of the key itself.
"""
from __future__ import annotations

import copy
import json
import math
import os
import re
import threading
import time
from pathlib import Path

from .strategist import GAME_TEXT, GLOSSARY, names_neutralisation
from . import claudewords, tyreleft
from .weather import CATS, compound_category

CHECKING_WORDS = "We are checking."
LOCK_PROMPT = "Press lock within 15 seconds to keep this plan."
FALLBACK_WORDS = "Checking isn't possible right now, here is my data."
NO_PLAN_WORDS = "Nothing to check yet: no fuel figure."
IN_PIT_WORDS = "In the pits: ask again on the out-lap."
OFF_WORDS = "Ask Bernie is off."
LOCKED_WORDS = "Bernie's plan locked."
MISSED_WORDS = "That stop has gone by: ask again."
CLAUDE_WAIT_S = 20.0      # Claude's answer, at most: then the app's own sums are said
QUIET_WHY = "Ask Bernie answering"   # why a routine call waits while the plan is worked out (the radio log)
QUIET_SLACK_S = 1.0       # the quiet's cap: CLAUDE_WAIT_S and this, so the app's own sums are handed over first
LOCK_WINDOW_S = 15.0      # the time to lock, from the end of the plan's words
SAY_MAX_S = 60.0          # the window starts by now even if the voice never reports the line done
REPAIR_RISE_S = 1.0       # the repair seconds up by this since Claude was asked: new damage (situation_changes)
CHANGED_WHY = "the car's situation changed"   # the radio log's why for the app's own plan worked out again
PLAN_ID = "Q"             # the id the plan is locked by (Engineer.select_plan)
PLAN_KEY = "ask"          # its key in the locked plan (after the stop it runs on as "Run long")
PLAN_NAME = "Bernie's plan"
WHEELS = ("FL", "FR", "RL", "RR")
WHEEL_WORDS = {"FL": "front left", "FR": "front right", "RL": "rear left", "RR": "rear right"}
CAT_WORDS = {"dry": "slicks", "inter": "inters", "wet": "wets"}
SETTING = "ask_bernie"    # settings.json
RACE_PLAN_WORDS = "your race plan"   # the comparison with the race plan followed: "your race plan, <its name>"
# The tyre changes the box calls can say in their fixed words (pitcalls.tyre_words): none ("Keep These
# Tyres."), all four, the two on an axle or a side ("Front Mediums. Keep Rears."), or one ("Just Front Left.").
CORNER_SETS = frozenset(frozenset(s) for s in (
    (), WHEELS, ("FL", "FR"), ("RL", "RR"), ("FL", "RL"), ("FR", "RR"), ("FL",), ("FR",), ("RL",), ("RR",)))

# Claude's part: the same model and request as the plan picker (strategist.request_params), with this
# prompt and answer shape. Structured outputs take no number ranges, so validate() checks them.
SYSTEM = """You are the race engineer for one car in a race in a racing sim. The driver has just pressed
"Ask Bernie": work the race strategy out again assuming the car boxes at the end of lap `box_lap` (next lap),
and make the call for that stop. The driver is driving and hears the plan read out, so it must be short and exact.
You make the call; the team software does the sums: give only your choices. The software works out the stop's
time, where the car rejoins, the cars and gaps around it and the time against the current plan for your
choices with its own arithmetic, and those are what the driver hears, so never give them.

The request is JSON: `race` is the live race picture (fuel and energy, use per lap, tyres per corner as
front left, front right, rear left, rear right with the tread left in percent (a new tyre is 100, as the game
shows it: say any tyre figure as percent left, never percent worn) and wear per lap, the compound, tyre sets left,
damage and the
repair seconds a stop adds, pace now and the 5-lap average, the cars around with their gaps and stops, the
weather and track temperature with its trend, the game's forecast, where each figure comes from, penalties to
serve, track limits, the team's drivers and stint rules, the time and laps left; the request's own
`laps_to_finish` is the race laps left, as `race.player.laps_to_finish`). `calculated` is the team software's own
plan for the same stop: its litres, energy, tyre change, stop seconds (pit lane loss plus the stand plus any repair), where the car rejoins and the
stops after it are correct arithmetic. Change its choices only where your judgement differs (for example a longer
fill to save a later stop, only the most worn corners, or not repairing light damage). `current_plan` is the plan
in force now, which the software compares your plan with: when its name starts "your race plan" it is the race
plan the driver made before the race and picked for it (`race.race_plan` gives its stops).
Pace: `cars_around` and `class_leader` give each car's recent race pace, `pace_s` (the middle of its last five
laps that count: no pit, opening or off-pace lap), beside its last and best lap; `pace.race_pace_s` is the
driver's own by the same rule, and `class_pace` the fastest race pace among the other class cars (by car number)
and how far off it the driver is (`off_s`, negative: quicker). Judge who is quicker on `pace_s`, not on one lap
or a best lap (a best lap may come from new tyres, low fuel or a tow). Any of them is null until there are
three such laps.

Weather: `race.weather` is the weather now. `race.forecast` is the game's own forecast for the race: when
`available` is false there is no forecast (this sim gives none, or it has not been read yet), so do not predict
rain or a drying track. With one, `points` give the chance of rain (`rain_pct`) at points through the race (`at`: 0
the start, 1 the finish; `lap`: the race lap it falls on, when known) and `age_s` how many seconds ago it was read
(null: not known). It is a chance, not a promise: weigh it for the fill and the next stop, say it as the game's
forecast with its chance, and never fit wets for a forecast alone (the kind of tyre goes by the weather now).

Sources: `race.sources` says where the burn, the tyre wear, the pit lane loss and the stand come from and how
many laps or stops each rests on (the software's stop figures in `calculated` are worked from them). Weigh a
provisional, book, history, learnt or default figure as less certain, and never give an old figure as current.

Tyres: `calculated.ask.tyre_kinds` (or null when not known) lists the kinds of tyre this car has ("dry",
"inter", "wet") and `calculated.ask.tyre_list` the game's own names for them. Never fit or name any other: a GT3
in Le Mans Ultimate has Medium and Wet tyres only, never Inters, Softs or Hards. corners is one of: none, all
four, the two fronts, the two rears, the two lefts, the two rights, or one tyre; never three tyres and never
two across the car (front left with rear right). compound is the kind for all four new tyres, or null.

`race.pit_book` (or null) is extra context: what pit stops take here, learnt from the game's own results files of
past races (`pit`: each figure as [seconds, past stops that carry it, where from]: `fill_s` a whole fill, `tyres4_s`
and `tyres2_s` tyres on top of it, `swap_s` a driver swap, `lane_s` the pit lane, the stint lengths as [middle,
shortest, longest, how many seen]) and the stops so far of the class cars around by number (`cars`: `d` places from
us, negative ahead; `st` stops made; `l` the last one's lap; `s` its seconds stood; `w` what it was, F fuel, T4 or T2
tyres, K kept, D driver swap, R repair, a "?" a guess; `left` stops still to make as [estimate, low, high]). Use it
in your judgement of this stop and the ones after it; the software's rejoin already counts the cars due to stop.

Rules: fuel_l is litres to add (null when the car's fuel is set by a fuel ratio); never more than the room in
the tank at the stop (`calculated.ask.space_l`). energy_to_pct is the virtual energy to fill to (null when the car has none). corners lists the tyres
to change (empty to keep them). repair is whether to repair the damage at this stop. next_stop_lap is the lap of
the stop after this one (by `calculated.ask.last_stop_lap`), or null if this is the last: your fill must reach
it, or the finish. headline is at most eight words and says "Box", never "Pit"; reason is one short sentence on
why. Give no stop time, no rejoin place, no gaps and no time against the current plan, in the headline or the
reason: the software says its own. This is a racing sim. `race.full_course_yellow` is true only while the game has the whole
field slowed (then a stop is cheap, unless `race.pits_closed` is true: the pits are closed and no stop is allowed); null means this sim has no full-course yellow and no safety car at all.
Le Mans Ultimate has no safety car and no full-course yellow, only local yellow flags (`race.yellow_sectors`)
that do not slow the field: a yellow there is never a cheap stop, so never count on one or mention one.

""" + GLOSSARY + "\n\n" + GAME_TEXT

_NUM = {"anyOf": [{"type": "number"}, {"type": "null"}]}
_INT = {"anyOf": [{"type": "integer"}, {"type": "null"}]}
_STR = {"anyOf": [{"type": "string"}, {"type": "null"}]}
# Claude's choices only, with a headline and a short reason: the stop's time, the rejoin and the time
# against the plan in force are the app's own sums (app_sums), so the shape has no place for them.
SCHEMA = {
    "type": "object",
    "properties": {
        "fuel_l": _NUM,
        "energy_to_pct": _NUM,
        "corners": {"type": "array", "items": {"type": "string", "enum": list(WHEELS)}},
        "compound": _STR,
        "repair": {"type": "boolean"},
        "next_stop_lap": _INT,
        "headline": {"type": "string"},
        "reason": {"type": "string"},
    },
    "required": ["fuel_l", "energy_to_pct", "corners", "compound", "repair", "next_stop_lap", "headline", "reason"],
    "additionalProperties": False,
}
# What an answer must have to be used (an answer without its reason still is: the reason is never said).
CHOICES = ("fuel_l", "energy_to_pct", "corners", "compound", "repair", "next_stop_lap", "headline")


# -- the "Key loaded" tick ---------------------------------------------------------------------------

def key_tick(info: dict | None) -> dict:
    """The Claude key's tick from strategist.info() (or /api/claude): {"state", "text"}, with state
    "ok" (a key loaded and the link working: "✓ Key loaded"), "failing" (a key loaded, the last call
    failed: "Key loaded, link failing"), "off" (--no-claude: "Claude off"; Claude's package missing:
    "Claude not installed", or "Claude not in this build" in a build without it, whether or not a key
    is saved) or "none" ("No key"). Never the key."""
    info = info or {}
    status, cred = info.get("status"), info.get("credential")
    if status == "off":
        return {"state": "off", "text": "Claude off"}
    if status == "not_installed":
        return {"state": "off", "text": "Claude not installed"}
    if status == "not_included":
        return {"state": "off", "text": "Claude not in this build"}
    if cred and status == "ready":
        return {"state": "ok", "text": "✓ Key loaded"}
    if cred and status == "failed":
        return {"state": "failing", "text": "Key loaded, link failing"}
    return {"state": "none", "text": "No key"}


def claude_usable(strategist) -> bool:
    """Claude works Ask Bernie out: a key loaded and the link not switched off. A link whose last call
    failed ("failed": a passing error, the plan picker's or an Ask Bernie of its own) is tried again,
    with FALLBACK_WORDS if it fails again; a key Anthropic refused leaves no client (not available)."""
    s = strategist
    return bool(s is not None and getattr(s, "enabled", False) and getattr(s, "available", False)
                and getattr(s, "credential", None) and getattr(s, "state", None) in ("ready", "failed"))


# -- the switch, kept in settings.json ---------------------------------------------------------------

def _settings(path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def saved_ask(path) -> bool | None:
    """Ask Bernie switched on or off last time (the main page or the start window); None: never chosen."""
    if path is None:
        return None
    data = _settings(path)
    v = data.get(SETTING)
    if isinstance(v, bool):
        return v
    v = (data.get("launcher") or {}).get(SETTING) if isinstance(data.get("launcher"), dict) else None
    return v if isinstance(v, bool) else None


def save_ask(path, on: bool) -> None:
    """Keep the main page's choice for the next start; every other setting is left as it was."""
    if path is None:
        return
    path = Path(path)
    data = _settings(path)
    data[SETTING] = bool(on)
    if isinstance(data.get("launcher"), dict):   # the start window's tick follows it (launcher.py)
        data["launcher"][SETTING] = bool(on)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


# -- the calculated plan -----------------------------------------------------------------------------

def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _side(s: dict | None) -> dict | None:
    if not s:
        return None
    return {"car": f"#{s.get('number')}" if s.get("number") not in (None, "") else None, "gap_s": _num(s.get("gap_s"))}


def _ask_rejoin(r: dict | None, multi: bool) -> dict | None:
    """A stop's rejoin (rejoin.Field.rejoin, as the plans' stops have it) as Ask Bernie says and shows
    it: the place (the class place, multi-class) with its range, the seconds until the car is out, and
    the cars just ahead and behind with their gaps."""
    if not r:
        return None
    return {"place": r.get("class_place") if multi else r.get("place"), "multi": multi,
            "lo": r.get("class_lo") if multi else r.get("lo"), "hi": r.get("class_hi") if multi else r.get("hi"),
            "t_s": r.get("t_s"), "ahead": _side(r.get("ahead")), "behind": _side(r.get("behind"))}


# -- the tyres this car has --------------------------------------------------------------------------

def _gt3(cls) -> bool:
    return isinstance(cls, str) and "gt3" in cls.replace(" ", "").lower()


def car_tyres(available, cls=None) -> dict:
    """The tyres a plan may name for the player's car: {"kinds": the kinds of tyre it has ("dry",
    "inter", "wet"), "names": the game's own names (dry ones too)}, each None when not known. From the
    game's list of the car's compounds; with none, a GT3 (Le Mans Ultimate's LMGT3) has Medium and Wet
    only; any other car with no list: not known, nothing is refused for it."""
    names = [str(n).strip() for n in available or () if isinstance(n, str) and str(n).strip()]
    if names:
        kinds = [c for c in CATS if any(compound_category(n) == c for n in names)]
        return {"kinds": kinds or None, "names": names}
    if _gt3(cls):
        return {"kinds": ["dry", "wet"], "names": ["Medium", "Wet"]}
    return {"kinds": None, "names": None}


# (Not "inter-class": a multi-class race's traffic is no tyre.)
_INTER_RE = re.compile(r"\binter(?:mediate)?s?\b(?!-)", re.I)
_WETS_RE = re.compile(r"\bwets\b|\bwet\s+tyres?\b|\bfull\s+wets?\b|\brain\s+tyres?\b", re.I)
_DRY_WORDS = r"(hypersoft|ultrasoft|supersoft|soft|medium|hard)"
# In words a dry compound is a tyre only as one: "Softs", "soft tyres", "the hard compound". So "push
# hard", "hard to pass" or "a medium fuel load" name no tyre. A compound field is the name alone.
_DRY_RE = re.compile(r"\b" + _DRY_WORDS + r"(?:s\b|\s+(?:tyres?|tires?|compound|rubber)\b)", re.I)
_DRY_FIELD_RE = re.compile(r"\b" + _DRY_WORDS + r"s?\b", re.I)


def missing_tyre(text, kinds=None, names=None, *, field: bool = False) -> str | None:
    """The first tyre `text` names that the car does not have (car_tyres: its `kinds` and `names`),
    as named ("Inters", "Softs"); None when it names none, or what the car has is not known. A GT3
    in Le Mans Ultimate (Medium and Wet) is never told Inters, Softs or Hards. In words (a headline,
    a reason) a dry compound counts only as a tyre ("Softs", "hard tyres", not "push hard");
    `field`: `text` is a compound field ("Soft"), the name alone counts."""
    if not isinstance(text, str) or not text:
        return None
    if kinds:
        m = _INTER_RE.search(text)
        if m and "inter" not in kinds:
            return m.group(0)
        m = _WETS_RE.search(text)
        if m and "wet" not in kinds:
            return m.group(0)
    dry = [n.casefold() for n in names or () if compound_category(n) == "dry"]
    if dry:
        for m in (_DRY_FIELD_RE if field else _DRY_RE).finditer(text):
            if m.group(1).casefold() not in dry:
                return m.group(0)
    return None


def corners_said(corners) -> bool:
    """The tyres changed are a change the box calls can say in their fixed words (CORNER_SETS)."""
    return frozenset(corners or ()) in CORNER_SETS


def calc_plan(follow, race: dict, *, plans: list[dict], recommended: str | None, locked: dict | None,
              walk=None, multi: bool = False, locked_cost: float | None = None,
              field: int | None = None, race_plan: dict | None = None) -> dict | None:
    """The app's own plan for boxing at the end of next lap: `follow(stop_lap, fresh_tyres)` is
    plans.follow_plan on the live numbers (Engineer.ask_plan). Keeping the tyres and new ones are
    both worked out; the quicker one that does not run a set past the wear limit is taken. None when
    there is nothing to plan from (no burn figure yet, or the car cannot reach the stop).
    `locked_cost`: the race time of the locked plan as it is followed now (Engineer._guide), the
    comparison when the locked plan is not one of `plans` (an earlier Ask Bernie, the undercut, the
    cover). `field`: the cars in the race (in the class, multi-class), the most a rejoin place can be.
    `race_plan`: {"name", "est_time_cost_s"}, the race plan followed with nothing locked (Execute
    Race Plan), as it is followed now: then the comparison is with it, by its own name ("your race
    plan, ELMS Super 60 Spa"), never with the engineer's own plans by their letter."""
    if not race.get("fuel_per_lap") or race.get("laps_to_finish") is None:
        return None
    cur = race["current_lap"]
    sets = race.get("tyre_sets_left")
    options = []
    for lap in (cur + 1, cur):                   # next lap; this lap if the car cannot reach the next
        for fresh in (False, True):
            if fresh and sets is not None and sets <= 0:
                continue
            p = follow(lap, fresh)
            if p and p.get("stops") and p["stops"][0]["lap"] == lap:
                options.append(p)
        if options:
            break
    if not options:
        return None
    best = min(options, key=lambda p: (bool(p.get("tyre_risk")), p["est_time_cost_s"]))
    plan = dict(best, id=PLAN_ID, key=PLAN_KEY, name=PLAN_NAME, stops=[dict(s) for s in best["stops"]])
    plan["fresh_tyres"] = bool(plan["stops"][0].get("new_tyres"))
    plan["for_tyres"] = False
    if walk is not None:
        walk(plan["stops"], plan.get("save_pct") or 0.0)
    costs = [p["est_time_cost_s"] for p in plans if _num(p.get("est_time_cost_s")) is not None]
    plan["vs_best_s"] = round(plan["est_time_cost_s"] - min(costs), 1) if costs else 0.0
    # The plan in force: the locked plan (by its key), else the race plan followed, else the recommended one.
    cmp_cost, cmp_name = None, None
    rp = race_plan if isinstance(race_plan, dict) and _num(race_plan.get("est_time_cost_s")) is not None else None
    if locked:
        cmp_plan = next((p for p in plans if p.get("key") == locked.get("key")), None)
        if cmp_plan is not None:
            cmp_cost, cmp_name = _num(cmp_plan.get("est_time_cost_s")), f"plan {cmp_plan['id']}"
        else:                                    # not among A, B, C: the locked plan as followed now
            cmp_cost = _num(locked_cost)
            cmp_name = f"the locked plan, {locked.get('name') or ''}".rstrip(", ")
    elif rp is not None:
        name = str(rp.get("name") or "").strip()
        cmp_cost, cmp_name = _num(rp["est_time_cost_s"]), f"{RACE_PLAN_WORDS}, {name}" if name else RACE_PLAN_WORDS
    elif plans:
        cmp_plan = next((p for p in plans if p.get("id") == recommended), None) or \
            min(plans, key=lambda p: p["est_time_cost_s"])
        cmp_cost, cmp_name = _num(cmp_plan.get("est_time_cost_s")), f"plan {cmp_plan['id']}"
    delta = None if cmp_cost is None else round(plan["est_time_cost_s"] - cmp_cost, 1)
    first = plan["stops"][0]
    a = race.get("assume")
    lane = _num(getattr(a, "pit_lane_loss_s", None)) or 0.0
    repair = _num(first.get("repair_s")) or 0.0
    stop_s = _num(first.get("est_stop_s")) or 0.0
    r = first.get("rejoin") or None
    # The room in the tank at the stop: the capacity less the fuel still in it at the box lap.
    cap, fuel_now, in_laps = _num(race.get("capacity_l")), _num(race.get("fuel_l")), _num(first.get("in_laps"))
    space = None
    if cap and fuel_now is not None and in_laps is not None:
        space = round(max(0.0, cap - max(0.0, fuel_now - in_laps * race["fuel_per_lap"])), 1)
    left = _num(race.get("laps_to_finish"))
    plan["ask"] = {
        "box_lap": first["lap"], "box_words": box_words(first["lap"], cur),
        "fuel_l": None if first.get("fuel_ratio") is not None else round(_num(first.get("add_l")) or 0.0, 1),
        "fuel_ratio": first.get("fuel_ratio"), "energy_to_pct": first.get("energy_to_pct"),
        # As the box calls say the fuel: the laps the energy lasts, and on a fuel-ratio car the
        # litres the cockpit shows after the stop.
        "energy_laps": first.get("energy_laps"),
        "fuel_after_l": first.get("fuel_after_l") if first.get("fuel_ratio") is not None else None,
        "new_tyres": bool(first.get("new_tyres")), "corners": list(WHEELS) if first.get("new_tyres") else [],
        "compound": first.get("compound") if first.get("compound_change") else None,
        "damage": (race.get("repair_s") or 0.0) > 0, "repair": repair > 0, "repair_s": round(repair, 1),
        "stop_s": round(stop_s, 1), "lane_s": round(lane, 1), "stand_s": round(max(0.0, stop_s - lane - repair), 1),
        "rejoin": _ask_rejoin(r, multi),
        "stops_after": len(plan["stops"]) - 1,
        "next_stop_lap": plan["stops"][1]["lap"] if len(plan["stops"]) > 1 else None,
        "compare": None if cmp_name is None else {"name": cmp_name, "delta_s": delta,
                                                  "est_time_cost_s": None if cmp_cost is None else round(cmp_cost, 1)},
        "source": "calculated", "headline": f"{box_words(first['lap'], cur)}.",
        # For checking Claude's answer (validate): the tank, the room in it at the stop, the cars
        # in the race (or the class), the last lap a later stop can be on.
        "capacity_l": cap, "space_l": space, "field": field if isinstance(field, int) and field > 0 else None,
        "multi": bool(multi),
        "last_stop_lap": None if left is None else first["lap"] + max(1, math.ceil(left)),
    }
    return plan


def box_words(lap: int, cur: int) -> str:
    return "Box this lap" if lap <= cur else "Box next lap" if lap == cur + 1 else f"Box lap {lap}"


def app_headline(ask: dict) -> str:
    """The app's own headline for a plan of Claude's choices, in place of a headline of Claude's that
    gives what the plan does not (validate): the box words and the tyres as the box calls say them,
    "Box next lap. All New Mediums.", "Box this lap. Front Mediums. Keep Rears." ("Box", never "Pit")."""
    return f"{ask.get('box_words') or 'Box next lap'}. {tyre_words(ask)}"


# -- Claude's answer ---------------------------------------------------------------------------------

def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf")


def _pick(corners) -> bool | tuple:
    """Corners as plans.fixed_plan takes a stop's tyres: True (all four), False (none), else the
    corners changed (FL FR RL RR order)."""
    got = tuple(w for w in WHEELS if w in (corners or ()))
    return True if len(got) == 4 else False if not got else got


def _choices(ask: dict) -> dict:
    """The choices in an Ask Bernie plan (its "ask" block), as app_sums and same_choices take them."""
    return {"fuel_l": ask.get("fuel_l"), "energy_to_pct": ask.get("energy_to_pct"),
            "corners": [w for w in WHEELS if w in (ask.get("corners") or ())], "compound": ask.get("compound"),
            "repair": bool(ask.get("repair")), "next_stop_lap": ask.get("next_stop_lap")}


def same_choices(a: dict, b: dict) -> bool:
    """Two sets of choices (_choices) that make the same stop: the same fill and energy (to 0.05), the
    same corners and kind of tyre, the same repair and the same next stop."""
    for k in ("fuel_l", "energy_to_pct"):
        x, y = a.get(k), b.get(k)
        if (x is None) != (y is None) or (x is not None and abs(float(x) - float(y)) >= 0.05):
            return False
    return all(a.get(k) == b.get(k) for k in ("corners", "compound", "repair", "next_stop_lap"))


def app_sums(calc: dict, choice: dict, *, fixed, field=None, pace: float | None = None) -> dict:
    """The app's own sums for Claude's choices at the stop of the calculated plan `calc` (calc_plan):
    `choice` as _choices gives them. `fixed(stop_laps, new_tyres, first_fill, repair, free_after,
    keep_kind)` is plans.fixed_plan on the race numbers `calc` was worked out from (Engineer.ask_sums);
    `field` and `pace` are that update's rejoin field (rejoin.Field) and the lap time the stop's rejoin
    was worked out at.

    The race is walked twice by the same sums, with the box at `calc`'s lap: once with the app's own
    choices, once with Claude's (its fill or energy, its corners, its repair, its next stop, the stops
    after that as long as the car allows). What the stop takes and what the race costs differ by what
    those two walks differ by, so the app's own figures are where both start: the stop's time is the
    app's plus the difference, the car comes out that much later or sooner and where it rejoins is
    the rejoin field's own sum for that moment (Field.rejoin: its range, the cars and gaps around, and
    the cars due to stop by then counted), and the time against the plan in force is the app's
    comparison plus the race's difference. With another kind of tyre than the app's at this stop
    (Claude keeps the kind the app changes, or changes it where the app does not) the race on the other
    kind is not in these sums: the stop is timed with Claude's tyres and the race is compared on the
    stop alone.

    Returns {"stop_s", "rejoin" (Field.rejoin's, or None with no field), "cost_delta_s", "plan" (the
    walk with Claude's choices: its stops after this one are said)}. Raises ValueError, in plain words,
    when Claude's choices do not work by these sums: its fill does not reach its next stop, or the
    finish when it says there is none."""
    ask, stops = calc["ask"], calc["stops"]
    first = stops[0]
    box = ask["box_lap"]
    ratio = first.get("fuel_ratio")

    def walk(c: dict, keep_kind: bool = False) -> dict | None:
        nxt = c.get("next_stop_lap")
        fill = {"add_l": None if ratio is not None else c.get("fuel_l"), "energy_to_pct": c.get("energy_to_pct"),
                "fuel_ratio": ratio}
        got = fixed([box] + ([nxt] if nxt is not None else []), [_pick(c.get("corners"))], fill,
                    bool(c.get("repair")), nxt is not None, keep_kind)
        return got if got and got.get("stops") and got["stops"][0]["lap"] == box else None

    own = _choices(ask)
    other_kind = choice.get("compound") != own["compound"]
    mine = walk(choice, keep_kind=other_kind and own["compound"] is not None)
    if mine is None:
        nxt = choice.get("next_stop_lap")
        raise ValueError(f"by the app's sums that fill does not reach lap {nxt}" if nxt is not None
                         else "by the app's sums that fill does not reach the finish")
    base = walk(own)
    if base is not None:
        d_stop = mine["stops"][0]["est_stop_s"] - base["stops"][0]["est_stop_s"]
        d_cost = mine["est_time_cost_s"] - base["est_time_cost_s"]
    else:                                        # (not walked again: the app's own plan as it is)
        d_stop = mine["stops"][0]["est_stop_s"] - first["est_stop_s"]
        d_cost = mine["est_time_cost_s"] - calc["est_time_cost_s"]
    if other_kind:
        d_cost = d_stop
    stop_s = max(0.0, first["est_stop_s"] + d_stop)
    r0 = first.get("rejoin")
    r = None
    if r0 and abs(d_stop) < 0.05:
        r = r0                                   # out at the same moment: the app's own rejoin
    elif r0 and field is not None and pace and r0.get("t_s") is not None:
        t = r0["t_s"] + (stop_s - first["est_stop_s"])
        r = field.rejoin(t, box, pace)
        r["t_s"] = round(t, 1)
    return {"stop_s": stop_s, "rejoin": r, "cost_delta_s": d_cost, "plan": mine}


def validate(data, calc: dict, *, capacity_l: float | None = None, sums=None, context=None,
             dropped: list | None = None) -> dict:
    """Claude's answer checked against SCHEMA and the race, as the plan to say and lock: a copy of the
    calculated plan with Claude's choices in it and the app's own figures for them. Raises ValueError
    (in plain words) when any of it is out of range: then the calculated plan is said instead. The
    ranges: litres no more than the room in the tank at the stop (`space_l`, else the tank's capacity),
    and the next stop after this one and before the finish. The tyres: a change the box calls can say
    in their fixed words (corners_said: never three tyres or two across the car), and never a tyre the
    car does not have, in the compound, the headline or the reason (the calculated plan's "tyre_kinds"
    and "tyre_list": car_tyres; an Inter on a GT3 is refused).

    Claude makes the call, every number comes from the app: a stop time, a rejoin or a time against the
    current plan in the answer (an older shape had them) is never used. Choices that are the app's own
    (same_choices) keep the app's figures unchanged; any other choice is worked out by `sums(choices)`
    (app_sums, made by Engineer.ask_sums): the stop's time, the rejoin with its range, the stops after
    and the comparison. Other choices with no sums to work them out are refused (ValueError), and so
    are choices the sums say do not work.

    Claude's words are checked last, against the app's own figures for the plan as shown (claudewords:
    the plan's figures, and the race picture Claude was sent, `context`, Engineer.ask_payload): a
    headline that gives a place, a lap, a car, litres, percent, seconds or tyres the plan does not have,
    or says the opposite (gain or lose, ahead or behind, box or stay out), gives way to the app's own
    (app_headline: "Box next lap. All New Mediums."), and so does one that says "Pit"; each sentence
    of the reason that does is dropped, the rest kept. What was dropped is put in `dropped` (each
    {"part": "headline" or "reason", "words", "why"}) for the radio log."""
    if not isinstance(data, dict):
        raise ValueError("not an object")
    missing = [k for k in CHOICES if k not in data]
    if missing:
        raise ValueError(f"missing {missing[0]}")
    ask = calc["ask"]
    capacity_l = capacity_l or ask.get("capacity_l")
    room = ask.get("space_l") if ask.get("space_l") is not None else capacity_l
    fuel = data["fuel_l"]
    if fuel is not None:
        if not _is_num(fuel) or fuel < 0 or (capacity_l and fuel > capacity_l + 0.5):
            raise ValueError("fuel out of range")
        if room is not None and fuel > room + 1.0:
            raise ValueError(f"more fuel than the tank takes ({room:.0f} L of room at the stop)")
    energy = data["energy_to_pct"]
    if energy is not None and (not _is_num(energy) or not 0 <= energy <= 100):
        raise ValueError("energy out of range")
    corners = data["corners"]
    if not isinstance(corners, list) or any(c not in WHEELS for c in corners) or len(set(corners)) != len(corners):
        raise ValueError("corners must be FL, FR, RL, RR")
    if not corners_said(corners):
        raise ValueError("a tyre change the calls cannot say (three tyres, or two across the car)")
    reason = data.get("reason")
    if not isinstance(data["headline"], str) or (data["compound"] is not None and not isinstance(data["compound"], str)) \
            or (reason is not None and not isinstance(reason, str)):
        raise ValueError("headline, reason and compound must be text")
    # Never a tyre this car does not have (Engineer.ask_plan puts what it has in: car_tyres).
    kinds, names = ask.get("tyre_kinds"), ask.get("tyre_list")
    if isinstance(data["compound"], str) and data["compound"].strip():
        cat = compound_category(data["compound"])
        if (kinds and cat in CATS and cat not in kinds) or missing_tyre(data["compound"], kinds, names, field=True):
            raise ValueError(f"a tyre this car does not have ({data['compound'].strip()[:20]})")
    gone = missing_tyre(data.get("headline"), kinds, names) or missing_tyre(reason, kinds, names)
    if gone:
        raise ValueError(f"named a tyre this car does not have ({gone})")
    if not isinstance(data["repair"], bool):
        raise ValueError("repair must be true or false")
    nxt = data["next_stop_lap"]
    if nxt is not None and (isinstance(nxt, bool) or not isinstance(nxt, int) or nxt <= ask["box_lap"]):
        raise ValueError("next stop must come after this one")
    if nxt is not None and ask.get("last_stop_lap") is not None and nxt > ask["last_stop_lap"]:
        raise ValueError("next stop after the finish")

    plan = copy.deepcopy(calc)
    new = plan["ask"]
    own = _choices(new)
    corners = [w for w in WHEELS if w in corners]
    if new["fuel_ratio"] is None and fuel is not None:
        new["fuel_l"] = round(float(fuel), 1)
    if new["energy_to_pct"] is not None and energy is not None:
        new["energy_to_pct"] = round(float(energy), 1)
    new["corners"], new["new_tyres"] = corners, bool(corners)
    compound = (data["compound"] or "").strip()[:20] or None
    new["compound"] = compound.lower() if compound and compound.lower() in CAT_WORDS else new["compound"]
    new["repair"] = bool(data["repair"]) and new["damage"]
    new["next_stop_lap"] = nxt
    # The kind of tyre, as said (tyre_words): a kind only with all four corners changed ("All New
    # Wets."), else no change of kind at this stop, whatever the app's own plan had ("Keep These Tyres.",
    # "Front Mediums. Keep Rears."), so the box call and the screens name the tyres the plan said.
    kind = new["compound"] if len(corners) == 4 and new["compound"] in CAT_WORDS else None
    mine = dict(_choices(new), compound=kind)
    own["compound"] = own["compound"] if len(own["corners"]) == 4 else None
    if not same_choices(mine, own):
        # Claude's own choices: every figure the app's own sums for them (app_sums).
        if sums is None:
            raise ValueError("no sums here to work those choices out")
        got = sums(mine)
        new["stop_s"] = round(float(got["stop_s"]), 1)
        new["stand_s"] = round(max(0.0, new["stop_s"] - new["lane_s"] - (new["repair_s"] if new["repair"] else 0.0)), 1)
        new["rejoin"] = _ask_rejoin(got.get("rejoin"), bool(new.get("multi")))
        later = [dict(st) for st in got["plan"]["stops"][1:]]
        new["stops_after"] = len(later)
        new["next_stop_lap"] = later[0]["lap"] if later else None
        d = float(got["cost_delta_s"])
        plan["est_time_cost_s"] = round(calc["est_time_cost_s"] + d, 1)
        if _num(calc.get("vs_best_s")) is not None:
            plan["vs_best_s"] = round(calc["vs_best_s"] + d, 1)
        for k in ("tyre_risk", "min_tread_pct"):
            if k in got["plan"]:
                plan[k] = got["plan"][k]
        if new.get("compare") is not None and new["compare"].get("delta_s") is not None:
            new["compare"] = dict(new["compare"], delta_s=round(new["compare"]["delta_s"] + d, 1))
        plan["stops"] = plan["stops"][:1] + later
    else:
        new["next_stop_lap"] = own["next_stop_lap"]
    new["source"] = "claude"
    # What the lock takes at the stop (Engineer._guide puts it on the plan's first stop).
    first = plan["stops"][0]
    # The stop's time too: the screens show the one said (est_stop_s, the whole stop as in the plans).
    plan["take_set"] = {"lap": first["lap"], "new_tyres": new["new_tyres"], "corners": corners,
                        "compound": kind, "compound_change": kind is not None,
                        "repair": new["repair"] if new["damage"] else None, "est_stop_s": new["stop_s"]}
    if new["fuel_ratio"] is None and new["fuel_l"] is not None:
        plan["take_set"]["add_l"] = new["fuel_l"]
    if new["energy_to_pct"] is not None:
        plan["take_set"]["energy_to_pct"] = new["energy_to_pct"]
        # Claude's own energy target: its laps and litres, not the app's (said and shown with it).
        redo = refill(first, new["energy_to_pct"], capacity_l=capacity_l, space_l=ask.get("space_l"))
        plan["take_set"].update(redo)
        new.update(redo)
    plan["stops"][0] = take_stop(first, plan["take_set"])   # (the game's name for a new kind: Engineer._guide)
    plan["fresh_tyres"] = new["new_tyres"]
    # Claude's words, checked against the plan as now shown (claudewords). (A tyre figure given as worn
    # is said as left first: the driver reads % left, as the game shows tread.) A headline that fails
    # gives way to the app's own, and the Pit screen then leads with the box words alone (head_words);
    # a sentence of the reason that fails is dropped. Claude's choices stand either way.
    facts = claudewords.facts(plan, context)
    head = tyreleft.worn_to_left(data["headline"].strip()[:80])
    bad = claudewords.problems(head, facts, headline=True) if head else ["no headline"]
    lost = [{"part": "headline", "words": head, "why": "; ".join(bad)}] if bad and head else []
    new["headline"], new["headline_by"] = (app_headline(new), "app") if bad else (head, "claude")
    kept, cut = claudewords.keep_sentences(tyreleft.worn_to_left((reason or "").strip()[:200]), facts)
    new["reason"] = kept
    lost += [dict(d, part="reason") for d in cut]
    if dropped is not None:
        dropped.extend({"part": d["part"], "words": d["words"][:200], "why": d["why"][:160]} for d in lost)
    return plan


def take_stop(stop: dict, take_set: dict, names: dict | None = None) -> dict:
    """The locked plan's stop as followed now (Engineer._guide) with what Claude's plan takes there
    (validate's take_set): its fill, energy, corners, repair and stop time, and the kind of tyre as
    said: Claude's kind on four corners ("All New Wets."), else no change of kind at this stop, whatever
    the plan as followed now fits there ("Keep These Tyres." is not "All New Wets."). `names`: the game's
    name for each kind (TyreTracker.compound_names), for a kind the plan did not fit itself."""
    # (The laps and litres of Claude's own energy target are laid on even when not known: None, so the
    # app's figures for another energy are never said with it.)
    out = dict(stop, **{k: v for k, v in take_set.items()
                        if k not in ("lap", "compound", "compound_change")
                        and (v is not None or k in ("energy_laps", "fuel_after_l"))})
    if "compound_change" in take_set:
        kind = take_set.get("compound") if take_set["compound_change"] else None
        if kind is None:
            name = None
        elif stop.get("compound_change") and stop.get("compound") == kind:
            name = stop.get("compound_name")
        else:
            name = (names or {}).get(kind)
        out.update(compound=kind, compound_change=kind is not None, compound_name=name)
    return out


def refill(stop: dict, energy, *, capacity_l=None, space_l=None) -> dict:
    """The laps and the litres of a stop for another energy target (Claude's) than its own:
    {"energy_laps": the laps scale with the energy, "fuel_after_l": on a fuel-ratio car the game fills
    the tank to the energy x the ratio, never past the tank and never to less than is in it at the
    stop (the tank less `space_l`, the room then)}. None for what cannot be known; {} when the energy
    is the stop's own."""
    old = stop.get("energy_to_pct")
    if energy is None or old is None or abs(float(energy) - float(old)) < 0.05:
        return {}
    laps = stop.get("energy_laps")
    out = {"energy_laps": round(laps * energy / old, 1) if laps and old > 0 else None, "fuel_after_l": None}
    ratio = stop.get("fuel_ratio")
    if ratio is not None and capacity_l and space_l is not None:
        fuel_in = max(0.0, capacity_l - space_l)
        out["fuel_after_l"] = round(max(fuel_in, min(capacity_l, energy * ratio)), 1)
    return out


# -- the words -----------------------------------------------------------------------------------------

def _secs(x: float) -> str:
    n = int(round(abs(x)))
    return "under a second" if n < 1 else f"{n} second{'s' if n != 1 else ''}"


def tyre_words(ask: dict) -> str:
    """The tyres the plan fits, in the words the box calls use (pitcalls.tyre_words): "All New
    Mediums." ("tyre_name": the game's name for the compound on the car, put in by the Engineer;
    without it "All New Tyres."), "All New Wets.", "Front Mediums. Keep Rears.", "Just Front Left.",
    "Keep These Tyres.". A change of kind by the compound's own name, the first of that kind in the
    car's list ("tyre_list", put in by the Engineer): "All New Mediums.", never "All New Slicks."."""
    from .pitcalls import tyre_words as said     # (here: pitcalls is not needed to load this module)
    corners = [c for c in WHEELS if c in (ask.get("corners") or [])]
    kind = ask.get("compound") if ask.get("compound") in CAT_WORDS and len(corners) == 4 else None
    names = ask.get("tyre_list") if isinstance(ask.get("tyre_list"), list) else []
    name = next((str(n).strip() for n in names if isinstance(n, str) and compound_category(n) == kind), None) \
        if kind else None
    take = {"new_tyres": bool(corners), "corners": corners, "compound": kind, "compound_change": kind is not None,
            "compound_name": name}
    return said(take, ask.get("tyre_name")) + "."


def plan_words(plan: dict) -> str:
    """The plan as said: the box lap, the take, the repair, the stop, the rejoin, the stops after and
    the comparison, in short sentences ("Box", never "Pit")."""
    from .pitcalls import fuel_words             # (here: pitcalls is not needed to load this module)
    a = plan["ask"]
    bits = [a["box_words"] + "."]
    # The fuel as the box calls say it, in the game's order: "Energy to 100 percent, 30 laps. Fuel
    # ratio 0.82. 82 litres." (a car on litres alone: "Fuel, 42 litres.").
    if a.get("fuel_ratio") is not None or a.get("fuel_l") is not None:
        bits.append(fuel_words({"energy_to_pct": a.get("energy_to_pct"), "energy_laps": a.get("energy_laps"),
                                "fuel_ratio": a.get("fuel_ratio"), "fuel_after_l": a.get("fuel_after_l"),
                                "add_l": a.get("fuel_l")}))
    elif a.get("energy_to_pct") is not None:
        bits.append(f"Energy to {a['energy_to_pct']:.0f} percent.")
    bits.append(tyre_words(a))
    if a.get("damage"):
        bits.append(f"Repair, {_secs(a['repair_s'])}." if a.get("repair") else "No repair.")
    bits.append(f"Stop about {_secs(a['stop_s'])}.")
    r = a.get("rejoin")
    if r and r.get("place") is not None:
        lo, hi = r.get("lo") or r["place"], r.get("hi") or r["place"]
        where = f"P{lo} to P{hi}" if hi - lo >= 2 else f"about P{r['place']}" if hi > lo else f"P{r['place']}"
        line = f"Rejoin {where}{' in class' if r.get('multi') else ''}"
        near = []
        for key, word in (("ahead", "ahead"), ("behind", "behind")):
            s = r.get(key)
            if s and s.get("car") and s.get("gap_s") is not None:
                near.append(f"{s['car']} {_secs(s['gap_s'])} {word}")
        bits.append(line + (": " + ", ".join(near) if near else "") + ".")
    n, nxt = a.get("stops_after") or 0, a.get("next_stop_lap")
    if n <= 0:
        bits.append("No more stops.")
    elif n == 1:
        bits.append(f"One more stop, lap {nxt}." if nxt else "One more stop.")
    else:
        bits.append(f"{n} more stops, the next lap {nxt}." if nxt else f"{n} more stops.")
    c = a.get("compare")
    if c and c.get("delta_s") is not None:
        d = c["delta_s"]
        line = f"About the same as {c['name']}." if abs(d) < 3 else \
            f"{_secs(d)} {'quicker' if d < 0 else 'slower'} than {c['name']}."
        bits.append(line[:1].upper() + line[1:])          # "Plan A", not "plan a" (capitalize() lowers the rest)
    return " ".join(bits)


# When to box, in Claude's headline: "Box next lap", "box at the end of this lap", "Box lap 12", "Box now"
# (and "Pit ..." though it is asked for "Box"), then the same timing left after another word ("Box for
# wets next lap").
_BOX_WHEN = re.compile(r"\b(?:box|pit)(?:\s+(?:in|on|at))?\s+(?:(?:the\s+)?end\s+of\s+)?"
                       r"(?:(?:this|next)\s+lap|lap\s+\d+|now)\b", re.I)
_WHEN = re.compile(r"\s*\b(?:(?:at\s+)?(?:the\s+)?end\s+of\s+|on\s+)?(?:(?:this|next)\s+lap|lap\s+\d+)\b", re.I)


def head_words(ask: dict) -> str:
    """The plan's line on the pages: its box words first, the app's own, worked out on the lap in
    progress ("Box this lap" once the line is crossed, as said and locked), then Claude's headline when
    it adds something, with its own word on when to box taken out: it was worked out when Claude was
    asked, and says "Box next lap" still after the line. "Box this lap · Two lefts, no repair"."""
    box = ask.get("box_words") or ""
    if ask.get("source") != "claude" or ask.get("headline_by") == "app":
        return box                                   # the app's own headline: the box words lead, the take follows
    rest = _BOX_WHEN.sub(" ", ask.get("headline") or "")
    if re.search(r"\b(?:box|pit)\b", rest, re.I):
        rest = _WHEN.sub(" ", rest)
    rest = re.sub(r"\s+([,.;:!?])", r"\1", re.sub(r"\s+", " ", rest))
    rest = re.sub(r"^[\s,.;:!?\-–—]+|[\s,.;:!\-–—]+$", "", rest)
    if not re.search(r"[A-Za-z0-9]", rest) or rest.lower() == box.lower():
        return box
    return f"{box} · {rest[:1].upper()}{rest[1:]}"


def brief(plan: dict | None) -> dict | None:
    """The offer as the pages show it: the plan's own figures, no more, and `head`, the line they
    lead with (head_words)."""
    if not plan:
        return None
    a = plan["ask"]
    out = {k: a.get(k) for k in ("box_lap", "box_words", "fuel_l", "fuel_ratio", "energy_to_pct", "new_tyres",
                                 "corners", "compound", "damage", "repair", "repair_s", "stop_s", "lane_s",
                                 "stand_s", "rejoin", "stops_after", "next_stop_lap", "compare", "source",
                                 "headline", "reason")}
    out["head"] = head_words(a)
    # The tyres in the words the plan is said in (tyre_words, without the last full stop): the page
    # shows what the voice says, by the compound's own name ("All New Mediums", never "Slicks").
    out["tyres"] = tyre_words(a)[:-1]
    return out


# -- the press, the check, the offer --------------------------------------------------------------------

def _lap_of(engineer) -> int | None:
    """The lap in progress at the engineer's latest update (Engineer.ask_lap), or None."""
    try:
        lap = engineer.ask_lap()
    except Exception:                                # noqa: BLE001 - a test's engineer, or no update yet
        return None
    return lap if isinstance(lap, int) and not isinstance(lap, bool) else None


def _on_lap(plan: dict, lap: int | None) -> dict:
    """The plan with its box words worked out on `lap` (the lap in progress): "Box next lap" when it
    was worked out becomes "Box this lap" once the car has crossed the line. The app's own headline
    follows; Claude's is kept as its own words, and the pages lead with the box words (head_words)."""
    if lap is None:
        return plan
    a = plan["ask"]
    words = box_words(a["box_lap"], lap)
    if words == a.get("box_words"):
        return plan
    new = dict(a, box_words=words)
    if a.get("source") != "claude":
        new["headline"] = f"{words}."
    elif a.get("headline_by") == "app":
        new["headline"] = app_headline(new)       # the app's own headline in place of Claude's
    return dict(plan, ask=new)


def _count(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def situation_changes(before: dict | None, now: dict | None) -> list[str]:
    """What has changed for the car since Claude was asked (Engineer.ask_situation, then and now),
    for the radio log: the car in the pit lane, a pit stop made, the damage level or the repair
    seconds up (REPAIR_RISE_S or more), a new puncture, a wheel or the bodywork off. [] when nothing
    did, or either is not known (an engineer without ask_situation): the answer then stands."""
    if not isinstance(before, dict) or not isinstance(now, dict):
        return []
    out = []
    if now.get("in_pit"):
        out.append("in the pit lane")
    stops0, stops1 = _count(before.get("pit_stops")), _count(now.get("pit_stops"))
    if stops0 is not None and stops1 is not None and stops1 > stops0:
        out.append("a pit stop made")
    lvl0, lvl1 = _count(before.get("damage")) or 0.0, _count(now.get("damage")) or 0.0
    if lvl1 > lvl0:
        out.append(f"damage {lvl0:g} to {lvl1:g}")
    rep0, rep1 = _count(before.get("repair_s")) or 0.0, _count(now.get("repair_s")) or 0.0
    if rep1 >= rep0 + REPAIR_RISE_S:
        out.append(f"repair {rep0:.0f} s to {rep1:.0f} s")
    flat = [w for w in WHEELS if w in (now.get("punctured") or []) and w not in (before.get("punctured") or [])]
    if flat:
        out.append("puncture " + " ".join(flat))
    off = [w for w in WHEELS if w in (now.get("lost_wheels") or []) and w not in (before.get("lost_wheels") or [])]
    if off:
        out.append("wheel off " + " ".join(off))
    if now.get("lost_bodywork") and not before.get("lost_bodywork"):
        out.append("bodywork off")
    return out


class AskBernie:
    """The state of one ask: "idle", "checking" (worked out, Claude perhaps asked) or "offered" (said,
    waiting for the lock). Safe to use from the keys' thread, the web server's and the poll loop's.
    `clock` and `thread` are for the tests (a fake clock, a thread that runs at once or never)."""

    def __init__(self, on: bool = True, strategist=None, *, clock=time.monotonic, thread=threading.Thread,
                 wait_s: float = CLAUDE_WAIT_S, window_s: float = LOCK_WINDOW_S, say_max_s: float = SAY_MAX_S,
                 system: str = SYSTEM, schema: dict = SCHEMA):
        self.on = bool(on)
        self.strategist = strategist
        self.clock, self.thread = clock, thread
        self.wait_s, self.window_s, self.say_max_s = wait_s, window_s, say_max_s
        self.system, self.schema = system, schema
        self.phase = "idle"
        self._lock = threading.Lock()
        self._job: dict | None = None
        self._offer: dict | None = None
        self._events: list[dict] = []            # for the radio log (server.py): lapse, recheck, missed, changed
        self._asked_at: float | None = None      # when Claude was first asked for this press (answering())
        self._pressed_at: float | None = None    # ... and the press itself (before Claude is asked)
        self.last: dict | None = None            # the last offer's end: {"what": "locked" | "lapsed" | "missed", ...}

    # -- the switch, the reset ----------------------------------------------------------------------
    def set_on(self, on: bool) -> None:
        with self._lock:
            self.on = bool(on)
            if not self.on:
                self.phase, self._job, self._offer, self._asked_at = "idle", None, None, None

    def reset(self) -> None:
        """A new session: nothing asked, nothing on offer (a late Claude answer is dropped)."""
        with self._lock:
            self.phase, self._job, self._offer, self.last = "idle", None, None, None
            self._asked_at = None
            self._events.clear()

    def claude_ready(self) -> bool:
        return claude_usable(self.strategist)

    # -- presses ------------------------------------------------------------------------------------
    def press(self) -> str:
        """The key or the button: "ask" (a new check starts: say CHECKING_WORDS), "lock" (an offer is
        open: lock it), "ignored" (checking already) or "off"."""
        with self._lock:
            if not self.on:
                return "off"
            now = self.clock()
            if self.phase == "checking":
                return "ignored"
            if self.phase == "offered":
                if not self._expired(now):
                    return "lock"
                self._lapse(now)
            self.phase, self._asked_at, self._pressed_at = "checking", None, now
            self._job = {"at": now, "calc": None, "claude": None, "claude_at": None, "answer": None, "error": None}
            return "ask"

    def answering(self) -> bool:
        """The plan is being worked out: from the press until it is handed to the voice, and at most
        `wait_s` (CLAUDE_WAIT_S) from the moment Claude was first asked for this press (before that,
        from the press; a plan worked out again because its box lap went by does not start it again).
        While True the server holds the routine calls (QUIET_WHY), so none is cut off by the plan.
        (QUIET_SLACK_S past the 20 s: the update that hands over the app's own sums at 20 s reads the
        clock a moment before this does, so the quiet never ends just ahead of that plan.)"""
        with self._lock:
            if self.phase != "checking" or self._job is None:
                return False
            start = self._asked_at if self._asked_at is not None else self._pressed_at
            return start is None or self.clock() - start <= self.wait_s + QUIET_SLACK_S

    def lock(self, how: str = "key", lap: int | None = None) -> dict | None:
        """Take the plan on offer for locking: the plan (for Engineer.select_plan), with its box words
        as they stand on `lap` (the lap in progress), or None when none is open (never offered, lapsed
        or locked already) or its box lap has gone by (an event "missed": say MISSED_WORDS)."""
        with self._lock:
            now = self.clock()
            if self.phase != "offered" or self._offer is None:
                return None
            if self._expired(now):
                self._lapse(now)
                return None
            offer = self._offer
            self.phase, self._offer = "idle", None
            box_lap = offer["plan"]["ask"]["box_lap"]
            if lap is not None and box_lap < lap:
                self.last = {"what": "missed", "how": how, "source": offer["source"], "box_lap": box_lap}
                self._events.append({"what": "missed", "how": how, "source": offer["source"], "box_lap": box_lap,
                                     "lap_now": lap})
                return None
            self.last = {"what": "locked", "how": how, "source": offer["source"], "box_lap": box_lap}
            return _on_lap(offer["plan"], lap)

    def missed(self) -> bool:
        """The last lock found the plan's box lap gone by."""
        with self._lock:
            return bool(self.last and self.last.get("what") == "missed")

    def offered(self) -> dict | None:
        with self._lock:
            return None if self._offer is None else self._offer["plan"]

    # -- the poll loop ------------------------------------------------------------------------------
    def tick(self, engineer) -> dict | None:
        """Once an update (server.py, on the poll loop's thread, after Engineer.update): works the plan
        out, asks Claude, waits for it, lapses an offer. Returns what to say, or None:
        {"words", "source" ("claude", "calculated", "fallback", "none"), "plan", "why"}."""
        now = self.clock()
        with self._lock:
            if self.phase == "offered":
                if self._expired(now):
                    self._lapse(now)
                return None
            if self.phase != "checking" or self._job is None:
                return None
            job = self._job
            first = job["calc"] is None
        lap = _lap_of(engineer)
        if first:
            try:
                in_pit = bool(engineer.ask_in_pit())
                calc = None if in_pit else engineer.ask_plan()
            except Exception as exc:                 # noqa: BLE001 - never stop the poll loop
                in_pit, calc = False, None
                job["error"] = type(exc).__name__
            if calc is None:
                return self._finish(job, None, "none", why=IN_PIT_WORDS if in_pit else NO_PLAN_WORDS)
            job["calc"] = calc
            # The car as it was when Claude is asked: looked at again when the answer is ready.
            job["seen"], job["changed"] = self._situation(engineer), []
            if not self.claude_ready():
                return self._finish(job, calc, "calculated", lap=lap)
            try:
                payload = engineer.ask_payload(calc)
            except Exception as exc:                 # noqa: BLE001
                return self._finish(job, calc, "fallback", why=f"no race picture ({type(exc).__name__})", lap=lap)
            # The app's own sums for whatever Claude chooses (app_sums), on this update's numbers, the
            # very ones the calculated plan was worked out from (Engineer.ask_sums). None: an engineer
            # without them, and then only the app's own choices can be said.
            sums = None
            make = getattr(engineer, "ask_sums", None)
            if callable(make):
                try:
                    sums = make(calc)
                except Exception:                    # noqa: BLE001 - never stop the poll loop
                    sums = None
            with self._lock:
                job["claude"], job["claude_at"] = "waiting", now
                if self._asked_at is None:
                    self._asked_at = now
            capacity = calc["ask"].get("capacity_l")
            self.thread(target=self._ask_claude, args=(job, payload, calc, capacity, sums), daemon=True,
                        name="ask-bernie").start()
        # The car since Claude was asked, at every update while it answers (a stop made and the car
        # out again within the wait is still seen).
        for c in situation_changes(job.get("seen"), self._situation(engineer)):
            if c not in job.setdefault("changed", []):
                job["changed"].append(c)
        with self._lock:
            state, answer, error = job["claude"], job["answer"], job["error"]
        if state == "waiting" and now - job["claude_at"] > self.wait_s:
            with self._lock:
                job["claude"] = "late"
            state = "late"
        if state in ("answered", "failed", "late") and job.get("changed"):
            failed = error if state == "failed" else f"no answer in {self.wait_s:.0f} s" if state == "late" else None
            return self._again(job, engineer, state, lap, failed)
        if state == "answered":
            return self._finish(job, answer, "claude", lap=lap)
        if state == "failed":
            return self._finish(job, job["calc"], "fallback", why=error, lap=lap)
        if state == "late":
            return self._finish(job, job["calc"], "fallback", why=f"no answer in {self.wait_s:.0f} s", lap=lap)
        return None

    @staticmethod
    def _situation(engineer) -> dict | None:
        """Engineer.ask_situation, or None (an engineer without it, or no update yet)."""
        look = getattr(engineer, "ask_situation", None)
        if not callable(look):
            return None
        try:
            got = look()
        except Exception:                            # noqa: BLE001 - never stop the poll loop
            return None
        return got if isinstance(got, dict) else None

    def _again(self, job: dict, engineer, state: str, lap: int | None, failed: str | None = None) -> dict | None:
        """The answer is ready (Claude's, or the app's own sums for a failed or late one) but the car
        has gone into the pit lane, made a stop or taken new damage since Claude was asked: that
        answer is dropped ("changed" in the radio log) and the app's own plan is worked out again on
        the car as it is now, said as the app's own (no FALLBACK_WORDS: Claude did not fail), or
        IN_PIT_WORDS in the pit lane, as a press there would. `failed`: why Claude gave no answer (a
        failed call or 20 s up), kept in the radio log's "changed" line as `claude_why`."""
        dropped = "claude" if state == "answered" else "fallback"
        try:
            in_pit = bool(engineer.ask_in_pit())
            calc = None if in_pit else engineer.ask_plan()
        except Exception:                            # noqa: BLE001 - never stop the poll loop
            in_pit, calc = False, None
        with self._lock:
            if job is not self._job:
                return None                          # switched off or a new session meanwhile
            self._events.append({"what": "changed", "source": dropped, "box_lap": job["calc"]["ask"]["box_lap"],
                                 "changes": list(job["changed"]), "lap_now": lap, "claude_why": failed})
        if calc is None:
            return self._finish(job, None, "none", why=IN_PIT_WORDS if in_pit else NO_PLAN_WORDS)
        return self._finish(job, calc, "calculated", why=f"{CHANGED_WHY}: {', '.join(job['changed'])}", lap=lap)

    def _ask_claude(self, job: dict, payload: dict, calc: dict, capacity, sums=None) -> None:
        try:
            data = self.strategist.ask_once(self.system, self.schema, payload, timeout_s=self.wait_s)
            # Claude's words checked against the plan as shown and the race picture it was sent: what
            # does not agree is dropped (claudewords) and goes in the radio log ("reworded").
            dropped: list[dict] = []
            plan = validate(data, calc, capacity_l=capacity, sums=sums, context=payload, dropped=dropped)
            # The headline is read out. In a game with no full-course yellow (the race picture's
            # `full_course_yellow` is None: Le Mans Ultimate) one that names a full-course yellow, a
            # safety car, a caution or any yellow at all ("Box now under the yellow": the same test
            # as the plan picker's, strategist.no_yellow_words) is not said: the app's own plan is.
            # (Claude's headline is in the plan's "ask" block: validate puts it there. Its own words are
            # looked at too: a headline or a sentence that fails the check is not shown, the app's own
            # headline is, but the answer still rests on a yellow.)
            race = payload.get("race") if isinstance(payload, dict) else None
            words = [(plan.get("ask") or {}).get(k) for k in ("headline", "reason")]
            words += [data.get(k) for k in ("headline", "reason")] if isinstance(data, dict) else []
            if isinstance(race, dict) and "full_course_yellow" in race and race["full_course_yellow"] is None \
                    and any(names_neutralisation(w, any_yellow=True) for w in words if isinstance(w, str)):
                raise ValueError("named a full-course yellow in a game that has none")
        except Exception as exc:                     # noqa: BLE001 - any failure: the app's own sums
            why = str(exc) if exc.__class__.__name__ in ("AskError", "ValueError") else type(exc).__name__
            with self._lock:
                if job is self._job and job["claude"] == "waiting":
                    job["claude"], job["error"] = "failed", why[:120]
            return
        with self._lock:
            if job is self._job and job["claude"] == "waiting":
                job["claude"], job["answer"] = "answered", plan
                if dropped:
                    a = plan["ask"]
                    self._events.append({"what": "reworded", "source": "claude", "box_lap": a.get("box_lap"),
                                         "headline": a.get("headline_by"), "dropped": dropped})

    def _finish(self, job: dict, plan: dict | None, source: str, why: str | None = None,
                lap: int | None = None) -> dict | None:
        """The plan to say. `lap`: the lap in progress now. The box words are worked out on it ("Box
        this lap" once the line is crossed); a box lap already gone by (the answer took past the end
        of it) is worked out again once, from this lap, and then is not offered at all."""
        now = self.clock()
        with self._lock:
            if job is not self._job:
                return None                          # switched off or a new session meanwhile
            self._job = None
            if plan is not None and lap is not None and plan["ask"]["box_lap"] < lap:
                gone = plan["ask"]["box_lap"]
                self._events.append({"what": "recheck", "source": source, "box_lap": gone, "lap_now": lap})
                if not job.get("again"):             # a new job: a late answer to the old one is dropped
                    self._job = {"at": now, "calc": None, "claude": None, "claude_at": None, "answer": None,
                                 "error": None, "again": True}
                    return None
                self.phase = "idle"
                return {"words": MISSED_WORDS, "source": "none", "plan": None, "why": f"box lap {gone} went by"}
            if plan is None:
                self.phase = "idle"
                return {"words": why or NO_PLAN_WORDS, "source": "none", "plan": None, "why": why}
            plan = _on_lap(dict(plan, ask=dict(plan["ask"], source=source)), lap)
            words = plan_words(plan) + " " + LOCK_PROMPT
            if source == "fallback":
                words = FALLBACK_WORDS + " " + words
            self.phase = "offered"
            self._offer = {"plan": plan, "source": source, "words": words, "cid": None, "handed_at": now,
                           "window_from": None, "why": why}
            return {"words": words, "source": source, "plan": plan, "why": why}

    # -- the voice ----------------------------------------------------------------------------------
    def said(self, cid, ok: bool) -> None:
        """The plan's line was handed to the voice as call `cid` (ok False: not said, the voice is
        off): the window starts when the voice is done with it, or now."""
        with self._lock:
            if self._offer is None:
                return
            self._offer["cid"] = cid
            if not ok:
                self._offer["window_from"] = self.clock()

    def voice_event(self, cid, status: str) -> None:
        """The voice's report on a line (server._voice_event): the plan's line finished, cut, dropped
        or failed starts the 15 seconds."""
        if status not in ("done", "interrupted", "dropped", "error"):
            return
        with self._lock:
            o = self._offer
            if o is not None and cid is not None and o["cid"] == cid and o["window_from"] is None:
                o["window_from"] = self.clock()

    # -- the window ---------------------------------------------------------------------------------
    def _expired(self, now: float) -> bool:
        o = self._offer
        if o is None:
            return True
        start = o["window_from"]
        if start is None:
            if now - o["handed_at"] <= self.say_max_s:
                return False                         # still being said
            start = o["handed_at"] + self.say_max_s
        return now - start > self.window_s

    def _lapse(self, now: float) -> None:
        o = self._offer
        self.phase, self._offer = "idle", None
        if o is not None:
            self.last = {"what": "lapsed", "source": o["source"], "box_lap": o["plan"]["ask"]["box_lap"]}
            self._events.append({"what": "lapse", "source": o["source"], "box_lap": o["plan"]["ask"]["box_lap"]})

    def take_events(self) -> list[dict]:
        with self._lock:
            out, self._events = self._events, []
            return out

    def state(self, lap: int | None = None) -> dict:
        """The pages' "bernie" block: the switch, the phase, whether Claude will answer, the plan on
        offer (its box words as they stand on `lap`, the lap in progress) and the seconds left to lock
        it (None while it is still being said)."""
        with self._lock:
            now = self.clock()
            if self.phase == "offered" and self._expired(now):
                self._lapse(now)
            o = self._offer
            left = None
            if o is not None and o["window_from"] is not None:
                left = max(0.0, self.window_s - (now - o["window_from"]))
            return {"on": self.on, "phase": self.phase, "claude": self.claude_ready(),
                    "plan": brief(_on_lap(o["plan"], lap)) if o else None, "source": o["source"] if o else None,
                    "lock_left_s": None if left is None else round(left, 1),
                    "window_s": self.window_s, "last": self.last}
