"""The stand book (pitbook.py): what a pit stop takes, learnt from the stops the game itself wrote down.

MADE-UP data only. Every stop here is worked out from figures chosen in this file (a whole fill's
seconds, four tyres, two tyres, each track's fixed part), with a little noise and some stops made slow
(a stop only ever goes wrong one way: a repair, a slow crew, traffic on the out-lap), so every test
knows the true answer the book should find. The two results files are tests/fixtures/results_*.xml
(an invented track, invented cars, "Driver NN" and "Team NN"); the names fed in to prove they are never
kept are "Test Driver N" and "Test Team N".

Every file is written in a temporary folder. Nothing here reads the game's folder, the registry or
the repo's logs or tracks; nothing opens a port, plays a sound, asks the network or sleeps. The game
and the live session are stand-ins (Backfill's own `gate` and `busy` arguments)."""
import contextlib
import copy
import json
import os
import random
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer import pitbook as pb
from race_engineer import results_xml as rx
from race_engineer.stopwatch import PitModel

FIX = Path(__file__).resolve().parent / "fixtures"
RACE = FIX / "results_race.xml"                 # fuel shown: five stops to learn from
HIDDEN = FIX / "results_online_hidden.xml"      # fuel hidden: stint lengths only

# The truth every made-up stop is worked out from.
RATE = 30.0        # seconds for a whole fill
T4 = 12.0          # four tyres
T2 = 5.0           # two tyres
FIXED_A = 28.0     # the fixed part of a stop at track A: a 20 s pit lane and an 8 s base
FIXED_B = 35.0     # ... at track B
WALL = 1_800_000_000
CONTROL = {"a": "ai", "o": "online", "p": "player"}


def made_up(seed, n, fixed, *, rate=RATE, t4=T4, t2=T2, slow=0.1, noise=0.3, fills=None, tyres=None):
    """`n` stops at one track: [(seconds lost, fill, tyres, made slow)]. The time is the truth plus up
    to `noise` either way; a share `slow` of them also lose 15 to 60 s more (never less)."""
    rnd = random.Random(seed)
    out = []
    for _ in range(n):
        fill = rnd.choice(fills) if fills else round(rnd.uniform(0.25, 1.0), 3)
        t = rnd.choice(tyres if tyres else (0, 0, 4, 4, 2))
        y = fixed + rate * fill + {0: 0.0, 2: t2, 4: t4}[t] + rnd.uniform(-noise, noise)
        bad = rnd.random() < slow
        if bad:
            y += rnd.uniform(15.0, 60.0)
        out.append((round(y, 1), fill, t, bad))
    return out


def clean(n, fixed, *, rate=RATE, t4=T4, t2=T2, tyres=(0, 4, 2, 0, 4)):
    """`n` stops with no noise at all and fills spread from 0.3 to 1.0: the truth to the tenth."""
    out = []
    for i in range(n):
        fill = round(0.3 + 0.7 * i / max(1, n - 1), 3)
        t = tyres[i % len(tyres)]
        out.append((round(fixed + rate * fill + {0: 0.0, 2: t2, 4: t4}[t], 1), fill, t, False))
    return out


def rows(group, stops):
    """Stops as pitbook.fit takes them."""
    return [(group, y, fill, t) for y, fill, t, _ in stops]


def kept(stops, src="a", *, swap=0, contacts=0, share=0.8, energy=True, fid=1):
    """Stops as the book keeps them: [seconds, energy fill, fuel fill, tyres, swap, source, contacts,
    file id]."""
    return [[y, fill if energy else None, round(fill * share, 3), t, swap, src, contacts, fid]
            for y, fill, t, _ in stops]


def a_class(service, **more):
    return {"name": "Hyper", "service": service, "repair": {}, "lanes": {}, "stints": {}, **more}


def race(track, cls, stops=(), src="a", *, course=None, minutes=60.0, fuel_visible=True, drive_throughs=(),
         repairs=(), cars=(), share=0.8, swap=False, contacts=0):
    """One made-up race as results_xml gives it to the book: (parse, extract, samples)."""
    def sample(y, fill, t):
        return {"loss_s": y, "ve": fill, "fill": round(fill * share, 3), "tyres": t, "swap": swap,
                "control": CONTROL[src], "contacts": contacts, "model": "Made-up Car Z", "lap": 10, "max_force": None}
    sm = {cls: {"fill": [sample(y, fill, t) for y, fill, t, _ in stops],
                "repair": [{**sample(y, fill, t), "contacts": 1, "only": True} for y, fill, t, _ in repairs],
                "drive_through": [{"loss_s": v, "control": CONTROL[src], "model": "Made-up Car Z"} for v in drive_throughs]}}
    parsed = {"venue": track, "course": course, "race_minutes": minutes, "fuel_visible": fuel_visible}
    return parsed, {"cars": list(cars)}, sm


def learn(book, name, size, made, **kw):
    """One made-up race (race()) given to the book as the app gives it one results file."""
    parsed, ex, sm = made
    return book.learn(name, size, parsed, ex, sm=sm, **kw)


def a_car(cls, laps, src="a", tyres=4, number="913"):
    """A car that stopped on each of `laps`, taking `tyres` each time."""
    return {"cls": cls, "control": CONTROL[src], "number": number, "model": "Made-up Car Z",
            "stops": [{"lap": lap, "tyres": tyres, "fill": 0.9} for lap in laps]}


def fig(v, n=30, src="online", sure="high", **more):
    return {"v": v, "n": n, "se": 0.1, "src": src, "sure": sure, "from": "learnt", **more}


def figures(**change):
    """A class's figures written out by hand, so the View's sums can be checked to the tenth: a whole
    fill 30 s, four tyres 12, two 5, a swap 25, a base of 6 from live stands, 28 s fixed at track A."""
    figs = {"sums": pb.FIGURES_VERSION, "unit": "energy", "samples": {"ai": 0, "online": 60, "own": 8}, "sd": 1.5,
            "start": {**pb.START, "from": "assumed"},
            "fill": fig(30.0), "fuel": fig(37.5), "tyres4": fig(12.0), "tyres2": fig(5.0),
            "swap": fig(25.0, 8, sure="medium", how="alongside the fuel"),
            "base": fig(6.0, 8, sure="medium", how="live stands"),
            "repair": fig(29.0, 7, sure="medium", lo=24.5, hi=33.5),
            "tracks": {"tracka": {"fixed": fig(28.0, 52), "lane": fig(20.0, 3, "drive-throughs", "low", how="drive-throughs")},
                       "trackb": {"fixed": fig(35.0, 4, sure="low")}}}
    for k, v in change.items():
        if v is None:
            figs.pop(k, None)
        else:
            figs[k] = v
    return figs


def stint_rows(laps, minutes=60, src="o"):
    return [[n, minutes, src, 1] for n in laps]


STINTS = {"first": stint_rows((10, 11, 12, 12, 13, 14, 15)), "fuel": stint_rows((11, 12, 12, 13, 13, 14)),
          "tyre": stint_rows((22, 24, 24, 25, 26))}


def a_view(figs=None, track="tracka", stints=None, cls="Hyper"):
    return pb.View("lmu", track, "Track A", {pb.key(cls): {"name": cls, "figures": figs if figs is not None else figures(),
                                                         "stints": copy.deepcopy(STINTS if stints is None else stints)}}, 3)


def timed_live(**more):
    """Two stops this app timed live (stopwatch.py), the check that paired them with the results file
    (results_xml.check) and the file's own account of them: (live, checked, extract). `more` goes on
    the second stop's live record."""
    ex = {"cars": [{"number": "7", "cls": "Hyper", "control": "player",
                    "stops": [{"lap": 6, "ve": 0.6, "fill": 0.5, "tyres": 4, "swap": False, "fcy": False, "garage": False,
                               "penalty": None, "retired": False, "contacts": 0}]},
                   {"number": "8", "cls": "Hyper", "control": "ai",
                    "stops": [{"lap": 7, "ve": 0.75, "fill": 0.6, "tyres": 0, "swap": True, "fcy": False, "garage": False,
                               "penalty": None, "retired": False, "contacts": 0}]}]}
    live = [{"number": "7", "n": 1, "lap": 6, "stand_s": 33.04, "own": True, "driver": "Test Driver 1",
             "verdict": {"kind": "service", "tyres": 2, "fuel": 0.9}},
            {"number": "8", "n": 1, "lap": 7, "stand_s": 30.5, "own": False, "verdict": {"kind": "service"}, **more}]
    checked = {"stops": [{"number": "7", "n": 1, "lap": 6, "file_lap": 6, "paired": True},
                         {"number": "8", "n": 1, "lap": 7, "file_lap": 7, "paired": True}]}
    return live, checked, ex


def strings(obj):
    """Every key and every text value anywhere in a JSON value."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from strings(v)
    elif isinstance(obj, str):
        yield obj


class Folder(unittest.TestCase):
    """A temporary folder for every test that writes a file."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.path = self.tmp / "logs" / pb.BOOK_NAME

    def book(self, path=None) -> pb.Book:
        return pb.Book(path or self.path, wall=lambda: WALL)

    def learnt(self) -> pb.Book:
        """A book that has learnt two made-up AI races, one at each track."""
        b = self.book()
        learn(b, "2026_12_01_12_30_00-11R1.xml", 1000, race("Track A", "Hyper", made_up(1, 60, FIXED_A)))
        learn(b, "2026_12_02_12_30_00-11R1.xml", 1100, race("Track B", "Hyper", made_up(2, 40, FIXED_B)))
        return b


# -- the sums --------------------------------------------------------------------------------------

class TheFit(unittest.TestCase):
    def test_the_fill_the_tyres_and_each_tracks_fixed_part_are_found_through_slow_stops(self):
        """A hundred stops at two tracks, one in ten of them slow by 15 to 60 s: the figures found are
        the ones the stops were made from, not dragged up by the slow ones."""
        stops = made_up(1, 60, FIXED_A) + made_up(2, 40, FIXED_B)
        got = pb.fit(rows("a", stops[:60]) + rows("b", stops[60:]))
        self.assertAlmostEqual(got["beta"]["fill"], RATE, delta=0.4)
        self.assertAlmostEqual(got["beta"]["tyres4"], T4, delta=0.2)
        self.assertAlmostEqual(got["beta"]["tyres2"], T2, delta=0.2)
        self.assertAlmostEqual(got["fixed"]["a"], FIXED_A, delta=0.3)
        self.assertAlmostEqual(got["fixed"]["b"], FIXED_B, delta=0.3)
        self.assertEqual(got["held"], {})
        self.assertLess(got["sd"], 0.5)

    def test_every_slow_stop_is_left_out_and_every_clean_one_kept(self):
        stops = made_up(1, 60, FIXED_A) + made_up(2, 40, FIXED_B)
        got = pb.fit(rows("a", stops[:60]) + rows("b", stops[60:]))
        self.assertEqual(got["kept"], [not bad for *_, bad in stops])
        clean_n = sum(1 for *_, bad in stops if not bad)
        self.assertEqual(sum(got["n"].values()), clean_n)
        # What carries a figure is fewer than the stops kept: one stop at each track only sets that
        # track's fixed part, and a tyre time rests on the smaller side of with and without.
        self.assertEqual(got["count"]["fill"], clean_n - 2)
        sides = [[sum(1 for _, _, t, bad in part if not bad and (t == 4) == four) for four in (True, False)]
                 for part in (stops[:60], stops[60:])]
        self.assertEqual(got["count"]["tyres4"], sum(min(side) for side in sides))

    def test_a_figure_is_carried_only_by_the_stops_that_can_show_it(self):
        """SUMS-2. A stop alone at its track only sets that track's fixed part, and two stops at a
        track show the fill once between them: the fill's count is the stops kept less one a track.
        A tyre time is a difference between stops with and stops without at the same track, so it is
        carried by the smaller side."""
        stops = clean(12, FIXED_A, tyres=(4, 4, 4, 4, 4, 0))                   # ten with four tyres, two without
        got = pb.fit(rows("a", stops) + [("b", 55.0, 0.6, 0), ("c", 58.0, 0.7, 0), ("d", 61.0, 0.8, 0)])
        self.assertEqual(sum(got["n"].values()), 15)
        self.assertEqual(got["count"]["fill"], 11)                            # the three alone carry nothing
        self.assertEqual(got["count"]["tyres4"], 2)                           # ten against two
        self.assertEqual(got["count"]["tyres2"], 0)
        self.assertEqual(pb.fit(rows("a", clean(12, FIXED_A, tyres=(4, 0))))["count"], {"fill": 11, "tyres4": 6, "tyres2": 0})

    def test_as_many_unknowns_as_stops_is_no_fit(self):
        """SUMS-2. Two stops at one track and three alone at three others: a line through two points
        fits them exactly whatever went wrong at either, so nothing left over says how far out it is.
        With no stops to spare over the unknowns there is no fit at all."""
        pair = [("a", 38.0, 0.2, 0), ("a", 85.0, 1.0, 0)]                      # the whole fill 15 s slow in traffic
        alone = [(g, 61.0 + i, 0.7, 0) for i, g in enumerate("bcd")]
        self.assertIsNone(pb.fit(pair + alone))
        # ... and with eighteen more, each alone at its own track, there is still nothing to spare.
        self.assertIsNone(pb.fit(pair + [(f"t{i}", 50.0 + i, round(0.3 + 0.04 * i, 2), 0) for i in range(18)]))
        # Stops to spare, but too few once the fill is an unknown too: the fill is held, not fitted.
        four = [("a", 28.0 + RATE * x, x, 0) for x in (0.2, 0.5, 0.8, 1.0)]
        got = pb.fit(four + [("b", 50.0, 0.5, 0), ("c", 50.0, 0.5, 0)], {"fill": RATE})
        self.assertNotIn("fill", got["beta"])
        self.assertEqual(got["held"]["fill"], RATE)
        self.assertAlmostEqual(got["fixed"]["a"], 28.0, delta=0.1)
        got = pb.fit([("a", 28.0 + RATE * x, x, 0) for x in (0.2, 0.4, 0.6, 0.8, 1.0)] + [("b", 50.0, 0.5, 0)])
        self.assertAlmostEqual(got["beta"]["fill"], RATE, delta=0.2)          # five at one track: three to spare

    def test_a_tracks_fixed_part_is_no_surer_than_the_fill_it_was_fitted_beside(self):
        """SUMS-1. The fixed part is what is left of a stop once the fill is taken off, so the fill's
        give or take is in it: with every fill between 0.6 and 1.0 the fixed part is a long way from
        the stops, and saying it is known to a fraction of a second would be false."""
        stops = [(round(FIXED_A + RATE * (0.6 + 0.4 * i / 23) + (1.2 if i % 3 == 0 else -0.6), 1), round(0.6 + 0.4 * i / 23, 3), 0, False)
                 for i in range(24)]
        got = pb.fit(rows("a", stops))
        self.assertGreater(got["se"]["fill"], 1.0)
        self.assertAlmostEqual(got["fse"]["a"], (got["gsd"]["a"] ** 2 / 24 + (got["se"]["fill"] * 0.8) ** 2) ** 0.5, delta=0.02)
        figs = pb.class_figures(a_class({"tracka": kept(stops)}))
        fixed = figs["tracks"]["tracka"]["fixed"]
        self.assertGreater(fixed["se"], 0.75 * figs["fill"]["se"])
        # ... and it reaches the range given for a whole stop there.
        self.assertGreater(a_view(figs).total("Hyper", 1.0)[1], fixed["se"])

    def test_three_stops_in_ten_gone_wrong_still_give_the_true_figures(self):
        """Outliers only ever add time, so the line goes through the lower middle: a busy, messy race
        with three stops in ten slow must not teach a slower crew."""
        for seed in (0, 1, 2, 3):
            stops = made_up(seed, 80, FIXED_A, slow=0.3) + made_up(seed + 100, 60, FIXED_B, slow=0.3)
            got = pb.fit(rows("a", stops[:80]) + rows("b", stops[80:]))
            self.assertAlmostEqual(got["beta"]["fill"], RATE, delta=0.5, msg=seed)
            self.assertAlmostEqual(got["beta"]["tyres4"], T4, delta=0.3, msg=seed)
            self.assertAlmostEqual(got["fixed"]["a"], FIXED_A, delta=0.4, msg=seed)
            self.assertAlmostEqual(got["fixed"]["b"], FIXED_B, delta=0.4, msg=seed)

    def test_every_stop_a_full_fill_holds_the_fill_at_the_starting_figure(self):
        """With every stop a full fill the fuel cannot be told from the fixed time. The fill is held
        at the starting figure (here the true one) and never soaked up by the fixed part or the tyres."""
        stops = made_up(1, 40, FIXED_A, fills=[1.0])
        got = pb.fit(rows("a", stops), {"fill": RATE})
        self.assertNotIn("fill", got["beta"])
        self.assertEqual(got["held"]["fill"], RATE)
        self.assertAlmostEqual(got["fixed"]["a"], FIXED_A, delta=0.3)
        self.assertAlmostEqual(got["beta"]["tyres4"], T4, delta=0.3)
        # With no starting figure given: the assumed one (plans.Assumptions, 40 s), never a fitted one.
        self.assertEqual(pb.fit(rows("a", stops))["held"]["fill"], pb.START["fill"])

    def test_fills_too_alike_or_alike_inside_each_track_are_not_fitted(self):
        """Fills of 0.5 to 0.7 of a tank are under FILL_SPREAD_MIN apart: a rate drawn through them
        would be noise, so it is held."""
        got = pb.fit(rows("a", made_up(3, 40, FIXED_A, fills=[0.5, 0.6, 0.7])))
        self.assertNotIn("fill", got["beta"])
        self.assertEqual(got["held"]["fill"], pb.START["fill"])

        # Full fills at one track and half fills at another: the difference could as well be the two
        # pit lanes, so the fills must vary inside a track before a rate is drawn.
        stops = made_up(4, 30, FIXED_A, fills=[1.0]) + made_up(5, 30, FIXED_B, fills=[0.5])
        got = pb.fit(rows("a", stops[:30]) + rows("b", stops[30:]))
        self.assertNotIn("fill", got["beta"])
        self.assertIn("fill", got["held"])

    def test_tyres_on_every_stop_holds_the_tyre_time(self):
        """Four tyres at every stop: the change cannot be told from the fixed time, so it is held at
        the starting figure and the fill is still found."""
        stops = made_up(2, 40, FIXED_A, tyres=[4])
        got = pb.fit(rows("a", stops), {"tyres4": T4})
        self.assertNotIn("tyres4", got["beta"])
        self.assertEqual(got["held"]["tyres4"], T4)
        self.assertEqual(got["held"]["tyres2"], pb.START["tyres2"])      # no two-tyre stop either
        self.assertAlmostEqual(got["beta"]["fill"], RATE, delta=1.0)
        self.assertAlmostEqual(got["fixed"]["a"], FIXED_A, delta=0.8)

    def test_a_track_of_full_fills_is_split_by_another_track_with_mixed_fills(self):
        """The reason the class's tracks are fitted together: track A alone (all full fills) cannot
        show the fill, but track B can, and then A's fixed part comes out right too."""
        stops = made_up(4, 40, FIXED_A, fills=[1.0]) + made_up(5, 40, FIXED_B)
        got = pb.fit(rows("a", stops[:40]) + rows("b", stops[40:]))
        self.assertAlmostEqual(got["beta"]["fill"], RATE, delta=0.4)
        self.assertAlmostEqual(got["fixed"]["a"], FIXED_A, delta=0.4)
        self.assertAlmostEqual(got["fixed"]["b"], FIXED_B, delta=0.4)

    def test_fewer_than_five_stops_are_never_fitted(self):
        stops = clean(5, FIXED_A, tyres=(0,))
        self.assertIsNone(pb.fit(rows("a", stops[:4])))
        self.assertIsNone(pb.fit([]))
        got = pb.fit(rows("a", stops))
        self.assertAlmostEqual(got["beta"]["fill"], RATE, delta=0.2)
        self.assertEqual(got["n"], {"a": 5})

    def test_a_stop_with_no_time_or_an_odd_wheel_count_is_not_a_sample(self):
        """One or three wheels is not a plain change, and a stop with no time or no fill is nothing to
        fit: with them taken out there are four stops left, too few."""
        good = rows("a", clean(4, FIXED_A, tyres=(0,)))
        odd = [("a", None, 0.5, 0), ("a", 50.0, None, 0), ("a", 50.0, 0.5, 3), ("a", 50.0, 0.5, 1),
               ("a", float("nan"), 0.5, 0), ("a", True, 0.5, 0)]
        self.assertIsNone(pb.fit(good + odd))

    def test_how_sure_a_figure_is(self):
        """Only "medium" and "high" are ever used: four stops are "low" however well they agree."""
        self.assertEqual(pb.how_sure(0), "low")
        self.assertEqual(pb.how_sure(pb.USE_MIN - 1, 0.01, 30.0), "low")
        self.assertEqual(pb.how_sure(pb.USE_MIN, 0.01, 30.0), "medium")
        self.assertEqual(pb.how_sure(pb.SURE_N - 1, 0.01, 30.0), "medium")
        self.assertEqual(pb.how_sure(pb.SURE_N, 0.01, 30.0), "high")
        self.assertEqual(pb.how_sure(pb.SURE_N, 1.5, 30.0), "high")         # within a twentieth
        self.assertEqual(pb.how_sure(200, 2.5, 30.0, wide=3.0), "medium")   # many stops, but they disagree
        self.assertEqual(pb.how_sure(pb.SURE_N), "high")

    def test_a_figure_with_a_wide_give_or_take_is_low_however_many_stops_carry_it(self):
        """SUMS-1. Stops enough is not sure enough: a figure whose give or take is over a tenth of
        its starting value (and over a second and a half) is "low" and never used, and so is one the
        sums drew a line for without being able to say how far out it may be."""
        fill = pb.too_wide(pb.START["fill"])                                  # 4 s: a tenth of the starting 40
        self.assertEqual(pb.how_sure(14, 11.5, 76.1, wide=fill), "low")     # the finding's own figures
        self.assertEqual(pb.how_sure(14, 4.7, 3.7, wide=pb.too_wide(pb.START["tyres4"])), "low")
        self.assertEqual(pb.how_sure(200, 4.1, 30.0, wide=fill), "low")
        self.assertEqual(pb.how_sure(200, 4.0, 30.0, wide=fill), "medium")  # a tenth: the line
        self.assertEqual(pb.how_sure(200, 1.5, 6.0), "medium")              # no limit given: a second and a half
        self.assertEqual(pb.how_sure(200, 1.6, 6.0), "low")
        self.assertEqual(pb.how_sure(14, None, 40.0, fitted=True), "low")
        self.assertEqual(pb.how_sure(14, None, 40.0), "medium")             # counted, not fitted (a drive-through lane)
        self.assertFalse(pb.usable(pb._fig(76.1, 14, "online", 11.5, wide=fill)))
        self.assertTrue(pb.usable(pb._fig(40.0, 14, "online", 1.1, wide=fill)))

    def test_too_wide_is_a_tenth_of_the_starting_figure_or_of_the_figure_if_that_is_smaller(self):
        """PB-2. The limit was a tenth of the figure itself, so one fitted far too high loosened its
        own limit: a whole fill of 60.1 s (true 40) with a give or take of 5.78 s was "medium" and
        used. The tenth is of the figure's starting value; and still of the figure itself where
        that is the smaller, so nothing passes now that did not pass before."""
        self.assertEqual([pb.too_wide(pb.START[k]) for k in ("fill", "tyres4", "tyres2", "base", "swap")],
                         [4.0, 1.8, 1.5, 1.5, 2.0])
        self.assertEqual(pb.too_wide(None), pb.SE_MAX_S)
        self.assertEqual(pb.too_wide(40.0, 60.1), 4.0)                        # fitted too high: the starting figure's tenth
        self.assertAlmostEqual(pb.too_wide(40.0, 24.0), 2.4)                  # fitted low: its own, as it always was
        self.assertEqual(pb.too_wide(40.0, 6.0), pb.SE_MAX_S)
        self.assertEqual(pb.too_wide(40.0, -90.0), 4.0)
        self.assertEqual(pb.how_sure(40, 5.78, 60.1, fitted=True, wide=pb.too_wide(pb.START["fill"], 60.1)), "low")
        self.assertEqual(pb.how_sure(40, 5.78, 60.1, fitted=True), "low")   # with no limit given it is never the figure's own tenth
        self.assertEqual(pb.how_sure(40, 2.13, 22.4, fitted=True, wide=pb.too_wide(pb.START["tyres4"], 22.4)), "low")
        self.assertEqual(pb.how_sure(40, 3.0, 24.0, fitted=True, wide=pb.too_wide(pb.START["fill"], 24.0)), "low")
        self.assertEqual(pb.how_sure(40, 3.0, 40.0, fitted=True, wide=pb.too_wide(pb.START["fill"], 40.0)), "medium")
        self.assertEqual(pb.FIXED_SE_MAX_S, 3.0)

    def test_a_low_figure_is_never_usable(self):
        self.assertFalse(pb.usable(None))
        self.assertFalse(pb.usable({}))
        self.assertFalse(pb.usable(fig(30.0, 4, sure="low")))
        self.assertFalse(pb.usable(fig(30.0, 400, sure="low")))
        self.assertFalse(pb.usable({"v": None, "sure": "high"}))
        self.assertFalse(pb.usable({"v": "30", "sure": "high"}))
        self.assertFalse(pb.usable({"v": float("nan"), "sure": "high"}))
        self.assertTrue(pb.usable(fig(30.0, 5, sure="medium")))
        self.assertTrue(pb.usable(fig(30.0)))

    def test_the_largest_group_that_agrees_and_a_name_to_file_under(self):
        self.assertEqual(sorted(pb.cluster([20.0, 20.2, 23.9, 33.0], 4.0)), [20.0, 20.2])
        self.assertEqual(pb.cluster([18.0, 30.0], 4.0), [18.0])               # the lower of two as large
        self.assertEqual(pb.cluster([], 4.0), [])

        self.assertEqual(pb.key("Made-up Raceway"), "madeupraceway")
        self.assertEqual(pb.key("Hyper Car 2"), "hypercar2")
        self.assertEqual(pb.key(None), "")


# -- the figures of one class ----------------------------------------------------------------------

