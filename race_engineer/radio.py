"""The engineer's radio: the calls that are neither about the stop (pitcalls.py) nor a faster class
closing (traffic.py).

Radio.update(snap, state, lap_log) runs every update, before the pit calls, and gives state["radio"]
and Radio.calls, said at the voice's info level unless noted:

  Over the line ("lap_time" then "lap": the lap time at once, the rest later, see below): one of
      three short calls, in turn: "Lap 1:49.3, 4 tenths quicker than last
      lap." (against the lap before, when both were clean; "the same as last lap"), "Lap 1:49.3. Gap
      ahead 2.4 seconds, gained 3 tenths. Gap behind 1.8 seconds, lost 2 tenths." (in a race: the
      cars one place ahead and behind in the class; a side is left out as the old gap call left it
      out: 1 s or less, a lap or more apart, in the pits), "Lap 1:49.3. Last five average 1:49.8."
      (from three clean laps: "Last three average"). One with nothing to add gives way to the next.
      ", best lap" goes with any of them when the lap beats every clean lap before it this session
      (from the third). It replaces the once-a-lap gap call (PitCalls is made with gap_calls off
      when this is on), and like it is not said on the laps the pit calls need: a stop due this lap
      or next, "Box now", a failed tyre, nor at the end of a lap through the pits.
  Tyres ("tyres"): out of the pits (or the garage, or first seen on track) on cold tyres, "Tyres are
      cold. Front left 41 degrees. Take care." (said at the traffic level: it matters now), then once
      all four have reached the window "Tyres are in the window." with each corner's tread and
      temperature; or, still not all in it after two laps of the stint, the tyre report (which says
      which are cold). Every 12 laps, and on the tyre report key: "Tyre report. Tread: fronts 72 and
      70, rears 80 and 78 percent. Temperatures: fronts 88 and 91, rears 85 and 86. All in the
      window." (or "Front right hot, 104."). The window: the game's optimal temperature for the tyre
      (Le Mans Ultimate's mOptimalTemp) plus or minus WINDOW_C; else a usual window for the kind of
      tyre (DEFAULT_WINDOW).
  Wear ("wear"), at the line: the worst tyre each time it goes below 80, 70, 60 ... percent ("Rear
      left tread down to 69 percent. Front left 82, front right 85, rear right 78."), and a lap that
      took much more from one tyre than from the others, a lock-up or a slide ("Rear left tread 78
      percent, lost 10 that lap. ..."). New tyres start the steps again.
  Incidents ("incident"): a spin, a crash or a lock-up that took tread off the tyres or damaged the
      car (state["incident"], hits.py), once it has settled: "Spin. Front left lost 8 percent, now
      61. Rear left lost 5, now 64. Front right 69, rear right 70. Repair adds about 25 seconds.
      Plans re-estimated, Claude is checking them." ("Contact." when the damage rose, "Tyres took a
      hit." for a lump of tread alone; the tyres that lost 1 percent or more by how much they lost,
      the others close it; the repair when the game, or the damage, says it adds a second or more,
      "about" when it is the app's estimate; "Claude is checking them" only while Claude's re-check
      of this incident waits or runs, "Claude has re-checked them" once it has answered it, else
      just "Plans re-estimated.").
      On iRacing, which measures the tread only in the pit stall: "Incident. Tyre wear is measured
      at the stop." (or "Spin. ..."), with the repair. It goes before every other call that waits,
      once per incident, and is dropped at the pit exit or with new tyres. Said, it counts for the
      wear steps it covers, and the lap of the incident is not judged for "lost N that lap" (the
      call already said it); while an incident is still settling, or its call waits to be said, the
      wear call, the tyre report and the rest of the lap call wait for it (the lap time is not held).
  Temperatures ("temps"): when the track has warmed or cooled by more than 5 C since it was last
      said (or the session began): "Track temperature down 6 degrees, now 24. Air 18, down 3." On the
      temperature key: "Track 24 degrees, air 18. Since the start: track down 6, air down 3."
  Retirements ("out"): in a race, a car of the player's class out of it (the game says so, or it
      has left the session): "Car #7 is out, from P3 in class." Other classes are listed, not said.
  Stint pace ("pace"): every 5 laps of a stint, from 4 clean laps on, when there is something worth
      saying: how far off (or ahead of) the pace of the car ahead in the class over the stint, and
      in which sector most ("Car #7 ahead is 4 tenths a lap quicker this stint, most in sector 2,
      3 tenths."), and a sector whose times spread too much ("Sector 2 is inconsistent, 5 tenths
      between laps. Best 31.2, average 31.6.").

When the calls above are said: they wait (Radio._held) and go one at a time, each SPACING_S after
the last one ended (the pit calls' info lines count: the server says so with Radio.spoke()), in the
order of HELD_ORDER, and
  - on a long straight (Straights: learnt from the player's own laps; until they are known, or on a
    track with none, anywhere), with room on it to say the call -- or, for the rest of the lap call
    (below), anywhere with no car within CLEAR_ROAD_S;
  - never while a car is within CLOSE_S on the road ("close"), and not in a pack (PACK_CARS cars
    within PACK_S) -- except a tyre call that has waited PACK_PATIENCE_S, which then goes on a
    straight anyway.
The lap time itself is never held: it is said at the line ("Lap 1:49.3." or "Lap 1:49.3, best lap.",
tag "lap_time"), whatever the road and the track, and the rest of the lap call ("4 tenths quicker
than last lap.", the gaps or the average: tag "lap") waits as above.
A call too old for its news is dropped (the rest of the lap call after LAP_HOLD_S). state["radio"]["busy"] says
whether the info calls must wait now, and PitCalls holds its own info calls (gaps, sectors, weather,
plans) on it too. Pit calls and traffic calls are never held.

Close quarters ("close"): when a pass is done, a car the player was alongside and is now clear of:
"Clear." (traffic level): after a pass with a car of the class, either way, or a faster class
getting by; not after the player's own pass of a slower class (a Hypercar in the GT3s would hear it
non-stop). When the pass was the player's, in a race, on a car of the same class it had been
following for a while, and the place is gained (better than when the move began): "Clear. Nice
move, that's P5." (the class place in a race with more than one class) -- at most every
OVERTAKE_GAP_S, and never the same place twice within PLACE_REPEAT_S (a place lost and taken back,
or a place that flickers, is not news again). Nothing at all on a race's first two laps (the field
is still bunched), nor while another car is near (within PACK_S).

Nothing is said in the pit lane (except the cold tyres, at its exit), before the start, under a
full-course yellow, or after the finish. Standard library only.
"""
from __future__ import annotations

import math
import statistics

from .plans import TYRE_CHANGE_PCT
from .voice import INFO, TRAFFIC
from .weather import compound_category

# Close quarters.
CLOSE_S = 0.6               # a car this close on the road (either side): the info calls wait
BUSY_HOLD_S = 2.0           # ... and still wait this long after it has gone
ALONGSIDE_M = 10.0          # nearer than this (centre to centre): alongside
CLEAR_M = 16.0              # an alongside car this far away: clear
CLEAR_QUIET_S = 4.0         # "Clear." no more often than this
FOLLOW_S = 1.5              # a car of the class this close ahead: being followed
FOLLOW_MIN_S = 15.0         # ... for this long before a pass counts as a fight for the place
FOLLOW_FORGET_S = 30.0      # not followed for this long: the following starts again
PLACE_WAIT_S = 5.0          # the place must improve within this long after the pass
OVERTAKE_FROM_LAP = 3       # in a race, no pass calls before this lap: the field is still bunched
OVERTAKE_GAP_S = 30.0       # "Nice move" no more often than this
PLACE_REPEAT_S = 120.0      # ... and the same place not again within this long (lost and taken back)
# When to talk: one call at a time, on a long straight, not in a pack.
PACK_S = 1.5                # cars this close on the road (either side)...
PACK_CARS = 2               # ... this many of them: a pack, and the info calls wait
SPACING_S = 6.0             # quiet between one info call's end and the next
WORDS_PER_S = 2.6           # the voice's pace, to tell how long a call lasts
STRAIGHT_BINS = 200         # the lap in this many pieces, to learn where the straights are
STRAIGHT_MIN_M = 350.0      # a straight at least this long
STRAIGHT_SPAN_M = 120.0     # over this distance...
STRAIGHT_DEG = 6.0          # ... the car turns less than this
STRAIGHT_V_FRAC = 0.6       # ... and is above this share of its top speed
STRAIGHT_ROOM_S = 6.0       # a call starts with this long of straight left (or its own length, if shorter)
STRAIGHT_FIT = 0.6          # ... or, on a track of short straights, this share of the longest one
PACK_PATIENCE_S = 90.0      # a tyre call kept waiting this long goes on a straight even in a pack
# Over the line.
LAP_HOLD_S = 45.0           # the rest of the lap call waits this long for its moment, then is dropped
LAP_TIME_STALE_S = 15.0     # the lap time itself, said at the line, is dropped if the voice is this late
CLEAR_ROAD_S = 3.0          # no car within this many seconds on the road: the rest of the lap call goes anywhere
TRAFFIC_S = 1.5             # a car this near on the road: traffic, and a new best sector is not said
AVG_LAPS = 5
GAP_MIN_S = 1.0             # as the old gap call: a gap of 1.0 s or less is left out
# Tyres.
REPORT_EVERY = 12           # laps between tyre reports
COLD_REPORT_LAPS = 2        # still not in the window after this many laps of the stint: the report anyway
WEAR_STEP = 10              # each tyre's tread said each time it goes below a multiple of this...
WEAR_FROM = 80              # ... from this percent down
# The steps each tyre's tread is said at (TYRE_CHANGE_PCT, 45: the plans change tyres below it, and
# the call says so).
WEAR_STEPS = tuple(sorted(set(range(WEAR_FROM, 0, -WEAR_STEP)) | {int(TYRE_CHANGE_PCT)}, reverse=True))
LOSS_PCT = 3.0              # one tyre losing this much tread in a lap...
LOSS_TIMES = 2.0            # ... and this many times the usual (the median of the four, and the
                            # median of what that tyre lost on its recent laps): said
