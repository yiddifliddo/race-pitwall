"""Team races: who is driving, how long each driver has driven, and which stops are driver swaps.

Neither game says what a race's driver rules are, so they come from the command line
(run.py: --drivers, --max-stint-min, --min-drive-min, --share). The team itself comes from the
game when it can: Le Mans Ultimate's pit menu has a DRIVER item listing the team's drivers.
With one driver (or none named) nothing here changes anything.

`Tracker` follows who is in the car and adds up each driver's time. `Crew` is what the plans
need from it on one update. `assign()` decides, for a plan's stops, which are driver swaps:

- every driver's stint (time in the car without getting out) stays within the maximum;
- every driver reaches the minimum, if there is one;
- driving time is shared as asked (equally by default), as nearly as the stops allow;
- a swap goes where it costs least: where it is hidden under the refuelling, at a full fill
  (and at a tyre change, when the plan changes tyres), so the new driver starts a clean stint.

The swaps are chosen by a simple rule (keep the driver in while they are within the maximum
and not more than half a stint over their share, else hand over to whoever is furthest
below theirs), improved one stop at a time: at each of the first PILOT_STOPS stops every
choice of driver is tried with the simple rule for the rest, and the best kept.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

# How the swaps are weighed against each other, in seconds of driving share. A second of driving
# share above or below a driver's fair share counts 1.
W_OVER = 1e7          # a driver's stint over the maximum: never, if there is any other way
W_SHORT = 1000.0      # each second a driver is short of the minimum
W_LOST = 20.0         # each second a swap adds to a stop (not hidden under the refuelling)
W_PARTIAL = 120.0     # a swap at a stop that is not a full fill: the new driver's stint is short
W_NO_TYRES = 60.0     # a swap at a stop that keeps the tyres, on a plan that changes them elsewhere
# Every swap. More than a partial fill and a tyre change together: the preferences above choose
# which stops are swaps, they never add a swap. A swap is still added to share the driving
# more fairly by more than this.
W_SWAP = 200.0
PILOT_STOPS = 20      # stops decided by trying every driver; later ones by the simple rule
QUANT_S = 30.0        # driving totals are rounded to this before the swaps are worked out: steady, and cached
STINT_Q_S = 10.0      # stint times are rounded up to this: a stint within the maximum here is within it
MAX_GAP_S = 10.0      # a gap in session time longer than this is not counted as driving


@dataclass(frozen=True)
class Rules:
    """The race's driver rules, from the command line. The games do not give them."""
    drivers: tuple[str, ...] = ()           # --drivers, used when the game does not name the team
    max_stint_s: float | None = None        # --max-stint-min: longest time one driver may stay in the car
    min_drive_s: float | None = None        # --min-drive-min: least each driver must drive in the race
    share: tuple[float, ...] | None = None  # --share: weights in --drivers order; None = equal


def parse_names(text: str | None) -> tuple[str, ...]:
    """'A, B ,C' -> ('A', 'B', 'C')."""
    return tuple(n.strip() for n in (text or "").split(",") if n.strip())


def parse_share(text: str | None) -> tuple[float, ...] | None:
    """'2,1,1' or '50,25,25' -> weights. Raises ValueError for anything else."""
    if not text or not text.strip():
        return None
    bad = ValueError("--share needs numbers like 2,1,1 or 50,25,25")
    try:
        vals = tuple(float(x) for x in text.split(",") if x.strip())
    except ValueError:
        raise bad from None
    if not vals or any(not math.isfinite(v) or v < 0 for v in vals) or sum(vals) <= 0:
        raise bad
    return vals


@dataclass(frozen=True)
class Crew:
    """The team as the plans need it on one update."""
    names: tuple[str, ...]
    current: int                            # index of the driver in the car
    driven_s: tuple[float, ...]             # each driver's time in the car so far
    block_s: float                          # the current driver's time since getting in
    lap_s: float                            # lap time the stints are timed with
    max_stint_s: float | None = None
    min_drive_s: float | None = None
    weights: tuple[float, ...] | None = None   # None = equal shares
    # The swap already shown for the stop about to be made: (its lap, driver index after it, or
    # None for no swap). Kept as it is, so the call does not change in the last lap before it.
    hold: tuple[int, int | None] | None = None

    def targets(self, total_s: float) -> list[float]:
        w = self.weights or (1.0,) * len(self.names)
        return [total_s * x / sum(w) for x in w]


_cache: dict = {}


def _q(x: float) -> float:
    return round(x / QUANT_S) * QUANT_S


def _up(x: float) -> float:
    return math.ceil(round(x / STINT_Q_S, 6)) * STINT_Q_S