class ClassFigures(unittest.TestCase):
    def test_an_ai_field_gives_figures_marked_as_the_ais(self):
        figs = pb.class_figures(a_class({"tracka": kept(made_up(1, 60, FIXED_A)), "trackb": kept(made_up(2, 40, FIXED_B))}))
        self.assertEqual(figs["samples"], {"ai": 100, "online": 0, "own": 0})
        self.assertEqual(figs["unit"], "energy")
        for name, true in (("fill", RATE), ("tyres4", T4), ("tyres2", T2)):
            self.assertAlmostEqual(figs[name]["v"], true, delta=0.4, msg=name)
            self.assertEqual(figs[name]["src"], "ai")
            self.assertTrue(pb.usable(figs[name]))
        self.assertEqual(figs["fill"]["sure"], "high")
        self.assertAlmostEqual(figs["tracks"]["tracka"]["fixed"]["v"], FIXED_A, delta=0.3)
        self.assertAlmostEqual(figs["tracks"]["trackb"]["fixed"]["v"], FIXED_B, delta=0.3)
        self.assertNotIn("ai", figs)                  # nothing to compare: the AI's are the figures
        self.assertNotIn("swap", figs)
        self.assertNotIn("repair", figs)
        self.assertNotIn("base", figs)                # totals alone never split the lane from the stand

    def test_five_online_stops_are_fitted_on_their_own_and_four_with_the_ais(self):
        """The owner's rule. An AI crew is quicker than an online one, so once a class has five online
        stops they are fitted alone and the AI's never pull their figures down. The AI's own figures
        are kept beside them to compare, and still fill in what the online stops cannot show."""
        ai = kept(made_up(1, 60, FIXED_A, t4=10.0), "a")
        online = kept(clean(6, FIXED_A, rate=36.0, tyres=(0,)), "o")
        figs = pb.class_figures(a_class({"tracka": ai + online}))
        self.assertEqual(figs["samples"], {"ai": 60, "online": 6, "own": 0})
        # Six stops at one track show the fill five times over (the first only sets the fixed part).
        self.assertEqual((figs["fill"]["src"], figs["fill"]["n"], figs["fill"]["sure"]), ("online", 5, "medium"))
        self.assertAlmostEqual(figs["fill"]["v"], 36.0, delta=0.2)
        self.assertAlmostEqual(figs["ai"]["fill"]["v"], RATE, delta=0.4)
        # The six online stops kept their tyres, so they cannot show a tyre time: it stays the starting
        # figure their fixed part was fitted with, and the AI's 10 s is only kept beside to compare.
        self.assertNotIn("tyres4", figs)
        self.assertAlmostEqual(figs["ai"]["tyres4"]["v"], 10.0, delta=0.3)
        # The track's fixed part comes from the same stops as the fill's time.
        self.assertEqual(figs["tracks"]["tracka"]["fixed"]["src"], "online")

        # Five online stops stand alone too (never fitted with the AI's), but show the fill only four
        # times over: too few to use, so the fill is the AI's until a sixth is seen.
        online = kept(clean(5, FIXED_A, rate=36.0, tyres=(0,)), "o")
        figs = pb.class_figures(a_class({"tracka": ai + online}))
        self.assertEqual(figs["samples"]["online"], 5)
        self.assertEqual(figs["fill"]["src"], "ai")
        self.assertAlmostEqual(figs["fill"]["v"], RATE, delta=0.4)
        self.assertIn("ai", figs)

        # Four online stops are too few to stand alone: every stop is fitted together ("all").
        online = kept(clean(4, FIXED_A, rate=36.0, tyres=(0,)), "o")
        figs = pb.class_figures(a_class({"tracka": ai + online}))
        self.assertEqual(figs["samples"]["online"], 4)
        self.assertEqual(figs["fill"]["src"], "all")
        self.assertEqual(figs["tyres4"]["src"], "all")
        self.assertAlmostEqual(figs["fill"]["v"], RATE, delta=0.8)       # sixty AI stops against four
        self.assertNotIn("ai", figs)

    def test_online_tyre_times_are_never_mixed_with_the_ais(self):
        """In the owner's files an AI crew changes four tyres in about 10 s and an online crew in about
        18 s: with thirty online stops the 18 is what a rival's stop is worked out with."""
        ai = kept(made_up(1, 60, FIXED_A, t4=10.0) + made_up(2, 40, FIXED_B, t4=10.0), "a")
        online = kept(made_up(3, 30, FIXED_A, t4=18.0, rate=36.0), "o")
        figs = pb.class_figures(a_class({"tracka": ai[:60] + online, "trackb": ai[60:]}))
        self.assertEqual(figs["tyres4"]["src"], "online")
        self.assertAlmostEqual(figs["tyres4"]["v"], 18.0, delta=0.4)
        self.assertAlmostEqual(figs["fill"]["v"], 36.0, delta=0.6)
        self.assertAlmostEqual(figs["ai"]["tyres4"]["v"], 10.0, delta=0.3)
        self.assertAlmostEqual(figs["ai"]["fill"]["v"], RATE, delta=0.4)
        # Track B has only AI stops: no fixed part from another crew's fit is put beside the online fill.
        self.assertEqual(set(figs["tracks"]), {"tracka"})
        self.assertEqual(figs["tracks"]["tracka"]["fixed"]["src"], "online")

    def test_our_own_stops_count_with_the_online_ones(self):
        stops = clean(6, FIXED_A, rate=36.0, tyres=(0,))
        figs = pb.class_figures(a_class({"tracka": kept(made_up(1, 60, FIXED_A), "a") + kept(stops[:3], "o") + kept(stops[3:], "p")}))
        self.assertEqual(figs["samples"], {"ai": 60, "online": 3, "own": 3})
        self.assertEqual(figs["fill"]["src"], "online")
        self.assertAlmostEqual(figs["fill"]["v"], 36.0, delta=0.2)

    def test_what_online_stops_cannot_show_comes_from_the_ais(self):
        """Twelve online stops, every one a full fill: they show the tyres but not the fill, which is
        the AI's until an online short fill is seen; and the track's fixed part goes with the fill."""
        ai = kept(made_up(1, 60, FIXED_A, t4=10.0), "a")
        online = kept(made_up(3, 12, FIXED_A, t4=18.0, fills=[1.0], tyres=[0, 4], slow=0.0), "o")
        figs = pb.class_figures(a_class({"tracka": ai + online}))
        self.assertEqual(figs["tyres4"]["src"], "online")
        self.assertAlmostEqual(figs["tyres4"]["v"], 18.0, delta=0.4)
        self.assertEqual(figs["fill"]["src"], "ai")
        self.assertAlmostEqual(figs["fill"]["v"], RATE, delta=0.4)
        self.assertEqual(figs["tracks"]["tracka"]["fixed"]["src"], "ai")
        self.assertAlmostEqual(figs["tracks"]["tracka"]["fixed"]["v"], FIXED_A, delta=0.3)

    def test_six_online_stops_with_one_slow_never_give_a_wild_figure_that_is_used(self):
        """With a handful of stops the fit can keep the slow stop and drop a clean one. Six online
        stops, one of them 22 s slow: five kept for four unknowns (the fixed part, the fill, four
        tyres, two tyres) put the line almost exactly through the slow stop, and gave a whole fill of
        106.1 s (true 36) that was used in place of the AI's 30.0 s from 52 stops: a rival's full fill
        with four tyres at 124 s against a true 62 s. A fit now needs stops to spare over its
        unknowns (DOF_MIN) and a fill is carried by the stops kept less one a track, so the six are
        not believed yet. (In 300 made-up sets of six online stops with one slow, 10 used figures
        were over 5 s out; now none of the six is used, and none of eight is over 5 s out.)"""
        ai = kept(made_up(1, 60, FIXED_A, t4=10.0), "a")
        # An online crew: 36 s a whole fill, 18 s four tyres, 5 s two. The second stop should have
        # taken 80.4 s and took 102.3.
        online = [(42.1, 0.251, 2, False), (102.3, 0.955, 4, True), (69.3, 0.644, 4, False),
                  (61.9, 0.94, 0, False), (61.7, 0.936, 0, False), (45.5, 0.355, 2, False)]
        figs = pb.class_figures(a_class({"tracka": ai + kept(online, "o")}))
        # Either the six are not believed yet (the AI's 30 s stands) or they give about the true 36 s.
        fill = figs.get("fill")
        if pb.usable(fill):
            self.assertAlmostEqual(fill["v"], 36.0, delta=8.0)
        stand = a_view(figs).stand("Hyper", 1.0, 4)
        if stand is not None:
            self.assertAlmostEqual(stand[0], 8.0 + 36.0 + 18.0, delta=20.0)

    def _moving_together(self, seed, n_with=8, n_without=6):
        """SUMS-1's stops: fourteen online stops at one track made from 30 s fixed, 40 s a whole fill
        and 18 s four tyres, with 1.5 s of noise. The eight that took tyres all took a near-whole fill
        and the six that kept them about half, so the fill and the tyres cannot be told apart."""
        rnd = random.Random(seed)
        what = ([(0.90 + 0.10 * rnd.random(), 4) for _ in range(n_with)]
                + [(0.50 + 0.10 * rnd.random(), 0) for _ in range(n_without)])
        return [(round(30.0 + 40.0 * fill + (18.0 if t else 0.0) + rnd.gauss(0.0, 1.5), 1), round(fill, 3), t, False)
                for fill, t in what]

    def test_a_fill_and_tyres_that_move_together_never_give_a_figure_that_is_used(self):
        """SUMS-1. Fourteen stops are enough by the count, but when tyres only ever go on with the
        long fills the line can swing either way (a fill of 76 s with tyres of 4 s fits as well as 40
        and 18). Over sixty such sets nearly none gives a figure that is used, none that is used is
        far out or has a wide give or take, and a whole stop is only given with a range that holds
        it. (Before: the fill was used in nineteen sets of twenty, and over 10 s out in half.)"""
        used = 0
        for seed in range(60):
            figs = pb.class_figures(a_class({"tracka": kept(self._moving_together(seed), "o")}))
            for name, true in (("fill", 40.0), ("tyres4", 18.0)):
                f = figs.get(name)
                if pb.usable(f):
                    used += 1
                    self.assertLessEqual(f["se"], pb.too_wide(pb.START[name]), (seed, name))
                    self.assertAlmostEqual(f["v"], true, delta=10.0, msg=(seed, name))
            v = a_view(figs)
            stand, total = v.stand("Hyper", 1.0, 0, base_s=8.0), v.total("Hyper", 1.0, 0)
            if stand is not None:
                self.assertAlmostEqual(stand[0], 8.0 + 40.0, delta=10.0, msg=seed)
            if total is not None:
                self.assertAlmostEqual(total[0], 30.0 + 40.0, delta=3.0 * total[1], msg=seed)
            # The cover's line for "boxed for tyres" is the stand plus 0.6 x four tyres: never from a
            # tyre time of a few seconds that these stops cannot show.
            self.assertGreater(v.model("Hyper", PitModel()).tyres4_s, 10.0, seed)
        self.assertLess(used, 6)                      # nearly always: not known yet, today's figures stay

    def test_a_figure_fitted_far_too_high_does_not_loosen_its_own_limit(self):
        """PB-2. The same kind of stops, twenty-four with tyres and sixteen without. The limit on a
        give or take was a tenth of the fitted figure, so the further too high the line swung, the
        more it was allowed: a whole fill of 76.9 s (true 40) passed with 7.15 s either way, four
        tyres of 22.4 s (true 18) with 2.13 s, and a fixed part of 44.6 s (true 30) with 3.9 s. The
        tenth is of the starting figure (4 s for the fill, 1.8 s for four tyres), a fixed part is
        never given with more than 3 s, and a figure fitted low keeps its own tenth (a fixed part of
        21.1 s with 2.96 s either way is not one). Of the first 400 such sets made here a fill was
        used in 3, four tyres in 2 and a fixed part in 15 (10 of them over 5 s out); now no fill, no
        tyres, and a fixed part in 2 (one of them over 5 s out)."""
        for seed, name in ((145, "fill"), (265, "fill"), (302, "fill"), (74, "tyres4"), (114, "tyres4")):
            figs = pb.class_figures(a_class({"tracka": kept(self._moving_together(seed, 24, 16), "o")}))
            self.assertNotIn(name, figs, seed)
        for seed in (54, 265, 288, 322, 383):
            figs = pb.class_figures(a_class({"tracka": kept(self._moving_together(seed, 24, 16), "o")}))
            self.assertEqual(figs["tracks"], {}, seed)
            self.assertIsNone(a_view(figs).lane("Hyper"), seed)

    def test_a_figure_fitted_low_keeps_the_tighter_limit_it_had(self):
        """PB-2, the other side. A tenth of the starting figure ALONE would let in what the old limit
        kept out: twelve noisy stops whose whole fill comes out at 33.5 s (true 40) with 3.89 s
        either way, under the starting fill's 4 s but over a tenth of itself. Still not used."""
        for seed in (53, 73, 241):
            rnd = random.Random(seed)
            stops = []
            for i in range(12):
                fill, tyres = round(rnd.uniform(0.3, 1.0), 3), 4 if i % 2 else 0
                stops.append((round(30.0 + 40.0 * fill + (18.0 if tyres else 0.0) + rnd.gauss(0.0, 3.0), 1), fill, tyres, False))
            got = pb.fit(rows("tracka", stops))
            self.assertLess(got["beta"]["fill"], pb.START["fill"], seed)
            self.assertTrue(0.10 * got["beta"]["fill"] < got["se"]["fill"] < pb.too_wide(pb.START["fill"]), seed)
            figs = pb.class_figures(a_class({"tracka": kept(stops, "o")}))
            self.assertNotIn("fill", figs, seed)
            self.assertEqual(a_view(figs).model("Hyper", PitModel(energy_tank_s=41.0)).energy_tank_s, 41.0, seed)

    def test_tyres_that_go_on_with_any_fill_are_still_learnt_from_fourteen_stops(self):
        """SUMS-1, the other side: the same fourteen stops with the tyres on long and short fills
        alike show both figures, and they are used."""
        used = 0
        for seed in range(20):
            rnd = random.Random(seed)
            stops = [(round(30.0 + 40.0 * fill + (18.0 if t else 0.0) + rnd.gauss(0.0, 1.5), 1), fill, t, False)
                     for fill, t in ((round(rnd.uniform(0.3, 1.0), 3), 4 if i % 2 else 0) for i in range(14))]
            figs = pb.class_figures(a_class({"tracka": kept(stops, "o")}))
            if pb.usable(figs.get("fill")):
                used += 1
                self.assertAlmostEqual(figs["fill"]["v"], 40.0, delta=6.0, msg=seed)
        self.assertGreater(used, 14)

    def test_two_stops_at_one_track_never_teach_the_fill(self):
        """SUMS-2. A 0.2 fill and a whole fill at track A, the whole one 15 s slow in traffic, and one
        stop at each of three other tracks: five stops, but only the pair says anything about the
        fill, and a line through two stops cannot be wrong by its own reckoning. Not a figure, beside
        any number of stops alone at their tracks; and never in place of what the AI's stops show."""
        pair = kept([(38.0, 0.2, 0, False), (85.0, 1.0, 0, False)], "o")      # made from 30 s fixed and 40 s a fill
        alone = {f"track{c}": kept([(61.0 + i, 0.7, 0, False)], "o") for i, c in enumerate("bcd")}
        figs = pb.class_figures(a_class({"tracka": pair, **alone}))
        self.assertNotIn("fill", figs)
        self.assertEqual(figs["tracks"], {})
        self.assertIsNone(a_view(figs).stand("Hyper", 1.0))                   # today's figures stay

        ai = kept(made_up(1, 210, FIXED_A, slow=0.0), "a")
        figs = pb.class_figures(a_class({"tracka": ai + pair, **alone}))
        self.assertEqual(figs["samples"], {"ai": 210, "online": 5, "own": 0})
        self.assertEqual(figs["fill"]["src"], "ai")
        self.assertAlmostEqual(figs["fill"]["v"], RATE, delta=0.4)
        self.assertAlmostEqual(a_view(figs).stand("Hyper", 1.0, base_s=8.0)[0], 8.0 + RATE, delta=0.4)

        many = {f"t{i}": kept([(round(50.0 + i, 1), round(0.3 + 0.04 * i, 2), 0, False)], "o") for i in range(18)}
        figs = pb.class_figures(a_class({"tracka": pair, **many}))
        self.assertEqual(figs["samples"]["online"], 20)
        self.assertNotIn("fill", figs)

    def test_thirty_stops_with_tyres_and_two_without_give_no_tyre_time(self):
        """SUMS-2. A tyre time is the difference between stops with and stops without. Thirty with
        and two without, both of those 4 s slow: the "thirty stops" rest on two, so it is no figure
        (the starting one stays)."""
        fills = [round(0.3 + 0.7 * i / 29, 3) for i in range(30)]
        stops = [(round(FIXED_A + RATE * x + 18.0, 1), x, 4, False) for x in fills]
        stops += [(round(FIXED_A + RATE * x + 4.0, 1), x, 0, False) for x in (0.45, 0.85)]
        figs = pb.class_figures(a_class({"tracka": kept(stops, "o")}))
        self.assertNotIn("tyres4", figs)
        self.assertAlmostEqual(figs["fill"]["v"], RATE, delta=0.5)
        self.assertEqual(a_view(figs).model("Hyper", PitModel()).tyres4_s, 18.0)
        # Five a side is the least that carries one.
        stops = clean(10, FIXED_A, tyres=(0, 4))
        self.assertEqual(pb.class_figures(a_class({"tracka": kept(stops, "o")}))["tyres4"]["n"], 5)
        self.assertNotIn("tyres4", pb.class_figures(a_class({"tracka": kept(stops[:9], "o")})))

    def test_online_stops_that_all_took_tyres_never_get_the_ais_tyre_time(self):
        """SUMS-3. Thirty online stops, every one with four tyres (18 s): they show the fill but not
        the tyres, so their fixed part was fitted with the tyres at the starting 18 s. An AI crew's
        10 s put beside that fixed part would make every online stop 8 s too short. The tyre time
        stays the starting one; the AI's is kept beside to compare, and never reaches the model."""
        online = kept(made_up(3, 30, FIXED_A, t4=18.0, tyres=[4], slow=0.0), "o")
        ai = kept(made_up(1, 80, FIXED_A, t4=10.0, slow=0.0), "a")
        alone = pb.class_figures(a_class({"tracka": online}))
        figs = pb.class_figures(a_class({"tracka": ai + online}))
        self.assertEqual(figs["fill"]["src"], "online")
        self.assertNotIn("tyres4", figs)
        self.assertNotIn("tyres2", figs)
        self.assertAlmostEqual(figs["ai"]["tyres4"]["v"], 10.0, delta=0.3)
        v = a_view(figs)
        self.assertAlmostEqual(v.total("Hyper", 1.0, 4)[0], FIXED_A + RATE + 18.0, delta=1.0)
        # The AI's stops in the book change nothing about an online car's stop.
        self.assertEqual(v.total("Hyper", 1.0, 4)[0], a_view(alone).total("Hyper", 1.0, 4)[0])
        self.assertAlmostEqual(v.stand("Hyper", 1.0, 4, base_s=8.0)[0], 8.0 + RATE + 18.0, delta=1.0)
        model = v.model("Hyper", PitModel())
        self.assertEqual(model.tyres4_s, 18.0)
        self.assertNotIn("tyres4", [p[0] for p in model.parts])

    def test_a_stop_timed_live_is_one_stop_not_two(self):
        """SUMS-4. A stop timed live is in the book twice: its whole loss at the track and its stand
        in the box, with the same fill and the same error. Three of our own stops are three stops:
        too few to stand alone against 150 of the AI's, and a slow one among them is not confirmed
        by its own second copy."""
        own = [(round(FIXED_A + RATE * 1.0, 1), 1.0, 0, False), (round(FIXED_A + RATE * 0.95, 1), 0.95, 0, False),
               (round(FIXED_A + RATE * 0.4 + 4.0, 1), 0.4, 0, False)]          # the short fill 4 s slow
        stands = [(round(y - 20.0, 1), fill, t, bad) for y, fill, t, bad in own]      # the same stops, less a 20 s lane
        ai = kept(made_up(1, 150, FIXED_A, slow=0.0), "a")
        figs = pb.class_figures(a_class({"tracka": ai + kept(own, "p"), pb.STAND: kept(stands, "p")}))
        self.assertEqual(figs["samples"], {"ai": 150, "online": 0, "own": 3})
        self.assertEqual(figs["fill"]["src"], "all")
        self.assertAlmostEqual(figs["fill"]["v"], RATE, delta=0.5)
        self.assertGreater(figs["fill"]["n"], 100)
        self.assertNotIn("ai", figs)
        # Six of our own, each timed both ways, do stand alone: six stops, and the fill is carried
        # five times over (the totals'), never by the twelve rows.
        own = clean(6, FIXED_A, rate=36.0, tyres=(0,))
        stands = [(round(y - 20.0, 1), fill, t, bad) for y, fill, t, bad in own]
        figs = pb.class_figures(a_class({"tracka": ai + kept(own, "p"), pb.STAND: kept(stands, "p")}))
        self.assertEqual(figs["samples"], {"ai": 150, "online": 0, "own": 6})
        self.assertEqual((figs["fill"]["src"], figs["fill"]["n"]), ("online", 5))
        self.assertAlmostEqual(figs["fill"]["v"], 36.0, delta=0.2)
        self.assertEqual((figs["base"]["how"], figs["base"]["n"]), ("live stands", 6))
        self.assertAlmostEqual(figs["base"]["v"], 8.0, delta=0.3)
        # Five are five stops (they stand alone) that show the fill four times over: not yet a figure.
        figs = pb.class_figures(a_class({"tracka": ai + kept(own[:5], "p"), pb.STAND: kept(stands[:5], "p")}))
        self.assertEqual(figs["samples"]["own"], 5)
        self.assertEqual(figs["fill"]["src"], "ai")

    def test_the_fuels_time_is_the_online_stops_own_before_the_ais(self):
        """SUMS-5. An energy class: a whole fill of energy is half a tank of fuel for the online cars
        (40 s) and the AI's crews fill at another rate (28 s). The online stops' fuel fills are too
        alike to fit against the fuel itself, but their own energy time over their own fuel share
        gives it (80 s a tank): the AI's direct fit (35 s) is only for when the online stops have no
        figure at all, or the same stop would be judged by two different times."""
        online = kept(made_up(3, 30, FIXED_A, rate=40.0, fills=[0.5, 0.6, 0.7, 0.8, 0.9, 1.0], slow=0.0), "o", share=0.5)
        ai = kept(made_up(1, 80, FIXED_A, rate=28.0, fills=[0.1, 0.25, 0.4, 0.55, 0.7, 0.85, 1.0], slow=0.0), "a", share=0.8)
        figs = pb.class_figures(a_class({"tracka": ai + online}))
        self.assertEqual(figs["fill"]["src"], "online")
        self.assertAlmostEqual(figs["fill"]["v"], 40.0, delta=1.0)
        self.assertEqual(figs["fuel_share"], 0.5)                             # the online cars' own, not the AI field's
        self.assertEqual(figs["fuel"]["src"], "online")
        self.assertEqual(figs["fuel"]["how"], "the energy's time over the fuel's share")
        self.assertAlmostEqual(figs["fuel"]["v"], 80.0, delta=2.0)
        # The live verdict's model and the rival's expected stand now agree on a whole energy fill.
        v = a_view(figs)
        model = v.model("Hyper", PitModel())
        self.assertAlmostEqual(model.stand(0.5), v.stand("Hyper", 1.0, base_s=model.base_s)[0], delta=1.0)
        # With no online figure the AI's direct fit is still what there is.
        few = pb.class_figures(a_class({"tracka": ai + online[:5]}))
        self.assertEqual(few["fuel"]["src"], "ai")
        self.assertAlmostEqual(few["fuel"]["v"], 28.0 / 0.8, delta=1.0)

    def test_a_base_from_drive_throughs_is_not_the_base_of_a_stand_or_a_swap(self):
        """SUMS-6. A 25 s pit lane, 3 s slowing down and pulling away, an 8 s hose base: a stop's
        fixed part is 36 s and drive-throughs put the lane at 25, so the "base" between them is 11 s.
        That is right for a whole stop, but a stand timed in the box has only the 8 s in it: the
        stand and the swap (30 s in all) are built on the stand's own base."""
        plain = kept(made_up(1, 40, 36.0, slow=0.0), "o")
        swaps = [[round(28.0 + 30.0 + (T4 if i % 2 else 0.0), 1), 0.2, 0.16, 4 if i % 2 else 0, 1, "o", 0, 2] for i in range(8)]
        cls = a_class({"tracka": plain + swaps}, lanes={"tracka": [[x, "o", 4] for x in (24.8, 24.9, 25.0, 25.0, 25.1, 25.2)]})
        figs = pb.class_figures(cls)
        self.assertEqual(figs["base"]["how"], "drive-throughs")
        self.assertAlmostEqual(figs["base"]["v"], 11.0, delta=0.4)
        self.assertTrue(pb.usable(figs["base"]))
        self.assertAlmostEqual(figs["swap"]["v"], 30.0, delta=0.6)
        v = a_view(figs)
        self.assertAlmostEqual(v.stand("Hyper", 1.0, 4, base_s=8.0)[0], 8.0 + RATE + T4, delta=0.6)
        self.assertAlmostEqual(v.stand("Hyper", 0.2, 0, True, base_s=8.0)[0], 30.0, delta=0.6)
        self.assertAlmostEqual(v.total("Hyper", 1.0, 4)[0], 36.0 + RATE + T4, delta=0.6)   # the whole stop: as before
        model = v.model("Hyper", PitModel(base_s=8.0))
        self.assertEqual(model.base_s, 8.0)
        self.assertAlmostEqual(model.swap_s, 30.0, delta=0.6)
        self.assertAlmostEqual(model.stand(0.16, 0, True), 30.0, delta=0.6)

    def test_too_few_stops_give_no_figures_at_all(self):
        figs = pb.class_figures(a_class({"tracka": kept(clean(4, FIXED_A))}))
        for name in ("fill", "fuel", "tyres4", "tyres2", "swap", "base", "repair"):
            self.assertNotIn(name, figs)
        self.assertEqual(figs["tracks"], {})
        self.assertEqual(figs["samples"]["ai"], 4)
        self.assertEqual(pb.class_figures(a_class({}))["tracks"], {})

    def test_a_tyre_time_seen_on_four_stops_is_not_a_figure(self):
        """Thirty stops, but only four of them with four tyres: the fill is learnt, the tyre time is
        not (fewer than USE_MIN stops carry it)."""
        stops = clean(26, FIXED_A, tyres=(0,)) + clean(4, FIXED_A, tyres=(4,))
        figs = pb.class_figures(a_class({"tracka": kept(stops)}))
        self.assertAlmostEqual(figs["fill"]["v"], RATE, delta=0.2)
        self.assertNotIn("tyres4", figs)
        self.assertNotIn("tyres2", figs)

    def test_an_absurd_figure_is_refused(self):
        """A figure outside its sane range (RANGES) is never kept: a 75 s tyre change or a 4 s fill is
        a file gone wrong, not a crew."""
        slow_tyres = pb.class_figures(a_class({"tracka": kept(made_up(1, 60, FIXED_A, t4=75.0, slow=0.0))}))
        self.assertNotIn("tyres4", slow_tyres)
        self.assertAlmostEqual(slow_tyres["fill"]["v"], RATE, delta=0.5)
        self.assertEqual(set(slow_tyres["tracks"]["tracka"]["beside"]), {"tyres2"})     # nor kept beside the fixed part
        quick_fill = pb.class_figures(a_class({"tracka": kept(made_up(1, 60, FIXED_A, rate=4.0, slow=0.0))}))
        self.assertNotIn("fill", quick_fill)
        self.assertNotIn("fuel", quick_fill)
        slow_fill = pb.class_figures(a_class({"tracka": kept(made_up(1, 60, FIXED_A, rate=190.0, slow=0.0))}))
        self.assertNotIn("fill", slow_fill)
        # A fixed part outside what a pit lane can cost (stoptime.LANE_RANGE) is no track figure.
        far = pb.class_figures(a_class({"tracka": kept(made_up(1, 60, 150.0, slow=0.0))}))
        self.assertEqual(far["tracks"], {})
        for name, (lo, hi) in pb.RANGES.items():
            self.assertLess(lo, hi, name)

    def test_two_tyres_never_take_as_long_as_four(self):
        figs = pb.class_figures(a_class({"tracka": kept(made_up(1, 80, FIXED_A, t2=13.0, slow=0.0))}))
        self.assertAlmostEqual(figs["tyres4"]["v"], T4, delta=0.3)
        self.assertNotIn("tyres2", figs)
        # Not a figure, so the model and a stand keep 0.45 of the four. The whole stops with two
        # tyres did take 13 s longer here and the fixed part was fitted beside that (PB-1), but two
        # tyres never take longer than a learnt four by any road (PB4-1): the whole stop takes 0.45 of the
        # four as well, where it took the 13 s before (71 s against 70 for four tyres).
        v = a_view(figs)
        self.assertIsNone(v.model("Hyper", PitModel()).tyres2_s)
        self.assertAlmostEqual(v.service("Hyper", 0.0, 2)[0], 0.45 * figs["tyres4"]["v"])
        self.assertAlmostEqual(figs["tracks"]["tracka"]["beside"]["tyres2"]["v"], 13.0, delta=0.3)
        two, four = v.total("Hyper", 1.0, 2), v.total("Hyper", 1.0, 4)
        self.assertAlmostEqual(four[0], FIXED_A + RATE + T4, delta=0.6)
        self.assertAlmostEqual(two[0], four[0] - (1.0 - pb.TWO_OF_FOUR) * figs["tyres4"]["v"])
        self.assertLess(two[0], four[0])

    def test_a_class_with_no_virtual_energy_is_fitted_on_its_fuel(self):
        figs = pb.class_figures(a_class({"tracka": kept(made_up(1, 60, FIXED_A), energy=False, share=1.0)}))
        self.assertEqual(figs["unit"], "fuel")
        self.assertAlmostEqual(figs["fill"]["v"], RATE, delta=0.4)
        self.assertEqual(figs["fuel"], figs["fill"])
        self.assertNotIn("fuel_share", figs)

    def test_an_energy_class_also_gets_the_fuels_own_time(self):
        """Where the class has virtual energy the fill is the energy's; the live reading is fuel, so a
        whole tank of fuel gets its own time: the stops put in 0.8 of a tank for a whole fill."""
        figs = pb.class_figures(a_class({"tracka": kept(made_up(1, 60, FIXED_A), share=0.8)}))
        self.assertEqual(figs["unit"], "energy")
        self.assertEqual(figs["fuel_share"], 0.8)
        self.assertAlmostEqual(figs["fuel"]["v"], RATE / 0.8, delta=0.6)

    def test_the_games_own_timing_is_what_a_figure_is_held_at(self):
        """For the player's class the app has seen the game's pit timing (Book.seed): with every stop
        a full fill the fill is held there, so the track's fixed part comes out right."""
        cls = a_class({"tracka": kept(made_up(1, 40, FIXED_A, fills=[1.0]))}, start={"fill": RATE, "from": "game"})
        figs = pb.class_figures(cls)
        self.assertNotIn("fill", figs)
        self.assertEqual((figs["start"]["fill"], figs["start"]["from"]), (RATE, "game"))
        self.assertAlmostEqual(figs["tracks"]["tracka"]["fixed"]["v"], FIXED_A, delta=0.3)
        assumed = pb.class_figures(a_class({"tracka": kept(made_up(1, 40, FIXED_A, fills=[1.0]))}))
        self.assertEqual((assumed["start"]["fill"], assumed["start"]["from"]), (pb.START["fill"], "assumed"))

    # -- the swap --------------------------------------------------------------------------------
    def _swaps(self, n, swap_s, fill=0.2):
        """`n` stops with a driver swap at track A. A swap goes on alongside the fuel, so the stand
        is the longer of the two: the 8 s base and the fill, or the swap."""
        rnd = random.Random(9)
        out = []
        for i in range(n):
            tyres = 4 if i % 2 else 0
            stand = max(8.0 + RATE * fill, swap_s)
            y = 20.0 + stand + (T4 if tyres else 0.0) + rnd.uniform(-0.3, 0.3)
            out.append([round(y, 1), fill, round(fill * 0.8, 3), tyres, 1, "o", 0, 2])
        return out

    def test_a_driver_swap_is_found_from_short_fills(self):
        figs = pb.class_figures(a_class({"tracka": kept(made_up(1, 60, FIXED_A), "o") + self._swaps(8, 25.0)}))
        self.assertAlmostEqual(figs["swap"]["v"], 25.0, delta=0.5)
        self.assertEqual((figs["swap"]["n"], figs["swap"]["src"], figs["swap"]["sure"]), (8, "online", "medium"))
        # The swap stops never reach the fit of the fill and the tyres (a swap is fitted apart).
        self.assertAlmostEqual(figs["fill"]["v"], RATE, delta=0.4)

    def test_a_swap_is_not_learnt_from_too_few_or_from_long_fills(self):
        plain = kept(made_up(1, 60, FIXED_A), "o")
        few = pb.class_figures(a_class({"tracka": plain + self._swaps(4, 25.0)}))
        self.assertNotIn("swap", few)
        # On a long fill the fuel takes longer than the swap: the stop says nothing about the swap.
        long = pb.class_figures(a_class({"tracka": plain + self._swaps(8, 25.0, fill=0.8)}))
        self.assertNotIn("swap", long)
        # A swap quicker than the fuel that went in beside it: the fuel set the time, not the swap.
        quick = pb.class_figures(a_class({"tracka": plain + self._swaps(8, 12.0)}))
        self.assertNotIn("swap", quick)

    def test_a_swap_that_its_stops_do_not_agree_on_is_not_used(self):
        """PB3-5. The swap's own limit: a give or take over 2 s (a tenth of the starting 20 s) is
        "low". Swap stops only count when they agree to within SWAP_AGREE_S (6 s), and five within
        6 s of one another cannot be further apart than a give or take of 1.2 s, so today the limit
        is never reached: the widest swap there can be is still used. It is pinned here with the
        stops let agree twice as widely, so a wider SWAP_AGREE_S one day cannot let a swap that
        could be anything through."""
        plain = kept(made_up(1, 60, FIXED_A, slow=0.0), "o")

        def swap(offsets, swap_s=30.0):
            """A swap of `swap_s` s over a 20 s pit lane on a short fill, each stop off by so much."""
            stops = [[round(20.0 + swap_s + d, 1), 0.2, 0.16, 0, 1, "o", 0, 2] for d in offsets]
            return pb.class_figures(a_class({"tracka": plain + stops})).get("swap")
        self.assertEqual(pb.too_wide(pb.START["swap"], 30.0), 2.0)
        widest = swap((-3.0, -3.0, 0.0, 3.0, 3.0))                            # as far apart as five that agree can be
        self.assertEqual((widest["v"], widest["n"], widest["se"], widest["sure"]), (30.0, 5, 1.2, "medium"))
        self.assertLess(widest["se"], pb.SE_MAX_S)
        self.assertIsNone(swap((-5.5, -3.0, 0.0, 3.0, 5.5)))                  # further apart: they do not agree
        with mock.patch.object(pb, "SWAP_AGREE_S", 12.0):
            under = swap((-5.5, -3.0, 0.0, 3.0, 5.5))
            self.assertEqual((under["v"], under["se"], under["sure"]), (30.0, 1.77, "medium"))      # over 1.5 s, under 2
            self.assertTrue(pb.usable(under))
            over = swap((-6.0, -6.0, 0.0, 6.0, 6.0))
            self.assertEqual((over["v"], over["se"], over["sure"]), (30.0, 2.4, "low"))              # over 2 s, under 3
            self.assertFalse(pb.usable(over))
            # A swap that is not sure is no part of a stand: the starting 20 s stays.
            stops = [[round(20.0 + 30.0 + d, 1), 0.2, 0.16, 0, 1, "o", 0, 2] for d in (-6.0, -6.0, 0.0, 6.0, 6.0)]
            v = a_view(pb.class_figures(a_class({"tracka": plain + stops})))
            self.assertEqual(v.stand("Hyper", 0.1, 0, True, base_s=8.0)[0], pb.START["swap"])
            self.assertEqual(v.model("Hyper", PitModel()).swap_s, PitModel().swap_s)

    # -- the repair ------------------------------------------------------------------------------
    def _repairs(self, n):
        """Stops after contact at track A, a half fill and no tyres, 20, 23, 26 ... s over."""
        return [[round(FIXED_A + RATE * 0.5 + 20.0 + 3.0 * i, 1), 0.5, 0.4, 0, 0, "o", 1, 3] for i in range(n)]

    def test_a_repair_is_what_stops_after_contact_took_over_their_expected_time(self):
        cls = a_class({"tracka": kept(made_up(1, 60, FIXED_A), "o")}, repair={"tracka": self._repairs(7)})
        figs = pb.class_figures(cls)
        self.assertAlmostEqual(figs["repair"]["v"], 29.0, delta=0.5)         # the middle of 20 ... 38
        self.assertEqual((figs["repair"]["n"], figs["repair"]["src"]), (7, "online"))
        self.assertAlmostEqual(figs["repair"]["lo"], 24.5, delta=0.5)
        self.assertAlmostEqual(figs["repair"]["hi"], 33.5, delta=0.5)

    def test_a_repair_is_not_learnt_from_four_stops_or_from_contact_that_cost_nothing(self):
        plain = kept(made_up(1, 60, FIXED_A), "o")
        few = pb.class_figures(a_class({"tracka": plain}, repair={"tracka": self._repairs(4)}))
        self.assertNotIn("repair", few)
        # Ten stops after a touch that took no longer than any other: no repair was done.
        touched = kept(made_up(7, 10, FIXED_A, slow=0.0), "o", contacts=1)
        none = pb.class_figures(a_class({"tracka": plain + touched}))
        self.assertNotIn("repair", none)
        # Six stops after contact that took 5 s longer: under REPAIR_OVER_S, a slow stop, not a repair.
        slight = [[round(FIXED_A + RATE * 0.5 + 5.0, 1), 0.5, 0.4, 0, 0, "o", 1, 3] for _ in range(6)]
        self.assertNotIn("repair", pb.class_figures(a_class({"tracka": plain}, repair={"tracka": slight})))

    # -- the pit lane and the base ---------------------------------------------------------------
    def test_drive_throughs_that_agree_give_the_pit_lane_and_then_the_base(self):
        """A drive-through's whole loss is the pit lane. Five that agree at track A (20 s) split its
        28 s fixed part into the lane and an 8 s base; the base then gives track B its lane too."""
        cls = a_class({"tracka": kept(made_up(1, 60, FIXED_A), "o"), "trackb": kept(made_up(2, 40, FIXED_B), "o")},
                      lanes={"tracka": [[v, "o", 4] for v in (19.6, 19.8, 20.0, 20.2, 20.4, 33.0)]})
        figs = pb.class_figures(cls)
        lane = figs["tracks"]["tracka"]["lane"]
        self.assertEqual((lane["v"], lane["n"], lane["how"]), (20.0, 5, "drive-throughs"))   # the 33 s one was held up
        self.assertAlmostEqual(figs["base"]["v"], 8.0, delta=0.3)
        self.assertEqual(figs["base"]["how"], "drive-throughs")
        self.assertTrue(pb.usable(figs["base"]))
        there = figs["tracks"]["trackb"]["lane"]
        self.assertEqual(there["how"], "stops less the base")
        self.assertAlmostEqual(there["v"], FIXED_B - 8.0, delta=0.5)

    def test_three_drive_throughs_give_a_lane_but_not_a_base_sure_enough_to_use(self):
        cls = a_class({"tracka": kept(made_up(1, 60, FIXED_A), "o"), "trackb": kept(made_up(2, 40, FIXED_B), "o")},
                      lanes={"tracka": [[20.0, "o", 4], [20.4, "o", 4], [19.8, "a", 4]],
                             "trackc": [[25.0, "a", 5], [25.5, "a", 5], [26.0, "a", 5]]})
        figs = pb.class_figures(cls)
        self.assertEqual(figs["tracks"]["tracka"]["lane"]["v"], 20.0)
        self.assertEqual(figs["base"]["sure"], "low")
        self.assertFalse(pb.usable(figs["base"]))
        self.assertNotIn("lane", figs["tracks"]["trackb"])               # nothing sure to take off its fixed part
        # A track with drive-throughs and no stops yet still has its lane.
        self.assertEqual(figs["tracks"]["trackc"], {"lane": figs["tracks"]["trackc"]["lane"]})
        self.assertEqual(figs["tracks"]["trackc"]["lane"]["v"], 25.5)

    def test_drive_throughs_that_do_not_agree_or_are_longer_than_a_whole_stop_give_no_lane(self):
        service = {"tracka": kept(made_up(1, 60, FIXED_A), "o")}
        two = pb.class_figures(a_class(service, lanes={"tracka": [[20.0, "o", 4], [20.4, "o", 4]]}))
        self.assertNotIn("lane", two["tracks"]["tracka"])
        apart = pb.class_figures(a_class(service, lanes={"tracka": [[15.0, "o", 4], [20.4, "o", 4], [26.0, "o", 4]]}))
        self.assertNotIn("lane", apart["tracks"]["tracka"])
        # A "lane" of 40 s where a whole stop's fixed part is 28 s: not the lane.
        longer = pb.class_figures(a_class(service, lanes={"tracka": [[40.0, "o", 4], [40.2, "o", 4], [40.4, "o", 4]]}))
        self.assertNotIn("lane", longer["tracks"]["tracka"])
        self.assertNotIn("base", longer)

    def _four_tracks(self, gaps, fixed=(28.0, 35.0, 31.0, 33.0), start=None):
        """PB3-5. Clean online stops at four tracks (their fixed parts `fixed`) and three
        drive-throughs that agree at each of the first three, each track's lane `gaps` shorter than
        its fixed part: the three differences are what the base is worked out from. The fourth
        track has no drive-through: its lane can only be its stops less the base."""
        names = ("tracka", "trackb", "trackc", "trackd")
        service = {t: kept(clean(40, f), "o") for t, f in zip(names, fixed)}
        lanes = {t: [[round(f - gap + x, 1), "o", 4] for x in (-0.1, 0.0, 0.1)] for t, f, gap in zip(names, fixed, gaps)}
        return pb.class_figures(a_class(service, lanes=lanes, **({"start": start} if start else {})))

    def test_drive_throughs_at_three_tracks_that_do_not_agree_on_the_base_give_none(self):
        """PB3-5. The base from drive-throughs is the middle of each track's fixed part less its
        lane. Where the tracks' differences spread by 2 s (5.5, 8 and 10.5 s) the base could be
        anything between: over the second and a half a base of 8 s may be out, so it is "low", it
        is no base, and it splits no other track's stops into a lane. (The limit was a tenth of the
        figure and at most 3 s before PB-2, and nothing pinned the new one.)"""
        apart = self._four_tracks((5.5, 8.0, 10.5))
        self.assertEqual((apart["base"]["v"], apart["base"]["n"], apart["base"]["tracks"]), (8.0, 9, 3))
        self.assertAlmostEqual(apart["base"]["se"], 2.04, delta=0.03)
        self.assertEqual(apart["base"]["sure"], "low")
        self.assertFalse(pb.usable(apart["base"]))
        self.assertEqual(set(apart["tracks"]["trackd"]), {"fixed", "beside"})  # no lane split off there
        self.assertEqual(apart["tracks"]["tracka"]["lane"]["how"], "drive-throughs")    # its own drive-throughs stay
        v = a_view(apart, track="trackd")
        self.assertIsNone(v.lane("Hyper"))
        self.assertIsNone(v.part("Hyper", "base"))
        self.assertNotIn("lane_s", pb.prompt_block(v, "Hyper", None, [])["pit"])
        # Just over the second and a half, and just under it.
        over = self._four_tracks((6.0, 8.0, 10.0))
        self.assertAlmostEqual(over["base"]["se"], 1.63, delta=0.03)
        self.assertFalse(pb.usable(over["base"]))
        self.assertNotIn("lane", over["tracks"]["trackd"])
        under = self._four_tracks((6.2, 8.0, 9.8))
        self.assertAlmostEqual(under["base"]["se"], 1.47, delta=0.03)
        self.assertEqual((under["base"]["v"], under["base"]["sure"], under["base"]["how"]), (8.0, "medium", "drive-throughs"))
        lane = under["tracks"]["trackd"]["lane"]
        self.assertEqual((lane["v"], lane["how"]), (25.0, "stops less the base"))
        self.assertEqual(a_view(under, track="trackd").lane("Hyper")["v"], 25.0)
        # The limit is a tenth of the base's starting value where that is over the second and a
        # half: a class whose game gives a base of 20 s may have one 1.8 s out, not one 2.4 s out.
        game = {"base": 20.0, "from": "game"}
        long_fixed = (45.0, 50.0, 48.0, 47.0)
        self.assertEqual(pb.too_wide(20.0, 20.0), 2.0)
        ok = self._four_tracks((18.0, 20.0, 22.4), long_fixed, game)
        self.assertAlmostEqual(ok["base"]["se"], 1.8, delta=0.03)
        self.assertEqual((ok["base"]["v"], ok["base"]["sure"]), (20.0, "medium"))
        self.assertEqual(ok["tracks"]["trackd"]["lane"]["v"], 27.0)
        wide = self._four_tracks((17.0, 20.0, 23.0), long_fixed, game)
        self.assertAlmostEqual(wide["base"]["se"], 2.45, delta=0.03)          # under the fixed part's 3 s: still no base
        self.assertFalse(pb.usable(wide["base"]))
        self.assertNotIn("lane", wide["tracks"]["trackd"])
        # ... and never a tenth of the base itself where that is the larger: a "base" that comes out
        # at 25 s for a class that starts at 8 s does not loosen its own limit to 2.5 s.
        self.assertEqual(pb.too_wide(pb.START["base"], 25.0), pb.SE_MAX_S)
        high = self._four_tracks((22.6, 25.0, 27.4), long_fixed)
        self.assertEqual(high["base"]["v"], 25.0)
        self.assertAlmostEqual(high["base"]["se"], 1.96, delta=0.03)
        self.assertFalse(pb.usable(high["base"]))
        self.assertNotIn("lane", high["tracks"]["trackd"])

    def test_a_lane_from_stops_less_the_base_is_no_surer_than_a_tenth_of_itself(self):
        """PB3-5. A track's fixed part may be up to a tenth of itself out (2.8 s of 28) and still
        be a figure. The pit lane worked out from it (the fixed part less the base, 20 s here) is a
        shorter figure with the same give or take: over a tenth of the lane (2 s) it is not sure
        enough, so there is no lane though there is a fixed part. The sums are stood in for here
        (three tracks whose fixed part is 28 s give or take 1.9, 2.1 and 2.9 s, and live stands
        with a base of 8 s), so each limit is met from both sides."""
        stops = clean(40, FIXED_A, tyres=(0,))
        names = ("tracka", "trackb", "trackc")
        service = {t: kept(stops, "o") for t in names} | {pb.STAND: kept(stops, "o")}
        made = {"beta": {"fill": RATE}, "se": {"fill": 0.5}, "sd": 1.0, "kept": [],
                "fixed": {"tracka": 28.0, "trackb": 28.0, "trackc": 28.0, pb.STAND: 8.0},
                "fse": {"tracka": 1.9, "trackb": 2.1, "trackc": 2.9, pb.STAND: 0.4},
                "n": {"tracka": 40, "trackb": 40, "trackc": 40, pb.STAND: 40},
                "gsd": {"tracka": 1.0, "trackb": 1.0, "trackc": 1.0, pb.STAND: 1.0},
                "count": {"fill": 117, "tyres4": 0, "tyres2": 0}, "held": {"tyres4": 18.0, "tyres2": 8.0}}
        with mock.patch.object(pb, "_fit_set", return_value=made):
            figs = pb.class_figures(a_class(service))
        self.assertEqual((figs["base"]["v"], figs["base"]["how"], figs["base"]["sure"]), (8.0, "live stands", "high"))
        self.assertEqual([round(pb.too_wide(28.0, 28.0), 6), pb.too_wide(20.0, 20.0)], [2.8, 2.0])
        a, b = figs["tracks"]["tracka"], figs["tracks"]["trackb"]
        self.assertNotIn("trackc", figs["tracks"])                            # 2.9 s: over a tenth of the fixed part itself
        self.assertEqual([(x["fixed"]["v"], x["fixed"]["se"], pb.usable(x["fixed"])) for x in (a, b)],
                         [(28.0, 1.9, True), (28.0, 2.1, True)])
        self.assertEqual([(x["lane"]["v"], x["lane"]["se"], x["lane"]["how"], x["lane"]["sure"]) for x in (a, b)],
                         [(20.0, 1.9, "stops less the base", "medium"), (20.0, 2.1, "stops less the base", "low")])
        self.assertEqual(a_view(figs, track="tracka").lane("Hyper")["v"], 20.0)         # over 1.5 s, under a tenth: a lane
        at_b = a_view(figs, track="trackb")
        self.assertIsNone(at_b.lane("Hyper"))                                 # over a tenth of the lane: none
        self.assertEqual(at_b.total("Hyper", 1.0, 0)[0], 28.0 + RATE)         # ... though the whole stop there is known
        pit = pb.prompt_block(at_b, "Hyper", None, [])["pit"]
        self.assertEqual(pit["lane_plus_base_s"][0], 28.0)
        self.assertNotIn("lane_s", pit)

    def test_live_stand_times_give_the_base(self):
        """A stand timed in the box has no pit lane in it: its fixed part is the base alone (6 s here),
        and with the base known every track's fixed part gives its lane."""
        stands = [[round(6.0 + RATE * fill + (T4 if i % 2 else 0.0), 1), fill, round(fill * 0.8, 3), 4 if i % 2 else 0, 0, "p", 0, 6]
                  for i, fill in enumerate((0.3, 0.5, 0.7, 0.9, 1.0, 0.4, 0.6, 0.8))]
        cls = a_class({"tracka": kept(made_up(1, 60, FIXED_A), "o"), pb.STAND: stands})
        figs = pb.class_figures(cls)
        self.assertAlmostEqual(figs["base"]["v"], 6.0, delta=0.3)
        self.assertEqual((figs["base"]["how"], figs["base"]["n"]), ("live stands", 8))
        self.assertNotIn(pb.STAND, figs["tracks"])
        self.assertAlmostEqual(figs["tracks"]["tracka"]["lane"]["v"], FIXED_A - 6.0, delta=0.4)
        self.assertEqual(figs["samples"]["own"], 0)       # a stand is not a second stop: only totals are counted

    def test_a_stop_timed_live_carries_a_tyre_time_once(self):
        """PB-5 (SUMS-4). A stop timed live is in the fit twice, as its whole loss and as its stand,
        but it is one stop: ten of our own, five of them with tyres, carry the tyre time five times
        over, not ten, and nine of them (four with tyres) are too few to show one."""
        own = clean(10, FIXED_A, tyres=(0, 4))
        stands = [(round(y - 20.0, 1), fill, t, bad) for y, fill, t, bad in own]      # the same stops, less a 20 s lane
        got = pb.fit(rows("tracka", own) + rows(pb.STAND, stands))
        self.assertEqual(got["n"], {"tracka": 10, pb.STAND: 10})
        self.assertEqual(got["count"], {"fill": 9, "tyres4": 5, "tyres2": 0})
        figs = pb.class_figures(a_class({"tracka": kept(own, "p"), pb.STAND: kept(stands, "p")}))
        self.assertEqual((figs["tyres4"]["n"], figs["fill"]["n"]), (5, 9))
        self.assertAlmostEqual(figs["tyres4"]["v"], T4, delta=0.2)
        figs = pb.class_figures(a_class({"tracka": kept(own[:9], "p"), pb.STAND: kept(stands[:9], "p")}))
        self.assertNotIn("tyres4", figs)                  # four with tyres, each timed both ways: still four

    def test_a_fixed_part_or_a_base_that_is_not_sure_is_left_out_and_gives_no_lane(self):
        """PB-5 (SUMS-1). Forty of our own stops, each timed both ways, with the tyres only ever on
        the long fills: the fill could be anything, so the track's fixed part and the base of the
        stands are known no better than to 3 s and more. Neither is a figure: no fixed part at the
        track, no base, no pit lane worked out from either, and no whole stop."""
        totals = self._moving_together(0, 24, 16)
        stands = [(round(y - 22.0, 1), fill, t, bad) for y, fill, t, bad in totals]      # the same stops, less a 22 s lane
        service = {"tracka": kept(totals, "p"), pb.STAND: kept(stands, "p")}
        got = pb.fit(rows("tracka", totals) + rows(pb.STAND, stands))
        self.assertGreater(got["fse"]["tracka"], pb.FIXED_SE_MAX_S)
        self.assertGreater(got["fse"][pb.STAND], pb.FIXED_SE_MAX_S)
        self.assertGreaterEqual(got["n"][pb.STAND], pb.SURE_N)                # stands enough, by the count
        figs = pb.class_figures(a_class(service))
        self.assertNotIn("base", figs)
        self.assertEqual(figs["tracks"], {})
        v = a_view(figs)
        self.assertIsNone(v.lane("Hyper"))
        self.assertIsNone(v.total("Hyper", 1.0, 0))
        self.assertEqual(v.model("Hyper", PitModel(base_s=7.0)).base_s, 7.0)
        self.assertIsNone(v.summary()["classes"]["Hyper"]["track"])
        # With drive-throughs the lane is theirs alone: no base from a fixed part that is not sure,
        # and no fixed part beside the lane.
        lanes = {"tracka": [[x, "o", 4] for x in (21.8, 21.9, 22.0, 22.0, 22.1, 22.2)]}
        figs = pb.class_figures(a_class(service, lanes=lanes))
        self.assertNotIn("base", figs)
        self.assertEqual(set(figs["tracks"]["tracka"]), {"lane"})
        self.assertEqual((figs["tracks"]["tracka"]["lane"]["v"], figs["tracks"]["tracka"]["lane"]["how"]), (22.0, "drive-throughs"))
        # PB-2. The base of a stand starts at 8 s, so its limit stays a second and a half: the 3 s a
        # track's fixed part may have would give a base of 2.8 s, 13.3 s or 15.7 s here (true 8).
        for seed in (4, 9, 25):
            totals = self._moving_together(seed, 24, 16)
            stands = [(round(y - 22.0, 1), fill, t, bad) for y, fill, t, bad in totals]
            got = pb.fit(rows("tracka", totals) + rows(pb.STAND, stands))
            self.assertTrue(pb.SE_MAX_S < got["fse"][pb.STAND] < pb.FIXED_SE_MAX_S, seed)
            figs = pb.class_figures(a_class({"tracka": kept(totals, "p"), pb.STAND: kept(stands, "p")}))
            self.assertNotIn("base", figs, seed)
            self.assertEqual(a_view(figs).model("Hyper", PitModel(base_s=7.0)).base_s, 7.0, seed)

    # -- a whole stop adds up ----------------------------------------------------------------------
    def _mostly(self, n_with, n_without, t4, seed=1):
        """Clean stops at track A, `n_with` of them with four tyres (taking `t4` s) and `n_without`
        with none."""
        return (made_up(seed, n_with, FIXED_A, t4=t4, tyres=[4], slow=0.0)
                + made_up(seed + 50, n_without, FIXED_A, tyres=[0], slow=0.0))

    def test_a_whole_stop_with_tyres_is_what_such_stops_took_though_the_tyre_time_is_not_shown(self):
        """PB-1. Thirty clean stops with four tyres and three without, by an AI crew that really
        changes them in 10 s. Three without are too few to show a tyre time, so there is none and
        the model keeps the starting 18 s. But the track's fixed part was fitted beside the 10 s the
        sums worked out: with the starting 18 s put back beside it every stop with tyres came out
        8 s long (87.6 s against a true 80 in the verifier's set, 6 s short for a crew at 24 s), the
        fixed part marked "high". The tyre time is kept with the fixed part and a whole stop is
        worked out with the pair, its give or take in the range."""
        for t4, n_with, n_without, src in ((10.0, 30, 3, "a"), (10.0, 30, 4, "a"), (24.0, 40, 4, "o"),
                                           (10.0, 3, 30, "a"), (24.0, 4, 40, "o")):
            with self.subTest(tyres=t4, stops=(n_with, n_without)):
                figs = pb.class_figures(a_class({"tracka": kept(self._mostly(n_with, n_without, t4), src)}))
                v = a_view(figs)
                # Still no figure of its own: not in the model, on the screens or in the question.
                self.assertNotIn("tyres4", figs)
                self.assertEqual(v.model("Hyper", PitModel()).tyres4_s, 18.0)
                row = v.summary()["classes"]["Hyper"]
                self.assertIsNone(row["tyres4"])
                self.assertEqual(set(row["track"]), {"fixed"})
                self.assertNotIn("tyres4_s", pb.prompt_block(v, "Hyper", None, [])["pit"])
                beside = figs["tracks"]["tracka"]["beside"]["tyres4"]
                self.assertAlmostEqual(beside["v"], t4, delta=0.6)
                self.assertEqual((beside["n"], beside["sure"]), (min(n_with, n_without), "low"))
                with_four, with_none = v.total("Hyper", 1.0, 4), v.total("Hyper", 1.0, 0)
                self.assertAlmostEqual(with_four[0], FIXED_A + RATE + t4, delta=1.0)
                self.assertAlmostEqual(with_none[0], FIXED_A + RATE, delta=1.0)
                # What is not sure about the tyre time is in the whole stop's range: on so few stops
                # a side, half the gap to the starting 18 s (PB3-2), on the side that is unsure
                # (PB4-2). Few stops WITH tyres: on the tyre time, so on a stop with tyres. Few
                # WITHOUT: thirty stops show what a stop with tyres takes, which is as sure as the
                # fit says, and the half gap is on the stop with none.
                half_gap = 0.5 * abs(beside["v"] - 18.0)
                plain = (max(figs["sd"], 1.0) ** 2 + figs["tracks"]["tracka"]["fixed"]["se"] ** 2) ** 0.5
                if n_with < n_without:
                    self.assertEqual(beside["few"], "with")
                    self.assertNotIn("se_without", beside)
                    self.assertAlmostEqual(beside["se"], half_gap, delta=0.011)
                    self.assertAlmostEqual(with_none[1], plain)
                else:
                    self.assertEqual(beside["few"], "without")
                    self.assertLess(beside["se"], 0.5)                        # the fit's own
                    self.assertAlmostEqual(beside["se_without"], half_gap, delta=0.011)
                    self.assertAlmostEqual(with_none[1], (plain ** 2 + beside["se_without"] ** 2) ** 0.5)
                    self.assertLess(with_four[1], 1.5)
                self.assertAlmostEqual(with_four[1], (plain ** 2 + beside["se"] ** 2) ** 0.5)
                # No stand was timed in the box here, so no base was fitted beside this tyre time
                # and none is kept with one: the stand takes today's base and the starting tyre
                # time, as the model's. (Where live stands gave the base it was fitted beside the
                # same tyre time as the track's fixed part, and the stand takes it: the next test.)
                self.assertNotIn("base", figs)
                self.assertNotIn("base_beside", figs)
                self.assertAlmostEqual(v.stand("Hyper", 1.0, 4, base_s=8.0)[0], 8.0 + RATE + 18.0, delta=0.6)

    def _timed_live(self, n_with, n_without, t4, src):
        """PB3-1's stops: `n_with` with four tyres (taking `t4` s) and `n_without` with none, at a
        track with a 22 s pit lane and an 8 s base (30 s fixed), 40 s a whole fill, each also timed
        live in the box (the same stop less the lane). The book's service rows of the class."""
        totals = (made_up(1, n_with, 30.0, rate=40.0, t4=t4, tyres=[4], slow=0.0)
                  + made_up(51, n_without, 30.0, rate=40.0, tyres=[0], slow=0.0))
        stands = [(round(y - 22.0, 1), fill, t, bad) for y, fill, t, bad in totals]
        return {"tracka": kept(totals, src), pb.STAND: kept(stands, src)}

    def test_a_stand_with_tyres_is_what_such_stands_took_where_live_stands_gave_the_base(self):
        """PB3-1. Thirty stops with four tyres and three without, every one also timed live in the
        box (a 22 s lane, an 8 s base, 40 s a whole fill). The base comes out right from the live
        stands, but it was fitted beside the tyre time the sums worked out, exactly as the track's
        fixed part was: with the starting 18 s put back beside it a stand with tyres was 65.6 s
        against a true 58 for a crew at 10 s (and 6 s short for an online crew at 24 s), in 50 of
        50 sets, and the stand is what the Engineer's sums take for a rival's stop. The tyre time
        is kept with the base as well, and the stand takes it, its give or take in the range. The
        pit lane and the stand are then the whole stop, whatever the fill and the tyres."""
        for t4, n_with, n_without, src in ((10.0, 30, 3, "a"), (24.0, 30, 3, "o"), (10.0, 3, 30, "a"), (24.0, 40, 4, "o")):
            with self.subTest(tyres=t4, stops=(n_with, n_without), src=src):
                figs = pb.class_figures(a_class(self._timed_live(n_with, n_without, t4, src)))
                v = a_view(figs)
                self.assertNotIn("tyres4", figs)                              # still no figure of its own
                self.assertEqual(v.model("Hyper", PitModel()).tyres4_s, 18.0)
                self.assertEqual(figs["base"]["how"], "live stands")
                self.assertTrue(pb.usable(figs["base"]))
                self.assertAlmostEqual(figs["base"]["v"], 8.0, delta=0.3)
                self.assertEqual(figs["base_beside"], figs["tracks"]["tracka"]["beside"])
                self.assertEqual(set(figs["base_beside"]), {"tyres4"})
                self.assertAlmostEqual(figs["base_beside"]["tyres4"]["v"], t4, delta=0.6)
                # The stand: the caller's base is not used (one is learnt), and the tyres are the
                # crew's own, not the starting 18 s.
                with_four, with_none = v.stand("Hyper", 1.0, 4, base_s=5.0), v.stand("Hyper", 1.0, 0, base_s=5.0)
                self.assertAlmostEqual(with_four[0], 8.0 + 40.0 + t4, delta=1.0)
                self.assertAlmostEqual(with_none[0], 8.0 + 40.0, delta=1.0)
                # The give or take is on the side that is unsure (PB4-2), in the stand as in the
                # whole stop: on the stand with tyres where the stops with tyres are the few, on
                # the stand with none where the stops without are.
                with_, plain, few_with = figs["base_beside"]["tyres4"], max(figs["sd"], 1.0), n_with < n_without
                self.assertEqual(with_["few"], "with" if few_with else "without")
                self.assertAlmostEqual(with_four[1], (plain ** 2 + with_["se"] ** 2) ** 0.5)
                self.assertAlmostEqual(with_none[1], plain if few_with else (plain ** 2 + with_["se_without"] ** 2) ** 0.5)
                self.assertEqual(with_four[1] > 3.0, few_with)
                self.assertEqual(with_none[1] > 3.0, not few_with)
                self.assertLess(abs(with_four[0] - (8.0 + 40.0 + t4)), 2 * with_four[1])
                self.assertAlmostEqual(v.service("Hyper", 1.0, 4)[0] + figs["base"]["v"], with_four[0])
                self.assertAlmostEqual(v.total("Hyper", 1.0, 4)[0], 30.0 + 40.0 + t4, delta=1.0)
                # The lane (this track's stops less that base) and the stand are the whole stop.
                lane = v.lane("Hyper")
                self.assertEqual(lane["how"], "stops less the base")
                self.assertAlmostEqual(lane["v"], 22.0, delta=0.3)
                for fill in (None, 0.0, 0.25, 0.6, 1.0):
                    for tyres in (0, 1, 2, 3, 4):
                        for swap in (False, True):
                            stand, total = v.stand("Hyper", fill, tyres, swap, base_s=5.0), v.total("Hyper", fill, tyres, swap)
                            self.assertAlmostEqual(lane["v"] + stand[0], total[0], places=6, msg=(fill, tyres, swap))
                            self.assertLessEqual(stand[1], total[1] + 1e-9, (fill, tyres, swap))

    def test_a_base_that_is_not_the_live_stands_own_has_no_tyre_time_kept_with_it(self):
        """PB3-1, and what it must not touch. A base worked out from drive-throughs was not fitted
        beside anything, and a stand never takes that base (SUMS-6): no tyre time is kept with
        it, and the stand keeps the starting figure while the whole stop takes the track's pair."""
        service = {"tracka": self._timed_live(30, 3, 10.0, "a")["tracka"]}
        lanes = {"tracka": [[x, "a", 4] for x in (21.8, 21.9, 22.0, 22.0, 22.1, 22.2)]}
        figs = pb.class_figures(a_class(service, lanes=lanes))
        self.assertEqual(figs["base"]["how"], "drive-throughs")
        self.assertTrue(pb.usable(figs["base"]))
        self.assertNotIn("base_beside", figs)
        v = a_view(figs)
        self.assertAlmostEqual(v.stand("Hyper", 1.0, 4, base_s=8.0)[0], 8.0 + 40.0 + 18.0, delta=0.6)
        self.assertAlmostEqual(v.total("Hyper", 1.0, 4)[0], 30.0 + 40.0 + 10.0, delta=1.0)
        # Too few live stands to give a base (four): none, and nothing kept with it.
        few = self._timed_live(30, 3, 10.0, "a")
        few[pb.STAND] = few[pb.STAND][:2] + few[pb.STAND][-2:]
        figs = pb.class_figures(a_class(few))
        self.assertNotIn("base", figs)
        self.assertNotIn("base_beside", figs)
        self.assertAlmostEqual(a_view(figs).stand("Hyper", 1.0, 4, base_s=8.0)[0], 8.0 + 40.0 + 18.0, delta=1.0)

    def test_two_tyres_never_take_longer_than_the_four_kept_beside(self):
        """PB3-4. A crew that changes four tyres in 6 s, thirty stops with them and three without:
        the 6 s is kept beside the fixed part, but no stop took two tyres, so two fell back to 0.45
        of the starting 18 s (8.1 s) and a whole stop with two tyres came out longer than one with
        four (78.6 s against 75.9). Two tyres take 0.45 of the four that is kept."""
        figs = pb.class_figures(a_class(self._timed_live(30, 3, 6.0, "a")))
        beside = figs["tracks"]["tracka"]["beside"]
        self.assertEqual(set(beside), {"tyres4"})
        self.assertAlmostEqual(beside["tyres4"]["v"], 6.0, delta=0.6)
        self.assertLess(beside["tyres4"]["v"], 0.45 * 18.0)                  # under what two tyres took before
        v = a_view(figs)
        none, two, four = (v.total("Hyper", 1.0, t) for t in (0, 2, 4))
        self.assertLess(none[0], two[0])
        self.assertLess(two[0], four[0])
        self.assertAlmostEqual(two[0], none[0] + pb.TWO_OF_FOUR * beside["tyres4"]["v"])
        self.assertAlmostEqual(v.total("Hyper", 1.0, 1)[0], two[0])           # one wheel: as two
        # Its range: a stop with two tyres is 0.45 a stop with four and 0.55 one with none, and
        # here the three stops without are the few, so the stop with none is the unsure one (PB4-2).
        four_, plain = beside["tyres4"], (max(figs["sd"], 1.0) ** 2 + figs["tracks"]["tracka"]["fixed"]["se"] ** 2) ** 0.5
        self.assertEqual(four_["few"], "without")
        self.assertAlmostEqual(four_["se_without"], 0.5 * (18.0 - four_["v"]), delta=0.011)
        self.assertAlmostEqual(four[1], (plain ** 2 + four_["se"] ** 2) ** 0.5)
        self.assertAlmostEqual(none[1], (plain ** 2 + four_["se_without"] ** 2) ** 0.5)
        self.assertAlmostEqual(two[1], (plain ** 2 + (0.45 * four_["se"]) ** 2 + (0.55 * four_["se_without"]) ** 2) ** 0.5)
        self.assertTrue(four[1] < two[1] < none[1])
        # ... and the stand, where live stands gave the base (PB3-1).
        s_none, s_two, s_four = (v.stand("Hyper", 1.0, t, base_s=8.0) for t in (0, 2, 4))
        self.assertLess(s_none[0], s_two[0])
        self.assertLess(s_two[0], s_four[0])
        self.assertAlmostEqual(s_two[0], s_none[0] + pb.TWO_OF_FOUR * figs["base_beside"]["tyres4"]["v"])
        # Stops with two tyres that the sums could work out keep their own time, as before.
        both = pb.class_figures(a_class(self._timed_live(30, 3, 6.0, "a")
                                        | {"trackb": kept(made_up(7, 12, 35.0, rate=40.0, t2=4.0, tyres=[2, 0], slow=0.0))}))
        self.assertAlmostEqual(both["tracks"]["tracka"]["beside"]["tyres2"]["v"], 4.0, delta=0.6)
        self.assertAlmostEqual(a_view(both).total("Hyper", 1.0, 2)[0], 30.0 + 40.0 + 4.0, delta=1.0)

    def test_a_tyre_time_kept_on_few_stops_has_a_give_or_take_that_covers_one_slow_stop(self):
        """PB3-2. An online crew that really takes the starting 18 s: thirty clean stops without
        tyres and three with, two of those 20 and 21 s slow. The two slow stops agree, so the clean
        one is the stop left out and the tyre time kept beside the fixed part is 38.5 s on two
        stops, with a give or take of a tenth of a second by the fit's own word: a whole stop with
        tyres 20 s too long and sure of itself (in 300 made-up sets with three stops in ten slow,
        26 were over 5 s out, every one outside twice its give or take; with the starting figure
        left alone, none). The give or take of a tyre time kept on so few stops is at least half
        the gap to the starting figure, so what one slow stop could bring is inside the range."""
        true = FIXED_A + RATE + 18.0
        stops = clean(30, FIXED_A, tyres=(0,)) + [(round(FIXED_A + RATE * 0.5 + 18.0, 1), 0.5, 4, False),
                                                  (round(FIXED_A + RATE * 0.7 + 18.0 + 20.0, 1), 0.7, 4, True),
                                                  (round(FIXED_A + RATE * 0.9 + 18.0 + 21.0, 1), 0.9, 4, True)]
        got = pb.fit(rows("tracka", stops))
        self.assertEqual(got["kept"][-3:], [False, True, True])               # the clean one is outvoted
        self.assertEqual(got["count"]["tyres4"], 2)
        self.assertLess(got["se"]["tyres4"], 0.5)                             # ... and the fit is sure of the other two
        figs = pb.class_figures(a_class({"tracka": kept(stops, "o")}))
        beside = figs["tracks"]["tracka"]["beside"]["tyres4"]
        self.assertAlmostEqual(beside["v"], 38.5, delta=0.2)
        self.assertEqual((beside["n"], beside["sure"]), (2, "low"))
        self.assertAlmostEqual(beside["se"], 0.5 * (beside["v"] - 18.0), delta=0.011)
        total, give, _n = a_view(figs).total("Hyper", 1.0, 4)
        self.assertGreater(total - true, 15.0)                                # still far out: two stops said so
        self.assertLess(abs(total - true), 2 * give)                          # ... but no longer sure of it
        # A whole stop without tyres is as sure as it was.
        self.assertLess(a_view(figs).total("Hyper", 1.0, 0)[1], 1.5)
        # The gain is kept: three clean stops by a crew at 10 s still give 10 s, not the starting
        # 18, now with half the 8 s between them in the range.
        quick = clean(30, FIXED_A, tyres=(0,)) + [(round(FIXED_A + RATE * f + 10.0, 1), f, 4, False) for f in (0.5, 0.7, 0.9)]
        figs = pb.class_figures(a_class({"tracka": kept(quick, "o")}))
        beside = figs["tracks"]["tracka"]["beside"]["tyres4"]
        self.assertEqual((beside["v"], beside["n"], beside["se"]), (10.0, 3, 4.0))
        total, give, _n = a_view(figs).total("Hyper", 1.0, 4)
        self.assertAlmostEqual(total, FIXED_A + RATE + 10.0, delta=0.3)
        self.assertAlmostEqual(give, (1.0 + 4.0 ** 2) ** 0.5, delta=0.05)

    def test_the_wider_give_or_take_shrinks_to_nothing_by_six_stops_a_side(self):
        """PB3-2. Half the gap to the starting figure up to four stops a side, a half of that at
        five and nothing from six; always the larger of that and the fit's own give or take; and
        never for a tyre time that is sure enough to show (that one is the figure shown)."""
        self.assertEqual((pb.BESIDE_MIN, pb.BESIDE_FEW, pb.BESIDE_SURE, pb.BESIDE_GAP_SHARE), (2, 4, 6, 0.5))
        self.assertEqual([pb.few_share(n) for n in range(1, 9)], [1.0, 1.0, 1.0, 1.0, 0.5, 0.0, 0.0, 0.0])

        def kept_on(n, se, v=30.0, name="tyres4"):
            got = pb._kept_beside({"beta": {name: v}, "count": {name: n}, "se": {name: se}}, name, "online", dict(pb.START))
            return got["se"], got["sure"]
        # 30 s against the starting 18: half the gap is 6 s. The fit's own 2.5 s is too wide to show.
        self.assertEqual([kept_on(n, 2.5) for n in (2, 3, 4, 5, 6, 7, 20)],
                         [(6.0, "low"), (6.0, "low"), (6.0, "low"), (3.0, "low"), (2.5, "low"), (2.5, "low"), (2.5, "low")])
        self.assertEqual(kept_on(2, 7.5), (7.5, "low"))                       # the fit's own, where that is the larger
        self.assertEqual(kept_on(3, None), (6.0, "low"))                      # no give or take of its own at all
        self.assertEqual(kept_on(3, 0.2, v=18.0), (0.2, "low"))               # at the starting figure: nothing to add
        self.assertEqual(kept_on(3, 0.2, v=10.0), (4.0, "low"))               # either side of it
        self.assertEqual(kept_on(3, 0.2, v=2.0, name="tyres2"), (3.0, "low"))  # two tyres: from the starting 8
        # Sure enough to show (five a side, a small give or take): the fit's own, untouched.
        self.assertEqual(kept_on(5, 0.4, v=10.0), (0.4, "medium"))
        self.assertEqual(kept_on(30, 0.3, v=10.0), (0.3, "high"))

    def test_the_gap_is_measured_to_the_classes_own_starting_figure(self):
        """PB4-3. The gap is to the CLASS's starting figure (the game's own pit timing where the
        app has seen it), not to the assumed 18 s: four tyres kept at 10 s on three stops a side,
        for a class the game gave 12 s, have a give or take of 1.0 (half of 12 less 10), not 4.0.
        With the assumed 18 s in its place every other test here passed."""
        def kept_on(v, start):
            return pb._kept_beside({"beta": {"tyres4": v}, "count": {"tyres4": 3}, "se": {"tyres4": 0.2}}, "tyres4", "online",
                                   {**pb.START, "tyres4": start})["se"]
        self.assertEqual([kept_on(10.0, s) for s in (18.0, 12.0, 10.0, 26.0)], [4.0, 1.0, 0.2, 8.0])
        # ... and through the sums: thirty clean stops without tyres and three with, a crew at 10 s.
        quick = clean(30, FIXED_A, tyres=(0,)) + [(round(FIXED_A + RATE * f + 10.0, 1), f, 4, False) for f in (0.5, 0.7, 0.9)]
        for start, se in ((None, 4.0), ({"from": "game", "tyres4": 12.0}, 1.0), ({"from": "game", "tyres4": 26.0}, 8.0)):
            figs = pb.class_figures(a_class({"tracka": kept(quick, "o")}, start=start))
            self.assertEqual(figs["start"]["tyres4"], 18.0 if start is None else start["tyres4"])
            beside = figs["tracks"]["tracka"]["beside"]["tyres4"]
            self.assertEqual((beside["v"], beside["n"], beside["se"], beside["few"]), (10.0, 3, se, "with"), start)
            total, give, _n = a_view(figs).total("Hyper", 1.0, 4)
            self.assertAlmostEqual(total, FIXED_A + RATE + 10.0, delta=0.3)
            self.assertAlmostEqual(give, (1.0 + se ** 2) ** 0.5, delta=0.05)

    def test_the_wider_give_or_take_is_on_the_side_with_the_few_stops(self):
        """PB4-2. The half gap went on the tyre time, so on every stop WITH tyres, whichever side
        had the few stops. With thirty stops with tyres and three without, the stop with tyres is
        the well known one (thirty show it: out by 0.2 s in 300 made-up sets, yet it said give or
        take 4.1 s), and the stop with NO tyres is the one that goes wrong when the three are slow
        (17 of 251 sets outside twice a give or take of 1.1 s). The fit says which side has the
        fewer stops, it is kept with the tyre time (`few`), and the half gap goes there. (The side
        is each track's own, PB5-2: see test_which_side_has_the_few_stops_is_each_tracks_own.)"""
        self.assertEqual(pb.fit(rows("tracka", clean(30, FIXED_A, tyres=(4,)) + clean(5, FIXED_A, tyres=(0,))))["few"]["tyres4"],
                         {"tracka": "without"})
        self.assertEqual(pb.fit(rows("tracka", clean(30, FIXED_A, tyres=(0,)) + clean(5, FIXED_A, tyres=(4,))))["few"]["tyres4"],
                         {"tracka": "with"})
        self.assertEqual(pb.fit(rows("tracka", clean(20, FIXED_A, tyres=(0, 4))))["few"],
                         {"tyres4": {"tracka": "with"}, "tyres2": {"tracka": "with"}})      # level

        def side(n, se, few, v=10.0):
            f = {"beta": {"tyres4": v}, "count": {"tyres4": n}, "se": {"tyres4": se}, "few": {"tyres4": {"tracka": few}}}
            got = pb._kept_beside(f, "tyres4", "online", dict(pb.START), "tracka")
            return got["se"], got.get("few"), got.get("se_without")
        self.assertEqual(side(3, 0.2, "with"), (4.0, "with", None))            # as it was: on the tyre time
        self.assertEqual(side(3, 0.2, "without"), (0.2, "without", 4.0))       # the fit's own, and the half gap apart
        self.assertEqual(side(5, 2.0, "without"), (2.0, "without", 2.0))       # a half of it at five
        self.assertEqual(side(6, 2.0, "without"), (2.0, "without", None))      # nothing from six
        self.assertEqual(side(3, 0.2, "without", v=18.0), (0.2, "without", None))   # at the starting figure: nothing to add
        self.assertEqual(side(30, 0.3, "without"), (0.3, None, None))          # sure enough to show: the figure shown, no more
        self.assertEqual(side(3, 0.2, "neither"), (4.0, "with", None))         # a word it does not know: as it was
        # Thirty clean stops with four tyres by a crew at 10 s and three clean ones without.
        without = [(round(FIXED_A + RATE * f, 1), f, 0, False) for f in (0.5, 0.7, 0.9)]
        figs = pb.class_figures(a_class({"tracka": kept(clean(30, FIXED_A, t4=10.0, tyres=(4,)) + without, "o")}))
        beside = figs["tracks"]["tracka"]["beside"]["tyres4"]
        self.assertEqual((beside["v"], beside["n"], beside["few"], beside["se_without"]), (10.0, 3, "without", 4.0))
        self.assertLess(beside["se"], 0.5)
        v = a_view(figs)
        self.assertAlmostEqual(v.total("Hyper", 1.0, 4)[0], FIXED_A + RATE + 10.0, delta=0.3)
        self.assertLess(v.total("Hyper", 1.0, 4)[1], 1.5)                     # was 4.1
        self.assertAlmostEqual(v.total("Hyper", 1.0, 0)[1], (1.0 + 4.0 ** 2) ** 0.5, delta=0.05)
        # A crew that really takes the starting 18 s, two of its three stops without tyres 8 and
        # 9 s slow. The two agree, so the clean one is left out: the tyre time comes out 8.5 s short
        # and the fixed part 8.5 s long. A stop with tyres is still right, and says so; a stop with
        # none is 8.5 s out, and inside twice its give or take where it was far outside (1.0 s).
        slow = [(round(FIXED_A + RATE * 0.5, 1), 0.5, 0, False), (round(FIXED_A + RATE * 0.7 + 8.0, 1), 0.7, 0, True),
                (round(FIXED_A + RATE * 0.9 + 9.0, 1), 0.9, 0, True)]
        stops = clean(30, FIXED_A, t4=18.0, tyres=(4,)) + slow
        self.assertEqual(pb.fit(rows("tracka", stops))["kept"][-3:], [False, True, True])
        figs = pb.class_figures(a_class({"tracka": kept(stops, "o")}))
        beside = figs["tracks"]["tracka"]["beside"]["tyres4"]
        self.assertEqual((beside["v"], beside["n"], beside["few"], beside["se_without"]), (9.5, 2, "without", 4.25))
        v = a_view(figs)
        with_four, with_none = v.total("Hyper", 1.0, 4), v.total("Hyper", 1.0, 0)
        self.assertAlmostEqual(with_four[0], FIXED_A + RATE + 18.0, delta=0.3)
        self.assertLess(with_four[1], 1.5)
        self.assertGreater(with_none[0] - (FIXED_A + RATE), 8.0)              # still far out: two stops said so
        self.assertLess(abs(with_none[0] - (FIXED_A + RATE)), 2 * with_none[1])   # ... but no longer sure of it
        # Two tyres, with no stop of their own, are 0.45 of the four: part a stop with, part one without.
        self.assertAlmostEqual(v.total("Hyper", 1.0, 2)[1] ** 2,
                               with_none[1] ** 2 - 4.25 ** 2 + (0.45 * beside["se"]) ** 2 + (0.55 * 4.25) ** 2)
        # Each timed live in the box as well: the same in the stand (the base was fitted beside it too).
        stands = [(round(y - 20.0, 1), fill, t, bad) for y, fill, t, bad in stops]
        figs = pb.class_figures(a_class({"tracka": kept(stops, "o"), pb.STAND: kept(stands, "o")}))
        self.assertEqual(figs["base_beside"], figs["tracks"]["tracka"]["beside"])
        self.assertEqual(figs["base_beside"]["tyres4"]["few"], "without")
        v = a_view(figs)
        s_four, s_none = v.stand("Hyper", 1.0, 4, base_s=8.0), v.stand("Hyper", 1.0, 0, base_s=8.0)
        self.assertAlmostEqual(s_four[0], 8.0 + RATE + 18.0, delta=0.3)
        self.assertLess(s_four[1], 1.5)
        self.assertGreater(s_none[0] - (8.0 + RATE), 8.0)
        self.assertLess(abs(s_none[0] - (8.0 + RATE)), 2 * s_none[1])
        # The other way round (three with, thirty without) nothing has moved: see
        # test_a_tyre_time_kept_on_few_stops_has_a_give_or_take_that_covers_one_slow_stop.

    @staticmethod
    def _ways(v):
        """The three ways a view is asked what a service takes: the whole stop, the stand (over a
        base of 8 s where none is learnt) and the service over the base."""
        return v.total, lambda *a: v.stand(*a, base_s=8.0), v.service

    @staticmethod
    def _no_two(stops):
        """The same stops with every one that took two tyres left out."""
        return [s for s in stops if s[2] != 2]

    def test_two_tyres_never_take_longer_than_a_learnt_four_by_any_road(self):
        """PB4-1. Two roads were left by which a stop with two tyres came out longer than one with
        four (28 whole stops and 24 stands of 2629 made-up views whose true two-tyre time was
        always the shorter). Road 1: both are kept beside the fixed part and the two-tyre one, on
        two or three stops with slow ones among them, is the longer. Road 2: a two-tyre time is
        kept or shown and no four is, so four tyres are the starting 18 s. Against a four the
        stops gave, two tyres take their own time only while it is the shorter; else 0.45 of that
        four, with as much of its give or take, and the four is left as it is. Against a four that
        is only the starting figure (road 2) the rule of PB4-1 was too blunt and PB5-1 put it
        right: the two-tyre time stays. The four stays too, at the starting figure. PB5-1 also
        raised it to the two-tyre time, and that was wrong (see
        test_four_tyres_stay_what_a_tracks_stops_took_where_two_tyres_took_longer_than_the_assumed_four):
        so against a four that is only assumed, and only there, two tyres may read the longer."""
        # Road 1. Thirty stops without tyres, three with four (10 s) and three with two (6 s), two
        # of those 20 and 21 s slow: the slow two agree, and 26.5 s is kept for two tyres.
        stops = (clean(30, FIXED_A, tyres=(0,)) + [(round(FIXED_A + RATE * f + 10.0, 1), f, 4, False) for f in (0.4, 0.6, 0.8)]
                 + [(round(FIXED_A + RATE * 0.5 + 6.0, 1), 0.5, 2, False), (round(FIXED_A + RATE * 0.7 + 6.0 + 20.0, 1), 0.7, 2, True),
                    (round(FIXED_A + RATE * 0.9 + 6.0 + 21.0, 1), 0.9, 2, True)])
        stands = [(round(y - 20.0, 1), fill, t, bad) for y, fill, t, bad in stops]
        for live in (False, True):
            with self.subTest(road=1, live=live):
                figs = pb.class_figures(a_class({"tracka": kept(stops, "o"), **({pb.STAND: kept(stands, "o")} if live else {})}))
                beside = figs["tracks"]["tracka"]["beside"]
                self.assertEqual((beside["tyres4"]["v"], beside["tyres2"]["v"], beside["tyres2"]["n"]), (10.0, 26.5, 2))
                v = a_view(figs)
                none, two, four = (v.total("Hyper", 1.0, t) for t in (0, 2, 4))
                self.assertAlmostEqual(four[0], FIXED_A + RATE + 10.0, delta=0.3)     # the four is left as it is
                self.assertAlmostEqual(two[0], none[0] + 0.45 * 10.0)                 # was 84.6 against 68.1
                self.assertTrue(none[0] < two[0] < four[0])
                self.assertAlmostEqual(two[1], (none[1] ** 2 + (0.45 * beside["tyres4"]["se"]) ** 2) ** 0.5)
                self.assertLess(abs(two[0] - (FIXED_A + RATE + 6.0)), 2 * two[1])
                s_none, s_two, s_four = (v.stand("Hyper", 1.0, t, base_s=8.0) for t in (0, 2, 4))
                self.assertTrue(s_none[0] < s_two[0] < s_four[0])
                if live:                                                              # was 64.6 against 48.1
                    self.assertEqual(figs["base_beside"], beside)
                    self.assertAlmostEqual(s_four[0], 8.0 + RATE + 10.0, delta=0.3)
                    self.assertAlmostEqual(s_two[0], s_none[0] + 0.45 * 10.0)
                    self.assertAlmostEqual(v.service("Hyper", 1.0, 2)[0], v.service("Hyper", 1.0, 0)[0] + 0.45 * 10.0)
                else:                                                                 # nothing beside the base: as it was
                    self.assertNotIn("base_beside", figs)
                    self.assertAlmostEqual(s_two[0], s_none[0] + 0.45 * 18.0)
        # Road 2. An online crew: twenty stops with two tyres (19.5 s) and twenty with none, no
        # stop with four. The two-tyre time is shown; four tyres are only the starting 18 s, and
        # twenty stops beat an assumption (PB5-1): two tyres take the 19.5 s the stops showed.
        # (PB4-1 made two tyres 0.45 of the starting 18: 11.4 s short.) Four tyres stay the
        # starting 18 s, exactly what they are with no stop with two tyres in the data at all:
        # nothing here says what four take. So two read the longer here, on purpose.
        stops = clean(40, FIXED_A, t2=19.5, tyres=(0, 2))
        stands = [(round(y - 20.0, 1), fill, t, bad) for y, fill, t, bad in stops]
        for live in (False, True):
            with self.subTest(road=2, live=live):
                figs = pb.class_figures(a_class({"tracka": kept(stops, "o"), **({pb.STAND: kept(stands, "o")} if live else {})}))
                self.assertEqual((figs["tyres2"]["v"], figs["tyres2"]["sure"]), (19.5, "high"))
                self.assertNotIn("tyres4", figs)
                self.assertEqual(set(figs["tracks"]["tracka"]["beside"]), {"tyres2"})
                v = a_view(figs)
                self.assertIsNone(v.model("Hyper", PitModel()).tyres2_s)              # as the model always did
                # The same crew with its twenty stops with two tyres left out.
                bare = a_view(pb.class_figures(a_class({"tracka": kept(self._no_two(stops), "o"),
                                                        **({pb.STAND: kept(self._no_two(stands), "o")} if live else {})})))
                for fn, bare_fn, fixed in zip(self._ways(v), self._ways(bare), (FIXED_A, 8.0, 0.0)):
                    none, two, four = (fn("Hyper", 1.0, t) for t in (0, 2, 4))
                    self.assertAlmostEqual(none[0], fixed + RATE)
                    self.assertAlmostEqual(two[0], fixed + RATE + 19.5)               # what the stops showed
                    self.assertAlmostEqual(four[0], fixed + RATE + 18.0)              # the starting four: not raised to 19.5
                    self.assertAlmostEqual(four[0], bare_fn("Hyper", 1.0, 4)[0])      # ... as with no stop with two tyres at all
                    self.assertAlmostEqual(four[1], none[1])                          # ... and as sure as it was

    def test_two_tyres_keep_their_own_time_against_a_four_that_is_only_assumed(self):
        """PB5-1. PB4-1 capped two tyres at 0.45 of the four in use even where that four was only
        the starting figure. An online crew that takes 24 s for four tyres and 19.5 s for two,
        twenty stops with two and twenty with none: its two-tyre stop was made 0.45 of the assumed
        18 s, 11.4 s short in 200 of 200 made-up sets and sure of it (6.5 s short where the game
        says four tyres take 10 s and the crew takes 11 s for two). The cap holds only against a
        four the stops gave. Against a starting figure the stops beat the assumption: two tyres
        keep their own time and its give or take. The four is not touched: it stays the starting
        figure, as sure as it was, exactly what it is with no stop with two tyres in the data at
        all. (PB5-1 also raised it to the two-tyre time, and that was wrong: see
        test_four_tyres_stay_what_a_tracks_stops_took_where_two_tyres_took_longer_than_the_assumed_four.)
        So against a four that is only assumed, and only there, two tyres may read the longer."""
        one_four = [(round(FIXED_A + RATE * 0.6 + 24.0, 1), 0.6, 4, False)]
        for case, t2, more, start, start4 in (("no four", 19.5, [], None, 18.0), ("one four", 19.5, one_four, None, 18.0),
                                              ("the game's four", 11.0, [], {"from": "game", "tyres4": 10.0}, 10.0),
                                              ("two the shorter", 7.0, [], None, 18.0)):
            stops = clean(40, FIXED_A, t2=t2, tyres=(0, 2)) + more
            stands = [(round(y - 20.0, 1), fill, t, bad) for y, fill, t, bad in stops]
            for live in (False, True):
                with self.subTest(case=case, live=live):
                    def figs_of(stops_, stands_):
                        return pb.class_figures(a_class({"tracka": kept(stops_, "o"), **({pb.STAND: kept(stands_, "o")} if live else {})},
                                                        start=start))
                    figs = figs_of(stops, stands)
                    self.assertNotIn("tyres4", figs)                          # one stop with four shows nothing
                    self.assertEqual(set(figs["tracks"]["tracka"]["beside"]), {"tyres2"})
                    self.assertEqual((figs["tyres2"]["v"], figs["start"]["tyres4"]), (t2, start4))
                    v = a_view(figs)
                    bare = a_view(figs_of(self._no_two(stops), self._no_two(stands)))     # no stop with two tyres at all
                    for fn, bare_fn, fixed in zip(self._ways(v), self._ways(bare), (FIXED_A, 8.0, 0.0)):
                        none, two, four = (fn("Hyper", 1.0, t) for t in (0, 2, 4))
                        self.assertAlmostEqual(two[0], fixed + RATE + t2, delta=0.3)      # what such stops took
                        self.assertLess(abs(two[0] - (fixed + RATE + t2)), two[1])
                        self.assertAlmostEqual(two[1], none[1])               # a figure that is shown: no wider
                        # Four tyres: the fixed part, the fill and the STARTING four, whatever two take.
                        self.assertAlmostEqual(four[0], fixed + RATE + start4, delta=0.3)
                        self.assertAlmostEqual(four[0], none[0] + start4)
                        self.assertAlmostEqual(four[1], none[1])              # as sure as it was
                        self.assertAlmostEqual(four[0], bare_fn("Hyper", 1.0, 4)[0])      # the two-tyre stops change nothing
                        self.assertEqual(two[0] > four[0], t2 > start4)       # two the longer only where the stops say so
        # A two-tyre time kept beside on few stops (not sure enough to show) is still what the
        # stops said: three clean stops at 12 s keep 12 s, half the gap to the starting 8 s in the
        # range, where they were made 8.1 s. Four tyres, the longer, stay the starting 18 s.
        few = clean(30, FIXED_A, tyres=(0,)) + [(round(FIXED_A + RATE * f + 12.0, 1), f, 2, False) for f in (0.5, 0.7, 0.9)]
        figs = pb.class_figures(a_class({"tracka": kept(few, "o")}))
        self.assertNotIn("tyres2", figs)
        beside = figs["tracks"]["tracka"]["beside"]
        self.assertEqual(set(beside), {"tyres2"})
        self.assertEqual((beside["tyres2"]["v"], beside["tyres2"]["n"], beside["tyres2"]["se"], beside["tyres2"]["few"]), (12.0, 3, 2.0, "with"))
        none, two, four = (a_view(figs).total("Hyper", 1.0, t) for t in (0, 2, 4))
        self.assertAlmostEqual(two[0], none[0] + 12.0)
        self.assertAlmostEqual(two[1], (none[1] ** 2 + 2.0 ** 2) ** 0.5)
        self.assertAlmostEqual(four[0], none[0] + 18.0)
        self.assertAlmostEqual(four[1], none[1])
        # Two slow stops that agree (26.5 s kept for a crew that takes 6 s) and no four anywhere:
        # two tyres say what the stops said, with the wide range of so few stops. Four tyres are
        # not touched by them: the fixed part, the fill and the starting 18 s, as sure as they
        # were, and what they are with the three stops with two tyres left out.
        slow = clean(30, FIXED_A, tyres=(0,)) + [(round(FIXED_A + RATE * 0.5 + 6.0, 1), 0.5, 2, False),
                                                 (round(FIXED_A + RATE * 0.7 + 6.0 + 20.0, 1), 0.7, 2, True),
                                                 (round(FIXED_A + RATE * 0.9 + 6.0 + 21.0, 1), 0.9, 2, True)]
        figs = pb.class_figures(a_class({"tracka": kept(slow, "o")}))
        beside = figs["tracks"]["tracka"]["beside"]["tyres2"]
        self.assertEqual((beside["v"], beside["n"], beside["se"]), (26.5, 2, 9.25))
        none, two, four = (a_view(figs).total("Hyper", 1.0, t) for t in (0, 2, 4))
        self.assertAlmostEqual(two[0], none[0] + 26.5)
        self.assertAlmostEqual(two[1], (none[1] ** 2 + 9.25 ** 2) ** 0.5)
        self.assertAlmostEqual(four[0], FIXED_A + RATE + 18.0, delta=0.3)
        self.assertAlmostEqual(four[0], none[0] + 18.0)
        self.assertAlmostEqual(four[1], none[1])
        bare = a_view(pb.class_figures(a_class({"tracka": kept(self._no_two(slow), "o")})))
        self.assertAlmostEqual(four[0], bare.total("Hyper", 1.0, 4)[0])
        # With a four the stops gave (three stops at 10 s kept beside) the cap is as it was: PB4-1.
        capped = slow + [(round(FIXED_A + RATE * f + 10.0, 1), f, 4, False) for f in (0.4, 0.6, 0.8)]
        figs = pb.class_figures(a_class({"tracka": kept(capped, "o")}))
        self.assertEqual({k: x["v"] for k, x in figs["tracks"]["tracka"]["beside"].items()}, {"tyres4": 10.0, "tyres2": 26.5})
        none, two, four = (a_view(figs).total("Hyper", 1.0, t) for t in (0, 2, 4))
        self.assertAlmostEqual(four[0], none[0] + 10.0)
        self.assertAlmostEqual(two[0], none[0] + 0.45 * 10.0)

    def test_four_tyres_stay_what_a_tracks_stops_took_where_two_tyres_took_longer_than_the_assumed_four(self):
        """The four is never raised to a two-tyre time. An online crew that takes 30 s for four
        tyres and 24 s for two, no noise. Track A: forty stops, with two tyres or none. Track B:
        twenty stops, every one with four tyres. No four-tyre time can be learnt (no track has
        stops both with four tyres and without), so track B's fixed part was fitted with the four
        held at the starting figure and holds the rest of what its stops took: 47 s beside the
        assumed 18 s and 55 s beside a 10 s the game gave, against a true 35. That fixed part and
        the STARTING four are together what track B's stops took, 95.0 s on a whole fill, and four
        tyres or none is all the Engineer asks the book for. The two-tyre time track A's stops
        showed (24 s) is longer than either starting four, and PB5-1 made the four that 24 s as
        well: a whole stop of 101.0 s beside the assumed 18 and 109.0 s beside the game's 10, and
        the stand as much too long (74.0 and 82.0 s against 68.0 where track B's stops were also
        timed live in the box). The four is left as it is."""
        a = clean(40, FIXED_A, t4=30.0, t2=24.0, tyres=(0, 2))
        b = clean(20, FIXED_B, t4=30.0, t2=24.0, tyres=(4,))
        stands = [(round(y - 27.0, 1), fill, t, bad) for y, fill, t, bad in b]    # track B timed live: a 27 s lane, an 8 s base
        for start, start4 in ((None, 18.0), ({"from": "game", "tyres4": 10.0}, 10.0)):
            for live in (False, True):
                with self.subTest(start=start4, live=live):
                    figs = pb.class_figures(a_class({"tracka": kept(a, "o"), "trackb": kept(b, "o"),
                                                     **({pb.STAND: kept(stands, "o")} if live else {})}, start=start))
                    self.assertNotIn("tyres4", figs)                          # nothing tells four tyres from the fixed part
                    self.assertEqual((figs["tyres2"]["v"], figs["start"]["tyres4"]), (24.0, start4))
                    for track in ("tracka", "trackb"):
                        self.assertNotIn("tyres4", figs["tracks"][track].get("beside") or {})
                    self.assertGreater(figs["tyres2"]["v"], start4)           # the two-tyre time is the longer
                    # Track B's fixed part: what the starting four leaves of its stops.
                    self.assertAlmostEqual(figs["tracks"]["trackb"]["fixed"]["v"], FIXED_B + 30.0 - start4)
                    v = a_view(figs, track="trackb")
                    whole = v.total("Hyper", 1.0, 4)
                    self.assertAlmostEqual(whole[0], FIXED_B + RATE + 30.0)   # what its stops took: was 101.0 and 109.0
                    self.assertAlmostEqual(whole[0], 95.0)
                    self.assertLess(whole[1], 1.5)
                    for y, fill, _t, _bad in b:                               # ... each of the twenty, to the tenth
                        self.assertAlmostEqual(v.total("Hyper", fill, 4)[0], y, delta=0.051, msg=fill)
                    stand = v.stand("Hyper", 1.0, 4, base_s=8.0)
                    if live:
                        # Every stand timed in the box took four tyres as well: the base holds the
                        # rest of those stands the same way, and the stand is what they took.
                        self.assertEqual(figs["base"]["how"], "live stands")
                        self.assertAlmostEqual(figs["base"]["v"], 8.0 + 30.0 - start4)
                        self.assertAlmostEqual(stand[0], 8.0 + RATE + 30.0)   # was 74.0 and 82.0
                        self.assertAlmostEqual(stand[0], 68.0)
                        self.assertLess(stand[1], 1.5)
                        for y, fill, _t, _bad in stands:
                            self.assertAlmostEqual(v.stand("Hyper", fill, 4, base_s=5.0)[0], y, delta=0.051, msg=fill)
                        # The lane (the stops less that base) and the stand are the whole stop.
                        self.assertAlmostEqual(v.lane("Hyper")["v"], 27.0)
                        self.assertAlmostEqual(v.lane("Hyper")["v"] + stand[0], whole[0])
                    else:
                        # No stand timed in the box: today's base, the fill and the starting four
                        # (was 62.0, with the 24 s in the four's place).
                        self.assertNotIn("base", figs)
                        self.assertAlmostEqual(stand[0], 8.0 + RATE + start4)
                    # Two tyres at track A are still what its stops showed.
                    self.assertAlmostEqual(a_view(figs).total("Hyper", 1.0, 2)[0], FIXED_A + RATE + 24.0)

    def _short_sides_differ(self):
        """PB5-2's stops, an online crew that takes 22 s for four tyres, 30 s a whole fill. Track
        A: thirty clean stops without tyres and three with, all three 16 to 18 s slow. Track B:
        forty clean stops with tyres and two clean ones without. The three slow stops agree and
        the two without are the stops left out: 39 s for four tyres, on track A's three stops,
        17 s more than the crew takes and 21 s from the starting 18 (half of that: 10.5 s)."""
        a = clean(30, FIXED_A, tyres=(0,)) + [(round(FIXED_A + RATE * f + 22.0 + s, 1), f, 4, True)
                                              for f, s in ((0.5, 16.0), (0.7, 17.0), (0.9, 18.0))]
        b = clean(40, FIXED_B, t4=22.0, tyres=(4,)) + [(round(FIXED_B + RATE * f, 1), f, 0, False) for f in (0.5, 0.8)]
        return a, b

    def _short_side_is_not_the_classes(self):
        """PB5-2's other stops, an online crew that takes 16 s for four tyres. Tracks A and C:
        thirty clean stops without tyres each and none with. Track B: forty clean stops with
        tyres and two without, those two 8 and 9 s slow. In all the stops with tyres are the
        fewer (40 against 62), but at track B it is the stops WITHOUT: 7.5 s for four tyres, on
        track B's two stops, 8.5 s less than the crew takes and track B's fixed part 8.5 s long
        (half the 10.5 s from the starting 18: 5.25 s)."""
        a, c = clean(30, FIXED_A, tyres=(0,)), clean(30, 31.0, tyres=(0,))
        b = clean(40, FIXED_B, t4=16.0, tyres=(4,)) + [(round(FIXED_B + RATE * f + s, 1), f, 0, True) for f, s in ((0.5, 8.0), (0.8, 9.0))]
        return a, b, c

    def test_which_side_has_the_few_stops_is_each_tracks_own(self):
        """PB5-2. PB4-2 took the side with the fewer stops from the class in all (every track's
        kept stops added up) and gave every track's fixed part that one word. But a track's fixed
        part is what is left of ITS stops once the tyre time is taken off those with tyres: at a
        track with three stops with tyres and thirty without, the stop with tyres is the unsure
        one, however many stops with tyres another track has. With three with and thirty without
        at one track and forty with and two without at another (a crew at 18 s, three stops in
        ten slow), the first track's stop with tyres was outside twice its give or take in 4 of
        770 made-up sets (23.4 s out, give or take 1.05 s) where it had been in none. The side is
        worked out track by track."""
        a, b = self._short_sides_differ()
        got = pb.fit(rows("tracka", a) + rows("trackb", b))
        self.assertEqual(got["kept"][30:33] + got["kept"][-2:], [True, True, True, False, False])
        self.assertEqual(got["count"]["tyres4"], 3)
        self.assertEqual(got["few"]["tyres4"], {"tracka": "with", "trackb": "without"})
        figs = pb.class_figures(a_class({"tracka": kept(a, "o"), "trackb": kept(b, "o")}))
        at_a, at_b = (figs["tracks"][t]["beside"]["tyres4"] for t in ("tracka", "trackb"))
        self.assertEqual((at_a["v"], at_a["n"], at_a["sure"], at_a["few"], at_a["se"]), (39.0, 3, "low", "with", 10.5))
        self.assertNotIn("se_without", at_a)
        self.assertEqual((at_b["v"], at_b["n"], at_b["sure"], at_b["few"], at_b["se_without"]), (39.0, 3, "low", "without", 10.5))
        self.assertLess(at_b["se"], 0.5)                                      # the fit's own
        # Track A: the stop with tyres is 17 s out and says so (it said give or take 1.0 s); the
        # stop with none is right, and as sure as thirty stops make it (it said 10.6 s).
        with_four, with_none = (a_view(figs, "tracka").total("Hyper", 1.0, t) for t in (4, 0))
        self.assertGreater(with_four[0] - (FIXED_A + RATE + 22.0), 16.0)      # still far out: three stops said so
        self.assertLess(abs(with_four[0] - (FIXED_A + RATE + 22.0)), 2 * with_four[1])
        self.assertAlmostEqual(with_four[1], (with_none[1] ** 2 + 10.5 ** 2) ** 0.5, delta=0.01)
        self.assertAlmostEqual(with_none[0], FIXED_A + RATE, delta=0.3)
        self.assertLess(with_none[1], 1.5)
        # Track B, the other way round: forty stops show the stop with tyres, and the stop with
        # none (its fixed part came out 17 s short) is the unsure one. As PB4-2 left it.
        with_four, with_none = (a_view(figs, "trackb").total("Hyper", 1.0, t) for t in (4, 0))
        self.assertAlmostEqual(with_four[0], FIXED_B + RATE + 22.0, delta=0.3)
        self.assertLess(with_four[1], 1.5)
        self.assertGreater((FIXED_B + RATE) - with_none[0], 16.0)
        self.assertLess(abs(with_none[0] - (FIXED_B + RATE)), 2 * with_none[1])
        # And where the class in all says "with" (forty stops with tyres against sixty-two
        # without) but track B's own few are its two stops WITHOUT.
        a, b, c = self._short_side_is_not_the_classes()
        got = pb.fit(rows("tracka", a) + rows("trackb", b) + rows("trackc", c))
        self.assertEqual(got["kept"][70:72], [True, True])                    # the two slow stops agree
        self.assertEqual(got["few"]["tyres4"], {"tracka": "with", "trackb": "without", "trackc": "with"})
        figs = pb.class_figures(a_class({"tracka": kept(a, "o"), "trackb": kept(b, "o"), "trackc": kept(c, "o")}))
        at_a, at_b = (figs["tracks"][t]["beside"]["tyres4"] for t in ("tracka", "trackb"))
        self.assertEqual((at_b["v"], at_b["n"], at_b["few"], at_b["se_without"]), (7.5, 2, "without", 5.25))
        self.assertLess(at_b["se"], 0.5)
        self.assertEqual((at_a["v"], at_a["n"], at_a["few"], at_a["se"]), (7.5, 2, "with", 5.25))
        self.assertEqual(figs["tracks"]["trackc"]["beside"], figs["tracks"]["tracka"]["beside"])
        with_four, with_none = (a_view(figs, "trackb").total("Hyper", 1.0, t) for t in (4, 0))
        self.assertAlmostEqual(with_four[0], FIXED_B + RATE + 16.0, delta=0.3)
        self.assertLess(with_four[1], 1.5)                                    # it said 5.3 s
        self.assertGreater(with_none[0] - (FIXED_B + RATE), 8.0)
        self.assertLess(abs(with_none[0] - (FIXED_B + RATE)), 2 * with_none[1])   # it was 8.5 s out and said 1.0 s
        # At track A no stop had tyres: the stop with tyres is the unsure one there, as it was.
        with_four, with_none = (a_view(figs, "tracka").total("Hyper", 1.0, t) for t in (4, 0))
        self.assertLess(abs(with_four[0] - (FIXED_A + RATE + 16.0)), 2 * with_four[1])
        self.assertGreater(with_four[1], 5.0)
        self.assertLess(with_none[1], 1.5)

    def test_the_base_takes_the_side_of_the_live_stands_the_sums_kept(self):
        """PB5-2. The base is the fixed part of the live stands, so which stand is the unsure one
        is a matter of the stands the sums kept: not of the class's stops in all, nor of the track
        the stand is asked for at. Track A's stops (three with tyres, thirty without) were each
        timed live in the box and track B's (forty with, two without) were not: the stands are
        three with and thirty without though the class has more stops with, and the stand with
        tyres, 17 s out, said give or take 1.0 s. It takes the half gap now."""
        a, b = self._short_sides_differ()
        stands = [(round(y - 20.0, 1), fill, t, bad) for y, fill, t, bad in a]
        got = pb.fit(rows("tracka", a) + rows("trackb", b) + rows(pb.STAND, stands))
        self.assertEqual(got["few"]["tyres4"], {"tracka": "with", "trackb": "without", pb.STAND: "with"})
        self.assertEqual(got["count"]["tyres4"], 3)                           # a live stand is not a second stop
        figs = pb.class_figures(a_class({"tracka": kept(a, "o"), "trackb": kept(b, "o"), pb.STAND: kept(stands, "o")}))
        self.assertEqual(figs["base"]["how"], "live stands")
        self.assertAlmostEqual(figs["base"]["v"], 8.0, delta=0.3)
        with_ = figs["base_beside"]["tyres4"]
        self.assertEqual((with_["v"], with_["few"], with_["se"]), (39.0, "with", 10.5))
        self.assertNotIn("se_without", with_)
        self.assertEqual(figs["base_beside"], figs["tracks"]["tracka"]["beside"])
        self.assertEqual(figs["tracks"]["trackb"]["beside"]["tyres4"]["few"], "without")
        for track in ("tracka", "trackb"):                                    # the same stand wherever it is asked for
            v = a_view(figs, track)
            s_four, s_none = v.stand("Hyper", 1.0, 4, base_s=5.0), v.stand("Hyper", 1.0, 0, base_s=5.0)
            self.assertGreater(s_four[0] - (8.0 + RATE + 22.0), 16.0)
            self.assertLess(abs(s_four[0] - (8.0 + RATE + 22.0)), 2 * s_four[1])
            self.assertAlmostEqual(s_four[1], (s_none[1] ** 2 + 10.5 ** 2) ** 0.5, delta=0.01)
            self.assertAlmostEqual(s_none[0], 8.0 + RATE, delta=0.3)
            self.assertLess(s_none[1], 1.5)                                   # it said 10.6 s
        # The lane (track A's stops less that base) and the stand are still the whole stop.
        v = a_view(figs)
        for fill in (0.3, 1.0):
            for tyres in (0, 2, 4):
                self.assertAlmostEqual(v.lane("Hyper")["v"] + v.stand("Hyper", fill, tyres)[0], v.total("Hyper", fill, tyres)[0], places=6)
        # The other way round: tracks A and C thirty stops without tyres each, track B forty with
        # and two slow ones without, and only track B's timed live. The stands' few are the two
        # WITHOUT (the class in all has more without): the stand with none, 8.5 s long, is the
        # unsure one, and the stand with tyres is what forty stands took.
        a, b, c = self._short_side_is_not_the_classes()
        stands = [(round(y - 27.0, 1), fill, t, bad) for y, fill, t, bad in b]
        figs = pb.class_figures(a_class({"tracka": kept(a, "o"), "trackb": kept(b, "o"), "trackc": kept(c, "o"), pb.STAND: kept(stands, "o")}))
        self.assertEqual(figs["base"]["how"], "live stands")
        with_ = figs["base_beside"]["tyres4"]
        self.assertEqual((with_["v"], with_["few"], with_["se_without"]), (7.5, "without", 5.25))
        self.assertEqual(figs["base_beside"], figs["tracks"]["trackb"]["beside"])
        self.assertEqual(figs["tracks"]["tracka"]["beside"]["tyres4"]["few"], "with")
        v = a_view(figs)
        s_four, s_none = v.stand("Hyper", 1.0, 4), v.stand("Hyper", 1.0, 0)
        self.assertAlmostEqual(s_four[0], 8.0 + RATE + 16.0, delta=0.3)
        self.assertLess(s_four[1], 1.5)                                       # it said 5.3 s
        self.assertGreater(s_none[0] - (8.0 + RATE), 8.0)
        self.assertLess(abs(s_none[0] - (8.0 + RATE)), 2 * s_none[1])         # it said 1.0 s

    def test_a_tyre_time_that_is_shown_is_the_one_beside_the_fixed_part(self):
        """PB-1. With stops enough on both sides nothing changes: the tyre times shown are the ones
        kept with each track's fixed part, and a whole stop and its range are what they were."""
        figs = pb.class_figures(a_class({"tracka": kept(made_up(1, 60, FIXED_A)), "trackb": kept(made_up(2, 40, FIXED_B))}))
        for track in ("tracka", "trackb"):
            self.assertEqual(figs["tracks"][track]["beside"], {"tyres4": figs["tyres4"], "tyres2": figs["tyres2"]})
        fixed = figs["tracks"]["tracka"]["fixed"]
        for tyres, name in ((4, "tyres4"), (2, "tyres2")):
            total, give, n = a_view(figs).total("Hyper", 0.5, tyres)
            self.assertAlmostEqual(total, fixed["v"] + figs["fill"]["v"] * 0.5 + figs[name]["v"])
            self.assertAlmostEqual(give, (1.0 + fixed["se"] ** 2) ** 0.5)     # no more than before: the tyre time is sure
            self.assertEqual(n, fixed["n"])

    def test_one_stop_with_tyres_is_not_taken_at_its_word(self):
        """PB-1. Thirty stops without tyres and two with (a crew that takes 10 s): one of the two was
        30 s slow and is left out, and the other, 9 s slow in traffic, is then the only stop with
        tyres: its own time fits whatever went wrong at it. One stop's word is not kept beside the
        fixed part; the starting figure stays, as before."""
        stops = clean(30, FIXED_A, tyres=(0,)) + [(round(FIXED_A + RATE * 0.5 + 10.0 + 9.0, 1), 0.5, 4, False),
                                                  (round(FIXED_A + RATE * 0.8 + 10.0 + 30.0, 1), 0.8, 4, False)]
        got = pb.fit(rows("tracka", stops))
        self.assertEqual(got["kept"][-2:], [True, False])
        self.assertAlmostEqual(got["beta"]["tyres4"], 19.0, delta=0.2)
        self.assertEqual(got["count"]["tyres4"], 1)
        figs = pb.class_figures(a_class({"tracka": kept(stops)}))
        self.assertNotIn("beside", figs["tracks"]["tracka"])
        self.assertAlmostEqual(a_view(figs).total("Hyper", 0.5, 4)[0], FIXED_A + RATE * 0.5 + 18.0, delta=0.3)
        # Two that agree are kept.
        stops[-1] = (round(FIXED_A + RATE * 0.8 + 10.0, 1), 0.8, 4, False)
        stops[-2] = (round(FIXED_A + RATE * 0.5 + 10.0, 1), 0.5, 4, False)
        figs = pb.class_figures(a_class({"tracka": kept(stops)}))
        self.assertEqual(figs["tracks"]["tracka"]["beside"]["tyres4"]["n"], pb.BESIDE_MIN)
        self.assertAlmostEqual(a_view(figs).total("Hyper", 0.5, 4)[0], FIXED_A + RATE * 0.5 + 10.0, delta=0.3)

    def test_the_ais_tyre_time_is_never_put_beside_its_fixed_part_for_online_stops(self):
        """PB-1, and what it must not undo (SUMS-3). Online stops that cannot show the fill take the
        AI's fill and the AI's fixed part, which was fitted beside the AI crew's 10 s for four tyres.
        That 10 s is not kept with it: an online car's whole stop takes the online stops' own 18 s,
        and where they cannot show a tyre time either, the starting one."""
        ai = kept(made_up(1, 60, FIXED_A, t4=10.0), "a")
        online = kept(made_up(3, 12, FIXED_A, t4=18.0, fills=[1.0], tyres=[0, 4], slow=0.0), "o")
        figs = pb.class_figures(a_class({"tracka": ai + online}))
        self.assertEqual((figs["tracks"]["tracka"]["fixed"]["src"], figs["tyres4"]["src"]), ("ai", "online"))
        self.assertNotIn("beside", figs["tracks"]["tracka"])
        self.assertAlmostEqual(a_view(figs).total("Hyper", 1.0, 4)[0], FIXED_A + RATE + 18.0, delta=1.0)
        # Nine online whole fills without tyres and three with: no tyre time of their own.
        online = kept([(FIXED_A + RATE + (18.0 if i % 4 == 3 else 0.0), 1.0, 4 if i % 4 == 3 else 0, False) for i in range(12)], "o")
        figs = pb.class_figures(a_class({"tracka": ai + online}))
        self.assertEqual(figs["tracks"]["tracka"]["fixed"]["src"], "ai")
        self.assertNotIn("tyres4", figs)
        self.assertNotIn("beside", figs["tracks"]["tracka"])
        self.assertAlmostEqual(a_view(figs).total("Hyper", 1.0, 4)[0], FIXED_A + RATE + pb.START["tyres4"], delta=1.0)

    def test_a_repair_is_measured_against_what_a_stop_with_tyres_really_took(self):
        """PB-1. A repair is what a stop after contact took over its expected time. Where the crew
        changes tyres in 10 s and the tyre time is not shown, the expected time of a stop with tyres
        was 8 s too long (the starting 18 s beside a fixed part fitted with 10), so every repair
        with tyres came out 8 s short: 21 s in the middle against a true 29."""
        plain = kept(self._mostly(30, 3, 10.0), "o")
        repairs = [[round(FIXED_A + RATE * 0.5 + 10.0 + 20.0 + 3.0 * i, 1), 0.5, 0.4, 4, 0, "o", 1, 3] for i in range(7)]
        figs = pb.class_figures(a_class({"tracka": plain}, repair={"tracka": repairs}))
        self.assertNotIn("tyres4", figs)
        self.assertEqual(figs["repair"]["n"], 7)
        self.assertAlmostEqual(figs["repair"]["v"], 29.0, delta=0.6)          # the middle of 20 ... 38