LOSS_LAPS = 3               # laps back to back needed before a loss is judged
LOSS_HISTORY = 6            # the recent laps of each tyre's loss kept
TYRE_KEEP_S = 300.0         # the tyre calls wait this long for a moment to be said
WINDOW_C = 12.0             # the window either side of the game's optimal temperature
DEFAULT_WINDOW = {"dry": (75.0, 100.0), "inter": (50.0, 80.0), "wet": (40.0, 70.0)}
# Temperatures.
TEMP_STEP_C = 5.0           # the track must move more than this to be said
# Stint pace.
PACE_EVERY = 5
PACE_MIN_LAPS = 4
PACE_LAPS = 6               # the laps compared (the most recent clean ones of the stint)
PACE_SAY_S = 0.2            # a difference to the car ahead worth saying (a lap)
SPREAD_SAY_S = 0.2          # a sector's spread (standard deviation) worth saying, at least...
SPREAD_SAY_FRAC = 0.008     # ... and this share of the sector
CLOCK_BACK_S = 5.0          # the clock going back this far is a restart (as the sources take it)
OUT_AFTER_S = 60.0          # race time before a car leaving the session counts as out
GONE_S = 15.0               # a car missing this long has left
INFO_STALE_S = 25.0         # radio info lines may wait this long in the voice's queue
# Which held call goes first when several wait (by tag; a retirement has none).
HELD_ORDER = {"incident": -1, "lap": 0, "wear": 1, "tyres": 2, "tyre_report": 3, None: 4, "pace": 5, "temps": 6}
WHEELS = ("front left", "front right", "rear left", "rear right")
# Incidents (hits.py).
INCIDENT_NAME_PCT = 1.0     # a tyre that lost this much tread in the incident is named with its loss
INCIDENT_HEAD = {"spin": "Spin.", "contact": "Contact.", "tyres": "Tyres took a hit."}
INCIDENT_NOUN = {"spin": "the spin", "contact": "the contact", "tyres": "the hit"}


class RadioCall(str):
    """One radio call: its words, its level (voice.INFO or voice.TRAFFIC), how long it may wait in
    the voice's queue, and its tag (a newer call with the same tag replaces a waiting one)."""
    urgent = False

    def __new__(cls, text: str, priority: int = INFO, stale_s: float = INFO_STALE_S, tag: str | None = None):
        call = super().__new__(cls, text)
        call.priority, call.stale_s, call.tag = priority, stale_s, tag
        return call


# -- words ----------------------------------------------------------------------------------------

def lap_time_words(s: float) -> str:
    """1:49.3 (tenths, rounded half up; under a minute: 58.4)."""
    t = math.floor(s * 10 + 0.5) / 10
    m, sec = divmod(t, 60)
    return f"{int(m)}:{sec:04.1f}" if m else f"{sec:.1f}"


def delta_words(x: float) -> str:
    """3 tenths, 1 tenth, 1.2 seconds (x >= 0)."""
    t = math.floor(abs(x) * 10 + 0.5) / 10
    if t < 1.0:
        n = int(round(t * 10))
        return f"{n} tenth" + ("" if n == 1 else "s")
    return f"{t:.1f} seconds"


def gap_part(r: dict | None, side: str) -> str:
    """ "Gap ahead 2.4 seconds, gained 3 tenths." (the old gap call's words, and the change) for one side, or "" when it is not said (see the module notes)."""
    if not r or r.get("in_pit") or r.get("gap_s") is None or (r.get("laps_apart") or 0) >= 1:
        return ""
    gap = math.floor(r["gap_s"] * 10 + 0.5) / 10
    if gap <= GAP_MIN_S:
        return ""
    words = f"Gap {side} {gap:.1f} seconds"
    closing = r.get("closing_s_per_lap")
    if closing is not None:
        gained = closing if side == "ahead" else -closing
        if math.floor(abs(gained) * 10 + 0.5) == 0:
            words += ", no change"
        else:
            words += f", {'gained' if gained > 0 else 'lost'} {delta_words(gained)}"
    return words + "."


def own_delta_words(lap_s: float, prev_s: float | None, best_before_s: float | None) -> str:
    """The lap against the one before: ", 4 tenths quicker", ", 2 tenths slower", ", the same"; and
    ", best lap" before it when it beats every clean lap before it this session. "" with nothing to
    compare (the first clean lap, or the lap before was not clean)."""
    words = ""
    if best_before_s is not None and lap_s < best_before_s:
        words += ", best lap"
    if prev_s is not None:
        d = lap_s - prev_s
        if math.floor(abs(d) * 10 + 0.5) == 0:
            words += ", the same"
        else:
            words += f", {delta_words(d)} {'quicker' if d < 0 else 'slower'}"
    return words


def average_words(recent: list[float]) -> str:
    """ "Last five average 1:49.8." (from three laps: "Last three average"); "" with fewer."""
    if len(recent) < 3:
        return ""
    n = min(AVG_LAPS, len(recent))
    label = "five" if n == 5 else {3: "three", 4: "four"}.get(n, str(n))
    return f"Last {label} average {lap_time_words(sum(recent[-n:]) / n)}."


LAP_VARIANTS = ("delta", "gaps", "average")


def lap_words(entry: dict, recent: list[float], rivals: dict | None, race: bool, gaps: bool,
              prev_s: float | None = None, best_before_s: float | None = None,
              variant: str | None = None) -> str:
    """The call over the line (see the module notes). `variant`: "delta" (the lap against the one
    before: "Lap 1:49.3, 4 tenths quicker than last lap."), "gaps" ("Lap 1:49.3. Gap ahead 2.4
    seconds, gained 3 tenths. Gap behind ..."), "average" ("Lap 1:49.3. Last five average 1:49.8.");
    None: all of them in one call. ", best lap" goes with every one. A variant with nothing to add
    gives the lap time alone."""
    clean = entry.get("clean")
    best = ", best lap" if clean and best_before_s is not None and entry["lap_time_s"] < best_before_s else ""
    time_words = f"Lap {lap_time_words(entry['lap_time_s'])}"
    if variant == "delta":
        own = own_delta_words(entry["lap_time_s"], prev_s, None) if clean else ""
        if own:
            own += " as last lap" if own == ", the same" else " than last lap"
        return f"{time_words}{best}{own}."
    if variant is None:
        own = own_delta_words(entry["lap_time_s"], prev_s, best_before_s) if clean else ""
        parts = [f"{time_words}{own}."]
    else:
        parts = [f"{time_words}{best}."]
    if variant in (None, "average"):
        parts.append(average_words(recent))
    if variant in (None, "gaps") and race and gaps:
        parts += [gap_part((rivals or {}).get("ahead"), "ahead"), gap_part((rivals or {}).get("behind"), "behind")]
    return " ".join(p for p in parts if p)


