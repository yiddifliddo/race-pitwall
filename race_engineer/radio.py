"""The engineer's radio: the calls that are neither about the stop (pitcalls.py) nor a faster class
closing (traffic.py).

Radio.update(snap, state, lap_log) runs every update, before the pit calls, and gives state["radio"]
and Radio.calls, said at the voice's info level unless noted:

  Over the line ("lap"): "Lap 1:49.3, 4 tenths quicker. Last five average 1:49.8. Gap ahead 2.4 seconds,
      gained 3 tenths. Gap behind 1.8 seconds, lost 2 tenths." The lap time on every lap that did not
      go through the pits, against your lap before ("4 tenths quicker", "2 tenths slower", "the
      same"; when both were clean) and ", best lap" when it beats every clean lap before it this
      session (from the third); the average of the
      last five clean laps (from three: "Last three average"); in a race the gaps to the cars one
      place ahead and behind in the class and what was gained or lost to each over the lap (a side
      is left out as the old gap call left it out: 1 s or less, a lap or more apart, in the pits).
      It replaces the once-a-lap gap call (PitCalls is made with gap_calls off when this is on), and
      like it is not said on the laps the pit calls need: a stop due this lap or next, "Box now", a
      failed tyre, nor at the end of a lap through the pits.
  Tyres ("tyres"): out of the pits (or the garage, or first seen on track) on cold tyres, "Tyres are cold. Front left 41
      degrees. Take care." (said at the traffic level: it matters now), then "Tyres are in the window."
      once all four have reached it. Every 12 laps, and on the tyre report key, each corner's tread
      and temperature: "Tyre report. Tread: fronts 72 and 70, rears 80 and 78 percent. Temperatures:
      fronts 88 and 91, rears 85 and 86. All in the window." (or "Front right hot, 104.").
      The window: the game's optimal temperature for the tyre (Le Mans Ultimate's mOptimalTemp) plus
      or minus WINDOW_C; else a usual window for the kind of tyre (DEFAULT_WINDOW).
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
  Close quarters ("close"): while a car is within CLOSE_S on the road, ahead or behind, the info
      calls above (and PitCalls' own: state["radio"]["busy"]) wait, so the driver can drive; they
      are said once it is clear (or dropped when too old). Pit calls and traffic calls are not held.
      When a pass is done, a car the player was alongside and is now clear of: "Clear." (traffic
      level): after a pass with a car of the class, either way, or a faster class getting by; not
      after the player's own pass of a slower class (a Hypercar in the GT3s would hear it non-stop). When the pass was the player's on a car of the same class it had been following for
      a while, and the place is gained: "Clear. Nice move, that's P5." (the class place in a race
      with more than one class).

Nothing is said in the pit lane (except the cold tyres, at its exit), before the start, under a
full-course yellow, or after the finish. Standard library only.
"""
from __future__ import annotations

import math
import statistics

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
# Over the line.
LAP_HOLD_S = 30.0           # the lap call waits this long for the road to clear, then is dropped
AVG_LAPS = 5
GAP_MIN_S = 1.0             # as the old gap call: a gap of 1.0 s or less is left out
# Tyres.
REPORT_EVERY = 12           # laps between tyre reports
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
WHEELS = ("front left", "front right", "rear left", "rear right")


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


def lap_words(entry: dict, recent: list[float], rivals: dict | None, race: bool, gaps: bool,
              prev_s: float | None = None, best_before_s: float | None = None) -> str:
    """The call over the line (see the module notes)."""
    own = own_delta_words(entry["lap_time_s"], prev_s, best_before_s) if entry.get("clean") else ""
    parts = [f"Lap {lap_time_words(entry['lap_time_s'])}{own}."]
    if len(recent) >= 3:
        n = min(AVG_LAPS, len(recent))
        label = "five" if n == 5 else {3: "three", 4: "four"}.get(n, str(n))
        parts.append(f"Last {label} average {lap_time_words(sum(recent[-n:]) / n)}.")
    if race and gaps:
        parts += [p for p in (gap_part((rivals or {}).get("ahead"), "ahead"),
                              gap_part((rivals or {}).get("behind"), "behind")) if p]
    return " ".join(parts)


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