# -- the samples in a results file -----------------------------------------------------------------

class Samples(unittest.TestCase):
    def test_a_results_file_gives_stops_with_no_names_and_no_car_numbers(self):
        parsed = rx.parse(rx.parse_bytes(RACE.read_bytes()))
        got = pb.file_samples(parsed, rx.extract(parsed))
        self.assertEqual((got["track"], got["name"], got["minutes"]), ("madeupraceway", "Made-up Raceway", 30.0))
        self.assertEqual(got["also"], ["Made-up Raceway Grand Prix"])
        # Filed under the names the live game shows (the file's own are "Hyper" and "GT3").
        self.assertEqual({k: c["name"] for k, c in got["classes"].items()}, {"hypercar": "Hypercar", "lmgt3": "LMGT3"})
        # The player's four-tyre stop and the AI's fuel-only one; never the stop under the yellow.
        self.assertEqual(got["classes"]["hypercar"]["service"],
                         [[59.2, 0.613, 0.499, 4, 0, "p", 0], [56.8, 0.757, 0.611, 0, 0, "a", 0]])
        self.assertEqual(len(got["classes"]["lmgt3"]["service"]), 3)
        self.assertEqual(got["classes"]["hypercar"]["stints"]["first"], [[6, "p"], [7, "a"]])
        said = set(strings(got))
        for word in said:
            self.assertNotIn("Driver", word)
            self.assertNotIn("Team", word)
            self.assertNotIn("Made-up GT3", word)
        self.assertFalse(said & {"7", "8", "50", "51", "52", "53"})

    def test_a_file_that_hides_fuel_gives_stint_lengths_only(self):
        """ClientFuelVisible 2: the fills in the file are not to be believed, so no stop is a sample
        of the stand; the laps the cars stopped on are still true."""
        parsed = rx.parse(rx.parse_bytes(HIDDEN.read_bytes()))
        got = pb.file_samples(parsed, rx.extract(parsed))
        for cls in got["classes"].values():
            self.assertEqual(cls["service"], [])
            self.assertEqual(cls["repair"], [])
        self.assertEqual(got["classes"]["lmgt3"]["stints"]["first"], [[6, "a"], [8, "a"], [7, "a"]])
        self.assertEqual(got["classes"]["hypercar"]["stints"]["first"][0], [6, "o"])

    def test_what_is_not_a_plain_stop_is_left_out(self):
        parsed, ex, sm = race("Track A", "Hyper", [(50.0, 0.5, 4, False), (51.0, 0.5, 3, False), (52.0, 0.5, 1, False)],
                              drive_throughs=(20.0, 2.0, 150.0))
        sm["Hyper"]["fill"].append({"loss_s": None, "ve": 0.5, "fill": 0.4, "tyres": 0, "control": "ai"})
        sm["Hyper"]["fill"].append({"loss_s": 44.0, "ve": None, "fill": None, "tyres": 0, "control": "ai"})
        sm["Hyper"]["repair"] = [{"loss_s": 130.0, "ve": 0.5, "fill": 0.4, "tyres": 0, "control": "online", "contacts": 2, "only": True},
                                 {"loss_s": 50.0, "ve": 0.5, "fill": 0.4, "tyres": 0, "control": "online", "contacts": 1, "only": False}]
        sm[""] = {"fill": [{"loss_s": 50.0, "ve": 0.5, "fill": 0.4, "tyres": 0, "control": "ai"}]}
        got = pb.file_samples(parsed, ex, sm)["classes"]
        self.assertEqual(set(got), {"hypercar"})                             # a car with no class: nowhere to file it
        self.assertEqual(got["hypercar"]["service"], [[50.0, 0.5, 0.4, 4, 0, "a", 0]])     # three wheels, one wheel: out
        self.assertEqual(got["hypercar"]["repair"], [[130.0, 0.5, 0.4, 0, 0, "o", 2]])     # the other is among the fills
        self.assertEqual(got["hypercar"]["lanes"], [[20.0, "a"]])               # 2 s and 150 s are no pit lane

    def test_one_cars_stints(self):
        """First stop, laps between stops and laps on a set of tyres. A stop under a yellow ends no
        stint that is kept (LMU has only local yellows, and a stop under one is not a planned one), a
        second visit and a penalty-only stop end none at all, a garage visit loses the thread, and
        after two tyres the set has no one age."""
        stop = lambda lap, tyres=0, **more: {"lap": lap, "tyres": tyres, "fill": 0.9, **more}   # noqa: E731
        car = {"stops": [stop(10, 4), stop(22), stop(34, 4), stop(40, 4, fcy=True), stop(52, 2), stop(64, 4),
                         stop(65, 0, second_visit=True), {"lap": 76, "tyres": 0, "fill": 0.0, "penalty": {"kind": "stop-go"}},
                         stop(88, 4), stop(95, 4, garage=True), stop(100, 4), stop(110, None), {"lap": None, "tyres": 4}]}
        first, fuel, tyre = pb.car_stints(car)
        self.assertEqual(first, [10])
        self.assertEqual(fuel, [12, 12, 12, 12, 24, 10])
        self.assertEqual(tyre, [10, 24, 24])
        self.assertEqual(pb.car_stints({}), ([], [], []))


    def test_a_live_stand_time_takes_its_fill_and_tyres_from_the_file(self):
        """The stand is what this app timed; what went in is what the file shows (seen, never the live
        guess: the verdict above said two tyres and 0.9 of a tank, the file says four and 0.5)."""
        got = pb.live_samples(*timed_live(), True)
        self.assertEqual(got, {"hypercar": [[33.0, 0.6, 0.5, 4, 0, "p", 0], [30.5, 0.75, 0.6, 0, 1, "a", 0]]})
        self.assertNotIn("Test Driver", json.dumps(got))

    def test_a_live_stop_that_cannot_be_trusted_is_skipped(self):
        """`final_from_exit`: no reading was taken after the lane exit, so its fill is only an
        estimate. Never learnt from; nor a partial visit, a repair, a penalty or a stop under yellow."""
        for more in ({"final_from_exit": True}, {"partial": True}, {"garage": True}, {"drive_through": True},
                     {"yellow": True}, {"fcy": True}, {"penalty": {"s": 10}}, {"counted": False}, {"stand_s": None},
                     {"stand_s": 0.4}, {"verdict": {"kind": "penalty"}}, {"verdict": {"kind": "service", "repair": "seen"}}):
            got = pb.live_samples(*timed_live(**more), True)
            self.assertEqual(got, {"hypercar": [[33.0, 0.6, 0.5, 4, 0, "p", 0]]}, more)
        live, checked, ex = timed_live()
        ex["cars"][1]["stops"][0]["fcy"] = True                               # the file says: under a yellow
        self.assertEqual(len(pb.live_samples(live, checked, ex, True)["hypercar"]), 1)
        checked["stops"][0]["paired"] = False                                 # not found in the file
        self.assertEqual(pb.live_samples(live, checked, ex, True), {})

    def test_no_stand_times_without_the_check_or_with_fuel_hidden(self):
        live, checked, ex = timed_live()
        self.assertEqual(pb.live_samples(live, None, ex, True), {})
        self.assertEqual(pb.live_samples(live, checked, ex, False), {})
        self.assertEqual(pb.live_samples([], checked, ex, True), {})


