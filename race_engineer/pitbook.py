"""The stand book: what a pit stop costs, learnt from the stops the game itself wrote down.

After each Le Mans Ultimate race the game's results file is read (results_xml.py, read only), and
Learn from past races (Backfill) reads the ones already on this PC. Every clean stop in them is a
sample: the time it lost in all (in-lap + out-lap - 2 x a clean lap), how much went in (virtual
energy where the class has it, else fuel, as a share of a full fill), the tyres changed (wear rising,
never a guess), a driver swap, and whether an AI crew, an online crew or our own did it. Nothing in
this file is ever a guess, and nothing here names a driver, a team or a path.

What is learnt, per game and class (logs\\stand-book.json; one writer: the app, through Book):
  - crew timings, class-wide across tracks (a crew works the same everywhere): seconds for a whole
    fill, four tyres, two tyres, a driver swap, a repair, and the fixed part of a stand (the hose on
    and off: `base`);
  - per track, once that track has TRACK_MIN (5) stops that fit: the fixed part of a stop there (the
    pit lane plus the base), and the pit lane on its own where drive-throughs (a drive-through's whole
    loss is the lane) or live stand times split the two;
  - stint lengths per track and class: the first stop's lap, the laps between stops, the laps a set
    of tyres ran, each with the race's length so only races of a like length are compared.

The sums (fit). A stop's loss = fixed(track) + rate x fill + four tyres + two tyres. The lane and
the stand cannot be told apart from totals at one track, and at a track where every stop is a full
fill the fuel cannot be told from the fixed time; fitting the class's tracks together, each with its
own fixed part, does both. Robust, because a stop only ever goes wrong one way (a repair, a slow crew,
traffic on the out-lap, all add time):
  1. a first line through the lower middle of the stops (a quantile fit, 35%, by re-weighting);
  2. the stops within three spreads of the densest half of what is left over (the shorth) are kept;
  3. three rounds of least squares on the kept stops, dropping any beyond three MADs each time.
The kept stops must be DOF_MIN (3) more than the unknowns (the figures fitted and a fixed part a
track), else the figure they show least is held: a line through as many unknowns as stops fits
whatever went wrong at one of them.
A figure is only fitted when the stops can show it: the fill rate needs fills at least
FILL_SPREAD_MIN (0.3 of a tank) apart and a tyre time needs stops both with and without; one that
cannot be fitted is held at the starting figure (the game's own pit timing for the player's class
when the app has seen it, else plans.Assumptions), so it is never soaked up by another. Stops with a
driver swap are fitted apart (a swap goes on alongside the fuel, so it only shows on a short fill):
the swap is the middle of the largest group of short-fill swap stops that agree. A repair is the
middle of what stops after contact took over their expected time. Yellow-flag stops, second visits,
garage visits, a car's last stop and stops with a penalty never reach the fit (results_xml.samples);
a live stop marked `final_from_exit` (no reading after the exit) is skipped; a file that hides fuel
(ClientFuelVisible 2) gives stint lengths and drive-through lanes only.

AI or online (the owner's rule): every sample is tagged "ai", "online" or "own". AI races are learnt
from too, but once a class has USE_MIN (5) online or own stops they are fitted on their own, and
every figure they can show comes from them alone (in the owner's files an AI crew changes four tyres
in about 10 s, an online crew in about 18 s). The AI's stops, fitted apart, are kept beside the others
to compare (`ai`) and fill in only the fill's time (and the fuel's) while the online stops cannot show
it yet; a track's fixed part always comes from the same stops as the fill's time. A tyre time is
never the AI's once the online stops stand alone: one they cannot show is left at the starting
figure (see "A whole stop adds up" for the one a fixed part was fitted beside). With fewer than five
online stops every stop is fitted together ("all"). Each figure says where it came from and how many
stops carry it.

One stop counts once. A stop timed live is in the book twice, as its whole loss at the track and as
its stand in the box (the "@" rows): both go into the fit (the stands give the base), but only the
whole loss is counted, towards the five online stops and towards every `n`.

How sure: every figure carries `n` (the stops that carry it), `se` (its give or take) and `sure`.
`n` is only the stops that can show the figure: for the fill the stops kept less one a track (a stop
alone at its track only sets that track's fixed part), for a tyre time the smaller of the stops with
and the stops without at each track (so five a side, more than the fit itself asks for). "high" is
20 or more and a give or take within a twentieth, "medium" 5 or more, and "low" fewer than 5, a give
or take that is too wide, or a fitted figure with no give or take at all. Too wide is over SE_MAX_S
(1.5 s) and over a tenth of the figure's STARTING value, or of the figure itself where that is the
smaller (too_wide: a figure fitted far too high must not loosen its own limit, and one fitted low
keeps the tighter one). A track's fixed part has no starting value: a tenth of itself, and never over
FIXED_SE_MAX_S (3 s). A track's fixed part carries the give or take of the fill and the tyres it was
fitted beside. Only medium and high are ever used; below that today's figures stay
(stopwatch.PitModel: the game's or assumed; rejoin.RIVAL_SERVICE_S). A figure outside its sane range
(RANGES) is never used either. The base of a stand is only ever the one live stands gave: the one
from drive-throughs also holds the slowing down and the pulling away, so it splits a whole stop but
is no part of a stand or of a swap.

A whole stop adds up. A tyre time the stops cannot show on its own (fewer than five on the smaller
side, or too wide a give or take) is not shown as learnt and never reaches the model: the starting
figure stays. But a track's fixed part was fitted beside the tyre time the sums worked out, not the
starting one: thirty stops with tyres and three without say what a stop with tyres takes there, if
not how much of it is the tyres. So that tyre time is kept with the fixed part (`beside`, once
BESIDE_MIN, 2, stops a side carry it and it is inside its sane range), and a whole stop at the track
(View.total, and the time a swap or a repair is measured against) is worked out with the pair, the
tyre time's own give or take in its range while it is not sure enough to show. Only where the tyres
would come from the same stops as the fixed part: beside an AI fit's fixed part the online stops' own
tyre time, or the starting one, stays.
The base of a stand is a fixed part too (the live stands' own), fitted in the same sums beside the
same tyre times: so they are kept with the base as well (`base_beside`), and a stand with tyres
(View.stand, View.service) takes them wherever live stands gave the base, exactly as the whole stop
does. The pit lane worked out as a track's stops less that base, and the stand, then add up to the
whole stop to the tenth, whatever the fill and the tyres. With no stand timed in the box there is no
base fitted beside anything: the stand keeps the class's own tyre time, or the starting one.
A tyre time kept this way on few stops is not taken at its word. Two slow stops that agree outvote a
clean one, so while it is not sure enough to show and fewer than BESIDE_SURE (6) stops a side carry
it, its give or take is at least half the gap between it and the class's starting figure (the whole
of that half up to BESIDE_FEW, 4, stops a side, a half of it at five, nothing from six): what one
slow stop could have brought is then inside the range. That wider give or take goes on the side
that is unsure (`few`, kept with the tyre time). Where the stops WITH tyres are the fewer it is on
the tyre time itself (`se`), so on every stop with tyres. Where the stops WITHOUT tyres are the
fewer, thirty stops show what a stop with tyres takes and the stop with none is the unsure one: the
tyre time keeps the fit's own give or take and the extra is kept apart (`se_without`), for a stop
with no tyres only.
Which side is the fewer is a matter of each track's own stops, never of the class in all: a
track's fixed part is what is left of ITS stops once the tyre time is taken off those that had
tyres. With three stops with tyres and thirty without at one track and forty with and two without
at another, the stop with tyres is the unsure one at the first and the stop with none at the
second, whatever the two add up to. So the side is worked out track by track from the stops the
sums kept there, and each track's fixed part keeps its own word; the base keeps the word of the
live stands the sums kept, which are the stops it was fitted from.
Four tyres are never changed by what two tyres take, and two tyres never take longer than a four
the stops gave. The four a call would use is the one kept beside, else the class's own, else the
starting one. Against a four that is LEARNT (kept beside, or the class's own) two tyres take their
own time (kept beside, or the class's own) only while it is the shorter; with none of their own, or
one that is not the shorter, they take 0.45 of that four. A four that is only a starting figure
(the assumed 18 s, or the game's own) is an assumption, and stops beat an assumption: two tyres
then keep their own time and its own give or take, even where that is longer than the assumed four
(the one case where two tyres may read the longer). The four stays the starting figure all the
same: a track's fixed part was fitted with the four held there, so the two together are what that
track's stops with four tyres took (raising the four to the two-tyre time made such a stop too
long), and four tyres or none is all the Engineer asks for. With no time of their own two tyres are
0.45 of the starting four, as ever.

Feeding the sums (View, a frozen copy made once a session, so nothing changes under a stop or a
locked plan): the stop verdicts' model (View.model), a rival's expected stand for its next service
and its whole stop at this track (View.stand, View.total), the pit lane where it is known on its
own (View.lane), stint lengths for "stops left" (View.stint), and a short block for Claude and Ask
Bernie (prompt_block, never over PROMPT_CAP bytes as it is sent, car numbers only).

Class names. A class is filed under the name the live game shows it by (live_class: the results
file's "Hyper" and "GT3" are the screens' "Hypercar" and "LMGT3"), so the Engineer's question and
the file's answer meet under one name. A book written before that rule has its classes joined into
the live names once, at load.

The file: versioned, written to a temporary file and moved into place. Loading never raises: a row
of the wrong shape or with a value of the wrong type is dropped on its own (the file can be edited),
the figures kept in it are used only when every part of them is of the right type (else they are
worked out again from the stops), and a file that cannot be used at all is put aside as
stand-book.bad.json and a new book begun. A file from a newer version is never renamed, moved or
written, whether it can be read here or not (read, used as far as it can be, left exactly as it is).
A write that fails leaves the book owed a save, tried again later.

The lock. One lock guards the book in memory and is only ever held for a copy: the sums are done on
a copy of a class's stops and the file is written from a text made under the lock, both outside it,
so the update loop's reads (totals, view, Backfill.status) never wait on a fit or on the disk. The
game's own figures (seed) are stored at once and the figures worked out again on a thread of their
own; until then the last figures stay. Standard library only.
"""
from __future__ import annotations

import json
import math
import os
import re
import statistics
import threading
import time
import traceback
from dataclasses import replace
from pathlib import Path

from .stopwatch import NO_FILL, PitModel
from .stoptime import LANE_AGREE_S, LANE_RANGE

FILE_VERSION = 1
FIGURES_VERSION = 6        # the figures kept in the file are worked out again when the sums change
BOOK_NAME = "stand-book.json"
BAD_NAME = "stand-book.bad.json"
FILE_MAX_BYTES = 32 * 1024 * 1024    # a book is a few hundred KB: a file over this is not one, and is not read whole
SAVE_RETRY_S = 30.0        # a write that failed is not tried again sooner (the update loop asks on every pass)
REFIT_ROUNDS = 3           # a refit goes round again at most this often for stops learnt while it worked
USE_MIN = 5                # a figure is used once this many stops carry it; online preferred once this many
TRACK_MIN = 5              # a track's own figures once it has this many stops that fit
FIT_MIN = 5                # fewer stops than this: nothing is fitted
FILL_SPREAD_MIN = 0.3      # the fill rate is fitted only when the fills seen are at least this far apart
FILL_SS_MIN = 0.3          # ... and vary this much inside the tracks (a sum of squares)
TYRE_SS_MIN = 1.2          # a tyre time is fitted only with stops both with and without (about 2 against 3)
DOF_MIN = 3                # a fit needs this many stops to spare over its unknowns, else a figure is held
SE_MAX_S = 1.5             # a figure whose give or take is over this, and over ...
SE_MAX_SHARE = 0.10        # ... this share of its STARTING value (or of itself, if smaller), is not sure enough
FIXED_SE_MAX_S = 3.0       # ... and a track's fixed part (it has no starting value) never with one over this
BESIDE_MIN = 2             # a tyre time is kept beside a fixed part once this many stops a side carry it
BESIDE_GAP_SHARE = 0.5     # ... on few stops its give or take is at least this share of the gap to the starting figure:
BESIDE_FEW = 4             # ... the whole of that share with up to this many stops a side, less of it above,
BESIDE_SURE = 6            # ... and from this many a side it stands on the fit's own give or take
TWO_OF_FOUR = 0.45         # two tyres with no time of their own: this share of the four-tyre time
QUANTILE = 0.35            # the first line goes through the lower middle (a stop only goes wrong slowly)
TRIM_MADS = 3.0            # a stop this many spreads from the line is left out
SCALE_MIN_S = 1.0          # the spread is never taken as less than this
SWAP_FILL_MAX = 0.35       # a swap shows only on a fill shorter than this
SWAP_AGREE_S = 6.0         # short-fill swap stops within this of one another agree
REPAIR_OVER_S = 8.0        # a stop after contact this far over its expected time: a repair
SAMPLES_KEEP = 400         # the latest stops kept per class, track and kind of crew
STINTS_KEEP = 300          # the latest stint lengths kept per class, track and kind
LANES_KEEP = 60            # the latest drive-through losses kept per class and track
LANE_SHARE = 0.4           # drive-throughs that agree give the lane only when they are this share of them
RACE_LIKE = 0.25           # a race within this share of another's length is of a like length
PROMPT_CAP = 1200          # bytes: the block for Claude and Ask Bernie is never longer, as it is sent
PROMPT_ROOM = 24           # ... with this much to spare, for the key it goes under in the question
PROMPT_CARS = 3            # cars either side of the player's in that block
WAIT_S = 10.0              # the first-run pass looks this often for the game to be closed
FIRST_RUN_AFTER_S = 20.0   # ... and never before the app has been up this long (a game may be loading)
SURE_N = 20
RANGES = {"fill": (8.0, 150.0), "fuel": (8.0, 200.0), "tyres4": (3.0, 60.0), "tyres2": (1.0, 40.0),
          "swap": (5.0, 90.0), "base": (0.0, 30.0), "repair": (REPAIR_OVER_S, 400.0)}