def lap_detail(entry: dict, recent: list[float], rivals: dict | None, race: bool, gaps: bool,
               prev_s: float | None, variant: str) -> str:
    """The rest of the lap call, said after the lap time when there is a moment: "4 tenths quicker
    than last lap." ("The same as last lap."), the gaps, or "Last five average 1:49.8."; "" when the
    variant has nothing to add."""
    if variant == "delta":
        own = own_delta_words(entry["lap_time_s"], prev_s, None) if entry.get("clean") else ""
        if not own:
            return ""
        own = own[2:]
        return own[0].upper() + own[1:] + (" as last lap." if own == "the same" else " than last lap.")
    if variant == "average":
        return average_words(recent)
    if variant == "gaps" and race and gaps:
        return " ".join(p for p in (gap_part((rivals or {}).get("ahead"), "ahead"),
                                    gap_part((rivals or {}).get("behind"), "behind")) if p)
    return ""


def tread_figure(t: float) -> int:
    """A tread said aloud: whole percent, but never rounded up to a step it is under (69.8: 69)."""
    v = round(t)
    return v - 1 if v in WEAR_STEPS and t < v else v


def wear_words(tread: list, worst: int | list, lost: float | None = None, advice: str | None = None) -> str:
    """ "Rear left tread down to 69 percent. Front left 82, front right 85, rear right 78." or, after
    a lap that took much more from one tyre than the others (a lock-up, a slide), "Rear left tread
    78 percent, lost 10 that lap. ..."

    `worst` is the tyre named first, or the tyres that went below a step, most worn first (the one
    with `lost` first). Another follows as "Rear right down to 79."; the tyres not named close the
    call, and `advice` (a tyre below TYRE_CHANGE_PCT: what the plan does about it) ends it."""
    named = list(worst) if isinstance(worst, (list, tuple)) else [worst]
    first = WHEELS[named[0]].capitalize()
    parts = [f"{first} tread {tread_figure(tread[named[0]])} percent, lost {lost:.0f} that lap." if lost is not None
             else f"{first} tread down to {tread_figure(tread[named[0]])} percent."]
    parts += [f"{WHEELS[i].capitalize()} down to {tread_figure(tread[i])}." for i in named[1:]]
    others = ", ".join(f"{WHEELS[i]} {tread_figure(tread[i])}" for i in range(4) if i not in named)
    if others:
        parts.append(f"{others[0].upper()}{others[1:]}.")
    if advice:
        parts.append(advice)
    return " ".join(parts)


def change_words(state: dict | None, wheel: int | None = None, tread: list | None = None) -> str:
    """What the plan does about a tyre (`wheel`, at `tread`) below TYRE_CHANGE_PCT: "New tyres at the
    stop on lap 31.", "The stop on lap 31 keeps these tyres.", "No stop planned: they should last to
    the finish, at about 31 percent." ... Only what the plan knows: with no wear rate yet (the stop's
    new_tyres None) it says to plan them."""
    state = state or {}
    ns = state.get("next_stop") or {}
    tyres = state.get("tyres") or {}
    take = ns.get("take")
    if take and take.get("lap") is not None:
        lap = take["lap"]
        if take.get("new_tyres") is True:
            return f"New tyres at the stop on lap {lap}."
        if take.get("new_tyres") is None:
            return f"Plan new tyres for the stop on lap {lap}."
        if tyres.get("sets_left") == 0:
            return f"No new set left for the stop on lap {lap}."
        return f"The stop on lap {lap} keeps these tyres."
    if ns.get("phase") == "done":
        if ns.get("tyre_risk"):
            return "They will not last to the finish: plan a stop for tyres."
        if ns.get("tyre_risk") is None:
            return "No stop planned."
        # Where that tyre ends: its own wear a lap over the laps left.
        rates = tyres.get("wear_per_lap") or []
        laps = (state.get("player") or {}).get("laps_to_finish")
        end = None
        if wheel is not None and tread and wheel < len(rates) and rates[wheel] and laps is not None:
            end = tread[wheel] - rates[wheel] * laps
        return ("No stop planned: they should last to the finish" +
                (f", at about {max(0, round(end))} percent." if end is not None else "."))
    return "Change them at the next stop."


def _whole(x: float) -> int:
    """Rounded to a whole number, halves up (8.5: 9)."""
    return int(math.floor(x + 0.5))


def incident_noun(inc: dict | None) -> str:
    """ "the spin", "the contact", "the hit"; "the incident" when the kind is not known, or on
    iRacing a hit seen only from its incident points (no tread measured)."""
    kind = (inc or {}).get("kind")
    if (inc or {}).get("lost_pct") is None and kind not in ("spin", "contact"):
        return "the incident"
    return INCIDENT_NOUN.get(kind, "the incident")


def repair_words(damage: dict | None) -> str:
    """ "Repair adds 24 seconds." (the game's figure) or "Repair adds about 25 seconds." (the app's
    estimate from the damage); "" when the repair adds under a second (none, or set not to repair)."""
    secs = (damage or {}).get("repair_s") or 0.0
    if secs < 1.0:
        return ""
    n = _whole(secs)
    about = "about " if damage.get("repair_from") == "estimate" else ""
    return f"Repair adds {about}{n} second{'' if n == 1 else 's'}."


def incident_words(inc: dict, tread: list | None = None, damage: dict | None = None, plans: bool = False,
                   claude: str | None = None, advice: str | None = None) -> str:
    """The incident call (see the module notes). `tread`: each tyre's tread now (else the tread
    when the incident settled); `damage`: state["damage"]; `plans`: there are plans to re-estimate;
    `claude`: "checking" (the Claude link is asking about them), "checked" (it has answered) or
    None (no Claude link); `advice`: what the plan does about a tyre now below TYRE_CHANGE_PCT."""
    lost = inc.get("lost_pct")
    kind = inc.get("kind")
    if lost is None:
        # iRacing: the tread is measured only in the pit stall, so no loss is claimed.
        parts = [INCIDENT_HEAD["spin"] if kind == "spin" else INCIDENT_HEAD["contact"] if kind == "contact"
                 else "Incident.", "Tyre wear is measured at the stop."]
    else:
        parts = [INCIDENT_HEAD.get(kind, "Incident.")]
        now = tread if tread and len(tread) == 4 and all(t is not None for t in tread) else inc.get("after_pct")
        if now and (len(now) != 4 or any(t is None for t in now)):
            now = None
        hit = sorted((i for i in range(4) if lost[i] is not None and lost[i] >= INCIDENT_NAME_PCT),
                     key=lambda i: -lost[i])
        if hit:
            for j, i in enumerate(hit):
                figure = f", now {tread_figure(now[i])}" if now else ""
                parts.append(f"{WHEELS[i].capitalize()} lost {_whole(lost[i])}{' percent' if j == 0 else ''}{figure}.")
            if now:
                others = ", ".join(f"{WHEELS[i]} {tread_figure(now[i])}" for i in range(4) if i not in hit)
                if others:
                    parts.append(f"{others[0].upper()}{others[1:]}.")
        if advice:
            parts.append(advice)
    parts.append(repair_words(damage))
    if plans:
        parts.append({"checking": "Plans re-estimated, Claude is checking them.",
                      "checked": "Plans re-estimated, Claude has re-checked them."}.get(claude, "Plans re-estimated."))
    return " ".join(p for p in parts if p)


def _steps_under(tread: list) -> set:
    """(tyre, step) for each step (WEAR_STEPS: 80, 70, 60, 50, 45, 40 ...) each tyre is under."""
    return {(i, s) for i, t in enumerate(tread) for s in WEAR_STEPS if t < s}


def window_for(i: int, optimal: list | None, cat: str | None) -> tuple[float, float]:
    if optimal and optimal[i] is not None:
        return optimal[i] - WINDOW_C, optimal[i] + WINDOW_C
    return DEFAULT_WINDOW.get(cat or "dry", DEFAULT_WINDOW["dry"])


def tyre_state(temps: list | None, optimal: list | None, cat: str | None) -> list[str] | None:
    """Each tyre "cold", "ok" or "hot" against its window (None with no temperatures)."""
    if not temps:
        return None
    out = []
    for i, t in enumerate(temps):
        lo, hi = window_for(i, optimal, cat)
        out.append("cold" if t < lo else "hot" if t > hi else "ok")
    return out


def _pair(a, b, unit: str = "") -> str:
    return f"{a:.0f} and {b:.0f}{unit}"