# -- the book --------------------------------------------------------------------------------------

class TheBook(Folder):
    def test_a_fresh_book_is_empty_and_writes_nothing_until_saved(self):
        b = self.book()
        t = b.totals()
        self.assertEqual((t["files"], t["stops"], t["classes"], t["backfill"]), (0, 0, {}, None))
        self.assertFalse(t["read_only"])
        self.assertIsNone(t["note"])
        self.assertIsNone(b.view("lmu", "Track A"))
        self.assertFalse(b.knows("2026_12_01_12_30_00-11R1.xml"))
        self.assertFalse(self.path.parent.exists())                           # not even its folder
        b.save_if_dirty()
        self.assertFalse(self.path.exists())
        self.assertTrue(b.save())
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["version"], pb.FILE_VERSION)

    def test_a_book_with_no_file_learns_but_never_saves(self):
        b = pb.Book()
        self.assertGreater(learn(b, "2026_12_01_12_30_00-11R1.xml", 1, race("Track A", "Hyper", made_up(1, 30, FIXED_A))), 0)
        self.assertFalse(b.save())
        self.assertIsNotNone(b.view("lmu", "Track A"))

    def test_learn_save_and_load_give_the_same_book(self):
        b = self.learnt()
        self.assertTrue(b.dirty)
        self.assertTrue(b.save())
        self.assertFalse(b.dirty)
        again = self.book()
        self.assertIsNone(again.note)
        self.assertFalse(again.read_only)
        self.assertEqual(again.data["games"], b.data["games"])
        self.assertEqual(again.data["files"], b.data["files"])
        self.assertEqual(again.data["next_id"], 3)
        for k in ("files", "stops", "classes", "backfill"):
            self.assertEqual(again.totals()[k], b.totals()[k], k)
        self.assertEqual(again.totals()["stops"], 100)
        self.assertEqual(again.view("lmu", "Track A").summary()["classes"], b.view("lmu", "Track A").summary()["classes"])
        self.assertFalse(again.dirty)                                         # loading alone is no reason to write

    def test_the_file_is_written_whole_or_not_at_all(self):
        """Written to a temporary file of its own and moved into place: nothing half-written is ever
        at the book's name, and no temporary file is left behind."""
        b = self.learnt()
        b.done_backfill(2, 100)
        self.assertTrue(b.save())
        self.assertEqual([p.name for p in self.path.parent.iterdir()], [pb.BOOK_NAME])
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["saved_at"], WALL)
        self.assertEqual(data["backfill"], {"at": WALL, "files": 2, "stops": 100})
        self.assertEqual(set(data), {"version", "files", "next_id", "backfill", "games", "saved_at"})

    def test_a_book_that_cannot_be_written_says_so_and_raises_nothing(self):
        blocker = self.tmp / "a-file"
        blocker.write_text("in the way", encoding="utf-8")
        b = self.book(blocker / pb.BOOK_NAME)                                 # its folder cannot be made
        learn(b, "2026_12_01_12_30_00-11R1.xml", 1, race("Track A", "Hyper", made_up(1, 30, FIXED_A)))
        self.assertFalse(b.save())
        self.assertEqual(blocker.read_text(encoding="utf-8"), "in the way")
        self.assertEqual([p.name for p in self.tmp.iterdir()], ["a-file"])

    def test_a_damaged_file_is_put_aside_and_a_new_book_begun(self):
        for n, text in enumerate(('{"version": 1, "games": {"lmu": {"cla', "[1, 2, 3]", '{"version": "one"}', '{"games": {}}', "")):
            self.path.parent.mkdir(exist_ok=True)
            self.path.write_text(text, encoding="utf-8")
            b = self.book()
            bad = self.path.with_name(pb.BAD_NAME)
            self.assertEqual(bad.name, "stand-book.bad.json")
            self.assertEqual(bad.read_text(encoding="utf-8"), text, n)        # one kept: the latest
            self.assertFalse(self.path.exists(), n)
            self.assertIn("damaged", b.note)
            self.assertFalse(b.read_only)
            self.assertEqual(b.totals()["files"], 0)
            # The new book works: it learns and is written under the book's own name.
            self.assertGreater(learn(b, "2026_12_01_12_30_00-11R1.xml", 1, race("Track A", "Hyper", made_up(1, 30, FIXED_A))), 0)
            self.assertTrue(b.save())
            self.assertEqual(self.book().totals()["files"], 1)

    def _newer(self) -> bytes:
        self.learnt().save()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["version"] = pb.FILE_VERSION + 1
        data["something_new"] = {"kept": "by the newer version"}
        self.path.write_text(json.dumps(data), encoding="utf-8")
        return self.path.read_bytes()

    def test_a_newer_versions_file_is_used_but_never_written(self):
        """After a roll back to an older app the newer app's book must survive untouched: an older
        version would drop what it does not know. Read, used as it is, never added to."""
        before = self._newer()
        b = self.book()
        self.assertTrue(b.read_only)
        self.assertIn("newer version", b.note)
        self.assertAlmostEqual(b.view("lmu", "Track A").part("Hyper", "fill")["v"], RATE, delta=0.4)
        self.assertEqual(learn(b, "2026_12_03_12_30_00-11R1.xml", 5, race("Track A", "Hyper", made_up(3, 30, FIXED_A))), 0)
        self.assertFalse(b.knows("2026_12_03_12_30_00-11R1.xml"))
        self.assertFalse(b.seed("lmu", "Hyper", {"from": "game", "base_s": 4.0, "tyres4_s": 18.0, "energy_tank_s": 40.0}))
        b.done_backfill(1, 1)
        b.save_if_dirty()
        self.assertFalse(b.save())
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual([p.name for p in self.path.parent.iterdir()], [pb.BOOK_NAME])     # not put aside either
        self.assertTrue(b.totals()["read_only"])

    def test_the_same_results_file_is_never_learnt_twice(self):
        b = self.book()
        name = "2026_12_01_12_30_00-11R1.xml"
        one = race("Track A", "Hyper", made_up(1, 60, FIXED_A))
        self.assertEqual(learn(b, name, 1000, one), 60)
        rev = b.rev
        fill = b.view("lmu", "Track A").figures("Hyper")["fill"]
        self.assertEqual(learn(b, name, 1000, one), 0)
        self.assertEqual(b.totals()["stops"], 60)
        self.assertEqual(b.rev, rev)                                          # nothing changed: the Engineer keeps its copy
        self.assertEqual(b.view("lmu", "Track A").figures("Hyper")["fill"], fill)
        self.assertTrue(b.knows(name))
        self.assertTrue(b.knows(name, 1000))
        self.assertFalse(b.knows(name, 999))
        self.assertFalse(b.knows("2026_12_02_12_30_00-11R1.xml"))
        self.assertEqual(learn(b, "", 1000, one), 0)                          # a file with no name is no file

    def test_a_file_that_changed_or_the_live_check_of_a_race_replaces_its_stops(self):
        """The game writes on to a results file through an event, and the live check of a race learns
        from a file Learn from past races may have read already: its stops are replaced, never added
        a second time."""
        b = self.book()
        name = "2026_12_01_12_30_00-11R1.xml"
        learn(b, name, 1000, race("Track A", "Hyper", made_up(1, 60, FIXED_A)))
        self.assertEqual(learn(b, name, 2000, race("Track A", "Hyper", made_up(1, 70, FIXED_A))), 70)
        self.assertEqual(b.totals()["stops"], 70)
        stands = {"hyper": [[33.0, 0.6, 0.5, 4, 0, "p", 0]]}
        self.assertEqual(learn(b, name, 2000, race("Track A", "Hyper", made_up(1, 70, FIXED_A)), stands=stands, live=True), 70)
        self.assertEqual(learn(b, name, 2000, race("Track A", "Hyper", made_up(1, 70, FIXED_A)), stands=stands, live=True), 70)
        self.assertEqual(b.totals()["stops"], 70)             # the stand is one of the seventy, timed in the box
        self.assertEqual(b.totals()["files"], 1)
        self.assertEqual(b.data["files"][name], {"id": 1, "size": 2000, "stops": 70, "live": True})
        self.assertEqual(len(b.data["games"]["lmu"]["classes"]["hypercar"]["service"][pb.STAND]), 1)

    def test_three_stops_of_our_own_timed_live_are_three_stops_in_the_book(self):
        """SUMS-4, as the app learns a live race: the results file's stops and the stands this app
        timed for the same three stops. Three stops learnt, three in the totals, and one race of our
        own does not push aside what 150 past stops taught."""
        b = self.book()
        own = [(round(FIXED_A + RATE * 1.0, 1), 1.0, 0, False), (round(FIXED_A + RATE * 0.95, 1), 0.95, 0, False),
               (round(FIXED_A + RATE * 0.4 + 4.0, 1), 0.4, 0, False)]
        parsed, ex, sm = race("Track A", "Hyper", own, "p")
        stands = {"hyper": [[round(y - 20.0, 1), fill, round(fill * 0.8, 3), t, 0, "p", 0] for y, fill, t, _ in own]}
        self.assertEqual(b.learn("2026_12_01_12_30_00-11R1.xml", 1000, parsed, ex, sm=sm, stands=stands, live=True), 3)
        self.assertEqual(b.data["files"]["2026_12_01_12_30_00-11R1.xml"]["stops"], 3)
        self.assertEqual(len(b.data["games"]["lmu"]["classes"]["hypercar"]["service"][pb.STAND]), 3)      # kept: they give the base
        learn(b, "2026_12_02_12_30_00-11R1.xml", 2000, race("Track A", "Hyper", made_up(1, 150, FIXED_A, slow=0.0)))
        self.assertEqual((b.totals()["stops"], b.totals()["classes"]), (153, {"Hypercar": 153}))
        figs = b.view("lmu", "Track A").figures("Hyper")
        self.assertEqual(figs["samples"], {"ai": 150, "online": 0, "own": 3})
        self.assertEqual(figs["fill"]["src"], "all")
        self.assertAlmostEqual(figs["fill"]["v"], RATE, delta=0.5)

    def test_only_the_latest_stops_are_kept(self):
        """The book never grows without end: the latest SAMPLES_KEEP stops per track for the AI's
        crews and as many for online and own, the latest stint lengths and drive-throughs."""
        b = self.book()
        ai = made_up(1, pb.SAMPLES_KEEP + 50, FIXED_A)
        online = made_up(2, 12, FIXED_A)
        learn(b, "2026_12_01_12_30_00-11R1.xml", 1, race("Track A", "Hyper", online, "o"), refit=False)
        learn(b, "2026_12_02_12_30_00-11R1.xml", 2, race("Track A", "Hyper", ai, "a"), refit=False)
        got = b.data["games"]["lmu"]["classes"]["hypercar"]["service"]["tracka"]
        self.assertEqual(len(got), pb.SAMPLES_KEEP + 12)                      # the online stops are not pushed out
        self.assertEqual([r[0] for r in got if r[5] == "o"], [y for y, *_ in online])
        self.assertEqual([r[0] for r in got if r[5] == "a"], [y for y, *_ in ai[50:]])
        cars = [a_car("Hyper", [10 + i % 5]) for i in range(pb.STINTS_KEEP + 10)]
        learn(b, "2026_12_03_12_30_00-11R1.xml", 3, race("Track A", "Hyper", cars=cars,
                                                        drive_throughs=[20.0 + 0.01 * i for i in range(pb.LANES_KEEP + 10)]), refit=False)
        cls = b.data["games"]["lmu"]["classes"]["hypercar"]
        self.assertEqual(len(cls["stints"]["tracka"]["first"]), pb.STINTS_KEEP)
        self.assertEqual(len(cls["lanes"]["tracka"]), pb.LANES_KEEP)
        self.assertEqual(cls["lanes"]["tracka"][-1][0], 20.7)                 # the latest are the ones kept

    def test_no_name_ever_reaches_the_file(self):
        """Privacy: results files hold real people's names. Names are fed in here everywhere a caller
        could leave one, with a car number and a car model: none of it is in the saved text. Only the
        track, the class and the results file's own name are words in the book."""
        b = self.book()
        parsed, ex, sm = race("Track A", "Hyper", made_up(1, 60, FIXED_A), "o", course="Track A Grand Prix",
                              drive_throughs=(20.0, 20.2, 20.4), repairs=[(120.0, 0.5, 0, False)],
                              cars=[a_car("Hyper", [10, 22, 34], "o", number="913")])
        parsed.update(drivers=["Test Driver 1"], server="Test Server 9", cars=[{"number": "913", "driver": "Test Driver 1"}])
        ex["cars"][0].update(driver="Test Driver 2", team="Test Team 3", name="Test Driver 2")
        for s in sm["Hyper"]["fill"] + sm["Hyper"]["repair"] + sm["Hyper"]["drive_through"]:
            s.update(driver="Test Driver 4", team="Test Team 5", number="913")
        b.learn("2026_12_01_12_30_00-11R1.xml", 1000, parsed, ex, sm=sm, live=True,
                stands=pb.live_samples(*timed_live(), True))
        b.seed("lmu", "Hyper", {"from": "game", "base_s": 4.0, "tyres4_s": 18.0, "swap_s": 22.0, "energy_tank_s": 40.0,
                                "driver": "Test Driver 6"})
        b.done_backfill(1, 60)
        self.assertTrue(b.save())
        text = self.path.read_text(encoding="utf-8")
        for word in ("Test Driver", "Test Team", "Test Server", "Made-up Car", self.tmp.name):
            self.assertNotIn(word, text)
        self.assertNotIn("913", set(strings(json.loads(text))))               # the car's number
        allowed = {"Track A", "Track A Grand Prix", "tracka", "Hypercar", "hypercar", "lmu", pb.STAND,
                   "2026_12_01_12_30_00-11R1.xml", "a", "o", "p", "ai", "online", "own", "all", "learnt", "game",
                   "assumed", "energy", "fuel", "high", "medium", "low", "drive-throughs", "live stands",
                   "stops less the base", "alongside the fuel", "the energy's time over the fuel's share"}
        words = {s for s in strings(json.loads(text)) if any(ch.isupper() or ch == " " for ch in s)}
        self.assertEqual(words - allowed, set())
        for cls in json.loads(text)["games"]["lmu"]["classes"].values():
            for part in ("service", "repair"):
                for stops in cls[part].values():
                    for r in stops:
                        self.assertEqual(len(r), 8)
                        self.assertIn(r[5], ("a", "o", "p"))
                        self.assertTrue(all(x is None or isinstance(x, (int, float)) for x in r[:5] + r[6:]), r)

    def test_the_games_own_pit_timing_is_the_starting_figure_once(self):
        b = self.learnt()
        rev = b.rev
        model = {"from": "game", "base_s": 4.0, "tyres4_s": 17.0, "swap_s": 22.0, "energy_tank_s": 41.0, "fuel_tank_s": 50.0}
        self.assertTrue(b.seed("lmu", "Hyper", model))
        self.assertEqual(b.data["games"]["lmu"]["classes"]["hypercar"]["start"],
                         {"from": "game", "base": 4.0, "tyres4": 17.0, "swap": 22.0, "fill": 41.0})
        self.assertTrue(b.dirty)
        b.refit()                                                             # (seed leaves the sums to a thread of their own)
        self.assertGreater(b.rev, rev)
        rev = b.rev
        self.assertFalse(b.seed("lmu", "Hyper", model))                        # the same figures: nothing changes
        self.assertEqual(b.rev, rev)
        b.save()
        again = self.book()
        self.assertFalse(again.seed("lmu", "Hyper", model))                    # nor after a restart
        self.assertEqual(again.view("lmu", "Track A").figures("Hyper")["start"]["from"], "game")
        # Assumed figures are not the game's; iRacing's are not learnt into the LMU book; and a figure
        # the game gives that is out of range is not a starting figure.
        self.assertFalse(b.seed("lmu", "Hyper", {**model, "from": "assumed"}))
        self.assertFalse(b.seed("iracing", "Hyper", model))
        self.assertFalse(b.seed("lmu", None, model))
        self.assertFalse(b.seed("lmu", "Hyper", None))
        self.assertTrue(b.seed("lmu", "GT3", {"from": "game", "base_s": 400.0, "tyres4_s": 0.5, "energy_tank_s": None, "fuel_tank_s": 45.0}))
        self.assertEqual(b.data["games"]["lmu"]["classes"]["lmgt3"]["start"], {"from": "game", "fill": 45.0})

    def test_a_track_has_its_own_figure_only_after_five_stops_there(self):
        """The per-track layer: four stops at a new track are too few for its fixed part, so a whole
        stop there is not given (today's figures stay); the fifth makes it."""
        b = self.book()
        learn(b, "2026_12_01_12_30_00-11R1.xml", 1, race("Track A", "Hyper", clean(40, FIXED_A)))
        learn(b, "2026_12_02_12_30_00-11R1.xml", 2, race("Track B", "Hyper", clean(pb.TRACK_MIN - 1, FIXED_B)))
        v = b.view("lmu", "Track B")
        self.assertNotIn("trackb", v.figures("Hyper")["tracks"])
        self.assertIsNone(v.total("Hyper", 1.0, 4))
        self.assertIsNotNone(v.stand("Hyper", 1.0, 4))                        # the crew works the same everywhere
        learn(b, "2026_12_03_12_30_00-11R1.xml", 3, race("Track B", "Hyper", [(round(FIXED_B + RATE * 0.5, 1), 0.5, 0, False)]))
        v = b.view("lmu", "Track B")
        self.assertEqual(v.figures("Hyper")["tracks"]["trackb"]["fixed"]["n"], pb.TRACK_MIN)
        self.assertAlmostEqual(v.total("Hyper", 1.0, 4)[0], FIXED_B + RATE + T4, delta=0.5)

    def test_stint_lengths_come_from_the_laps_the_cars_stopped_on(self):
        """Six cars in a one-hour race, each stopping on laps 10, 22 and 34 for four tyres: a first
        stop on lap 10 and 12-lap stints, kept with the race's length and given back for this track
        only."""
        b = self.book()
        cars = [a_car("Hyper", [10, 22, 34], "o", number=str(i)) for i in range(6)]
        self.assertEqual(learn(b, "2026_12_01_12_30_00-11R1.xml", 1, race("Track A", "Hyper", cars=cars, minutes=60.0)), 0)
        b.save()
        got = self.book().view("lmu", "Track A").stint("Hyper", 60.0)
        self.assertEqual(got["first"], {"laps": 10, "lo": 10, "hi": 10, "n": 6, "like": True})
        self.assertEqual(got["fuel"], {"laps": 12, "lo": 12, "hi": 12, "n": 12, "like": True})
        self.assertEqual((got["tyre"]["laps"], got["tyre"]["n"]), (12, 18))
        self.assertEqual(b.data["games"]["lmu"]["classes"]["hypercar"]["stints"]["tracka"]["first"][0], [10, 60, "o", 1])
        self.assertIsNone(b.view("lmu", "Track B").stint("Hyper", 60.0))
        self.assertIsNone(b.view("lmu", "Track A").stint("GT3", 60.0))

    def test_a_layouts_name_finds_its_venue_and_an_unknown_game_has_no_view(self):
        b = self.book()
        learn(b, "2026_12_01_12_30_00-11R1.xml", 1, race("Made-up Raceway", "Hyper", made_up(1, 60, FIXED_A),
                                                        course="Made-up Raceway Grand Prix"))
        self.assertEqual(b.track_key("lmu", "Made-up Raceway Grand Prix"), "madeupraceway")
        v = b.view("lmu", "Made-up Raceway Grand Prix")
        self.assertEqual((v.track, v.track_name), ("madeupraceway", "Made-up Raceway"))
        self.assertIsNotNone(v.total("Hyper", 1.0))
        other = b.view("lmu", "Somewhere Else")
        self.assertEqual((other.track, other.track_name), ("somewhereelse", None))
        self.assertIsNone(other.total("Hyper", 1.0))
        self.assertIsNotNone(other.stand("Hyper", 1.0))
        self.assertIsNone(b.view("lmu", None).track)
        self.assertIsNone(b.view("iracing", "Made-up Raceway"))
        self.assertIsNone(b.view(None, "Made-up Raceway"))

    def test_the_figures_change_the_rev_and_nothing_else_does(self):
        """The Engineer takes a new copy only when `rev` moved: it must move when a race is learnt and
        stay while the book is only read or saved."""
        b = self.book()
        self.assertEqual(b.rev, 0)
        learn(b, "2026_12_01_12_30_00-11R1.xml", 1, race("Track A", "Hyper", made_up(1, 60, FIXED_A)))
        self.assertEqual(b.rev, 1)
        b.view("lmu", "Track A").summary()
        b.totals()
        b.save()
        b.refit()
        b.done_backfill(1, 60)
        self.assertEqual(b.rev, 1)
        learn(b, "2026_12_02_12_30_00-11R1.xml", 2, race("Track A", "Hyper", made_up(2, 60, FIXED_A)), refit=False)
        self.assertEqual(b.rev, 1)                                            # Learn from past races: one refit at the end
        b.refit()
        self.assertEqual(b.rev, 2)

    def test_figures_from_older_sums_are_worked_out_again_at_load(self):
        self.learnt().save()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["games"]["lmu"]["classes"]["hypercar"]["figures"] = {"sums": pb.FIGURES_VERSION - 1, "fill": fig(99.0, 500)}
        self.path.write_text(json.dumps(data), encoding="utf-8")
        figs = self.book().view("lmu", "Track A").figures("Hyper")
        self.assertEqual(figs["sums"], pb.FIGURES_VERSION)
        self.assertAlmostEqual(figs["fill"]["v"], RATE, delta=0.4)

    def test_an_edited_file_with_parts_of_the_wrong_shape_still_loads(self):
        self.learnt().save()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        cls = data["games"]["lmu"]["classes"]["hypercar"]
        cls["service"]["tracka"] += [[50.0, 0.5], "a stop", None, [None, 0.5, 0.4, 0, 0, "a", 0, 1], [50.0, 0.5, 0.4, 0, 0, "a", 0, "one"]]
        cls["service"]["trackz"] = "none"
        cls["lanes"] = [1, 2]
        cls["stints"] = {"tracka": {"first": [[10], "x", [10, 60, "a", 1]], "odd": [[1, 2, "a", 1]]}, "trackb": 7}
        data["games"]["lmu"]["classes"]["gt3"] = "not a class"
        data["games"]["rf9"] = ["not a game"]
        data["files"]["x" * 300] = {"id": 9}
        data["files"]["no-id"] = {"size": 4}
        data["backfill"] = "yesterday"
        self.path.write_text(json.dumps(data), encoding="utf-8")
        b = self.book()
        self.assertIsNone(b.note)
        self.assertEqual(b.totals()["stops"], 100)
        self.assertIsNone(b.totals()["backfill"])
        self.assertEqual(set(b.data["games"]), {"lmu"})
        self.assertEqual(b.data["games"]["lmu"]["classes"]["hypercar"]["stints"], {"tracka": {"first": [[10, 60, "a", 1]]}})
        self.assertEqual(b.data["next_id"], 10)
        self.assertTrue(all(len(name) <= 120 for name in b.data["files"]))
        self.assertAlmostEqual(b.view("lmu", "Track A").part("Hyper", "fill")["v"], RATE, delta=0.4)

    def test_a_row_with_a_word_where_a_number_belongs_is_dropped_not_fatal(self):
        """FILES-2 / SUMS-7. Only a row's length, its first value and its last were checked, so a row
        with a word where a fill belongs got through and the sums raised TypeError out of Book(...):
        the app did not start. The one row is dropped, the six good ones stay."""
        self.path.parent.mkdir()
        stops = kept(clean(6, FIXED_A)) + [[50.0, "half", None, 4, 0, "a", 0, 1]]
        self.path.write_text(json.dumps({"version": pb.FILE_VERSION, "files": {}, "games": {"lmu": {"tracks": {}, "classes": {
            "hypercar": {"name": "Hypercar", "service": {"tracka": stops}}}}}}), encoding="utf-8")
        b = self.book()
        self.assertIsNone(b.note)
        self.assertEqual(b.totals()["stops"], 6)
        self.assertTrue(self.path.exists())                                   # not put aside for one row

    def test_a_stint_row_with_a_word_for_the_race_length_is_dropped_not_fatal(self):
        """FILES-2. A word where a race's minutes belong was kept, and View.stint raised TypeError
        ('str' - 'int') on every update at that track."""
        self.path.parent.mkdir()
        stints = {"tracka": {"first": [[10 + i, "an hour", "a", 1] for i in range(6)] + [[10, 60, ["a"], 1], [10, 60, "x", 1],
                                                                                         [True, 60, "a", 1], [10, 60, "a", 1.5]]}}
        self.path.write_text(json.dumps({"version": pb.FILE_VERSION, "files": {}, "games": {"lmu": {
            "tracks": {"tracka": {"name": "Track A"}}, "classes": {"hypercar": {"name": "Hypercar", "stints": stints}}}}}),
            encoding="utf-8")
        b = self.book()
        self.assertEqual(b.data["games"]["lmu"]["classes"]["hypercar"]["stints"], {"tracka": {"first": []}})
        v = b.view("lmu", "Track A")
        self.assertIsNone(v.stint("Hyper", 60.0))
        self.assertIsNone(v.summary(["Hyper"], 60.0)["classes"]["Hyper"]["stints"])

    # -- a file that cannot be used (FILES-1, FILES-2, FILES-3) --------------------------------------
    def put(self, raw: bytes) -> bytes:
        self.path.parent.mkdir(exist_ok=True)
        self.path.write_bytes(raw)
        return raw

    def test_a_file_that_is_not_utf8_or_is_too_deep_or_too_large_is_put_aside_not_fatal(self):
        """FILES-1. Bytes that are not UTF-8 (the file saved from Notepad as UTF-16 or ANSI) raised
        UnicodeDecodeError and brackets 100,000 deep raised RecursionError, both out of Book(...): the
        app did not start, on any start, until the file was deleted by hand. Each is damage like any
        other: put aside as stand-book.bad.json, a new book begun."""
        self.learnt().save()
        good = self.path.read_text(encoding="utf-8")
        deep = '{"version": 1, "games": ' + "[" * 100_000 + "]" * 100_000 + "}"
        for n, raw in enumerate((good.encode("utf-16"), good.encode("utf-8")[:40] + b"\xfc" + good.encode("utf-8")[40:],
                                 deep.encode("utf-8"), b"\x00" * 64)):
            self.put(raw)
            b = self.book()                                                   # never raises
            bad = self.path.with_name(pb.BAD_NAME)
            self.assertEqual(bad.read_bytes(), raw, n)
            self.assertFalse(self.path.exists(), n)
            self.assertIn("damaged", b.note)
            self.assertFalse(b.read_only)
            self.assertEqual(b.totals()["files"], 0)
            self.assertGreater(learn(b, "2026_12_01_12_30_00-11R1.xml", 1, race("Track A", "Hyper", made_up(1, 30, FIXED_A))), 0)
            self.assertTrue(b.save())
        # A file far larger than any book is not read whole: damage too.
        self.put(good.encode("utf-8"))
        with mock.patch.object(pb, "FILE_MAX_BYTES", 500):
            b = self.book()
        self.assertIn("damaged", b.note)
        self.assertEqual(self.path.with_name(pb.BAD_NAME).read_bytes(), good.encode("utf-8"))

    def test_a_file_notepad_saved_with_a_mark_at_its_start_is_read(self):
        """A byte order mark is how Notepad saves UTF-8: such a book was put aside as damaged."""
        self.learnt().save()
        self.put(b"\xef\xbb\xbf" + self.path.read_bytes())
        b = self.book()
        self.assertIsNone(b.note)
        self.assertEqual(b.totals()["stops"], 100)
        self.assertFalse(self.path.with_name(pb.BAD_NAME).exists())

    def test_a_number_too_long_to_be_one_is_dropped_not_fatal(self):
        """FILES-1. A whole number of 400 digits (next_id, or a stop's seconds) raised OverflowError
        out of Book(...). It is no number the book can use: dropped where it stands."""
        long = "9" * 400
        stops = json.dumps(kept(clean(6, FIXED_A)))[:-1] + f", [{long}, 0.5, 0.4, 0, 0, \"a\", 0, 1], [50.0, {long}, 0.4, 0, 0, \"a\", 0, 1]]"
        self.put(('{"version": 1, "next_id": %s, "files": {"a.xml": {"id": %s}, "b.xml": {"id": 4, "stops": %s}}, "games": {"lmu": '
                  '{"tracks": {}, "classes": {"hypercar": {"name": "Hypercar", "service": {"tracka": %s}}}}}}'
                  % (long, long, long, stops)).encode("utf-8"))
        b = self.book()
        self.assertIsNone(b.note)
        self.assertEqual(b.totals()["stops"], 6)
        self.assertEqual((set(b.data["files"]), b.data["next_id"]), ({"b.xml"}, 5))
        self.assertTrue(self.path.exists())
        self.assertIsNone(pb._num(int(long)))

    def test_whatever_goes_wrong_while_loading_the_app_still_gets_a_book(self):
        """Loading can never raise out of Book(...): the server makes the Book as the app starts."""
        self.learnt().save()
        raw = self.path.read_bytes()
        with mock.patch.object(pb.Book, "_clean", side_effect=MemoryError("made-up fault")):
            b = self.book()
        self.assertIn("damaged", b.note)
        self.assertEqual(self.path.with_name(pb.BAD_NAME).read_bytes(), raw)
        self.put(raw)
        with mock.patch.object(pb.Book, "_load", side_effect=RuntimeError("made-up fault")), \
                mock.patch.object(pb.traceback, "print_exc"):
            b = self.book()
        self.assertTrue(b.read_only)                                          # not understood: never written over
        self.assertIn("could not be read", b.note)
        self.assertFalse(b.save())
        self.assertEqual(self.path.read_bytes(), raw)

    def test_a_book_that_cannot_be_opened_is_left_alone(self):
        """Something at the book's name that cannot be read now (here a folder): nothing is learnt
        this run and nothing is written over it."""
        self.path.mkdir(parents=True)
        b = self.book()
        self.assertTrue(b.read_only)
        self.assertIn("could not be read", b.note)
        self.assertEqual(learn(b, "2026_12_01_12_30_00-11R1.xml", 1, race("Track A", "Hyper", made_up(1, 30, FIXED_A))), 0)
        self.assertFalse(b.save())
        self.assertTrue(self.path.is_dir())
        self.assertEqual([p.name for p in self.path.parent.iterdir()], [pb.BOOK_NAME])

    def test_rows_with_a_value_of_the_wrong_type_are_dropped_one_by_one(self):
        """FILES-2 / SUMS-7. Valid JSON with a wrong inner type: every item of a row is checked, so
        the sums and the View never meet a word, a list or a truth value where a number belongs. The
        good rows beside them stay, and the figures come from those."""
        good = kept(clean(12, FIXED_A))
        odd = [[60.0, "0.9", 0.8, 4, 0, "o", 0, 1],       # a word where the energy fill belongs
               [60.0, 0.9, "0.8", 4, 0, "o", 0, 1],       # ... where the fuel fill belongs
               [60.0, {"fill": 0.9}, 0.8, 4, 0, "o", 0, 1],
               [60.0, 0.9, 0.8, 4, 0, ["o"], 0, 1],       # a list where the source belongs
               [60.0, 0.9, 0.8, 4, 0, "x", 0, 1],         # no such source
               [60.0, 0.9, 0.8, "4", 0, "o", 0, 1],       # tyres as a word
               [60.0, 0.9, 0.8, 3, 0, "o", 0, 1],         # three tyres: never kept
               [60.0, 0.9, 0.8, 4, 2, "o", 0, 1],         # a swap is 0 or 1
               [60.0, 0.9, 0.8, 4, 0, "o", "none", 1],    # contacts as a word
               [60.0, 0.9, 0.8, 4, 0, "o", 0, 1.5],       # half a file id
               [True, 0.9, 0.8, 4, 0, "o", 0, 1],         # "true" seconds
               [60.0, 0.9, 0.8, 4, 0, "o", 0]]            # too short
        lanes = [[20.0, "a", 1], [20.2, "a", 1], [20.4, "a", 1], [20.0, ["a"], 1], [20.0, "z", 1], ["20", "a", 1],
                 [20.0, "a", "one"], [20.0, "a"]]
        self.put(json.dumps({"version": pb.FILE_VERSION, "files": {}, "games": {"lmu": {"tracks": {}, "classes": {
            "hypercar": {"name": "Hypercar", "figures": None, "service": {"tracka": good + odd, "trackb": odd},
                         "repair": {"tracka": odd + good[:1]}, "lanes": {"tracka": lanes}}}}}}).encode("utf-8"))
        b = self.book()                                                       # raised TypeError
        self.assertIsNone(b.note)
        cls = b.data["games"]["lmu"]["classes"]["hypercar"]
        self.assertEqual(cls["service"], {"tracka": good})
        self.assertEqual(cls["repair"], {"tracka": good[:1]})
        self.assertEqual(cls["lanes"], {"tracka": lanes[:3]})
        v = b.view("lmu", "Track A")
        self.assertAlmostEqual(v.part("Hyper", "fill")["v"], RATE, delta=0.2)
        self.assertEqual(v.lane("Hyper")["v"], 20.2)
        self.assertTrue(self.path.exists())
        self.assertFalse(self.path.with_name(pb.BAD_NAME).exists())

    def test_figures_in_the_file_with_a_part_of_the_wrong_type_are_worked_out_again(self):
        """WIRING-3's half of the book. The figures kept in the file were used as they stood, so one
        of the wrong shape (the file can be edited) made the Engineer's reads raise on every update of
        every session: a figure with no `n`, a track's fixed part as a word, a starting figure that
        is a word. A block that is not right in every part is dropped whole and worked out again."""
        self.learnt().save()
        text = self.path.read_text(encoding="utf-8")
        want = self.book().view("lmu", "Track A").summary(race_min=60.0)["classes"]
        self.assertAlmostEqual(want["Hypercar"]["fill"]["v"], RATE, delta=0.4)
        whole = self.book().view("lmu", "Track A").figures("Hyper")
        self.assertEqual(set(whole["tracks"]["tracka"]["beside"]), {"tyres4", "tyres2"})

        def edits():
            yield lambda f: f["fill"].pop("n")
            yield lambda f: f["fill"].update(v="thirty")
            yield lambda f: f["fill"].update(sure="certain")
            yield lambda f: f["fill"].update(se="small")
            yield lambda f: f["fill"].update(src=7)
            yield lambda f: f.update(fill=None)
            yield lambda f: f.update(tyres4=[12.0, 30])
            yield lambda f: f["tracks"]["tracka"].update(fixed="28.0")
            yield lambda f: f["tracks"]["tracka"].update(beside="twelve")
            yield lambda f: f["tracks"]["tracka"]["beside"].update(tyres4={"v": "twelve", "n": 30})
            yield lambda f: f["tracks"]["tracka"]["beside"]["tyres2"].pop("sure")
            yield lambda f: f["tracks"]["tracka"]["beside"]["tyres4"].update(few="both")
            yield lambda f: f["tracks"]["tracka"]["beside"]["tyres4"].update(se_without="wide")
            yield lambda f: f.update(base_beside="twelve")
            yield lambda f: f.update(base_beside={"tyres4": {"v": "twelve", "n": 30}})
            yield lambda f: f["tracks"].update(tracka="a track")
            yield lambda f: f.update(tracks=[1, 2])
            yield lambda f: f["start"].update(base="eight")
            yield lambda f: f["start"].pop("fill")
            yield lambda f: f.update(start="assumed")
            yield lambda f: f.update(samples=[100, 0, 0])
            yield lambda f: f.update(unit="litres")
            yield lambda f: f.update(sd="wide")
            yield lambda f: f.update(ai=[1])
        for n, edit in enumerate(edits()):
            data = json.loads(text)
            edit(data["games"]["lmu"]["classes"]["hypercar"]["figures"])
            self.put(json.dumps(data).encode("utf-8"))
            b = self.book()
            self.assertIsNone(b.note, n)
            v = b.view("lmu", "Track A")
            self.assertEqual(v.summary(race_min=60.0)["classes"], want, n)
            self.assertEqual(v.figures("Hyper"), whole, n)                    # every part of them, shown or not
            self.assertIsNotNone(v.total("Hyper", 1.0, 4), n)
            self.assertEqual(v.model("Hyper", PitModel(base_s=8.0, fuel_tank_s=50.0, energy_tank_s=40.0, tyres4_s=18.0)).source,
                             "learnt", n)
        # Figures that are whole are used as they stand (nothing is worked out at a start for them).
        self.put(text.encode("utf-8"))
        with mock.patch.object(pb, "class_figures", side_effect=AssertionError("worked out again")):
            self.assertEqual(self.book().view("lmu", "Track A").summary(race_min=60.0)["classes"], want)

    def test_the_tyre_time_beside_a_fixed_part_is_kept_in_the_file(self):
        """PB-1. The tyre time a track's fixed part was fitted beside is part of the figures: a book
        read back from its file gives the same whole stop as the one that learnt it (thirty stops
        with tyres at 10 s and three without: 68 s, not the 76 s the starting 18 s would make it)."""
        stops = made_up(1, 30, FIXED_A, t4=10.0, tyres=[4], slow=0.0) + made_up(51, 3, FIXED_A, tyres=[0], slow=0.0)
        b = self.book()
        learn(b, "2026_12_01_12_30_00-11R1.xml", 1000, race("Track A", "Hyper", stops))
        want = b.view("lmu", "Track A")
        self.assertIsNone(want.part("Hyper", "tyres4"))
        self.assertAlmostEqual(want.total("Hyper", 1.0, 4)[0], FIXED_A + RATE + 10.0, delta=1.0)
        self.assertTrue(b.save())
        with mock.patch.object(pb, "class_figures", side_effect=AssertionError("worked out again")):
            again = self.book().view("lmu", "Track A")
        self.assertEqual(again.total("Hyper", 1.0, 4), want.total("Hyper", 1.0, 4))
        self.assertEqual(again.figures("Hyper"), want.figures("Hyper"))
        self.assertEqual(set(again.figures("Hyper")["tracks"]["tracka"]["beside"]), {"tyres4"})

    def test_figures_kept_before_a_whole_stop_added_up_are_worked_out_again(self):
        """PB-1. A file the app wrote before this (its sums numbered 2) holds whole, well-shaped
        figures with no tyre time beside the fixed part: used as they stand, a whole stop with tyres
        would stay 8 s out until the next race was learnt. They are worked out again at the start."""
        stops = made_up(1, 30, FIXED_A, t4=10.0, tyres=[4], slow=0.0) + made_up(51, 3, FIXED_A, tyres=[0], slow=0.0)
        b = self.book()
        learn(b, "2026_12_01_12_30_00-11R1.xml", 1000, race("Track A", "Hyper", stops))
        self.assertTrue(b.save())
        data = json.loads(self.path.read_text(encoding="utf-8"))
        figs = data["games"]["lmu"]["classes"]["hypercar"]["figures"]
        figs["sums"] = 2
        del figs["tracks"]["tracka"]["beside"]
        self.put(json.dumps(data).encode("utf-8"))
        again = self.book().view("lmu", "Track A")
        self.assertEqual(again.figures("Hyper")["sums"], pb.FIGURES_VERSION)
        self.assertAlmostEqual(again.total("Hyper", 1.0, 4)[0], FIXED_A + RATE + 10.0, delta=1.0)

    def _learnt_live(self) -> pb.Book:
        """PB3-1. A book that has learnt one race as the app learns a live one: thirty stops with
        four tyres by a crew at 10 s and three without (a 22 s lane, an 8 s base, 40 s a whole
        fill), and the stand of each of them as this app timed it in the box."""
        totals = (made_up(1, 30, 30.0, rate=40.0, t4=10.0, tyres=[4], slow=0.0)
                  + made_up(51, 3, 30.0, rate=40.0, tyres=[0], slow=0.0))
        stands = {"hyper": [[round(y - 22.0, 1), fill, round(fill * 0.8, 3), t, 0, "a", 0] for y, fill, t, _ in totals]}
        b = self.book()
        parsed, ex, sm = race("Track A", "Hyper", totals)
        self.assertEqual(b.learn("2026_12_01_12_30_00-11R1.xml", 1000, parsed, ex, sm=sm, stands=stands, live=True), 33)
        return b

    def test_the_tyre_time_beside_the_base_is_kept_in_the_file(self):
        """PB3-1. The tyre time the live stands' base was fitted beside is part of the figures: a
        book read back from its file gives the same stand as the one that learnt it (58 s for a
        whole fill and four tyres, not the 66 s the starting 18 s would make it), with nothing
        worked out again. A value of it damaged in the file never raises: the figures are worked
        out again from the stops and come out the same."""
        b = self._learnt_live()
        want = b.view("lmu", "Track A")
        self.assertIsNone(want.part("Hyper", "tyres4"))
        self.assertEqual(want.part("Hyper", "base")["how"], "live stands")
        self.assertAlmostEqual(want.stand("Hyper", 1.0, 4, base_s=8.0)[0], 8.0 + 40.0 + 10.0, delta=1.0)
        self.assertAlmostEqual(want.lane("Hyper")["v"] + want.stand("Hyper", 1.0, 4)[0], want.total("Hyper", 1.0, 4)[0])
        self.assertTrue(b.save())
        text = self.path.read_text(encoding="utf-8")
        kept_ = json.loads(text)["games"]["lmu"]["classes"]["hypercar"]["figures"]
        self.assertEqual(kept_["sums"], pb.FIGURES_VERSION)
        self.assertEqual(set(kept_["base_beside"]), {"tyres4"})
        self.assertEqual(kept_["base_beside"], kept_["tracks"]["tracka"]["beside"])
        with mock.patch.object(pb, "class_figures", side_effect=AssertionError("worked out again")):
            again = self.book().view("lmu", "Track A")
        self.assertEqual(again.figures("Hyper"), want.figures("Hyper"))
        self.assertEqual(again.stand("Hyper", 1.0, 4, base_s=8.0), want.stand("Hyper", 1.0, 4, base_s=8.0))
        good = dict(kept_["base_beside"]["tyres4"])
        for n, bad in enumerate(("ten", 5, None, [1, 2], {"tyres4": 10.0}, {"tyres4": None}, {"tyres4": [10.0]},
                                 {"tyres4": {**good, "v": "ten"}}, {"tyres4": {**good, "v": True}}, {"tyres4": {**good, "se": "wide"}},
                                 {"tyres4": {**good, "n": 3.0}}, {"tyres4": {**good, "sure": "certain"}},
                                 {"tyres4": {k: v for k, v in good.items() if k != "sure"}}, {"tyres2": "five", "tyres4": good})):
            data = json.loads(text)
            data["games"]["lmu"]["classes"]["hypercar"]["figures"]["base_beside"] = bad
            self.put(json.dumps(data).encode("utf-8"))
            b = self.book()
            self.assertIsNone(b.note, n)
            v = b.view("lmu", "Track A")
            self.assertEqual(v.figures("Hyper"), want.figures("Hyper"), n)
            self.assertEqual(v.stand("Hyper", 1.0, 4, base_s=8.0), want.stand("Hyper", 1.0, 4, base_s=8.0), n)
            self.assertTrue(v.summary()["classes"]["Hypercar"]["base"]["used"], n)
            self.assertIsNotNone(pb.prompt_block(v, "Hyper", None, []), n)
        # A number no tyre change could take is a number still (the file was edited): never fatal.
        for n, v_ in enumerate((5000.0, -500.0, 0.0, 10 ** 400)):
            data = json.loads(text)
            data["games"]["lmu"]["classes"]["hypercar"]["figures"]["base_beside"]["tyres4"]["v"] = v_
            self.put(json.dumps(data).encode("utf-8"))
            v = self.book().view("lmu", "Track A")
            self.assertEqual(len(v.stand("Hyper", 1.0, 4, base_s=8.0)), 3, n)
            self.assertEqual(len(v.total("Hyper", 1.0, 4)), 3, n)
            self.assertIsNotNone(v.summary(), n)

    def test_figures_kept_before_a_stand_added_up_are_worked_out_again(self):
        """PB3-1. A file the app wrote before this (its sums numbered 3) holds whole, well-shaped
        figures with the tyre time kept beside the track's fixed part but none beside the base:
        used as they stand, a stand with tyres would stay 8 s out until the next race was learnt.
        They are worked out again at the start."""
        b = self._learnt_live()
        want = b.view("lmu", "Track A").stand("Hyper", 1.0, 4, base_s=8.0)
        self.assertTrue(b.save())
        data = json.loads(self.path.read_text(encoding="utf-8"))
        figs = data["games"]["lmu"]["classes"]["hypercar"]["figures"]
        figs["sums"] = 3
        del figs["base_beside"]
        self.put(json.dumps(data).encode("utf-8"))
        again = self.book().view("lmu", "Track A")
        self.assertEqual(again.figures("Hyper")["sums"], pb.FIGURES_VERSION)
        self.assertGreater(pb.FIGURES_VERSION, 3)
        self.assertEqual(set(again.figures("Hyper")["base_beside"]), {"tyres4"})
        self.assertEqual(again.stand("Hyper", 1.0, 4, base_s=8.0), want)
        self.assertAlmostEqual(want[0], 8.0 + 40.0 + 10.0, delta=1.0)

    def test_which_side_had_the_few_stops_is_kept_in_the_file(self):
        """PB4-2. Which side had the few stops, and what that brings to a stop with no tyres, are
        part of the figures: a book read back from its file gives the same ranges as the one that
        learnt it, with nothing worked out again. A file the app wrote before this (its sums
        numbered 4: the half gap on the tyre time whichever side was short) is worked out again,
        and a damaged value never raises: the figures are worked out again and come out the same."""
        b = self._learnt_live()                                               # thirty with tyres, three without
        want = b.view("lmu", "Track A")
        figs = want.figures("Hyper")
        with_ = figs["tracks"]["tracka"]["beside"]["tyres4"]
        self.assertEqual(with_["few"], "without")
        self.assertAlmostEqual(with_["se_without"], 4.0, delta=0.3)           # half of 18 less 10
        self.assertLess(with_["se"], 0.5)
        self.assertEqual(figs["base_beside"]["tyres4"], with_)

        def answers(v):
            return [fn("Hyper", 1.0, t) for fn in (v.total, v.stand, v.service) for t in (0, 2, 4)]
        self.assertLess(want.total("Hyper", 1.0, 4)[1], 1.5)
        self.assertGreater(want.total("Hyper", 1.0, 0)[1], 3.5)
        self.assertLess(want.stand("Hyper", 1.0, 4)[1], 1.5)
        self.assertGreater(want.stand("Hyper", 1.0, 0)[1], 3.5)
        self.assertTrue(b.save())
        text = self.path.read_text(encoding="utf-8")
        kept_ = json.loads(text)["games"]["lmu"]["classes"]["hypercar"]["figures"]
        self.assertEqual(kept_["sums"], pb.FIGURES_VERSION)
        self.assertEqual(kept_["tracks"]["tracka"]["beside"]["tyres4"], with_)
        self.assertEqual(kept_["base_beside"]["tyres4"], with_)
        with mock.patch.object(pb, "class_figures", side_effect=AssertionError("worked out again")):
            again = self.book().view("lmu", "Track A")
        self.assertEqual(again.figures("Hyper"), figs)
        self.assertEqual(answers(again), answers(want))
        # The figures as the sums numbered 4 kept them: whole and well shaped, the half gap on the
        # tyre time and no side. Used as they stand the stop with tyres would say 4.1 s.
        data = json.loads(text)
        old = data["games"]["lmu"]["classes"]["hypercar"]["figures"]
        old["sums"] = 4
        for at in (old["tracks"]["tracka"]["beside"]["tyres4"], old["base_beside"]["tyres4"]):
            at["se"] = at.pop("se_without")
            del at["few"]
        self.put(json.dumps(data).encode("utf-8"))
        again = self.book().view("lmu", "Track A")
        self.assertGreater(pb.FIGURES_VERSION, 4)
        self.assertEqual(again.figures("Hyper"), figs)
        self.assertEqual(answers(again), answers(want))
        for n, bad in enumerate(({"few": "both"}, {"few": 7}, {"few": None}, {"few": ["without"]}, {"few": {"side": "without"}},
                                 {"se_without": "wide"}, {"se_without": None}, {"se_without": [4.0]}, {"se_without": True},
                                 {"se_without": {"v": 4.0}})):
            for where in ("track", "base"):
                data = json.loads(text)
                got = data["games"]["lmu"]["classes"]["hypercar"]["figures"]
                (got["tracks"]["tracka"]["beside"] if where == "track" else got["base_beside"])["tyres4"].update(bad)
                self.put(json.dumps(data).encode("utf-8"))
                b = self.book()
                self.assertIsNone(b.note, (n, where))
                v = b.view("lmu", "Track A")
                self.assertEqual(v.figures("Hyper"), figs, (n, where))
                self.assertEqual(answers(v), answers(want), (n, where))
        # A number no stop could give is a number still (the file was edited): never fatal.
        for n, v_ in enumerate((5000.0, -500.0, 0.0, 10 ** 400)):
            data = json.loads(text)
            got = data["games"]["lmu"]["classes"]["hypercar"]["figures"]
            got["tracks"]["tracka"]["beside"]["tyres4"]["se_without"] = got["base_beside"]["tyres4"]["se_without"] = v_
            self.put(json.dumps(data).encode("utf-8"))
            v = self.book().view("lmu", "Track A")
            self.assertTrue(all(len(x) == 3 for x in answers(v)), n)
            self.assertIsNotNone(v.summary(), n)
            self.assertIsNotNone(pb.prompt_block(v, "Hyper", None, []), n)

    def test_each_tracks_own_side_is_kept_in_the_file(self):
        """PB5-2. Each track's fixed part keeps its own word for the side with the few stops, and
        the base the live stands' own: a book read back from its file gives every track the
        ranges of the book that learnt it, with nothing worked out again. A file the app wrote
        before this (its sums numbered 5: one word for the class in all, the same at every track
        and beside the base) is worked out again, and a damaged word never raises."""
        # The stops of ClassFigures._short_sides_differ: a crew at 22 s, track A three slow stops
        # with tyres and thirty without (each timed live), track B forty with and two without.
        a = clean(30, FIXED_A, tyres=(0,)) + [(round(FIXED_A + RATE * f + 22.0 + s, 1), f, 4, True)
                                              for f, s in ((0.5, 16.0), (0.7, 17.0), (0.9, 18.0))]
        b_ = clean(40, FIXED_B, t4=22.0, tyres=(4,)) + [(round(FIXED_B + RATE * f, 1), f, 0, False) for f in (0.5, 0.8)]
        stands = {"hyper": [[round(y - 20.0, 1), fill, round(fill * 0.8, 3), t, 0, "o", 0] for y, fill, t, _ in a]}
        b = self.book()
        parsed, ex, sm = race("Track A", "Hyper", a, "o")
        self.assertEqual(b.learn("2026_12_01_12_30_00-11R1.xml", 1000, parsed, ex, sm=sm, stands=stands, live=True), 33)
        self.assertEqual(learn(b, "2026_12_02_12_30_00-11R1.xml", 1100, race("Track B", "Hyper", b_, "o")), 42)

        def answers(book):
            return [fn("Hyper", 1.0, t) for v in (book.view("lmu", "Track A"), book.view("lmu", "Track B"))
                    for fn in (v.total, v.stand, v.service) for t in (0, 2, 4)]
        want = answers(b)
        figs = b.view("lmu", "Track A").figures("Hyper")
        at_a, at_b, base = (figs["tracks"]["tracka"]["beside"]["tyres4"], figs["tracks"]["trackb"]["beside"]["tyres4"],
                            figs["base_beside"]["tyres4"])
        self.assertEqual((at_a["few"], at_a["se"], at_b["few"], at_b["se_without"]), ("with", 10.5, "without", 10.5))
        self.assertEqual(base, at_a)                                          # the live stands were track A's
        self.assertLess(at_b["se"], 0.5)
        self.assertGreater(b.view("lmu", "Track A").total("Hyper", 1.0, 4)[1], 10.0)
        self.assertLess(b.view("lmu", "Track A").total("Hyper", 1.0, 0)[1], 1.5)
        self.assertLess(b.view("lmu", "Track B").total("Hyper", 1.0, 4)[1], 1.5)
        self.assertGreater(b.view("lmu", "Track B").total("Hyper", 1.0, 0)[1], 10.0)
        self.assertTrue(b.save())
        text = self.path.read_text(encoding="utf-8")
        kept_ = json.loads(text)["games"]["lmu"]["classes"]["hypercar"]["figures"]
        self.assertEqual(kept_["sums"], pb.FIGURES_VERSION)
        self.assertEqual((kept_["tracks"]["tracka"]["beside"]["tyres4"], kept_["tracks"]["trackb"]["beside"]["tyres4"],
                          kept_["base_beside"]["tyres4"]), (at_a, at_b, base))
        with mock.patch.object(pb, "class_figures", side_effect=AssertionError("worked out again")):
            again = self.book()
            self.assertEqual(again.view("lmu", "Track A").figures("Hyper"), figs)
            self.assertEqual(answers(again), want)
        # The figures as the sums numbered 5 kept them: whole and well shaped, the class's one
        # word ("without": 43 stops with tyres against 30) at both tracks and beside the base.
        # Used as they stand, track A's stop with tyres would say 1.0 s until the next race.
        data = json.loads(text)
        old = data["games"]["lmu"]["classes"]["hypercar"]["figures"]
        old["sums"] = 5
        old["tracks"]["tracka"]["beside"]["tyres4"] = dict(at_b)
        old["base_beside"]["tyres4"] = dict(at_b)
        self.put(json.dumps(data).encode("utf-8"))
        again = self.book()
        self.assertIsNone(again.note)
        self.assertGreater(pb.FIGURES_VERSION, 5)
        self.assertEqual(again.view("lmu", "Track A").figures("Hyper"), figs)
        self.assertEqual(answers(again), want)
        # A word of the wrong shape at either track or beside the base: worked out again, never fatal.
        for n, bad in enumerate(("both", 7, None, ["with"], {"tracka": "with"}, True)):
            for where in ("tracka", "trackb", "base"):
                data = json.loads(text)
                got = data["games"]["lmu"]["classes"]["hypercar"]["figures"]
                (got["base_beside"] if where == "base" else got["tracks"][where]["beside"])["tyres4"]["few"] = bad
                self.put(json.dumps(data).encode("utf-8"))
                again = self.book()
                self.assertIsNone(again.note, (n, where))
                self.assertEqual(again.view("lmu", "Track B").figures("Hyper"), figs, (n, where))
                self.assertEqual(answers(again), want, (n, where))

    def test_starting_figures_in_the_file_are_numbers_in_their_range_or_dropped(self):
        self.learnt().save()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        cls = data["games"]["lmu"]["classes"]["hypercar"]
        cls["figures"] = None
        cls["start"] = {"from": "game", "base": "eight", "fill": 41.0, "tyres4": 1e9, "swap": True, "tyres2": [5], "odd": 3}
        data["games"]["lmu"]["classes"]["lmgt3"] = {"name": "LMGT3", "start": ["game"]}
        self.put(json.dumps(data).encode("utf-8"))
        b = self.book()
        self.assertEqual(b.data["games"]["lmu"]["classes"]["hypercar"]["start"], {"from": "game", "fill": 41.0})
        self.assertIsNone(b.data["games"]["lmu"]["classes"]["lmgt3"]["start"])
        start = b.view("lmu", "Track A").figures("Hyper")["start"]
        self.assertEqual((start["from"], start["fill"], start["base"]), ("game", 41.0, pb.START["base"]))

    def test_a_class_the_sums_cannot_take_has_no_figures_and_stops_nothing(self):
        """The backstop behind the row checks: whatever the sums raise for one class, the book still
        loads, learns and refits; that class has no figures, so today's stay."""
        self.learnt().save()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["games"]["lmu"]["classes"]["hypercar"]["figures"] = None
        self.put(json.dumps(data).encode("utf-8"))
        with mock.patch.object(pb, "class_figures", side_effect=ZeroDivisionError("made-up fault")), \
                mock.patch.object(pb.traceback, "print_exc") as said:
            b = self.book()
            self.assertEqual(learn(b, "2026_12_03_12_30_00-11R1.xml", 5, race("Track A", "Hyper", made_up(3, 30, FIXED_A))), 30)
            b.refit()
        self.assertTrue(said.called)                                          # in the console log, not lost
        self.assertIsNone(b.note)
        v = b.view("lmu", "Track A")
        self.assertIsNone(v.part("Hyper", "fill"))
        self.assertIsNone(v.stand("Hyper", 1.0, 4))
        self.assertEqual(b.totals()["stops"], 130)

    def test_a_newer_versions_file_that_cannot_be_read_here_is_left_exactly_as_it_is(self):
        """FILES-3. A newer version's book whose shape this version does not know was renamed to
        stand-book.bad.json (over any file put aside before): after going back one version and
        forward again, everything the newer version had learnt was gone from its place. A newer
        version's file is never renamed, moved or written, whether it can be read here or not."""
        earlier = b"put aside some time ago"
        cut = b'{"version": 2, "files": {}, "games": {"lmu": {"cla'
        deep = ('{"version": 2, "games": ' + "[" * 100_000 + "]" * 100_000 + "}").encode("utf-8")
        for n, raw in enumerate((cut, deep, b'\xef\xbb\xbf{ "version" : 7, "games": \xfc}')):
            self.put(raw)
            self.path.with_name(pb.BAD_NAME).write_bytes(earlier)
            b = self.book()
            self.assertTrue(b.read_only, n)
            self.assertIn("newer version", b.note)
            self.assertIn("left alone", b.note)
            self.assertEqual(learn(b, "2026_12_03_12_30_00-11R1.xml", 5, race("Track A", "Hyper", made_up(3, 30, FIXED_A))), 0)
            self.assertFalse(b.seed("lmu", "Hyper", {"from": "game", "base_s": 4.0, "tyres4_s": 18.0, "energy_tank_s": 40.0}))
            b.done_backfill(1, 1)
            b.save_if_dirty()
            self.assertFalse(b.save(force=True))
            self.assertEqual(self.path.read_bytes(), raw, n)
            self.assertEqual(self.path.with_name(pb.BAD_NAME).read_bytes(), earlier, n)
            self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), sorted([pb.BOOK_NAME, pb.BAD_NAME]))
            self.assertIsNone(pb.Backfill(b, lambda: None).start_first_run())
        # The finding's own file: a shape this version's check raised on. Read as far as it can be, untouched.
        raw = self.put(b'{"version": 2, "games": {"lmu": {"tracks": {"t": {"name": "T", "also": 5}}, "classes": {}}}}')
        b = self.book()
        self.assertTrue(b.read_only)
        self.assertIn("newer version", b.note)
        self.assertEqual(b.data["games"]["lmu"]["tracks"], {"t": {"name": "T", "also": []}})
        self.assertFalse(b.save())
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertEqual(self.path.with_name(pb.BAD_NAME).read_bytes(), earlier)

    # -- a write that fails (FILES-4) ---------------------------------------------------------------
    @contextlib.contextmanager
    def no_move(self, times=1):
        """The move into place refused `times` times (antivirus, a sync tool or the indexer holding
        the file), then allowed: the calls made are counted in the list given back."""
        real, calls = os.replace, []

        def replace(src, dst):
            calls.append(Path(dst).name)
            if len(calls) <= times:
                raise PermissionError(13, "made-up: the file is in use")
            return real(src, dst)
        with mock.patch.object(pb.os, "replace", replace):
            yield calls

    def test_a_save_that_fails_leaves_the_book_dirty_and_is_tried_again(self):
        """FILES-4. The book was marked clean before the write was tried, so when the move into place
        failed once nothing ever tried again: a whole Learn from past races, or a race's own stand
        times, was gone when the app closed."""
        b = self.learnt()
        with self.no_move() as calls:
            self.assertFalse(b.save())
            self.assertTrue(b.dirty)
            self.assertEqual(list(self.path.parent.iterdir()), [])            # no half-written file left behind
            b.save_if_dirty()                                                 # the app closing
            self.assertEqual(calls, [pb.BOOK_NAME] * 2)
        self.assertFalse(b.dirty)
        self.assertEqual(self.book().totals()["stops"], 100)

    def test_a_failed_save_is_not_tried_on_every_pass_of_the_update_loop(self):
        """The update loop saves a dirty book on every pass with no session live: after a failure the
        disk is left alone for SAVE_RETRY_S, then tried again; the app closing never waits."""
        now = [float(WALL)]
        b = pb.Book(self.path, wall=lambda: now[0])
        learn(b, "2026_12_01_12_30_00-11R1.xml", 1000, race("Track A", "Hyper", made_up(1, 60, FIXED_A)))
        with self.no_move(times=2) as calls:
            self.assertFalse(b.save())
            for _ in range(20):
                self.assertFalse(b.save())
            self.assertEqual(len(calls), 1)
            self.assertTrue(b.dirty)
            now[0] += pb.SAVE_RETRY_S - 1.0
            self.assertFalse(b.save())
            self.assertEqual(len(calls), 1)
            now[0] += 1.0
            self.assertFalse(b.save())                                        # tried, and refused again
            self.assertEqual(len(calls), 2)
            now[0] += pb.SAVE_RETRY_S
            self.assertTrue(b.save())
            self.assertEqual(len(calls), 3)
        self.assertFalse(b.dirty)
        self.assertEqual(self.book().totals()["stops"], 60)

    def test_what_is_learnt_while_the_file_is_being_written_is_still_owed_a_save(self):
        b = self.learnt()
        real = os.replace

        def replace(src, dst):
            learn(b, "2026_12_03_12_30_00-11R1.xml", 5, race("Track A", "Hyper", made_up(3, 30, FIXED_A)), refit=False)
            return real(src, dst)
        with mock.patch.object(pb.os, "replace", replace):
            self.assertTrue(b.save())
        self.assertTrue(b.dirty)                                              # the file holds 100 stops, the book 130
        self.assertEqual(self.book().totals()["stops"], 100)
        self.assertTrue(b.save())
        self.assertFalse(b.dirty)
        self.assertEqual(self.book().totals()["stops"], 130)

    # -- one class name (FILES-5) -------------------------------------------------------------------
    def test_a_class_is_filed_under_the_name_the_live_game_shows(self):
        """FILES-5. The results file calls the classes "Hyper" and "GT3", the live game "Hypercar" and
        "LMGT3": filed under the file's names, "LMGT3" never found what "GT3" had learnt."""
        self.assertEqual([pb.live_class(x) for x in ("Hyper", "hypercar", " GT3 ", "LMGT3", "LMP2_ELMS", "LMP2", "Made-up", "", None)],
                         ["Hypercar", "Hypercar", "LMGT3", "LMGT3", "LMP2", "LMP2", "Made-up", "", ""])
        self.assertEqual([pb.class_key(x) for x in ("Hyper", "Hypercar", "GT3", "LMGT3", "LMP2_ELMS", None)],
                         ["hypercar", "hypercar", "lmgt3", "lmgt3", "lmp2", ""])
        self.assertEqual((pb.live_class("GT3", "iracing"), pb.class_key("GT3", "iracing")), ("GT3", "gt3"))   # LMU's names only
        b = self.book()
        learn(b, "2026_12_01_12_30_00-11R1.xml", 1, race("Track A", "GT3", made_up(1, 60, FIXED_A), "o"))
        learn(b, "2026_12_02_12_30_00-11R1.xml", 2, race("Track A", "LMGT3", made_up(2, 60, FIXED_A), "o"))
        self.assertEqual(list(b.data["games"]["lmu"]["classes"]), ["lmgt3"])
        self.assertEqual(b.totals()["classes"], {"LMGT3": 120})
        v = b.view("lmu", "Track A")
        self.assertEqual(v.figures("LMGT3")["samples"]["online"], 120)
        self.assertAlmostEqual(v.part("LMGT3", "fill")["v"], RATE, delta=0.4)
        self.assertEqual(v.part("GT3", "fill"), v.part("LMGT3", "fill"))
        self.assertEqual(list(v.summary()["classes"]), ["LMGT3"])

    def test_the_games_own_figures_go_to_the_class_the_book_already_has(self):
        """FILES-5. Sixty online stops under the file's "hyper"; the first session's seed("Hypercar")
        made a second, empty class that every later question was answered from: the player's own
        class lost every learnt figure for good."""
        model = {"from": "game", "base_s": 4.0, "tyres4_s": 17.0, "energy_tank_s": 41.0}
        b = self.book()
        learn(b, "2026_12_01_12_30_00-11R1.xml", 1, race("Track A", "Hyper", made_up(1, 60, FIXED_A), "o"))
        classes = b.data["games"]["lmu"]["classes"]
        for key_, name in (("hypercar", "Hyper"), ("hyper", "Hypercar"), ("Hyper Car", "Hypercar")):
            # (a book in memory under each key an older book or an edit could have left it with)
            only = classes.pop(next(iter(classes)))
            only["start"] = None
            classes[key_] = only
            self.assertTrue(b.seed("lmu", name, model))
            b.refit()
            self.settle(b)
            self.assertEqual(list(classes), [key_])                           # no second class
            self.assertEqual(classes[key_]["start"], {"from": "game", "base": 4.0, "tyres4": 17.0, "fill": 41.0})
            v = b.view("lmu", "Track A")
            self.assertAlmostEqual(v.part("Hypercar", "fill")["v"], RATE, delta=0.4)
            self.assertEqual(v.figures("Hypercar")["start"]["from"], "game")
            self.assertEqual(v.figures("Hypercar")["samples"]["online"], 60)
        self.assertTrue(b.seed("lmu", "LMP2", model))                         # a class the book has none for: a new one
        self.assertEqual(sorted(classes), ["Hyper Car", "lmp2"])

    def test_a_book_with_the_results_files_class_names_is_joined_into_the_live_names_at_load(self):
        """FILES-5. A book on disk from before the one-name rule: "hyper" and "gt3" beside a
        "hypercar" the first session made. Joined once at load: every row kept, in the order learnt,
        the figures worked out again from all of them, and written under the live names at the next
        save."""
        b = self.book()
        learn(b, "2026_12_01_12_30_00-11R1.xml", 1000, race("Track A", "Hyper", made_up(1, 30, FIXED_A, slow=0.0), "o",
                                                           cars=[a_car("Hyper", [10, 22], "o")], drive_throughs=(20.0, 20.2, 20.4)))
        learn(b, "2026_12_02_12_30_00-11R1.xml", 1100, race("Track A", "GT3", made_up(2, 20, FIXED_A, slow=0.0)))
        b.save()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        classes = data["games"]["lmu"]["classes"]
        later = kept(made_up(3, 30, FIXED_A, slow=0.0), "o", fid=3)
        for order in (("hypercar", "hyper", "gt3"), ("gt3", "hyper", "hypercar")):
            old = {"hyper": dict(classes["hypercar"], name="Hyper"), "gt3": dict(classes["lmgt3"], name="GT3"),
                   "hypercar": {"name": "Hypercar", "service": {"tracka": later}, "repair": {}, "lanes": {"tracka": [[20.1, "o", 3]]},
                                "stints": {"tracka": {"first": [[11, 60, "o", 3]]}}, "start": {"from": "game", "fill": 41.0},
                                "figures": None}}
            data["games"]["lmu"]["classes"] = {k: old[k] for k in order}
            data["files"]["2026_12_03_12_30_00-11R1.xml"] = {"id": 3, "size": 1200, "stops": 30, "live": True}
            self.put(json.dumps(data).encode("utf-8"))
            b = self.book()
            self.assertIsNone(b.note)
            got = b.data["games"]["lmu"]["classes"]
            self.assertEqual({k: c["name"] for k, c in got.items()}, {"hypercar": "Hypercar", "lmgt3": "LMGT3"})
            rows_ = got["hypercar"]["service"]["tracka"]
            self.assertEqual([r[-1] for r in rows_], [1] * 30 + [3] * 30)     # nothing lost, in the order learnt
            self.assertEqual(rows_[30:], later)
            self.assertEqual([r[0] for r in got["hypercar"]["lanes"]["tracka"]], [20.0, 20.2, 20.4, 20.1])
            self.assertEqual(got["hypercar"]["stints"]["tracka"]["first"], [[10, 60, "o", 1], [11, 60, "o", 3]])
            self.assertEqual(got["hypercar"]["start"], {"from": "game", "fill": 41.0})
            self.assertEqual(len(got["lmgt3"]["service"]["tracka"]), 20)
            self.assertEqual(b.totals()["classes"], {"Hypercar": 60, "LMGT3": 20})
            v = b.view("lmu", "Track A")
            self.assertEqual(v.figures("Hypercar")["samples"], {"ai": 0, "online": 60, "own": 0})    # refitted from them all
            self.assertEqual(v.figures("Hypercar")["start"]["from"], "game")
            self.assertAlmostEqual(v.part("Hypercar", "fill")["v"], RATE, delta=0.4)
            self.assertAlmostEqual(v.part("LMGT3", "fill")["v"], RATE, delta=0.4)
            self.assertTrue(b.knows("2026_12_01_12_30_00-11R1.xml", 1000))    # no past race is read again for it
            # Once: written under the live names at the next save, and a clean book from then on.
            self.assertTrue(b.dirty)
            self.assertTrue(b.save())
            self.assertEqual(sorted(json.loads(self.path.read_text(encoding="utf-8"))["games"]["lmu"]["classes"]),
                             ["hypercar", "lmgt3"])
            again = self.book()
            self.assertFalse(again.dirty)
            self.assertEqual(again.data["games"], b.data["games"])

    # -- the lock is never held over the sums or the disk (FILES-7) -----------------------------------
    @contextlib.contextmanager
    def slow_sums(self):
        """The sums stood in for by ones that wait (on an Event, never a sleep) whenever they are not
        done in this test's own thread: (set when sums begin, set it to let them go on, the names of
        the threads that did sums)."""
        real, me = pb.class_figures, threading.current_thread()
        began, go, who = threading.Event(), threading.Event(), []

        def waits(cls):
            who.append(threading.current_thread().name)
            began.set()
            if threading.current_thread() is not me:
                go.wait(10)
            return real(cls)
        with mock.patch.object(pb, "class_figures", waits):
            try:
                yield began, go, who
            finally:
                go.set()

    def settle(self, b) -> None:
        """Wait for the book's own thread (the figures owed) to end."""
        for _ in range(20):
            t = b._fitter
            if t is None:
                return
            t.join(10)

    def reads(self, b) -> bool:
        """Everything the update loop reads from the book on a pass, in a thread of its own: True
        when it did not come back within 0.2 s (it waited on something)."""
        bf = pb.Backfill(b, lambda: None)
        got = []

        def read():
            got.append((b.totals()["stops"], b.view("lmu", "Track A").rev, bf.status()["book"]["stops"],
                        b.knows("2026_12_01_12_30_00-11R1.xml"), b.rev, b.dirty))
        t = threading.Thread(target=read, daemon=True)
        t.start()
        t.join(0.2)
        waited = t.is_alive()
        self.addCleanup(t.join, 10)
        return waited

    def test_a_slow_fit_never_keeps_a_reader_waiting(self):
        """FILES-7. The sums ran under the one lock the update loop takes on every pass (totals, view,
        Backfill.status): with a large book the screens stood still for as long as a refit took. The
        stops are copied under the lock and the sums done outside it."""
        b = self.learnt()
        learn(b, "2026_12_03_12_30_00-11R1.xml", 5, race("Track A", "Hyper", made_up(3, 30, FIXED_A)), refit=False)
        with self.slow_sums() as (began, go, _who):
            fit = threading.Thread(target=b.refit, daemon=True)
            fit.start()
            self.assertTrue(began.wait(10))                                   # the sums are under way, and waiting
            waited = self.reads(b)
            before = b.view("lmu", "Track A")
            go.set()
            fit.join(10)
            self.settle(b)
        self.assertFalse(waited, "a reader waited on the sums")
        self.assertEqual(before.figures("Hyper")["samples"]["ai"], 100)       # the last figures, until the new ones are in
        self.assertEqual(b.view("lmu", "Track A").figures("Hyper")["samples"]["ai"], 130)
        self.assertGreater(b.rev, before.rev)

    def test_a_slow_disk_never_keeps_a_reader_waiting(self):
        """FILES-7. The file was written under the same lock: a reader waited on the disk. Both of
        the disk's steps are held up here, one after the other: the text written to the temporary
        file (PB-5: a write made under the lock passed while only the move was stalled) and the move
        into place."""
        b = self.learnt()
        waits = {"write": (threading.Event(), threading.Event()), "move": (threading.Event(), threading.Event())}

        def stalled(step, real):
            def call(*a, **kw):
                began, go = waits[step]
                began.set()
                go.wait(10)
                return real(*a, **kw)
            return call
        waited = {}
        with mock.patch.object(pb.Path, "write_text", stalled("write", Path.write_text)), \
                mock.patch.object(pb.os, "replace", stalled("move", os.replace)):
            done = []
            save = threading.Thread(target=lambda: done.append(b.save()), daemon=True)
            save.start()
            for step in ("write", "move"):
                began, go = waits[step]
                self.assertTrue(began.wait(10), step)                         # that step is under way, and waiting
                waited[step] = self.reads(b)
                go.set()
            save.join(10)
        self.assertEqual(waited, {"write": False, "move": False}, "a reader waited on the disk")
        self.assertEqual(done, [True])
        self.assertEqual(self.book().totals()["stops"], 100)

    def test_the_games_figures_are_stored_at_once_and_the_sums_done_on_another_thread(self):
        """FILES-7. Book.seed is called from inside the Engineer's update: it ran a whole fit there
        (0.2 to 0.9 s with a large book). It stores the figures and returns; the sums follow on a
        thread of the book's own, the last figures stay until then, and `rev` tells the Engineer."""
        b = self.learnt()
        rev = b.rev
        model = {"from": "game", "base_s": 4.0, "tyres4_s": 17.0, "energy_tank_s": 41.0}
        with self.slow_sums() as (began, go, who):
            self.assertTrue(b.seed("lmu", "Hyper", model))                    # back at once
            self.assertTrue(began.wait(10))
            self.assertEqual(b.rev, rev)
            self.assertEqual(b.view("lmu", "Track A").figures("Hyper")["start"]["from"], "assumed")
            self.assertTrue(b.dirty)
            go.set()
            self.settle(b)
        self.assertEqual(set(who), {"stand-book-fit"})                        # never this thread (the update loop's)
        self.assertEqual(b.rev, rev + 1)
        start = b.view("lmu", "Track A").figures("Hyper")["start"]
        self.assertEqual((start["from"], start["fill"]), ("game", 41.0))
        self.assertIsNone(b._fitter)

    def test_stops_learnt_while_the_sums_are_done_are_never_lost_from_the_figures(self):
        """The sums work on a copy: figures from the copy are not stored over a class that has learnt
        more since, and the refit goes round again for them."""
        b = self.learnt()
        learn(b, "2026_12_03_12_30_00-11R1.xml", 5, race("Track A", "Hyper", made_up(3, 30, FIXED_A)), refit=False)
        with self.slow_sums() as (began, go, _who):
            fit = threading.Thread(target=b.refit, daemon=True)
            fit.start()
            self.assertTrue(began.wait(10))
            learn(b, "2026_12_04_12_30_00-11R1.xml", 6, race("Track A", "Hyper", made_up(4, 20, FIXED_A)), refit=False)
            go.set()
            fit.join(10)
        self.assertFalse(fit.is_alive())
        self.assertEqual(b._owed, set())
        self.assertEqual(b.view("lmu", "Track A").figures("Hyper")["samples"]["ai"], 150)

    def test_figures_that_are_owed_a_refit_are_not_written_as_the_figures_of_the_new_stops(self):
        """A save between a change and its refit (the update loop saves a dirty book): the old
        figures are not written beside the new stops, so the next start works them out."""
        b = self.learnt()
        with self.slow_sums() as (began, go, _who):
            self.assertTrue(b.seed("lmu", "Hyper", {"from": "game", "base_s": 4.0, "tyres4_s": 17.0, "energy_tank_s": 41.0}))
            self.assertTrue(began.wait(10))
            self.assertTrue(b.save())                                         # while the sums are still being done
            saved = json.loads(self.path.read_text(encoding="utf-8"))["games"]["lmu"]["classes"]["hypercar"]
            again = self.book()
            go.set()
            self.settle(b)
        self.assertIsNone(saved["figures"])
        self.assertEqual(saved["start"]["from"], "game")
        self.assertEqual(again.view("lmu", "Track A").figures("Hyper")["start"]["from"], "game")
        self.assertIsNotNone(b.data["games"]["lmu"]["classes"]["hypercar"]["figures"])     # only the file went without