# The starting figures (plans.Assumptions): the hose on and off, a whole fill (100% of virtual energy
# at 2.5% a second), four tyres, a driver swap alongside the fuel.
START = {"base": 8.0, "fill": 40.0, "tyres4": 18.0, "tyres2": 8.0, "swap": 20.0}
SRC = {"ai": "a", "online": "o", "player": "p", "own": "p"}
SRC_WORDS = {"a": "ai", "o": "online", "p": "own"}
SURE = ("low", "medium", "high")
STAND = "@"                # the "track" of a live stand time: its fixed part is the base alone
_LOCK = threading.RLock()  # one writer; held for a copy only, never over the sums or the disk
# A book's version as save() writes it, at the file's very start: read before anything else, so a
# newer version's file is known for one even when the rest of it cannot be read here.
_HEAD = re.compile(rb'(?:\xef\xbb\xbf)?\s*\{\s*"version"\s*:\s*(\d{1,9})\s*[,}]')


def _num(v) -> float | None:
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return None
    try:
        v = float(v)
    except OverflowError:                         # a whole number too long to be a time (an edited file)
        return None
    return v if math.isfinite(v) else None


def key(name) -> str:
    """A track's or a class's name to file under: lower case, letters and digits only."""
    return "".join(ch for ch in str(name or "").lower() if ch.isalnum())


def live_class(name, game: str | None = "lmu") -> str:
    """A class under the name the live game shows it by (lmu_source.class_name: a results file's
    "Hyper" and "GT3" are the screens' "Hypercar" and "LMGT3"; a name it does not know stays as it
    is). "" for no class. Only Le Mans Ultimate's names are mapped: another game's stay."""
    text = str(name or "").strip()
    if not text or game != "lmu":
        return text
    from .lmu_source import class_name            # here, not at the top: the book stays light to import
    return class_name(text)


def class_key(name, game: str | None = "lmu") -> str:
    """The key a class is filed under: its live name's (live_class), so the results file's name and
    the live game's name for one class give one key."""
    return key(live_class(name, game))


def how_sure(n: int, se: float | None = None, v: float | None = None, fitted: bool = False,
             wide: float | None = None) -> str:
    """"high", "medium" or "low" for a figure carried by `n` stops with a give or take of `se`. Stops
    enough are not sure enough: a give or take over `wide` is "low" however many carry it, and so is
    a `fitted` figure (one the sums drew a line for) whose give or take is not known. `wide` is the
    figure's own limit (too_wide), SE_MAX_S with none given: never just a share of `v` itself, or a
    figure fitted far too high would loosen its own limit."""
    if n < USE_MIN:
        return "low"
    if se is None:
        if fitted:
            return "low"
    elif se > (SE_MAX_S if wide is None else wide):
        return "low"
    if n >= SURE_N and (se is None or v is None or se <= max(0.5, 0.05 * abs(v))):
        return "high"
    return "medium"


def too_wide(start: float | None, v: float | None = None) -> float:
    """The give or take over which a figure is not sure enough to use: over SE_MAX_S and over
    SE_MAX_SHARE of its STARTING value `start` (the game's or the assumed one), or of the figure `v`
    itself where that is the smaller. So one fitted far too high never loosens its own limit, and
    one fitted low keeps the tighter limit it always had."""
    share = abs(start or 0.0) if v is None else min(abs(start or 0.0), abs(v))
    return max(SE_MAX_S, SE_MAX_SHARE * share)


def usable(fig: dict | None) -> bool:
    """A learnt figure that is sure enough to use."""
    return bool(fig) and fig.get("sure") in ("medium", "high") and _num(fig.get("v")) is not None


# -- the sums --------------------------------------------------------------------------------------

def _solve(a: list[list[float]], b: list[float]) -> list[float] | None:
    """Gauss-Jordan with pivoting; None when the equations cannot be solved (two figures the stops
    cannot tell apart)."""
    n = len(b)
    if n == 0:
        return []
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(m[r][i]))
        if abs(m[p][i]) < 1e-9:
            return None
        m[i], m[p] = m[p], m[i]
        for r in range(n):
            if r != i:
                f = m[r][i] / m[i][i]
                if f:
                    for c in range(i, n + 1):
                        m[r][c] -= f * m[i][c]
    return [m[i][n] / m[i][i] for i in range(n)]


def _wfit(groups, xs, ys, ws):
    """Weighted least squares with a fixed part per group: (slopes, {group: fixed}, the equations'
    matrix) or None. The groups' means are taken out first, so only the slopes are solved for."""
    k = len(xs[0]) if xs else 0
    sw: dict = {}
    sy: dict = {}
    sx: dict = {}
    for g, x, y, w in zip(groups, xs, ys, ws):
        sw[g] = sw.get(g, 0.0) + w
        sy[g] = sy.get(g, 0.0) + w * y
        row = sx.setdefault(g, [0.0] * k)
        for j in range(k):
            row[j] += w * x[j]
    a = [[0.0] * k for _ in range(k)]
    b = [0.0] * k
    for g, x, y, w in zip(groups, xs, ys, ws):
        tot = sw[g]
        if tot <= 0:
            continue
        yd = y - sy[g] / tot
        xd = [x[j] - sx[g][j] / tot for j in range(k)]
        for i in range(k):
            if xd[i]:
                b[i] += w * xd[i] * yd
                for j in range(k):
                    a[i][j] += w * xd[i] * xd[j]
    beta = _solve(a, b)
    if beta is None:
        return None
    alpha = {g: sy[g] / sw[g] - sum(beta[j] * sx[g][j] / sw[g] for j in range(k)) for g in sw if sw[g] > 0}
    return beta, alpha, a


def _resid(groups, xs, ys, beta, alpha) -> list[float]:
    return [y - alpha.get(g, 0.0) - sum(p * q for p, q in zip(x, beta)) for g, x, y in zip(groups, xs, ys)]


def _shorth(values: list[float]) -> tuple[float, float]:
    """The middle and the spread of the densest half of `values` (the shorth): right with up to half
    of them wrong, whichever way."""
    v = sorted(values)
    n = len(v)
    h = n // 2 + 1
    if n < 3:
        return statistics.median(v), SCALE_MIN_S
    i = min(range(n - h + 1), key=lambda j: v[j + h - 1] - v[j])
    lo, hi = v[i], v[i + h - 1]
    return (lo + hi) / 2.0, (hi - lo) / 2.0 * 1.4826


def _within_ss(groups, values) -> float:
    """How much `values` vary inside their groups (the sum of squares about each group's mean)."""
    by: dict = {}
    for g, v in zip(groups, values):
        by.setdefault(g, []).append(v)
    return sum(sum((x - statistics.fmean(vs)) ** 2 for x in vs) for vs in by.values())


def _spread(values: list[float]) -> float:
    """The 10th to the 90th of `values` (0 with fewer than two)."""
    v = sorted(values)
    if len(v) < 2:
        return 0.0
    return v[min(len(v) - 1, int(round(0.9 * (len(v) - 1))))] - v[int(round(0.1 * (len(v) - 1)))]


def cluster(values: list[float], width: float) -> list[float]:
    """The largest group of `values` within `width` of one another (the lower one of two as large)."""
    best: list[float] = []
    for v in sorted(values):
        got = [x for x in values if abs(x - v) <= width / 2.0]
        if len(got) > len(best):
            best = got
    return best


FEATS = ("fill", "tyres4", "tyres2")


def fit(rows: list[tuple], start: dict | None = None) -> dict | None:
    """The robust fit (see the module notes). `rows`: (group, seconds, fill, tyres) with tyres 0, 2 or
    4. Returns {"beta": {"fill", "tyres4", "tyres2": seconds, only those fitted}, "se": {...}, "fixed":
    {group: seconds}, "fse": {group: the fixed part's give or take, the fitted figures' own in it},
    "n": {group: stops kept}, "gsd": {group: spread}, "kept": [bool per row], "sd",
    "count": {the stops that carry each figure: "fill" the stops kept less one a group, "tyres4" and
    "tyres2" the smaller of kept with and kept without in each group; a live stand (STAND) is the
    same stop as its total and is not counted again}, "few": {"tyres4", "tyres2": {group: "with" or
    "without", the side with the fewer of THAT group's kept stops ("with" when they are level);
    the live stands (STAND) are a group of their own here}}, "held": {figures held at their
    starting value}}, or None with too few stops (fewer than DOF_MIN to spare over the unknowns)."""
    start = {**START, **(start or {})}
    rows = [r for r in rows if _num(r[1]) is not None and _num(r[2]) is not None and r[3] in (0, 2, 4)]
    if len(rows) < FIT_MIN:
        return None
    groups = [r[0] for r in rows]
    cols = {"fill": [float(r[2]) for r in rows], "tyres4": [1.0 if r[3] == 4 else 0.0 for r in rows],
            "tyres2": [1.0 if r[3] == 2 else 0.0 for r in rows]}
    on = []
    if _spread(cols["fill"]) >= FILL_SPREAD_MIN and _within_ss(groups, cols["fill"]) >= FILL_SS_MIN:
        on.append("fill")
    on += [f for f in ("tyres4", "tyres2") if _within_ss(groups, cols[f]) >= TYRE_SS_MIN]
    while True:
        got = _fit_on(rows, groups, cols, on, start)
        if got is not None or not on:
            break
        # Two figures the stops cannot tell apart, or too few stops for so many unknowns: the one
        # they show least is held instead.
        on.remove(min(on, key=lambda f: _within_ss(groups, cols[f]) / (FILL_SS_MIN if f == "fill" else TYRE_SS_MIN)))
    if got is None:
        return None
    got["held"] = {f: start[f] for f in FEATS if f not in on}
    return got


def _fit_on(rows, groups, cols, on: list[str], start: dict) -> dict | None:
    off = [f for f in FEATS if f not in on]
    # A figure not fitted is held at its starting value and taken out of the times, so the fixed part
    # (or another figure) never soaks it up.
    ys = [float(r[1]) - sum(start[f] * cols[f][i] for f in off) for i, r in enumerate(rows)]
    xs = [[cols[f][i] for f in on] for i in range(len(rows))]
    got = _wfit(groups, xs, ys, [1.0] * len(rows))
    if got is None:
        return None
    beta, alpha, _a = got
    for _ in range(30):                           # the quantile line, by re-weighting
        res = _resid(groups, xs, ys, beta, alpha)
        ws = [(QUANTILE if r > 0 else 1.0 - QUANTILE) / max(abs(r), 0.5) for r in res]
        nxt = _wfit(groups, xs, ys, ws)
        if nxt is None:
            break
        moved = max([abs(p - q) for p, q in zip(nxt[0], beta)]
                    + [abs(v - alpha.get(g, v)) for g, v in nxt[1].items()] + [0.0])
        beta, alpha = nxt[0], nxt[1]
        if moved < 0.01:
            break
    res = _resid(groups, xs, ys, beta, alpha)
    mid, scale = _shorth(res)
    keep = [abs(r - mid) <= TRIM_MADS * max(scale, SCALE_MIN_S) for r in res]
    a = None
    for _ in range(3):
        idx = [i for i, k in enumerate(keep) if k]
        if len(idx) < FIT_MIN:
            return None
        nxt = _wfit([groups[i] for i in idx], [xs[i] for i in idx], [ys[i] for i in idx], [1.0] * len(idx))
        if nxt is None:
            return None
        beta, alpha, a = nxt
        res = _resid(groups, xs, ys, beta, alpha)
        kept = [res[i] for i in idx]
        med = statistics.median(kept)
        mad = statistics.median(abs(r - med) for r in kept) * 1.4826
        new = [groups[i] in alpha and abs(r - med) <= TRIM_MADS * max(mad, SCALE_MIN_S) for i, r in enumerate(res)]
        if new == keep:
            break
        keep = new
    idx = [i for i, k in enumerate(keep) if k]
    if len(idx) < FIT_MIN:
        return None
    nxt = _wfit([groups[i] for i in idx], [xs[i] for i in idx], [ys[i] for i in idx], [1.0] * len(idx))
    if nxt is None:
        return None
    beta, alpha, a = nxt
    res = _resid(groups, xs, ys, beta, alpha)
    kept = [res[i] for i in idx]
    # Real stops to spare over the unknowns (each figure fitted and each group's fixed part): with
    # none the line goes through every stop whatever went wrong at one, and its spread says nothing.
    dof = len(idx) - len(on) - len(alpha)
    if dof < DOF_MIN:
        return None
    sd = math.sqrt(sum(r * r for r in kept) / dof)
    inv = [_solve(a, [1.0 if i == j else 0.0 for i in range(len(on))]) for j in range(len(on))]
    se = {}
    for j, f in enumerate(on):
        se[f] = max(sd, 0.1) * math.sqrt(inv[j][j]) if inv[j] is not None and inv[j][j] > 0 else None
    n: dict = {}
    by: dict = {}
    mean: dict = {}
    for i in idx:
        n[groups[i]] = n.get(groups[i], 0) + 1
        by.setdefault(groups[i], []).append(res[i])
        row = mean.setdefault(groups[i], [0.0] * len(on))
        for j in range(len(on)):
            row[j] += xs[i][j]
    gsd = {g: (statistics.pstdev(v) if len(v) > 1 else sd) for g, v in by.items()}
    # A fixed part is what is left of its stops once the fitted figures are taken off, so their give
    # or take is in it (times the group's mean fill and share of tyre stops); None when not known.
    fse: dict = {}
    for g, tot in mean.items():
        m = [x / n[g] for x in tot]
        if any(col is None for col in inv):
            fse[g] = None
            continue
        slope = sum(m[i] * inv[j][i] * m[j] for i in range(len(on)) for j in range(len(on)))
        fse[g] = math.sqrt(gsd[g] ** 2 / n[g] + max(sd, 0.1) ** 2 * max(slope, 0.0))

    def sides(tyres: int) -> tuple[int, dict]:
        """The stops that carry a tyre time: the smaller side of with and without, group by group;
        and, for each group, which side has the fewer of its own kept stops ("with" when they are
        level). A group's fixed part is what is left of its own stops once the tyre time is taken
        off those with tyres, so the side that is unsure there is that group's, not the class's:
        three with and thirty without at one track is "with" there, however many stops with tyres
        another track has."""
        out, few = 0, {}
        for g in n:
            with_ = sum(1 for i in idx if groups[i] == g and rows[i][3] == tyres)
            few[g] = "without" if n[g] - with_ < with_ else "with"
            if g != STAND:
                out += min(with_, n[g] - with_)
        return out, few

    # The stops that carry each figure, not the stops kept: a stop alone in its group only sets that
    # group's fixed part, and a live stand is the same stop as its total (counted once, there).
    four, two = sides(4), sides(2)
    return {"beta": dict(zip(on, beta)), "se": se, "fixed": alpha, "fse": fse, "n": n, "kept": keep, "sd": sd,
            "gsd": gsd,
            "count": {"fill": sum(k - 1 for g, k in n.items() if g != STAND), "tyres4": four[0], "tyres2": two[0]},
            "few": {"tyres4": four[1], "tyres2": two[1]}}


