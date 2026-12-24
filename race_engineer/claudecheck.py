"""Bernie (Claude) checks the race plan: before the race, in the Race Day Brief, and in the race while it
is wet. Both need the Claude link: a key, and the start window's "Ask Claude to pick between the plans"
tick (--no-claude switches the link off). Without it nothing here asks anything, and the calculated
plans and the race engine's own sums go on as ever: Claude never stands between the driver and a plan.

Before the race: "Ask Bernie to check these plans" (check_plans, the Race Day Brief's step 3). Claude
reads Plans A, B and C as worked out (raceday.plan_race), the practice figures and when they were
measured, each corner's tread left (% left, as the driver reads it: never % worn), the track temperature
and the race length, and says which plan it would
run and why, in a few lines, and what to watch. It never changes a number: anything else it suggests (a
stop moved, a front-only change) is shown as words only, and any change the driver then makes goes
through the same checks as their own. The answer is refused, and the calculated plans stay as they are
("Bernie could not answer: calculated plan shown."), when it picks a plan that is not on the cards, counts
on a yellow flag, a safety car or a full-course yellow in a game that has none (Le Mans Ultimate has
neither: only local yellows that slow nobody), or names a tyre the car does not have (a GT3 has Mediums
and Wets only).

In the race: the rain check (RainCheck, driven by the Engineer). While it is wet (raining, or the track
10 % wet or more: weather.TRACK_WET_FROM) and the race plan picked with Execute Race Plan is followed
with nothing locked, Claude re-checks that plan when it turns wet, every EVERY_LAPS laps after that, and
every time Ask Bernie is pressed; and once more when the track turns dry again. It answers with the
plan's stops still to make (keep it, or box laps and new or kept tyres at each) and the way the weather
is swinging. The answer is checked here (check_rain) and then worked out by the race engine itself
(plans.fixed_plan, from the live numbers, with the margins every fill carries): only a plan the engine
can drive is taken up ("Plan changed. Box lap 18." on the radio, "Plan changed. Bernie re-checked the
plan in the rain." on Main), else the plan is kept and Main says so. A swing to wetter or drier is said
once, by the compound's own name ("The track is drying: Mediums may be needed soon."); the change of
tyre kind itself stays with the lap-time crossover, which needs no key. Each check is one more API call
in a wet race.

Standard library only; the Claude link is strategist.Strategist (ask_once), handed in.
"""
from __future__ import annotations

import math
import threading
import time

from .bernie import car_tyres, claude_usable, missing_tyre
from .strategist import GAME_TEXT, names_neutralisation
from . import tyreleft

# -- before the race: Ask Bernie to check these plans -------------------------------------------------

CHECK_BUTTON = "Ask Bernie to check these plans"
CHECKING_WORDS = "Bernie is checking the plans..."
CHECK_FAIL_WORDS = "Bernie could not answer: calculated plan shown."
NO_LINK_WORDS = ("Calculated plan (no API). For Bernie's check, tick \"Ask Claude to pick between the plans\" "
                 "in the start window and add a Claude key.")
CHECK_WAIT_S = 60.0       # the dialog waits this long for the answer, then says CHECK_FAIL_WORDS

CHECK_SYSTEM = """You are the race engineer for one car, checking three pit plans before a race in a racing sim.
The team's software has worked the plans out from the driver's own practice laps: `plans` gives each plan's letter
(A fewest stops, B short first stint, C an extra stop to save the tyres), whether it passes every check, its box
laps, the fuel at the start and at each stop, each tyre corner's tread in percent LEFT (`tyres_left_pct`: a new tyre
is 100, as the game shows it) when the car boxes and at the flag (the limit is 25 percent left), the tyres changed at
each stop, and its time against the quickest plan.
`practice` gives the figures it was worked from and when they were measured; `race` the race length, the rules
(tyre sets, wear and fuel multipliers, formation laps) and the track temperature in practice.

The lap numbers, litres, energy and wear are correct arithmetic: do not recompute or change them. Say which one
plan you would run and why in at most three short sentences (`why`), and the one thing to watch in the race
(`watch`), for example which corner wears fastest. Give any tyre figure as percent left, as the driver reads it
("front right 57% left"), never as percent worn. If you would run a plan differently (move a stop, change only
the fronts), say so in `other` in one sentence, or leave it empty; the driver changes the plan themselves. Pick
only a plan that is in `plans`, by its letter. The car's tyres are in `tyres`: never name a kind of tyre it does
not have (a GT3 in Le Mans Ultimate has Medium and Wet tyres only, never Inters, Softs or Hards). There is no
forecast: do not predict rain. Le Mans Ultimate has no safety car and no full-course yellow, only local yellow
flags that do not slow the field: never count on, wait for or mention a yellow, a safety car or a caution.

""" + GAME_TEXT