# -- the frozen copy -------------------------------------------------------------------------------

class TyreTimesForThePlans(Folder):
    """pitbook.tyre_times: the two-tyre and four-tyre times learnt for a class, for the Race Day
    Brief's plans before the race (the start window), read only."""

    def files(self) -> dict:
        return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.path.parent.iterdir()}

    def test_the_learnt_times_for_the_class_read_only(self):
        b = self.learnt()
        self.assertTrue(b.save())
        before = self.files()
        figs = b.view("lmu", "Track A").figures("Hyper")
        got = pb.tyre_times(self.path.parent, "lmu", "Hyper")
        self.assertEqual(got, {"tyres2_s": figs["tyres2"]["v"], "tyres4_s": figs["tyres4"]["v"], "n": figs["tyres2"]["n"]})
        self.assertLess(got["tyres2_s"], got["tyres4_s"])
        self.assertEqual(pb.tyre_times(self.path.parent, "lmu", "Hypercar"), got)      # the live name too
        self.assertEqual(self.files(), before)                                      # nothing written or moved
        for game, cls in (("lmu", "LMGT3"), ("iracing", "Hyper"), ("lmu", None)):
            self.assertIsNone(pb.tyre_times(self.path.parent, game, cls), (game, cls))

    def test_none_without_a_sure_two_tyre_time(self):
        b = self.book()
        learn(b, "2026_12_01_12_30_00-11R1.xml", 1000,
              race("Track A", "Hyper", made_up(1, 60, FIXED_A, tyres=(0, 4))))        # never two tyres
        self.assertTrue(b.save())
        self.assertIsNone(pb.tyre_times(self.path.parent, "lmu", "Hyper"))

    def test_no_book_or_a_damaged_one_is_none_and_never_put_aside(self):
        self.assertIsNone(pb.tyre_times(self.tmp / "nowhere", "lmu", "Hyper"))
        self.assertIsNone(pb.tyre_times(None, "lmu", "Hyper"))
        self.path.parent.mkdir(parents=True)
        for text in (b"{not json", b'{"version": 1, "games": []}', b'{"version": 99}', b"\xff\xfe"):
            self.path.write_bytes(text)
            before = self.files()
            self.assertIsNone(pb.tyre_times(self.path.parent, "lmu", "Hyper"), text)
            self.assertEqual(self.files(), before)                                  # never renamed or written
            self.assertFalse((self.path.parent / pb.BAD_NAME).exists())