# -- the samples in a results file -----------------------------------------------------------------

def file_samples(parsed: dict, ex: dict, sm: dict | None = None, game: str = "lmu") -> dict:
    """What one results file gives the book (results_xml.parse, extract and samples): {"track": key,
    "name", "also", "minutes", "classes": {class key: {"name", "service": [...], "repair": [...],
    "lanes": [...], "stints": {"first", "fuel", "tyre": [[laps, source], ...]}}}}. Service row:
    [seconds lost, energy fill or None, fuel fill or None, tyres (0, 2 or 4), swap (0 or 1), source
    ("a", "o" or "p"), contacts]. A class is filed under the live game's name for it (class_key,
    live_class), whichever of the two names the caller's lists use. No names, no car numbers."""
    from . import results_xml
    fuel_ok = bool(parsed.get("fuel_visible"))
    sm = sm if sm is not None else results_xml.samples(ex, None, fuel_ok)
    out: dict = {"track": key(parsed.get("venue") or parsed.get("course")),
                 "name": parsed.get("venue") or parsed.get("course"),
                 "also": [x for x in (parsed.get("course"),) if x], "minutes": _num(parsed.get("race_minutes")),
                 "classes": {}}

    def book(cls) -> dict:
        return out["classes"].setdefault(class_key(cls, game),
                                         {"name": live_class(cls, game), "service": [], "repair": [], "lanes": [],
                                          "stints": {"first": [], "fuel": [], "tyre": []}})

    for cls, lists in (sm or {}).items():
        b = book(cls)
        if fuel_ok:
            for s in lists.get("fill") or []:
                row = _service_row(s)
                if row is not None:
                    b["service"].append(row)
            for s in lists.get("repair") or []:
                # Only a stop kept out of the fills as a repair (far over its class's time): one after
                # contact that took no longer is among the fills already, with its contacts.
                row = _service_row(s) if s.get("only") else None
                if row is not None:
                    b["repair"].append(row)
        for s in lists.get("drive_through") or []:
            v = _num(s.get("loss_s"))
            if v is not None and LANE_RANGE[0] <= v <= LANE_RANGE[1]:
                b["lanes"].append([round(v, 1), SRC.get(s.get("control"), "a")])
    for c in ex.get("cars") or []:
        b = book(c.get("cls"))
        src = SRC.get(c.get("control"), "a")
        first, fuel, tyre = car_stints(c)
        b["stints"]["first"] += [[n, src] for n in first]
        b["stints"]["fuel"] += [[n, src] for n in fuel]
        b["stints"]["tyre"] += [[n, src] for n in tyre]
    out["classes"] = {k: v for k, v in out["classes"].items() if k}
    return out


def _service_row(s: dict) -> list | None:
    y, xe, xf, t = _num(s.get("loss_s")), _num(s.get("ve")), _num(s.get("fill")), s.get("tyres")
    if y is None or (xe is None and xf is None) or t not in (0, 2, 4):
        return None                               # one or three wheels: not a plain change, left out
    return [round(y, 1), None if xe is None else round(xe, 3), None if xf is None else round(xf, 3), int(t),
            1 if s.get("swap") else 0, SRC.get(s.get("control"), "a"), int(s.get("contacts") or 0)]


def car_stints(c: dict) -> tuple[list[int], list[int], list[int]]:
    """One car's stints in a results file (results_xml.extract): ([its first stop's lap], [laps between
    two stops], [laps a set of tyres ran]). A stop under a yellow, a garage visit, a retirement, a
    second visit or a stop that only served a penalty ends no stint that is kept; a set's laps are
    only known between two four-tyre changes (or the start and one) with every stop between them
    known to have kept the tyres."""
    first, fuel, tyre = [], [], []
    prev: int | None = 0
    set_from: int | None = 0
    for s in c.get("stops") or []:
        lap = s.get("lap")
        if not isinstance(lap, int):
            continue
        penalty_only = bool(s.get("penalty")) and not (s.get("fill") or 0) >= NO_FILL and not (s.get("tyres") or 0)
        if s.get("second_visit") or penalty_only:
            continue
        odd = s.get("fcy") or s.get("garage") or s.get("retired") or s.get("then_again")
        if not odd:
            if prev == 0:
                first.append(lap)
            elif prev is not None and lap > prev:
                fuel.append(lap - prev)
        prev = None if (s.get("garage") or s.get("retired")) else lap
        t = s.get("tyres")
        if t is None or s.get("garage"):
            set_from = None                       # not known what it left on
        elif t >= 3:
            if set_from is not None and lap > set_from and not odd:
                tyre.append(lap - set_from)
            set_from = lap
        elif t >= 1:
            set_from = None                       # two tyres: no one age for the set
    return first, fuel, tyre


def live_samples(live: list[dict], checked: dict | None, ex: dict, fuel_ok: bool, game: str = "lmu") -> dict:
    """Stand times from a race's own stops file, checked against the results file (results_xml.check):
    {class key (class_key): [service rows with the stand as the seconds]}. Only a counted service stop with no
    penalty, no yellow, no garage and a reading after the exit (`final_from_exit` false), paired with
    a stop in the file whose fill and tyres the file shows. The fill, the tyres and the swap are the
    file's: seen, never a guess."""
    out: dict = {}
    if not checked or not fuel_ok:
        return out
    stops = {}
    for c in ex.get("cars") or []:
        for s in c.get("stops") or []:
            stops[(str(c.get("number")), s.get("lap"))] = (c, s)
    recs = {(str(r.get("number")), r.get("n"), r.get("lap")): r for r in live or []}
    for row in checked.get("stops") or []:
        rec = recs.get((str(row.get("number")), row.get("n"), row.get("lap")))
        got = stops.get((str(row.get("number")), row.get("file_lap")))
        if rec is None or got is None or not row.get("paired"):
            continue
        c, s = got
        v = rec.get("verdict") or {}
        stand = _num(rec.get("stand_s"))
        if (rec.get("final_from_exit") or rec.get("partial") or rec.get("garage") or rec.get("drive_through")
                or rec.get("fcy") or rec.get("yellow") or rec.get("penalty") or not rec.get("counted", True)
                or v.get("kind") != "service" or v.get("repair") or stand is None or stand < 1.0):
            continue
        if s.get("fcy") or s.get("garage") or s.get("penalty") or s.get("retired") or s.get("contacts"):
            continue
        row_ = _service_row({"loss_s": stand, "ve": s.get("ve"), "fill": s.get("fill"), "tyres": s.get("tyres"),
                             "swap": s.get("swap"), "control": "own" if rec.get("own") else c.get("control")})
        if row_ is not None:
            out.setdefault(class_key(c.get("cls"), game), []).append(row_)
    return out


# -- the figures of one class ------------------------------------------------------------------------

def _fig(v: float, n: int, src: str, se: float | None = None, fitted: bool = False, wide: float | None = None,
         **more) -> dict:
    """A figure as it is kept. `fitted`: the sums drew a line for it, so with no give or take it is
    not sure enough; `wide`: the give or take over which it is not (how_sure)."""
    return {"v": round(v, 1), "n": int(n), "se": None if se is None else round(se, 2), "src": src,
            "sure": how_sure(n, se, v, fitted, wide), "from": "learnt", **more}


def _in_range(name: str, v: float | None) -> bool:
    lo, hi = RANGES[name]
    return v is not None and lo <= v <= hi


def _shown(fit_: tuple, name: str, start: dict, kind: str | None = None) -> dict | None:
    """One fitted figure of one set of stops (`fit_`: source, fit, rows) when it is sure enough to
    use (its give or take against its starting value in `start` and itself: too_wide) and inside
    its sane range (`kind`, else its own name), else None."""
    src, f, _rows = fit_
    v = f["beta"].get(name)
    if v is None or not _in_range(kind or name, v):
        return None
    got = _fig(v, f["count"][name], src, f["se"].get(name), fitted=True, wide=too_wide(start[name], v))
    return got if usable(got) else None


def _stand_base(figs: dict | None, start_base: float) -> float:
    """The base of a stand timed in the box: the learnt one only when live stands gave it, else
    `start_base`. The base from drive-throughs (a track's fixed part less its lane) also holds the
    slowing down and the pulling away: right for splitting a whole stop, too long for a stand."""
    base = (figs or {}).get("base")
    return base["v"] if usable(base) and base.get("how") == "live stands" else start_base


def few_share(n: int) -> float:
    """How much of half the gap to its starting figure goes into the give or take of a tyre time
    kept beside a fixed part on `n` stops a side: all of it up to BESIDE_FEW, then less, stop by
    stop, and nothing from BESIDE_SURE (4 and 6: 1 at four, a half at five, 0 at six)."""
    return max(0.0, min(1.0, (BESIDE_SURE - n) / float(BESIDE_SURE - BESIDE_FEW)))


def _kept_beside(f: dict, name: str, src: str, start: dict, at: str | None = None) -> dict:
    """A fitted tyre time as it is kept beside the fixed part of the group `at` (a track, or STAND
    for the base; see "A whole stop adds up"): the figure the sums worked out, whether it is sure
    enough to show or not. One that is not, on fewer than BESIDE_SURE stops a side, could be one
    slow stop's doing: its give or take is the larger of the fit's own and half the gap
    (BESIDE_GAP_SHARE) between it and the class's starting figure (few_share of that half). Its
    `sure` stays the fit's own word.
    That holds where the stops WITH these tyres are the fewer of that group's own (`few`: "with",
    and with no word for the group). Where its stops WITHOUT are the fewer ("without") the many
    stops with tyres show what such a stop takes there, and it is the stop with none that one slow
    stop could have moved: the tyre time keeps the fit's own give or take and the half gap is kept
    apart as `se_without`, for a stop with no tyres."""
    got = _fig(f["beta"][name], f["count"][name], src, f["se"].get(name), fitted=True,
               wide=too_wide(start[name], f["beta"][name]))
    if not usable(got):
        words = f.get("few")
        words = words.get(name) if isinstance(words, dict) else None
        got["few"] = "without" if isinstance(words, dict) and words.get(at) == "without" else "with"
        more = round(BESIDE_GAP_SHARE * abs(got["v"] - start[name]) * few_share(got["n"]), 2)
        if got["few"] == "without":
            if more > 0.0:
                got["se_without"] = more
        elif more > (got["se"] or 0.0):
            got["se"] = more
    return got