def tyre_report_words(tread: list | None, temps: list | None, optimal: list | None, cat: str | None) -> str:
    """The tyre report (see the module notes); "" with nothing to report."""
    parts = []
    if tread:
        parts.append(f"Tread: fronts {_pair(tread[0], tread[1])}, rears {_pair(tread[2], tread[3], ' percent')}.")
    states = tyre_state(temps, optimal, cat)
    if temps:
        parts.append(f"Temperatures: fronts {_pair(temps[0], temps[1])}, rears {_pair(temps[2], temps[3])}.")
        odd = [f"{WHEELS[i].capitalize()} {s}, {temps[i]:.0f}." for i, s in enumerate(states) if s != "ok"]
        parts.append(" ".join(odd) if odd else "All in the window.")
    return ("Tyre report. " + " ".join(parts)) if parts else ""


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

class _Near:
    """A car near the player on the road."""

    def __init__(self):
        self.alongside = False
        self.side_before = 0        # +1 ahead, -1 behind: where it was when it came alongside
        self.follow_s = 0.0         # how long the player has followed it (same class, close behind)
        self.follow_last = None     # session time last followed
        self.place_before = None    # the player's place while following it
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

        close = self._close(snap, me, now, dt, place, multi, quiet)

        # Out of the pits (or the garage), or first seen on track: a new stint.
        in_pit = bool(me.in_pit)
        if (self._was_in_pit or self._was_in_pit is None) and not in_pit:
            self._stint_start_lap = me.laps + 1
            self._cold_watch, self._said_window = True, False
        self._was_in_pit = in_pit
        states = tyre_state(temps, optimal, cat)
        if self.tyre_calls and self._cold_watch and states and not in_pit and not over:
            if "cold" in states and not self._said_window and not self._said_cold:
                self._said_cold = True
                self.calls.append(RadioCall(cold_words(temps, states), TRAFFIC, 10.0, "tyres"))
            elif all(st == "ok" for st in states):
                if self._said_cold:
                    self._hold("Tyres are in the window.", now, 60.0, "tyres")
                self._cold_watch, self._said_window, self._said_cold = False, True, False
            elif "cold" not in states and not self._said_cold:
                self._cold_watch = False       # none cold, one hot, nothing said: the report covers it
        if in_pit:
            self._said_cold = False

        # Over the line.
        if len(lap_log) < self._log_len:
            self._log_len = 0
        new = lap_log[self._log_len:]
        self._log_len = len(lap_log)
        for entry in new:
            self._crossed(entry, lap_log, state, race, now, temps, tread, optimal, cat, quiet)

        # Temperatures.
        if track is not None:
            if self._temps0 is None:
                self._temps0 = self._temps_said = (track, air)
            elif self.temp_calls and abs(track - self._temps_said[0]) > TEMP_STEP_C and not over:
                # Held (and kept up to date each update) until it can be said; the baseline moves
                # only then, so a change that waited out a long stop is still said.
                self._hold(temp_change_words(track, self._temps_said[0], air, self._temps_said[1]), now, 60.0, "temps")
                self._temps_pending = (track, air)
            else:
                self._held = [h for h in self._held if h[3] != "temps"]     # back within 5 C: nothing to say
                self._temps_pending = None

        # Retirements.
        if race:
            self._retirements(snap, me, now, multi, over)

        # The info calls wait while a car is close.
        busy = self.close_calls and close["busy"]
        if not busy and not in_pit and not quiet:
            for words, made, keep, tag in self._held:
                if now - made <= keep:
                    self.calls.append(RadioCall(words, INFO, INFO_STALE_S, tag))
                    if tag == "temps" and self._temps_pending:
                        self._temps_said, self._temps_pending = self._temps_pending, None
            self._held = []
        else:
            self._held = [h for h in self._held if now - h[1] <= h[2]]

        self.state = {
            "busy": busy, "close": close["cars"], "held": len(self._held),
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
        }
        return self.state

    def _hold(self, words: str, now: float, keep: float, tag: str | None = None) -> None:
        if words:
            self._held = [h for h in self._held if tag is None or h[3] != tag] + [(words, now, keep, tag)]

    # -- the parts --------------------------------------------------------------------------------
    def _close(self, snap, me, now: float, dt: float, place, multi: bool, quiet: bool) -> dict:
        """Cars close on the road; "Clear." after a pass; the overtake call."""
        length = snap.track_length_m if snap.track_length_m and snap.track_length_m > 0 else None
        v = max(me.speed_kph / 3.6, 15.0) if math.isfinite(me.speed_kph) else 15.0
        cars, seen = [], set()
        if length and not me.in_pit and math.isfinite(me.lap_frac):
            for c in snap.cars:
                if c.id == me.id or c.in_pit or c.out or not math.isfinite(c.lap_frac):
                    continue
                d = ((c.lap_frac - me.lap_frac + 0.5) % 1.0 - 0.5) * length     # + ahead, - behind (metres)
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
                    rec.place_before = place
                elif rec.follow_last is not None and now - rec.follow_last > FOLLOW_FORGET_S:
                    rec.follow_s, rec.follow_last = 0.0, None
                if abs(d) < ALONGSIDE_M:
                    if not rec.alongside:
                        rec.alongside, rec.side_before = True, (rec.side_before or side)
                elif abs(d) > CLEAR_M and rec.alongside:
                    rec.alongside = False
                    # A pass, one way or the other; not a car put somewhere else on the track (a jump).
                    if side != rec.side_before and rec.last_d is not None and abs(rec.last_d) <= CLEAR_M + 15.0 \
                            and abs(d) <= CLEAR_M + 15.0:
                        self._passed(c, me, rec, side, now, quiet)
                    rec.side_before = side
                elif not rec.alongside:
                    rec.side_before = side
                rec.last_d = d
                if abs(d) / v > max(CLOSE_S, FOLLOW_S) + 1.0 and not rec.alongside and rec.follow_last is None:
                    seen.discard(c.id)
        for gone in set(self._near) - seen:
            del self._near[gone]
        if cars:
            self._busy_until = now + BUSY_HOLD_S
        # The overtake: the place must come within PLACE_WAIT_S of the pass.
        ov = self._overtake
        if ov is not None:
            if place is not None and ov["place"] is not None and place < ov["place"]:
                if self.close_calls and not quiet:
                    self.calls.append(RadioCall(f"{'Clear. ' if ov['clear'] else ''}Nice move, that's "
                                                f"{place_words(place, multi)}.", TRAFFIC, 3.0, "clear"))
                    self._last_clear = now
                self._overtake = None
            elif now - ov["at"] > PLACE_WAIT_S:
                if ov["clear"] and self.close_calls and not quiet and now - self._last_clear > CLEAR_QUIET_S:
                    self.calls.append(RadioCall("Clear.", TRAFFIC, 1.5, "clear"))
                    self._last_clear = now
                self._overtake = None
        return {"busy": now < self._busy_until, "cars": sorted(cars, key=lambda x: abs(x["gap_m"]))}

    def _passed(self, c, me, rec: _Near, side: int, now: float, quiet: bool) -> None:
        """A pass is done. "Clear." after one with a car of the class (either way) or a faster class
        getting by (the player was passed); the player's own passes of slower classes say nothing (a
        Hypercar going through the GT3s would hear it every few seconds)."""
        still = any(r.alongside for r in self._near.values())
        if c.cls != me.cls and side < 0:
            return
        fight = side < 0 and c.cls == me.cls and rec.follow_s >= FOLLOW_MIN_S
        if fight:
            # The player passed a car of the class it had followed: wait for the place (lapping a
            # car of the class changes no place, and then it is only "Clear.").
            self._overtake = {"at": now, "place": rec.place_before, "clear": not still}
            rec.follow_s, rec.follow_last = 0.0, None
            return
        if not still and self.close_calls and not quiet and now - self._last_clear > CLEAR_QUIET_S:
            self.calls.append(RadioCall("Clear.", TRAFFIC, 1.5, "clear"))
            self._last_clear = now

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
            words = lap_words(entry, recent, state.get("rivals"), race, self.gap_calls, prev_s, best_before)
            self._last_lap = {"lap": entry["lap"], "words": words}
            self._hold(words, now, LAP_HOLD_S, "lap")
        laps_done = entry.get("lap", 0)
        if self.tyre_calls and laps_done and laps_done % REPORT_EVERY == 0 and not quiet:
            words = tyre_report_words(tread, temps, optimal, cat)
            if words:
                self._hold(words, now, 60.0, "tyre_report")
        # Stint pace: every PACE_EVERY laps of the stint, from PACE_MIN_LAPS clean ones.
        mine = [e for e in stint if e.get("clean") and not e.get("pitted") and e.get("lap_time_s")]
        stint_laps = laps_done - self._stint_start_lap + 1
        if self.pace_calls and race and len(mine) >= PACE_MIN_LAPS and stint_laps % PACE_EVERY == 0 and not quiet:
            ahead = self._car_ahead(state)
            theirs = self._car_laps.get(ahead["id"], []) if ahead else []
            words = pace_words(mine, theirs, ahead["number"] if ahead else None)
            self._pace = {"lap": laps_done, "words": words or None}
            if words:
                self._hold(words, now, 60.0, "pace")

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