class TheView(Folder):
    def test_a_view_does_not_change_when_the_book_learns(self):
        """Taken once a session, so nothing moves under a stop or a locked plan: a race learnt
        afterwards (here a much slower crew) shows only in the next view."""
        b = self.learnt()
        v = b.view("lmu", "Track A")
        before = json.dumps(v.summary(), sort_keys=True)
        stand = v.stand("Hyper", 1.0, 4)
        learn(b, "2026_12_05_12_30_00-11R1.xml", 5, race("Track A", "Hyper", made_up(5, 200, FIXED_A + 9.0, rate=50.0, t4=25.0), "o"))
        self.assertEqual(json.dumps(v.summary(), sort_keys=True), before)
        self.assertEqual(v.stand("Hyper", 1.0, 4), stand)
        now = b.view("lmu", "Track A")
        self.assertGreater(now.rev, v.rev)
        self.assertAlmostEqual(now.part("Hyper", "fill")["v"], 50.0, delta=0.8)
        # Nor does the book change when a reader changes what a view gave it.
        now.figures("Hyper")["fill"]["v"] = 999.0
        self.assertAlmostEqual(b.view("lmu", "Track A").part("Hyper", "fill")["v"], 50.0, delta=0.8)

    def test_a_class_is_found_by_its_name_or_the_one_name_that_holds_it(self):
        v = pb.View("lmu", "tracka", "Track A", {"hypercar": {"name": "Hypercar", "figures": figures(), "stints": {}},
                                                 "lmp2": {"name": "LMP2", "figures": figures(fill=fig(33.0)), "stints": {}},
                                                 "lmp2elms": {"name": "LMP2 ELMS", "figures": figures(fill=fig(34.0)), "stints": {}}})
        self.assertEqual(v.part("Hyper", "fill")["v"], 30.0)
        self.assertEqual(v.part("HYPERCAR", "fill")["v"], 30.0)
        self.assertEqual(v.part("LMP2", "fill")["v"], 33.0)                   # its own name first
        self.assertIsNone(v.figures("LMP"))                                   # two classes hold it: not known which
        self.assertIsNone(v.figures("GT3"))
        self.assertIsNone(v.figures(None))
        self.assertIsNone(v.figures(""))
        self.assertIsNone(v.part("GT3", "fill"))
        self.assertIsNone(v.stand("GT3", 1.0))
        self.assertIsNone(v.stint("GT3"))
        self.assertIsNone(v.lane("GT3"))

    # -- model() ---------------------------------------------------------------------------------
    def test_the_learnt_figures_go_into_an_assumed_pit_model(self):
        got = a_view().model("Hyper", PitModel())
        self.assertEqual((got.fuel_tank_s, got.energy_tank_s, got.tyres4_s, got.tyres2_s, got.swap_s, got.base_s),
                         (37.5, None, 12.0, 5.0, 25.0, 6.0))
        self.assertEqual(got.source, "learnt")
        self.assertEqual(dict((p[0], p[1:]) for p in got.parts),
                         {"tyres2": ("learnt", 30, "online"), "fuel": ("learnt", 30, "online"), "tyres4": ("learnt", 30, "online"),
                          "base": ("learnt", 8, "online"), "swap": ("learnt", 8, "online")})
        self.assertEqual(got.shown()["parts"]["tyres4"], {"from": "learnt", "n": 30, "src": "online"})
        self.assertAlmostEqual(got.stand(1.0, 4), 6.0 + 37.5 + 12.0)

    def test_the_games_own_figures_stay_and_only_two_tyres_are_added(self):
        """For the player's class the game itself gives the timing: nothing learnt replaces it. The
        game gives no two-tyre time, so that one figure is added."""
        today = PitModel(base_s=4.0, fuel_tank_s=45.0, energy_tank_s=40.0, tyres4_s=18.0, swap_s=22.0, source="game")
        got = a_view().model("Hyper", today)
        self.assertEqual(got, PitModel(base_s=4.0, fuel_tank_s=45.0, energy_tank_s=40.0, tyres4_s=18.0, tyres2_s=5.0,
                                       swap_s=22.0, source="game", parts=(("tyres2", "learnt", 30, "online"),)))
        over = a_view().model("Hyper", today, keep_game=False)
        self.assertEqual((over.fuel_tank_s, over.tyres4_s, over.source), (37.5, 12.0, "learnt"))

    def test_a_practice_data_runs_figures_stay_as_the_games_do(self):
        """A practice data run's stand for this car here (the car book, source "book") is the measured
        car: nothing learnt replaces it either; only the two-tyre time is added."""
        today = PitModel(base_s=11.0, fuel_tank_s=45.0, energy_tank_s=40.0, tyres4_s=15.0, swap_s=22.0, source="book")
        got = a_view().model("Hyper", today)
        self.assertEqual(got, PitModel(base_s=11.0, fuel_tank_s=45.0, energy_tank_s=40.0, tyres4_s=15.0, tyres2_s=5.0,
                                       swap_s=22.0, source="book", parts=(("tyres2", "learnt", 30, "online"),)))

    def test_a_model_is_left_alone_when_nothing_sure_is_known(self):
        today = PitModel()
        self.assertIs(a_view().model("GT3", today), today)                     # a class the book has not seen
        racing = PitModel(concurrent=True)                                     # iRacing: fuel and tyres go on together
        self.assertIs(a_view().model("Hyper", racing), racing)
        low = figures(fill=fig(30.0, 4, sure="low"), fuel=fig(37.5, 4, sure="low"), tyres4=fig(12.0, 3, sure="low"),
                      tyres2=None, swap=None, base=None)
        self.assertIs(a_view(low).model("Hyper", today), today)                # "low" is never used

    def test_only_a_base_timed_in_the_box_goes_into_the_model(self):
        """A base worked out from drive-throughs also holds the slowing down and the pulling away:
        right for a whole stop, wrong for a stand timed in the box."""
        got = a_view(figures(base=fig(8.0, 12, "drive-throughs", "medium", how="drive-throughs"))).model("Hyper", PitModel(base_s=7.0))
        self.assertEqual(got.base_s, 7.0)
        self.assertNotIn("base", [p[0] for p in got.parts])
        self.assertEqual(got.tyres4_s, 12.0)

    def test_two_tyres_as_long_as_four_are_not_put_in(self):
        today = PitModel(tyres4_s=18.0, source="game")
        self.assertIs(a_view(figures(tyres2=fig(20.0))).model("Hyper", today), today)
        got = a_view(figures(tyres2=fig(12.0))).model("Hyper", PitModel())     # the learnt four are 12 s too
        self.assertIsNone(got.tyres2_s)
        self.assertNotIn("tyres2", [p[0] for p in got.parts])

    # -- stand(), total(), lane() ------------------------------------------------------------------
    def test_the_expected_stand_for_a_service(self):
        v = a_view()
        self.assertEqual(v.stand("Hyper", 0.5, 4), (6.0 + 15.0 + 12.0, 1.5, 30))
        self.assertEqual(v.stand("Hyper", None)[0], 36.0)                      # not known: a whole fill
        self.assertEqual(v.stand("Hyper", 2.0)[0], 36.0)                       # never more than a whole one
        self.assertEqual(v.stand("Hyper", -1.0)[0], 6.0)
        self.assertEqual(v.stand("Hyper", 0.5, 2)[0], 6.0 + 15.0 + 5.0)
        self.assertEqual(v.service("Hyper", 0.5, 4), (27.0, 1.5, 30))          # the same, over the base
        # A swap goes on alongside the fuel: it shows on a short fill only.
        self.assertEqual(v.stand("Hyper", 0.1, 0, True)[0], 25.0)
        self.assertEqual(v.stand("Hyper", 1.0, 0, True)[0], 36.0)
        self.assertEqual(v.stand("Hyper", 0.1, 4, True)[0], 37.0)

    def test_a_stand_falls_back_figure_by_figure(self):
        # No two-tyre time learnt: 0.45 of the four-tyre change.
        self.assertAlmostEqual(a_view(figures(tyres2=None)).stand("Hyper", 0.5, 2)[0], 6.0 + 15.0 + 0.45 * 12.0)
        # No base learnt: today's (given by the caller), else the starting figure.
        no_base = a_view(figures(base=None))
        self.assertEqual(no_base.stand("Hyper", 0.5, base_s=5.5)[0], 5.5 + 15.0)
        self.assertEqual(no_base.stand("Hyper", 0.5)[0], pb.START["base"] + 15.0)
        self.assertEqual(a_view().stand("Hyper", 0.5, base_s=5.5)[0], 6.0 + 15.0)       # learnt: the caller's is not used
        # No four-tyre time or swap learnt: the starting figures (18 s, 20 s).
        self.assertEqual(a_view(figures(tyres4=None, tyres2=None)).stand("Hyper", 0.5, 4)[0], 6.0 + 15.0 + 18.0)
        self.assertEqual(a_view(figures(swap=None)).stand("Hyper", 0.1, 0, True)[0], 20.0)
        # The spread is never taken as under a second.
        self.assertEqual(a_view(figures(sd=0.2)).stand("Hyper", 0.5)[1], 1.0)

    def test_a_stand_takes_a_learnt_base_only_from_live_stands(self):
        """SUMS-6. A base worked out from drive-throughs is the fixed part of a whole stop less the
        lane: it also holds the slowing down and the pulling away. A stand is timed in the box, so it
        takes today's base (the caller's), as the model does."""
        v = a_view(figures(base=fig(11.0, 6, "drive-throughs", "medium", how="drive-throughs")))
        self.assertEqual(v.stand("Hyper", 0.5, base_s=5.5)[0], 5.5 + 15.0)
        self.assertEqual(v.stand("Hyper", 0.5)[0], pb.START["base"] + 15.0)
        # The swap (25 s) is a whole stand: over the starting base it was built on, it is 17 s.
        self.assertEqual(v.service("Hyper", 0.1, 0, True)[0], 25.0 - pb.START["base"])
        self.assertEqual(v.stand("Hyper", 0.1, 0, True, base_s=pb.START["base"])[0], 25.0)
        self.assertEqual(v.summary()["classes"]["Hyper"]["full_fill_s"], pb.START["base"] + 30.0)

    def test_no_stand_unless_the_fills_time_is_learnt(self):
        """Without the fill's time the stand would be mostly an assumption: today's figures stay
        (rejoin.RIVAL_SERVICE_S) and None says so."""
        for figs in (figures(fill=None), figures(fill=fig(30.0, 4, sure="low"))):
            v = a_view(figs)
            self.assertIsNone(v.service("Hyper", 0.5, 4))
            self.assertIsNone(v.stand("Hyper", 0.5, 4))
            self.assertIsNone(v.total("Hyper", 0.5, 4))

    def test_a_whole_stop_at_this_track(self):
        total, give, n = a_view().total("Hyper", 0.5, 4)
        self.assertEqual((total, n), (28.0 + 15.0 + 12.0, 52))
        self.assertAlmostEqual(give, (1.5 ** 2 + 0.1 ** 2) ** 0.5)
        self.assertIsNone(a_view(track="trackb").total("Hyper", 0.5, 4))        # four stops there: "low"
        self.assertIsNone(a_view(track="trackz").total("Hyper", 0.5, 4))
        self.assertIsNone(a_view(track=None).total("Hyper", 0.5, 4))

    def test_a_whole_stop_takes_the_tyre_time_its_fixed_part_was_fitted_beside(self):
        """PB-1. Track A's 28 s was fitted beside four tyres at 10 s that are not sure enough to show
        (three stops): a whole stop there is 28 + the fill + 10, with the 10's own give or take in
        its range. A stand in the box, and a whole stop at a track with no such figure, keep the
        class's own tyre time or the starting one."""
        tracks = {"tracka": {"fixed": fig(28.0, 52), "beside": {"tyres4": fig(10.0, 3, sure="low", se=0.6),
                                                               "tyres2": fig(7.0, 2, sure="low", se=0.8)}},
                  "trackb": {"fixed": fig(35.0, 40)}}
        v = a_view(figures(tyres4=None, tyres2=None, tracks=tracks))
        total, give, n = v.total("Hyper", 0.5, 4)
        self.assertEqual((total, n), (28.0 + 15.0 + 10.0, 52))
        self.assertAlmostEqual(give, (1.5 ** 2 + 0.6 ** 2 + 0.1 ** 2) ** 0.5)
        self.assertEqual(v.total("Hyper", 0.5, 2)[0], 28.0 + 15.0 + 7.0)
        self.assertAlmostEqual(v.total("Hyper", 0.5, 2)[1], (1.5 ** 2 + 0.8 ** 2 + 0.1 ** 2) ** 0.5)
        self.assertEqual(v.total("Hyper", 0.5, 0)[0], 28.0 + 15.0)
        self.assertAlmostEqual(v.total("Hyper", 0.5, 0)[1], (1.5 ** 2 + 0.1 ** 2) ** 0.5)
        self.assertEqual(v.service("Hyper", 0.5, 4), (15.0 + 18.0, 1.5, 30))          # the stand: the starting figure
        self.assertEqual(v.stand("Hyper", 0.5, 4)[0], 6.0 + 15.0 + 18.0)
        self.assertEqual(v.model("Hyper", PitModel()).tyres4_s, 18.0)
        self.assertEqual(a_view(figures(tyres4=None, tyres2=None, tracks=tracks), track="trackb").total("Hyper", 0.5, 4)[0],
                         35.0 + 15.0 + 18.0)
        # A tyre time that is shown is sure: the same value beside the fixed part adds nothing to the range.
        tracks["tracka"]["beside"] = {"tyres4": fig(12.0)}
        total, give, _n = a_view(figures(tracks=tracks)).total("Hyper", 0.5, 4)
        self.assertEqual(total, 28.0 + 15.0 + 12.0)
        self.assertAlmostEqual(give, (1.5 ** 2 + 0.1 ** 2) ** 0.5)
        # One of the wrong shape (a view is also made by hand in tests) is passed over, never fatal.
        for odd in ("ten", {"tyres4": "ten"}, {"tyres4": {"v": "ten"}}, {"tyres4": None}, None):
            tracks["tracka"]["beside"] = odd
            self.assertEqual(a_view(figures(tracks=tracks)).total("Hyper", 0.5, 4)[0], 28.0 + 15.0 + 12.0, odd)

    def test_a_stand_takes_the_tyre_time_its_base_was_fitted_beside(self):
        """PB3-1. The 6 s base came from live stands and was fitted beside four tyres at 10 s that
        are not sure enough to show (three stops): a stand is 6 + the fill + 10, with the 10's own
        give or take in its range, and the same over the base (service). The lane as the stops less
        that base (28 - 6 = 22 s) and the stand are then the whole stop. A base from anywhere else,
        or one that is not sure, has nothing kept with it that a stand may take."""
        pair = {"tyres4": fig(10.0, 3, sure="low", se=0.6), "tyres2": fig(7.0, 2, sure="low", se=0.8)}
        tracks = {"tracka": {"fixed": fig(28.0, 52), "lane": fig(22.0, 52, how="stops less the base"), "beside": copy.deepcopy(pair)}}
        v = a_view(figures(tyres4=None, tyres2=None, tracks=tracks, base_beside=copy.deepcopy(pair)))
        self.assertEqual(v.stand("Hyper", 0.5, 4)[0], 6.0 + 15.0 + 10.0)
        self.assertAlmostEqual(v.stand("Hyper", 0.5, 4)[1], (1.5 ** 2 + 0.6 ** 2) ** 0.5)
        self.assertEqual(v.stand("Hyper", 0.5, 4)[2], 30)
        self.assertEqual(v.stand("Hyper", 0.5, 2)[0], 6.0 + 15.0 + 7.0)
        self.assertAlmostEqual(v.stand("Hyper", 0.5, 2)[1], (1.5 ** 2 + 0.8 ** 2) ** 0.5)
        self.assertEqual(v.stand("Hyper", 0.5, 0), (6.0 + 15.0, 1.5, 30))
        self.assertEqual(v.stand("Hyper", 0.5, 4, base_s=9.0)[0], 6.0 + 15.0 + 10.0)    # the learnt base, not the caller's
        self.assertEqual(v.service("Hyper", 0.5, 4)[0], 15.0 + 10.0)
        self.assertEqual(v.stand("Hyper", 0.1, 4, True)[0], 25.0 + 10.0)                # the swap is a whole stand: 25 s
        self.assertEqual(v.model("Hyper", PitModel()).tyres4_s, 18.0)                   # the model keeps the starting figure
        for fill in (0.0, 0.5, 1.0):
            for tyres in (0, 2, 4):
                for swap in (False, True):
                    self.assertAlmostEqual(v.lane("Hyper")["v"] + v.stand("Hyper", fill, tyres, swap)[0],
                                           v.total("Hyper", fill, tyres, swap)[0], msg=(fill, tyres, swap))
        # A tyre time that is shown is sure: the same value beside the base adds nothing to the range.
        shown = a_view(figures(base_beside={"tyres4": fig(12.0)}))
        self.assertEqual(shown.stand("Hyper", 0.5, 4), (6.0 + 15.0 + 12.0, 1.5, 30))
        # Not the live stands' base (or not a sure one): today's base, and the class's own tyre time.
        for base in (fig(11.0, 6, "drive-throughs", "medium", how="drive-throughs"), fig(6.0, 4, sure="low", how="live stands"), None):
            other = a_view(figures(tyres4=None, tyres2=None, base=base, base_beside=copy.deepcopy(pair)))
            self.assertEqual(other.stand("Hyper", 0.5, 4, base_s=9.0)[0], 9.0 + 15.0 + 18.0, base)
            self.assertEqual(other.service("Hyper", 0.5, 4)[0], 15.0 + 18.0, base)
        # One of the wrong shape is passed over, never fatal.
        for odd in ("ten", 5, [1], {"tyres4": "ten"}, {"tyres4": {"v": "ten"}}, {"tyres4": {"v": None, "se": 1}}, {"tyres4": None},
                    {"tyres4": {"v": True}}, {"tyres4": {"v": float("nan")}}, None):
            self.assertEqual(a_view(figures(base_beside=odd)).stand("Hyper", 0.5, 4)[0], 6.0 + 15.0 + 12.0, odd)
            self.assertEqual(a_view(figures(base_beside=odd)).stand("Hyper", 0.5, 2)[0], 6.0 + 15.0 + 5.0, odd)
        wide = a_view(figures(tyres4=None, base_beside={"tyres4": {"v": 10.0, "se": "wide"}}))
        self.assertEqual(wide.stand("Hyper", 0.5, 4), (6.0 + 15.0 + 10.0, 1.5, 30))

    def test_two_tyres_take_a_share_of_the_four_kept_beside_when_none_is_kept_for_two(self):
        """PB3-4. With a four-tyre time kept beside a fixed part (or a base) and no two-tyre one,
        two tyres took 0.45 of the class's own four-tyre time: the starting 18 s where that is not
        shown, so 8.1 s beside a four of 5 s. They take 0.45 of the four that is kept, with as
        much of its give or take; or the class's own two-tyre time where that is sure and shorter."""
        four = {"tyres4": fig(5.0, 3, sure="low", se=0.6)}
        tracks = {"tracka": {"fixed": fig(28.0, 52), "beside": copy.deepcopy(four)}}
        v = a_view(figures(tyres4=None, tyres2=None, tracks=tracks, base_beside=copy.deepcopy(four)))
        self.assertEqual(v.total("Hyper", 0.5, 4)[0], 28.0 + 15.0 + 5.0)
        self.assertAlmostEqual(v.total("Hyper", 0.5, 2)[0], 28.0 + 15.0 + 0.45 * 5.0)
        self.assertAlmostEqual(v.total("Hyper", 0.5, 2)[1], (1.5 ** 2 + (0.45 * 0.6) ** 2 + 0.1 ** 2) ** 0.5)
        self.assertAlmostEqual(v.stand("Hyper", 0.5, 2)[0], 6.0 + 15.0 + 0.45 * 5.0)
        self.assertAlmostEqual(v.stand("Hyper", 0.5, 2)[1], (1.5 ** 2 + (0.45 * 0.6) ** 2) ** 0.5)
        for t4 in (3.0, 5.0, 8.0, 12.0, 18.0, 40.0):
            four["tyres4"]["v"] = t4
            tracks["tracka"]["beside"] = copy.deepcopy(four)
            v = a_view(figures(tyres4=None, tyres2=None, tracks=tracks, base_beside=copy.deepcopy(four)))
            self.assertLess(v.total("Hyper", 0.5, 2)[0], v.total("Hyper", 0.5, 4)[0], t4)
            self.assertLess(v.stand("Hyper", 0.5, 2)[0], v.stand("Hyper", 0.5, 4)[0], t4)
        # The class's own two-tyre time (5 s, sure) where it is shorter than the four kept: that one.
        tracks["tracka"]["beside"] = {"tyres4": fig(12.0)}
        self.assertEqual(a_view(figures(tracks=tracks)).total("Hyper", 0.5, 2)[0], 28.0 + 15.0 + 5.0)
        tracks["tracka"]["beside"] = {"tyres4": fig(4.0, 3, sure="low", se=0.6)}
        self.assertAlmostEqual(a_view(figures(tracks=tracks)).total("Hyper", 0.5, 2)[0], 28.0 + 15.0 + 0.45 * 4.0)
        # With nothing kept beside, as it always was: 0.45 of the class's own four (or the starting one).
        self.assertAlmostEqual(a_view(figures(tyres2=None)).total("Hyper", 0.5, 2)[0], 28.0 + 15.0 + 0.45 * 12.0)
        self.assertAlmostEqual(a_view(figures(tyres4=None, tyres2=None)).total("Hyper", 0.5, 2)[0], 28.0 + 15.0 + 0.45 * 18.0)

    def test_two_tyres_take_their_own_time_only_while_it_is_shorter_than_a_learnt_four(self):
        """PB4-1. The four a call would use is the one kept beside, else the class's own, else the
        starting one, and nothing a view knows about two tyres ever changes it. Against a four the
        stops gave (the first two) two tyres take their own time (kept beside, else the class's
        own) only while it is the shorter; else 0.45 of that four with as much of its give or
        take. PB5-1: against a four that is only the starting figure they keep their own time,
        even where that is longer than the assumed four. The four is not raised to it: a track's
        fixed part was fitted with the four held at the starting figure, so the two together are
        what that track's stops with four tyres took. In the whole stop, the stand and the service
        alike."""
        ways = (("total", 28.0), ("stand", 6.0), ("service", 0.0))            # each with its part that is not the service
        def view(kept4=None, kept2=None, own4=None, own2=None):
            pair = {k: x for k, x in (("tyres4", kept4), ("tyres2", kept2)) if x is not None}
            tracks = {"tracka": {"fixed": fig(28.0, 52), "lane": fig(22.0, 52, how="stops less the base"),
                                 **({"beside": copy.deepcopy(pair)} if pair else {})}}
            return a_view(figures(tyres4=own4, tyres2=own2, tracks=tracks, **({"base_beside": copy.deepcopy(pair)} if pair else {})))
        low = lambda v, se: fig(v, 3, sure="low", se=se)                      # noqa: E731 - kept beside, not sure enough to show
        # Road 1: both kept beside, the two (two slow stops that agree) the longer.
        v = view(low(10.0, 4.0), low(26.5, 9.25))
        self.assertEqual(v.total("Hyper", 0.5, 4)[0], 28.0 + 15.0 + 10.0)
        self.assertAlmostEqual(v.total("Hyper", 0.5, 2)[0], 28.0 + 15.0 + 4.5)
        self.assertAlmostEqual(v.total("Hyper", 0.5, 2)[1], (1.5 ** 2 + (0.45 * 4.0) ** 2 + 0.1 ** 2) ** 0.5)   # the four's, not the 9.25
        self.assertAlmostEqual(v.stand("Hyper", 0.5, 2)[0], 6.0 + 15.0 + 4.5)
        self.assertAlmostEqual(v.stand("Hyper", 0.5, 2)[1], (1.5 ** 2 + (0.45 * 4.0) ** 2) ** 0.5)
        self.assertAlmostEqual(v.service("Hyper", 0.5, 2)[0], 15.0 + 4.5)
        # As long as the four is not shorter: the same. A hair shorter: its own time and give or take.
        self.assertAlmostEqual(view(low(10.0, 4.0), low(10.0, 0.8)).total("Hyper", 0.5, 2)[0], 28.0 + 15.0 + 4.5)
        v = view(low(10.0, 4.0), low(9.9, 0.8))
        self.assertEqual(v.total("Hyper", 0.5, 2)[0], 28.0 + 15.0 + 9.9)
        self.assertAlmostEqual(v.total("Hyper", 0.5, 2)[1], (1.5 ** 2 + 0.8 ** 2 + 0.1 ** 2) ** 0.5)
        # Road 2 (PB5-1): a two-tyre time shown (or kept beside) and no four anywhere. The four is
        # only the starting 18 s, an assumption, and the stops beat it: two tyres keep their own
        # time and give or take (PB4-1 made them 0.45 of the 18), longer than the 18 s (the first
        # three) or not. Four tyres are the fixed part, the fill and the starting 18 s, as sure as
        # they ever were: to the last figure what a view with no two-tyre time at all gives.
        bare = view()
        for v, own, se in ((view(own2=fig(19.5)), 19.5, 0.0), (view(kept2=fig(19.5), own2=fig(19.5)), 19.5, 0.0),
                           (view(kept2=low(19.5, 0.8)), 19.5, 0.8), (view(own2=fig(5.0)), 5.0, 0.0),
                           (view(kept2=low(7.0, 0.8)), 7.0, 0.8), (view(kept2=low(18.0, 0.8)), 18.0, 0.8)):
            for name, fixed in ways:
                none, two, four = (getattr(v, name)("Hyper", 0.5, t) for t in (0, 2, 4))
                self.assertAlmostEqual(two[0], fixed + 15.0 + own, msg=(name, own))
                self.assertAlmostEqual(two[1], (none[1] ** 2 + se ** 2) ** 0.5)
                self.assertAlmostEqual(four[0], fixed + 15.0 + 18.0, msg=(name, own))
                self.assertEqual(four[1], none[1])
                self.assertEqual(four, getattr(bare, name)("Hyper", 0.5, 4), (name, own))
        # The game's own four (10 s) is a starting figure too: a crew that takes 11 s for two
        # keeps its 11 s, and four tyres stay the game's 10 s.
        game = {**pb.START, "tyres4": 10.0, "from": "game"}
        v, bare = a_view(figures(tyres4=None, tyres2=fig(11.0), start=game)), a_view(figures(tyres4=None, tyres2=None, start=game))
        for name, fixed in ways:
            none, two, four = (getattr(v, name)("Hyper", 0.5, t) for t in (0, 2, 4))
            self.assertAlmostEqual(two[0], fixed + 15.0 + 11.0, msg=name)     # PB4-1: 4.5 for the tyres
            self.assertAlmostEqual(four[0], fixed + 15.0 + 10.0, msg=name)
            self.assertEqual(four, getattr(bare, name)("Hyper", 0.5, 4), name)
        # No two-tyre time at all: 0.45 of the starting four, as ever.
        v = view()
        self.assertAlmostEqual(v.total("Hyper", 0.5, 2)[0] - v.total("Hyper", 0.5, 0)[0], 0.45 * 18.0)
        self.assertAlmostEqual(v.total("Hyper", 0.5, 4)[0] - v.total("Hyper", 0.5, 0)[0], 18.0)
        # The class's own four (12 s, shown) with a longer two kept beside, and the class's own
        # two (shown) longer than a four kept beside: 0.45 of the four in use each time.
        self.assertAlmostEqual(view(kept2=low(13.0, 0.8), own4=fig(12.0)).total("Hyper", 0.5, 2)[0], 28.0 + 15.0 + 0.45 * 12.0)
        v = view(kept4=low(4.0, 0.6), own2=fig(5.0))
        self.assertAlmostEqual(v.total("Hyper", 0.5, 2)[0], 28.0 + 15.0 + 0.45 * 4.0)
        self.assertAlmostEqual(v.total("Hyper", 0.5, 2)[1], (1.5 ** 2 + (0.45 * 0.6) ** 2 + 0.1 ** 2) ** 0.5)
        # Every mix. The four is always what it is without any two-tyre time: the one kept beside,
        # else the class's own, else the starting 18 s. Against a four the stops gave two tyres
        # are never the longer: their own time while that is the shorter, else 0.45 of the four.
        # Against a four that is only assumed a two-tyre time the stops gave stands as it is,
        # shorter than the assumed 18 s or not (the one case where two may read the longer).
        for k4 in (None, 3.0, 6.0, 12.0, 30.0):
            for k2 in (None, 1.0, 5.0, 12.0, 40.0):
                for o4 in (None, 12.0):
                    for o2 in (None, 5.0, 19.5):
                        mix = (k4, k2, o4, o2)
                        v = view(None if k4 is None else low(k4, 0.6), None if k2 is None else low(k2, 0.8),
                                 None if o4 is None else fig(o4), None if o2 is None else fig(o2))
                        bare = view(None if k4 is None else low(k4, 0.6), None, None if o4 is None else fig(o4), None)
                        learnt = k4 is not None or o4 is not None
                        four = k4 if k4 is not None else o4 if o4 is not None else 18.0
                        own = k2 if k2 is not None else o2
                        if learnt or own is None:
                            want = own if own is not None and own < four else 0.45 * four
                        else:
                            want = own
                        for name, _fixed in ways:
                            none, two, four_ = (getattr(v, name)("Hyper", 0.5, t)[0] for t in (0, 2, 4))
                            self.assertAlmostEqual(four_ - none, four, msg=mix)
                            self.assertEqual(getattr(v, name)("Hyper", 0.5, 4), getattr(bare, name)("Hyper", 0.5, 4), mix)
                            self.assertAlmostEqual(two - none, want, msg=mix)
                            if learnt or own is None or own < 18.0:
                                self.assertLess(two, four_, mix)
                            else:                                             # an assumed four, and stops that say two take as long or longer
                                self.assertGreaterEqual(two, four_, mix)

    def test_a_stop_with_no_tyres_takes_what_few_stops_without_tyres_leave_unsure(self):
        """PB4-2. A tyre time kept beside on few stops WITHOUT tyres (`few`: "without") brings its
        own small give or take to a stop with tyres and the half gap (`se_without`) to a stop with
        none; two tyres with no time of their own are 0.45 the one and 0.55 the other. One kept on
        few stops WITH tyres is as it was. A value of the wrong shape is passed over, never fatal."""
        def view(**more):
            four = {"tyres4": fig(10.0, 3, sure="low", **more)}
            tracks = {"tracka": {"fixed": fig(28.0, 52), "beside": copy.deepcopy(four)}}
            return a_view(figures(tyres4=None, tyres2=None, tracks=tracks, base_beside=copy.deepcopy(four)))
        v = view(se=0.3, few="without", se_without=4.0)
        self.assertEqual(v.total("Hyper", 0.5, 4)[0], 28.0 + 15.0 + 10.0)
        self.assertAlmostEqual(v.total("Hyper", 0.5, 4)[1], (1.5 ** 2 + 0.3 ** 2 + 0.1 ** 2) ** 0.5)
        self.assertAlmostEqual(v.total("Hyper", 0.5, 0)[1], (1.5 ** 2 + 4.0 ** 2 + 0.1 ** 2) ** 0.5)
        self.assertAlmostEqual(v.total("Hyper", 0.5, 2)[1], (1.5 ** 2 + (0.45 * 0.3) ** 2 + (0.55 * 4.0) ** 2 + 0.1 ** 2) ** 0.5)
        self.assertAlmostEqual(v.stand("Hyper", 0.5, 4)[1], (1.5 ** 2 + 0.3 ** 2) ** 0.5)
        self.assertAlmostEqual(v.stand("Hyper", 0.5, 0)[1], (1.5 ** 2 + 4.0 ** 2) ** 0.5)
        self.assertAlmostEqual(v.service("Hyper", 0.5, 0)[1], (1.5 ** 2 + 4.0 ** 2) ** 0.5)
        self.assertEqual(v.total("Hyper", 0.5, 0)[0], 28.0 + 15.0)             # only the range moves
        # Few stops WITH tyres: on the stop with tyres, and a stop with none is as sure as it was.
        v = view(se=4.0, few="with")
        self.assertAlmostEqual(v.total("Hyper", 0.5, 4)[1], (1.5 ** 2 + 4.0 ** 2 + 0.1 ** 2) ** 0.5)
        self.assertAlmostEqual(v.total("Hyper", 0.5, 0)[1], (1.5 ** 2 + 0.1 ** 2) ** 0.5)
        self.assertEqual(v.stand("Hyper", 0.5, 0), (6.0 + 15.0, 1.5, 30))
        # The larger of two kept; none from a tyre time the class shows itself.
        pair = {"tyres4": fig(10.0, 3, sure="low", se=0.3, few="without", se_without=4.0),
                "tyres2": fig(4.0, 2, sure="low", se=0.2, few="without", se_without=2.0)}
        v = a_view(figures(tyres4=None, tyres2=None, base_beside=pair))
        self.assertAlmostEqual(v.stand("Hyper", 0.5, 0)[1], (1.5 ** 2 + 4.0 ** 2) ** 0.5)
        self.assertAlmostEqual(v.stand("Hyper", 0.5, 2)[1], (1.5 ** 2 + 0.2 ** 2) ** 0.5)
        self.assertAlmostEqual(a_view(figures(tyres2=None, base_beside=pair)).stand("Hyper", 0.5, 0)[1], (1.5 ** 2 + 2.0 ** 2) ** 0.5)
        self.assertEqual(a_view(figures(base_beside=pair)).stand("Hyper", 0.5, 0)[1], 1.5)
        # One of the wrong shape (a view is also made by hand in tests): passed over, never fatal.
        for odd in ("wide", None, [4.0], True, float("nan"), {"v": 4.0}):
            v = view(se=0.3, few="without", se_without=odd)
            self.assertEqual(v.stand("Hyper", 0.5, 0), (6.0 + 15.0, 1.5, 30), odd)
            self.assertAlmostEqual(v.stand("Hyper", 0.5, 2)[1], (1.5 ** 2 + (0.45 * 0.3) ** 2) ** 0.5, msg=odd)
        self.assertAlmostEqual(view(se=0.3, few="without", se_without=-4.0).stand("Hyper", 0.5, 0)[1], (1.5 ** 2 + 4.0 ** 2) ** 0.5)

    def test_the_pit_lane_on_its_own(self):
        self.assertEqual(a_view().lane("Hyper")["v"], 20.0)                    # three drive-throughs that agree
        tracks = {"tracka": {"fixed": fig(28.0, 52), "lane": fig(20.0, 2, "drive-throughs", "low", how="drive-throughs")},
                  "trackb": {"fixed": fig(35.0, 40), "lane": fig(29.0, 40, how="stops less the base")},
                  "trackc": {"fixed": fig(35.0, 40), "lane": fig(29.0, 4, sure="low", how="stops less the base")}}
        figs = figures(tracks=tracks)
        self.assertIsNone(a_view(figs).lane("Hyper"))                          # two are not enough
        self.assertEqual(a_view(figs, track="trackb").lane("Hyper")["v"], 29.0)
        self.assertIsNone(a_view(figs, track="trackc").lane("Hyper"))
        self.assertIsNone(a_view(figs, track="trackz").lane("Hyper"))
        self.assertIsNone(a_view(figs, track=None).lane("Hyper"))

    # -- stint() ---------------------------------------------------------------------------------
    def test_stint_lengths_are_the_middle_with_the_tenth_and_ninetieth(self):
        got = a_view().stint("Hyper", 60.0)
        self.assertEqual(got["first"], {"laps": 12, "lo": 11, "hi": 14, "n": 7, "like": True})
        self.assertEqual(got["fuel"], {"laps": 12, "lo": 11, "hi": 13, "n": 6, "like": True})
        self.assertEqual(got["tyre"], {"laps": 24, "lo": 22, "hi": 26, "n": 5, "like": True})

    def test_only_races_of_a_like_length_are_compared(self):
        """A six-hour race's first stop says little about a one-hour sprint's: races within a quarter
        of this one's length are used when there are five such stints, else every race here."""
        stints = {"first": stint_rows((10, 11, 12, 12, 13, 14, 30), 60, "a") + stint_rows((20, 21, 22, 23, 24), 360, "a"),
                  "fuel": stint_rows((12, 12, 12, 12), 60, "a")}
        v = a_view(stints=stints)
        self.assertEqual(v.stint("Hyper", 60.0)["first"], {"laps": 12, "lo": 11, "hi": 14, "n": 7, "like": True})
        self.assertEqual(v.stint("Hyper", 70.0)["first"]["n"], 7)              # 60 is within a quarter of 70
        self.assertEqual(v.stint("Hyper", 360.0)["first"], {"laps": 22, "lo": 20, "hi": 24, "n": 5, "like": True})
        for race_min in (None, 0, 1000.0):
            self.assertEqual(v.stint("Hyper", race_min)["first"], {"laps": 14, "lo": 11, "hi": 24, "n": 12, "like": False})
        self.assertNotIn("fuel", v.stint("Hyper", 60.0))                       # four stints: too few to say
        self.assertIsNone(a_view(stints={"fuel": stint_rows((12, 12, 12, 12))}).stint("Hyper", 60.0))
        self.assertIsNone(a_view(stints={}).stint("Hyper", 60.0))

    def test_online_stints_are_used_alone_once_there_are_five(self):
        """An AI field stops by its own rules: five online stints are believed over any number of AI's."""
        stints = {"tyre": stint_rows((24, 25, 26, 27, 28, 29), 60, "a") + stint_rows((40, 41, 42, 43, 44), 60, "o"),
                  "fuel": stint_rows((12, 12, 12, 12, 12, 12), 60, "a") + stint_rows((20, 20, 20, 20), 60, "p")}
        got = a_view(stints=stints).stint("Hyper", 60.0)
        self.assertEqual(got["tyre"], {"laps": 42, "lo": 40, "hi": 44, "n": 5, "like": True})
        self.assertEqual((got["fuel"]["laps"], got["fuel"]["n"]), (12, 10))     # four of our own: with the AI's

    def test_a_stint_is_worked_out_once_a_session(self):
        v = a_view()
        self.assertIs(v.stint("Hyper", 60.0), v.stint("hyper", 60.2))
        self.assertIsNot(v.stint("Hyper", 60.0), v.stint("Hyper", 90.0))

    # -- summary() -------------------------------------------------------------------------------
    def test_the_summary_says_where_each_figure_came_from_and_whether_it_is_used(self):
        s = a_view().summary(race_min=60.0)
        self.assertEqual((s["track"], s["rev"]), ("Track A", 3))
        row = s["classes"]["Hyper"]
        self.assertEqual(row["fill"], {"v": 30.0, "n": 30, "se": 0.1, "src": "online", "sure": "high", "used": True})
        self.assertEqual(row["base"]["how"], "live stands")
        self.assertEqual((row["repair"]["lo"], row["repair"]["hi"]), (24.5, 33.5))
        self.assertEqual(row["track"]["fixed"]["v"], 28.0)
        self.assertEqual(row["full_fill_s"], 36.0)
        self.assertEqual(row["stints"]["first"]["laps"], 12)
        self.assertEqual((row["unit"], row["samples"], row["sd"]), ("energy", {"ai": 0, "online": 60, "own": 8}, 1.5))
        self.assertIsNone(row["ai"])
        json.dumps(s)                                                         # it goes to the pages as it is
        low = a_view(figures(tyres4=fig(12.0, 3, sure="low"), swap=None,
                             ai={"tyres4": fig(10.0, 80, "ai")})).summary()["classes"]["Hyper"]
        self.assertFalse(low["tyres4"]["used"])                                # shown, and said not to be used
        self.assertIsNone(low["swap"])
        self.assertEqual(low["ai"], {"tyres4": {"v": 10.0, "n": 80}})
        self.assertIsNone(a_view(track="trackz").summary()["classes"]["Hyper"]["track"])

    def test_the_summary_is_for_the_classes_asked_for(self):
        v = pb.View("lmu", "tracka", "Track A", {"hyper": {"name": "Hyper", "figures": figures(), "stints": {}},
                                                 "gt3": {"name": "GT3", "figures": figures(), "stints": {}}}, 1)
        self.assertEqual(set(v.summary()["classes"]), {"Hyper", "GT3"})
        self.assertEqual(set(v.summary(["GT3", "LMP2"])["classes"]), {"GT3"})
        self.assertEqual(v.summary([])["classes"], {})