def tyre_detail_words(tread: list | None, temps: list | None) -> str:
    """ "Tread: fronts 72 and 70, rears 80 and 78 percent. Temperatures: fronts 88 and 91, rears 85
    and 86." (either part alone when the game gives only that; "" with neither)."""
    parts = []
    if tread:
        t = [tread_figure(x) for x in tread]
        parts.append(f"Tread: fronts {_pair(t[0], t[1])}, rears {_pair(t[2], t[3], ' percent')}.")
    if temps:
        parts.append(f"Temperatures: fronts {_pair(temps[0], temps[1])}, rears {_pair(temps[2], temps[3])}.")
    return " ".join(parts)


def tyre_report_words(tread: list | None, temps: list | None, optimal: list | None, cat: str | None) -> str:
    """The tyre report (see the module notes); "" with nothing to report."""
    parts = [tyre_detail_words(tread, temps)]
    if temps:
        states = tyre_state(temps, optimal, cat)
        odd = [f"{WHEELS[i].capitalize()} {s}, {temps[i]:.0f}." for i, s in enumerate(states) if s != "ok"]
        parts.append(" ".join(odd) if odd else "All in the window.")
    return ("Tyre report. " + " ".join(parts)) if parts[0] else ""


def cold_words(temps: list, states: list) -> str:
    coldest = min((i for i, s in enumerate(states) if s == "cold"), key=lambda i: temps[i])
    return f"Tyres are cold. {WHEELS[coldest].capitalize()} {temps[coldest]:.0f} degrees. Take care."


def _signed(x: float) -> str:
    n = int(math.floor(abs(x) + 0.5))
    return "unchanged" if n == 0 else f"{'up' if x > 0 else 'down'} {n}"


def temp_change_words(track: float, track_was: float, air: float | None, air_was: float | None) -> str:
    """ "Track temperature down 6 degrees, now 24. Air 18, down 3." """
    d = track - track_was
    words = f"Track temperature {'up' if d > 0 else 'down'} {abs(d):.0f} degrees, now {track:.0f}."
    if air is not None and air_was is not None:
        words += f" Air {air:.0f}, {_signed(air - air_was)}."
    return words


def temp_report_words(track: float | None, air: float | None, track0: float | None, air0: float | None) -> str:
    if track is None and air is None:
        return "No temperatures from the game."
    now = " ".join(p for p in (f"Track {track:.0f} degrees." if track is not None else "",
                               f"Air {air:.0f}." if air is not None else "") if p)
    since = [f"track {_signed(track - track0)}" if track is not None and track0 is not None else "",
             f"air {_signed(air - air0)}" if air is not None and air0 is not None else ""]
    since = [s for s in since if s]
    return now + (f" Since the start: {', '.join(since)}." if since else "")


def place_words(place: int, multi: bool) -> str:
    return f"P{place}" + (" in class" if multi else "")


def out_words(number: str, reason: str | None, place: int | None, multi: bool) -> str:
    head = f"Car #{number} disqualified" if reason == "dq" else f"Car #{number} is out"
    return head + (f", from {place_words(place, multi)}." if place else ".")


def _median(xs):
    return statistics.median(xs) if xs else None


def pace_words(mine: list[dict], theirs: list[dict], ahead_number: str | None) -> str:
    """The stint pace call; "" with nothing worth saying. `mine` / `theirs`: recent clean laps as
    {"lap_time_s", "sectors_s"}."""
    parts = []
    if theirs and ahead_number is not None:
        n = min(len(mine), len(theirs), PACE_LAPS)
        if n >= 3:
            diff = _median([x["lap_time_s"] for x in mine[-n:]]) - _median([x["lap_time_s"] for x in theirs[-n:]])
            if abs(diff) >= PACE_SAY_S:
                where = ""
                ms = [x["sectors_s"] for x in mine[-n:] if x.get("sectors_s")]
                ts = [x["sectors_s"] for x in theirs[-n:] if x.get("sectors_s")]
                if len(ms) >= 3 and len(ts) >= 3 and diff > 0:
                    per = [_median([s[k] for s in ms]) - _median([s[k] for s in ts]) for k in range(3)]
                    k = max(range(3), key=lambda j: per[j])
                    if per[k] >= 0.05:
                        where = f", most in sector {k + 1}, {delta_words(per[k])}"
                if diff > 0:
                    parts.append(f"Car #{ahead_number} ahead is {delta_words(diff)} a lap quicker this stint{where}.")
                else:
                    parts.append(f"You are {delta_words(diff)} a lap quicker than car #{ahead_number} ahead this stint.")
    secs = [x["sectors_s"] for x in mine[-PACE_LAPS:] if x.get("sectors_s")]
    if len(secs) >= PACE_MIN_LAPS:
        worst = None
        for k in range(3):
            vals = [s[k] for s in secs]
            sd, mean = statistics.pstdev(vals), statistics.fmean(vals)
            if sd >= max(SPREAD_SAY_S, SPREAD_SAY_FRAC * mean) and (worst is None or sd > worst[1]):
                worst = (k, sd, min(vals), mean)
        if worst:
            k, sd, best, mean = worst
            parts.append(f"Sector {k + 1} is inconsistent, {delta_words(sd * 2)} between laps. "
                         f"Best {best:.1f}, average {mean:.1f}.")
    return " ".join(parts)


# -- the radio ------------------------------------------------------------------------------------

def speech_s(words: str) -> float:
    """About how long the voice takes to say `words`."""
    return len(words.split()) / WORDS_PER_S


class Straights:
    """Where the long straights are, learnt from the player's own laps: the lap in STRAIGHT_BINS
    pieces, each with where the car was (x, y) and its speed. A piece is straight when the car
    turns less than STRAIGHT_DEG over STRAIGHT_SPAN_M around it, at more than STRAIGHT_V_FRAC of
    its top speed; a run of them at least STRAIGHT_MIN_M long is a long straight. Without positions
    (iRacing before its map is recorded) the fast pieces are taken (90% of the top speed and up).
    Learnt again each time the line is crossed, once nine pieces in ten have been seen."""

    def __init__(self, bins: int = STRAIGHT_BINS):
        self.n = bins
        self.xy: list = [None] * bins
        self.v: list = [None] * bins
        self.runs: list[tuple[int, int]] = []   # (first piece, how many)
        self.longest_s = 0.0                    # the longest one, in seconds at the speeds learnt
        self.known = False                      # learnt at least once
        self.length: float | None = None
        self._last_bin: int | None = None

    def note(self, frac: float, x: float, y: float, speed_kph: float, length: float | None) -> None:
        if not (length and length > 0 and math.isfinite(frac)):
            return
        self.length = length
        b = int((frac % 1.0) * self.n) % self.n
        if math.isfinite(x) and math.isfinite(y) and (x or y):
            self.xy[b] = (x, y)
        if math.isfinite(speed_kph) and speed_kph > 5:
            v = self.v[b]
            self.v[b] = speed_kph if v is None else 0.7 * v + 0.3 * speed_kph
        if self._last_bin is not None and b < self._last_bin - self.n // 2:
            self.learn()                                 # over the line
        self._last_bin = b

    def _heading(self, a: int, b: int) -> float | None:
        p, q = self.xy[a % self.n], self.xy[b % self.n]
        if p is None or q is None or math.hypot(q[0] - p[0], q[1] - p[1]) < 1.0:
            return None
        return math.degrees(math.atan2(q[1] - p[1], q[0] - p[0]))

    def learn(self) -> None:
        n = self.n
        if not self.length or sum(v is not None for v in self.v) < 0.9 * n:
            return
        bin_m = self.length / n
        top = max(v for v in self.v if v is not None)
        have_xy = sum(p is not None for p in self.xy) >= 0.9 * n
        k = max(1, int(round(STRAIGHT_SPAN_M / 2 / bin_m)))
        straight = []
        for i in range(n):
            v = self.v[i]
            if v is None:
                straight.append(False)
            elif have_xy:
                h1, h2 = self._heading(i - k, i), self._heading(i, i + k)
                turn = None if h1 is None or h2 is None else abs((h2 - h1 + 180.0) % 360.0 - 180.0)
                straight.append(turn is not None and turn < STRAIGHT_DEG and v >= STRAIGHT_V_FRAC * top)
            else:
                straight.append(v >= 0.9 * top)
        need = math.ceil(STRAIGHT_MIN_M / bin_m)
        if all(straight):
            self.runs = [(0, n)]
        else:
            start = next(i for i in range(n) if not straight[i])     # runs counted from a bend
            runs, i = [], 0
            while i < n:
                j = (start + i) % n
                if straight[j]:
                    m = 0
                    while m < n - i and straight[(j + m) % n]:
                        m += 1
                    if m >= need:
                        runs.append((j, m))
                    i += m
                else:
                    i += 1
            self.runs = runs
        # How long the longest takes at the speeds learnt: no call needs more room than it can give.
        self.longest_s = max((sum(bin_m / max(self.v[(f + j) % n] / 3.6, 1.0) for j in range(c))
                              for f, c in self.runs), default=0.0)
        self.known = True

    def useful(self) -> bool:
        """Whether to wait for a straight: they are known and there is at least one."""
        return self.known and bool(self.runs)

    def room_s(self, frac: float, speed_kph: float) -> float | None:
        """Seconds of long straight left ahead of the car at `frac` (None: not on one)."""
        if not self.runs or not self.length or not math.isfinite(frac):
            return None
        b = int((frac % 1.0) * self.n) % self.n
        for first, count in self.runs:
            into = (b - first) % self.n
            if into < count:
                left_m = (count - into) * self.length / self.n
                return left_m / max(speed_kph / 3.6, 15.0) if math.isfinite(speed_kph) else None
        return None