def class_figures(cls: dict) -> dict:
    """The figures of one class from its samples (see the module notes): {"unit" ("energy" or "fuel"),
    "samples": {"ai", "online", "own"}, "sd", "fill", "fuel", "tyres4", "tyres2", "swap", "base",
    "repair" (each a figure {"v", "n", "se", "src", "sure", "from": "learnt"}, or absent when the stops
    cannot show it), "fuel_share", "start", "tracks": {track key: {"fixed": figure, "lane": figure,
    "beside": {"tyres4", "tyres2": the tyre times that fixed part was fitted beside, sure or not; one
    that is not sure also says which side had the fewer of THIS track's stops, "few": "with" or
    "without", and with "without" what that brings to a stop with no tyres, "se_without"}}},
    "base_beside": the same tyre times, kept with a base that live stands gave (its `few` is the
    live stands' own)}."""
    start = {**START, **{k: v for k, v in (cls.get("start") or {}).items() if k in START and _num(v) is not None}}
    rows = [r for t, v in (cls.get("service") or {}).items() for r in ([t] + list(x[:7]) for x in v)]
    # [track, y, xe, xf, tyres, swap, src, contacts]
    with_e = sum(1 for r in rows if r[2] is not None)
    unit = "energy" if rows and with_e >= 0.8 * len(rows) else "fuel"
    xi = 2 if unit == "energy" else 3
    # One stop counts once: a live stand (STAND) is the same stop as its total at the track, so it
    # goes into the fit (and gives the base) but is not a second stop.
    counts = {w: sum(1 for r in rows if r[0] != STAND and SRC_WORDS.get(r[6]) == w) for w in ("ai", "online", "own")}
    out: dict = {"sums": FIGURES_VERSION, "unit": unit, "samples": counts, "start": {**start, "from": (cls.get("start") or {}).get("from", "assumed")},
                 "tracks": {}}
    human = [r for r in rows if r[6] in ("o", "p")]
    ai = [r for r in rows if r[6] == "a"]
    # Online (and own) stops are fitted alone once there are USE_MIN of them (the owner's rule), and
    # the AI's alone behind them: an AI crew does not work at an online crew's pace, so the two are
    # never fitted together then. With fewer online stops, every stop together.
    alone = counts["online"] + counts["own"] >= USE_MIN
    sets = [("online", human), ("ai", ai)] if alone else [("all" if human else "ai", rows)]
    fits = []
    for name, got in sets:
        f = _fit_set(got, xi, start) if len(got) >= FIT_MIN else None
        if f is not None:
            fits.append((name, f, got))
    if not fits:
        return out
    if fits[0][0] == "online" and len(fits) > 1:
        own = {k: _shown(fits[1], k, start) for k in FEATS}              # an AI crew's own figures, kept beside to compare
        out["ai"] = {k: v for k, v in own.items() if v is not None}
    # The fill's time from the first set of stops that can show it: the online ones, else the AI's.
    main = fits[0]
    for fit_ in fits:
        got = _shown(fit_, "fill", start)
        if got is not None:
            out["fill"], main = got, fit_
            break
    # The tyre times only from the first set (the online stops once they stand alone): one they
    # cannot show stays the starting figure, never an AI crew's (10 s against 18 s in the owner's
    # files: 8 s off every online stop).
    for fname in ("tyres4", "tyres2"):
        got = _shown(fits[0], fname, start)
        if got is not None:
            out[fname] = got
    if "tyres2" in out and "tyres4" in out and out["tyres2"]["v"] >= out["tyres4"]["v"]:
        del out["tyres2"]                         # two tyres never take as long as four
    # The tracks' fixed parts, from the set of stops the fill's time came from (a fixed part belongs
    # with the fill time it was fitted beside): a track with TRACK_MIN stops there that fit.
    src, f, _rows = main
    out["sd"] = round(f["sd"], 2)
    # ... and with the tyre times it was fitted beside, shown above or not (a whole stop adds up
    # only with the pair: see the module notes). Only when the tyres come from these same stops
    # (beside an AI fit's fixed part the online stops' own tyre time, or the starting one, stays),
    # never on one stop's word and never one outside its sane range. A tyre time held in the fit is
    # the starting one already. On few stops a side its give or take is widened (_kept_beside), on
    # the side that has the few stops AT THAT TRACK (or among the live stands, for the base): the
    # same tyre time everywhere, each fixed part with its own word for which stop is unsure.
    with_it = [k for k in ("tyres4", "tyres2") if main is fits[0] and k in f["beta"] and f["count"][k] >= BESIDE_MIN
               and _in_range(k, f["beta"][k])]

    def beside_at(group: str) -> dict:
        return {k: _kept_beside(f, k, src, start, group) for k in with_it}

    for t, v in f["fixed"].items():
        n = f["n"].get(t, 0)
        if t == STAND or n < TRACK_MIN or not LANE_RANGE[0] <= v <= LANE_RANGE[1]:
            continue
        # (a fixed part has no starting value: a tenth of itself, and never over FIXED_SE_MAX_S)
        fixed = _fig(v, n, src, f["fse"].get(t), fitted=True, wide=min(FIXED_SE_MAX_S, too_wide(v, v)))
        if usable(fixed):                         # not one fitted beside a fill or tyres that could be anything
            out["tracks"][t] = {"fixed": fixed, **({"beside": beside_at(t)} if with_it else {})}
    # The base: the fixed part of the live stand times; else a track's fixed part less its pit lane as
    # drive-throughs measured it (the middle of the tracks that have both). The live stands' base is
    # a fixed part of this same fit, so it was fitted beside the same tyre times as the tracks' were:
    # they are kept with it too, and a stand with tyres adds up as the whole stop does (View.stand).
    v, n = f["fixed"].get(STAND), f["n"].get(STAND, 0)
    if v is not None and n >= USE_MIN and _in_range("base", v):
        base = _fig(v, n, src, f["fse"].get(STAND), fitted=True, wide=too_wide(start["base"], v), how="live stands")
        if usable(base):
            out["base"] = base
            if with_it:
                out["base_beside"] = beside_at(STAND)
    lanes = {}
    for t, got in (cls.get("lanes") or {}).items():
        vals = [float(x[0]) for x in got if _num(x[0]) is not None]
        best = cluster(vals, LANE_AGREE_S)
        fixed = ((out["tracks"].get(t) or {}).get("fixed") or {}).get("v")
        # Three or more that agree, and they are most of them (a drive-through behind a slow car or
        # with an off costs more, never less); and a lane is never longer than a whole stop's fixed part.
        if len(best) >= 3 and len(best) >= LANE_SHARE * len(vals) and (fixed is None or statistics.median(best) <= fixed):
            lanes[t] = (statistics.median(best), len(best))
    if "base" not in out:
        diffs = [(out["tracks"][t]["fixed"]["v"] - lane, n) for t, (lane, n) in lanes.items() if t in out["tracks"]]
        diffs = [(d, n) for d, n in diffs if _in_range("base", d)]
        if diffs:
            n = sum(n for _, n in diffs)
            v = statistics.median(d for d, _ in diffs)
            spread = statistics.pstdev([d for d, _ in diffs]) if len(diffs) > 1 else None
            out["base"] = _fig(v, n, "drive-throughs", spread, wide=too_wide(start["base"], v), how="drive-throughs",
                               tracks=len(diffs))
    base = out["base"]["v"] if usable(out.get("base")) else None
    for t, row in out["tracks"].items():
        if t in lanes:
            row["lane"] = _fig(lanes[t][0], lanes[t][1], "drive-throughs", None, how="drive-throughs")
        elif base is not None and LANE_RANGE[0] <= row["fixed"]["v"] - base <= LANE_RANGE[1]:
            lane = row["fixed"]["v"] - base
            row["lane"] = _fig(lane, row["fixed"]["n"], row["fixed"]["src"], row["fixed"]["se"],
                               wide=too_wide(lane, lane), how="stops less the base")
    for t, (lane, n) in lanes.items():
        if t not in out["tracks"]:
            out["tracks"][t] = {"lane": _fig(lane, n, "drive-throughs", None, how="drive-throughs")}
    # Fuel as a share of the tank, for the live reading (the fill above is the energy's in a class
    # that has it): a second fit against the fuel that went in.
    if unit == "energy":
        # The fuel's share of a whole fill, from the stops the fill's time came from (an AI field's
        # cars are not the online ones'); every stop when those are too few.
        for got in (main[2], rows):
            both = [r[3] / r[2] for r in got if r[0] != STAND and r[2] and r[3] and r[2] >= 0.3 and r[3] >= 0.1]
            if len(both) >= USE_MIN:
                out["fuel_share"] = round(statistics.median(both), 3)
                break
        # Set by set, the online stops first: their fit against the fuel itself, else (a whole fill
        # of energy is often too little fuel for that) their own energy time over the fuel's share.
        # The AI's only when the online stops give neither.
        for fit_ in fits:
            f2 = _fit_set(fit_[2], 3, start)
            got = None if f2 is None else _shown((fit_[0], f2, fit_[2]), "fill", start, "fuel")
            if got is None and usable(out.get("fill")) and out["fill"]["src"] == fit_[0] and out.get("fuel_share"):
                v = out["fill"]["v"] / out["fuel_share"]
                if _in_range("fuel", v):
                    got = dict(out["fill"], v=round(v, 1), how="the energy's time over the fuel's share")
            if got is not None:
                out["fuel"] = got
                break
    elif "fill" in out:
        out["fuel"] = dict(out["fill"])
    _swap_and_repair(out, cls, fits, xi, start)
    return out


def _fit_set(rows: list, xi: int, start: dict) -> dict | None:
    """The fit of one set of a class's stops: those with fuel going in and no driver swap (a swap
    is alongside the fuel: fitted apart), unless there are too few without."""
    use = [r for r in rows if r[xi] is not None and r[xi] >= NO_FILL]
    plain = [r for r in use if not r[5]]
    if len(plain) >= FIT_MIN:
        use = plain
    return fit([(r[0], r[1], r[xi], r[4]) for r in use], start)


def _expected(out: dict, start: dict, track: str, x: float, tyres: int) -> float | None:
    """The whole stop the figures expect at a track: its fixed part, the fill and the tyres (the
    tyre time that fixed part was fitted beside, where one is kept with it)."""
    row = out["tracks"].get(track) or {}
    fixed = (row.get("fixed") or {}).get("v")
    if fixed is None:
        return None
    beside = row.get("beside") or {}
    val = lambda k: beside[k]["v"] if k in beside else out[k]["v"] if usable(out.get(k)) else start[k]   # noqa: E731
    return fixed + val("fill") * x + (val("tyres4") if tyres == 4 else val("tyres2") if tyres == 2 else 0.0)


def _swap_and_repair(out: dict, cls: dict, fits: list, xi: int, start: dict) -> None:
    sd = out.get("sd") or SCALE_MIN_S
    base = _stand_base(out, start["base"])        # a swap is a stand: never built on the drive-throughs' base
    for src, _f, rows in fits:
        # A swap on a short fill: the stand (over the base, the tyres taken out) is the swap's.
        got = []
        for r in rows:
            if not r[5] or r[xi] is None or not NO_FILL <= r[xi] <= SWAP_FILL_MAX:
                continue
            exp = _expected(out, start, r[0], 0.0, r[4])
            if exp is not None:
                got.append(r[1] - exp)
        best = cluster(got, SWAP_AGREE_S)
        fill_s = (out["fill"]["v"] if usable(out.get("fill")) else start["fill"]) * SWAP_FILL_MAX
        if len(best) >= USE_MIN and statistics.median(best) >= fill_s + 2.0:    # the swap, not the fuel, set the time
            v = base + statistics.median(best)
            if _in_range("swap", v):
                out["swap"] = _fig(v, len(best), src, statistics.pstdev(best) / math.sqrt(len(best)),
                                   wide=too_wide(start["swap"], v), how="alongside the fuel")
                break
    # A repair: what a stop after contact took over its expected time.
    over = []
    by = {"a": 0, "o": 0, "p": 0}
    pool = [[t] + list(x[:7]) for t, v in (cls.get("repair") or {}).items() for x in v]
    pool += [r for _s, _f, rows in fits[:1] for r in rows if r[7]]
    for r in pool:
        if r[xi] is None:
            continue
        exp = _expected(out, start, r[0], r[xi], r[4])
        if exp is not None and r[1] - exp >= max(REPAIR_OVER_S, TRIM_MADS * sd):
            over.append(r[1] - exp)
            by[r[6]] = by.get(r[6], 0) + 1
    if len(over) >= USE_MIN:
        v = statistics.median(over)
        q = statistics.quantiles(over, n=4, method="inclusive")
        if _in_range("repair", v):
            src = "online" if by["o"] + by["p"] >= by["a"] else "ai"
            out["repair"] = _fig(v, len(over), src, None, lo=round(q[0], 1), hi=round(q[2], 1))


# -- the book ---------------------------------------------------------------------------------------

def _empty() -> dict:
    return {"version": FILE_VERSION, "files": {}, "next_id": 1, "backfill": None, "games": {}}


def _figures(cls: dict) -> dict:
    """class_figures, never raising: a class whose stops the sums cannot take gets no figures (today's
    stay) instead of stopping the app's start, a refit or the pass that learnt them."""
    try:
        return class_figures(cls)
    except Exception:                             # noqa: BLE001 - the sums of one class never stop the book
        traceback.print_exc()
        return {"sums": FIGURES_VERSION, "unit": "fuel", "samples": {"ai": 0, "online": 0, "own": 0},
                "start": {**START, "from": "assumed"}, "tracks": {}}


def _whole(v) -> bool:
    """A whole number as the book writes one: never True or False, never 4.0."""
    return type(v) is int


def _service_ok(r) -> bool:
    """A service or a repair row as the book keeps it (_service_row and the file's id), every item of
    its own type: the sums never meet a word where a number belongs."""
    return (isinstance(r, list) and len(r) == 8 and _num(r[0]) is not None
            and all(x is None or _num(x) is not None for x in r[1:3])
            and _whole(r[3]) and r[3] in (0, 2, 4) and _whole(r[4]) and r[4] in (0, 1)
            and isinstance(r[5], str) and r[5] in SRC_WORDS and _whole(r[6]) and _whole(r[7]))


def _lane_ok(r) -> bool:
    """A drive-through's row: [seconds, source, file id]."""
    return (isinstance(r, list) and len(r) == 3 and _num(r[0]) is not None
            and isinstance(r[1], str) and r[1] in SRC_WORDS and _whole(r[2]))


def _stint_ok(r) -> bool:
    """A stint's row: [laps, the race's minutes (0: not known), source, file id]."""
    return (isinstance(r, list) and len(r) == 4 and _whole(r[0]) and _num(r[1]) is not None
            and isinstance(r[2], str) and r[2] in SRC_WORDS and _whole(r[3]))


def _clean_start(start) -> dict | None:
    """A class's starting figures as read from the file: numbers inside their sane range only, and
    whether the game gave them."""
    if not isinstance(start, dict):
        return None
    out: dict = {"from": "game"} if start.get("from") == "game" else {}
    for k in START:
        if _in_range(k, _num(start.get(k))):
            out[k] = start[k]
    return out or None


