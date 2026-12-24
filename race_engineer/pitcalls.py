"""The next pit stop, and spoken calls for it.

next_stop() boils the engineer's state down to one answer: when is the next stop
and what does the car take. PitCalls decides when that is worth saying out loud,
and marks each call urgent (about the stop or the tyres) or not (gaps, sectors);
Speaker (voice.py) says it through this PC's default speakers or headset.

The countdown to every stop (a locked plan's, the recommended plan's, the race plan's, the
practice data run's) says the whole stop each time: "Box in 5 laps.", "Box in 3 laps.", "Box
next lap." and "Box this lap.", each followed by take_words(): the fuel in the game's order
(energy %, the laps it lasts when known, the fuel ratio, the litres the cockpit will show; or the
litres to add for a car on litres alone), then the tyres by the game's name for the car's
compound ("All New Mediums.": tyre_name, tyre_words). Each is keyed to the stop's lap, so a stop
that moves is counted down again. A car that comes into the pit lane before "Box this lap." was
said for its stop (in at the pit entry after "Box next lap.", as the first real data run did) is
told the stop once as it comes in: "In the pits. Energy to ...". StopBox makes Main's stop box
(state["next_stop"]["countdown"]) from 5 laps out until the pit exit; its words are what the repeat
key says (server.py stop_words).

Every call is worded on the update it is handed to the voice, from the state of that moment (the
gap call's gaps are those of the moment it goes, not of the line; Claude's re-check call says the
plan locked and recommended then). The info calls are handed to the voice only when it is free
(nothing being said or waiting: the server passes voice_free, false too when the radio or a
traffic call goes this update) and never in the same update as an urgent call; the gap call and
the weather calls carry voice.LIVE_STALE_S (3 s): dropped rather than said late. The one
exception is a new best sector: a fact of the moment the sector ends, like the lap time at the
line, it goes then (after any pit call, not with traffic close) without waiting for the voice,
and may wait the voice's usual 8 s. While Ask Bernie works its plan out (update's hold_why) the
info calls wait, the new best sector too, but for what the damage costs (SAFETY_INFO); the pit
calls never wait for it. What happens to each call goes to the radio log
(radiolog.py). A pit call also carries the moment it stops being true while it waits in the
voice's queue (Call.until, call_until; voice.over()): a box call for this lap, "Box, box." and
"Box now." until the car reaches the pit entry they are for, a countdown call only on its lap,
a call with news in it (a puncture, a lost wheel, a penalty) never in the pit lane. The app tells
the voice where the car is every update (car_moment), so none of them is said late.

A call counts as said only once the voice has said it to the end (voice_event, from server.py:
followed until then, unfinished()). An info call cut off part way (an urgent call came) or dropped
unsaid behind another line (voice.lost_line) is not said: it is due again once, said at the next
free moment if it is still wanted and within RETRY_FRESH_S (30 s) of being lost, worded from the
figures of then (a gap call's gaps, the weather as it is), with the same call number; an urgent
warning the voice dropped after waiting (the tyre warning, a failed tyre, the fuel ratio, the pit
menu's fuel: RETRY_WARN) is renewed once, only while it is still current. Anything no longer
wanted, too old, or lost a second time is dropped, never said late (one retry per call); the box
calls are never said again (their moment has gone: voice.over()). The radio log has a "retry" line
for each call due again and a "dropped" line for one not said again.

Where the car comes out is said at its moments, a call of its own each time ("Rejoin P7."), never
part of "Box this lap.": one lap before the pit entry (straight after the box call when the pit
entry is late in the lap) and half a lap before it. Each is handed to the voice only when the
voice is free, so it is said at once with the place of that moment; past its point it is dropped
rather than said late (rejoin_point, ONE_LAP_LATEST, HALF_LAP_LATEST, LIVE_STALE_S). In the pit
lane, once stopped and again leaving the box, "Out P14." when the live place (state["pit_rejoin"])
has moved OUT_MOVE places or more from the last rejoin the driver heard: a call counts as heard
when the voice starts it (voice_event, from server.py), not when it is handed over. The pit entry
is state["pit_times"]["entry_frac"] (measured from the player's stops, else from other cars, else
assumed: engineer.py). gaps_now_words() is the gaps key's answer (keys.py "gaps", server.py).
The place is said as sure as it is (rejoin.place_phrase): "Rejoin P6 to P9." when cars stop about
the same time, "Rejoin P7 if the cars ahead stay out." when their stops are not known.

The undercut and cover calls (uc_calls): a lock called off ("Undercut on #93 off: they've boxed.
Now plan B, box lap 24."), the cover call ("#12 has boxed. Cover: box this lap.": one a lap at
most) and a cover taken back (only once its call was said) go at once, without the settling wait:
the engineer has held them already. The cover call is LIVE: dropped rather than said late.

The race plan the engineer follows (state["baseline"], baseline_calls): the box countdown and the
box call follow it as they follow a locked plan. Its own calls, each once: "Race plan: long first.
First stop lap 29." when it is first followed in a race (with the settled calls, when the voice is
free), "Plan changed. Box lap 16." at once when it has been spread again over the rest of the race
(no more than one a lap), and "Race plan off. Following the best plan." at once when it no longer
fits at all.

In the last 3 laps of a race (radio.end_quiet, PitCalls.END_DROP) a new best sector, the tyre
warning, what the damage costs, Claude's re-check after an incident and the bodywork off with no wheel
lost are not said (dropped unsaid, in the radio log), and the gap call leaves out a car more than 30 s
away (radio.end_rivals); a puncture, a failed tyre, a lost wheel and every fuel and box call go as ever.

The practice data run (state["data_run_calls"], datarun_calls): its own lines, each once a run and
never urgent: what to set in the garage ("Practice data run. Virtual energy 100 percent, 33 laps.
Fuel ratio 0.99. You should see 96 litres. One stop, I will call it."), "This car needs fuel ratio 0.86. ...",
"That was the garage, not a pit stop." and "Data run complete." with what was measured. They are
said in the pits and the garage too, and the last one after the flag, where no other call is made.
The run's one stop is called by the box countdown like any stop.
"""
from __future__ import annotations

import re
import time
from collections import deque
from decimal import ROUND_HALF_UP, Decimal

from .radiolog import RadioLog
from .rejoin import after_phrase, place_phrase
from .voice import INFO as INFO_LEVEL, LIVE_STALE_S, URGENT, lost_line
from .voice import Speaker  # noqa: F401 - where the app and the tests have always found it
from .penalties import SLOW_DOWN_DONE_WORDS, SLOW_DOWN_WORDS, penalty_words, short_words
from .weather import CAT_WORDS, compound_category, first_up, tyre_plural as _plural
from .keys import spoken
from .radio import (END_WHY, FIGHT_WAIT_S, RETRY_FRESH_S, SENT_FORGET_S, TYRE_KEEP_S, end_quiet, end_rivals,
                    incident_noun)
from .stoptime import ENTRY_FRAC_DEFAULT
from .limiter import ON_WORDS as LIMITER_ON_WORDS, LimiterWatch
from .yellows import OffAheadWatch, YellowWatch
from .hazards import STALE_S as HAZARD_STALE_S, HazardWatch
from .lostparts import lost_head
from .model import NOT_IN_CAR
from . import tyreleft
from . import menufuel

# The race plan's shapes by their own names (raceplan.NAMES), said in lower case in "Race plan: long first."
SHAPE_NAMES = ("Long first", "Short first", "Even split", "Tyre life", "One more stop", "No stop")
WHEEL_WORDS = {"FL": "front left", "FR": "front right", "RL": "rear left", "RR": "rear right"}


ONE_LAP_LATEST = 0.75      # the call one lap before the pit entry is not made later than this (laps to go)
HALF_LAP_LATEST = 0.25     # ... and the one half a lap before it, not later than this


def to_entry(stop_lap: int | None, lap: int | None, frac: float | None, entry: float | None) -> float | None:
    """Laps to go to the pit entry of the stop at the end of `stop_lap`, from `frac` round lap `lap`.
    A pit entry at `entry` (a share of the lap) of 0.5 or more is on the stop's own lap (before the
    line); below 0.5, just after the line. None when anything is not known."""
    if None in (stop_lap, lap, frac, entry):
        return None
    e = entry if entry >= 0.5 else entry + 1.0
    return round((stop_lap - lap) + e - frac, 4)


# iRacing's pits closed under a caution (state["session"]["pits_closed"], model.pits_closed): a stop
# then is not allowed, so no call says "box" (BOX_WORD) while they are closed. A box call, the
# countdown, the reminder, the crossover's "Box for wets.", the plans read out, the pit window and
# the rest are held: made again once the pits open, if still true then. A call with news in it (a
# penalty, a puncture, a failed tyre, a lost wheel or bodywork) is said as ever without its box
# words: "Puncture, front left. Pits closed.", "Black flag. Pits closed: serve it when they open."
# The one exception is an emergency (closed_short): the fuel or the energy will not last until the
# pits can be open again (one lap past the next pit entry), "Pits closed. Fuel won't last: box as
# soon as they open." When they open with a call held (or a news call or an emergency said),
# "Pits open." once, first, and the box call that is due follows.
BOX_WORD = re.compile(r"\bbox\b", re.IGNORECASE)
CLOSED_WAIT_LAPS = 1.0     # the pits may stay closed this long past the next pit entry
PITS_OPEN_FRESH_S = 30.0   # "Pits open." is said this soon after they open, or not at all
PITS_CLOSED_WORDS = "Pits closed."
PITS_OPEN_WORDS = "Pits open."
PENALTY_CLOSED_WORDS = "Pits closed: serve it when they open."
CLOSED_NEWS = ("penalty", "puncture", "lost", "failed")
# Held with the box calls though they do not say "box": where the car comes out after the stop.
CLOSED_HOLD = ("rejoin",)
# Track Guide Mode (server.App._say) says a damage warning as the warning alone with these box words,
# whatever this lap's box call would add to it (the fuel, the tyres) and for a lost wheel too
# ("You've lost the front left wheel. Box this lap."): Call.short, set for these kinds of call.
SHORT_BOX = "Box this lap."
SHORT_KINDS = ("puncture", "lost", "failed")


def without_box(words: str) -> str:
    """The words up to the first sentence that says "box": "Puncture, front left. Box this lap. Fuel,
    25 litres." -> "Puncture, front left." ("" when the first sentence says it)."""
    kept = []
    for part in re.split(r"(?<=[.!?])\s+", words.strip()):
        if BOX_WORD.search(part):
            break
        kept.append(part)
    return " ".join(kept).strip()


def closed_short(state: dict, lap: int, frac: float, entry: float | None) -> str | None:
    """With the pits closed: "fuel" or "energy" when it will not last until they can be open again,
    one lap (CLOSED_WAIT_LAPS) past the next pit entry, at the burn per lap (the player's laps_left,
    the shorter range); None when it does, the car reaches the flag, or the range is not known."""
    player = state.get("player") or {}
    left, finish = player.get("laps_left"), player.get("laps_to_finish")
    if not isinstance(left, (int, float)) or isinstance(left, bool):
        return None
    if isinstance(finish, (int, float)) and not isinstance(finish, bool) and left >= finish:
        return None
    e = entry if isinstance(entry, (int, float)) and not isinstance(entry, bool) and 0.0 < entry < 1.0 \
        else ENTRY_FRAC_DEFAULT
    nxt = to_entry(lap, lap, frac, e)
    if nxt is None:
        return None
    if nxt < 0:
        nxt += 1.0                  # this lap's pit entry is behind the car: the next lap's
    if left >= nxt + CLOSED_WAIT_LAPS:
        return None
    return "energy" if player.get("limiting") == "energy" else "fuel"


def closed_words(text) -> str:
    """A line said while the pits are closed by another way than the pit calls (Ask Bernie's answer,
    the repeat key): its box words made a stop for when they open, "Box this lap. All New Mediums."
    -> "Pits closed. Stop when they open. All New Mediums.", "Box lap 17." -> "Pits closed. Stop lap
    17."; "Box, box." left out. A line with no box in it is as it was."""
    words = str(text)
    if not BOX_WORD.search(words):
        return words
    words = re.sub(r"\bBox,\s*box\.\s*", "", words, flags=re.IGNORECASE)
    words = re.sub(r"\bbox (this lap|now)\b", "stop when they open", words, flags=re.IGNORECASE)
    words = re.sub(r"\bbox\b", "stop", words, flags=re.IGNORECASE)
    words = re.sub(r"(^|[.!?]\s+)stop", lambda m: m.group(1) + "Stop", words)
    words = words.strip()
    return words if words.startswith("Pits closed") else f"{PITS_CLOSED_WORDS} {words}".strip()


# How long a pit call stays true in the voice's queue (call_until, voice.over()). A box call for this
# lap, "Box, box." and "Box now.": until the car reaches the pit entry they are for, never in the
# pit lane. The countdown: only on the lap it was made on. A call with news in it (a puncture, a
# failed tyre, a lost wheel, a penalty, the crossover's "Box for wets."): never in the pit lane.
BOX_UNTIL = ("box", "remind", "box_for", "box_again", "now", "penalty_lap", "cover_now")
TRACK_UNTIL = ("puncture", "lost", "failed", "penalty", "cross", "slow_down", "closed_short", "pits_open")
# Said once only, so made after this lap's pit entry it is for the next one (the others are made
# again on the next lap, as any missed stop).
NEXT_ENTRY_UNTIL = ("cover_now",)


def box_until(lap: int, frac: float, entry: float | None, next_if_past: bool = False) -> dict:
    """A box call made at `frac` round lap `lap` is true until the car reaches the pit entry it is
    for (at `entry`, a share of the lap: 0.5 or more on this lap, below 0.5 just after the line, as
    to_entry), and never in the pit lane: {"at": laps, "track": True}. The pit entry not known: until
    the end of the lap. `next_if_past`: made already past that pit entry, it is for the next one."""
    if isinstance(entry, (int, float)) and not isinstance(entry, bool) and 0.0 < entry < 1.0:
        at = lap + (entry if entry >= 0.5 else entry + 1.0)
    else:
        at = lap + 1.0
    if next_if_past and isinstance(frac, (int, float)) and lap + frac >= at:
        at += 1.0
    return {"at": round(at, 4), "track": True}


def call_until(kind: str, lap: int, frac: float, entry: float | None) -> dict | None:
    """The moment a pit call of this kind (its key's first part; "box" for a call that stands in
    for this lap's box call) stops being true in the voice's queue (voice.over()), or None (only
    the voice's time limit)."""
    if kind in BOX_UNTIL:
        return box_until(lap, frac, entry, next_if_past=kind in NEXT_ENTRY_UNTIL)
    if kind in COUNTDOWN.values():
        return {"lap": lap, "track": True}
    if kind in TRACK_UNTIL:
        return {"track": True}
    return None


def car_moment(state: dict | None) -> dict | None:
    """Where the player's car is for the voice (voice.Speaker.set_moment): {"lap": the lap in
    progress, "frac": the share of it done, "in_pit": in the pit lane}, or None when not known."""
    player = (state or {}).get("player") or {}
    lap = player.get("lap")
    if not isinstance(lap, int) or isinstance(lap, bool):
        return None
    me = next((c for c in (state or {}).get("cars") or [] if c.get("id") == player.get("id")), None)
    out = {"lap": lap, "in_pit": bool(player.get("in_pit"))}
    frac = (me or {}).get("frac")
    if isinstance(frac, (int, float)) and not isinstance(frac, bool) and 0.0 <= frac <= 1.0:
        out["frac"] = float(frac)
    return out


def rejoin_point(to_go: float | None, laps_until: int | None, entry: float | None) -> str | None:
    """Which of the points before a stop the car is at, where the rejoin is said and recorded: "one
    lap" (from one lap before the pit entry to ONE_LAP_LATEST to go), "half a lap" (from half a lap
    to HALF_LAP_LATEST), else None. `to_go`: laps to the pit entry (to_entry). With the pit entry
    late in the lap (past ONE_LAP_LATEST), "Box this lap." at the line falls inside the one-lap
    stretch: the one-lap point is then after it (the stop's own lap), and runs until 0.2 lap after
    the line (not past 0.55 to go), so the rejoin is said straight after the box call."""
    if to_go is None or laps_until is None:
        return None
    if HALF_LAP_LATEST < to_go <= 0.5 and (laps_until <= 0 or (entry is not None and entry < 0.5)):
        return "half a lap"
    e = None if entry is None else entry if entry >= 0.5 else entry + 1.0
    if e is not None and e > ONE_LAP_LATEST:
        if laps_until <= 0 and max(0.55, min(ONE_LAP_LATEST, e - 0.2)) < to_go <= 1.0:
            return "one lap"
    elif ONE_LAP_LATEST < to_go <= 1.0:
        return "one lap"
    return None


def tyres_pass_limit(state: dict, stop: dict, left: float) -> bool:
    """Whether the worst tyre (state["tyres"]: `left` laps to the wear limit, at the wear it has now)
    really will pass the limit before the next stop that changes it or the flag: the tyre warning is
    said only then. Not when the stop to drive to (`stop`: next_stop) puts a new tyre on that wheel
    and the car reaches its pit entry first (`to_entry_laps`), or the stop is this lap (the box
    call is the instruction). Not when the race ends first: the laps to the flag as they most likely
    are (player "laps_to_finish_likely": the race length with no doubt in it), else as the fuel
    goes by them ("laps_to_finish", held a lap long when the extra lap could be). Said when neither
    is known."""
    take = stop.get("take") or {}
    worst = (state.get("tyres") or {}).get("worst_wheel")
    corners = take.get("corners")
    part = isinstance(corners, list) and 0 < len(corners) < 4
    changes = bool(take.get("new_tyres") or take.get("compound_change")) and (not part or worst in corners)
    if changes and stop.get("phase") in ("run", "box"):
        until, to_go = stop.get("laps_until"), stop.get("to_entry_laps")
        if (until is not None and until <= 0) or (to_go is not None and to_go <= left):
            return False
    player = state.get("player") or {}
    flag = player.get("laps_to_finish_likely")
    if flag is None:
        flag = player.get("laps_to_finish")
    return not (flag is not None and flag <= left)