class _Near:
    """A car near the player on the road."""

    def __init__(self):
        self.alongside = False
        self.side_before = 0        # +1 ahead, -1 behind: where it was when it came alongside
        self.follow_s = 0.0         # how long the player has followed it (same class, close behind)
        self.follow_last = None     # session time last followed
        self.place_before = None    # the player's place when it came alongside from ahead
        self.last_d = None          # metres ahead (+) or behind (-) at the last update


class Radio:
    def __init__(self, lap_calls: bool = True, gap_calls: bool = True, tyre_calls: bool = True,
                 temp_calls: bool = True, out_calls: bool = True, pace_calls: bool = True,
                 close_calls: bool = True):
        self.lap_calls, self.gap_calls, self.tyre_calls = lap_calls, gap_calls, tyre_calls
        self.temp_calls, self.out_calls, self.pace_calls, self.close_calls = temp_calls, out_calls, pace_calls, close_calls
        self.calls: list[RadioCall] = []
        self._held: list[tuple] = []          # (words, made at, keep for, tag): info waiting for the road to clear
        self._near: dict[int, _Near] = {}
        self._busy_until = -1.0
        self._last_t: float | None = None
        self._last_clear = -1e9
        self._overtake: dict | None = None    # a pass waiting for the place to come: {"by", "place", "number"}
        self._log_len = 0
        self._was_in_pit: bool | None = None
        self._stint_start_lap = 0             # the first lap of the stint (the out-lap)
        self._cold_watch = False
        self._said_window = False
        self._temps0: tuple | None = None     # (track, air) when first seen
        self._temps_said: tuple | None = None   # (track, air) as last said (or first seen)
        self._said_cold = False
        self._temps_pending: tuple | None = None
        self._race_t0: float | None = None    # race time first seen (retirements: a car leaving counts after a minute)
        self._pace: dict | None = None
        self._last_lap: dict | None = None
        self._seen: dict[int, dict] = {}      # car id -> {"number", "cls", "last", "place"} (race retirements)
        self._out: list[dict] = []
        self._car_laps: dict[int, list] = {}  # car id -> its recent laps: {"lap", "lap_time_s", "sectors_s"}
        self._car_last: dict[int, tuple] = {}
        self._pace_said_lap = None
        self._straights = Straights()
        self._quiet_until = -1e9               # no info call before this (one at a time, spaced)
        self._lap_variant = 0                  # which lap call is next (LAP_VARIANTS, in turn)
        self._overtake_said = -1e9             # when "Nice move" was last said...
        self._place_said: tuple | None = None  # ... and (place, when) it said
        self._early = False                    # a race's opening laps: no pass calls
        self._race = False
        self._pack = 0                         # cars within PACK_S on the road
        self._nearest_s = None                 # seconds to the nearest car on the road (None: none)
        self._wear_said: set = set()           # the (tyre, step) said on these tyres...
        self._wear_pending: set = set()        # ... and the ones in the wear call waiting to be said
        self._report_steps: set = set()        # ... or in the tyre report waiting (it says them)
        self._tread_before: tuple | None = None   # (lap, through the pits, tread) at the last line
        self._report_due = False               # the tyre report is due (said: no longer)
        self._drops: list = []                 # each tyre's tread lost a lap, laps back to back
        self._hit_laps: set = set()            # laps a hit was open on: no "lost N that lap" for them
        self._incident_done = 0                # the last incident (n) said, or dropped unsaid
        self._incident_pending: int | None = None   # the incident whose call waits to be said...
        self._incident_steps: set = set()      # ... and the wear steps it says
        self.last_report: dict = {}
        self.state: dict = {"busy": False}

    # -- the reports the keys ask for -------------------------------------------------------------
    def report(self, what: str) -> str:
        r = self.last_report
        if what == "tyres":
            words = tyre_report_words(r.get("tread"), r.get("temps"), r.get("optimal"), r.get("cat"))
            return words or "No tyre data yet."
        if what == "temps":
            t0 = self._temps0 or (None, None)
            return temp_report_words(r.get("track"), r.get("air"), t0[0], t0[1])
        return ""

    # -- every update -----------------------------------------------------------------------------
    def update(self, snap, state: dict, lap_log: list[dict]) -> dict:
        self.calls = []
        now = snap.elapsed_s
        if self._last_t is not None and now < self._last_t - CLOCK_BACK_S:
            # The clock went back as far as the sources call a restart. The laps already in the log
            # stay unsaid (a new session gets a new Radio anyway, with a new log).
            log_len = len(lap_log)
            self.__init__(self.lap_calls, self.gap_calls, self.tyre_calls, self.temp_calls, self.out_calls,
                          self.pace_calls, self.close_calls)
            self._log_len = log_len
        if self._last_t is None:
            self._log_len = len(lap_log)       # laps done before the radio started: not news
        dt = 0.0 if self._last_t is None else max(0.0, min(1.0, now - self._last_t))
        self._last_t = now
        me = next((c for c in snap.cars if c.id == snap.player_id), None)
        player = state.get("player") or {}
        if me is None or not state.get("session"):
            return self.state
        extra = snap.extra or {}
        race = bool(state["session"].get("race"))
        over = bool(snap.finished or player.get("finished"))
        fcy = bool(extra.get("full_course_yellow")) or (snap.flag == "yellow" and all(snap.yellow_sectors or [False]))
        quiet = over or bool(extra.get("no_racing")) or fcy
        multi = len({c.cls for c in snap.cars}) > 1
        place = player.get("class_place") if multi else player.get("place")

        # Tyres, temperatures: what the reports read.
        temps = extra.get("tyre_temps_c")
        optimal = extra.get("tyre_optimal_c")
        cat = compound_category(snap.tyre_compound) if snap.tyre_compound else "dry"
        tread = (state.get("tyres") or {}).get("tread_pct") or snap.tyre_tread_pct
        w = snap.weather
        track = getattr(w, "track_temp_c", None) if w is not None else None
        air = getattr(w, "air_temp_c", None) if w is not None else None
        self.last_report = {"tread": tread, "temps": temps, "optimal": optimal, "cat": cat, "track": track, "air": air}

        if not me.in_pit:
            self._straights.note(me.lap_frac, me.x, me.y, me.speed_kph, snap.track_length_m)
        self._early = race and me.laps + 1 < OVERTAKE_FROM_LAP
        self._race = race
        close = self._close(snap, me, now, dt, place, multi, quiet)

        # Out of the pits (or the garage), or first seen on track: a new stint.
        in_pit = bool(me.in_pit)
        if (self._was_in_pit or self._was_in_pit is None) and not in_pit:
            self._stint_start_lap = me.laps + 1
            self._cold_watch, self._said_window = True, False
            if self._was_in_pit:                 # out of the pits: the calls about the old stint go
                self._held = [h for h in self._held if h[3] not in ("wear", "tyre_report", "tyres", "incident")]
                self._report_steps = set()
                self._report_due = False         # (the window call says the tyres; the next report in 12)
        self._was_in_pit = in_pit
        states = tyre_state(temps, optimal, cat)
        if self.tyre_calls and self._cold_watch and states and not in_pit and not over:
            if "cold" in states and not self._said_window and not self._said_cold:
                self._said_cold = True
                self.calls.append(RadioCall(cold_words(temps, states), TRAFFIC, 10.0, "tyres"))
            elif all(st == "ok" for st in states):
                if self._said_cold:
                    self._hold(f"Tyres are in the window. {tyre_detail_words(tread, temps)}".strip(), now,
                               TYRE_KEEP_S, "tyres")
                self._cold_watch, self._said_window, self._said_cold = False, True, False
            elif "cold" not in states and not self._said_cold:
                self._cold_watch = False       # none cold, one hot, nothing said: the report covers it
        if in_pit:
            self._said_cold = False

        # An incident (hits.py) still open: its laps are not judged for a slide at the line.
        inc = state.get("incident") if isinstance(state.get("incident"), dict) else None
        if inc is not None:
            if inc.get("open"):
                self._hit_laps.add(me.laps + 1)
            if inc.get("lap") is not None:
                self._hit_laps.add(inc["lap"])
        self._hit_laps = {k for k in self._hit_laps if k >= me.laps - 2}

        # Over the line.
        if len(lap_log) < self._log_len:
            self._log_len = 0
        new = lap_log[self._log_len:]
        self._log_len = len(lap_log)
        for entry in new:
            self._crossed(entry, lap_log, state, race, now, temps, tread, optimal, cat, quiet)

        # The incident, once it has settled.
        self._incident(inc, state, tread, now, over)

        # Temperatures.
        if track is not None:
            if self._temps0 is None:
                self._temps0 = self._temps_said = (track, air)
            elif self.temp_calls and abs(track - self._temps_said[0]) > TEMP_STEP_C and not over:
                # Held (and kept up to date each update) until it can be said; the baseline moves
                # only then, so a change that waited out a long stop is still said.
                self._hold(temp_change_words(track, self._temps_said[0], air, self._temps_said[1]), now, 120.0, "temps")
                self._temps_pending = (track, air)
            else:
                self._held = [h for h in self._held if h[3] != "temps"]     # back within 5 C: nothing to say
                self._temps_pending = None

        # Retirements.
        if race:
            self._retirements(snap, me, now, multi, over)

        # The info calls: one at a time and spaced out, on a long straight (once they are known),
        # never with a car close, and not in a pack (a tyre call kept waiting long goes anyway).
        close_now = self.close_calls and close["busy"]
        pack = self.close_calls and self._pack >= PACK_CARS
        straights = self._straights.useful()
        room = self._straights.room_s(me.lap_frac, me.speed_kph) if straights and not in_pit else None

        clear_road = self._nearest_s is None or self._nearest_s >= CLEAR_ROAD_S

        def on_straight(need_s: float, tag: str | None = None) -> bool:
            if tag == "lap" and clear_road:    # the rest of the lap call: a straight, or a clear road
                return True
            # The room a call needs: its own length, at most STRAIGHT_ROOM_S, and never more than
            # most of the longest straight (a track whose straights all take under 6 s).
            need = min(need_s, STRAIGHT_ROOM_S, STRAIGHT_FIT * self._straights.longest_s)
            return not straights or (room is not None and room >= need)

        self._held = [h for h in self._held if now - h[1] <= h[2]]
        if not in_pit and not quiet and not close_now and now >= self._quiet_until:
            for h in sorted(self._held, key=lambda h: HELD_ORDER.get(h[3], len(HELD_ORDER))):
                words, made, keep, tag = h
                if (pack and not (keep >= TYRE_KEEP_S and now - made >= PACK_PATIENCE_S)) \
                        or not on_straight(speech_s(words), tag):
                    continue
                if tag in ("wear", "tyre_report") and inc is not None and inc.get("open"):
                    continue                     # the incident's own call says it, once it settles
                if tag in ("wear", "tyre_report", "lap") and self._incident_pending is not None:
                    continue                     # the incident's call waits (no room for it yet): it goes first
                self._held.remove(h)
                self.calls.append(RadioCall(words, INFO, INFO_STALE_S, tag))
                self.spoke(words, now)
                if tag == "wear":
                    self._wear_said |= self._wear_pending
                    self._wear_pending = set()
                elif tag == "tyre_report":
                    self._report_due = False
                    self._wear_said |= self._report_steps
                    self._report_steps = set()
                if tag == "temps" and self._temps_pending:
                    self._temps_said, self._temps_pending = self._temps_pending, None
                if tag == "incident":
                    self._incident_said()
                break
        busy = close_now or pack or now < self._quiet_until or not on_straight(STRAIGHT_ROOM_S)

        self.state = {
            "busy": busy, "close": close["cars"],
            "traffic": self.close_calls and self._nearest_s is not None and self._nearest_s < TRAFFIC_S, "held": len(self._held), "pack": pack,
            "straight": room is not None, "straights": len(self._straights.runs) if self._straights.known else None,
            "tyres": None if not temps else {"temps_c": temps, "states": states,
                                             "window_c": [list(window_for(i, optimal, cat)) for i in range(4)],
                                             "optimal_from": "game" if optimal else "usual"},
            "temps": None if track is None else {
                "track_c": round(track, 1), "air_c": None if air is None else round(air, 1),
                "track_start_c": round(self._temps0[0], 1),
                "air_start_c": None if self._temps0[1] is None else round(self._temps0[1], 1)},
            "out": list(self._out),
            "pace": self._pace,
            "last_lap": self._last_lap,
            "incident_pending": self._incident_pending,   # PitCalls' re-check call waits for it
            "incident_said": self._incident_done or None,
        }
        return self.state

    def spoke(self, words: str, now: float | None = None) -> None:
        """An info call was said (the radio's own, or a pit call's at the info level: the server
        says so): the next waits until it is over and SPACING_S more."""
        at = self._last_t if now is None else now
        if at is not None:
            self._quiet_until = max(self._quiet_until, at + speech_s(words) + SPACING_S)

    def _hold(self, words: str, now: float, keep: float, tag: str | None = None, again: bool = False) -> None:
        """Hold `words` until they can be said; a call with the same tag is replaced. `again`: the
        same news made again with fresh figures (an unsaid wear step, a due report): it keeps the
        age of the one it replaces, so its patience in a pack still runs out."""
        if words:
            made = now
            if again and tag is not None:
                old = next((h for h in self._held if h[3] == tag), None)
                if old is not None and now - old[1] <= old[2]:
                    made = old[1]
            self._held = [h for h in self._held if tag is None or h[3] != tag] + [(words, made, keep, tag)]

    # -- the parts --------------------------------------------------------------------------------
    def _incident(self, inc: dict | None, state: dict, tread, now: float, over: bool) -> None:
        """The incident call (see the module notes): held once the incident has settled, made again
        each update with fresh figures (and Claude's part as it goes), until it is said; dropped
        (and not made again) when the pit exit or new tyres take it, or it waits too long."""
        if self._incident_pending is not None and not any(h[3] == "incident" for h in self._held):
            self._incident_done = max(self._incident_done, self._incident_pending)    # dropped unsaid
            self._incident_pending, self._incident_steps = None, set()
        if inc is None or inc.get("open") or not isinstance(inc.get("n"), int) or inc["n"] <= self._incident_done:
            return
        n = inc["n"]
        if not self.tyre_calls or over or (inc.get("ago_s") or 0.0) > TYRE_KEEP_S:
            self._incident_done = max(self._incident_done, n)       # off, too late, or old news
            self._incident_pending = None
            self._held = [h for h in self._held if h[3] != "incident"]
            return
        live = inc.get("lost_pct") is not None
        figures = tread if live and tread and len(tread) == 4 and all(t is not None for t in tread) \
            else (inc.get("after_pct") if live else None)
        steps, advice = set(), None
        if figures and len(figures) == 4 and all(t is not None for t in figures):
            steps = _steps_under(figures)
            change = [j for j, st in steps - self._wear_said if st == TYRE_CHANGE_PCT]
            if change:
                low = min(change, key=lambda j: figures[j])
                advice = change_words(state, low, figures)
        # Claude's part, from the call (strategist.current): "checking" only while this incident's
        # re-check waits or runs; "checked" once Claude has answered it; else nothing about Claude.
        call = state.get("call") or {}
        checked = call.get("checked_incident")
        if call.get("rechecking") == n:
            claude = "checking"
        elif ((call.get("incident") == n and call.get("source") == "claude")
              or (isinstance(checked, int) and checked >= n)):
            claude = "checked"
        else:
            claude = None
        words = incident_words(inc, figures, state.get("damage"), bool(state.get("plans")), claude, advice)
        self._hold(words, now, TYRE_KEEP_S, "incident", again=self._incident_pending == n)
        self._incident_pending, self._incident_steps = n, steps

    def _incident_said(self) -> None:
        """The incident call was said: the wear steps it covers count as said, and a wear call
        waiting with nothing more to say goes."""
        self._incident_done = max(self._incident_done, self._incident_pending or 0)
        self._wear_said |= self._incident_steps
        if self._wear_pending:
            self._wear_pending -= self._incident_steps
            if not self._wear_pending:
                self._held = [h for h in self._held if h[3] != "wear"]
        self._incident_pending, self._incident_steps = None, set()

    def _close(self, snap, me, now: float, dt: float, place, multi: bool, quiet: bool) -> dict:
        """Cars close on the road; "Clear." after a pass; the overtake call."""
        length = snap.track_length_m if snap.track_length_m and snap.track_length_m > 0 else None
        v = max(me.speed_kph / 3.6, 15.0) if math.isfinite(me.speed_kph) else 15.0
        cars, seen, passes, pack, nearest = [], set(), [], 0, None
        if length and not me.in_pit and math.isfinite(me.lap_frac):
            for c in snap.cars:
                if c.id == me.id or c.in_pit or c.out or not math.isfinite(c.lap_frac):
                    continue
                d = ((c.lap_frac - me.lap_frac + 0.5) % 1.0 - 0.5) * length     # + ahead, - behind (metres)
                if abs(d) / v < PACK_S:
                    pack += 1
                nearest = abs(d) / v if nearest is None else min(nearest, abs(d) / v)
                if abs(d) / v > max(CLOSE_S, FOLLOW_S) + 1.0 and c.id not in self._near:
                    continue
                rec = self._near.setdefault(c.id, _Near())
                seen.add(c.id)
                side = 1 if d > 0 else -1
                if abs(d) / v < CLOSE_S:
                    cars.append({"number": c.number, "cls": c.cls, "gap_m": round(d, 1)})
                # Following a car of the class for the place.
                if c.cls == me.cls and 0 < d and d / v < FOLLOW_S:
                    rec.follow_s += dt
                    rec.follow_last = now
                elif rec.follow_last is not None and now - rec.follow_last > FOLLOW_FORGET_S:
                    rec.follow_s, rec.follow_last = 0.0, None
                if abs(d) < ALONGSIDE_M:
                    if not rec.alongside:
                        rec.alongside, rec.side_before = True, (rec.side_before or side)
                        # The place as the move began: a place said later must be better than this
                        # (not one recorded while following, which may be from before a place was
                        # lost and taken back).
                        rec.place_before = place if rec.side_before > 0 else None
                elif abs(d) > CLEAR_M and rec.alongside:
                    rec.alongside = False
                    # A pass, one way or the other; not a car put somewhere else on the track (a jump).
                    if side != rec.side_before and rec.last_d is not None and abs(rec.last_d) <= CLEAR_M + 15.0 \
                            and abs(d) <= CLEAR_M + 15.0:
                        passes.append((c, rec, side))
                    rec.side_before = side
                elif not rec.alongside:
                    rec.side_before = side
                rec.last_d = d
                if abs(d) / v > max(CLOSE_S, FOLLOW_S) + 1.0 and not rec.alongside and rec.follow_last is None:
                    seen.discard(c.id)
        self._pack, self._nearest_s = pack, nearest
        for gone in set(self._near) - seen:
            del self._near[gone]
        for c, rec, side in passes:                      # with every car's distance known
            self._passed(c, me, rec, side, v, now, quiet)
        if cars:
            self._busy_until = now + BUSY_HOLD_S
        # The overtake: the place must come within PLACE_WAIT_S of the pass. "Nice move" at most every
        # OVERTAKE_GAP_S, and never the same place twice within PLACE_REPEAT_S; otherwise "Clear.".
        ov = self._overtake
        if ov is not None:
            if place is not None and ov["place"] is not None and place < ov["place"]:
                ps = self._place_said
                again = ps is not None and ps[0] == place and now - ps[1] < PLACE_REPEAT_S
                if not quiet and not again and now - self._overtake_said >= OVERTAKE_GAP_S:
                    self.calls.append(RadioCall(f"Clear. Nice move, that's {place_words(place, multi)}.",
                                                TRAFFIC, 3.0, "clear"))
                    self._last_clear = self._overtake_said = now
                    self._place_said = (place, now)
                else:
                    self._clear(now, quiet)
                self._overtake = None
            elif now - ov["at"] > PLACE_WAIT_S:
                self._clear(now, quiet)
                self._overtake = None
        return {"busy": now < self._busy_until, "cars": sorted(cars, key=lambda x: abs(x["gap_m"]))}

    def _clear(self, now: float, quiet: bool) -> None:
        if self.close_calls and not quiet and now - self._last_clear > CLEAR_QUIET_S:
            self.calls.append(RadioCall("Clear.", TRAFFIC, 1.5, "clear"))
            self._last_clear = now

    def _passed(self, c, me, rec: _Near, side: int, v: float, now: float, quiet: bool) -> None:
        """A pass is done. "Clear." after one with a car of the class (either way) or a faster class
        getting by (the player was passed); the player's own passes of slower classes say nothing (a
        Hypercar going through the GT3s would hear it every few seconds). Nothing in a race's opening
        laps (OVERTAKE_FROM_LAP), nor with another car still near (within PACK_S): not clear, and
        in a pack the driver is left to drive."""
        if c.cls != me.cls and side < 0:
            return
        fight = side < 0 and c.cls == me.cls and rec.follow_s >= FOLLOW_MIN_S and self._race
        if side < 0 and c.cls == me.cls:
            rec.follow_s, rec.follow_last = 0.0, None    # the following is over
        crowd = any(r.alongside or (r.last_d is not None and abs(r.last_d) / v < PACK_S)
                    for k, r in self._near.items() if k != c.id)
        if self._early or crowd or quiet or not self.close_calls:
            return
        if fight:
            # The player passed a car of the class it had followed: wait for the place (lapping a
            # car of the class changes no place, and then it is only "Clear.").
            self._overtake = {"at": now, "place": rec.place_before}
            return
        self._clear(now, quiet)

    def _crossed(self, entry: dict, lap_log: list, state: dict, race: bool, now: float, temps, tread, optimal,
                 cat, quiet: bool) -> None:
        if entry.get("lap_time_s") is None:
            return
        stint = [e for e in lap_log if e.get("lap", 0) >= self._stint_start_lap]
        clean = [e for e in lap_log[-12:] if e.get("clean") and not e.get("pitted") and e.get("lap_time_s")]
        recent = [e["lap_time_s"] for e in clean][-AVG_LAPS:]
        if self.lap_calls and not entry.get("pitted") and not quiet and not self._stop_near(state):
            # Against your own lap before (when both were clean, back to back) and your best clean lap.
            i = next((k for k, e in enumerate(lap_log) if e is entry), len(lap_log))
            before = lap_log[i - 1] if i > 0 else None
            prev_s = (before["lap_time_s"] if before and before.get("clean") and not before.get("pitted")
                      and before.get("lap_time_s") and before.get("lap") == entry.get("lap", 0) - 1 else None)
            earlier = [e["lap_time_s"] for e in lap_log[:i] if e.get("clean") and not e.get("pitted") and e.get("lap_time_s")]
            best_before = min(earlier) if len(earlier) >= 2 else None
            # The lap time at once, at the line ("Lap 1:49.3, best lap."): never held back.
            bare = lap_words(entry, [], None, False, False, None, best_before, variant="average")
            self.calls.append(RadioCall(bare, INFO, LAP_TIME_STALE_S, "lap_time"))
            self.spoke(bare, now)
            # Then one of three details, in turn, when there is a moment; one with nothing to add (no
            # gaps yet, say) gives way to the next.
            detail = ""
            for k in range(len(LAP_VARIANTS)):
                variant = LAP_VARIANTS[(self._lap_variant + k) % len(LAP_VARIANTS)]
                if variant == "gaps" and not self.gap_calls:
                    continue
                detail = lap_detail(entry, recent, state.get("rivals"), race, self.gap_calls, prev_s, variant)
                if detail:
                    self._lap_variant = (self._lap_variant + k + 1) % len(LAP_VARIANTS)
                    break
            else:
                self._lap_variant = (self._lap_variant + 1) % len(LAP_VARIANTS)
            self._last_lap = {"lap": entry["lap"], "words": f"{bare} {detail}".strip()}
            self._hold(detail, now, LAP_HOLD_S, "lap")
        laps_done = entry.get("lap", 0)
        stint_laps = laps_done - self._stint_start_lap + 1
        if laps_done and laps_done % REPORT_EVERY == 0:
            self._report_due = True          # until it is said: a report lap that is an in-lap, or
                                             # under a yellow, or a report dropped unsaid, moves on
        pitted = bool(entry.get("pitted"))
        say = self.tyre_calls and not quiet and not pitted
        if say and self._cold_watch and self._said_cold and stint_laps >= COLD_REPORT_LAPS:
            # Still not all in the window after two laps: the report anyway (it says which are
            # cold), so the wear and the temperatures are heard after the cold call.
            self._cold_watch, self._said_cold, self._report_due = False, False, True
        if say and self._report_due:
            # The lap's tread (as the wear steps read it), so a step that goes with the report is
            # the figure it says.
            words = tyre_report_words(entry.get("tread_pct") or tread, temps, optimal, cat)
            if words:
                self._hold(words, now, TYRE_KEEP_S, "tyre_report", again=True)     # fresh figures
        self._wear(entry.get("tread_pct"), now, entry.get("lap"), pitted, say, state,
                   hit=entry.get("lap") in self._hit_laps or bool(entry.get("incident")))
        # Stint pace: every PACE_EVERY laps of the stint, from PACE_MIN_LAPS clean ones.
        mine = [e for e in stint if e.get("clean") and not e.get("pitted") and e.get("lap_time_s")]
        if self.pace_calls and race and len(mine) >= PACE_MIN_LAPS and stint_laps % PACE_EVERY == 0 and not quiet:
            ahead = self._car_ahead(state)
            theirs = self._car_laps.get(ahead["id"], []) if ahead else []
            words = pace_words(mine, theirs, ahead["number"] if ahead else None)
            self._pace = {"lap": laps_done, "words": words or None}
            if words:
                self._hold(words, now, 120.0, "pace")

    def _wear(self, tread: list | None, now: float, lap: int | None = None, pitted: bool = False,
              say: bool = True, state: dict | None = None, hit: bool = False) -> None:
        """At the line (every lap, `say` False when nothing may be said about it): each tyre's tread
        each time it goes below 80, 70, 60 ... percent (two that go below at the same line, one
        call), and a lap that took much more from one tyre than from the others (said with where
        it is now). A step counts as said only once its
        call has been said (Radio.update): one dropped unsaid is made again at the next line. The
        loss is judged only between two laps back to back, neither through the pits, and not on a
        lap with an incident (`hit`: its own call says what it took, and the lump stays out of the
        tyre's usual loss)."""
        if not tread or len(tread) != 4 or any(t is None for t in tread):
            return
        before, self._tread_before = self._tread_before, (lap, pitted, list(tread))
        prev = before[2] if before else None
        if prev and any(t > b + 5.0 for t, b in zip(tread, prev)):
            self._new_tyres(tread, [t > b + 5.0 for t, b in zip(tread, prev)])
            prev = None
        if not say:
            return
        lost, k = None, None
        if prev and not before[1] and not pitted and not hit \
                and (lap is None or before[0] is None or before[0] == lap - 1):
            drops = [b - t for t, b in zip(tread, prev)]
            k = max(range(4), key=lambda i: drops[i])
            own = [d[k] for d in self._drops]
            # Much more than the other three took, and than this tyre usually loses (a car that
            # always wears one tyre faster is not losing it): from LOSS_LAPS laps back to back.
            if len(own) >= LOSS_LAPS and drops[k] >= LOSS_PCT and drops[k] >= LOSS_TIMES * statistics.median(drops) \
                    and drops[k] >= LOSS_TIMES * statistics.median(own):
                lost = drops[k]
            self._drops = (self._drops + [drops])[-LOSS_HISTORY:]
        steps = _steps_under(tread) - self._wear_said
        change = any(st == TYRE_CHANGE_PCT for _, st in steps)
        report = any(h[3] == "tyre_report" for h in self._held)
        if steps and lost is None and not change and report:
            # The tyre report at this line says every tread: the steps go with it (said when it is).
            self._report_steps, self._wear_pending = steps, set()
            self._held = [h for h in self._held if h[3] != "wear"]
        elif steps or lost is not None:
            self._wear_pending, self._report_steps = steps, set()
            named = sorted({j for j, _ in steps}, key=lambda i: tread[i])
            if lost is not None:          # the slide first
                named = [k] + [i for i in named if i != k]
            low = min((j for j, st in steps if st == TYRE_CHANGE_PCT), key=lambda j: tread[j], default=None)
            self._hold(wear_words(tread, named, lost, change_words(state, low, tread) if change else None),
                       now, TYRE_KEEP_S, "wear", again=True)

    def _new_tyres(self, tread: list, changed: list) -> None:
        """New tyres (all, or some): the steps of each tyre changed start again from where it now is
        (a tyre not changed keeps what was said of it), and a wear call, report or incident call
        waiting about the old set is not news any more. (The new set's own window call stays.)"""
        self._wear_said = {(i, s) for i, s in self._wear_said if not changed[i]} \
            | {(i, s) for i, s in _steps_under(tread) if changed[i]}
        self._wear_pending, self._report_steps, self._drops = set(), set(), []
        self._held = [h for h in self._held if h[3] not in ("wear", "tyre_report", "incident")]

    @staticmethod
    def _stop_near(state: dict) -> bool:
        """The laps the old gap call kept quiet for the pit calls: a stop due this lap or next ("Box
        next lap.", "Box this lap."), "Box now", or a failed tyre."""
        stop = state.get("next_stop") or {}
        until = stop.get("laps_until")
        if stop.get("phase") == "box" or (until is not None and until <= 1 and stop.get("phase") in ("run", "box")):
            return True
        return bool((state.get("tyres") or {}).get("failed"))

    @staticmethod
    def _car_ahead(state: dict) -> dict | None:
        p = state.get("player") or {}
        cars = state.get("cars") or []
        mine = next((c for c in cars if c["id"] == p.get("id")), None)
        if not mine:
            return None
        return next((c for c in cars if c["cls"] == mine["cls"] and c["class_place"] == mine["class_place"] - 1), None)

    def note_laps(self, snap) -> None:
        """Every car's completed laps (for the stint pace against the car ahead): called every update."""
        for c in snap.cars:
            key = (c.laps, c.last_lap_s)
            if self._car_last.get(c.id) == key:
                continue
            first = c.id not in self._car_last
            self._car_last[c.id] = key
            if first or not c.last_lap_s or c.in_pit:
                continue
            laps = self._car_laps.setdefault(c.id, [])
            # One entry a lap: the lap time can change after the line (iRacing: the reader's own
            # timing first, the game's figure a moment later), and the newer figure replaces it.
            if laps and laps[-1]["lap"] == c.laps:
                laps.pop()
            best = c.best_lap_s or c.last_lap_s
            if c.last_lap_s > best * 1.07:
                continue                                  # a slow lap: a stop, an incident, a yellow
            laps.append({"lap": c.laps, "lap_time_s": c.last_lap_s,
                         "sectors_s": list(c.last_sectors) if c.last_sectors else None})
            del laps[:-PACE_LAPS * 2]

    def _retirements(self, snap, me, now: float, multi: bool, over: bool) -> None:
        if self._race_t0 is None:
            self._race_t0 = now
        present = set()
        for c in snap.cars:
            present.add(c.id)
            rec = self._seen.get(c.id)
            if rec is None:
                # Already out when first seen (the app started mid-race): old news, listed not said.
                rec = self._seen[c.id] = {"number": c.number, "cls": c.cls, "out": c.out, "place": None}
                if c.out:
                    self._out.append({"number": c.number, "cls": c.cls, "reason": c.out, "at_s": None,
                                      "class_place": None, "mine": c.cls == me.cls})
            rec["last"] = now
            if c.out and not rec["out"]:
                rec["out"] = c.out
                self._retired(c.id, c.number, c.cls, c.out, rec["place"], me, now, multi, over)
            elif not c.out:
                rec["place"] = c.place
        for cid, rec in self._seen.items():
            if cid not in present and not rec["out"] and now - rec.get("last", now) > GONE_S \
                    and now - self._race_t0 > OUT_AFTER_S:
                rec["out"] = "left"
                self._retired(cid, rec["number"], rec["cls"], "left", rec["place"], me, now, multi, over)

    def _retired(self, cid, number, cls, reason, overall_place, me, now: float, multi: bool, over: bool) -> None:
        if cid == me.id or over:
            return
        cls_place = None
        if overall_place is not None:
            same = sorted((r["place"] for k, r in self._seen.items()
                           if r["cls"] == cls and r["place"] is not None and (not r["out"] or k == cid)))
            cls_place = same.index(overall_place) + 1 if overall_place in same else None
        self._out.append({"number": number, "cls": cls, "reason": reason, "at_s": round(now, 1),
                          "class_place": cls_place, "mine": cls == me.cls})
        if self.out_calls and cls == me.cls:
            self._hold(out_words(number, reason, cls_place if multi else overall_place, multi), now, 180.0)