def _clean_fig(f) -> dict | None:
    """One figure as read from the file, its known parts only; None when one is of the wrong type."""
    if not isinstance(f, dict) or _num(f.get("v")) is None or not _whole(f.get("n")) \
            or f.get("sure") not in SURE or not isinstance(f.get("src"), str):
        return None
    out = {"v": f["v"], "n": f["n"], "se": f.get("se"), "src": f["src"][:40], "sure": f["sure"], "from": "learnt"}
    for k, ok in (("lo", _num), ("hi", _num), ("how", lambda x: x if isinstance(x, str) and len(x) <= 60 else None),
                  ("tracks", lambda x: x if _whole(x) else None), ("se_without", _num),
                  ("few", lambda x: x if isinstance(x, str) and x in ("with", "without") else None)):
        if k in f:
            if ok(f[k]) is None:
                return None
            out[k] = f[k]
    return out if out["se"] is None or _num(out["se"]) is not None else None


def _clean_figures(figs) -> dict | None:
    """A class's figures as read from the file (the file can be edited, and the Engineer reads them
    on every update): the block, its known parts only, when it is from these sums and every part is
    of the right type; else None, and they are worked out again from the stops."""
    if not isinstance(figs, dict) or figs.get("sums") != FIGURES_VERSION or figs.get("unit") not in ("energy", "fuel"):
        return None
    samples, start, tracks, ai = figs.get("samples"), figs.get("start"), figs.get("tracks"), figs.get("ai", {})
    if not (isinstance(samples, dict) and all(_whole(samples.get(w)) for w in SRC_WORDS.values())
            and isinstance(start, dict) and all(_num(start.get(k)) is not None for k in START)
            and isinstance(start.get("from"), str) and isinstance(tracks, dict) and isinstance(ai, dict)):
        return None
    out: dict = {"sums": FIGURES_VERSION, "unit": figs["unit"], "samples": {w: samples[w] for w in SRC_WORDS.values()},
                 "start": {**{k: start[k] for k in START}, "from": start["from"][:20]}, "tracks": {}}
    figs_in = []
    for t, row in tracks.items():
        if not isinstance(row, dict) or not isinstance(row.get("beside", {}), dict):
            return None
        got = out["tracks"][str(t)] = {k: _clean_fig(row[k]) for k in ("fixed", "lane") if k in row}
        figs_in.append(dict(got))
        if "beside" in row:
            got["beside"] = {k: _clean_fig(row["beside"][k]) for k in ("tyres4", "tyres2") if k in row["beside"]}
            figs_in.append(got["beside"])
    if "ai" in figs:
        out["ai"] = {k: _clean_fig(ai[k]) for k in FEATS if k in ai}
        figs_in.append(out["ai"])
    if "base_beside" in figs:
        if not isinstance(figs["base_beside"], dict):
            return None
        out["base_beside"] = {k: _clean_fig(figs["base_beside"][k]) for k in ("tyres4", "tyres2") if k in figs["base_beside"]}
        figs_in.append(out["base_beside"])
    for k in ("fill", "fuel", "tyres4", "tyres2", "swap", "base", "repair"):
        if k in figs:
            out[k] = _clean_fig(figs[k])
            figs_in.append({k: out[k]})
    for k in ("sd", "fuel_share"):
        if k in figs:
            if _num(figs[k]) is None:
                return None
            out[k] = figs[k]
    return None if any(f is None for part in figs_in for f in part.values()) else out


class Book:
    """The stand book on disk and in memory (see the module notes). One writer: every change goes
    through this object, under one lock that is never held over the sums or the disk; the Engineer
    only ever reads a View."""

    def __init__(self, path=None, wall=time.time):
        self.path = Path(path) if path else None
        self.wall = wall
        self.data = _empty()
        self.read_only = False                    # a newer version's file: read, never written
        self.dirty = False                        # owed a save
        self.rev = 0                              # goes up whenever the figures change
        self.note: str | None = None              # what happened to the file at load, in words
        self._serial = 0                          # goes up with every change (_touch): what a save wrote
        self._owed: set = set()                   # (game, class key): figures to work out again (refit)
        self._marks: dict = {}                    # (game, class key) -> its changes so far
        self._fitter: threading.Thread | None = None   # the thread working out the figures owed (_fit_soon)
        self._failed_at: float | None = None      # when a write last failed (SAVE_RETRY_S)
        self._saves = 0                           # the saves begun, and the latest of them moved into
        self._moved = 0                           # ... place: an older text never lands on a newer one
        self._moving = threading.Lock()           # held for the move into place only, by writers only
        try:
            self._load()
        except Exception:                         # noqa: BLE001 - whatever the file holds, the app starts
            traceback.print_exc()
            self.data, self.read_only = _empty(), True
            self.note = "The stand book could not be read: nothing is learnt this run"

    # -- the file ----------------------------------------------------------------------------------
    def _load(self) -> None:
        if self.path is None:
            return
        try:
            with open(self.path, "rb") as f:
                raw = f.read(FILE_MAX_BYTES + 1)
        except FileNotFoundError:
            return
        except Exception:                         # noqa: BLE001 - whatever stops the read
            self.read_only = True                 # cannot be read now: never written over
            self.note = "The stand book could not be read: nothing is learnt this run"
            return
        head = _HEAD.match(raw[:200])
        newer = head is not None and int(head.group(1)) > FILE_VERSION
        try:
            if len(raw) > FILE_MAX_BYTES:
                raise ValueError("too large to be a book")
            data = json.loads(raw.decode("utf-8-sig"))        # (a byte order mark is how Notepad saves)
            if not isinstance(data, dict) or not _whole(data.get("version")):
                raise ValueError("not a book")
            newer = data["version"] > FILE_VERSION
            book = self._clean(data)
            joined = self._join_classes(book)
            for g in book["games"].values():
                for cls in g["classes"].values():
                    if cls["figures"] is None:
                        cls["figures"] = _figures(cls)
        except Exception:                         # noqa: BLE001 - not UTF-8, not JSON, too deep, too large: all damage
            self.data = _empty()
            if newer:
                # A newer version's book this one cannot read: never renamed, moved or written.
                self.read_only = True
                self.note = ("The stand book is from a newer version and could not be read here: "
                             "left alone, nothing is learnt this run")
                return
            # Damaged: put aside (one kept) and a new book begun. Learn from past races fills it again.
            self.note = "The stand book was damaged: put aside, a new one begun"
            try:
                os.replace(self.path, self.path.with_name(BAD_NAME))
            except OSError:
                self.read_only = True
            return
        self.data = book
        if newer:
            self.read_only = True
            self.note = "The stand book is from a newer version: used as it is, not added to"
        elif joined:
            self._touch()                         # the classes under their live names: written at the next save

    @staticmethod
    def _clean(data: dict) -> dict:
        """A book as read, checked (the file can be edited): anything of the wrong shape or with a
        value of the wrong type is dropped, a row at a time; figures are kept only whole
        (_clean_figures), else worked out again by the caller."""
        out = _empty()
        files = data.get("files") if isinstance(data.get("files"), dict) else {}
        for name, f in files.items():
            if isinstance(name, str) and isinstance(f, dict) and _whole(f.get("id")) and 0 < f["id"] < 10 ** 12:
                out["files"][name[:120]] = {"id": f["id"], "size": f.get("size") if _whole(f.get("size")) else None,
                                            "stops": int(_num(f.get("stops")) or 0), "live": bool(f.get("live"))}
        nid = _num(data.get("next_id"))
        out["next_id"] = max([int(nid) if nid is not None and 1 <= nid < 10 ** 12 else 1]
                             + [f["id"] + 1 for f in out["files"].values()])
        bf = data.get("backfill")
        if isinstance(bf, dict) and _num(bf.get("at")) is not None:
            out["backfill"] = {"at": _num(bf["at"]), "files": int(_num(bf.get("files")) or 0),
                               "stops": int(_num(bf.get("stops")) or 0)}
        games = data.get("games") if isinstance(data.get("games"), dict) else {}
        for gname, g in games.items():
            if not isinstance(g, dict):
                continue
            tracks = {str(k): {"name": str(v.get("name") or k)[:80],
                               "also": [x[:80] for x in (v.get("also") if isinstance(v.get("also"), list) else [])
                                        if isinstance(x, str)][:6]}
                      for k, v in (g.get("tracks") or {}).items() if isinstance(v, dict)} \
                if isinstance(g.get("tracks"), dict) else {}
            classes = {}
            for ck, c in (g.get("classes") or {}).items() if isinstance(g.get("classes"), dict) else []:
                if not isinstance(c, dict):
                    continue
                cls = {"name": str(c.get("name") or ck)[:40], "service": {}, "repair": {}, "lanes": {}, "stints": {},
                       "start": _clean_start(c.get("start")), "figures": _clean_figures(c.get("figures"))}
                for part, ok in (("service", _service_ok), ("repair", _service_ok), ("lanes", _lane_ok)):
                    for t, rows in (c.get(part) or {}).items() if isinstance(c.get(part), dict) else []:
                        good = [r for r in rows if ok(r)] if isinstance(rows, list) else []
                        if good:
                            cls[part][str(t)] = good
                for t, kinds in (c.get("stints") or {}).items() if isinstance(c.get("stints"), dict) else []:
                    if isinstance(kinds, dict):
                        cls["stints"][str(t)] = {k: [r for r in v if _stint_ok(r)] for k, v in kinds.items()
                                                 if k in ("first", "fuel", "tyre") and isinstance(v, list)}
                classes[str(ck)] = cls
            out["games"][str(gname)] = {"tracks": tracks, "classes": classes}
        return out

    @staticmethod
    def _join_classes(data: dict) -> bool:
        """Classes filed under a name the live game does not show (a book written before the one-name
        rule kept the results file's "hyper" and "gt3") joined into the live names (class_key): their
        rows together in the order they were learnt, nothing dropped, the figures to be worked out
        again. True when a class moved."""
        moved = False
        for gname, g in data["games"].items():
            out: dict = {}
            for ck, c in g["classes"].items():
                to = class_key(c["name"], gname)
                if to == key(c["name"]):          # a name the game has no other word for: by its key, then
                    to = class_key(ck, gname) or to
                to = to or ck
                if to != ck or to in out:
                    moved = True
                    c["name"], c["figures"] = live_class(c["name"], gname), None
                into = out.setdefault(to, c)
                if into is c:
                    continue
                into["figures"] = None
                for part in ("service", "repair", "lanes"):
                    for t, rows in c[part].items():
                        into[part][t] = sorted(into[part].get(t, []) + rows, key=lambda r: r[-1])
                for t, kinds in c["stints"].items():
                    mine = into["stints"].setdefault(t, {})
                    for k, rows in kinds.items():
                        mine[k] = sorted(mine.get(k, []) + rows, key=lambda r: r[-1])
                if c["start"] and (not into["start"] or (c["start"].get("from") == "game"
                                                         and into["start"].get("from") != "game")):
                    into["start"] = c["start"]
            g["classes"] = out
        return moved

    def _touch(self) -> None:
        """The book changed (called under the lock): it is owed a save."""
        self.dirty = True
        self._serial += 1

    def _to_write(self) -> dict:
        """The book as it goes to the file (called under the lock): figures that are owed a refit
        are not written, so they are never read back as the figures of stops learnt since."""
        games = self.data["games"]
        if self._owed:
            games = {gk: {**g, "classes": {ck: ({**c, "figures": None} if (gk, ck) in self._owed else c)
                                           for ck, c in g["classes"].items()}} for gk, g in games.items()}
        return {**self.data, "games": games, "saved_at": round(self.wall())}

    def save(self, force: bool = False) -> bool:
        """The book written: to a temporary file of its own, then moved into place. False when it
        cannot be (or must not be: a newer version's file). A write that fails leaves the book dirty,
        so the next save tries again, but not within SAVE_RETRY_S unless `force` (the update loop
        asks on every pass while the book is dirty). The text is made under the lock and written
        outside it: a reader never waits on the disk."""
        with _LOCK:
            if self.path is None or self.read_only:
                self.dirty = False
                return False
            if not force and self._failed_at is not None and 0 <= self.wall() - self._failed_at < SAVE_RETRY_S:
                return False
            serial = self._serial
            self._saves += 1
            mine = self._saves
            try:
                text = json.dumps(self._to_write(), separators=(",", ":"))
            except Exception:                     # noqa: BLE001 - a book that cannot be put into words is not written
                traceback.print_exc()
                self._failed_at = self.wall()
                return False
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(text, encoding="utf-8")
            with self._moving:
                if mine < self._moved:
                    tmp.unlink()                  # a later save's text is in place already
                else:
                    os.replace(tmp, self.path)
                    self._moved = mine
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass
            with _LOCK:
                self._failed_at = self.wall()     # still dirty: tried again (antivirus, a sync tool, the indexer)
            return False
        with _LOCK:
            self._failed_at = None
            if self._serial == serial:            # nothing learnt while it was being written
                self.dirty = False
        return True

    def save_if_dirty(self) -> None:
        """The app closing: the last chance to write, whatever failed a moment ago."""
        if self.dirty:
            self.save(force=True)

    # -- learning ----------------------------------------------------------------------------------
    def _game(self, game: str) -> dict:
        return self.data["games"].setdefault(game, {"tracks": {}, "classes": {}})

    def _class(self, game: str, ck: str, name: str | None = None) -> dict:
        cls = self._game(game)["classes"].setdefault(ck, {"name": name or ck, "service": {}, "repair": {}, "lanes": {},
                                                          "stints": {}, "start": None, "figures": None})
        return cls

    def _stale(self, game: str, ck: str) -> None:
        """A class's stops or starting figures changed (called under the lock): its figures are owed
        a refit. The last ones stay until then."""
        self._marks[(game, ck)] = self._marks.get((game, ck), 0) + 1
        self._owed.add((game, ck))

    def knows(self, name: str, size: int | None = None) -> bool:
        """Whether a results file has been learnt from already (by its name, and its size when given)."""
        with _LOCK:
            f = self.data["files"].get(name)
            return f is not None and (size is None or f.get("size") in (None, size))

    def _forget(self, fid: int) -> set:
        """One file's rows taken out again: the (game, class key) of every class that lost one."""
        lost = set()
        for gk, g in self.data["games"].items():
            for ck, cls in g["classes"].items():
                for part in ("service", "repair", "lanes"):
                    for t in list(cls[part]):
                        n = len(cls[part][t])
                        cls[part][t] = [r for r in cls[part][t] if r[-1] != fid]
                        if len(cls[part][t]) != n:
                            lost.add((gk, ck))
                        if not cls[part][t]:
                            del cls[part][t]
                for t in list(cls["stints"]):
                    for k in list(cls["stints"][t]):
                        cls["stints"][t][k] = [r for r in cls["stints"][t][k] if r[-1] != fid]
        return lost

    def learn(self, name: str, size: int | None, parsed: dict, ex: dict, *, sm: dict | None = None,
              stands: dict | None = None, live: bool = False, game: str = "lmu", refit: bool = True) -> int:
        """One results file learnt from: its stops kept as samples (file_samples), with the stand times
        of the race's own stops file when it was a live race (`stands`, live_samples). A file already
        learnt from is skipped, unless this is the live check of that race (`live`: its samples are
        replaced, never added twice). Returns the stops learnt from (0: skipped, or none usable): a
        stop with a stand time is one stop, counted by its total."""
        if self.read_only or not name:
            return 0
        got = file_samples(parsed, ex, sm, game)
        with _LOCK:
            old = self.data["files"].get(name)
            if old is not None:
                if not live and old.get("size") in (None, size):
                    return 0
                for at in self._forget(old["id"]):
                    self._stale(*at)
                fid = old["id"]
            else:
                fid = self.data["next_id"]
                self.data["next_id"] = fid + 1
            g = self._game(game)
            t = got["track"]
            count = 0
            if t:
                tr = g["tracks"].setdefault(t, {"name": got["name"] or t, "also": []})
                for x in got["also"]:
                    if x not in tr["also"] and len(tr["also"]) < 6:
                        tr["also"].append(x)
            minutes = int(round(got["minutes"])) if got["minutes"] else 0
            for ck, c in got["classes"].items():
                cls = self._class(game, ck, c["name"])
                if t:
                    for part in ("service", "repair"):
                        if c[part]:
                            cls[part].setdefault(t, []).extend(r + [fid] for r in c[part])
                    count += len(c["service"])
                    if c["lanes"]:
                        cls["lanes"].setdefault(t, []).extend(r + [fid] for r in c["lanes"])
                        del cls["lanes"][t][:-LANES_KEEP]
                    for k, rows in c["stints"].items():
                        if rows:
                            lst = cls["stints"].setdefault(t, {}).setdefault(k, [])
                            lst.extend([n, minutes, src, fid] for n, src in rows)
                            del lst[:-STINTS_KEEP]
                    self._trim(cls, t)
                self._stale(game, ck)
            for ck, rows in (stands or {}).items():
                if rows:
                    ck = class_key(ck, game)
                    cls = self._class(game, ck)
                    cls["service"].setdefault(STAND, []).extend(r + [fid] for r in rows)
                    self._trim(cls, STAND)
                    self._stale(game, ck)             # the same stops timed in the box: not counted again
            self.data["files"][name] = {"id": fid, "size": size, "stops": count, "live": bool(live)}
            self._touch()
        if refit:
            self.refit()                          # (outside the lock: the sums are never done under it)
        return count

    @staticmethod
    def _trim(cls: dict, t: str) -> None:
        """The latest SAMPLES_KEEP per kind of crew (AI, online and own together) at one track."""
        for part in ("service", "repair"):
            rows = cls[part].get(t)
            if not rows or len(rows) <= SAMPLES_KEEP:
                continue
            keep: list = []
            for human in (True, False):
                got = [r for r in rows if (r[5] in ("o", "p")) == human]
                keep += got[-SAMPLES_KEEP:]
            ids = {id(r) for r in keep}
            cls[part][t] = [r for r in rows if id(r) in ids]

    def _at(self, at: tuple) -> dict | None:
        return ((self.data["games"].get(at[0]) or {}).get("classes") or {}).get(at[1])

    def refit(self) -> None:
        """The figures worked out again for every class whose stops (or starting figures) changed,
        in the caller's thread but outside the lock: a class's stops are copied under it, the sums
        done on the copy, and the figures stored under it, unless the class changed meanwhile. Then
        it goes round again (REFIT_ROUNDS at most; what is still owed waits for the next refit)."""
        for _ in range(REFIT_ROUNDS):
            jobs = []
            with _LOCK:
                for at in sorted(self._owed):
                    cls = self._at(at)
                    if cls is None:
                        self._owed.discard(at)
                        continue
                    # The rows themselves are never changed once kept, so the lists are copy enough.
                    jobs.append((at, self._marks.get(at, 0),
                                 {"start": dict(cls["start"]) if cls.get("start") else None,
                                  **{part: {t: list(v) for t, v in cls[part].items()}
                                     for part in ("service", "repair", "lanes")}}))
            if not jobs:
                return
            done = [(at, mark, _figures(copy)) for at, mark, copy in jobs]
            again = changed = False
            with _LOCK:
                for at, mark, figs in done:
                    cls = self._at(at)
                    if cls is None or at not in self._owed:
                        continue                  # gone, or another refit got there first
                    if self._marks.get(at, 0) != mark:
                        again = True              # learnt from while the sums were done: not these figures
                        continue
                    cls["figures"] = figs
                    self._owed.discard(at)
                    changed = True
                if changed:
                    self.rev += 1
                    self._touch()
            if not again:
                return

    def _fit_soon(self) -> None:
        """The figures owed worked out on a thread of their own, never in the caller's (the update
        loop gives the game's own figures and takes its views). One at a time. At normal priority:
        a low-priority thread holding the interpreter while the game has every core would hold the
        update loop up with it."""
        with _LOCK:
            if not self._owed or self._fitter is not None:
                return
            self._fitter = threading.Thread(target=self._fit_owed, name="stand-book-fit", daemon=True)
            self._fitter.start()

    def _fit_owed(self) -> None:
        rounds = 0
        while True:
            try:
                self.refit()
            except Exception:                     # noqa: BLE001 - never a thread dying with the book half asked
                traceback.print_exc()
                rounds = REFIT_ROUNDS
            rounds += 1
            with _LOCK:
                # Asked again while it worked (a class seeded after its copy was taken): once more.
                if not self._owed or rounds >= REFIT_ROUNDS:
                    self._fitter = None
                    return

    def seed(self, game: str | None, cls_name: str | None, model: dict | None) -> bool:
        """The starting figures of a class from the game's own pit timing (a stopwatch.PitModel.shown
        whose figures came from the game): what a figure the stops cannot show is held at. True when
        they changed (saved with the next save). Called from the update loop, so nothing is worked
        out here: the figures follow on a thread of their own (_fit_soon; `rev` goes up when they
        are in), and the last ones stay until then. The class is the one the book already has for
        that name (_class_for), a new one only when it has none."""
        if self.read_only or game != "lmu" or not cls_name or not isinstance(model, dict) or model.get("from") != "game":
            return False
        start = {"from": "game"}
        for k, src in (("base", "base_s"), ("tyres4", "tyres4_s"), ("swap", "swap_s")):
            v = _num(model.get(src))
            if v is not None and _in_range(k, v):
                start[k] = round(v, 1)
        v = _num(model.get("energy_tank_s")) or _num(model.get("fuel_tank_s"))
        if v is not None and _in_range("fill", v):
            start["fill"] = round(v, 1)
        with _LOCK:
            ck = _class_key_for(self._game(game)["classes"], cls_name, game) or class_key(cls_name, game)
            if not ck:
                return False
            cls = self._class(game, ck, live_class(cls_name, game))
            if cls.get("start") == start:
                return False
            cls["start"] = start
            self._stale(game, ck)
            self._touch()
        self._fit_soon()
        return True

    def done_backfill(self, files: int, stops: int) -> None:
        with _LOCK:
            self.data["backfill"] = {"at": round(self.wall()), "files": int(files), "stops": int(stops)}
            self._touch()

    # -- reading -----------------------------------------------------------------------------------
    def totals(self) -> dict:
        """The book in short, for the Setup page and the start window: files read, stops kept, classes."""
        with _LOCK:
            classes = {}
            for g in self.data["games"].values():
                for cls in g["classes"].values():
                    n = sum(len(v) for t, v in cls["service"].items() if t != STAND)     # a stand is not a second stop
                    if n:
                        classes[cls["name"]] = n
            return {"files": len(self.data["files"]), "stops": sum(classes.values()), "classes": classes,
                    "backfill": self.data.get("backfill"), "read_only": self.read_only, "note": self.note,
                    "rev": self.rev}

    def view(self, game: str | None, track: str | None) -> "View | None":
        """A frozen copy of the figures for one game and track (None when the book has none for the
        game): what the Engineer reads for a whole session. A copy and nothing more (the update loop
        takes it): a class whose figures are owed a refit is given its last ones (none, for a class
        new to the book), and they are worked out on a thread of their own if nobody is at it; `rev`
        goes up when they are in."""
        with _LOCK:
            g = self.data["games"].get(game or "")
            if not g:
                return None
            tk = self.track_key(game, track)
            classes = {}
            for ck, cls in g["classes"].items():
                classes[ck] = {"name": cls["name"], "figures": json.loads(json.dumps(cls.get("figures"))),
                               "stints": json.loads(json.dumps(cls["stints"].get(tk) or {})) if tk else {}}
            got = View(game, tk, (g["tracks"].get(tk) or {}).get("name") if tk else None, classes, self.rev)
            owed = bool(self._owed)
        if owed:
            self._fit_soon()
        return got

    def track_key(self, game: str | None, track: str | None) -> str | None:
        """The book's key for a live track name: its venue, or a layout's name kept with it."""
        k = key(track)
        tracks = (self.data["games"].get(game or "") or {}).get("tracks") or {}
        if not k:
            return None
        if k in tracks:
            return k
        for tk, t in tracks.items():
            if any(key(x) == k for x in t.get("also") or []):
                return tk
        return k