# -- a rival's next service, stops left ------------------------------------------------------------

class NextServiceAndStopsLeft(unittest.TestCase):
    def service(self, **kw):
        base = {"laps_after": None, "stint_laps": None, "tyre_age": None, "tyre_stint": None, "changed_last": None,
                "swapped": False}
        return pb.next_service(**{**base, **kw})

    def test_the_fill_is_fuel_to_the_finish_or_a_full_tank(self):
        self.assertEqual(self.service(laps_after=10, stint_laps=40)[0], 0.25)
        self.assertEqual(self.service(laps_after=60, stint_laps=40)[0], 1.0)
        self.assertEqual(self.service(laps_after=0, stint_laps=40)[0], 0.0)
        self.assertEqual(self.service(laps_after=-5, stint_laps=40)[0], 0.0)
        for stint in (None, 0, -3):                                           # no stint length: a full tank
            self.assertEqual(self.service(laps_after=10, stint_laps=stint)[0], 1.0)
        self.assertEqual(self.service(laps_after=None, stint_laps=40)[0], 1.0)

    def test_tyres_when_the_set_has_run_about_as_long_as_sets_run_here(self):
        """Sets run about 40 laps here: from 32 laps on (0.8 of it) the next stop takes four; and it
        is only sure when the age is at least two laps clear of that line."""
        self.assertEqual(self.service(tyre_age=30, tyre_stint=40)[1:], (0, False, True))
        self.assertEqual(self.service(tyre_age=31, tyre_stint=40)[1:], (0, False, False))
        self.assertEqual(self.service(tyre_age=32, tyre_stint=40)[1:], (4, False, False))
        self.assertEqual(self.service(tyre_age=34, tyre_stint=40)[1:], (4, False, True))
        self.assertEqual(self.service(tyre_age=80, tyre_stint=40, changed_last=False)[1:], (4, False, True))
        self.assertEqual(self.service(tyre_age=0, tyre_stint=40, changed_last=True)[1:], (0, False, True))    # a new set

    def test_with_no_tyre_stint_known_it_goes_by_the_last_stop_and_is_not_sure(self):
        self.assertEqual(self.service(), (1.0, 4, False, False))               # nothing known at all
        self.assertEqual(self.service(changed_last=False)[1:], (0, False, False))
        self.assertEqual(self.service(changed_last=True)[1:], (4, False, False))
        self.assertEqual(self.service(changed_last=None)[1:], (4, False, False))      # has not stopped yet
        self.assertEqual(self.service(tyre_age=35, tyre_stint=None, changed_last=False)[1:], (0, False, False))
        self.assertEqual(self.service(tyre_age=None, tyre_stint=40, changed_last=False)[1:], (0, False, False))
        self.assertEqual(self.service(tyre_age=35, tyre_stint=0, changed_last=False)[1:], (0, False, False))

    def test_a_swap_when_it_has_swapped_before(self):
        self.assertTrue(self.service(swapped=True)[2])
        self.assertTrue(self.service(swapped=True, tyre_age=10, tyre_stint=40)[2])
        self.assertFalse(self.service(swapped=False, tyre_age=10, tyre_stint=40)[2])

    def test_stops_left_is_the_laps_left_past_the_tank_over_the_stint_with_a_range(self):
        self.assertEqual(pb.stops_left(100, 0, 20), {"n": 4, "lo": 4, "hi": 4, "est": True})    # 20 on the tank, 80 more
        self.assertEqual(pb.stops_left(100, 5, 20)["n"], 5)                   # 15 on the tank, 85 more
        self.assertEqual(pb.stops_left(40, 0, 20)["n"], 1)                    # exactly one more tank: one stop
        self.assertEqual(pb.stops_left(40.5, 0, 20)["n"], 2)
        self.assertEqual(pb.stops_left(15, 5, 20)["n"], 0)                    # it gets home on this tank
        self.assertEqual(pb.stops_left(15.01, 5, 20)["n"], 1)
        self.assertEqual(pb.stops_left(100, 30, 20)["n"], 5)                  # overdue: nothing left on the tank
        self.assertTrue(pb.stops_left(100, 5, 20)["est"])                     # always marked an estimate

        # The range: what the longest and the shortest stints would give.
        self.assertEqual(pb.stops_left(100, 5, 20, 18, 22), {"n": 5, "lo": 4, "hi": 5, "est": True})
        self.assertEqual(pb.stops_left(100, 5, 20, 22, 18), {"n": 5, "lo": 4, "hi": 5, "est": True})    # either way round
        self.assertEqual(pb.stops_left(100, 5, 20, 0, 0), {"n": 5, "lo": 5, "hi": 5, "est": True})
        self.assertEqual(pb.stops_left(100, 5, 20, None, 40), {"n": 5, "lo": 2, "hi": 5, "est": True})
        for laps in range(0, 200, 7):
            got = pb.stops_left(laps, 3, 20, 15, 25)
            self.assertLessEqual(got["lo"], got["n"])
            self.assertLessEqual(got["n"], got["hi"])

    def test_stops_left_is_not_known_with_a_figure_missing_and_never_negative(self):
        self.assertIsNone(pb.stops_left(None, 0, 20))
        self.assertIsNone(pb.stops_left(100, None, 20))
        self.assertIsNone(pb.stops_left(100, 0, None))
        self.assertIsNone(pb.stops_left(100, 0, 0))
        self.assertIsNone(pb.stops_left(100, 0, -4))
        self.assertEqual(pb.stops_left(0, 0, 20), {"n": 0, "lo": 0, "hi": 0, "est": True})
        self.assertEqual(pb.stops_left(-3, 25, 20), {"n": 0, "lo": 0, "hi": 0, "est": True})    # past the flag