def assign(crew: Crew, stints_s: list[float], lost_s: list[float], penalty: list[float],
           laps: list[int]) -> list[int]:
    """The driver of each stint (indexes into crew.names); the first stint is the current driver's.

    `stints_s`: the n+1 stints from now, in seconds (the first from now to the first stop, each
    later one counting the stop before it). `lost_s[j]`: seconds a swap would add to stop j.
    `penalty[j]`: how much less suited stop j is to a swap (W_PARTIAL, W_NO_TYRES). `laps[j]`:
    stop j's lap. Worked out on driving totals rounded to QUANT_S and stints rounded up to
    STINT_Q_S, so a whisker of change does not move a swap, and the answer for the same rounded
    figures is kept.
    """
    cur = crew.current
    if not laps:
        return [cur]
    base = list(crew.driven_s)
    base[cur] += stints_s[0]
    fixed = None
    if crew.hold and crew.hold[0] == laps[0]:
        fixed = cur if crew.hold[1] is None else crew.hold[1]
    key = (len(crew.names), cur, tuple(_q(x) for x in base), _up(crew.block_s + stints_s[0]),
           tuple(_up(x) for x in stints_s[1:]), tuple(round(x) for x in lost_s), tuple(penalty),
           crew.max_stint_s, crew.min_drive_s, crew.weights, fixed)
    seq = _cache.get(key)
    if seq is None:
        if len(_cache) > 512:
            _cache.clear()
        seq = _cache[key] = _solve(crew, *key[1:7], fixed)
    return [cur, *seq]


def _solve(crew: Crew, cur: int, base: tuple, block: float, d: tuple, lost: tuple, penalty: tuple,
           fixed: int | None) -> tuple[int, ...]:
    n, k_drivers = len(d), len(crew.names)
    max_s, min_s = crew.max_stint_s, crew.min_drive_s
    target = crew.targets(sum(base) + sum(d))
    rest = [0.0] * (n + 1)                    # time left after stint k starts, stint k included
    for k in range(n - 1, -1, -1):
        rest[k] = rest[k + 1] + d[k]

    def score(seq: list[int]) -> float:
        totals, blk, prev, s = list(base), block, cur, 0.0
        for j, i in enumerate(seq):
            if i != prev:
                s += W_SWAP + W_LOST * lost[j] + penalty[j]
                blk = 0.0
            blk += d[j]
            totals[i] += d[j]
            if max_s and blk > max_s + 1.0:
                s += W_OVER
            prev = i
        if min_s:
            s += W_SHORT * sum(max(0.0, min_s - t) for t in totals)
        return s + sum(abs(t - g) for t, g in zip(totals, target))

    def complete(prefix: list[int]) -> list[int]:
        """The simple rule for every stint after `prefix`."""
        seq, totals, blk, prev = list(prefix), list(base), block, cur
        for j, i in enumerate(seq):
            blk = (blk if i == prev else 0.0) + d[j]
            totals[i] += d[j]
            prev = i
        for k in range(len(seq), n):
            dk = d[k]
            short = sum(max(0.0, min_s - totals[i]) for i in range(k_drivers) if i != prev) if min_s else 0.0
            stay = ((not max_s or blk + dk <= max_s + 1.0) and short <= rest[k + 1] + 1e-6
                    and totals[prev] + dk <= target[prev] + dk / 2.0)
            if not stay:
                prev = max((i for i in range(k_drivers) if i != prev),
                           key=lambda i: (bool(min_s) and totals[i] < min_s, target[i] - totals[i], -i))
                blk = 0.0
            blk += dk
            totals[prev] += dk
            seq.append(prev)
        return seq

    seq: list[int] = []
    for k in range(n):
        if k == 0 and fixed is not None:
            seq.append(fixed)
            continue
        if k >= PILOT_STOPS:
            break
        prev = seq[-1] if seq else cur
        best = None
        for c in [prev] + [i for i in range(k_drivers) if i != prev]:   # on a tie: no swap
            s = score(complete(seq + [c]))
            if best is None or s < best[0] - 1e-6:
                best = (s, c)
        seq.append(best[1])
    return tuple(complete(seq))


def table(crew: Crew, stints_s: list[float], drivers: list[int]) -> tuple[list[dict], str | None]:
    """Each driver's time on a plan: driven so far, and at the finish. With a note when a rule is
    broken (a stint over the maximum, a driver short of the minimum)."""
    planned = list(crew.driven_s)
    over, blk, prev = False, crew.block_s, crew.current
    for i, s in zip(drivers, stints_s):
        blk = (blk if i == prev else 0.0) + s
        planned[i] += s
        over = over or bool(crew.max_stint_s and blk > crew.max_stint_s + 60.0)
        prev = i
    target = crew.targets(sum(planned))
    rows = [{"name": name, "driving": i == crew.current, "driven_s": round(crew.driven_s[i]),
             "planned_s": round(planned[i]), "target_s": round(target[i])}
            for i, name in enumerate(crew.names)]
    notes = []
    if over:
        notes.append("A stint goes over the maximum: not enough stops to swap.")
    if crew.min_drive_s:
        # (Any shortfall at all: the planned time is an estimate, and not meeting a rule is not a
        # rounding matter. Less than a minute short is said as "under a minute".)
        short = [(r["name"], crew.min_drive_s - r["planned_s"]) for r in rows if r["planned_s"] < crew.min_drive_s]
        notes += [f"{name} is {round(gap / 60)} min short of the minimum." if gap >= 30 else
                  f"{name} is under a minute short of the minimum." for name, gap in short]
    return rows, " ".join(notes) or None