CHECK_SCHEMA = {
    "type": "object",
    "properties": {
        "pick": {"type": "string", "enum": ["A", "B", "C"]},
        "why": {"type": "string"},
        "watch": {"type": "string"},
        "other": {"type": "string"},
    },
    "required": ["pick", "why", "watch", "other"],
    "additionalProperties": False,
}

TEXT_MAX = 400            # the most of any one line of Claude's that is shown


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _no_fcy(game) -> bool:
    """A game with no full-course yellow and no safety car: Le Mans Ultimate and the demo race (iRacing has
    a pace car)."""
    return game != "iracing"


def _stop_brief(s: dict) -> dict:
    """A stop as Claude reads it: the tyres as percent LEFT (`tyres_left_pct`), never the % worn the sums
    keep, so its answer says them as the driver reads them."""
    out = {k: s.get(k) for k in ("lap", "window", "energy_pct", "energy_laps", "fuel_ratio", "fuel_l",
                                 "add_l", "tyres", "why")}
    out["tyres_left_pct"] = _left(s)
    return out


def _left(part) -> dict | None:
    """A stop's or the flag's tyres as whole percent left (raceday's "left", else from its "wear")."""
    part = part if isinstance(part, dict) else {}
    return part.get("left") if isinstance(part.get("left"), dict) else tyreleft.left_view(part.get("wear"))


def check_payload(result: dict, race: dict | None, row: dict | None) -> dict:
    """What Claude reads for "Ask Bernie to check these plans": the plans as worked out (raceday.plan_race's
    `result`), the race, the practice row's figures and when they were measured. No names of anyone."""
    row = row if isinstance(row, dict) else {}
    race = race if isinstance(race, dict) else {}
    entry = row.get("entry") if isinstance(row.get("entry"), dict) else {}
    plans = []
    for p in result.get("plans") or []:
        if p.get("same_as"):
            continue
        plans.append({"letter": p.get("letter"), "name": p.get("name"), "ok": p.get("ok"),
                      "reasons": p.get("reasons"), "recommended": p.get("recommended"),
                      "vs_best_s": p.get("vs_best_s"), "stop_count": p.get("stop_count"),
                      # (the start without the game's forecast mark, as the stops: this check is told there
                      # is no forecast, CHECK_SYSTEM's rule; the race's own calls are given it)
                      "start": {k: v for k, v in p["start"].items() if k != "rain"}
                      if isinstance(p.get("start"), dict) else p.get("start"),
                      "stops": [_stop_brief(s) for s in p.get("stops") or []],
                      "flag": None if not isinstance(p.get("flag"), dict) else
                      {"lap": p["flag"].get("lap"), "tyres_left_pct": _left(p["flag"])}})
    return {
        "plans": plans,
        "race": {"name": race.get("name"), "laps": result.get("race_laps"), "timed": result.get("timed"),
                 "rules": result.get("rules"), "fewest_stops": result.get("fewest_stops")},
        "practice": {"track": row.get("track"), "car": row.get("car"), "class": row.get("cls"),
                     "conditions": row.get("kind"), "sessions": row.get("sessions"), "measured_at": row.get("at"),
                     "track_temp_c": row.get("track_temp_c", entry.get("track_temp_c")),
                     "figures": result.get("fig"), "wear": result.get("wear")},
        "tyres": result.get("tyre_names"),
        "notes": result.get("notes"),
    }