TYRE_CORNERS = ("FL", "FR", "RL", "RR")     # state["tyres"]["tread_pct"] order (tyres.WHEELS)


def tyre_warning_words(tyres: dict | None) -> str:
    """The tyre warning, the tread said as percent LEFT as the game shows it (tyreleft.py: never "worn",
    and below the limit never rounded up to it): "Tyre warning. The rear left is down to 27 percent
    left, the limit is 25." With no tread figure: "Tyre warning. The rear left is nearly at the
    limit, 25 percent left."; with no limit either: "... nearly at the wear limit."."""
    tyres = tyres if isinstance(tyres, dict) else {}
    worst = tyres.get("worst_wheel")
    wheel = WHEEL_WORDS.get(worst, "one tyre")
    limit = tyres.get("threshold_pct")
    limit = float(limit) if isinstance(limit, (int, float)) and not isinstance(limit, bool) else None
    tread = tyres.get("tread_pct")
    t = None
    if worst in TYRE_CORNERS and isinstance(tread, (list, tuple)) and len(tread) == 4:
        t = tread[TYRE_CORNERS.index(worst)]
    n = tyreleft.left_pct(100.0 - t, limit if limit is not None else 0.0) \
        if isinstance(t, (int, float)) and not isinstance(t, bool) else None
    if n is not None:
        return f"Tyre warning. The {wheel} is down to {n} percent left" + \
            (f", the limit is {_whole(limit)}." if limit is not None else ".")
    if limit is not None:
        return f"Tyre warning. The {wheel} is nearly at the limit, {_whole(limit)} percent left."
    return f"Tyre warning. The {wheel} is nearly at the wear limit."


def next_stop(state: dict) -> dict:
    """The stop to drive to: the locked plan's if one is locked, else the recommended plan's.

    `save` is there when the plan only works if the driver uses less fuel: the most to use
    a lap, and how much less than now that is. A plan with no stop is not "no stop needed"
    while that is still to be found. `to_entry_laps`: laps to go to that stop's pit entry (where
    the pit lane begins: state["pit_times"]["entry_frac"], `entry_frac`), None when not known.
    """
    out = _next_stop(state)
    entry = (state.get("pit_times") or {}).get("entry_frac")
    if entry is None:
        entry = ENTRY_FRAC_DEFAULT           # (as the engineer assumes it until it is seen: stoptime.py)
    me = next((c for c in state.get("cars") or [] if c.get("id") == state["player"].get("id")), None)
    out["entry_frac"] = entry
    out["to_entry_laps"] = None if out["in_pit"] or out["laps_until"] is None else \
        to_entry(out["lap"], state["player"].get("lap"), (me or {}).get("frac"), entry)
    return out


def _next_stop(state: dict) -> dict:
    player = state["player"]
    out = {"source": None, "plan_id": None, "plan_name": None, "phase": "none", "lap": None,
           "laps_until": None, "take": None, "then": [], "stop_count": None, "tyre_risk": None,
           "warning": None, "save": None, "in_pit": bool(player.get("in_pit"))}
    guide = state.get("guide")
    if guide:
        out.update(source="locked", plan_name=guide["name"], phase=guide["phase"], lap=guide["stop_lap"],
                   laps_until=guide["laps_until"], take=guide["take"], then=list(guide["then"]),
                   stop_count=guide["stop_count"], tyre_risk=guide["tyre_risk"], warning=guide["warning"])
        if guide.get("save"):
            out["save"] = {k: guide["save"][k] for k in ("fuel_target", "still_to_find_pct")}
        return out
    plans = state.get("plans") or []
    if not plans:
        # With a burn rate and a race length there is always a plan, unless the car cannot get
        # round to the pits again: then it is "Box now", locked or not.
        session = state.get("session") or {}
        if (not out["in_pit"] and not player.get("finished") and not session.get("finished")
                and player.get("fuel_per_lap") and player.get("laps_to_finish") is not None
                and player.get("status") in ("short", "tight")):
            out.update(phase="box", warning=f"Not enough {player.get('limiting') or 'fuel'} to complete another lap.")
        return out
    wanted = (state.get("call") or {}).get("recommended")
    # The lap-time crossover says box for the other tyres now (and nothing is locked): the plan that
    # does so, as the big call and the voice say (see crossover.py, strategist.pick).
    boxed = None
    if (state.get("crossover") or {}).get("call") == "box":
        boxed = next((p for p in plans if p.get("crossover_box")), None)
    plan = boxed or next((p for p in plans if p["id"] == wanted), plans[0])
    out.update(source="recommended", plan_id=plan["id"], plan_name=plan["name"],
               stop_count=plan["stop_count"], tyre_risk=plan["tyre_risk"])
    if plan.get("save_pct") and player.get("fuel_per_lap"):
        out["save"] = {"fuel_target": round(player["fuel_per_lap"] * (1.0 - plan["save_pct"] / 100.0), 2),
                       "still_to_find_pct": plan["save_pct"]}
    if not plan["stops"]:
        out["phase"] = "done"
        return out
    stop = plan["stops"][0]
    until = max(0, stop["lap"] - player["lap"])
    out.update(phase="pit" if out["in_pit"] else "box" if until <= 0 else "run", lap=stop["lap"],
               laps_until=until, take=stop, then=[s["lap"] for s in plan["stops"][1:]])
    return out


CORNER_NAMES = {"FL": "Front Left", "FR": "Front Right", "RL": "Rear Left", "RR": "Rear Right"}
# Two corners on one axle or one side: that word, and the word for the two kept.
PAIR_WORDS = {frozenset(("FL", "FR")): ("Front", "Rears"), frozenset(("RL", "RR")): ("Rear", "Fronts"),
              frozenset(("FL", "RL")): ("Left", "Rights"), frozenset(("FR", "RR")): ("Right", "Lefts")}
BOX_FROM_LAPS = 5          # the countdown (and Main's stop box) begins this many laps before the stop
COUNTDOWN = {5: "five", 3: "three", 1: "next"}     # the countdown calls before the box lap: laps to go -> key


def tyre_name(state: dict) -> str | None:
    """The game's name for the compound on the player's car ("Medium"), when it is one a stop can
    name: one compound of a known kind, and one the car's own list has when the game gives a list (a
    GT3 in Le Mans Ultimate has Mediums and Wets only: no other is ever named). None otherwise."""
    comp = state.get("compounds") or {}
    name = str((comp.get("player") or {}).get("name") or "").strip()
    if not name or "/" in name or compound_category(name) == "unknown":
        return None
    avail = [str(n).strip().casefold() for n in comp.get("available") or [] if str(n).strip()]
    if avail and name.casefold() not in avail:
        return None
    return name


KIND_NOUNS = {"dry": "Mediums", "inter": "Inters", "wet": "Wets"}   # with no name from the game