class Tracker:
    """Who is in the car and how long each driver has driven, for one session."""

    def __init__(self, rules: Rules | None = None):
        self.rules = rules or Rules()
        self.driven: dict[str, float] = {}       # name (casefolded) -> seconds in the car
        self.names: dict[str, str] = {}          # casefolded -> as shown
        self.current: str | None = None          # casefolded name of the driver in the car
        self.current_from: str | None = None     # "game", "plan" (the swap the plan asked for) or "assumed"
        self.block_s = 0.0                       # the current driver's time since getting in
        self.roster: tuple[str, ...] = ()
        self.roster_from: str | None = None      # "game" or "options"
        self._last_t: float | None = None
        self._was_in_pit = False

    def update(self, *, elapsed_s: float, name: str | None, game_roster, in_pit: bool, counting: bool,
               expected: str | None) -> None:
        """One reading. `name`: who the game says is driving. `game_roster`: the team as the game
        lists it. `expected`: the driver the stop being made should hand over to (from the plan),
        used when the game's name for the driver is not one of the team's. `counting`: race time
        that counts as driving (the race is on)."""
        game = tuple(str(n).strip() for n in (game_roster or ()) if str(n).strip())
        if len(game) >= 2:
            self.roster, self.roster_from = game, "game"
        elif len(self.rules.drivers) >= 2:
            self.roster, self.roster_from = self.rules.drivers, "options"
        else:
            self.roster, self.roster_from = (), None
        keys = [n.casefold() for n in self.roster]
        for n in self.roster:
            self.names[n.casefold()] = n
        seen = (name or "").strip()
        key = seen.casefold() or None
        left_pit = self._was_in_pit and not in_pit
        self._was_in_pit = in_pit
        # The time since the last reading was driven by whoever was in the car then.
        if self._last_t is not None and counting and self.current is not None:
            dt = elapsed_s - self._last_t
            if 0.0 < dt <= MAX_GAP_S:
                self.driven[self.current] = self.driven.get(self.current, 0.0) + dt
                self.block_s += dt
        self._last_t = elapsed_s
        new, how = self.current, self.current_from
        if key and (key in keys or not keys):
            new, how = key, "game"
            self.names.setdefault(key, seen)
        elif left_pit and expected and expected.casefold() in keys:
            new, how = expected.casefold(), "plan"
        elif new is None or (keys and new not in keys):
            new, how = (keys[0] if keys else None), "assumed"
        if new != self.current:
            if self.current is not None:
                self.block_s = 0.0                 # someone else is in the car now
            self.current = new
        self.current_from = how

    @property
    def is_team(self) -> bool:
        return len(self.roster) >= 2

    def weights(self) -> tuple[tuple[float, ...] | None, str | None]:
        """Share weights in roster order, and a note when --share could not be used."""
        share = self.rules.share
        if not share:
            return None, None
        if self.rules.drivers and len(share) == len(self.rules.drivers):
            by_name = {n.casefold(): w for n, w in zip(self.rules.drivers, share)}
            if all(n.casefold() in by_name for n in self.roster):
                return tuple(by_name[n.casefold()] for n in self.roster), None
        if len(share) == len(self.roster):
            return tuple(share), None
        return None, "--share does not match the team: driving is shared equally."

    def crew(self, lap_s: float | None, hold: tuple[int, str | None] | None = None) -> Crew | None:
        """The team for the plans, or None (one driver, or no lap time to plan with yet)."""
        keys = [n.casefold() for n in self.roster]
        if not self.is_team or not lap_s or self.current not in keys:
            return None
        held = None
        if hold and (hold[1] is None or hold[1].casefold() in keys):
            held = (hold[0], None if hold[1] is None else keys.index(hold[1].casefold()))
        return Crew(names=self.roster, current=keys.index(self.current),
                    driven_s=tuple(self.driven.get(k, 0.0) for k in keys), block_s=self.block_s, lap_s=lap_s,
                    max_stint_s=self.rules.max_stint_s, min_drive_s=self.rules.min_drive_s,
                    weights=self.weights()[0], hold=held)

    def name(self, key: str | None) -> str | None:
        return None if key is None else self.names.get(key, key)