def _plan_tyres(result: dict, row: dict | None) -> dict:
    """car_tyres for the dialog's car: its practice run's list of tyres, else its class."""
    names = (result.get("tyre_names") or {}).get("list") or (row or {}).get("tyres") or []
    return car_tyres(names, (row or {}).get("cls"))


def check_answer(data, result: dict, row: dict | None = None) -> dict:
    """Claude's answer to the plans' check, checked: {"pick", "why", "watch", "other"}. Raises ValueError
    (plain words) when it cannot be used: not the shape, a plan that is not on the cards, a pick or a
    reason that counts on a yellow flag in a game with none, or a tyre the car does not have. A `watch`
    or `other` line that does so is dropped instead."""
    if not isinstance(data, dict):
        raise ValueError("not an object")
    for k in CHECK_SCHEMA["required"]:
        if not isinstance(data.get(k), str):
            raise ValueError(f"missing {k}")
    letters = {p.get("letter") for p in result.get("plans") or [] if not p.get("same_as")}
    if data["pick"] not in letters:
        raise ValueError("picked a plan that is not on the cards")
    game = (row or {}).get("game")
    tyres = _plan_tyres(result, row)
    out = {"pick": data["pick"]}
    for k in ("why", "watch", "other"):
        # (A tyre figure given as worn is said as left: the driver reads % left, as the game shows it.)
        text = tyreleft.worn_to_left(" ".join(data[k].split())[:TEXT_MAX])
        bad = (_no_fcy(game) and names_neutralisation(text, any_yellow=True)) \
            or missing_tyre(text, tyres["kinds"], tyres["names"])
        if bad and k == "why":
            raise ValueError("the reason counts on a yellow flag or a tyre the car does not have")
        out[k] = "" if bad else text
    if not out["why"]:
        raise ValueError("no reason given")
    return out


def check_plans(strategist, result: dict, race: dict | None = None, row: dict | None = None,
                wait_s: float = CHECK_WAIT_S) -> dict:
    """Ask Bernie to check these plans: {"ok": True, "pick", "why", "watch", "other", "words": the lines
    the dialog shows} or {"ok": False, "words": NO_LINK_WORDS (no link) or CHECK_FAIL_WORDS, "why": the
    reason for the log}. Blocks for the answer (the dialog runs it on a worker thread). Never raises and
    never changes `result`."""
    if not claude_usable(strategist):
        return {"ok": False, "words": NO_LINK_WORDS, "why": "no Claude link"}
    if not isinstance(result, dict) or not result.get("plans"):
        return {"ok": False, "words": CHECK_FAIL_WORDS, "why": "no plans"}
    try:
        data = strategist.ask_once(CHECK_SYSTEM, CHECK_SCHEMA, check_payload(result, race, row), timeout_s=wait_s)
        got = check_answer(data, result, row)
    except Exception as exc:                         # noqa: BLE001 - any failure: the calculated plans stand
        why = str(exc) if exc.__class__.__name__ in ("AskError", "ValueError") else type(exc).__name__
        return {"ok": False, "words": CHECK_FAIL_WORDS, "why": why[:120]}
    return dict(got, ok=True, words=check_words(got))


def check_words(got: dict) -> str:
    """The check as the dialog shows it: "Bernie (API) would run Plan B. <why> Watch: <watch> <other>"."""
    bits = [f"Bernie (API) would run Plan {got['pick']}. {got['why']}"]
    if got.get("watch"):
        bits.append(f"Watch: {got['watch']}")
    if got.get("other"):
        bits.append(f"Also: {got['other']} (words only: the plan is not changed)")
    return "  ".join(bits)


# -- in the race: the rain check -------------------------------------------------------------------------

EVERY_LAPS = 5            # while it is wet, the plan is checked again this many laps after the last check
RAIN_WAIT_S = 30.0        # an answer later than this is dropped (and the plan stands)
KEEP_LAPS = 1             # an answer is taken up on the lap it was asked for or the next; later, dropped
RAIN_WHY = "Bernie re-checked the plan in the rain."
KEPT_WORDS = "Bernie re-checked the plan: keep it."
REFUSED_WORDS = "Bernie's change did not work out: plan kept."
FAILED_WORDS = "Bernie could not answer: plan kept."
LATE_WORDS = "Bernie's answer came too late: plan kept."
SWING_WORDS = {"wet": "The rain is building: {noun} may be needed soon.",
               "dry": "The track is drying: {noun} may be needed soon."}