# -- the block for Claude and Ask Bernie -----------------------------------------------------------

def a_field(n, me, long=True):
    """`n` cars of the class in order, the player `me` places down, each with a name that must never
    be passed on, and the stops state the Engineer keeps for them (every field filled)."""
    cars = [{"id": 100 + i, "number": f"{900 + i}{'-long' if long else ''}", "player": i == me,
             "driver": f"Test Driver {i}", "team": "Test Team 1"} for i in range(n)]
    stops = {"fuel_visible": True, "cars": {str(100 + i): {
        "stops": 2, "in_pit": True, "driver": f"Test Driver {i}",
        "last": {"lap": 31, "stand_s": 38.4, "fuel": 0.87, "fuel_how": "seen", "tyres": 4, "tyres_how": "guess",
                 "swap": True, "repair": "guess", "penalty": True, "driver": f"Test Driver {i}"},
        "stops_left": {"n": 3, "lo": 2, "hi": 4, "est": True}} for i in range(n)}}
    return cars, stops


def size(block) -> int:
    """The block's bytes as the strategist writes it into a question (strategist.py: json.dumps(payload,
    sort_keys=True, default=str), a space after every comma and colon), not as compact JSON."""
    return len(json.dumps(block, sort_keys=True, default=str).encode("utf-8"))


class ThePromptBlock(unittest.TestCase):
    def test_nothing_to_say_is_none(self):
        self.assertIsNone(pb.prompt_block(None, "Hyper", None, None))
        self.assertIsNone(pb.prompt_block(None, "Hyper", {"cars": {}}, []))
        self.assertIsNone(pb.prompt_block(a_view(), "GT3", None, None))        # a class the book has not seen
        low = figures(fill=fig(30.0, 4, sure="low"), fuel=None, tyres4=None, tyres2=None, swap=None, base=None,
                      repair=None, tracks={})
        self.assertIsNone(pb.prompt_block(a_view(low, stints={}), "Hyper", None, None))   # nothing sure enough to pass on

    def test_the_pit_figures_are_seconds_stops_and_where_from(self):
        got = pb.prompt_block(a_view(), "Hyper", {"fuel_visible": False}, [], race_min=60.0)
        self.assertEqual(got["cls"], "Hyper")
        self.assertIs(got["fuel_visible"], False)
        self.assertEqual(got["cars"], [])
        self.assertEqual(got["pit"], {
            "fill_s": [30.0, 30, "online"], "tyres4_s": [12.0, 30, "online"], "tyres2_s": [5.0, 30, "online"],
            "base_s": [6.0, 8, "online"], "swap_s": [25.0, 8, "online"], "repair_s": [29.0, 7, "online"],
            "full_fill_stand_s": 36.0, "lane_plus_base_s": [28.0, 52, "online"], "lane_s": [20.0, 3, "drive-throughs"],
            "first_stop_lap": [12, 11, 14, 7], "fuel_stint_laps": [12, 11, 13, 6], "tyre_stint_laps": [24, 22, 26, 5]})
        # A figure that is not sure enough is left out, never passed on with a warning.
        low = pb.prompt_block(a_view(figures(tyres4=fig(12.0, 3, sure="low"))), "Hyper", None, [])
        self.assertNotIn("tyres4_s", low["pit"])

    def test_the_base_is_sent_only_when_live_stands_gave_it(self):
        """PB-4. The prompts call `base_s` the fixed part of a stand. A base worked out from
        drive-throughs is a whole stop's fixed part less the lane: it also holds the slowing down and
        the pulling away (11 s where the stand's is 8), so it is left out, however sure. The stand
        for a whole fill is built on the starting base then, as View.stand."""
        figs = figures(base=fig(11.0, 12, "drive-throughs", "medium", how="drive-throughs", tracks=2))
        pit = pb.prompt_block(a_view(figs), "Hyper", None, [], race_min=60.0)["pit"]
        self.assertNotIn("base_s", pit)
        self.assertEqual(pit["full_fill_stand_s"], pb.START["base"] + 30.0)
        self.assertEqual((pit["fill_s"], pit["lane_plus_base_s"], pit["lane_s"]),
                         ([30.0, 30, "online"], [28.0, 52, "online"], [20.0, 3, "drive-throughs"]))
        live = pb.prompt_block(a_view(), "Hyper", None, [])["pit"]
        self.assertEqual((live["base_s"], live["full_fill_stand_s"]), ([6.0, 8, "online"], 36.0))
        self.assertNotIn("base_s", pb.prompt_block(a_view(figures(base=None)), "Hyper", None, [])["pit"])
        low = figures(base=fig(6.0, 3, sure="low", how="live stands"))
        self.assertNotIn("base_s", pb.prompt_block(a_view(low), "Hyper", None, [])["pit"])

    def test_the_cars_are_the_three_either_side_and_the_targets(self):
        cars, stops = a_field(15, 7, long=False)
        got = pb.prompt_block(a_view(), "Hyper", stops, cars, targets={100, 114}, cap=100_000)    # (room for them all)
        self.assertEqual([r["n"] for r in got["cars"]], ["900", "904", "905", "906", "908", "909", "910", "914"])
        self.assertEqual([r["d"] for r in got["cars"]], [-7, -3, -2, -1, 1, 2, 3, 7])
        self.assertEqual([r.get("t") for r in got["cars"]], [1, None, None, None, None, None, None, 1])
        self.assertEqual(got["cars"][1], {"n": "904", "d": -3, "st": 2, "l": 31, "s": 38.4, "w": "F87 T4? D R? P",
                                          "pit": 1, "left": [3, 2, 4]})
        # With no view the cars still go, with no pit figures.
        bare = pb.prompt_block(None, "Hyper", stops, cars)
        self.assertNotIn("pit", bare)
        self.assertEqual(len(bare["cars"]), 6)
        # A car the Engineer has no stops for is still named, by its number alone.
        self.assertEqual(pb.prompt_block(None, "Hyper", {}, cars[6:9])["cars"], [{"n": "906", "d": -1}, {"n": "908", "d": 1}])

    def test_car_numbers_only_never_a_name(self):
        cars, stops = a_field(15, 7)
        text = json.dumps(pb.prompt_block(a_view(), "Hyper", stops, cars, targets={100, 114}, race_min=60.0))
        self.assertNotIn("Test Driver", text)
        self.assertNotIn("Test Team", text)
        self.assertNotIn("-long", text)                                       # a "number" is cut to four characters

    def test_the_block_is_never_over_the_cap(self):
        """Every question to Claude carries this block, so it has a hard size: with sixty cars, every
        one a target and every field filled, cars are dropped until it fits."""
        for n in (0, 1, 2, 7, 8, 20, 60):
            cars, stops = a_field(n, n // 2)
            got = pb.prompt_block(a_view(), "Hyper", stops, cars, targets={c["id"] for c in cars}, race_min=60.0)
            self.assertLessEqual(size(got), pb.PROMPT_CAP, n)
            self.assertIn("pit", got)                                         # the figures are never what is dropped first
        self.assertEqual(pb.PROMPT_CAP, 1200)
        self.assertLess(len(got["cars"]), 59)
        for cap in (1000, 800, 600, 450):
            cars, stops = a_field(60, 30)
            got = pb.prompt_block(a_view(), "Hyper", stops, cars, targets={c["id"] for c in cars}, cap=cap)
            self.assertLessEqual(size(got), cap, cap)
        # Smaller than the figures alone: the last figures go (the stint lengths first), the fill stays.
        got = pb.prompt_block(a_view(), "Hyper", None, [], race_min=60.0, cap=200)
        self.assertLessEqual(size(got), 200)
        self.assertIn("fill_s", got["pit"])
        self.assertNotIn("tyre_stint_laps", got["pit"])

    def test_the_block_as_the_strategist_writes_it_is_under_the_cap(self):
        """WIRING-5. The cap was measured on compact JSON (no spaces), but the strategist writes the
        question with json.dumps(payload, sort_keys=True): a space after every comma and colon, about
        a sixth longer. The same block was 1,365 bytes in the prompt, over the 1.2 KB the plan
        promises. Measured here exactly as it is sent, inside a payload as the Engineer builds one."""
        cars, stops = a_field(20, 10)
        got = pb.prompt_block(a_view(), "Hyper", stops, cars, targets={c["id"] for c in cars}, race_min=60.0)
        self.assertLessEqual(len(json.dumps(got, sort_keys=True, default=str).encode("utf-8")), pb.PROMPT_CAP)
        self.assertEqual(pb.sent_size(got), len(json.dumps(got, sort_keys=True, default=str).encode("utf-8")))
        # With room to spare for the key it goes under: the question grows by no more than the cap.
        bare = json.dumps({"race": {"lap": 12}}, sort_keys=True, default=str)
        sent = json.dumps({"race": {"lap": 12, "pit_book": got}}, sort_keys=True, default=str)
        self.assertLessEqual(len(sent.encode("utf-8")) - len(bare.encode("utf-8")), pb.PROMPT_CAP)
        # Two targets far from the player and every key on every car: the narrow case that went over.
        cars, stops = a_field(15, 7, long=False)
        got = pb.prompt_block(a_view(), "Hyper", stops, cars, targets={100, 114}, race_min=60.0)
        self.assertLessEqual(size(got), pb.PROMPT_CAP)
        self.assertEqual([r["n"] for r in got["cars"] if r.get("t")], ["900", "914"])     # the targets are the last to go
        self.assertGreaterEqual(len(got["cars"]), 5)

    def test_the_furthest_cars_go_first_and_a_target_last(self):
        cars, stops = a_field(15, 7)
        full = pb.prompt_block(a_view(), "Hyper", stops, cars, targets={100, 114}, cap=100_000)
        self.assertEqual(len(full["cars"]), 8)
        seen = []
        for cap in range(size(full), 300, -40):
            got = pb.prompt_block(a_view(), "Hyper", stops, cars, targets={100, 114}, cap=cap)
            if got is None:
                break
            rows_ = got["cars"]
            self.assertLessEqual(size(got), cap)
            near = [abs(r["d"]) for r in rows_ if not r.get("t")]
            if len(rows_) < 8 and near:
                # While a car that is not a target is left, both targets are still there, and the
                # cars left are the nearest ones.
                self.assertEqual(sum(1 for r in rows_ if r.get("t")), 2, cap)
                self.assertEqual(sorted(near), sorted([1, 1, 2, 2, 3, 3])[:len(near)], cap)
            seen.append(len(rows_))
        self.assertEqual(seen, sorted(seen, reverse=True))
        self.assertIn(0, seen)                                                # in the end only the figures are left
        self.assertIsNone(pb.prompt_block(a_view(), "Hyper", stops, cars, cap=10))     # nothing fits: nothing sent

    def test_a_stop_in_a_few_letters(self):
        """F fuel with the share, T4 / T2 tyres, K kept, T? not known, D driver, R repair, P penalty; a
        "?" after anything that is a guess, so Claude never reads a guess as seen."""
        what = pb._what
        self.assertEqual(what({"fuel": 0.5, "fuel_how": "seen", "tyres": 4, "tyres_how": "seen"}), "F50 T4")
        self.assertEqual(what({"fuel": 0.5, "fuel_how": "guess", "tyres": 2, "tyres_how": "strong"}), "F50? T2?")
        self.assertEqual(what({"fuel": 0.01, "fuel_how": "seen", "tyres": 0, "tyres_how": "seen"}), "K")
        self.assertEqual(what({"tyres": 0, "tyres_how": "guess"}), "K?")
        self.assertEqual(what({"tyres": None}), "T?")
        self.assertEqual(what({"tyres": 4, "tyres_how": "seen", "swap": "seen", "repair": "seen", "penalty": {"s": 10}}), "T4 D R P")
        self.assertEqual(what({"tyres": 4, "tyres_how": "seen", "repair": "guess"}), "T4 R?")
        self.assertEqual(what({"drive_through": True, "tyres": 4}), "DT")
        self.assertEqual(what({"garage": True}), "G")


# -- learn from past races -------------------------------------------------------------------------

NAMES = ("2026_12_01_12_30_00-11R1.xml", "2026_12_02_12_30_00-11R1.xml", "2026_12_03_12_30_00-11R2.xml")


class LearnFromPastRaces(Folder):
    """Backfill over a made-up results folder: three copies of the fixture race (five stops each), a
    practice file, a text file and a folder with a race file's name. The game and the session are
    stand-ins."""

    def setUp(self):
        super().setUp()
        self.results = self.tmp / "UserData" / "Log" / "Results"
        self.results.mkdir(parents=True)
        for name in NAMES:
            self.put(name)
        self.put("2026_12_01_12_00_00-11P1.xml")                              # practice: not a race file
        self.put("notes.txt", b"not a results file")
        (self.results / "2026_12_09_12_30_00-11R1.xml").mkdir()              # a folder, whatever its name
        self.game = False
        self.session = False
        self.reads = []
        self.done = []

    def put(self, name, data=None, age_s=600.0):
        """A file in the results folder, last written `age_s` ago (the game finished writing it; a
        time still to come stands for a file being written now, however slow this PC is today)."""
        f = self.results / name
        if data is None:
            shutil.copyfile(RACE, f)
        else:
            f.write_bytes(data)
        at = time.time() - age_s
        os.utime(f, (at, at))
        return f

    def backfill(self, book=None, **kw) -> pb.Backfill:
        kw.setdefault("gate", lambda: self.game)
        kw.setdefault("busy", lambda: self.session)
        return pb.Backfill(book or self.book(), lambda: self.results, wall=lambda: WALL,
                           on_done=lambda: self.done.append(1), **kw)

    @contextlib.contextmanager
    def reading(self, after=None):
        """Every read of a results file noted (its name), then `after(name)` called."""
        real = rx.read_results

        def read(path, *a, **kw):
            self.reads.append(Path(path).name)
            try:
                return real(path, *a, **kw)
            finally:
                if after is not None:
                    after(Path(path).name)
        with mock.patch.object(rx, "read_results", read):
            yield

    def test_a_pass_reads_every_race_file_once_and_saves_the_book(self):
        bf = self.backfill()
        with self.reading():
            got = bf.run()
        self.assertTrue(got["ok"])
        self.assertEqual(sorted(self.reads), sorted(NAMES))                    # never the practice file or the folder
        self.assertEqual((got["state"], got["files"], got["read"], got["skipped"], got["unreadable"], got["stops"]),
                         ("done", 3, 3, 0, 0, 15))
        self.assertEqual(got["words"], "Read 3 past races, learnt from 15 stops")
        self.assertFalse(got["running"])
        self.assertEqual(got["last"], {"at": WALL, "files": 3, "stops": 15})
        self.assertEqual(got["book"]["classes"], {"Hypercar": 6, "LMGT3": 9})     # as the live game names them
        self.assertEqual(self.done, [1])
        saved = self.book()
        self.assertEqual((saved.totals()["files"], saved.totals()["stops"]), (3, 15))
        self.assertEqual(saved.totals()["backfill"], {"at": WALL, "files": 3, "stops": 15})
        self.assertIsNotNone(saved.view("lmu", "Made-up Raceway Grand Prix"))

    def test_a_file_learnt_from_is_never_read_again(self):
        book = self.book()
        self.backfill(book).run()
        before = json.dumps(book.data, sort_keys=True)
        with self.reading():
            got = self.backfill(book).run()                                   # a second press of the button
            again = self.backfill(self.book()).run()                          # and after a restart of the app
        self.assertEqual(self.reads, [])
        for g in (got, again):
            self.assertEqual((g["read"], g["skipped"], g["stops"], g["ok"]), (0, 3, 0, True))
        self.assertIn("3 already learnt from", got["words"])
        self.assertEqual(json.dumps(book.data, sort_keys=True), before)
        # A new race since: that one file is read, the others are not.
        self.put("2026_12_10_12_30_00-11R1.xml")
        with self.reading():
            got = self.backfill(book).run()
        self.assertEqual(self.reads, ["2026_12_10_12_30_00-11R1.xml"])
        self.assertEqual((got["read"], got["skipped"], got["stops"]), (1, 3, 5))
        self.assertEqual(got["words"], "Read 1 past race, learnt from 5 stops; 3 already learnt from")
        self.assertEqual(book.totals()["stops"], 20)

    def test_refused_while_a_game_runs(self):
        """No heavy work while Le Mans Ultimate or iRacing runs (it froze a live race once): with the
        game up not one file is opened and nothing is written."""
        self.game = True
        bf = self.backfill()
        with self.reading():
            got = bf.run()
            started = bf.start()
        self.assertFalse(got["ok"])
        self.assertEqual(got["state"], "refused")
        self.assertIn("Close the game first", got["words"])
        self.assertEqual(started, (False, got["words"]))
        self.assertIsNone(bf._thread)
        self.assertEqual(self.reads, [])
        self.assertEqual(self.done, [])
        self.assertFalse(self.path.exists())
        self.assertIsNone(bf.book.totals()["backfill"])
        self.game = False                                                     # the game closed: now it runs
        self.assertTrue(bf.run()["ok"])

    def test_refused_while_a_session_is_live(self):
        self.session = True
        bf = self.backfill()
        with self.reading():
            got = bf.run()
        self.assertFalse(got["ok"])
        self.assertEqual(got["state"], "refused")
        self.assertIn("session is live", got["words"])
        self.assertEqual(bf.start()[0], False)
        self.assertEqual(self.reads, [])
        self.assertFalse(self.path.exists())

    def test_refused_for_a_book_that_must_not_be_written(self):
        self.path.parent.mkdir()
        self.path.write_text(json.dumps({"version": pb.FILE_VERSION + 1, "files": {}, "games": {}}), encoding="utf-8")
        before = self.path.read_bytes()
        bf = self.backfill()
        with self.reading():
            got = bf.run()
        self.assertFalse(got["ok"])
        self.assertIn("cannot be written", got["words"])
        self.assertEqual(self.reads, [])
        self.assertIsNone(bf.start_first_run())
        self.assertEqual(self.path.read_bytes(), before)

    def test_a_game_starting_stops_it_at_the_next_file_and_it_carries_on_later(self):
        bf = self.backfill(gate=lambda: len(self.reads) >= 1 and self.game)
        self.game = True                                                      # "started" once the first file is read
        with self.reading():
            got = bf.run()
            self.assertEqual(self.reads, [NAMES[0]])
            self.assertFalse(got["ok"])
            self.assertEqual((got["state"], got["read"], got["stops"]), ("stopped", 1, 5))
            self.assertIn("a game started", got["words"])
            self.assertIsNone(got["last"])                                    # not a whole pass: the first run is still owed
            self.assertEqual(self.book().totals()["files"], 1)                # what it had learnt is saved
            self.game = False
            got = bf.run()
        self.assertEqual(self.reads, list(NAMES))                             # each file once in all
        self.assertTrue(got["ok"])
        self.assertEqual((got["read"], got["skipped"], got["stops"]), (2, 1, 10))
        self.assertEqual(got["last"], {"at": WALL, "files": 3, "stops": 15})

    def test_a_session_going_live_stops_it_too(self):
        bf = self.backfill()

        def go_live(_name):
            self.session = True
        with self.reading(after=go_live):
            got = bf.run()
        self.assertEqual(len(self.reads), 1)
        self.assertEqual(got["state"], "stopped")

    def test_it_can_be_stopped(self):
        """The app closing must not wait for a hundred files: stop() ends the pass at the next file,
        with what was read kept and the pass not counted as done."""
        bf = self.backfill()
        with self.reading(after=lambda _name: bf.stop()):
            got = bf.run()
        self.assertEqual(self.reads, [NAMES[0]])
        self.assertFalse(got["ok"])
        self.assertEqual((got["state"], got["words"], got["read"]), ("stopped", "Stopped", 1))
        self.assertIsNone(got["last"])
        self.assertEqual(self.book().totals()["files"], 1)
        early = self.backfill(self.book(self.tmp / "other" / pb.BOOK_NAME))
        early.stop()
        with self.reading():
            self.assertEqual(early.run()["read"], 0)
        self.assertEqual(self.reads, [NAMES[0]])

    def test_a_file_that_cannot_be_read_never_stops_the_pass(self):
        self.put("2026_12_04_12_30_00-11R1.xml", b"<rFactorXML><RaceResults><Race>cut sh")
        self.put("2026_12_05_12_30_00-11R1.xml", b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY y SYSTEM "file:///c:/a">]>'
                                                 b"<rFactorXML><RaceResults><Race>&y;</Race></RaceResults></rFactorXML>")
        still = self.put("2026_12_06_12_30_00-11R1.xml", age_s=-600.0)        # the game is still writing this one
        bf = self.backfill()
        got = bf.run()
        self.assertTrue(got["ok"])
        self.assertEqual((got["files"], got["read"], got["unreadable"], got["stops"]), (6, 3, 3, 15))
        self.assertIn("3 could not be read", got["words"])
        # One that could not be read is not marked as learnt: once it is whole it is read.
        at = time.time() - 600.0
        os.utime(still, (at, at))
        got = self.backfill(bf.book).run()
        self.assertEqual((got["read"], got["skipped"], got["unreadable"], got["stops"]), (1, 3, 2, 5))

    def test_no_results_folder_is_said_plainly(self):
        def broken():
            raise OSError("no registry here")
        for folder, words in ((lambda: None, "was not found"), (broken, "was not found"),
                              (lambda: self.tmp / "gone", "could not be read")):
            bf = pb.Backfill(self.book(), folder, wall=lambda: WALL)
            got = bf.run()
            self.assertFalse(got["ok"])
            self.assertEqual(got["state"], "done")
            self.assertIn(words, got["words"])
            self.assertIsNone(got["last"])

    def test_the_status_and_the_book_never_show_a_path_or_a_drivers_name(self):
        bf = self.backfill()
        got = bf.run()
        for text in (json.dumps(got), json.dumps(bf.status()), self.path.read_text(encoding="utf-8")):
            for word in (str(self.results), self.results.name, "UserData", self.tmp.name, "Driver 0", "Driver 1",
                         "Team 0", "Made-up GT3", "Made-up Hypercar"):
                self.assertNotIn(word, text)
        for word in NAMES:                                                    # the status names no file either
            self.assertNotIn(word, json.dumps(got))
        self.assertEqual(set(got) - {"ok"}, set(bf.status()))

    def test_one_pass_at_a_time(self):
        inner = []
        bf = self.backfill()
        bf.on_done = lambda: inner.append(bf.run())                           # asked again while the first is under way
        got = bf.run()
        self.assertTrue(got["ok"])
        self.assertEqual(len(inner), 1)
        self.assertFalse(inner[0]["ok"])
        self.assertEqual(inner[0]["words"], "Already reading past races")

        def broken():
            raise RuntimeError("the page had gone")
        bf.on_done = broken                                                   # never the pass's problem
        self.assertTrue(bf.run()["ok"])

    def test_in_the_background_it_runs_at_low_priority(self):
        """The button's own path: a thread of its own, its disk work at background priority
        (updater.background_mode), so a pass never competes with anything the driver is doing."""
        modes = []

        @contextlib.contextmanager
        def background_mode(enabled=True):
            modes.append(threading.current_thread().name)
            yield True
        bf = self.backfill()
        with mock.patch("race_engineer.updater.background_mode", background_mode):
            ok, words = bf.start()
            self.assertTrue(ok)
            self.assertEqual(words, "Reading past races in the background")
            bf._thread.join(30)
        self.assertFalse(bf._thread.is_alive())
        self.assertTrue(bf._thread.daemon)
        self.assertEqual(modes, ["learn-past-races"])
        got = bf.status()
        self.assertEqual((got["state"], got["read"], got["stops"], got["auto"]), ("done", 3, 15, False))
        self.assertEqual(self.done, [1])

    def test_a_pass_begun_from_the_button_counts_from_nought_at_once(self):
        """PB-3. start() said "running" and left the last pass's counts in the status until its
        thread got going, so the answer to a second press of the button could read "running" with
        "3 read, 15 stops" of the pass before. The counts start from nought with the state."""
        bf = self.backfill()
        first = bf.run()
        self.assertEqual((first["files"], first["read"], first["stops"]), (3, 3, 15))
        self.put("2026_12_04_12_30_00-11R1.xml", b"<rFactorXML><RaceResults><Race>cut sh")     # ... and one cut short
        second = bf.run()
        self.assertEqual((second["files"], second["read"], second["skipped"], second["unreadable"]), (4, 0, 3, 1))
        go = threading.Event()

        @contextlib.contextmanager
        def background_mode(enabled=True):
            go.wait(10)                                                       # the thread has not looked at a file yet
            yield True
        with mock.patch("race_engineer.updater.background_mode", background_mode):
            ok, _words = bf.start()
            self.assertTrue(ok)
            got = bf.status()                                                 # what the button's answer is made from
            go.set()
            bf._thread.join(30)
        self.assertEqual({k: got[k] for k in ("state", "running", "words", "files", "read", "skipped", "unreadable", "stops")},
                         {"state": "running", "running": True, "words": "Looking for past races", "files": 0, "read": 0,
                          "skipped": 0, "unreadable": 0, "stops": 0})
        after = bf.status()
        self.assertEqual((after["state"], after["files"], after["read"], after["skipped"], after["unreadable"]),
                         ("done", 4, 0, 3, 1))

    @contextlib.contextmanager
    def held_at_the_second_file(self):
        """Every pass stops before it reads its second file until `go` is set: (at the file, go)."""
        real = rx.read_results
        at_file, go, reads = threading.Event(), threading.Event(), []

        def read(path, *a, **kw):
            reads.append(1)
            if len(reads) == 2:
                at_file.set()
                go.wait(10)
            return real(path, *a, **kw)
        with mock.patch.object(rx, "read_results", read):
            try:
                yield at_file, go
            finally:
                go.set()

    COUNTS = ("state", "files", "read", "skipped", "unreadable", "stops")

    def at_the_same_instant(self, other):
        """A press of the button (start()) held where it puts the counts to nought, and `other(bf)`
        called in a second thread meanwhile. The press is held until the other's pass is at its
        second file, or, where the other must wait its turn, for a quarter of a second. Returns
        (the press's answer, the other's, the status with the one pass at its second file, the
        status at the end)."""
        self.put("2026_12_04_12_30_00-11R1.xml", b"<rFactorXML><RaceResults><Race>cut sh")     # four files, one cut short
        bf = self.backfill()
        real_set, calls, first_in, answers = bf._set, [], threading.Event(), {}
        with self.held_at_the_second_file() as (at_file, go):
            def held_set(**kw):
                calls.append(1)
                if len(calls) == 1:
                    first_in.set()
                    at_file.wait(0.25)
                return real_set(**kw)
            with mock.patch.object(bf, "_set", held_set):
                press = threading.Thread(target=lambda: answers.setdefault("press", bf.start()), daemon=True)
                second = threading.Thread(target=lambda: answers.setdefault("other", other(bf)), daemon=True)
                press.start()
                self.assertTrue(first_in.wait(10))
                second.start()
                press.join(10)
                self.assertTrue(at_file.wait(10))                             # the one pass is at its second file
                during = bf.status()
                go.set()
                second.join(30)
                for t in threading.enumerate():
                    if t.name == "learn-past-races":
                        t.join(30)
        return answers["press"], answers["other"], during, bf.status()

    def test_two_presses_in_the_same_instant_begin_one_pass_and_wipe_no_count(self):
        """PB3-3. start() looked for a pass under way, then put the counts to nought, then made its
        thread, with nothing holding the three together. Two presses in the same instant both got
        past the look; the slower one then wiped the counts of the pass the quicker one had begun,
        and nothing put the files count back: the pass ended "done" with 0 files beside 3 read (the
        Setup page: "Reading past races: 1 of 0"). Forced here as the verifier did. The three steps
        are one, under one lock: one press begins the pass, the other is told it is under way."""
        press, other, during, after = self.at_the_same_instant(lambda bf: bf.start())
        self.assertEqual(sorted([press, other]), [(False, "Already reading past races"),
                                                  (True, "Reading past races in the background")])
        self.assertEqual({k: during[k] for k in self.COUNTS},
                         {"state": "running", "files": 4, "read": 1, "skipped": 0, "unreadable": 0, "stops": 5})
        self.assertEqual({k: after[k] for k in self.COUNTS},
                         {"state": "done", "files": 4, "read": 3, "skipped": 0, "unreadable": 1, "stops": 15})
        self.assertEqual(self.done, [1])                                      # one pass, not two

    def test_a_pass_begun_by_run_in_the_instant_of_a_press_keeps_its_counts(self):
        """PB3-3. The same instant, the other way about: a pass begun by run() in another thread
        just as a press is putting the counts to nought. It waits for the press's three steps and
        only then takes the pass (or finds the press's own thread has), so the counts are never
        put to nought under it."""
        press, other, during, after = self.at_the_same_instant(lambda bf: bf.run())
        self.assertEqual(press, (True, "Reading past races in the background"))
        if not other["ok"]:                                                   # the press's own thread got there first
            self.assertEqual(other["words"], "Already reading past races")
        self.assertEqual({k: during[k] for k in self.COUNTS},
                         {"state": "running", "files": 4, "read": 1, "skipped": 0, "unreadable": 0, "stops": 5})
        self.assertEqual({k: after[k] for k in self.COUNTS},
                         {"state": "done", "files": 4, "read": 3, "skipped": 0, "unreadable": 1, "stops": 15})
        self.assertEqual(self.done, [1])

    def test_the_button_while_a_pass_runs_in_another_thread_changes_nothing(self):
        """PB3-3. A pass under way in run() in another thread has no thread of start()'s own to be
        seen by: the button's start() put its counts to nought in the middle of it. The pass under
        way is seen whoever began it, the press is told so, and the status is left as it was. And
        the lock that holds start()'s steps together is free while a file is read and while the
        sums are done: nothing ever waits on a pass for it."""
        self.put("2026_12_04_12_30_00-11R1.xml", b"<rFactorXML><RaceResults><Race>cut sh")
        bf = self.backfill()
        locked = []
        real_refit = bf.book.refit

        def refit():
            locked.append(("the sums", bf._starting.locked(), bf.lock.locked()))
            return real_refit()
        with self.held_at_the_second_file() as (at_file, go), mock.patch.object(bf.book, "refit", refit):
            got = []
            run = threading.Thread(target=lambda: got.append(bf.run()), daemon=True)
            run.start()
            self.assertTrue(at_file.wait(10))
            self.assertEqual((bf._starting.locked(), bf.lock.locked()), (False, False))     # free while a file is read
            locked.append(("a file read", bf._starting.locked(), bf.lock.locked()))
            was = bf.status()
            self.assertEqual(bf.start(), (False, "Already reading past races"))
            self.assertEqual(bf.start(auto=True), (False, "Already reading past races"))
            self.assertIsNone(bf._thread)                                     # no second thread was made
            self.assertEqual(bf.status(), was)
            self.assertEqual({k: was[k] for k in self.COUNTS},
                             {"state": "running", "files": 4, "read": 1, "skipped": 0, "unreadable": 0, "stops": 5})
            self.assertFalse(bf.run()["ok"])                                  # nor a second pass in this thread
            go.set()
            run.join(30)
        self.assertEqual(locked, [("a file read", False, False), ("the sums", False, False)])
        self.assertEqual((got[0]["ok"], got[0]["state"]), (True, "done"))     # the pass itself ran to its end
        after = bf.status()
        self.assertEqual({k: after[k] for k in self.COUNTS},
                         {"state": "done", "files": 4, "read": 3, "skipped": 0, "unreadable": 1, "stops": 15})
        # With the pass over, the button begins one as it always did.
        ok, _words = bf.start()
        self.assertTrue(ok)
        bf._thread.join(30)
        self.assertEqual((bf.status()["state"], bf.status()["skipped"]), ("done", 3))

    def test_the_first_run_waits_for_the_game_to_be_closed(self):
        """A new book reads the past races by itself, once: but never while a game runs. Here the game
        is up, the wait looks once, reads nothing, and is stopped."""
        looked = threading.Event()

        def gate():
            looked.set()
            return True
        bf = self.backfill(gate=gate)
        bf.first_after_s = 0.0
        with self.reading():
            t = bf.start_first_run()
            self.assertTrue(looked.wait(30))
            bf.stop()
            t.join(30)
        self.assertFalse(t.is_alive())
        self.assertEqual(self.reads, [])
        self.assertIsNone(bf.book.totals()["backfill"])

    def test_the_first_run_happens_once(self):
        finished = threading.Event()
        bf = self.backfill()
        bf.on_done = finished.set
        bf.first_after_s = 0.0
        with mock.patch("race_engineer.updater.background_mode", lambda enabled=True: contextlib.nullcontext(True)):
            t = bf.start_first_run()
            self.assertTrue(finished.wait(30))
            bf.stop()
            t.join(30)
        self.assertFalse(t.is_alive())
        got = bf.status()
        self.assertEqual((got["state"], got["read"], got["auto"]), ("done", 3, True))
        self.assertEqual(got["last"], {"at": WALL, "files": 3, "stops": 15})
        # The book has had its pass: no second one by itself, in this run or the next.
        self.assertIsNone(bf.start_first_run())
        self.assertIsNone(self.backfill(self.book()).start_first_run())

    def test_with_no_results_folder_the_first_run_ends_once(self):
        """FILES-6. With no results folder (only iRacing installed, or the folder not found) or one
        that cannot be listed, the pass ended without the book having had one, so the waiting began
        a new pass and a new thread every WAIT_S for as long as the app ran: the status flipped to
        "running" and back every ten seconds. It is made once, and says why it read nothing."""
        for n, (folder, words) in enumerate(((lambda: None, "was not found"),
                                             (lambda: self.tmp / "gone", "could not be read"))):
            looks = []

            def find(folder=folder, looks=looks):
                looks.append(1)
                return folder()
            bf = pb.Backfill(self.book(self.tmp / f"book{n}" / pb.BOOK_NAME), find, wall=lambda: WALL,
                             on_done=lambda: self.done.append(1))
            bf.first_after_s = 0.0
            self.addCleanup(bf.stop)
            with mock.patch.object(pb, "WAIT_S", 0.01), \
                    mock.patch("race_engineer.updater.background_mode", lambda enabled=True: contextlib.nullcontext(True)):
                t = bf.start_first_run()
                t.join(5)                                                     # (it ends by itself: nothing here waits it out)
                ended = not t.is_alive()
                bf.stop()
                t.join(10)
            self.assertTrue(ended, words)
            self.assertEqual(len(looks), 1, words)                            # one pass, not one every WAIT_S
            got = bf.status()
            self.assertEqual((got["state"], got["running"], got["auto"]), ("done", False, True))
            self.assertIn(words, got["words"])
            self.assertIsNone(got["last"])                                    # not a pass: the next start looks again
            self.assertFalse((self.tmp / f"book{n}").exists())                # and nothing was written for it
            # The button still works afterwards.
            ok, _words = bf.start()
            self.assertTrue(ok)
            bf._thread.join(10)
            self.assertEqual(len(looks), 2)

    def test_a_pass_cut_short_by_the_game_is_still_taken_up_again_by_the_first_run(self):
        """What FILES-6 must not break: the first run stopped by a game starting carries on once the
        game is closed, until the book has had its whole pass."""
        finished = threading.Event()
        bf = self.backfill(gate=lambda: len(self.reads) == 1 and self.game)
        self.game = True                                                      # "started" once the first file is read
        bf.first_after_s = 0.0

        def done():
            if self.game:
                self.game = False                                             # ... and closed after the pass it stopped
            else:
                finished.set()
        bf.on_done = done
        self.addCleanup(bf.stop)
        with self.reading(), mock.patch.object(pb, "WAIT_S", 0.01), \
                mock.patch("race_engineer.updater.background_mode", lambda enabled=True: contextlib.nullcontext(True)):
            t = bf.start_first_run()
            self.assertTrue(finished.wait(30))
            t.join(30)
        self.assertFalse(t.is_alive())
        self.assertEqual(self.reads, list(NAMES))                             # each file once in all
        self.assertEqual(bf.status()["last"], {"at": WALL, "files": 3, "stops": 15})

    def test_a_pass_whose_book_could_not_be_written_says_so_and_the_book_stays_dirty(self):
        """FILES-4. The pass ignored a save that failed and said "Read 3 past races" over a book that
        was never written."""
        bf = self.backfill()
        with mock.patch.object(pb.os, "replace", side_effect=PermissionError(13, "made-up: the file is in use")):
            got = bf.run()
        self.assertTrue(got["ok"])
        self.assertEqual(got["words"], "Read 3 past races, learnt from 15 stops; "
                                       "the book could not be written yet, it will be tried again")
        self.assertTrue(bf.book.dirty)
        self.assertFalse(self.path.exists())
        bf.book.save_if_dirty()                                               # the app's next chance
        self.assertEqual(self.book().totals()["backfill"], {"at": WALL, "files": 3, "stops": 15})


if __name__ == "__main__":
    unittest.main()