def tyre_times(folder, game: str | None, cls: str | None) -> dict | None:
    """The tyre times learnt for a class, for the Race Day Brief's plans before the race (raceday's
    `tyre_times`): {"tyres2_s": two tyres, "tyres4_s": four tyres or None, "n": the stops that carry
    the two-tyre time}, each only when it is sure enough to use (usable). None when there is no
    two-tyre time: no book, no class, or not enough stops with two tyres.

    Read only: the stand book in `folder` (the logs folder: BOOK_NAME) is read and checked as Book
    reads it, and nothing is ever written, renamed or put aside, whatever the file holds (the app
    that keeps it may be running). Class-wide, as the crews' timings are. Never raises."""
    try:
        path = Path(folder) / BOOK_NAME
        with open(path, "rb") as f:
            raw = f.read(FILE_MAX_BYTES + 1)
        if len(raw) > FILE_MAX_BYTES:
            return None
        data = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(data, dict) or not _whole(data.get("version")):
            return None
        book = Book._clean(data)
        Book._join_classes(book)
        classes = (book["games"].get(game or "") or {}).get("classes") or {}
        got = _class_for(classes, cls, game)
        if got is None:
            return None
        figs = got["figures"] if got.get("figures") is not None else _figures(got)
        two, four = (figs or {}).get("tyres2"), (figs or {}).get("tyres4")
        if not usable(two):
            return None
        return {"tyres2_s": float(two["v"]), "tyres4_s": float(four["v"]) if usable(four) else None,
                "n": two.get("n") if _whole(two.get("n")) else None}
    except Exception:                             # noqa: BLE001 - whatever the file holds, the plans go on without it
        return None


def _class_key_for(classes: dict, cls: str | None, game: str | None = "lmu") -> str | None:
    """The key of the book's class for a class name: the one filed under its live name (class_key),
    else the one whose own key comes to that name, else the one name that holds the other."""
    k = class_key(cls, game)
    if not k:
        return None
    if k in classes:
        return k
    for got in ([ck for ck in classes if class_key(ck, game) == k],
                [ck for ck in classes if ck and (ck.startswith(k) or k.startswith(ck))]):
        if got:
            return got[0] if len(got) == 1 else None
    return None


def _class_for(classes: dict, cls: str | None, game: str | None = "lmu") -> dict | None:
    """The book's class for a class name (_class_key_for), or None."""
    ck = _class_key_for(classes, cls, game)
    return None if ck is None else classes[ck]