TYRE_WORDS = {"new": True, "keep": False, "auto": None}
NOTE_LAPS = 1             # Main shows the last check's line on the lap it came and the next

RAIN_SYSTEM = """You are the race engineer for one car in a race in a racing sim. It is wet now, or it has just
dried. The driver is following a race plan they made before the race (`race_plan`: its name, the conditions it was
made in, its stops still to make with the box lap, the fuel and whether four new tyres go on, as the team's software
works them out now). Re-check that plan for the weather as it is (`race.weather`: rain and track wetness from 0 to 1
with the trend, every class car's kind of tyre, the lap-time `crossover` between the kinds) and say whether to keep
it or adjust it.

Answer keep true to keep the plan's stops as they are. Else give the stops still to make: `stop_laps` (whole laps,
in order, after `lap`, and before the finish: no later than `last_stop_lap`) and one `tyres` entry for each, "new"
(four new tyres), "keep" (keep the tyres) or "auto" (the software decides). At most `most_stops` stops. The
software works out every fill and checks the plan can be driven; one that cannot is not used. Do not plan a change
of kind of tyre: the software calls wets or slicks itself from the lap times. Say in `swing` whether the weather
is swinging "wetter", "drying" or "none", `why` in one short sentence and `watch` the one thing to look for.

The car's tyres are in `tyres`: never name a kind it does not have (a GT3 in Le Mans Ultimate has Medium and Wet
tyres only, never Inters). Judge the weather as it is and its trend. `race.forecast` is the game's own forecast
for the race (the chance of rain at points through it and how many seconds ago it was read), or `available` false
when there is none: a chance, not a promise, so weigh it but never plan a stop or wets for it alone. `race.full_course_yellow`
is null when this sim has no full-course yellow and no safety car: Le Mans Ultimate has neither, only local yellow
flags that do not slow the field, so never count on, wait for or mention a yellow, a safety car or a caution.

""" + GAME_TEXT

RAIN_SCHEMA = {
    "type": "object",
    "properties": {
        "keep": {"type": "boolean"},
        "stop_laps": {"type": "array", "items": {"type": "integer"}},
        "tyres": {"type": "array", "items": {"type": "string", "enum": list(TYRE_WORDS)}},
        "swing": {"type": "string", "enum": ["none", "wetter", "drying"]},
        "why": {"type": "string"},
        "watch": {"type": "string"},
    },
    "required": ["keep", "stop_laps", "tyres", "swing", "why", "watch"],
    "additionalProperties": False,
}


def check_rain(data, ctx: dict) -> dict:
    """Claude's rain check, checked against the race (`ctx`: "lap" asked on, "last_stop_lap", "most_stops",
    "kinds" and "names" (car_tyres), "no_fcy": the game has no full-course yellow). Returns {"keep",
    "laps", "tyres" (True, False or None a stop), "swing", "why", "watch"}; raises ValueError (plain
    words) when it cannot be used. The fills are not Claude's: the race engine works them out."""
    if not isinstance(data, dict):
        raise ValueError("not an object")
    missing = [k for k in RAIN_SCHEMA["required"] if k not in data]
    if missing:
        raise ValueError(f"missing {missing[0]}")
    if not isinstance(data["keep"], bool):
        raise ValueError("keep must be true or false")
    if data["swing"] not in ("none", "wetter", "drying"):
        raise ValueError("swing must be none, wetter or drying")
    texts = {}
    for k in ("why", "watch"):
        if not isinstance(data[k], str):
            raise ValueError(f"{k} must be text")
        text = tyreleft.worn_to_left(" ".join(data[k].split())[:TEXT_MAX])
        bad = (ctx.get("no_fcy") and names_neutralisation(text, any_yellow=True)) \
            or missing_tyre(text, ctx.get("kinds"), ctx.get("names"))
        if bad and k == "why":
            raise ValueError("the reason counts on a yellow flag or a tyre the car does not have")
        texts[k] = "" if bad else text
    out = {"keep": data["keep"], "laps": None, "tyres": None, "swing": data["swing"], **texts}
    if data["keep"]:
        return out
    laps, tyres = data["stop_laps"], data["tyres"]
    if not isinstance(laps, list) or any(isinstance(n, bool) or not isinstance(n, int) for n in laps):
        raise ValueError("stop laps must be whole laps")
    if not isinstance(tyres, list) or len(tyres) != len(laps) or any(t not in TYRE_WORDS for t in tyres):
        raise ValueError("one tyres entry for each stop: new, keep or auto")
    if any(b <= a for a, b in zip(laps, laps[1:])):
        raise ValueError("stop laps must be in order")
    lap = ctx.get("lap")
    if laps and isinstance(lap, int) and laps[0] <= lap:
        raise ValueError("a stop on a lap already under way")
    last = ctx.get("last_stop_lap")
    if laps and isinstance(last, int) and laps[-1] > last:
        raise ValueError("a stop after the finish")
    most = ctx.get("most_stops")
    if isinstance(most, int) and len(laps) > most:
        raise ValueError(f"more than {most} stops")
    out.update(laps=list(laps), tyres=[TYRE_WORDS[t] for t in tyres])
    return out