def _and(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def tyre_words(take: dict | None, name: str | None = None) -> str:
    """The tyres a stop fits, as said and as shown: "All New Mediums" (`name`: the game's name for the
    compound on the car, tyre_name; with none, "All New Tyres"); a change of compound by its own
    name ("All New Wets"); only some corners (Ask Bernie's plan from Claude: bernie.validate; a saved race plan's
    stop: plans.fixed_plan's "corners"): "Front
    Mediums. Keep Rears.", "Rear Mediums. Keep Fronts.", "Left Mediums. Keep Rights.", "Right
    Mediums. Keep Lefts.", one tyre "Just Front Left.", three "Front Left, Front Right and Rear Left
    Mediums. Keep Rear Right."; none: "Keep These Tyres". Without the last full stop (the caller
    adds it). "" when the stop says nothing about tyres. A change of kind with no name for it is
    named by `name` when that is the same kind, else as the plans name that kind with none
    (KIND_NOUNS: "All New Mediums" for slicks, as a GT3 in Le Mans Ultimate has them): never "All
    New Slicks", which is no compound."""
    if not take:
        return ""
    if take.get("compound_change") and take.get("compound"):
        cat = take["compound"]

        def fits(n) -> bool:
            n = str(n or "").strip()
            return bool(n) and "/" not in n and compound_category(n) == cat

        cname = next((n for n in (take.get("compound_name"), name) if fits(n)), None)
        return f"All New {_plural(str(cname).strip()) if cname else KIND_NOUNS.get(cat, 'Tyres')}"
    noun = _plural(name) if name else "Tyres"
    corners = take.get("corners")
    if isinstance(corners, list) and 0 < len(corners) < 4:
        got = [c for c in ("FL", "FR", "RL", "RR") if c in corners]
        kept = [c for c in ("FL", "FR", "RL", "RR") if c not in got]
        if len(got) == 1:
            return f"Just {CORNER_NAMES[got[0]]}"
        pair = PAIR_WORDS.get(frozenset(got))
        if pair:
            return f"{pair[0]} {noun}. Keep {pair[1]}"
        return f"{_and([CORNER_NAMES[c] for c in got])} {noun}. Keep {_and([CORNER_NAMES[c] for c in kept])}"
    if take.get("new_tyres") is None:
        return ""
    return f"All New {noun}" if take["new_tyres"] else "Keep These Tyres"


def _known_name(state: dict, cat: str | None, take: dict | None = None) -> str | None:
    """The compound's own name for one kind of tyre, as the tyres are called ("Mediums"), when the
    game gives one: the name a stop's take fits when it changes to that kind (its "compound_name"),
    else the name of the compound on the car when it is that kind (a car on Mediums with Softs in
    its list is "still on Mediums"), else the first the car's own list has of that kind (a GT3 in
    Le Mans Ultimate: Medium and Wet; as compounds.CompoundBook.name_for fits it). None otherwise."""
    def ok(n) -> bool:
        n = str(n or "").strip()
        return bool(n) and "/" not in n and compound_category(n) == cat

    if take and take.get("compound_change") and take.get("compound") == cat and ok(take.get("compound_name")):
        return _plural(str(take["compound_name"]).strip())
    comp = state.get("compounds") or {}
    name = (comp.get("player") or {}).get("name")
    if ok(name):
        return _plural(str(name).strip())
    for n in comp.get("available") or []:
        if ok(n):
            return _plural(str(n).strip())
    return None


def kind_noun(state: dict, cat: str | None, take: dict | None = None) -> str:
    """One kind of tyre as the driver sets it, by the compound's own name: "Mediums", "Wets"
    (_known_name); with none, the name the plans fit with none ("Medium" for slicks). Never
    "Slicks": that is no compound."""
    return _known_name(state, cat, take) or KIND_NOUNS.get(cat or "", "Tyres")


def kind_word(state: dict, cat: str | None, take: dict | None = None) -> str:
    """One kind of tyre as the crossover's calls say it: "wets", "inters", and the dry kind by the
    car's own dry compound whenever the game gives it ("Box for Mediums.", "Mediums at the next
    stop.", "No Mediums after all.": _known_name); "slicks" only when the dry compound is not known.
    "new tyres" for no kind."""
    if cat == "dry":
        return _known_name(state, cat, take) or CAT_WORDS["dry"]
    return CAT_WORDS.get(cat or "", "new tyres")


def fuel_words(take: dict | None) -> str:
    """The fuel a stop takes, as said, in the order the game's pit menu has it: "Energy to 100
    percent, 30 laps. Fuel ratio 0.82. 82 litres." (the laps when the energy's laps are known; the
    litres the cockpit will show after the stop). A car with no fuel ratio: "Energy to 85 percent.
    Fuel, 45 litres."; a litres car: "Fuel, 45 litres.", "No fuel." or "Fuel, full tank.". Nothing
    for a stop whose fuel is not known ("fuel_unknown": a puncture's stop before there is a burn figure)."""
    if not take or take.get("fuel_unknown"):
        return ""
    bits = []
    if take.get("energy_to_pct") is not None:
        laps = take.get("energy_laps")
        n = _whole(laps) if isinstance(laps, (int, float)) and not isinstance(laps, bool) and laps > 0 else 0
        bits.append(f"Energy to {take['energy_to_pct']:.0f} percent"
                    + (f", {n} {'lap' if n == 1 else 'laps'}." if n > 0 else "."))
    if take.get("fuel_ratio") is not None:
        # No fuel item in this car's pit menu: the ratio sets the fuel, and the cockpit shows the
        # litres. "0.82" is said "nought point eighty-two" (voice.spoken).
        bits.append(f"Fuel ratio {ratio_words(take['fuel_ratio'])}.")
        if take.get("fuel_after_l") is not None:
            litres = _whole(take["fuel_after_l"])
            bits.append(f"{litres} {'litre' if litres == 1 else 'litres'}.")
    elif take.get("full_tank") and (take.get("add_l") or 0.0) > 0:
        bits.append("Fuel, full tank.")          # (a practice data run's stop in a car without virtual energy)
    else:
        litres = _whole(take.get("add_l") or 0.0)
        bits.append("No fuel." if litres <= 0 else f"Fuel, {litres} {'litre' if litres == 1 else 'litres'}.")
    return " ".join(bits)


def fuel_text(take: dict | None) -> str:
    """The fuel a stop takes as Main's stop box shows it, in the game's order, with what the car does
    not have left out: "Energy 100% · Ratio 0.82 · 82 L", "Energy 85% · Fuel +45 L", "Fuel +45 L",
    "No fuel", "Fuel: full tank"; "" when the fuel is not known ("fuel_unknown")."""
    if not take or take.get("fuel_unknown"):
        return ""
    bits = []
    if take.get("energy_to_pct") is not None:
        bits.append(f"Energy {take['energy_to_pct']:.0f}%")
    if take.get("fuel_ratio") is not None:
        bits.append(f"Ratio {ratio_words(take['fuel_ratio'])}")
        if take.get("fuel_after_l") is not None:
            bits.append(f"{_whole(take['fuel_after_l'])} L")
    elif take.get("full_tank") and (take.get("add_l") or 0.0) > 0:
        bits.append("Fuel: full tank")
    else:
        litres = _whole(take.get("add_l") or 0.0)
        bits.append("No fuel" if litres <= 0 else f"Fuel +{litres} L")
    return " · ".join(bits)


def take_words(take: dict | None, name: str | None = None) -> str:
    """What the car takes at a stop, as sentences to say: the fuel (fuel_words), then the tyres
    (tyre_words; `name`: tyre_name), then the repair when Ask Bernie's plan says it, a wheel or the
    bodywork is off (lostparts.py: "Repair the damage."), or the damage's measured cost says whether
    the repair pays (damagecost.py: "Repair the damage." / "No repair."): "Energy to 100 percent, 30 laps. Fuel ratio
    0.82. 82 litres. All New Mediums."."""
    if not take:
        return ""
    bits = [fuel_words(take)]
    tyres = tyre_words(take, name)
    if tyres:
        bits.append(tyres + ".")
    if take.get("repair") is not None:           # Ask Bernie's plan, a part off the car, the damage's cost
        bits.append("Repair the damage." if take["repair"] else "No repair.")
    return " ".join(b for b in bits if b)


def countdown_head(until: int | None) -> str:
    """The first words of a countdown call for the laps to go: "Box in 5 laps.", "Box in 3 laps.",
    "Box next lap.", "Box this lap."; in the pits (None): "In the pits."."""
    if until is None:
        return "In the pits."
    if until <= 0:
        return "Box this lap."
    return "Box next lap." if until == 1 else f"Box in {until} laps."


def setup(take: dict | None, name: str | None = None) -> dict | None:
    """A stop's set-up for the pages (state["next_stop"]["setup"]): {"fuel": fuel_text, "tyres":
    tyre_words, "words": take_words}. None with no stop."""
    if not take:
        return None
    return {"fuel": fuel_text(take), "tyres": tyre_words(take, name), "words": take_words(take, name)}


class StopBox:
    """Main's stop box (state["next_stop"]["countdown"], worked out every update by the Engineer):
    from BOX_FROM_LAPS laps before the stop the countdown ("BOX IN 5 LAPS" ... "BOX NEXT LAP", "BOX
    THIS LAP"), then "IN THE PITS" until the car leaves the pit lane, with what the stop takes. In the
    pits it is the stop the car came in for: the guide's take for the stop under way (a locked plan,
    the race plan, the data run), else the last one counted down on the track. Nothing for a car
    that comes in with no stop counted down. {"head", "laps_until" (None in the pits), "stop_lap",
    "came_in_from" (in the pits: the laps to go there were as the car came in, else None), "fuel",
    "tyres", "repair": the stop repairs the car, "words": the countdown call for now, as the repeat key
    says it}."""

    def __init__(self):
        self._held: dict | None = None     # the stop last counted down on the track (for the pits)
        self._in = False                   # in the pits with it

    def update(self, state: dict) -> dict | None:
        ns = state.get("next_stop") or {}
        player = state.get("player") or {}
        session = state.get("session") or {}
        if not session or session.get("finished") or player.get("finished"):
            self._held, self._in = None, False
            return None
        name = tyre_name(state)
        if player.get("in_pit"):
            if self._held is None:
                return None
            self._in = True
            guided = ns.get("source") == "locked" and ns.get("phase") == "pit" and ns.get("take")
            card = self._card(None, ns["take"] if guided else self._held["take"], name, self._held["lap"])
            card["came_in_from"] = self._held["until"]
            return card
        if self._in:                       # out of the pits: that stop is behind
            self._held, self._in = None, False
        until, take = ns.get("laps_until"), ns.get("take")
        if until is None or not take or ns.get("phase") not in ("run", "box") or until > BOX_FROM_LAPS:
            self._held = None
            return None
        self._held = {"take": take, "lap": ns.get("lap"), "until": max(0, until)}
        return self._card(max(0, until), take, name, ns.get("lap"))

    @staticmethod
    def _card(until: int | None, take: dict, name: str | None, stop_lap: int | None) -> dict:
        s = setup(take, name) or {}
        head = countdown_head(until)
        return {"head": head.rstrip(".").upper(), "laps_until": until, "stop_lap": stop_lap, "came_in_from": None,
                "fuel": s.get("fuel", ""), "tyres": s.get("tyres", ""),
                # The stop repairs the car (a wheel or the bodywork off, or Ask Bernie's plan says so).
                "repair": take.get("repair") is True,
                "words": f"{head} {s.get('words', '')}".strip()}


def cross_evidence_words(xo: dict, word: str | None = None) -> str:
    """The crossover's evidence as said after "Box for wets.": "Wets 4 seconds a lap quicker." from
    rivals' lap times, rounded to whole seconds; thin evidence says where it comes from. `word`: the
    kind as the call names it (kind_word: "Mediums 3 seconds a lap quicker."); else the kind's own
    word ("slicks" for the dry kind)."""
    to = xo.get("to")
    word = first_up(word or CAT_WORDS.get(to or "", "tyres"))
    if xo.get("evidence") == "assumed":
        return "Your lap times only."
    if xo.get("evidence") == "history":
        return "Earlier sessions only."
    gain = xo.get("gain_s_per_lap")
    secs = _whole(gain) if gain is not None else 0
    words = f"{word} {secs} second{'s' if secs != 1 else ''} a lap quicker." if secs >= 1 else f"{word} quicker."
    return words + (" Tyres not confirmed." if xo.get("thin") else "")


def rejoin_words(take: dict | None, multi_class: bool) -> str:
    """Where the car comes out after the stop, as said after what to take: "Rejoin P14." with
    one class in the race, "Rejoin P5 in class." with more; a range when cars stop about the same
    time ("Rejoin P6 to P9."), and "Rejoin P7 if the cars ahead stay out." when the class's cars
    ahead have no stop known yet (rejoin.place_phrase). With the place once the cars ahead that are
    due in have stopped, when that is better (rejoin.Field.cycle, an estimate from their stops so
    far): "Rejoin P14, about P4 after the stops." Empty when it is not known."""
    r = (take or {}).get("rejoin")
    if not r:
        return ""
    head = place_phrase(r, multi_class, "Rejoin")
    after = _rejoin_value(r.get("cycle"), multi_class)
    if after is not None and after < _rejoin_value(r, multi_class):
        return f"{head}, {after_phrase(r['cycle'], multi_class)}."
    return head + "."


def uc_calls(state: dict) -> dict:
    """The undercut and cover calls (engineer._undercut), each said once: a car behind has stood in
    its box for tyres and boxing now covers it ("#12 has boxed. Cover: box this lap."); that cover
    taken back when its sums no longer hold ("Cover on #12 off: it no longer keeps you ahead.":
    PitCalls says it only after the cover call itself); and a locked undercut or cover that no
    longer holds, with the plan the lock has gone back to ("Undercut on #93 off: they've boxed. Now
    plan B, box lap 24."). {key: words}."""
    uc = state.get("undercut") or {}
    out = {}
    lc = uc.get("locked_check") or {}
    if lc.get("off") and lc.get("text"):
        out[("uc_off", lc.get("target"), lc.get("box_lap"), lc.get("why"))] = lc["text"]
    d = uc.get("defence") or {}
    if d.get("reactive") and d.get("plan_id") == "D" and d.get("text") and d.get("rival"):
        out[("cover_now", d["rival"]["id"], d.get("due_lap"))] = d["text"]    # (its stop: said once)
    w = d.get("withdrawn")
    if w and w.get("text"):
        out[("cover_off", w["id"], w.get("due_lap"))] = w["text"]
    return out


def baseline_fill(state: dict) -> int | None:
    """Whether "Plan changed. Box lap N." says what the car takes too: the stop it names is the one
    the countdown is on, this lap (0), the next (1), or 3 or 5 laps out (a countdown call's lap, which
    it then stands in for). The laps to go; None otherwise."""
    b, stop = state.get("baseline") or {}, state.get("next_stop") or {}
    until = stop.get("laps_until")
    if b.get("next_lap") is None or stop.get("lap") != b["next_lap"] or stop.get("phase") not in ("run", "box") \
            or until is None or (until > 1 and until not in COUNTDOWN) or not stop.get("take"):
        return None
    return until


def baseline_calls(state: dict) -> dict:
    """The race plan's own calls (state["baseline"], engineer.set_baseline), each said once. When
    the plan picked for the race is first followed in a race: "Race plan: long first. First stop lap
    29." ("Race plan: no stop." with none); the practice data run's plan has no such call (the data
    run has its own words). When the plan has been spread again over the rest of the race: "Plan
    changed. Box lap 16.", with what the car takes when that stop is this lap or the next ("Plan
    changed. Box lap 16. Energy to 85 percent. Fuel ratio 0.84. All New Mediums."), or "Plan changed. No
    more stops."; a plan first followed as spread again is given this call and no start call. When
    it no longer fits at all and was let go: "Race plan off. Following the best plan." A race plan
    made dry (its "kind", the conditions practised) in a race that starts on a wet track (the
    engineer's "wet_start": 10 % wet or more at the start): "Race plan was made dry. Stops will be
    re-worked as it goes.", once, and the plan is followed all the same. {key: words}."""
    b = state.get("baseline") or {}
    n, status, nxt = b.get("n"), b.get("status"), b.get("next_lap")
    out = {}
    if b.get("wet_start") and b.get("key") == "raceplan" and status != "done" \
            and (state.get("session") or {}).get("race"):
        out[("plan_wet", n)] = WET_START_WORDS
    if status == "done":
        if not b.get("note"):
            return {}                        # the session is over: nothing was let go
        return {("plan_off", n): ("Data run plan" if b.get("key") == "datarun" else "Race plan")
                + " off. Following the best plan."}
    if status != "following":
        return out
    ch = b.get("changed")
    if ch:
        words = "Plan changed. No more stops." if nxt is None else f"Plan changed. Box lap {nxt}."
        if baseline_fill(state) is not None:
            words = f"{words} {take_words(state['next_stop']['take'], tyre_name(state))}".strip()
        return {("plan_changed", n, ch.get("n")): words, **out}
    if b.get("key") == "raceplan" and (state.get("session") or {}).get("race"):
        # A shape's own name is said as words ("Race plan: long first."); a saved plan's own name
        # (Execute Race Plan on Main) as it was written ("Race plan: ELMS Super 60 Spa.").
        name = str(b.get("name") or "")
        if name in SHAPE_NAMES:
            name = name.lower()
        return {("plan_start", n): "Race plan: no stop." if nxt is None else
                f"Race plan: {name}. First stop lap {nxt}.", **out}
    return out


WET_START_WORDS = "Race plan was made dry. Stops will be re-worked as it goes."


# -- The race brief (state["race_brief"], server.py; the plan chosen with Execute Race Plan on Main) --

BRIEF_REMIND = {5: (240.0, 300.0), 2: (60.0, 120.0)}   # minutes left: said while the time left is in (lo, hi]
BRIEF_REMIND_WORDS = {5: "Five", 2: "Two"}
STOP_COUNT_WORDS = {0: "No stop.", 1: "One stop.", 2: "Two stops.", 3: "Three stops."}


def _floor_laps(x) -> int | None:
    """The laps a load lasts as the brief says them: whole laps it lasts, never one it does not."""
    if not isinstance(x, (int, float)) or isinstance(x, bool) or x <= 0:
        return None
    return int(x + 1e-9)


def _laps_said(n: int) -> str:
    return f"{n} {'lap' if n == 1 else 'laps'}"


def brief_load_words(load: dict | None, head: str) -> str:
    """A start load in the game's order, as said: "<head> virtual energy 100 percent, 19 laps.
    Fuel ratio 0.92. You should see 92 litres." (the voice says the ratio "nought point
    ninety-two"); a car on litres only: "<head> fuel 60 litres, 22 laps."; "" with no load."""
    load = load if isinstance(load, dict) else {}
    energy, litres = load.get("energy_pct"), load.get("fuel_l")
    if energy is not None:
        n = _floor_laps(load.get("energy_laps"))
        bits = [f"{head} virtual energy {_whole(energy)} percent" + (f", {_laps_said(n)}." if n else ".")]
        if load.get("fuel_ratio") is not None:
            bits.append(f"Fuel ratio {ratio_words(load['fuel_ratio'])}.")
            if litres is not None:
                bits.append(f"You should see {_whole(litres)} litres.")
        elif litres is not None:
            bits.append(f"Fuel {_whole(litres)} litres.")
        return " ".join(bits)
    if litres is not None:
        n = _floor_laps(load.get("fuel_laps"))
        return f"{head} fuel {_whole(litres)} litres" + (f", {_laps_said(n)}." if n else ".")
    return ""


def brief_wear_words(wear: dict | None, left: dict | None = None) -> str:
    """The tyres when the car boxes, as said: percent LEFT, a new tyre 100 (as the game shows tread;
    `wear` is % worn, `left` the plan's own whole % left when it has one: tyreleft.py), the tyre with
    the least left, with its corner when the plan has each corner's: "Tyres about 57 percent left,
    front right the lowest."; the worst tyre only: "Tyres about 57 percent left."; "" with no
    figure."""
    left = left if isinstance(left, dict) else tyreleft.left_view(wear)
    if not isinstance(left, dict):
        return ""
    if "worst" in left:
        return "" if not isinstance(left["worst"], (int, float)) else f"Tyres about {_whole(left['worst'])} percent left."
    got = [(left.get(c), c) for c in ("FL", "FR", "RL", "RR") if isinstance(left.get(c), (int, float))]
    if not got:
        return ""
    pct, corner = min(got, key=lambda x: x[0])
    return f"Tyres about {_whole(pct)} percent left, {WHEEL_WORDS[corner]} the lowest."


def brief_stop_words(stop: dict) -> str:
    """One stop of the brief: the box lap, then the fuel in the game's order, then the wear, then
    the tyres: "Stop 1, box lap 17: energy to 50 percent, 10 laps. Fuel ratio 0.92. You should see
    46 litres. Tyres about 57 percent left, front right the lowest. Keep These Tyres." A car on litres
    only: "Stop 1, box lap 21: fuel, 45 litres. ..." (the litres put in, as the stop's call says)."""
    bits = []
    energy = stop.get("energy_pct")
    if energy is not None:
        n = _floor_laps(stop.get("energy_laps"))
        bits.append(f"energy to {_whole(energy)} percent" + (f", {_laps_said(n)}." if n else "."))
        if stop.get("fuel_ratio") is not None:
            bits.append(f"Fuel ratio {ratio_words(stop['fuel_ratio'])}.")
            if stop.get("fuel_l") is not None:
                bits.append(f"You should see {_whole(stop['fuel_l'])} litres.")
        elif stop.get("add_l") is not None:
            bits.append(f"Fuel, {_whole(stop['add_l'])} litres.")
    elif stop.get("add_l") is not None:
        litres = _whole(stop["add_l"])
        bits.append("no fuel." if litres <= 0 else f"fuel, {litres} {'litre' if litres == 1 else 'litres'}.")
    wear = brief_wear_words(stop.get("wear"), stop.get("left"))
    if wear:
        bits.append(wear)
    tyres = str(stop.get("tyres") or "").strip()
    if tyres:
        bits.append(tyres if tyres.endswith(".") else tyres + ".")
    head = f"Stop {stop.get('n')}, box lap {stop.get('lap')}:"
    return f"{head} {' '.join(bits)}" if bits else head.rstrip(":") + "."


def _session_word(session_n) -> str:
    return "qualifying" if isinstance(session_n, int) and 5 <= session_n <= 8 else \
        "warm-up" if session_n == 9 else "practice"


def brief_words(b: dict | None) -> str:
    """Bernie's full race brief (Execute Race Plan, or joining a practice, qualifying or warm-up at
    the plan's track): "Race plan: ELMS Super 60 Spa. 60 minutes, about 26 laps. One stop. Race
    start: virtual energy 100 percent, 19 laps. Fuel ratio 0.92. You should see 92 litres. All New
    Mediums. Stop 1, box lap 17: ... Keep These Tyres. That gets you to the flag. Load your race
    set-up and set race fuel before qualifying ends. I'll call each stop in the race. If it rains,
    the first wet stop is about 55 percent." (the last line only when the first stop has an "if
    wet" fill: brief_wet_words). With the game's forecast for the race (raceday.brief_forecast), one
    line for it before that, "Rain 40 percent forecast at half distance." (nothing for a forecast with
    no rain in it, or none), and the wet line is the first stop the forecast marks (a chance of rain
    in the stint after it), else the first stop; a marked stop that is not the first is named by its
    lap ("If it rains, the wet stop on box lap 18 is about 55 percent."), so its fill is never taken
    for the first stop's. "" with no brief to give."""
    if not isinstance(b, dict) or b.get("status") != "ok":
        return ""
    race = b.get("race") or {}
    stops = [s for s in b.get("stops") or [] if isinstance(s, dict)]
    n = len(stops)
    length = []
    if race.get("minutes") is not None:
        length.append(f"{_whole(race['minutes'])} minutes" + (f", about {b['race_laps']} laps" if b.get("race_laps") else ""))
    elif race.get("laps") is not None:
        length.append(f"{_whole(race['laps'])} laps")
    out = [f"Race plan: {b.get('title') or 'race plan'}." + (f" {length[0]}." if length else ""),
           STOP_COUNT_WORDS.get(n, f"{n} stops.")]
    start = brief_load_words(b.get("start"), "Race start:")
    tyres = str((b.get("start") or {}).get("tyres") or "").strip()
    if tyres and not tyres.endswith("."):
        tyres += "."
    if start:
        out.append(f"{start} {tyres}".strip())
    elif tyres:
        out.append(f"Race start: {tyres}")
    out += [brief_stop_words(s) for s in stops]
    before = "before the race starts" if b.get("session") == 9 else "before qualifying ends"
    out.append(f"That gets you to the flag. Load your race set-up and set race fuel {before}. "
               "I'll call each stop in the race.")
    seen = b.get("forecast") if isinstance(b.get("forecast"), dict) else {}
    out.append(str(seen.get("line") or ""))
    wet_stop = next((s for s in stops if isinstance(s.get("rain"), dict)), stops[0] if stops else None)
    later = wet_stop is not None and wet_stop is not stops[0]
    out.append(brief_wet_words(wet_stop.get("wet") if wet_stop else None,
                               lap=wet_stop.get("lap") if later else None))
    return " ".join(x for x in out if x)


def brief_wet_words(wet: dict | None, lap: int | None = None) -> str:
    """The first stop's "if wet" fill, once at the very end of the full brief and short: "If it
    rains, the first wet stop is about 55 percent." (a car on litres only, the litres it leaves in
    the tank: "... about 50 litres in the tank."). With `lap` (a later stop the game's forecast
    marks: brief_words) that stop by its box lap: "If it rains, the wet stop on box lap 18 is about
    55 percent." The rest of it (the laps, the ratio, the litres, whether it is an estimate) is on
    the RACE BRIEF card; in the race the wets stop's own call gives the real fill. "" with none."""
    if not isinstance(wet, dict):
        return ""
    which = f"the wet stop on box lap {lap}" if isinstance(lap, int) and not isinstance(lap, bool) \
        else "the first wet stop"
    if wet.get("energy_pct") is not None:
        return f"If it rains, {which} is about {_whole(wet['energy_pct'])} percent."
    if wet.get("fuel_l") is not None:
        return f"If it rains, {which} is about {_whole(wet['fuel_l'])} litres in the tank."
    return ""


def brief_short_words(b: dict | None) -> str:
    """The short brief (the repeat key in practice, qualifying and warm-up): the start load and the
    box laps. "Race plan: ELMS Super 60 Spa. Race start: virtual energy 100 percent, 19 laps. Fuel
    ratio 0.92. You should see 92 litres. Box lap 17." "" with no brief."""
    if not isinstance(b, dict) or b.get("status") != "ok":
        return ""
    laps = [s.get("lap") for s in b.get("stops") or [] if isinstance(s, dict) and s.get("lap") is not None]
    box = "No stop." if not laps else f"Box lap {laps[0]}." if len(laps) == 1 else \
        "Box laps " + ", ".join(str(x) for x in laps[:-1]) + f" and {laps[-1]}."
    start = brief_load_words(b.get("start"), "Race start:")
    return " ".join(x for x in (f"Race plan: {b.get('title') or 'race plan'}.", start, box) if x)


def brief_remind_words(b: dict | None, minutes: int) -> str:
    """The reminder at 5 and 2 minutes left in practice and qualifying: "Five minutes left in
    qualifying. Load your race set-up. Race fuel: virtual energy 100 percent, 19 laps. Fuel ratio
    0.92. You should see 92 litres." "" with no brief."""
    if not isinstance(b, dict) or b.get("status") != "ok":
        return ""
    head = f"{BRIEF_REMIND_WORDS.get(minutes, str(minutes))} minutes left in {_session_word(b.get('session'))}."
    load = brief_load_words(b.get("start"), "Race fuel:")
    return " ".join(x for x in (head, "Load your race set-up.", load) if x)


def brief_calls(state: dict, in_pit: bool) -> dict:
    """The race brief's own lines (state["race_brief"]), each once a session. {key: words}:

    - ("brief", n): the full brief. n 0 is the one for joining the session: said in the garage or
      the pits only. n 1 and up is Execute Race Plan pressed (the n-th time this session): said
      wherever the car is, once the voice and the driver are free.
    - ("brief_note", what): the plan is for another track or class ("Race plan ELMS Super 60 Spa is
      for Spa, not this track."), or the same class in another car ("Plan made in the McLaren 720S
      GT3; you're in the Ferrari 296 GT3: fuel figures may differ."), once.
    - ("brief_remind", 5) and ("brief_remind", 2): the reminder with 5 and 2 minutes left in
      practice and qualifying (not warm-up), while the time left is in BRIEF_REMIND's range."""
    b = state.get("race_brief")
    if not isinstance(b, dict):
        return {}
    out = {}
    if b.get("status") != "ok":
        if b.get("words"):
            out[("brief_note", b["status"])] = b["words"]
        return out
    asked = b.get("asked") or 0
    words = brief_words(b)
    if words and (asked or in_pit):
        out[("brief", asked)] = words
    if b.get("car_words"):
        out[("brief_note", "car")] = b["car_words"]
    left = (state.get("session") or {}).get("time_left_s")
    if isinstance(b.get("session"), int) and 1 <= b["session"] <= 8 and isinstance(left, (int, float)):
        for minutes, (lo, hi) in BRIEF_REMIND.items():
            if lo < left <= hi:
                out[("brief_remind", minutes)] = brief_remind_words(b, minutes)
    return out


DATARUN_KEEP_S = 120.0     # a data run's line not said this long after it was made is not said
DATARUN_PIT_ONLY = ("datarun_start", "datarun_garage")     # lines for the garage: never said on the track


def datarun_calls(state: dict, in_pit: bool) -> dict:
    """The practice data run's own lines (state["data_run_calls"], engineer.py), each said once a
    run, in the order the run made them: the load to set in the garage, the ratio measured, a
    return to the garage that was not the stop, and the end of the run with what was measured. The
    words are the run's (datarun.py). The two lines for the garage are for a car in the pits only:
    once it is on the track they are let go. The others are let go DATARUN_KEEP_S after they were
    made. {key: words}."""
    d = state.get("data_run_calls")
    if not isinstance(d, dict):
        return {}
    now = (state.get("session") or {}).get("elapsed_s")
    out = {}
    for line in d.get("lines") or []:
        kind, text, at = line.get("key"), line.get("text"), line.get("at_s")
        if not kind or not text:
            continue
        if kind in DATARUN_PIT_ONLY or str(kind).startswith("datarun_garage"):
            if not in_pit:
                continue
        elif now is not None and at is not None and now - at > DATARUN_KEEP_S:
            continue
        out[("datarun", d.get("n"), kind)] = text
    return out


def out_place_words(r: dict | None, multi_class: bool) -> str:
    """Where the car comes out, said from the pit box when it has moved since it was last said:
    "Out P14." ("Out P5 in class." with more than one class; a range or "if the cars ahead stay
    out" when it is not sure: rejoin.place_phrase). Empty when it is not known."""
    if not r or r.get("place") is None:
        return ""
    return place_phrase(r, multi_class, "Out") + "."


def _rejoin_value(r: dict | None, multi_class: bool) -> int | None:
    """The place a rejoin call says: the class place with more than one class."""
    if not r:
        return None
    return r.get("class_place") if multi_class else r.get("place")


def ratio_words(ratio: float) -> str:
    """A fuel ratio as said and as shown: two decimals, as the pit menu has it ("0.95")."""
    return f"{ratio:.2f}"


def _whole(x: float) -> int:
    """Rounded to a whole number as the pages' toFixed(0) does it: halves go up (Python's round()
    and format send 2.5 to 2, and the voice said a litre less than the pit screen)."""
    return int(Decimal(x).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _half_up(x: float, places: str) -> Decimal:
    """x rounded half up to `places` ("0.1", "0.01"), from the number as written (1.05 -> 1.1)."""
    return Decimal(repr(float(x))).quantize(Decimal(places), rounding=ROUND_HALF_UP)


GAP_MIN_S = Decimal("1.0")   # a gap is said only if bigger than this (after rounding to 0.1 s)


def gap_words(rivals: dict | None) -> str:
    """The gaps to the cars one place ahead and behind in the class, as said once a lap:
    "Gap ahead 2.4 seconds. Gap behind 1.8 seconds." A side is left out when its gap is 1.0 s
    or less, not known, a lap or more, or that car is in the pit lane; "" when both are."""
    parts = []
    for side, label in (("ahead", "Gap ahead"), ("behind", "Gap behind")):
        r = (rivals or {}).get(side)
        if not r or r.get("in_pit") or r.get("gap_s") is None or (r.get("laps_apart") or 0) >= 1:
            continue
        gap = _half_up(r["gap_s"], "0.1")
        if gap > GAP_MIN_S:
            parts.append(f"{label} {gap} seconds.")
    return " ".join(parts)


def _gap_side(r: dict, side: str, short: bool) -> str:
    """One side of the gaps key's call (gaps_now_words). Outside a race (r["gap_from"] "best_lap") the
    gap is the difference in best laps: "Gap ahead 0.3 seconds on best lap, car 7.", whether or not
    that car is in the pits."""
    num = r.get("number")
    car = f"car {num}" if num else "the car"
    if r.get("gap_from") == "best_lap":
        if r.get("gap_s") is None:
            return f"Gap {side} on best lap not known" + (f", {car}." if side == "ahead" else ".")
        gap = _half_up(r["gap_s"], "0.1")
        if short:
            return f"Gap {side} {gap} on best lap."
        return f"Gap {side} {gap} seconds on best lap" + (f", {car}." if side == "ahead" else ".")
    if r.get("in_pit"):
        return f"{car.capitalize()} {side} is in the pits."
    laps = r.get("laps_apart") or 0
    if laps >= 1:
        return f"{car.capitalize()}, {'a lap' if laps == 1 else f'{laps} laps'} {side}."
    if r.get("gap_s") is None:
        return f"Gap {side} not known" + (f", {car}." if side == "ahead" else ".")
    gap = _half_up(r["gap_s"], "0.1")
    if short:
        return f"Gap {side} {gap}."
    return f"Gap {side} {gap} seconds" + (f", {car}." if side == "ahead" else ".")


def gaps_now_words(rivals: dict | None, multi_class: bool = False) -> str:
    """The gaps key (keys.py "gaps"): the gaps to the cars one place ahead and behind in the class,
    as they are at this moment (state["rivals"], worked out afresh every update), to a tenth and
    even under a second: "Gap ahead 0.8 seconds, car 7. Gap behind 2.3 seconds." Leading: "Leading.
    Gap behind 2.3." Last: "Gap ahead 1.4 seconds, car 7. Nobody behind." A lap or more apart: "Car
    7, a lap ahead." A car in the pit lane: "Car 7 ahead is in the pits." With more than one class
    the cars are the class's, and "Leading in class." / "Nobody behind in class.". In practice,
    qualifying and warm-up the places are by best lap and so are the gaps: "Gap ahead 0.3 seconds
    on best lap, car 7." (_gap_side)."""
    rivals = rivals or {}
    ahead, behind = rivals.get("ahead"), rivals.get("behind")
    parts = ["Leading in class." if multi_class else "Leading."] if ahead is None else [_gap_side(ahead, "ahead", False)]
    parts.append(("Nobody behind in class." if multi_class else "Nobody behind.") if behind is None
                 else _gap_side(behind, "behind", ahead is None))
    return " ".join(parts)


def gaps_figures(rivals: dict | None) -> dict:
    """The figures the gaps key's call is worded from, for the radio log."""
    out = {}
    for side in ("ahead", "behind"):
        r = (rivals or {}).get(side)
        out[side] = None if not r else {k: r.get(k) for k in ("number", "gap_s", "laps_apart", "in_pit", "gap_from")}
    return out


def sector_words(sector: int, time_s: float) -> str:
    """A new best sector: "Fastest sector 2, 31.42." or "Fastest sector 3, 1 minute 2.35."."""
    t = _half_up(time_s, "0.01")
    if t >= 60:
        minutes = int(t // 60)
        return f"Fastest sector {sector}, {minutes} minute{'' if minutes == 1 else 's'} {t - 60 * minutes:.2f}."
    return f"Fastest sector {sector}, {t:.2f}."


def key_words(combos: list[str]) -> str:
    """The keys as said aloud: ["Shift+[", "Shift+-", "Shift+B"] (the suggested plan keys, keys.py)
    -> "Shift left bracket, minus or B"; ["F1", "Shift+B"] -> "F1 or Shift B"."""
    if not combos:
        return ""
    heads = {c.rsplit("+", 1)[0] if "+" in c else "" for c in combos}
    if len(heads) == 1 and next(iter(heads)):
        head = next(iter(heads)).replace("+", " ")
        tails = [spoken(c.rsplit("+", 1)[1]) for c in combos]
        return f"{head} " + (tails[0] if len(tails) == 1 else ", ".join(tails[:-1]) + " or " + tails[-1])
    said = [" ".join(spoken(k) for k in c.split("+")) for c in combos]
    return said[0] if len(said) == 1 else ", ".join(said[:-1]) + " or " + said[-1]


def plan_stage(plans: list[dict], lap: int, first: int = 20, again: int = 10) -> int | None:
    """When to read the plans out: `first` when the earliest stop of the plans is that many laps away
    or fewer, `again` when it is `again` or fewer (None: not yet). The earliest stop leaves out the
    "Pit now" plan, which always stops this lap; with no stop in any plan, at once (`first`)."""
    laps = [p["stops"][0]["lap"] for p in plans if p.get("key") != "now" and p.get("stops")
            and p["stops"][0].get("lap") is not None]
    if not laps:
        laps = [p["stops"][0]["lap"] for p in plans if p.get("stops") and p["stops"][0].get("lap") is not None]
    if not laps:
        return first
    to_go = min(laps) - lap
    if to_go <= again:
        return again
    if to_go <= first:
        return first
    return None


def window_words(window: dict | None, lap: int) -> str:
    """"Pit window lap 25 to 33." (or "Pit window open, box by lap 33." once it is open); "" with none."""
    if not window or window["to"] < lap:
        return ""
    if window["from"] <= lap:
        return f"Pit window open, box by lap {window['to']}."
    return f"Pit window lap {window['from']} to {window['to']}."


def recheck_words(state: dict, n: int) -> str:
    """Claude has answered the re-check asked for after incident `n`: "Plans re-checked after the
    spin. Plan B recommended." -- the plan's letter, never Claude's headline (free text, which may
    say "pit" where a spoken stop call says "box"). With a locked plan: "... Locked plan still
    recommended." or "... Claude now suggests plan B."; with the race plan followed and nothing
    locked: "... Race plan still followed."."""
    inc = state.get("incident")
    noun = incident_noun(inc) if isinstance(inc, dict) and inc.get("n") == n else "the incident"
    head = f"Plans re-checked after {noun}."
    call = state.get("call") or {}
    rec = call.get("recommended")
    guide = state.get("guide")
    if guide:
        locked = next((p for p in state.get("plans") or [] if p.get("key") == guide.get("key")), None)
        if guide.get("key") in ("raceplan", "datarun") and rec is None:
            # The race plan the engineer follows with nothing locked: nobody locked it.
            return f"{head} {'Data run plan' if guide['key'] == 'datarun' else 'Race plan'} still followed."
        if rec is None or (locked is not None and locked.get("id") == rec):
            return f"{head} Locked plan still recommended."
        return f"{head} Claude now suggests plan {rec}."
    return f"{head} Plan {rec} recommended." if rec else head


def plans_words(plans: list[dict], call: dict | None, lap: int, choose_keys: dict | None = None,
                window: dict | None = None) -> str:
    """The plans read out once they are ready, and the question:
    "Plans ready. Plan A, run long: 2 stops, box lap 13. Plan B, pit now: 3 stops, box this lap.
    Plan A recommended. Which plan? Shift left bracket or minus." `choose_keys`: {"A": "Shift+[", ...}, the keys
    that lock each plan (keys.py); without them it says to lock one on the pit screen."""
    parts = ["Plans ready."]
    for p in plans[:3]:
        laps = [st["lap"] for st in p.get("stops") or [] if st.get("lap") is not None]
        if not laps:
            how = "no stop"
        else:
            first = "box this lap" if laps[0] <= lap else f"box lap {laps[0]}"
            how = (f"{len(laps)} stops, " if len(laps) > 1 else "1 stop, ") + first
        if (p.get("save_pct") or 0) > 0:
            how += f", saving {p['save_pct']:g} percent"
        parts.append(f"Plan {p['id']}, {str(p.get('name', '')).lower()}: {how}.")
    if window and window["from"] < window["to"]:
        parts.append(window_words(window, lap))
    rec = (call or {}).get("recommended")
    if rec and any(p["id"] == rec for p in plans) and len(plans) > 1:
        parts.append(f"Plan {rec} recommended.")
    combos = [choose_keys[p["id"]] for p in plans[:3] if choose_keys and choose_keys.get(p["id"])]
    parts.append(f"Which plan? {key_words(combos)}." if combos else "Which plan? Lock one on the pit screen.")
    return " ".join(parts)


class Call(str):
    """One call to say: its words, and whether it is urgent. Urgent calls are the pit calls (the box
    countdown, box now, the fuel ratio, the tyre warning, a failed tyre, a puncture, a lost wheel or
    bodywork, with any driver change, and the pit limiter), and a local yellow ahead;
    the gap and fastest-sector calls are not. An urgent call cuts off one that is not (voice.py).
    `stale_s`: how long it may wait in the voice's queue (None: the voice's usual rule); `until`:
    the moment it stops being true there (call_until, voice.over(); None: only its time limit);
    `cid`, `worded_at` and `figures`: for the radio log. `kind`: what the call is (its key's first
    part: "limiter", "yellow", "hazard", "puncture", "lost", "failed", "box" ...; None when not
    given), and `short`: for a puncture, a lost wheel or bodywork and a failed tyre, the warning
    alone with "Box this lap." and nothing of the fuel or the tyres (SHORT_KINDS; None otherwise, and
    when iRacing's closed pits changed the words). Neither changes what is said here: they are for
    Track Guide Mode (server.App._say), which lets only some kinds through and says the short words."""
    urgent: bool

    def __new__(cls, text: str, urgent: bool = True, stale_s: float | None = None, cid: int | None = None,
                worded_at: float | None = None, figures: dict | None = None, until: dict | None = None,
                kind: str | None = None, short: str | None = None):
        call = super().__new__(cls, text)
        call.urgent, call.stale_s, call.until = urgent, stale_s, until
        call.cid, call.worded_at, call.figures = cid, worded_at, figures
        call.kind, call.short = kind, short
        return call


class PitCalls:
    """Turns the state into things worth saying, each of them once.

    A call has to stay true for `settle_s` of session time before it is spoken, so
    a plan that flickers between two laps for a moment says nothing.

    A puncture (state["tyres"]["punctured"], punctures.py) is said first of all, at once and once
    for the tyres down on this set: "Puncture, front left. Box this lap." The engineer makes the
    stop this lap with at least that tyre new, so it is the box call itself, with what the car
    takes ("Puncture, front left. Box this lap. Fuel, 25 litres. Front Mediums. Keep Rears."):
    never "Box this lap." twice. Never in the pit lane; a failed tyre that is the puncture is not
    called as well, nor the tyre warning beside it.

    A wheel or the bodywork off (state["damage"]["major"], lostparts.py) comes before even that, at
    once and once for each part lost: "You've lost the front left wheel. Box." or "Bodywork off:
    heavy damage. Box this lap." The engineer makes the stop this lap and it repairs the car, so it
    is the box call too, with what the car takes ("Bodywork off: heavy damage. Box this lap. Fuel, 25
    litres. Repair the damage."). A puncture found at the same moment is named in it; a puncture or a
    failed tyre on a wheel that is off is not called at all, nor the tyre warning beside it. Never in
    the pit lane, nor with the driver at the monitor.

    A stopped or slow car on the road ahead (state["car_ahead"], hazards.py): "Stopped car ahead, on
    the left." ("Slow car ahead, off track on the right.", "Stopped cars ahead." for several) once
    for each car as the player comes up to it, about 8 s before it; the same car again only 30 s on,
    at once when a car said slow stops. Never with the player in the pit lane or not driven live,
    never in Lone Qualify. Urgent, first of every call of the update, and dropped rather than said
    late (hazards.STALE_S); news only: it changes no stop, plan or box call.

    The pit limiter (state["limiter"], limiter.py): "Limiter." at once as the car comes into the pit
    lane with it off, and "Limiter off." a couple of seconds after the pit exit with it still on;
    each at most once every 30 s, never when the car is not being driven live. Urgent, ahead of every
    other call of the update (the info calls wait for the next free moment), and dropped rather than
    said late (LIVE_STALE_S).

    A local yellow ahead (state["yellow_ahead"], yellows.py): "Yellow in sector two." once as the
    sector the car is in, or the next one, is lit; at most once a lap for each sector, never in the
    pit lane, never with the car not driven live, and only where every yellow is local (Le Mans
    Ultimate, the simulator). Nothing when it clears. Urgent and live like the limiter, after it; it
    is news only and changes no stop, plan or box call. iRacing gives no place for a local yellow, so
    there it is a car off the track ahead (state["off_ahead"], yellows.CarsOffAhead): "Yellow in
    sector two, car off the track." once for each off, 400 to 1000 m ahead, never on an oval, under a
    caution or in Lone Qualify; urgent and live the same way.

    Two calls that are not about the stop come after the pit calls and never ahead of
    them: while a pit call is waiting to settle they wait too, so a box call is never
    queued behind them. `gap_calls`: once a lap in a race, a few seconds after the line,
    the gaps to the cars one place ahead and behind in the class (see gap_words), not on a
    lap with a stop due or just made. `sector_calls`: a new best sector time for the player
    this session, as soon as the sector is done (state["fastest_sector"], from sectors.py): it
    does not wait for a straight, and is skipped (not held) when there is traffic, a car within
    radio.TRAFFIC_S on the road (state["radio"]["traffic"]).

    The weather (state["weather"], weather.py): "Rain starting.", "Rain stopping." and "Track
    drying.", once each time it happens (the episode counts), not urgent, said at once (the weather
    tracker already holds each one before it says so) but after any pit call. What the damage costs
    (state["damage"]["cost"], damagecost.py, Le Mans Ultimate in a race): once the two clean laps
    after a hit are measured against the pace before it, "Damage costs 0.8 a lap. 20 laps after
    the stop: repair at the stop." or "... not worth repairing.", once a damage episode, not urgent, and
    never once the stop it was about is made (a call held until then is dropped); the next
    stop's take says the same ("Repair the damage." / "No repair."). The lap-time
    crossover (state["crossover"], crossover.py) makes pit calls, urgent: "Box for wets. Wets 4
    seconds a lap quicker." while it says box (said with "Box this lap", as one call, when the stop
    is this lap: never "Box this lap" and "Box for wets" one after the other), "Wets at the next
    stop." while the change is for a stop more than a lap away, and, after either, "Set wets in the
    pit menu." when the game's pit menu is not set to them. Each once per crossover episode, and
    again after a stop that did not change the tyres. When the box call for this lap has been said
    and the tyres change after it ("Keep These Tyres." and then the plan fits Mediums, or the
    crossover now says box), only "Box for Mediums." is added, once; the reminder at REMIND_FRAC
    names the tyres by the compound ("Box, box. All New Mediums.", never "Slicks": kind_noun) and
    never comes in the same moment as the box call (nor at all when the box call itself came that
    late in the lap: it was the reminder). The pit menu line for slicks names the compound too
    ("Set Mediums in the pit menu."). "Wets at the next stop." said, and the lap times turning back
    before that stop, is taken back once, with the stop as it now stands: "No wets after all. Box
    lap 17. Keep These Tyres." (and "Set Mediums in the pit menu." when the menu line was said);
    wets due again in the same shower are said again. A stop whose call changed the kind of tyre,
    and the car leaves the pits on the same kind: "You're still on Mediums.", once, at the pit exit.
    A race plan made dry on a race that starts wet says so once, before its first stop line: "Race
    plan was made dry. Stops will be re-worked as it goes." (baseline_calls).
    A driver who stays out hears the full crossover call once, then only "Box, box. Box for wets."
    once a lap. With a plan the driver locked that stops later, the lap times are news, not a second
    instruction: "Wets quicker. Locked plan stops lap 13." (engineer.py keeps the countdown). A
    race plan that is followed with nothing locked is not a lock: the engineer makes the stop this
    lap, and the call is "Box for wets." as with no plan. Back to the dry kind every one of these
    calls names the car's dry compound whenever it is known ("Box for Mediums. Mediums 3 seconds a
    lap quicker.", "Mediums at the next stop.", "No Mediums after all.": kind_word); "slicks" only
    when the car's dry compound is not known.

    While the race plan is followed (state["baseline"]), a box call for this lap that has been said
    is said again, "Box this lap." with what the car takes, when what it takes is no longer what
    was said (the engineer holds a stop's fill through its lap, so this is rare): once for each
    change, after it has settled. The fill the driver heard last is the fill the car takes.

    After an incident (hits.py) the engineer asks Claude to re-check the plans; its answer is said
    once, not urgent: "Plans re-checked after the spin. Plan B recommended." (see recheck_words),
    after the radio's own call about the incident (state["radio"]["incident_pending"]: it waits
    while that is still to be said). The words are made (latched) on the first update that shows
    Claude's answer for the incident -- the call's "incident" is its n with source "claude", or
    "checked_incident" is n or more while the source is Claude -- and said from the latch, so the
    answer going stale a moment later (the plans move every lap) does not lose the call. Not while
    the incident (or a later one) is still being re-checked ("rechecking"). The latch is dropped
    unsaid after TYRE_KEEP_S, with new tyres, or at the pit exit (an answer that came during the
    stop is not said after it).
    """
    PLAN_READ_LAPS = 20          # the plans are read out this many laps before the earliest stop...
    PLAN_AGAIN_LAPS = 10         # ... and again this many before it while none is locked
    REMIND_FRAC = 0.75           # how far round the in-lap the reminder comes
    GAP_WINDOW_S = 45.0          # the gap call is made this soon after the line, or not that lap (it may wait for a straight: radio.py)
    SECTOR_FRESH_S = 8.0         # a new best sector is said as the sector ends (or just after a pit call), or not at all
    # Keys of the calls that are not about the stop: they wait behind a settling pit call and are kept
    # over the pit-exit reset.
    INFO = ("gap", "sector", "rain", "rain_stop", "drying", "plans", "window", "recheck", "plan_start", "plan_wet",
            "datarun", "brief", "brief_note", "brief_remind", "rain_swing", "damage_cost")
    # No settling: they do not flicker (or are held already), or belong to their moment (the rejoin).
    # (A lock called off is held by the engineer already, and the lock has gone back to the plan by
    # the next update: said at once. So is a cover call -- the engineer offers it only once the car has
    # stood in its box, and holds it -- and a cover taken back: it was said, and the driver may box on it.)
    # (The race plan spread again, or let go: the engineer has held that too, BASELINE_HOLD_S.)
    # (A data run's line is made once by the run and does not change: nothing to settle.)
    # (The race brief's lines are made from the plan and the clock: nothing to settle either.)
    # (The race plan made dry on a wet start: made once from the plan and the start, nothing to settle.)
    # (The rain check's weather swing: made once from Claude's answer, nothing to settle.)
    # (The pits closed and open again, iRacing's: the source's PitsOpen does not flicker.)
    AT_ONCE = ("lost", "puncture", "sector", "rain", "rain_stop", "drying", "rejoin", "uc_off", "cover_now", "cover_off",
               "plan_changed", "plan_off", "plan_wet", "datarun", "brief", "brief_note", "brief_remind", "rain_swing",
               "closed_short", "pits_open")
    STILL_ON_S = 60.0            # "You're still on Mediums." is looked for this long after the pit exit
    # Live figures or conditions: LIVE_STALE_S in the queue, then dropped rather than said late (the cover
    # call too: "box this lap" said late is the wrong lap).
    LIVE = ("gap", "rain", "rain_stop", "drying", "rejoin", "out", "cover_now", "rain_swing")
    # The info calls that still go while Ask Bernie works its plan out (update's hold_why): what the
    # damage costs. Every other info call waits for the plan (the pit calls never wait for it).
    SAFETY_INFO = ("damage_cost",)
    # The urgent warnings the voice may lose (dropped unsaid after waiting behind other urgent lines):
    # said again once, while still current. Every info call (INFO) is said again once too, if still
    # wanted and within RETRY_FRESH_S. A box call is never said again: its moment has gone.
    RETRY_WARN = ("tyres", "failed", "ratio", "menu_fuel")
    # Must-hear warnings (and the limiter's reminders, _limiter_call): fuel or energy running short
    # ("Box now. Not enough fuel ...", the fuel ratio, the pit menu's fuel), a lost wheel or bodywork, a
    # puncture or a failed tyre, a penalty to serve, the box countdown and the box calls, and what the
    # damage costs. In a fight (state["radio"]["fight"]: a car close or a pack, radio.py) the urgent ones
    # go as ever, and what the damage costs (an info call) waits at most radio.FIGHT_WAIT_S, then goes
    # even while the driver is busy. None is said while a car is right alongside
    # (state["radio"]["alongside"]): each waits, and goes as soon as the car is not, if still true
    # then (never dropped for the wait). Every other call waits in a fight as it always has.
    # (And iRacing's: the slow-down of a furled black flag, the fuel or energy that will not last
    # while the pits are closed under a caution, and the pits open again.)
    MUST_HEAR = ("now", "ratio", "menu_fuel", "lost", "puncture", "failed", "penalty", "penalty_lap",
                 "five", "three", "next", "box", "box_for", "box_again", "remind", "cross", "damage_cost",
                 "slow_down", "closed_short", "pits_open")
    # The quiet end of a race (radio.end_quiet: its last 3 laps, surely so): the calls that no longer
    # matter are not said: a new best sector, the tyre warning (the tread near the wear limit), what
    # the damage costs and Claude's re-check after an incident, and a call for the bodywork off with
    # no wheel lost (a damage report). A puncture, a failed tyre and a lost wheel still go (they can
    # stop the car finishing), so do the fuel and energy calls, the box calls, penalties and the
    # rest; the gap call leaves out a car more than radio.END_GAP_S away (radio.end_rivals).
    END_DROP = ("sector", "tyres", "damage_cost", "recheck")
    OUT_MOVE = 2                 # "Out P14." from the box when the place has moved this much since last said

    def __init__(self, settle_s: float = 2.5, gap_calls: bool = True, sector_calls: bool = True,
                 plan_calls: bool = False, choose_keys: dict | None = None, log: RadioLog | None = None):
        self.settle_s = settle_s
        self.log = log if log is not None else RadioLog()     # the radio log (radiolog.py)
        self._hold_why: str | None = None    # the info calls wait for this now (update's hold_why)
        self._made: dict = {}                # key -> {"cid", "words", "why"}: made, not yet said
        # The calls handed to the voice and not yet said to the end (call number -> {"key", "words",
        # "at", "retried"}), what the voice has reported on them since the last update (voice_event),
        # and the calls it lost that are due again once (key -> {"cid", "at": when lost}).
        self._sent: dict = {}
        self._news: deque = deque()
        self._retry: dict = {}
        # The plans read out once in a race when they are ready and none is locked, with the question
        # (plans_words); `choose_keys` names the keys that lock them ({"A": "Shift+[", ...}).
        self.plan_calls = plan_calls
        self.choose_keys = choose_keys
        self.gap_calls = gap_calls
        self.sector_calls = sector_calls
        self._said: set = set()
        self._pending: dict = {}             # key -> session time it first became true
        self._was_in_pit: bool | None = None
        self._line_lap: int | None = None    # the lap in progress as last seen
        self._line_at: float | None = None   # session time it was seen to begin (None: not seen)
        self._pit_lap: int | None = None     # the last lap on which the car was in the pit lane
        self._box_kind: tuple | None = None  # (lap, kind of tyre or None, lap fraction) of the last box call
        self._recheck: dict | None = None    # Claude's re-check answer latched: {"n", "rec", "at", "sets"} (worded when said)
        self._recheck_seen = 0               # the last incident latched, or let go (not latched again)
        self._rejoin_said: int | None = None  # the last rejoin place the driver heard (the class place with classes)
        self._rejoin_pending: dict[int, int] = {}   # call number -> the place it says: handed over, not yet heard
        self._pit_key: tuple | None = None    # (session time, lap) the car went into the pit lane
        self._cover_lap: int | None = None    # the lap a cover call ("#12 has boxed. Cover: ...") was last said on
        self._plan_lap: int | None = None     # the lap "Plan changed." was last said on (one a lap at most)
        self._plan_to: tuple | None = None    # ... and what it said: (which plan, the lap to box on; None: no more stops)
        self._box_take: tuple | None = None   # (lap, what the car takes as said) of the last box call for a lap
        self._called_stop: int | None = None  # the stop lap of the last box call said ("Box this lap.")
        # The crossover's "Wets at the next stop." taken back: (kind, episode) -> take-backs so far (a
        # call for wets again in the same episode is a new call), and the call last said that a
        # take-back would take back: {"to", "ep", "k"}.
        self._xo_backs: dict[tuple, int] = {}
        self._xo_told: dict | None = None
        # A stop whose call changed the kind of tyre: {"kind" it was to fit, "from": the kind on the
        # car as it came in, "key": the visit}; then, from the pit exit, the same with "t", until the
        # tyres on the car are seen ("You're still on Mediums." when they are the old ones).
        self._pit_expect: dict | None = None
        self._still: dict | None = None
        self.limiter = LimiterWatch()         # the pit limiter's two reminders (limiter.py)
        # A limiter reminder due or held while a car is right alongside: {"words", "cid", "at", "why"}.
        self._lim_wait: dict | None = None
        self.yellows = YellowWatch()          # local yellows ahead (yellows.py)
        self.off_ahead = OffAheadWatch()      # iRacing: a car off the track ahead, its yellow (yellows.py)
        self.hazards = HazardWatch()          # a stopped or slow car ahead (hazards.py)
        # iRacing's pits closed under a caution (BOX_WORD): closed as last seen, the closings so far,
        # whether a call was held (or said without its box words) this closing, and "Pits open." due:
        # (closing, session time they opened).
        self._closed_on = False
        self._closed_n = 0
        self._closed_held = False
        self._open_due: tuple | None = None

    def _expect_kind(self, state: dict, stop_of: dict, lap: int) -> dict | None:
        """At the pit entry: the kind of tyre the stop was called to fit, when that is another kind
        than the one on the car ({"kind", "from", "key": the visit}); else None. The kind the box
        call for the lap said (this lap's, or the last lap's when the pit lane is past the line),
        else the stop's own take (the countdown carried "All New Wets."), else the crossover's box
        call."""
        on = ((state.get("compounds") or {}).get("player") or {}).get("cat")
        if on not in ("dry", "inter", "wet"):
            return None
        kind = None
        if self._box_kind is not None and self._box_kind[0] in (lap, lap - 1) and self._box_kind[1]:
            kind = self._box_kind[1]
        take = stop_of.get("take") or {}
        if kind is None and take.get("compound_change") and take.get("compound"):
            kind = take["compound"]
        xo = state.get("crossover") or {}
        if kind is None and xo.get("call") == "box" and xo.get("to"):
            kind = xo["to"]
        if kind not in ("dry", "inter", "wet") or kind == on:
            return None
        return {"kind": kind, "from": on, "key": self._pit_key}

    def _recheck_latch(self, state: dict, now: float) -> None:
        """Latch the re-check call for Claude's answer to an incident, the first time it shows."""
        call = state.get("call") or {}
        if call.get("source") != "claude":
            return
        ns = [x for x in (call.get("incident"), call.get("checked_incident"))
              if isinstance(x, int) and not isinstance(x, bool)]
        if not ns:
            return
        n = max(ns)
        busy = call.get("rechecking")
        if n <= self._recheck_seen or (isinstance(busy, int) and busy >= n):
            return                           # said or let go already; or asked again and still running
        self._recheck_seen = n
        # Only the facts of the answer: which incident, and the plan Claude recommended (the call
        # may show the calculated plans again a moment later). The words are made as it is said.
        self._recheck = {"n": n, "rec": call.get("recommended"), "at": now,
                         "sets": (state.get("tyres") or {}).get("sets_used")}

    def _recheck_let_go(self, state: dict) -> None:
        """The pit exit: the latch goes unsaid, and an answer (or a re-check still running) for an
        incident before the stop is not said after it."""
        self._recheck = None
        call = state.get("call") or {}
        inc = state.get("incident") if isinstance(state.get("incident"), dict) else {}
        for x in (call.get("incident"), call.get("checked_incident"), call.get("rechecking"), inc.get("n")):
            if isinstance(x, int) and not isinstance(x, bool):
                self._recheck_seen = max(self._recheck_seen, x)

    def forget(self, why: str) -> None:
        """The session is over: the calls made and not said are dropped (and the ones with the voice
        are no longer followed: a new session says none of them again)."""
        self._forget(why)
        self._sent.clear()
        self._news.clear()

    def _forget(self, why: str) -> None:
        """The calls made and not said are dropped (the pit lane, the finish), a lost call due again
        with them (it counts as said: not said after the stop)."""
        for rec in self._made.values():
            self.log.event("dropped", rec["cid"], why=why)
        self._made = {}
        self._said |= set(self._retry)
        self._retry = {}

    def update(self, state: dict, voice_free: bool = True, speaker_free: bool | None = None,
               hold_why: str | None = None) -> list[Call]:
        """`voice_free`: nothing being said or waiting (Speaker.free()), and no info call of the
        radio's going this update: the info calls wait for it. `speaker_free`: the voice itself is
        free (None: `voice_free`): the rejoin and "Out P_" calls wait for it, and go ahead of an info
        call of the radio's (server.py holds that one back). `hold_why`: the info calls wait for this
        now (bernie.QUIET_WHY: Ask Bernie works its plan out), a new best sector too, but for
        SAFETY_INFO; each is said after it if still wanted then. The pit calls go as ever."""
        speaker_free = voice_free if speaker_free is None else speaker_free
        self._hold_why = hold_why
        lim = self._hazard_call(state) + self._limiter_call(state) + self._yellow_call(state)
        if lim:                              # these go first: the info calls wait for the next free moment
            voice_free = speaker_free = False
        return lim + self._update(state, voice_free, speaker_free)

    def _hazard_call(self, state: dict) -> list[Call]:
        """A stopped or slow car ahead due now ("Stopped car ahead, on the left.": hazards.py), urgent
        and said within HAZARD_STALE_S or not at all, or nothing. Never once the flag is out or the car
        has finished."""
        session, player = state.get("session"), state.get("player") or {}
        if not session or session.get("finished") or player.get("finished"):
            return []
        got = self.hazards.update(session["elapsed_s"], state.get("car_ahead"))
        if not got:
            return []
        words, cars = got
        figs = {"lap": player.get("lap"),
                "cars": [{k: c.get(k) for k in ("number", "kind", "dist_m", "speed_kph", "usual_kph", "side",
                                                "off_track", "reach_s")} for c in cars]}
        cid = self.log.new_id()
        self.log.event("made", cid, src="pit", tag="hazard", priority=URGENT, words=words, figures=figs)
        return [Call(words, urgent=True, stale_s=HAZARD_STALE_S, cid=cid, worded_at=time.time(), figures=figs,
                     kind="hazard")]

    def _yellow_call(self, state: dict) -> list[Call]:
        """A local yellow ahead due now ("Yellow in sector two.": yellows.py), urgent and live, or
        nothing. Never once the flag is out or the car has finished."""
        session, player = state.get("session"), state.get("player") or {}
        if not session or session.get("finished") or player.get("finished"):
            return []
        ys = state.get("yellow_ahead")
        words = self.yellows.update(session["elapsed_s"], ys)
        off = self.off_ahead.update(session["elapsed_s"], state.get("off_ahead"))
        if not words and off:
            # iRacing: no place for a local yellow, so a car off the track ahead (yellows.CarsOffAhead).
            words, cars = off
            figs = {"lap": player.get("lap"), "from": "off_track",
                    "cars": [{k: c.get(k) for k in ("number", "cls", "dist_m", "sector", "speed_kph", "off_s")}
                             for c in cars]}
        elif words:
            figs = {"lap": player.get("lap"), "sector": ys.get("sector"), "lit": list(ys.get("lit") or []),
                    "ahead": list(ys.get("ahead") or [])}
        else:
            return []
        cid = self.log.new_id()
        self.log.event("made", cid, src="pit", tag="yellow", priority=URGENT, words=words, figures=figs)
        return [Call(words, urgent=True, stale_s=LIVE_STALE_S, cid=cid, worded_at=time.time(), figures=figs,
                     kind="yellow")]

    def _limiter_call(self, state: dict) -> list[Call]:
        """The pit limiter's reminder due now ("Limiter.", "Limiter off.": limiter.py), urgent and live,
        or nothing. Never once the flag is out or the car has finished. One due with a car right
        alongside (state["radio"]["alongside"]) waits, and goes as soon as the car is not, if still true."""
        session, player = state.get("session"), state.get("player") or {}
        if not session or session.get("finished") or player.get("finished"):
            if self._lim_wait is not None:
                self.log.event("dropped", self._lim_wait["cid"], why="race over")
                self._lim_wait = None
            return []
        lim = state.get("limiter")
        now, in_pit = session["elapsed_s"], bool(player.get("in_pit"))
        alongside = bool((state.get("radio") or {}).get("alongside"))
        words = self.limiter.update(now, in_pit, lim)
        figs = {"lap": player.get("lap"), "in_pit": in_pit,
                "limiter_on": (lim or {}).get("on"), "speed_kph": (lim or {}).get("speed_kph")}
        if words:
            cid = self.log.new_id()
            self.log.event("made", cid, src="pit", tag="limiter", priority=URGENT, words=words, figures=figs)
            if self._lim_wait is not None:
                self.log.event("dropped", self._lim_wait["cid"], why="a newer call came")
            self._lim_wait = {"words": words, "cid": cid, "at": now, "why": None}
        w = self._lim_wait
        if w is None:
            return []
        # A must-hear warning: never said with a car right alongside (radio.py), as soon as it is not;
        # only while still true ("Limiter." in the pit lane with it off, "Limiter off." out of it with it on).
        on = bool((lim or {}).get("on"))
        true = bool(lim and lim.get("available") and lim.get("live")) and (
            (in_pit and not on) if w["words"] == LIMITER_ON_WORDS else (not in_pit and on))
        if not true:
            self._lim_wait = None
            self.log.event("dropped", w["cid"], why="no longer true")
            return []
        if alongside:
            if w["why"] is None:
                w["why"] = "car alongside"
                self.log.event("held", w["cid"], why="car alongside")
            return []
        self._lim_wait = None
        if w["why"] is not None:
            self.log.event("must_hear", w["cid"], tag="limiter", waited_s=round(now - w["at"], 1),
                           why="no longer alongside")
        return [Call(w["words"], urgent=True, stale_s=LIVE_STALE_S, cid=w["cid"], worded_at=time.time(),
                     figures=figs, kind="limiter")]

    def _update(self, state: dict, voice_free: bool, speaker_free: bool) -> list[Call]:
        """Every call but the stopped or slow car's, the limiter's and the yellow's (update)."""
        if not state.get("session") or state["session"].get("finished") or state["player"].get("finished"):
            self._forget("race over")
            # Nothing to call once the flag is out or the car has finished, but a practice data run
            # the session's end has ended: what it measured, once.
            return self._datarun_now(state, voice_free and not getattr(self, "_hold_why", None)) \
                if state.get("session") else []
        player, stop = state["player"], state.get("next_stop") or {}
        now = state["session"]["elapsed_s"]
        self._heard(now)                     # what the voice made of the calls handed to it
        hold_why = getattr(self, "_hold_why", None)
        line_free = voice_free and not hold_why  # a data run's or the brief's line waits for Ask Bernie too
        in_pit = bool(player.get("in_pit"))
        lap = player["lap"]
        if self._line_lap is None:
            self._line_lap = lap             # the line was not seen: no gap call this lap
        elif lap != self._line_lap:
            self._line_lap, self._line_at = lap, now
        if in_pit:
            self._pit_lap = lap
        if self._was_in_pit and not in_pit:  # back out: the countdown to the next stop starts again
            self._said = {k for k in self._said if k[0] in ("tyres", "failed", "puncture", "lost", "penalty",
                                                           "penalty_done", "plan_changed", "plan_off", "slow_down",
                                                           "slow_down_done", "closed_short", "pits_open") + self.INFO}
            self._recheck_let_go(state)
            self._rejoin_said = None
            self._rejoin_pending.clear()
            self._xo_told = None             # the stop is made: nothing to take back
            # A stop whose call changed the kind of tyre: the tyres on the car are looked at now.
            self._still = None if self._pit_expect is None else dict(self._pit_expect, t=now)
            self._pit_expect = None
        if in_pit and not self._was_in_pit:
            self._pit_key = (now, lap)
            self._pit_expect = self._expect_kind(state, stop_of=state.get("next_stop") or {}, lap=lap)
        self._was_in_pit = in_pit
        if self._recheck is not None:
            sets = (state.get("tyres") or {}).get("sets_used")
            if (now - self._recheck["at"] > TYRE_KEEP_S
                    or (sets is not None and self._recheck["sets"] is not None and sets != self._recheck["sets"])):
                self._recheck = None         # too old, or new tyres: let go unsaid
        if state["session"].get("in_car") is False and (
                not in_pit or state["session"].get("not_driven") in NOT_IN_CAR):
            # The driver at the monitor with the car out on the track (Le Mans Ultimate's mInRealtime 0;
            # the AI may be driving it): no driving call, only a practice data run's line and the race
            # brief, as in the garage (where the calls below go on). The repeat key works as ever.
            # iRacing's player not in the car at all (a replay playing, a team-mate driving: model.
            # NOT_IN_CAR): the same in the pit lane too (its stop is not the player's to hear).
            self._pending.clear()
            self._forget("not in the car")
            return self._datarun_now(state, line_free) or self._brief_now(state, line_free)
        if in_pit:
            self._pending.clear()
            self._forget("in the pits")
            # The stop's set-up when the car came in for it before its box call ("Box next lap." was
            # the last call); "Out P14." next; else a practice data run's line that is due (what to set
            # in the garage is said in the garage).
            return self._pit_in_call(state, lap) or self._out_call(state, lap, speaker_free) \
                or self._datarun_now(state, line_free) or self._brief_now(state, line_free)
        self._recheck_latch(state, now)
        end = end_quiet(state)               # the last laps of a race (radio.end_quiet)

        me = next((c for c in state.get("cars", []) if c["id"] == player["id"]), None)
        frac = me["frac"] if me else 0.0
        # The pit entry, a share of the lap (engineer.py): how long a box call stays true in the queue.
        entry = stop.get("entry_frac")
        if entry is None:
            entry = (state.get("pit_times") or {}).get("entry_frac")
        wanted: dict = {}                    # key -> words, for everything that is true right now
        together: dict = {}                  # key -> another key said with it (one call, not two)
        shorts: dict = {}                    # key -> the warning alone with "Box this lap." (Call.short)
        until, take = stop.get("laps_until"), stop.get("take")
        name = tyre_name(state)              # the game's name for the tyres on the car ("Medium")
        xo = state.get("crossover") or {}
        to, ep = xo.get("to"), xo.get("episode")
        # The kind as the calls say it: "wets", "Mediums" (the car's dry compound), "slicks" only when
        # the car's dry compound is not known.
        word = kind_word(state, to) if to else "tyres"
        cross_on = xo.get("call") == "box" and bool(to)
        cross_key = ("cross", to, ep)
        # The kind of tyre this stop changes to, when the plan fits another kind here.
        take_kind = take.get("compound") if take and take.get("compound_change") else None
        if self._box_kind is not None and self._box_kind[0] != lap:
            self._box_kind = None
        said_kind, said_frac = (self._box_kind[1], self._box_kind[2]) if self._box_kind else (None, None)
        kinds: dict = {}                     # key -> the kind of tyre that call says (for the box call)
        # Penalties (penalties.py), first of all: "Drive-through penalty for speeding. Box this lap to
        # serve it." when one comes, "Drive-through. Box this lap." on each later lap until it is served,
        # then "Penalty served." (or "Penalty cleared." when it went without a trip down the pit lane).
        pen = state.get("penalty") or {}
        for e in pen.get("events") or []:
            if e["how"] is None and pen.get("outstanding"):
                if e["lap"] >= lap or ("penalty", e["n"]) not in self._said:
                    wanted[("penalty", e["n"])] = \
                        f"{penalty_words(e['kind'], e['reason'], e.get('stop_s'))} Box this lap to serve it."
                else:
                    wanted[("penalty_lap", e["n"], lap)] = f"{short_words(e['kind'])} Box this lap."
                break                        # one at a time: the oldest still to serve
        for e in pen.get("events") or []:
            if e["how"] is not None and ("penalty_done", e["n"]) not in self._said:
                wanted[("penalty_done", e["n"])] = "Penalty served." if e["how"] == "served" else "Penalty cleared."
        # iRacing's furled black flag (penalties.SlowDownWatch): a slow-down warning, never a stop and
        # never "box": "Slow down. Give the place back or lose the time." once a warning, after it has
        # stayed out settle_s (as CrewChief waits a moment), and "Slow-down cleared." once it has gone,
        # when the warning was said.
        sd = state.get("slow_down") or {}
        if sd.get("on") and sd.get("n"):
            wanted[("slow_down", sd["n"])] = SLOW_DOWN_WORDS
        done = sd.get("done")
        if done and ("slow_down", done) in self._said and ("slow_down_done", done) not in self._said \
                and not (sd.get("on") and sd.get("n") != done):
            wanted[("slow_down_done", done)] = SLOW_DOWN_DONE_WORDS
        # A locked undercut or cover that no longer holds, and a car behind that has boxed when
        # boxing now covers it: each said once (uc_calls). One cover call a lap at most (the car
        # behind that matters most, as the engineer has it), and a cover taken back only when its
        # cover call was said.
        for key, words in uc_calls(state).items():
            if key[0] == "cover_now" and key not in self._said and self._cover_lap == lap:
                continue
            if key[0] == "cover_off" and ("cover_now", key[1], key[2]) not in self._said:
                continue
            wanted[key] = words
        # The race plan spread again ("Plan changed. Box lap 16."), or let go: at once, once each, and
        # no more than one "Plan changed" a lap (a later change waits for the next lap, and is said as
        # the plan stands then). With what the car takes in it, it is the stop's own call: on the
        # stop's lap the box call for the lap, on the lap before it "Box next lap.", not said again.
        plan_said = baseline_calls(state)
        plan_to = (state.get("baseline") or {}).get("n"), (state.get("baseline") or {}).get("next_lap")
        for key, words in plan_said.items():
            if key[0] in ("plan_start", "plan_wet") or (key[0] == "plan_changed" and key not in self._said
                                                         and self._plan_lap == lap):
                continue
            if key[0] == "plan_changed" and key not in self._said and self._plan_to == plan_to:
                self._said.add(key)          # changed and changed back since it was said: the driver knows this
                continue
            wanted[key] = words
            if key[0] == "plan_changed" and baseline_fill(state) == 0:
                together[key] = ("box", lap)
                kinds[key] = take_kind
        box_lap = until is not None and until <= 0 and stop.get("phase") in ("run", "box")
        if stop.get("phase") == "box" and until is None:
            wanted[("now", lap)] = "Box now. " + (stop.get("warning") or "")
        elif until is not None and stop.get("phase") in ("run", "box"):
            if until in COUNTDOWN:
                # The countdown, each with the stop's set-up: "Box in 5 laps. Energy to 100 percent,
                # 30 laps. Fuel ratio 0.82. 82 litres. All New Mediums.", then 3 laps, then "Box next
                # lap. ..." (keyed by the stop's lap: a stop that moves is counted down again).
                wanted[(COUNTDOWN[until], stop.get("lap"))] = f"{countdown_head(until)} {take_words(take, name)}".strip()
            elif until <= 0:
                box_key = ("box", lap)
                new_kind = to if cross_on else take_kind
                box_said = box_key in self._said
                if cross_on and ("cross_box", to, ep) in self._said and not box_said:
                    # The full crossover call was said on an earlier lap and the driver stayed out:
                    # from here only the short reminder below, once a lap.
                    pass
                elif not box_said:
                    # A driver swap at this stop (team races): said straight after "Box this lap."
                    swap = "Driver change." if (take or {}).get("swap_to") else ""
                    # The crossover says box for the other tyres: one call, "Box for wets." with why.
                    head = f"Box for {word}." if cross_on else "Box this lap."
                    why = cross_evidence_words(xo, word) if cross_on else ""
                    # Where the car comes out is not in it: it is a call of its own, straight after,
                    # worded when the voice is free (below), so its place is that of the moment.
                    wanted[box_key] = " ".join(w for w in (head, why, swap, take_words(take, name)) if w)
                    kinds[box_key] = new_kind
                    if cross_on:
                        together[box_key] = cross_key
                elif new_kind and new_kind != said_kind:
                    # The box call for this lap is said, and the tyres have changed since ("Keep These
                    # Tyres." then the plan fits Mediums, or the crossover now says box): said short, once.
                    up = ("box_for", lap, new_kind)
                    wanted[up] = f"Box for {kind_word(state, new_kind, take)}."
                    kinds[up] = new_kind
                    if cross_on:
                        together[up] = cross_key
                elif cross_on:
                    self._said.add(cross_key)    # the box call already said these tyres: not again
                fill = take_words(take, name)
                if (box_said and self._box_take is not None and self._box_take[0] == lap and fill
                        and fill != self._box_take[1] and (state.get("baseline") or {}).get("status") == "following"
                        and not any(k[0] == "box_for" and k not in self._said for k in wanted)):
                    # The race plan's stop for this lap was called, and what the car takes is no
                    # longer what was said: the box call again, with the fill as it is now.
                    again = ("box_again", lap, fill)
                    wanted[again] = f"Box this lap. {fill}"
                    kinds[again] = new_kind
                # The reminder, with the kind of tyre: never in the same moment as the box call itself,
                # nor after a box call that came this late in the lap (that call was the reminder).
                if frac >= self.REMIND_FRAC and ((box_said and (said_frac or 0.0) < self.REMIND_FRAC)
                                                 or (not box_said and ("cross_box", to, ep) in self._said)):
                    kind = said_kind if box_said else to
                    # The tyres by the compound's own name: "Box, box. All New Mediums." (never "All
                    # New Slicks.": no compound has that name).
                    wanted[("remind", lap)] = "Box, box. " + (
                        f"Box for {word}." if cross_on else
                        f"All New {kind_noun(state, kind, take)}." if kind else "Box this lap.")
            # Where the car comes out, a call of its own at each point: one lap before the pit entry
            # (straight after "Box this lap." when the pit entry is late in the lap) and half a lap
            # before it. Handed to the voice only when it is free, so it is said at once with the
            # place of that moment; past its point it is dropped rather than said late
            # (rejoin_point; LIVE_STALE_S in the voice's queue).
            point = rejoin_point(stop.get("to_entry_laps"), until, stop.get("entry_frac"))
            multi = len({c.get("cls") for c in state.get("cars", [])}) > 1
            if point and stop.get("phase") in ("run", "box") and stop.get("lap") is not None \
                    and (take or {}).get("rejoin"):
                wanted[("rejoin", stop["lap"], point)] = rejoin_words(take, multi)
            # The pit menu's fuel ratio is too low for the coming stint: said once a stint, from
            # three laps out, while there is still time to change it.
            if until <= 3 and player.get("ratio_status") == "low" and player.get("ratio_recommended") is not None:
                wanted[("ratio",)] = f"Fuel ratio too low. Set {ratio_words(player['ratio_recommended'])}."
            # A car without virtual energy: the pit menu's FUEL setting puts in too little for the stop
            # (menufuel.py), said the same way: once a stint, from three laps out.
            menu_said = menufuel.words(player)
            if until <= 3 and menu_said:
                wanted[("menu_fuel",)] = menu_said
        # The crossover, on its own when the stop is not this lap (then it is said with the box call).
        # (A call taken back and then due again in the same episode is a new call: keyed by the
        # take-backs so far.)
        backs = self._xo_backs.get((to, ep), 0)
        next_key = ("cross_next", to, ep, backs)
        if cross_on and not box_lap and cross_key not in self._said:
            wanted[cross_key] = f"Box for {word}. {cross_evidence_words(xo, word)}"
        elif (xo.get("status") == "next_stop" and to and (until is None or until > 1)
              and cross_key not in self._said):
            wanted[next_key] = f"{first_up(word)} at the next stop."
        elif xo.get("status") == "box" and to and not cross_on:
            # A locked plan stops later: its countdown is the instruction, the lap times are news.
            n = xo.get("locked_stop_lap")
            wanted[("cross_locked", to, ep)] = f"{first_up(word)} quicker. " + (
                f"Locked plan stops lap {n}." if n is not None else "Locked plan has no stop.")
        if (to and xo.get("status") in ("box", "next_stop") and xo.get("menu_warning")
                and (cross_key in self._said or next_key in self._said
                     or ("cross_locked", to, ep) in self._said or said_kind == to)):
            # The compound to set by its own name for slicks ("Set Mediums in the pit menu."): the
            # pit menu has no "slicks".
            menu = word if to != "dry" else kind_noun(state, to, take)
            wanted[("menu_tyres", to, ep, backs)] = f"Set {menu} in the pit menu."
        # "Wets at the next stop." was said, and the lap times no longer say so before that stop is
        # made (the call drops on the lap times, often a lap or more after "Rain stopping."): taken
        # back once, with the stop as it now stands, "No wets after all. Box lap 17. Keep These
        # Tyres.", and "Set Mediums in the pit menu." when the pit menu line was said. Not after the
        # stop (the pit exit forgets the call) nor once the tyres on the car have changed (a new
        # episode). Wets due again later are a new call: "Wets at the next stop." again.
        told = self._xo_told
        if told is not None:
            t_key = ("cross_next", told["to"], told["ep"], told["k"])
            if t_key not in self._said or ep != told["ep"]:
                self._xo_told = None
            elif xo.get("status") not in ("next_stop", "box") or to != told["to"]:
                words = f"No {kind_word(state, told['to'])} after all."
                if stop.get("lap") is not None and stop.get("phase") in ("run", "box"):
                    words += f" Box lap {stop['lap']}."
                    tw = tyre_words(take, name)
                    if tw:
                        words += f" {tw}."
                if ("menu_tyres", told["to"], told["ep"], told["k"]) in self._said:
                    on = ((state.get("compounds") or {}).get("player") or {}).get("cat")
                    if on in ("dry", "inter", "wet"):
                        menu = CAT_WORDS[on] if on != "dry" else kind_noun(state, on)
                        words += f" Set {menu} in the pit menu."
                wanted[("cross_back", told["to"], told["ep"], told["k"])] = words
        # A stop whose call changed the kind of tyre, and the car left on the old ones (the pit
        # menu was not set to them): said once, "You're still on Mediums."; the crossover goes on
        # watching, and calls the change again if it pays.
        still = self._still
        if still is not None:
            on = ((state.get("compounds") or {}).get("player") or {}).get("cat")
            if now - still["t"] > self.STILL_ON_S or on == still["kind"] or ("still_on", still["key"]) in self._said:
                self._still = None
            elif on == still["from"]:
                wanted[("still_on", still["key"])] = f"You're still on {kind_noun(state, on)}."
        tyres = state.get("tyres") or {}
        left = tyres.get("laps_left")
        # A wheel or the bodywork off (lostparts.py; state["damage"]["major"]): a puncture or a failed
        # tyre on a wheel that is off is not called as well.
        dmg = state.get("damage") if isinstance(state.get("damage"), dict) else {}
        lost_w = [w for w in ("FL", "FR", "RL", "RR") if w in (dmg.get("lost_wheels") or [])] if dmg.get("major") else []
        lost_b = bool(dmg.get("major") and dmg.get("lost_bodywork"))
        punct = [w for w in ("FL", "FR", "RL", "RR") if w in (tyres.get("punctured") or []) and w not in lost_w]
        failed = [w for w in tyres.get("failed") or [] if w not in punct and w not in lost_w]
        if failed:
            which = " and ".join(WHEEL_WORDS.get(w, w) for w in failed)
            gone = "tyre has failed" if len(failed) == 1 else "tyres have failed"
            fkey = ("failed", tuple(failed), tyres.get("sets_used"))
            wanted[fkey] = shorts[fkey] = f"The {which} {gone}. {SHORT_BOX}"
        elif left is not None and left <= 2.0 and tyres_pass_limit(state, stop, left) and not punct \
                and not (lost_w or lost_b):
            wanted[("tyres", tyres.get("sets_used"))] = tyre_warning_words(tyres)
        lkey = ("lost", dmg.get("lost_n"))
        lost_call = bool(lost_w or lost_b) and lkey not in self._said
        if lost_call and end and not lost_w:
            # The last laps: the bodywork off with no wheel lost is a damage report, not said (a
            # stop the engineer plans for it still has its box call).
            head, box = lost_head(lost_w, lost_b)
            self._end_drop(lkey, f"{head} {box}", state, lap)
            lost_call = False
        pkey = ("puncture", tuple(punct), tyres.get("sets_used"))
        if lost_call:
            # A wheel or the bodywork off (lostparts.py): first of all, at once and once for each part
            # lost, "You've lost the front left wheel. Box." or "Bodywork off: heavy damage. Box this
            # lap." The engineer makes the stop this lap and it repairs the car, so with the box call
            # for this lap still to say it is that call too, with what the car takes ("Bodywork off:
            # heavy damage. Box this lap. Fuel, 25 litres. Repair the damage."): never "Box" twice. A
            # lap the driver stays out on gets the box call for that lap as any stop does. A puncture
            # found at the same moment is named in it ("... wheel. Puncture, rear right. Box."), once.
            head, box = lost_head(lost_w, lost_b)
            if punct and pkey not in self._said:
                head += f" Puncture, {' and '.join(WHEEL_WORDS.get(w, w) for w in punct)}."
                together[lkey] = pkey
            words = f"{head} {box}"
            shorts[lkey] = f"{head} {SHORT_BOX}"      # (never the fuel and tyres of this lap's box call)
            bkey = ("box", lap)
            if box_lap and bkey in wanted and bkey not in self._said:
                call = wanted.pop(bkey)
                rest = call[len("Box this lap."):].strip() if call.startswith("Box this lap.") else None
                words = f"{head} {box} {rest}".strip() if rest is not None else f"{head} {call}"
                if lkey in together:
                    together[pkey] = bkey
                else:
                    together[lkey] = bkey
                if bkey in kinds:
                    kinds[lkey] = kinds.pop(bkey)
            wanted = {lkey: words, **wanted}
        elif punct and pkey not in self._said:
            # A puncture (punctures.py): first of all, at once and once, "Puncture, front left. Box this
            # lap." With the stop this lap (the engineer plans it so: at least that tyre new) it is the
            # box call itself, with what the car takes: never "Box this lap." twice. Once said, a lap
            # the driver stays out on gets the box call for that lap as any stop does ("Box this lap.
            # Fuel, 25 litres. Front Mediums. Keep Rears."): it is not taken into the puncture call.
            head = f"Puncture, {' and '.join(WHEEL_WORDS.get(w, w) for w in punct)}."
            shorts[pkey] = f"{head} {SHORT_BOX}"
            bkey = ("box", lap)
            if box_lap and bkey in wanted and bkey not in self._said:
                words = f"{head} {wanted.pop(bkey)}"
                together[pkey] = bkey
                if bkey in kinds:
                    kinds[pkey] = kinds.pop(bkey)
            else:
                words = f"{head} Box this lap."
            wanted = {pkey: words, **wanted}

        # The calls not about the stop: after the pit calls in `wanted`, in this order.
        # A practice data run's own lines, each once ("This car needs fuel ratio 0.86. ...", "Data run complete.").
        wanted.update(datarun_calls(state, False))
        # The race brief's lines (practice, qualifying and warm-up with a race plan picked): Execute
        # Race Plan's brief, a note that the plan is for another track, class or car, the reminders.
        for key, words in brief_calls(state, False).items():
            wanted[key] = words
            if key[0] == "brief":
                together[key] = ("brief", 0)     # the brief asked for stands in for the one on joining
        sector = state.get("fastest_sector") if self.sector_calls else None
        if sector and 0 <= now - sector["at_s"] <= self.SECTOR_FRESH_S:
            # Said at once (no settling: a sector time does not flicker), but after any pit call.
            wanted[("sector", sector["lap"], sector["sector"])] = sector_words(sector["sector"], sector["time_s"])
        # The weather, once each time it happens (weather.py holds each before it says so).
        wx = state.get("weather") or {}
        eps = wx.get("episodes") or {}
        if wx.get("raining") and eps.get("rain"):
            wanted[("rain", eps["rain"])] = "Rain starting."
        if not wx.get("raining") and eps.get("rain_stop"):
            wanted[("rain_stop", eps["rain_stop"])] = "Rain stopping."
        if wx.get("drying") and eps.get("drying"):
            wanted[("drying", eps["drying"])] = "Track drying."
        # What the damage costs a lap, measured on the clean laps after the hit, and whether repairing it
        # at the next stop pays (damagecost.py): once a damage episode, "Damage costs 0.8 a lap. 20 laps
        # after the stop: repair at the stop." (or "... not worth repairing."). The plans follow it already.
        # Not once the stop it was about is made ("stop_made": the car has been in the pits since).
        adv = (((state.get("damage") or {}).get("cost") or {}).get("advice")) if isinstance(state.get("damage"), dict) else None
        if adv and adv.get("words") and not adv.get("stop_made"):
            wanted[("damage_cost", state["damage"]["cost"]["n"])] = adv["words"]
        # Claude's rain check saw the weather swing to wetter or drier (claudecheck.RainCheck), by the
        # compound's own name: "The track is drying: Mediums may be needed soon." Once a swing.
        rc = state.get("rain_check") or {}
        if rc.get("swing_n") and rc.get("swing_words") and state["session"].get("race"):
            wanted[("rain_swing", rc["swing_n"])] = rc["swing_words"]
        # The race plan, once when it is first followed: "Race plan: long first. First stop lap 29."
        # And, made dry on a wet start: "Race plan was made dry. Stops will be re-worked as it goes."
        wanted.update({k: w for k, w in plan_said.items() if k[0] == "plan_start"})
        wanted.update({k: w for k, w in plan_said.items() if k[0] == "plan_wet"})
        if (self.plan_calls and state["session"].get("race") and state.get("plans") and not state.get("guide")
                and state["player"].get("laps_done", lap - 1) >= 1 and not (state.get("call") or {}).get("thinking")):
            # Only while none is locked, after one lap is done (the fuel use is measured): PLAN_READ_LAPS
            # (20) laps before the earliest stop, and again PLAN_AGAIN_LAPS (10) before it if still none
            # is locked; each stop of the race. Ready later than that: at once, said one time.
            stage = plan_stage(state["plans"], lap, self.PLAN_READ_LAPS, self.PLAN_AGAIN_LAPS)
            if stage is not None:
                n = (me or {}).get("pit_stops", 0)
                if stage == self.PLAN_AGAIN_LAPS and ("plans", n, self.PLAN_READ_LAPS) not in self._said:
                    self._said.add(("plans", n, self.PLAN_READ_LAPS))     # ready late: once, not twice
                wanted[("plans", n, stage)] = plans_words(state["plans"], state.get("call"), lap, self.choose_keys,
                                                          state.get("pit_window"))
        # Claude's re-check after an incident: once, from the latch, after the radio has said the incident.
        rc = self._recheck
        if rc is not None and (state.get("radio") or {}).get("incident_pending") != rc["n"]:
            wanted[("recheck", rc["n"])] = self._recheck_words(state, rc)
        win = state.get("pit_window")
        if (self.plan_calls and state["session"].get("race") and win and win["from"] < win["to"]
                and win["from"] <= lap < win["to"] and state["player"].get("laps_done", lap - 1) >= 1):
            # The window opens: once before each stop. Not when the stop the calls follow (the locked
            # plan's, else the recommended one's) is outside it: a plan with fewer stops, saving fuel.
            if stop.get("lap") is None or win["from"] <= stop["lap"] <= win["to"]:
                wkey = ("window", (me or {}).get("pit_stops", 0))
                wanted[wkey] = f"Pit window open. Box between lap {max(win['from'], lap)} and {win['to']}."
                for k in wanted:                     # the plans read out now say the window: not twice
                    if k[0] == "plans":
                        together[k] = wkey
        if self.gap_calls and self._gap_lap(state, stop, failed or punct, lap, now):
            # The last laps: a car more than radio.END_GAP_S away is left out (both: no gap call).
            words = gap_words(end_rivals(state.get("rivals")) if end else state.get("rivals"))
            if words:                        # must stay worth saying while it settles
                wanted[("gap", lap)] = words

        if end:
            # The last laps of a race: the calls that no longer matter (END_DROP) are dropped unsaid.
            for key in [k for k in wanted if k[0] in self.END_DROP]:
                self._end_drop(key, wanted.pop(key), state, lap)
        # iRacing's pits closed under a caution: nothing says "box" (BOX_WORD), but an emergency.
        full = {k: wanted.get(k) for k in shorts}
        wanted = self._pits_closed(wanted, together, kinds, state, lap, frac, entry, now)
        # (A warning the closed pits worded again keeps those words: no short one that says "box".)
        shorts = {k: s for k, s in shorts.items() if wanted.get(k) == full[k]}
        self._pending = {k: self._pending.get(k, now) for k in wanted}
        # The pit calls come first in `wanted`; once one goes, the info calls wait for the next update
        # the voice is free, so none is queued behind it and dropped as stale (a new best sector, a
        # fact with the voice's usual limit, goes with it: after it in the queue).
        out, waiting, info_out, urgent_out = [], False, False, False
        radio = state.get("radio") or {}
        for key, words in wanted.items():
            lost = self._retry.get(key)
            if lost is not None and key[0] in self.INFO and now - lost["at"] > RETRY_FRESH_S \
                    and not (key[0] in self.MUST_HEAR and (self._made.get(key) or {}).get("fight_from") is not None):
                # Lost by the voice and not said again in time: too old now, never said late (but a
                # must-hear warning that has waited for a fight or a car alongside: said once it may be,
                # while still wanted).
                del self._retry[key]
                self._said.add(key)
                rec = self._made.pop(key, None)
                self.log.event("dropped", rec["cid"] if rec else lost["cid"], why="too old to say again")
                continue
            if key in self._said:
                continue
            info = key[0] in self.INFO
            rec = self._made.get(key)
            if rec is None:
                rec = self._made[key] = {"cid": self.log.new_id(), "words": words.strip(), "why": None}
                self.log.event("made", rec["cid"], src="pit", tag=key[0], priority=INFO_LEVEL if info else URGENT,
                               words=words.strip(), figures=self._figures(key, state, lap))
            why = None
            # A must-hear warning: never with a car right alongside (as soon as it is not), and in a
            # fight (a car close or a pack) one held as the driver is busy waits FIGHT_WAIT_S at most.
            must = key[0] in self.MUST_HEAR
            fight_over = must and rec.get("fight_from") is not None and now - rec["fight_from"] >= FIGHT_WAIT_S
            if must and radio.get("alongside"):
                why = "car alongside"                    # said as soon as it is not, if still true then
                rec.setdefault("fight_from", now)
                if not info:
                    waiting = True                       # the info calls wait behind it
            elif info and hold_why and key[0] not in self.SAFETY_INFO:
                why = hold_why                           # Ask Bernie: said after the plan, if still wanted
            elif info and (waiting or (urgent_out and key[0] != "sector")):
                why = "a pit call goes first"            # a pit call is settling or going: it goes first
            elif info and info_out:
                why = "one call at a time"               # one info call is going this update
            elif key[0] == "sector":
                if radio.get("traffic"):     # traffic as the sector ends: skipped, not held
                    self._said.add(key)
                    self.log.event("dropped", self._made.pop(key)["cid"], why="traffic as the sector ended")
                    continue
            elif info and radio.get("busy") and not fight_over:
                why = "driver busy: a car close, a pack or not on a straight"   # radio.py; said when clear
                if must and radio.get("fight"):
                    rec.setdefault("fight_from", now)    # a must-hear warning: FIGHT_WAIT_S from here at most
            elif info and not voice_free:
                why = "voice busy"           # said when the voice is free, with the figures of then
            elif key[0] == "rejoin" and (waiting or urgent_out or not speaker_free):
                # After the box call (settling or going), and only when the voice is free: said at
                # once, with the place of that moment. The info calls wait behind it.
                why = "a pit call goes first" if waiting or urgent_out else "voice busy"
                waiting = True
            if why is None and (key[0] in self.AT_ONCE or now - self._pending[key] >= self.settle_s):
                self._said.add(key)
                link = key
                while link in together and together[link] not in self._said:
                    # Said as one call: the other is not said again (and what that one carried: a
                    # puncture said as the box call that carried another, a lost part with a puncture).
                    link = together[link]
                    self._said.add(link)
                if key[0] == "cover_now":
                    self._cover_lap = lap
                if key[0] == "cross_next":   # what a take-back would take back
                    self._xo_told = {"to": key[1], "ep": key[2], "k": key[3]}
                if key[0] == "cross_back":   # taken back: the same call again is a new one
                    self._xo_backs[(key[1], key[2])] = key[3] + 1
                    self._xo_told = None
                    if self._box_kind is not None and self._box_kind[0] == lap:
                        # The box call for this lap said the other tyres: the take-back stands in
                        # for it now (no "You're still on Mediums." after the stop as now called).
                        self._box_kind = (lap, take_kind, self._box_kind[2])
                if key[0] == "plan_changed":
                    self._plan_lap, self._plan_to = lap, plan_to
                    # The countdown is to the new lap from here: its calls are due again, but for the
                    # one this call stands in for ("Box lap 16." with the fill, on lap 15, is "Box next lap.").
                    for n, kind in COUNTDOWN.items():
                        self._said -= {k for k in self._said if k[0] == kind}
                        if until == n and stop.get("lap") == plan_to[1]:
                            self._said.add((kind, plan_to[1]))
                if key in kinds:             # what the box call for this lap said about the tyres
                    if key[0] != "box_for":  # ... and about what the car takes
                        self._box_take = (lap, take_words(take, name))
                        self._said -= {k for k in self._said if k[0] == "box_again" and k != key}
                    self._box_kind = (lap, kinds[key], frac if key[0] != "box_again" or said_frac is None else said_frac)
                    if key[0] == "box" and cross_on:
                        self._said.add(("cross_box", to, ep))   # the full crossover call: once an episode
                del self._made[key]
                if info or key[0] in self.RETRY_WARN:
                    # Followed until the voice has said it to the end (_heard): lost, it is due again once.
                    self._sent[rec["cid"]] = {"key": key, "words": words.strip(), "at": now,
                                              "retried": self._retry.pop(key, None) is not None}
                figs = self._figures(key, state, lap)
                if key[0] == "rejoin" and (take or {}).get("rejoin"):
                    # Counted as said once the voice starts it (voice_event): a call dropped unsaid
                    # is not what the driver heard.
                    multi = len({c.get("cls") for c in state.get("cars", [])}) > 1
                    self._rejoin_pending[rec["cid"]] = _rejoin_value(take["rejoin"], multi)
                if words.strip() != rec["words"]:
                    self.log.event("reworded", rec["cid"], words=words.strip(), figures=figs)
                if must and rec.get("fight_from") is not None:
                    # A must-hear warning that waited for a fight or a car alongside: what let it go.
                    self.log.event("must_hear", rec["cid"], tag=key[0], waited_s=round(now - rec["fight_from"], 1),
                                   why="no longer alongside" if rec["why"] == "car alongside" else
                                   f"{FIGHT_WAIT_S:.0f} s up in a fight" if fight_over else "the fight is over")
                out.append(Call(words.strip(), urgent=not info,
                                stale_s=LIVE_STALE_S if key[0] in self.LIVE else None,
                                cid=rec["cid"], worded_at=time.time(), figures=figs,
                                until=None if info else call_until(
                                    # "Plan changed. Box lap 16." with the fill, on lap 16: this lap's box call
                                    # (a puncture or a lost part that is it too keeps its news: never in
                                    # the pit lane only)
                                    "box" if key[0] == "plan_changed" and together.get(key) == ("box", lap)
                                    else key[0], lap, frac, entry),
                                kind=key[0], short=shorts.get(key) if key[0] in SHORT_KINDS else None))
                info_out = info_out or info
                urgent_out = urgent_out or not info
                continue
            if why is None:
                why = "settling"
                if not info:
                    waiting = True
            if why != rec["why"]:
                rec["why"] = why
                self.log.event("held", rec["cid"], why=why)
        # Made and no longer wanted: dropped unsaid (the gap closed, the moment passed ...).
        for key in [k for k in self._made if k not in wanted or k in self._said]:
            rec = self._made.pop(key)
            with_other = key in self._said
            if self._retry.pop(key, None) is not None:
                self._said.add(key)          # lost and no longer true: not said again, ever
            self.log.event("dropped", rec["cid"],
                           why="said with another call" if with_other else "no longer true or too late")
        if self._recheck is not None and ("recheck", self._recheck["n"]) in self._said \
                and not any(r["key"] == ("recheck", self._recheck["n"]) for r in self._sent.values()):
            self._recheck = None             # said (to the end: kept while the voice has it, so lost it goes again)
        if ("box", lap) in self._said and stop.get("lap") is not None:
            self._called_stop = stop["lap"]  # the box call for this stop was said (for the pit lane)
        return out

    @staticmethod
    def _recheck_words(state: dict, rc: dict) -> str:
        """The re-check call, worded now: Claude's plan (its latest answer about this incident, else
        the one latched), against the plan locked at this moment."""
        call = state.get("call") or {}
        mine = call.get("source") == "claude" and rc["n"] in (call.get("incident"), call.get("checked_incident"))
        rec = call.get("recommended") if mine else rc.get("rec")
        return recheck_words(dict(state, call=dict(call, recommended=rec)), rc["n"])

    def voice_event(self, cid: int | None, status: str, why: str | None = None, ours: bool = True) -> None:
        """The voice's report on a line (server.py, from voice.Speaker.on_event): a rejoin or "Out P_"
        call counts as heard when the voice starts it ("playing"), and is forgotten when dropped. A
        call of this session (`ours`) said to the end or lost (cut off, or dropped unsaid behind
        another line: voice.lost_line) is noted, and dealt with at the next update (_heard)."""
        if ours and cid is not None and cid in self._sent and status in ("done", "interrupted", "dropped"):
            self._news.append((cid, status, why))
        if cid is None or cid not in self._rejoin_pending:
            return
        if status == "playing":
            self._rejoin_said = self._rejoin_pending.pop(cid)
        elif status in ("dropped", "interrupted"):
            self._rejoin_pending.pop(cid, None)

    def unfinished(self) -> list[int]:
        """The calls handed to the voice and not yet said to the end: none of them counts as said yet."""
        return sorted(self._sent)

    def _heard(self, now: float) -> None:
        """What the voice has reported since the last update (voice_event). Said to the end: said. Lost
        (cut off, or dropped unsaid behind another line): not said, so due again once -- an info
        call if still wanted within RETRY_FRESH_S, an urgent warning (RETRY_WARN) while still current
        -- worded again from the figures of then, with the same call number. Lost again: dropped,
        one retry per call. A call the voice never answers about is let go after SENT_FORGET_S."""
        while self._news:
            cid, status, why = self._news.popleft()
            rec = self._sent.pop(cid, None)
            if rec is None or status == "done" or not lost_line(status, why):
                continue
            if status == "interrupted":
                what = f"cut off ({why})" if why else "cut off"
            else:
                what = f"dropped ({why})"
            key = rec["key"]
            if rec["retried"]:
                self.log.event("dropped", cid, why=f"lost again: {what}; said again once at most")
                continue
            self._said.discard(key)
            self._retry[key] = {"cid": cid, "at": now}
            self._made[key] = {"cid": cid, "words": rec["words"], "why": None}
            info = key[0] in self.INFO
            self.log.event("retry", cid, why=what, tag=key[0], fresh_s=RETRY_FRESH_S if info else None)
        for cid in [c for c, r in self._sent.items() if now - r["at"] > SENT_FORGET_S]:
            del self._sent[cid]

    def _pit_in_call(self, state: dict, lap: int) -> list[Call]:
        """In the pit lane for the stop counted down to, when its box call was never said: the car
        came in at the first pit entry after "Box next lap." (as it did in a practice data run, a
        lap before the stop planned), so the set-up is said at once, once a visit: "In the pits.
        Energy to 100 percent, 30 laps. Fuel ratio 0.82. 82 litres. All New Mediums." Worded from
        Main's stop box (state["next_stop"]["countdown"]), so the screen and the voice say the same.
        Urgent. Not for a car that came in with the stop more than a lap away."""
        card = (state.get("next_stop") or {}).get("countdown") or {}
        key = ("pit_in", self._pit_key)
        if card.get("laps_until") is not None or card.get("came_in_from") is None or card["came_in_from"] > 1 \
                or card.get("stop_lap") == self._called_stop or key in self._said or not card.get("words"):
            return []
        self._said.add(key)
        words = card["words"]
        figs = {"lap": lap, "stop_lap": card.get("stop_lap"), "laps_until": card.get("came_in_from")}
        cid = self.log.new_id()
        self.log.event("made", cid, src="pit", tag="pit_in", priority=URGENT, words=words, figures=figs)
        return [Call(words, urgent=True, cid=cid, worded_at=time.time(), figures=figs, kind="pit_in")]

    def _datarun_now(self, state: dict, voice_free: bool = True) -> list[Call]:
        """In the pits, the garage or after the flag, where no other call is made: the practice data
        run's line that is due (datarun_calls), one an update, handed to the voice only when it is
        free. Not urgent. A line said here is not said again on the track, nor one said there here."""
        player = state.get("player") or {}
        wanted = datarun_calls(state, bool(player.get("in_pit")))
        key = next((k for k in wanted if k not in self._said), None)
        if key is None or not voice_free:
            return []
        self._said.add(key)
        words = wanted[key].strip()
        figs = {"lap": player.get("lap"), "line": key[2]}
        cid = self.log.new_id()
        self.log.event("made", cid, src="pit", tag="datarun", priority=INFO_LEVEL, words=words, figures=figs)
        return [Call(words, urgent=False, cid=cid, worded_at=time.time(), figures=figs, kind="datarun")]

    def _brief_now(self, state: dict, voice_free: bool = True) -> list[Call]:
        """In the garage or the pits, where no other call is made: the race brief's line that is due
        (brief_calls; the full brief on joining the session is said here only), one an update,
        handed to the voice only when it is free, after any practice data run line. Not urgent. A
        brief asked for (Execute Race Plan) stands in for the one on joining."""
        wanted = brief_calls(state, True)
        key = next((k for k in wanted if k not in self._said), None)
        if key is None or not voice_free:
            return []
        self._said.add(key)
        if key[0] == "brief":
            self._said.add(("brief", 0))
        words = wanted[key].strip()
        figs = {"lap": (state.get("player") or {}).get("lap"), "line": key[0], "what": key[1]}
        cid = self.log.new_id()
        self.log.event("made", cid, src="pit", tag=key[0], priority=INFO_LEVEL, words=words, figures=figs)
        return [Call(words, urgent=False, cid=cid, worded_at=time.time(), figures=figs, kind=key[0])]

    def _out_call(self, state: dict, lap: int, voice_free: bool = True) -> list[Call]:
        """In the pit lane: "Out P14." once the car has stopped, and again leaving the box, when the
        place it comes out in (state["pit_rejoin"], worked out afresh every update) has moved
        OUT_MOVE places or more from the last rejoin the driver heard (a call dropped unsaid does
        not count: voice_event). Handed to the voice only when it is free, so it is said at once
        with the place of that moment; urgent, and dropped rather than said late."""
        pr = state.get("pit_rejoin") or {}
        phase = pr.get("phase")
        if phase not in ("standing", "leaving") or self._rejoin_said is None or pr.get("place") is None:
            return []
        multi = len({c.get("cls") for c in state.get("cars", [])}) > 1
        value = _rejoin_value(pr, multi)
        key = ("out", self._pit_key, phase)
        if value is None or key in self._said or abs(value - self._rejoin_said) < self.OUT_MOVE \
                or not voice_free:
            return []
        self._said.add(key)
        words = out_place_words(pr, multi)
        figs = self._figures(key, state, lap)
        cid = self.log.new_id()
        self.log.event("made", cid, src="pit", tag="out", priority=URGENT, words=words, figures=figs)
        self._rejoin_pending[cid] = value
        return [Call(words, urgent=True, stale_s=LIVE_STALE_S, cid=cid, worded_at=time.time(), figures=figs,
                     kind="out")]

    def _pits_closed(self, wanted: dict, together: dict, kinds: dict, state: dict, lap: int, frac: float,
                     entry: float | None, now: float) -> dict:
        """The calls as they may be said with iRacing's pits closed under a caution (BOX_WORD), and
        "Pits open." once they open again with something held. `together` and `kinds` lose what a
        news call said without its box words no longer carries."""
        closed = (state.get("session") or {}).get("pits_closed") is True
        if closed and not self._closed_on:
            self._closed_n += 1
            self._closed_held, self._open_due = False, None
        elif not closed and self._closed_on and self._closed_held:
            self._open_due = (self._closed_n, now)
        self._closed_on = closed
        if not closed:
            due = self._open_due
            if due is None:
                return wanted
            key = ("pits_open", due[0])
            if key in self._said or now - due[1] > PITS_OPEN_FRESH_S:
                self._open_due = None
                return wanted
            return {key: PITS_OPEN_WORDS, **wanted}       # first: the box call that is due follows it
        out: dict = {}
        short = closed_short(state, lap, frac, entry)
        if short:
            out[("closed_short", self._closed_n)] = \
                f"{PITS_CLOSED_WORDS} {short.capitalize()} won't last: box as soon as they open."
            self._closed_held = True
        for key, words in wanted.items():
            if not BOX_WORD.search(words) and key[0] not in CLOSED_HOLD:
                out[key] = words
                continue
            self._closed_held = True
            if key[0] in CLOSED_NEWS:
                # The news as ever, without the box words (and without the box call it carried: the
                # chain of calls said as one is cut at the first that is not news, so a lost wheel
                # with a puncture that carried this lap's box call leaves that box call unsaid).
                head = without_box(words)
                tail = PENALTY_CLOSED_WORDS if key[0] == "penalty" else PITS_CLOSED_WORDS
                out[key] = f"{head} {tail}".strip()
                link, seen = key, {key}
                while together.get(link) is not None:
                    nxt = together[link]
                    if nxt[0] not in CLOSED_NEWS or nxt in seen:
                        del together[link]
                        break
                    seen.add(nxt)
                    link = nxt
                kinds.pop(key, None)
                continue
            rec = self._made.pop(key, None)                # held: made again once they open, if still true
            if rec is not None:
                self.log.event("dropped", rec["cid"], why="pits closed")
        return out

    def _end_drop(self, key: tuple, words: str, state: dict, lap: int) -> None:
        """A call the last laps of a race leave unsaid (END_DROP, the bodywork off): counted as said so
        it is not made again, and in the radio log as made (if it was not yet) and dropped."""
        if key in self._said:
            return
        self._said.add(key)
        self._retry.pop(key, None)
        rec = self._made.pop(key, None)
        if rec is None:
            rec = {"cid": self.log.new_id()}
            self.log.event("made", rec["cid"], src="pit", tag=key[0],
                           priority=INFO_LEVEL if key[0] in self.INFO else URGENT, words=words.strip(),
                           figures=self._figures(key, state, lap))
        self.log.event("dropped", rec["cid"], why=END_WHY)

    @staticmethod
    def _figures(key: tuple, state: dict, lap: int) -> dict:
        """The live figures a call is worded from, for the radio log."""
        if key[0] == "out":
            pr = state.get("pit_rejoin") or {}
            return {"lap": lap, **{k: pr.get(k) for k in ("place", "class_place", "t_s", "phase", "stand_s",
                                                         "stand_from", "stood_s", "lane_loss_s", "repair_s")}}
        if key[0] in ("rejoin", "box", "box_again"):
            stop = state.get("next_stop") or {}
            take = stop.get("take") or {}
            r = take.get("rejoin") or {}
            return {"lap": lap, "stop_lap": stop.get("lap"), "laps_until": stop.get("laps_until"),
                    "to_entry_laps": stop.get("to_entry_laps"), "place": r.get("place"),
                    "class_place": r.get("class_place"), "t_s": r.get("t_s"), "est_stop_s": take.get("est_stop_s"),
                    "stand_from": take.get("stand_from") or "plan", "plan": stop.get("plan_name"),
                    "locked": stop.get("source") == "locked"}
        if key[0] in ("uc_off", "cover_now", "cover_off"):
            uc = state.get("undercut") or {}
            d = uc.get("defence") or {}
            return {"lap": lap, "locked_check": uc.get("locked_check"),
                    **({k: d.get(k) for k in ("rival", "box_lap", "gain_s", "gap_s", "due_from", "cover_gap_s",
                                              "cover_gap_se_s", "cover_gain_s", "cover_gain_se_s", "withdrawn")}
                       if key[0] in ("cover_now", "cover_off") else {})}
        if key[0] == "damage_cost":
            cost = (state.get("damage") or {}).get("cost") or {}
            adv = cost.get("advice") or {}
            return {"lap": lap, "before_s": cost.get("before_s"), "cost_s": cost.get("cost_s"),
                    **{k: adv.get(k) for k in ("repair", "repair_s", "laps_after", "laps_left", "gain_s")}}
        if key[0] == "gap":
            out = {}
            for side in ("ahead", "behind"):
                r = (state.get("rivals") or {}).get(side)
                if r:
                    out[side] = {"number": r.get("number"), "gap_s": r.get("gap_s"), "in_pit": r.get("in_pit")}
            return {"lap": lap, "gaps": out}
        stop = state.get("next_stop") or {}
        return {"lap": lap, "stop_lap": stop.get("lap"), "laps_until": stop.get("laps_until")}

    def _gap_lap(self, state: dict, stop: dict, failed: list, lap: int, now: float) -> bool:
        """Whether this is the moment for the once-a-lap gap call: a race, a few seconds after the
        line, from lap 2 on, not on the in-lap or the out-lap, and no stop due this lap or next."""
        if not state["session"].get("race") or self._line_at is None or not 0 <= now - self._line_at <= self.GAP_WINDOW_S:
            return False
        if state["player"].get("laps_done", lap - 1) < 1 or self._pit_lap == lap or failed:
            return False
        until = stop.get("laps_until")
        if stop.get("phase") == "box" or (until is not None and until <= 1 and stop.get("phase") in ("run", "box")):
            return False
        return True