class View:
    """The learnt figures for one game and track, as they were when the session began (see the module
    notes). Nothing in it changes."""

    def __init__(self, game: str, track: str | None, track_name: str | None, classes: dict, rev: int = 0):
        self.game, self.track, self.track_name, self.rev = game, track, track_name, rev
        self._classes = classes
        self._stints: dict = {}                   # (class, race minutes) -> stint(): worked out once

    def figures(self, cls: str | None) -> dict | None:
        got = _class_for(self._classes, cls, self.game)
        return got["figures"] if got else None

    def part(self, cls: str | None, name: str) -> dict | None:
        """One learnt figure of a class when it is sure enough to use, else None."""
        f = (self.figures(cls) or {}).get(name)
        return f if usable(f) else None

    def model(self, cls: str | None, today: PitModel, keep_game: bool = True) -> PitModel:
        """Today's pit model for a class (stopwatch.PitModel: the game's own timing for the player's
        class, else assumed) with the learnt figures that are sure enough put in: the fuel's time for
        a whole tank, four tyres, two tyres, the base, a swap. `keep_game`: figures the game itself
        gave (today.source "game"), or a practice data run measured for this car here (today.source
        "book": the car book, datarun.CarBook), stay, and only what neither gives (two tyres) is added.
        Each learnt figure is named in the model's `parts` (figure, "learnt", stops, source)."""
        if today.concurrent or not self.figures(cls):
            return today
        parts = list(today.parts)
        change: dict = {}

        def put(field: str, name: str, show: str) -> None:
            f = self.part(cls, name)
            if f is not None:
                change[field] = f["v"]
                parts.append((show, "learnt", f["n"], f["src"]))

        put("tyres2_s", "tyres2", "tyres2")
        if not (keep_game and today.source in ("game", "book")):
            put("fuel_tank_s", "fuel", "fuel")
            if "fuel_tank_s" in change:
                change["energy_tank_s"] = None    # the fuel's share of the tank times the stand (as the live reading)
            put("tyres4_s", "tyres4", "tyres4")
            # The base of a stand timed in the box only from stands timed in the box (the one from
            # drive-throughs also holds the slowing down and the pulling away: right for a whole
            # stop, View.total, not for a stand).
            if ((self.figures(cls) or {}).get("base") or {}).get("how") == "live stands":
                put("base_s", "base", "base")
            put("swap_s", "swap", "swap")
            if "fuel_tank_s" in change or "tyres4_s" in change:
                change["source"] = "learnt"
        t2, t4 = change.get("tyres2_s"), change.get("tyres4_s", today.tyres4_s)
        if t2 is not None and t2 >= t4:
            change.pop("tyres2_s")
            parts = [p for p in parts if p[0] != "tyres2"]
        return replace(today, **change, parts=tuple(parts)) if change else today

    def _val(self, cls: str | None, name: str) -> tuple[float, bool]:
        f = self.part(cls, name)
        if f is not None:
            return f["v"], True
        start = (self.figures(cls) or {}).get("start") or START
        return float(start.get(name, START[name])), False

    def _base(self, cls: str | None, base_s: float | None = None) -> float:
        """The base of a stand for the class (_stand_base): the one live stands gave, else `base_s`
        (today's), else the class's starting figure."""
        figs = self.figures(cls)
        start = (figs or {}).get("start") or START
        return _stand_base(figs, float(start.get("base", START["base"])) if base_s is None else base_s)

    def service(self, cls: str | None, fill: float | None, tyres: int = 0, swap: bool = False) -> tuple[float, float, int] | None:
        """The stand a service is expected to take, over the base (seconds, give or take, stops that
        carry it): a fill (0 to 1 of a whole fill: energy where the class has it), four or two tyres,
        a swap alongside the fuel. None unless the fill's time is learnt. Where live stands gave the
        base, the tyres take the time that base was fitted beside (as total() does with a track's
        fixed part), so the base and this service together are what such stands took."""
        return self._service(cls, fill, tyres, swap, self._stand_beside(cls))

    def _stand_beside(self, cls: str | None):
        """The tyre times the base of a stand was fitted beside, where live stands gave the base
        that is used (_stand_base); None with any other base: nothing was fitted beside that one."""
        figs = self.figures(cls) or {}
        base = figs.get("base")
        return figs.get("base_beside") if usable(base) and base.get("how") == "live stands" else None

    def _service(self, cls: str | None, fill: float | None, tyres: int, swap: bool, beside) -> tuple[float, float, int] | None:
        """The service with the tyre times a fixed part was fitted beside (`beside`: a track's, from
        total(), or the base's, from service(): the two only add up together) in place of the
        class's own. One that is not sure enough to show on its own brings its give or take with
        it: to a stop with those tyres, or, where the stops without tyres were the fewer, to a stop
        with none (`se_without`). The four is never changed here. Against a four that is learnt
        (kept beside, else the class's own) two tyres take their own time (kept beside, else the
        class's own) only while it is the shorter, else TWO_OF_FOUR of that four, so two never
        take longer than a learnt four. Against a four that is only the starting figure the stops
        beat the assumption: two tyres keep their own time and give or take, even where that is
        longer than the assumed four."""
        rate = self.part(cls, "fill")
        figs = self.figures(cls)
        if rate is None or figs is None:
            return None
        fill = 1.0 if fill is None else max(0.0, min(1.0, fill))
        t = rate["v"] * fill
        if swap:
            # The swap is a whole stand: over the base it was built on (the same one, _stand_base).
            t = max(t, self._val(cls, "swap")[0] - self._base(cls))
        give = max(float(figs.get("sd") or 2.0), 1.0)
        name = "tyres4" if tyres >= 3 else "tyres2" if tyres >= 1 else None

        def kept(k: str) -> tuple[float, float, float] | None:
            """The tyre time kept beside under `k`: (seconds, the give or take it brings to a stop
            with those tyres, and to a stop with none: neither when the class shows that figure
            itself). None with none kept, or one of the wrong shape."""
            with_ = beside.get(k) if isinstance(beside, dict) else None
            if not isinstance(with_, dict) or _num(with_.get("v")) is None:
                return None
            if self.part(cls, k) is not None:
                return float(with_["v"]), 0.0, 0.0
            return float(with_["v"]), _num(with_.get("se")) or 0.0, _num(with_.get("se_without")) or 0.0

        four, two = kept("tyres4"), kept("tyres2")
        if name is None:
            # No tyres: where the stops without tyres were the few, this is the stop they leave unsure.
            return t, math.hypot(give, max([abs(x[2]) for x in (four, two) if x is not None] + [0.0])), rate["n"]
        # The four this view uses: the one kept beside, else the class's own, else the starting one.
        # Only the first two are learnt from stops.
        learnt = four is not None or self.part(cls, "tyres4") is not None
        if four is None:
            four = (self._val(cls, "tyres4")[0], 0.0, 0.0)
        if two is None:
            own = self.part(cls, "tyres2")
            two = (own["v"], 0.0, 0.0) if own is not None else None
        if two is not None and not learnt:
            # A two-tyre time the stops gave against a four that is only assumed (18 s, or the
            # game's own): the stops beat the assumption. Two tyres keep their own time and give or
            # take (an online crew at 24 s for four took 19.5 s for two: 0.45 of the starting 18 was
            # 11.4 s short every time). The four is left as it is: a track's fixed part was fitted
            # with the four held at that starting figure, so the two together are what its
            # four-tyre stops took (raising the four made such a stop 6 s too long), and four tyres
            # or none is all the Engineer asks for. Two may then read longer than an assumed four.
            pass
        elif two is None or two[0] >= four[0]:
            # None of its own, or one that is not shorter than a four the stops gave (two slow
            # stops that agree): a share of the four this call uses, never of another (8.1 s of the
            # starting 18 beside a kept four of 6 s was longer than four). A stop with two tyres is
            # part a stop with them and part one without.
            two = (TWO_OF_FOUR * four[0], math.hypot(TWO_OF_FOUR * four[1], (1.0 - TWO_OF_FOUR) * four[2]))
        part = four if name == "tyres4" else two
        return t + part[0], math.hypot(give, part[1]), rate["n"]

    def stand(self, cls: str | None, fill: float | None, tyres: int = 0, swap: bool = False,
              base_s: float | None = None) -> tuple[float, float, int] | None:
        """The whole expected stand: the base (learnt from live stands, else `base_s`, today's) and
        the service. Never the base from drive-throughs (as View.model: that one is a whole stop's).
        With the live stands' base the tyres take the time that base was fitted beside (service()),
        so this track's pit lane as its stops less that base, and the stand, are the whole stop
        (total()) to the tenth."""
        got = self.service(cls, fill, tyres, swap)
        if got is None:
            return None
        return self._base(cls, base_s) + got[0], got[1], got[2]

    def total(self, cls: str | None, fill: float | None, tyres: int = 0, swap: bool = False) -> tuple[float, float, int] | None:
        """The whole stop at this track (the pit lane and the stand together): its fixed part here and
        the service, with the tyre time that fixed part was fitted beside where one is kept with it
        (so a stop with tyres is what such stops took here, even while the tyres' own time is not
        sure enough to show). None unless this track has its own figure (TRACK_MIN stops) and the
        fill's time is learnt."""
        here = ((self.figures(cls) or {}).get("tracks") or {}).get(self.track or "") or {}
        fixed = here.get("fixed")
        got = self._service(cls, fill, tyres, swap, here.get("beside"))
        if got is None or not usable(fixed):
            return None
        return fixed["v"] + got[0], math.hypot(got[1], fixed.get("se") or 0.0), fixed["n"]

    def lane(self, cls: str | None) -> dict | None:
        """The pit lane's own loss at this track for the class, when it is known apart from the stand
        (drive-throughs, or stops less a base that live stands or drive-throughs gave)."""
        lane = (((self.figures(cls) or {}).get("tracks") or {}).get(self.track or "") or {}).get("lane")
        return lane if usable(lane) or (lane and lane.get("n", 0) >= 3 and lane.get("how") == "drive-throughs") else None

    def stint(self, cls: str | None, race_min: float | None = None) -> dict | None:
        """Stint lengths at this track for the class: {"first", "fuel", "tyre": {"laps" (the middle),
        "lo", "hi" (the 10th and 90th), "n", "like" (only races of a like length counted)}}. Races
        within RACE_LIKE of `race_min` when there are USE_MIN of them, else every race here."""
        ck = (key(cls), None if not race_min else round(race_min))
        if ck not in self._stints:
            self._stints[ck] = self._stint(cls, race_min)
        return self._stints[ck]

    def _stint(self, cls: str | None, race_min: float | None) -> dict | None:
        got = _class_for(self._classes, cls, self.game)
        if not got or not got.get("stints"):
            return None
        out = {}
        for k in ("first", "fuel", "tyre"):
            rows = got["stints"].get(k) or []
            like = [r for r in rows if race_min and r[1] and abs(r[1] - race_min) <= RACE_LIKE * race_min]
            use, is_like = (like, True) if len(like) >= USE_MIN else (rows, False)
            # Online and own once there are USE_MIN of them (an AI field stops by its own rules).
            human = [r for r in use if r[2] in ("o", "p")]
            use = human if len(human) >= USE_MIN else use
            if len(use) < USE_MIN:
                continue
            laps = sorted(r[0] for r in use)
            out[k] = {"laps": statistics.median_low(laps), "lo": laps[int(round(0.1 * (len(laps) - 1)))],
                      "hi": laps[int(round(0.9 * (len(laps) - 1)))], "n": len(laps), "like": is_like}
        return out or None

    def summary(self, classes=None, race_min: float | None = None) -> dict:
        """For state["stops"]["learnt"]: per class (those in `classes`, else all with figures) each
        figure with where it came from, the stops that carry it and how sure; this track's fixed part
        and pit lane; the stint lengths here. No names."""
        out = {}
        names = list(classes) if classes is not None else [c["name"] for c in self._classes.values()]
        for name in names:
            figs = self.figures(name)
            if not figs:
                continue
            row = {"unit": figs.get("unit"), "samples": figs.get("samples"), "sd": figs.get("sd"),
                   "fuel_share": figs.get("fuel_share")}
            for k in ("fill", "fuel", "tyres4", "tyres2", "swap", "base", "repair"):
                f = figs.get(k)
                row[k] = None if not f else {kk: f.get(kk) for kk in ("v", "n", "se", "src", "sure", "how", "lo", "hi")
                                             if f.get(kk) is not None} | {"used": usable(f)}
            # An AI crew's own figures, to compare (never used once the online ones stand alone).
            row["ai"] = {k: {"v": f["v"], "n": f["n"]} for k, f in (figs.get("ai") or {}).items()} or None
            here = (figs.get("tracks") or {}).get(self.track or "") or {}
            row["track"] = {k: ({kk: v.get(kk) for kk in ("v", "n", "se", "src", "sure", "how") if v.get(kk) is not None}
                                | {"used": usable(v)}) for k, v in here.items() if k in ("fixed", "lane")} or None
            full = self.stand(name, 1.0)
            row["full_fill_s"] = None if full is None else round(full[0], 1)
            row["stints"] = self.stint(name, race_min)
            out[name] = row
        return {"track": self.track_name, "rev": self.rev, "classes": out}


# -- a rival's next service ------------------------------------------------------------------------

def next_service(*, laps_after: float | None, stint_laps: float | None, tyre_age: int | None,
                 tyre_stint: float | None, changed_last: bool | None, swapped: bool) -> tuple[float, int, bool, bool]:
    """What a car's next stop is likely to be (the plan's rule): (the fill as a share of a whole one,
    tyres 4 or 0, a swap, whether the tyres are sure). Fuel to the finish or a full tank; four tyres
    when its set will have run about the laps a set runs here (`tyre_stint`), else, with no such
    figure, when it changed them at its last stop or has not stopped yet (not sure); a swap when it
    has swapped before."""
    fill = 1.0
    if laps_after is not None and stint_laps and stint_laps > 0:
        fill = max(0.0, min(1.0, laps_after / stint_laps))
    if tyre_stint and tyre_age is not None:
        return fill, (4 if tyre_age >= 0.8 * tyre_stint else 0), swapped, abs(tyre_age - 0.8 * tyre_stint) >= 2
    return fill, (0 if changed_last is False else 4), swapped, False


def stops_left(laps_left: float | None, since_stop: float | None, stint: float | None,
               lo: float | None = None, hi: float | None = None) -> dict | None:
    """Stops still to make: ceil((laps left - laps still on the tank) / stint length), with the range
    the shortest and longest stints give. None when a figure is missing."""
    if laps_left is None or stint is None or stint <= 0 or since_stop is None:
        return None

    def count(length: float) -> int:
        on_tank = max(0.0, length - since_stop)
        return max(0, math.ceil((laps_left - on_tank) / length - 1e-9))

    n = count(stint)
    a, b = count(hi if hi and hi > 0 else stint), count(lo if lo and lo > 0 else stint)
    return {"n": n, "lo": min(a, b, n), "hi": max(a, b, n), "est": True}