def wet_now(weather) -> bool:
    """It is wet: raining (weather.WeatherTracker.raining), or the track 10 % wet or more."""
    from .weather import TRACK_WET_FROM
    if weather is None:
        return False
    w = getattr(weather, "now", None)
    wetness = getattr(w, "wetness", None)
    return bool(getattr(weather, "raining", False)) or (
        isinstance(wetness, (int, float)) and not isinstance(wetness, bool) and wetness >= TRACK_WET_FROM)


class RainCheck:
    """The rain check's timing and its one call at a time (the Engineer asks it every update, on the
    poll loop's thread; Ask Bernie's press comes from another thread: press). `clock` and `thread` are
    for the tests."""

    def __init__(self, strategist=None, *, clock=time.monotonic, thread=threading.Thread,
                 wait_s: float = RAIN_WAIT_S, every_laps: int = EVERY_LAPS):
        self.strategist = strategist
        self.clock, self.thread = clock, thread
        self.wait_s, self.every_laps = wait_s, every_laps
        self._lock = threading.Lock()
        self._pressed = False
        self._job: dict | None = None
        self.last_lap: int | None = None       # the lap of the last check started while wet (None: none yet)
        self.spell = False                     # checked while wet: one more check when it is dry again
        self.n = 0                             # checks started this session
        self.last: dict | None = None          # the last check's outcome, for Main and the radio log
        self.swing: str | None = None          # the kind of tyre the last swing line named ("wet", "dry")
        self.swing_n = 0
        self.swing_words: str | None = None
        self._events: list[dict] = []

    def usable(self) -> bool:
        return claude_usable(self.strategist)

    def press(self) -> None:
        """Ask Bernie was pressed: the plan is checked again at the next update, while it is wet."""
        with self._lock:
            self._pressed = True

    def forget_press(self) -> None:
        with self._lock:
            self._pressed = False

    def busy(self) -> bool:
        with self._lock:
            return self._job is not None

    def due(self, lap: int, wet: bool) -> str | None:
        """What a check now would be for: "press", "wet" (the first while wet), "laps" (EVERY_LAPS since
        the last), "dry" (once, when it has dried after a check while wet); None: no check now. A press
        counts only while it is wet; one while a check is under way is not kept."""
        with self._lock:
            pressed, self._pressed = self._pressed, False
            if self._job is not None:
                return None
            if wet:
                if pressed:
                    return "press"
                if self.last_lap is None:
                    return "wet"
                return "laps" if lap - self.last_lap >= self.every_laps else None
            self.last_lap = None
            if self.spell:
                self.spell = False
                return "dry"
            return None

    def start(self, lap: int, trigger: str, payload: dict, ctx: dict) -> None:
        """Ask Claude now, on a thread of its own."""
        with self._lock:
            if self._job is not None:
                return
            self.n += 1
            if trigger != "dry":
                self.last_lap, self.spell = lap, True
            job = self._job = {"n": self.n, "at": self.clock(), "lap": lap, "trigger": trigger, "state": "waiting",
                               "answer": None, "why": None}
            self._events.append({"what": "rain_ask", "n": self.n, "lap": lap, "trigger": trigger})
        self.thread(target=self._ask, args=(job, payload, ctx), daemon=True, name="rain-check").start()

    def _ask(self, job: dict, payload: dict, ctx: dict) -> None:
        try:
            data = self.strategist.ask_once(RAIN_SYSTEM, RAIN_SCHEMA, payload, timeout_s=self.wait_s)
            got = check_rain(data, ctx)
        except Exception as exc:                     # noqa: BLE001 - any failure: the plan stands
            why = str(exc) if exc.__class__.__name__ in ("AskError", "ValueError") else type(exc).__name__
            with self._lock:
                if job is self._job and job["state"] == "waiting":
                    job["state"], job["why"] = "failed", why[:120]
            return
        with self._lock:
            if job is self._job and job["state"] == "waiting":
                job["state"], job["answer"] = "answered", got

    def poll(self) -> dict | None:
        """A check that has ended, once: {"ok": True, "answer", "lap", "trigger", "n"} or {"ok": False,
        "why", "lap", "trigger", "n"} (failed, or no answer in `wait_s`). None while waiting or idle."""
        with self._lock:
            job = self._job
            if job is None:
                return None
            if job["state"] == "waiting":
                if self.clock() - job["at"] <= self.wait_s:
                    return None
                job["state"], job["why"] = "failed", f"no answer in {self.wait_s:.0f} s"
            self._job = None
            out = {"ok": job["state"] == "answered", "lap": job["lap"], "trigger": job["trigger"], "n": job["n"]}
            out.update({"answer": job["answer"]} if out["ok"] else {"why": job["why"]})
            return out

    def done(self, lap: int, what: str, words: str, *, watch: str = "", why: str | None = None,
             n: int | None = None, to: list | None = None) -> None:
        """How a check ended ("kept", "changed", "refused", "failed", "late", "dropped"), for Main and the radio log."""
        with self._lock:
            self.last = {"lap": lap, "what": what, "words": words, "watch": watch or "", "n": n}
            ev = {"what": "rain_" + what, "lap": lap, "n": n, "words": words}
            if why:
                ev["why"] = why
            if to is not None:
                ev["to"] = list(to)
            self._events.append(ev)

    def swung(self, to: str | None, noun: str | None = None, *, end: bool = False) -> None:
        """The weather's swing in the last answer: `to` the kind of tyre it points to ("wet", "dry"), or
        None. A new swing gets its line once (swing_n, swing_words); the same again says nothing more,
        and nor does it after an answer with no swing between (one shower, one line: no flip-flop).
        `end`: the check made once it has dried, which ends the wet spell: with no swing in it, the
        next shower's swing is said again."""
        with self._lock:
            if to is None or to not in SWING_WORDS:
                if end:
                    self.swing = None
                return
            if to == self.swing:
                return
            self.swing = to
            self.swing_n += 1
            self.swing_words = SWING_WORDS[to].format(noun=noun or ("Wets" if to == "wet" else "Mediums"))

    def take_events(self) -> list[dict]:
        with self._lock:
            out, self._events = self._events, []
            return out

    def state(self, on: bool, wet: bool, lap: int | None = None) -> dict:
        """state["rain_check"] for the pages and the calls: whether Claude re-checks the race plan now
        (`on`: the link up and the plan followed), whether it is wet, the check under way, the last one's
        line (`note`, shown on the lap it came and the next) and the weather swing line to say."""
        with self._lock:
            last = dict(self.last) if self.last else None
            note = None
            if last and lap is not None and 0 <= lap - last["lap"] <= NOTE_LAPS:
                note = last["words"] + (f" Watch: {last['watch']}" if last.get("watch") else "")
            return {"on": bool(on), "wet": bool(wet), "checking": self._job is not None, "n": self.n,
                    "every_laps": self.every_laps, "last": last, "note": note,
                    "swing_n": self.swing_n, "swing_words": self.swing_words}