# -- the block for Claude and Ask Bernie ---------------------------------------------------------------

def _f(view: View, cls: str | None, name: str) -> list | None:
    f = view.part(cls, name)
    return None if f is None else [f["v"], f["n"], f["src"]]


def prompt_block(view: "View | None", cls: str | None, stops: dict | None, cars: list[dict] | None,
                 targets=(), race_min: float | None = None, cap: int = PROMPT_CAP) -> dict | None:
    """A short block for Claude and Ask Bernie (strategist.SYSTEM, bernie.SYSTEM): the learnt pit times
    of the player's class at this track, each as [seconds, stops that carry it, where from], and the
    stops so far of the class cars around the player (PROMPT_CARS either side, and the undercut and
    cover targets). The base (`base_s`, "the fixed part of a stand") only when live stands gave it:
    the one from drive-throughs is a whole stop's, not a stand's, and is left out. Car numbers only,
    never a name. Never more than `cap` bytes as it is sent (the
    strategist writes the question with json.dumps(..., sort_keys=True): a space after every comma
    and colon), with PROMPT_ROOM to spare: cars are dropped from the far ends until it fits. None
    with nothing to say.

    `stops`: state["stops"]; `cars`: the class's cars in order, each {"id", "number", "player"}."""
    pit = None
    if view is not None and view.figures(cls):
        live_base = (view.part(cls, "base") or {}).get("how") == "live stands"
        pit = {"fill_s": _f(view, cls, "fill"), "tyres4_s": _f(view, cls, "tyres4"),
               "tyres2_s": _f(view, cls, "tyres2"), "base_s": _f(view, cls, "base") if live_base else None,
               "swap_s": _f(view, cls, "swap"), "repair_s": _f(view, cls, "repair")}
        full = view.stand(cls, 1.0)
        if full is not None:
            pit["full_fill_stand_s"] = round(full[0], 1)
        here = ((view.figures(cls).get("tracks") or {}).get(view.track or "") or {})
        if usable(here.get("fixed")):
            pit["lane_plus_base_s"] = [here["fixed"]["v"], here["fixed"]["n"], here["fixed"]["src"]]
        lane = view.lane(cls)
        if lane:
            pit["lane_s"] = [lane["v"], lane["n"], lane.get("how")]
        st = view.stint(cls, race_min) or {}
        for k, name in (("first", "first_stop_lap"), ("fuel", "fuel_stint_laps"), ("tyre", "tyre_stint_laps")):
            if k in st:
                pit[name] = [st[k]["laps"], st[k]["lo"], st[k]["hi"], st[k]["n"]]
        pit = {k: v for k, v in pit.items() if v is not None} or None
    rows = []
    by = (stops or {}).get("cars") or {}
    order = list(cars or [])
    me = next((i for i, c in enumerate(order) if c.get("player")), None)
    want = set(targets or ())
    for i, c in enumerate(order):
        near = me is not None and abs(i - me) <= PROMPT_CARS
        if c.get("player") or not (near or c.get("id") in want):
            continue
        s = by.get(str(c.get("id"))) or {}
        last = s.get("last") or {}
        row = {"n": str(c.get("number"))[:4], "d": None if me is None else i - me, "st": s.get("stops")}
        if last:
            row["l"] = last.get("lap")
            row["s"] = last.get("stand_s")
            row["w"] = _what(last)
        if s.get("in_pit"):
            row["pit"] = 1
        left = s.get("stops_left")
        if left:
            row["left"] = [left.get("n"), left.get("lo"), left.get("hi")]
        if c.get("id") in want:
            row["t"] = 1
        rows.append({k: v for k, v in row.items() if v is not None})
    if not pit and not rows:
        return None
    out = {"cls": cls, "pit": pit, "fuel_visible": (stops or {}).get("fuel_visible"), "cars": rows}
    out = {k: v for k, v in out.items() if v is not None}
    while sent_size(out) > cap - PROMPT_ROOM:
        if out.get("cars"):
            # The car furthest from the player goes first (a target last).
            far = max(range(len(out["cars"])), key=lambda j: (not out["cars"][j].get("t"), abs(out["cars"][j].get("d") or 0)))
            out["cars"] = out["cars"][:far] + out["cars"][far + 1:]
        elif out.get("pit") and len(out["pit"]) > 1:
            out["pit"].pop(next(reversed(out["pit"])))
        else:
            return None
    return out


def sent_size(block) -> int:
    """The bytes a block takes in a question to Claude, measured as the strategist writes it
    (strategist.py: json.dumps(payload, sort_keys=True, default=str), its own separators)."""
    return len(json.dumps(block, sort_keys=True, default=str).encode("utf-8"))


def _what(last: dict) -> str:
    """A stop in a few letters: F fuel (with the share), T4 / T2 tyres, K kept, T? not known, D driver,
    R repair, P penalty; a "?" after what is a guess."""
    if last.get("drive_through"):
        return "DT"
    if last.get("garage"):
        return "G"
    out = []
    fuel = _num(last.get("fuel"))
    if fuel is not None and fuel >= NO_FILL:
        out.append(f"F{round(fuel * 100)}" + ("" if last.get("fuel_how") == "seen" else "?"))
    t = last.get("tyres")
    q = "" if last.get("tyres_how") == "seen" else "?"
    out.append("T?" if t is None else "K" + q if t == 0 else f"T{t}{q}")
    if last.get("swap"):
        out.append("D")
    if last.get("repair"):
        out.append("R" + ("" if last.get("repair") == "seen" else "?"))
    if last.get("penalty"):
        out.append("P")
    return " ".join(out)


# -- learn from past races -----------------------------------------------------------------------------

class Backfill:
    """Learn from past races: the results files already on this PC read once each, read only, one at
    a time in a background thread at low priority, only while no game runs and no session is live
    (`gate()`, `busy()`; a game starting stops it at the next file, and it carries on later from
    where it stopped: a file learnt from is never read again). `folder()`: the Results folder
    (results_xml.Watcher.folder), or None. The path is never kept or shown. One pass at a time,
    whoever begins it (start() from the button or the first run, run() in the caller's thread):
    a second is told one is under way and changes nothing, also when both begin in the same
    instant."""

    def __init__(self, book: Book, folder, *, gate=None, busy=None, wall=time.time, on_done=None, pause_s: float = 0.0):
        self.book = book
        self.folder = folder
        self.gate = gate or (lambda: False)
        self.busy = busy or (lambda: False)
        self.wall = wall
        self.on_done = on_done
        self.pause_s = pause_s
        self.first_after_s = FIRST_RUN_AFTER_S
        self.lock = threading.Lock()
        self._running = threading.Lock()          # held by the pass under way, for the whole of it; never waited on
        # Held for a moment only, never while a file is read or the sums are done: by start() over its
        # look for a pass, its counts from nought and its new thread, and by a pass as it takes
        # `_running`. So a pass under way is always seen, and the counts are only ever put to nought
        # before a pass begins, never under one (two presses in the same instant).
        self._starting = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.state = {"state": "idle", "words": "", "files": 0, "read": 0, "skipped": 0, "unreadable": 0,
                      "stops": 0, "started": None, "finished": None, "auto": False}

    def status(self) -> dict:
        """For the Setup page, the start window and state["stops"]["learnt"]["backfill"]: the pass
        under way or the last one (files to read, read, skipped as already learnt, stops learnt), and
        the book's totals. Never a path or a file name."""
        with self.lock:
            out = dict(self.state)
        t = self.book.totals()
        out["book"] = {"files": t["files"], "stops": t["stops"], "classes": t["classes"], "note": t["note"],
                       "read_only": t["read_only"]}
        out["last"] = t["backfill"]
        out["running"] = out["state"] == "running"
        return out

    def _set(self, **kw) -> None:
        with self.lock:
            self.state.update(kw)

    def refused(self) -> str | None:
        """Why a pass cannot run now, in words (None: it can)."""
        if self.book.read_only:
            return "The stand book cannot be written: nothing can be learnt"
        if self.gate():
            return "Close the game first: past races are only read with no game running"
        if self.busy():
            return "A session is live: past races are only read in the garage"
        return None

    def run(self, auto: bool = False) -> dict:
        """One pass, in this thread: {"ok", "words", ...status}. Refused while a game runs or a session
        is live, or while a pass is already under way."""
        why = self.refused()
        if why:
            self._set(state="refused", words=why)
            return {"ok": False, **self.status()}
        with self._starting:                      # (never between a start()'s look and its counts from nought)
            mine = self._running.acquire(blocking=False)
        if not mine:
            return {"ok": False, **self.status(), "words": "Already reading past races"}
        try:
            return self._pass(auto)
        finally:
            self._running.release()

    def _pass(self, auto: bool) -> dict:
        from . import results_xml
        self._set(state="running", words="Looking for past races", files=0, read=0, skipped=0, unreadable=0,
                  stops=0, started=round(self.wall()), finished=None, auto=auto)
        try:
            folder = self.folder()
        except Exception:                         # noqa: BLE001 - only a status for the page
            folder = None
        if folder is None:
            self._set(state="done", finished=round(self.wall()),
                      words="Le Mans Ultimate's results folder was not found: nothing read")
            return {"ok": False, **self.status()}
        files = []
        try:
            with os.scandir(folder) as it:
                for d in it:
                    if results_xml.RACE_FILE.match(d.name) and d.is_file():
                        files.append((d.name, Path(d.path), d.stat().st_size))
        except OSError:
            self._set(state="done", finished=round(self.wall()), words="The results folder could not be read")
            return {"ok": False, **self.status()}
        files.sort()
        self._set(files=len(files), words=f"Reading {len(files)} past races")
        read = skipped = bad = stops = 0
        stopped = None
        for name, path, size in files:
            if self._stop.is_set():
                stopped = "Stopped"
                break
            if self.gate() or self.busy():
                stopped = "Stopped: a game started. It carries on when the game is closed"
                break
            if self.book.knows(name, size):
                skipped += 1
            else:
                try:
                    parsed = results_xml.parse(results_xml.read_results(path))      # read only
                    ex = results_xml.extract(parsed)
                    stops += self.book.learn(name, size, parsed, ex, refit=False)
                    read += 1
                except Exception:                 # noqa: BLE001 - one file that cannot be read never stops the pass
                    bad += 1
                if self.pause_s:
                    time.sleep(self.pause_s)      # one file at a time, never the whole disk at once
            self._set(read=read, skipped=skipped, unreadable=bad, stops=stops)
        self.book.refit()
        if stopped is None:
            self.book.done_backfill(read + skipped, self.book.totals()["stops"])
        saved = self.book.save(force=True) or self.book.path is None
        words = stopped or (f"Read {read} past race{'' if read == 1 else 's'}, learnt from {stops} stop"
                            f"{'' if stops == 1 else 's'}"
                            + (f"; {skipped} already learnt from" if skipped else "")
                            + (f"; {bad} could not be read" if bad else ""))
        if not saved:                             # still dirty: the app writes it at its next chance
            words += "; the book could not be written yet, it will be tried again"
        self._set(state="stopped" if stopped else "done", finished=round(self.wall()), words=words)
        if self.on_done is not None:
            try:
                self.on_done()
            except Exception:                     # noqa: BLE001
                pass
        return {"ok": stopped is None, **self.status()}

    def start(self, auto: bool = False) -> tuple[bool, str]:
        """A pass in a background thread at low priority. (False, why) when it cannot run now: a game
        or a live session, or a pass already under way (one begun here whose thread is alive, or one
        in run() in another thread). The look for that pass, the counts put to nought and the new
        thread are one step under one lock (`_starting`): of two presses in the same instant one
        begins a pass and the other is told it is already reading, and the counts of a pass under
        way are never wiped."""
        why = self.refused()
        if why:
            return False, why

        def work() -> None:
            try:
                from .updater import background_mode
            except ImportError:                   # pragma: no cover
                background_mode = None
            try:
                if background_mode is not None:
                    with background_mode():
                        self.run(auto)
                else:
                    self.run(auto)
            except Exception:                     # noqa: BLE001 - never stop the app over it
                self._set(state="done", words="Past races could not be read")

        with self._starting:
            if (self._thread is not None and self._thread.is_alive()) or self._running.locked():
                return False, "Already reading past races"
            # (the counts from nought at once: the answer to the button is never the last pass's)
            self._set(state="running", words="Looking for past races", files=0, read=0, skipped=0, unreadable=0, stops=0)
            self._thread = threading.Thread(target=work, name="learn-past-races", daemon=True)
            self._thread.start()
        return True, "Reading past races in the background"

    def start_first_run(self) -> threading.Thread | None:
        """The automatic first pass: once, for a book that has never had one, as soon as no game runs
        and no session is live (looked at every WAIT_S). It is made once: a pass that ran to its end
        ends the waiting whatever it found, also with no results folder or one that cannot be read
        (the status says so; the next start of the app, or the button, looks again). Only a pass cut
        short by a game starting is taken up again. None when the book has had its pass."""
        if self.book.totals()["backfill"] is not None or self.book.read_only:
            return None

        def wait() -> None:
            if self._stop.wait(self.first_after_s):
                return
            while not self._stop.is_set():
                if self.book.totals()["backfill"] is not None:
                    return
                if self.refused() is None and not (self._thread is not None and self._thread.is_alive()):
                    ok, _why = self.start(auto=True)
                    if ok:
                        self._thread.join()
                        with self.lock:
                            state = self.state["state"]
                        if state == "done":       # nothing to read is an end too: never a pass every WAIT_S
                            return
                self._stop.wait(WAIT_S)

        t = threading.Thread(target=wait, name="learn-past-races-first", daemon=True)
        t.start()
        return t

    def stop(self) -> None:
        self._stop.set()
