"""Track Guide Mode's own logic (trackguide.py): when it works, the opening call, the count of line
crossings, the return to the garage, the speed recorder, the slow-down finder, the line-up of the
research corners, and which tip is said when.

No game, no server, no sound, no file: the guide is fed made-up snapshots (model.Snapshot and CarSnap
built here), a made-up layout and made-up speed traces of a made-up 4 km lap.
"""
from __future__ import annotations

import math
import random
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from race_engineer import trackguide, voice
from race_engineer.model import CarSnap, Snapshot
from race_engineer.trackguide import (DISABLED_WORDS, END_BEFORE_S, GAP_S, LATEST_END_S, NO_DATA_WORDS, ON_WORDS,
                                      OPENING, OPENING_NO_DATA, START_SLACK_S, GuideLine, SpeedRecorder, TrackGuide,
                                      class_group, corner_lines, find_slowdowns, lap_times, layout_ok, line_up,
                                      speech_s, travel_s, warmup_label)

LENGTH = 4000.0
TOP = 250.0
# The made-up lap's slow-downs: (the slowest point in game metres, the speed there).
SLOW = [(600.0, 90.0), (1100.0, 140.0), (1700.0, 80.0), (2800.0, 120.0), (3500.0, 100.0)]
OFFSET = 180.0            # the game's line is this far before the research's line


def vee(m, pos, low, top=TOP, brake=150.0, accel=250.0, length=LENGTH):
    """The speed at `m` round one corner: braking in a straight line down to `low` at `pos`, then
    back up to `top`."""
    d = (m - pos + length / 2) % length - length / 2
    if -brake <= d <= 0:
        return low + (top - low) * (-d / brake)
    if 0 < d <= accel:
        return low + (top - low) * (d / accel)
    return top


def profile(corners=SLOW, top=TOP, length=LENGTH, **kw):
    """The made-up lap's speed at each place."""
    return lambda m: min([top] + [vee(m, p, low, top, length=length, **kw) for p, low in corners])


def trace_of(speed_at, length=LENGTH, bin_m=5.0):
    n = round(length / bin_m)
    return [speed_at((i + 0.5) * length / n) for i in range(n)]


def near(found, pos, tol=15.0, length=LENGTH):
    """The found slow-down whose slowest point is at `pos`, or None."""
    for s in found:
        d = abs(s["min_m"] - pos) % length
        if min(d, length - d) <= tol:
            return s
    return None


def layout(offset=OFFSET, scale=1.0, **over):
    """The made-up layout as the packed file gives it. Research metres = (game metres - offset) / scale."""
    research = LENGTH / scale

    def pos(game_m):
        return round(((game_m - offset) / scale) % research)

    out = {"key": "Test_2026/Test", "title": "Test Circuit", "len": research, "sure": "ok", "c": [
        {"n": "1", "name": "First Corner (the old one)", "say": "First Corner", "dir": "R", "pos": pos(600), "key": True,
         "tips": {"all": ["Brake at the 100 board.", "Late apex."], "gt": ["Trail the brake in."],
                  "proto": ["Brake at the bridge."]}},
        {"n": "2", "name": None, "say": None, "dir": "L", "pos": pos(1100), "key": False,
         "tips": {"all": ["Lift, no brake."]}},
        {"n": "3", "name": None, "say": None, "dir": "L", "pos": pos(1700), "key": True, "tips": {"all": []}},
        {"n": "4", "name": None, "say": None, "dir": "kink", "pos": pos(2300), "key": False,
         "tips": {"all": ["Flat, stay left."]}},
        {"n": "5", "name": "Hairpin", "say": "Hairpin", "dir": "R", "pos": pos(2800), "key": True,
         "tips": {"all": ["Brake early.", "Patient on the power."]}},
        {"n": "6", "name": None, "say": None, "dir": "R", "pos": pos(3500), "key": True,
         "tips": {"all": ["Use all the kerb."]}},
        {"n": "7", "name": None, "say": None, "dir": "kink", "pos": pos(3850), "key": False, "tips": {"all": []}},
        {"n": "8", "name": "Ghost", "say": "Ghost", "dir": "L", "pos": None, "key": False,
         "tips": {"all": ["Never said."]}},
    ]}
    out.update(over)
    return out


def other_car(cid=2, in_pit=True, cls="LMGT3"):
    return CarSnap(id=cid, number=str(cid), driver="Other", cls=cls, place=cid, laps=0, lap_frac=0.5, x=0.0, y=0.0,
                   speed_kph=0.0 if in_pit else 180.0, in_pit=in_pit, pit_detail={"garage": in_pit, "control": "ai"})


class Car:
    """A made-up car on the made-up lap, feeding a TrackGuide one update every `dt` seconds. It starts
    standing in its garage, 150 m before the line. `said` keeps every line with where the car was."""

    def __init__(self, guide=None, *, speed_at=None, length=LENGTH, cls="LMGT3", game="lmu", session=1, dt=0.1,
                 track="Test Circuit", lay=None):
        self.tg = guide if guide is not None else TrackGuide(True, layout=layout() if lay is None else lay)
        self.speed_at = speed_at or profile(length=length)
        self.length, self.cls, self.game, self.session, self.dt, self.track = length, cls, game, session, dt, track
        self.t, self.m, self.laps, self.speed = 100.0, length - 150.0, 0, 0.0
        self.in_pit, self.garage = True, True
        self.extra: dict = {}
        self.others: list = []
        self.pace = 1.0
        self.game_laps = True            # the game's own lap number goes up at the line
        self.st = None
        self.said: list = []
        self.ticks = 0

    def frac(self):
        return min(0.9999, max(0.0, self.m / self.length))

    def snapshot(self):
        me = CarSnap(id=1, number="7", driver="Driver", cls=self.cls, place=1, laps=self.laps, lap_frac=self.frac(),
                     x=0.0, y=0.0, speed_kph=self.speed, in_pit=self.in_pit,
                     pit_detail={"garage": self.garage, "control": "player"})
        extra = {"game": self.game, "session": self.session, **self.extra}
        extra = {k: v for k, v in extra.items() if v is not None}
        return Snapshot(elapsed_s=self.t, time_left_s=3600.0, flag="green", yellow_sectors=[False] * 3,
                        cars=[me, *self.others], player_id=1, fuel_l=50.0, fuel_capacity_l=100.0, energy_pct=None,
                        track_name=self.track, track_length_m=self.length, extra=extra)

    def state(self):
        return {"player": {"id": 1, "lap": self.laps + 1, "cls": self.cls, "in_pit": self.in_pit},
                "cars": [{"id": 1, "frac": self.frac()}]}

    def tick(self):
        self.st, lines = self.tg.update(self.snapshot(), self.state())
        self.ticks += 1
        for line in lines:
            self.said.append({"line": line, "text": str(line), "kind": line.kind, "t": self.t, "m": self.m,
                              "speed": self.speed, "in_pit": self.in_pit, "laps": self.laps, "tick": self.ticks,
                              "moment": self.laps + 1 + self.frac(), "crossings": self.st["warmup"]["crossings"]})
        self.t += self.dt
        return lines

    def move(self, speed):
        self.speed = speed
        self.m += speed / 3.6 * self.dt
        if self.m >= self.length:
            self.m -= self.length
            if self.game_laps:
                self.laps += 1
        return self.tick()

    def sit(self, n=5):
        self.speed = 0.0
        for _ in range(n):
            self.tick()

    def go(self, metres, *, in_pit=False, speed=None):
        """Drive on `metres`: on track at the lap's own speeds (times `pace`), or at `speed`."""
        self.in_pit, self.garage = in_pit, False
        done = 0.0
        while done < metres:
            v = speed if speed is not None else self.speed_at(self.m) * self.pace
            done += v / 3.6 * self.dt
            self.move(v)

    def to(self, m, **kw):
        """Drive on to the place `m` of the lap."""
        self.go((m - self.m) % self.length, **kw)

    def leave_garage(self, exit_m=100.0):
        """Out of the garage, down the pit lane across the line, and on to the track at `exit_m`."""
        self.sit(3)
        self.to(exit_m, in_pit=True, speed=60.0)
        self.in_pit = False

    def laps_on_track(self, n=1, **kw):
        """Drive on track until the line has been crossed `n` more times."""
        for _ in range(n):
            self.go(self.length - self.m + 1.0, **kw)

    def to_garage(self):
        """Esc: the car is put back in its garage."""
        self.in_pit, self.garage, self.speed, self.m = True, True, 0.0, self.length - 150.0
        self.sit(3)

    def texts(self, kind=None):
        return [r["text"] for r in self.said if kind is None or r["kind"] == kind]

    def warm_up(self):
        self.leave_garage()
        self.laps_on_track(4)
        return self


def true_time(speed_at, from_m, to_m, length=LENGTH, pace=1.0):
    """How long the made-up lap really takes from one place to another."""
    dist, t, m = (to_m - from_m) % length, 0.0, from_m
    while dist > 0:
        step = min(1.0, dist)
        t += step / (speed_at(m % length) * pace / 3.6)
        m, dist = m + step, dist - step
    return t


# -- the small pure parts --------------------------------------------------------------------------------

class ClassGroupTests(unittest.TestCase):
    def test_gt_cars(self):
        for cls in ("LMGT3", "GTE", "gt3", "LMGTE", "GT4"):
            self.assertEqual(class_group(cls), "gt", cls)

    def test_prototypes(self):
        for cls in ("Hypercar", "LMP2", "LMP3", "LMP2_ELMS", "LMP2 (ELMS)", "LMH", "LMDh", "GTP", "Prototype"):
            self.assertEqual(class_group(cls), "proto", cls)

    def test_unknown_is_no_group(self):
        for cls in (None, "", "Unknown", "?", 7, "Touring"):
            self.assertIsNone(class_group(cls), cls)


class CornerLineTests(unittest.TestCase):
    def setUp(self):
        self.c = layout()["c"]

    def test_class_tips_come_first_then_the_tips_for_any_car(self):
        self.assertEqual(corner_lines(self.c[0], "gt"),
                         ["First Corner. Trail the brake in.", "First Corner. Brake at the 100 board.",
                          "First Corner. Late apex."])
        self.assertEqual(corner_lines(self.c[0], "proto")[0], "First Corner. Brake at the bridge.")

    def test_unknown_class_hears_only_the_tips_for_any_car(self):
        self.assertEqual(corner_lines(self.c[0], None),
                         ["First Corner. Brake at the 100 board.", "First Corner. Late apex."])

    def test_the_short_name_is_said_not_the_long_one(self):
        self.assertNotIn("old one", " ".join(corner_lines(self.c[0], "gt")))

    def test_no_name_is_turn_n(self):
        self.assertEqual(corner_lines(self.c[1], "gt"), ["Turn 2. Lift, no brake."])

    def test_no_tip_is_only_named(self):
        self.assertEqual(corner_lines(self.c[2], "gt"), ["Turn 3, left."])
        self.assertEqual(corner_lines({"n": "9", "dir": "R-L", "tips": {}}, None), ["Turn 9, right then left."])
        self.assertEqual(corner_lines({"n": "9", "dir": "chicane"}, None), ["Turn 9, chicane."])
        self.assertEqual(corner_lines({"n": "6", "dir": "", "tips": {"all": []}}, None), ["Turn 6."])
        self.assertEqual(corner_lines({"n": "12", "say": "Les Combes", "dir": "R"}, None), ["Les Combes, right."])

    def test_no_number_and_no_name(self):
        self.assertEqual(corner_lines({"n": "", "say": None, "dir": "kink"}, None), ["Kink."])
        self.assertEqual(corner_lines({"n": "?", "say": None, "dir": ""}, None), [])
        self.assertEqual(corner_lines({"n": None, "dir": "kink", "tips": {"all": ["Flat."]}}, None), ["Flat."])

    def test_odd_numbers_and_a_tip_without_its_full_stop(self):
        self.assertEqual(corner_lines({"n": "8A", "dir": "L", "tips": {"all": ["Stay in"]}}, "gt"), ["Turn 8A. Stay in."])
        self.assertEqual(corner_lines({"n": 4, "dir": "L"}, None), ["Turn 4, left."])

    def test_bad_data_says_nothing(self):
        for c in (None, {}, {"tips": "x"}, {"n": ["1"], "tips": {"all": [None, 3, " "]}}):
            self.assertEqual(corner_lines(c, "gt"), [])

    # The voice takes plain letters and a few marks only (voice.plain) and puts a space for the rest,
    # with no pause: so the line said has its accents off and its ";" and "?" as pauses she can make.
    def test_an_accented_name_keeps_its_letters_when_said(self):
        for name, heard in (("Portim\u00e3o", "Portimao"), ("Paul Fr\u00e8re", "Paul Frere")):
            c = {"n": "10", "name": name, "say": name, "dir": "R", "tips": {"all": ["Long fast right"]}}
            self.assertEqual(corner_lines(c, None), [f"{heard}. Long fast right."])
            self.assertEqual(corner_lines(dict(c, tips={}), None), [f"{heard}, right."])
            self.assertEqual(trackguide.corner_label(c), name)          # the name itself is not changed
            self.assertEqual(trackguide.corner_tips(c, None), ["Long fast right"])

    def test_the_two_halves_of_a_tip_keep_their_pause(self):
        for tip, heard in (("Tight hairpin; brake from the far left.", "Tight hairpin, brake from the far left."),
                           ("Running wide? Cut left over the last kerb.", "Running wide. Cut left over the last kerb."),
                           ("Heavy braking ;grip drops", "Heavy braking, grip drops."),
                           ("Late apex!", "Late apex."), ("Flat?", "Flat."),
                           ("Don\u2019t lift \u2013 flat", "Don't lift - flat.")):
            line = corner_lines({"n": "8", "dir": "L", "tips": {"all": [tip]}}, None)[0]
            self.assertEqual(line, f"Turn 8. {heard}")
            self.assertEqual(voice.plain(line), line)                   # nothing in it for the voice to drop
        # The tip on the screen is as it is written.
        self.assertEqual(trackguide.corner_tips({"tips": {"all": ["Tight hairpin; brake late."]}}, None),
                         ["Tight hairpin; brake late."])

    def test_a_place_in_figures_is_said_in_words(self):
        c = {"n": "13", "name": "13th Corner", "say": "13th Corner", "dir": "R",
             "tips": {"all": ["Like the 2nd corner, brake at the 100 board"]}}
        self.assertEqual(corner_lines(c, None), ["Thirteenth Corner. Like the second corner, brake at the 100 board."])
        self.assertEqual(voice.spoken(voice.plain(corner_lines(c, None)[0])),
                         "Thirteenth Corner. Like the second corner, brake at the one hundred board.")
        self.assertEqual(corner_lines(dict(c, tips={}), None), ["Thirteenth Corner, right."])
        self.assertEqual([trackguide.ordinal_words(n) for n in (1, 2, 3, 4, 5, 8, 9, 11, 12, 13, 20, 21, 22, 30, 43,
                                                                100, 101)],
                         ["first", "second", "third", "fourth", "fifth", "eighth", "ninth", "eleventh", "twelfth",
                          "thirteenth", "twentieth", "twenty-first", "twenty-second", "thirtieth", "forty-third",
                          "one hundredth", "one hundred and first"])
        # A number with a letter that is not a place is left to the voice ("Turn 10a", "100R", "GT3").
        for text in ("Turn 10a, left.", "100R. Flat in a GT3.", "Turn 8A. Stay in.", "Brake at the 150 board."):
            self.assertEqual(trackguide.said(text), text)

    def test_said_never_raises_and_changes_no_plain_line(self):
        for text in ("", " ", "Turn 6, left.", "First Corner. Brake at the 100 board.", "It's 2-wide: 50% throttle."):
            self.assertEqual(trackguide.said(text), text.strip())
        for odd in (None, 7, 3.5, ["x"], "0th", "\u00e9;?"):
            self.assertIsInstance(trackguide.said(odd), str)

    def test_the_warm_up_in_words(self):
        self.assertEqual([warmup_label(n) for n in range(6)],
                         ["Out lap", "Lap 1 of 3", "Lap 2 of 3", "Lap 3 of 3", "Done", "Done"])


class GuideLineTests(unittest.TestCase):
    def test_it_is_its_words_with_the_fields_the_voice_needs(self):
        line = GuideLine("Turn 1. Brake late.", until={"at": 3.5, "track": True}, stale_s=0.8)
        self.assertEqual(line, "Turn 1. Brake late.")
        self.assertIsInstance(line, str)
        self.assertEqual((line.text, line.until, line.stale_s, line.tag, line.kind),
                         ("Turn 1. Brake late.", {"at": 3.5, "track": True}, 0.8, "guide", "tip"))
        self.assertIs(line.urgent, False)
        self.assertEqual(line.priority, 0)

    def test_it_also_reads_like_a_dict(self):
        line = GuideLine("Track guide on.", kind="on", stale_s=3.0)
        self.assertEqual(line["text"], "Track guide on.")
        self.assertEqual(line.get("stale_s"), 3.0)
        self.assertIsNone(line.get("nothing"))
        self.assertEqual(dict(**line)["tag"], "guide")
        self.assertEqual(line.as_dict()["kind"], "on")
        self.assertEqual(line[:5], "Track")
        with self.assertRaises(KeyError):
            line["nothing"]

    def test_layout_ok(self):
        self.assertTrue(layout_ok(layout()))
        self.assertFalse(layout_ok(layout(sure="guess")))
        self.assertFalse(layout_ok(layout(len=None)))
        self.assertFalse(layout_ok(layout(len=0)))
        self.assertFalse(layout_ok(layout(c=[{"n": "1", "pos": None}])))
        self.assertFalse(layout_ok(layout(c="x")))
        for bad in (None, [], "x", {}):
            self.assertFalse(layout_ok(bad))


# -- the speed recorder ------------------------------------------------------------------------------

class SpeedRecorderTests(unittest.TestCase):
    def lap(self, rec, speed_at, step=8.0, start=0.0, upto=LENGTH):
        m = start
        while m < upto:
            rec.note(m, speed_at(m))
            m += step

    def test_a_full_lap_is_kept_and_the_pieces_between_readings_are_filled(self):
        rec = SpeedRecorder(LENGTH)
        self.assertEqual(rec.n, 800)
        self.assertIsNone(rec.trace())
        self.lap(rec, profile(), step=17.0)
        self.assertGreater(rec.coverage(), 0.99)
        self.assertTrue(rec.lap_done())
        trace = rec.trace()
        self.assertEqual(len(trace), 800)
        want = trace_of(profile())
        worst = max(abs(a - b) for a, b in zip(trace, want) if a is not None)
        self.assertLess(worst, 12.0)                       # straight lines between readings 17 m apart
        self.assertAlmostEqual(trace[400], TOP, delta=0.1)

    def test_a_part_lap_is_not_kept(self):
        rec = SpeedRecorder(LENGTH)
        self.lap(rec, profile(), start=600.0)              # joined the lap 600 m in
        self.assertFalse(rec.lap_done())
        self.assertIsNone(rec.trace())
        self.lap(rec, profile())                           # the next one is whole
        self.assertTrue(rec.lap_done())

    def test_the_trace_is_the_middle_of_the_last_three_laps(self):
        rec = SpeedRecorder(LENGTH)
        for speed in (100.0, 200.0, 140.0, 160.0):
            self.lap(rec, lambda m, v=speed: v, step=5.0, start=2.5)     # one reading in every piece
            self.assertTrue(rec.lap_done())
        self.assertEqual(len(rec.laps), 3)                 # the 100 lap is forgotten
        self.assertEqual(set(rec.trace()), {160.0})

    def test_the_lap_in_progress_can_be_dropped(self):
        rec = SpeedRecorder(LENGTH)
        self.lap(rec, profile(), upto=3000.0)
        rec.drop_lap()                                     # into the pits
        self.assertEqual(rec.coverage(), 0.0)
        self.lap(rec, profile(), start=300.0)
        self.assertFalse(rec.lap_done())                   # the out-lap from 300 m is under 95%: not whole
        self.lap(rec, profile())
        self.assertTrue(rec.lap_done())

    def test_a_stop_on_track_or_going_backwards_spoils_the_lap(self):
        rec = SpeedRecorder(LENGTH)
        self.lap(rec, lambda m: 5.0 if 1000 <= m < 1010 else 200.0)
        self.assertFalse(rec.lap_done())
        rec = SpeedRecorder(LENGTH)
        self.lap(rec, profile(), upto=2000.0)
        rec.note(1900.0, 60.0)                             # a spin, and back down the road
        self.lap(rec, profile(), start=1900.0)
        self.assertFalse(rec.lap_done())

    def test_the_lap_joins_across_the_line(self):
        rec = SpeedRecorder(LENGTH)
        self.lap(rec, lambda m: 200.0, step=13.0)
        rec.lap_done()
        self.lap(rec, lambda m: 200.0, step=13.0, start=7.0)   # the first reading of the lap is 7 m in
        self.assertEqual(rec.coverage(), 1.0)

    def test_a_jump_is_not_joined_up(self):
        rec = SpeedRecorder(LENGTH)
        rec.note(100.0, 200.0)
        rec.note(900.0, 200.0)
        self.assertEqual(rec._filled, 2)

    def test_bad_readings_and_a_lap_of_no_length_are_safe(self):
        rec = SpeedRecorder(LENGTH)
        for dist, speed in ((float("nan"), 100.0), (100.0, float("nan")), (None, 100.0), (100.0, None),
                            (100.0, -5.0), ("x", 100.0), (True, 100.0)):
            rec.note(dist, speed)
        self.assertEqual(rec.coverage(), 0.0)
        for length in (0, -1, None, float("nan"), float("inf"), "x"):
            rec = SpeedRecorder(length)
            rec.note(10.0, 100.0)
            self.assertEqual(rec.coverage(), 0.0)
            self.assertFalse(rec.lap_done())
            self.assertIsNone(rec.trace())
            rec.drop_lap()

    def test_a_long_lap_is_capped(self):
        self.assertEqual(SpeedRecorder(13624.0).n, 2725)
        self.assertLessEqual(SpeedRecorder(500000.0).n, trackguide.MAX_BINS)


# -- the slow-down finder ------------------------------------------------------------------------------

class SlowdownTests(unittest.TestCase):
    def test_each_corner_is_found_with_its_braking_point(self):
        found = find_slowdowns(trace_of(profile()), 5.0)
        self.assertEqual(len(found), len(SLOW))
        self.assertEqual(found, sorted(found, key=lambda s: s["min_m"]))
        for pos, low in SLOW:
            s = near(found, pos)
            self.assertIsNotNone(s, pos)
            self.assertAlmostEqual(s["min_kph"], low, delta=6.0)
            self.assertAlmostEqual(s["top_kph"], TOP, delta=1.0)
            # Braking starts 150 m before the slowest point: the braking point is the last place
            # still within 2% of the top speed, a few metres into it.
            self.assertGreaterEqual(s["brake_m"], pos - 150.0 - 15.0)
            self.assertLessEqual(s["brake_m"], pos - 150.0 + 25.0)
            self.assertGreater(s["drop_kph"], 100.0)

    def test_a_lift_is_not_a_corner(self):
        lift = profile(SLOW + [(2300.0, 242.0)])            # 8 km/h off on the straight: 3%
        found = find_slowdowns(trace_of(lift), 5.0)
        self.assertEqual(len(found), len(SLOW))
        self.assertIsNone(near(found, 2300.0, tol=100.0))

    def test_a_small_slow_down_needs_both_the_speed_and_the_share(self):
        # 14 km/h off 250 is over 12 km/h but under 6%: not a corner. 20 km/h off is one.
        self.assertIsNone(near(find_slowdowns(trace_of(profile(SLOW + [(2300.0, 236.0)])), 5.0), 2300.0, tol=100.0))
        self.assertIsNotNone(near(find_slowdowns(trace_of(profile(SLOW + [(2300.0, 225.0)])), 5.0), 2300.0, tol=20.0))
        # 9 km/h off 100 is 9% but under 12 km/h: not a corner.
        slow = profile([(2000.0, 91.0)], top=100.0)
        self.assertEqual(find_slowdowns(trace_of(slow), 5.0), [])

    def test_a_slow_down_across_the_line_is_found_whole(self):
        for pos in (30.0, 0.0, 3990.0, 100.0):
            with self.subTest(pos=pos):
                found = find_slowdowns(trace_of(profile([(pos, 90.0), (2000.0, 120.0)])), 5.0)
                self.assertEqual(len(found), 2)
                s = near(found, pos)
                self.assertIsNotNone(s)
                brake = (pos - 150.0) % LENGTH
                d = (s["brake_m"] - brake + LENGTH / 2) % LENGTH - LENGTH / 2
                self.assertTrue(-15.0 <= d <= 25.0, (s, brake))
                self.assertAlmostEqual(s["top_kph"], TOP, delta=1.0)

    def test_a_chicane_is_two_slow_downs_close_together(self):
        chicane = profile([(1000.0, 90.0), (1090.0, 85.0), (3000.0, 120.0)])
        found = find_slowdowns(trace_of(chicane), 5.0)
        self.assertEqual(len(found), 3)
        first, second = near(found, 1000.0), near(found, 1090.0)
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertIsNot(first, second)
        self.assertAlmostEqual(first["brake_m"], 855.0, delta=20.0)
        self.assertTrue(1000.0 < second["brake_m"] < 1090.0, second)      # between the two
        self.assertLess(second["top_kph"], 150.0)

    def test_two_dips_with_no_real_rise_between_are_one_slow_down(self):
        one = profile([(1000.0, 90.0), (1012.0, 86.0)])
        found = find_slowdowns(trace_of(one), 5.0)
        self.assertEqual(len(found), 1)
        self.assertAlmostEqual(found[0]["min_m"], 1010.0, delta=15.0)

    def test_a_rough_trace_gives_the_same_corners(self):
        rough = [v + 2.5 * math.sin(i * 1.7) + 1.5 * math.sin(i * 0.37) for i, v in enumerate(trace_of(profile()))]
        found = find_slowdowns(rough, 5.0)
        self.assertEqual(len(found), len(SLOW))
        for pos, _ in SLOW:
            s = near(found, pos, tol=20.0)
            self.assertIsNotNone(s, pos)
            self.assertAlmostEqual(s["brake_m"], pos - 150.0, delta=30.0)

    def test_holes_in_the_trace_are_joined_up(self):
        trace = trace_of(profile())
        for i in list(range(100, 108)) + list(range(312, 324)) + list(range(600, 640)) + [0, 1, 799]:
            trace[i] = None
        found = find_slowdowns(trace, 5.0)
        self.assertEqual(len(found), len(SLOW))
        for pos, _ in SLOW:
            self.assertIsNotNone(near(found, pos, tol=25.0), pos)

    def test_nothing_to_read_gives_nothing(self):
        for trace in (None, [], [100.0] * 4, "x", [None] * 800, [200.0] * 800, [float("nan")] * 800):
            self.assertEqual(find_slowdowns(trace, 5.0), [], trace if not isinstance(trace, list) else len(trace))
        thin = [None] * 800
        thin[::3] = [200.0] * len(thin[::3])                # under half known
        self.assertEqual(find_slowdowns(thin, 5.0), [])
        for bin_m in (0, -5.0, None, float("nan")):
            self.assertEqual(find_slowdowns(trace_of(profile()), bin_m), [])

    def test_the_lap_time_table(self):
        times = lap_times([180.0] * 800, 5.0)
        self.assertAlmostEqual(times[-1], 80.0, places=6)
        self.assertAlmostEqual(travel_s(times, 5.0, 100.0, 500.0), 10.0, places=6)
        self.assertAlmostEqual(travel_s(times, 5.0, 3900.0, 500.0), 10.0, places=6)      # across the line
        self.assertEqual(travel_s(times, 5.0, 100.0, 0.0), 0.0)
        real = lap_times(trace_of(profile()), 5.0)
        self.assertAlmostEqual(travel_s(real, 5.0, 300.0, 400.0), true_time(profile(), 300.0, 700.0), delta=0.15)
        for bad in ((None, 5.0, 0.0, 10.0), ([0.0], 5.0, 0.0, 10.0), (times, 0, 0.0, 10.0),
                    (times, 5.0, float("nan"), 10.0), (times, 5.0, 0.0, -1.0), (times, 5.0, 0.0, None)):
            self.assertIsNone(travel_s(*bad))
        self.assertIsNone(lap_times(None, 5.0))
        self.assertIsNone(lap_times([None] * 800, 5.0))


# -- the line-up ---------------------------------------------------------------------------------------

def slowdowns(corners=SLOW, **kw):
    return find_slowdowns(trace_of(profile(corners, **kw)), 5.0)


def row(fit, n, lay):
    """The line-up's row for corner number `n`."""
    i = next(i for i, c in enumerate(lay["c"]) if c["n"] == n)
    return next(r for r in fit["corners"] if r["i"] == i)


class LineUpTests(unittest.TestCase):
    def check(self, fit, lay, length=LENGTH, tol=12.0, scale=1.0):
        """Corners 1, 2, 3, 5 and 6 sit on their slow-downs, with the braking point before them."""
        self.assertTrue(fit["ok"], fit)
        for n, (pos, _) in zip("12356", SLOW):
            r = row(fit, n, lay)
            self.assertTrue(r["matched"], n)
            self.assertAlmostEqual(r["pos_m"], pos * scale, delta=tol)
            ahead = (r["pos_m"] - r["at_m"]) % length
            self.assertTrue(100.0 * scale <= ahead <= 170.0 * scale, (n, r))

    def test_a_shifted_start_line(self):
        for offset in (180.0, -300.0, 0.0, 395.0, -395.0, 77.0):
            with self.subTest(offset=offset):
                lay = layout(offset=offset)
                fit = line_up(lay["c"], lay["len"], LENGTH, slowdowns())
                self.check(fit, lay)
                self.assertAlmostEqual(fit["shift_m"], offset, delta=10.0)
                self.assertEqual((fit["key_matched"], fit["key_total"]), (4, 4))
                self.assertEqual(fit["matched"], 5)
                self.assertLess(fit["median_err_m"], 10.0)

    def test_the_rows_are_in_lap_order_and_leave_out_corners_with_no_place(self):
        lay = layout()
        fit = line_up(lay["c"], lay["len"], LENGTH, slowdowns())
        self.assertEqual([lay["c"][r["i"]]["n"] for r in fit["corners"]], list("1234567"))
        self.assertEqual([r["pos_m"] for r in fit["corners"]], sorted(r["pos_m"] for r in fit["corners"]))

    def test_a_scaled_length(self):
        # The game's lap is 3.3% shorter than the research's (as Sebring's is).
        game = LENGTH * 0.967
        lay = layout(offset=120.0)
        found = find_slowdowns(trace_of(profile([(p * 0.967, low) for p, low in SLOW], length=game), length=game), game / 773)
        fit = line_up(lay["c"], lay["len"], game, found)
        self.check(fit, lay, length=game, scale=0.967, tol=15.0)
        self.assertAlmostEqual(fit["scale"], 0.967, places=6)
        self.assertAlmostEqual(fit["shift_m"], 120.0 * 0.967, delta=10.0)

    def test_a_corner_with_no_slow_down_keeps_its_shifted_research_place(self):
        lay = layout()
        fit = line_up(lay["c"], lay["len"], LENGTH, slowdowns())
        for n, pos in (("4", 2300.0), ("7", 3850.0)):
            r = row(fit, n, lay)
            self.assertFalse(r["matched"])
            self.assertAlmostEqual(r["pos_m"], pos, delta=10.0)
            self.assertEqual(r["at_m"], r["pos_m"])

    def test_missing_slow_downs_still_line_up_with_enough_key_corners(self):
        # The driver went flat through corner 2 and never slowed for corner 6: 3 of 4 key corners.
        lay = layout()
        fit = line_up(lay["c"], lay["len"], LENGTH, slowdowns([SLOW[0], SLOW[2], SLOW[3]]))
        self.assertTrue(fit["ok"])
        self.assertEqual((fit["key_matched"], fit["key_total"], fit["matched"]), (3, 4, 3))
        self.assertFalse(row(fit, "6", lay)["matched"])
        self.assertAlmostEqual(row(fit, "6", lay)["pos_m"], 3500.0, delta=10.0)
        self.assertAlmostEqual(row(fit, "5", lay)["pos_m"], 2800.0, delta=10.0)

    def test_too_few_key_corners_is_not_accepted(self):
        lay = layout()
        fit = line_up(lay["c"], lay["len"], LENGTH, slowdowns([SLOW[0], SLOW[1], SLOW[2]]))     # 2 of 4 key
        self.assertFalse(fit["ok"])
        self.assertEqual((fit["key_matched"], fit["key_total"]), (2, 4))
        self.assertFalse(line_up(lay["c"], lay["len"], LENGTH, [])["ok"])

    def test_another_circuit_is_not_accepted(self):
        lay = layout()
        other = slowdowns([(900.0, 100.0), (2050.0, 90.0), (3180.0, 120.0)])
        self.assertFalse(line_up(lay["c"], lay["len"], LENGTH, other)["ok"])

    def test_an_extra_slow_down_from_a_mistake_is_left_out(self):
        lay = layout()
        fit = line_up(lay["c"], lay["len"], LENGTH, slowdowns(SLOW + [(2050.0, 150.0)]))        # a lift on the straight
        self.check(fit, lay)
        self.assertEqual(fit["matched"], 5)
        self.assertAlmostEqual(fit["shift_m"], OFFSET, delta=10.0)

    def test_research_places_a_little_out_still_line_up(self):
        lay = layout()
        for c, out in zip(lay["c"], (60, -50, 40, 0, -70, 30, 0, 0)):
            if c["pos"] is not None:
                c["pos"] = (c["pos"] + out) % 4000
        fit = line_up(lay["c"], lay["len"], LENGTH, slowdowns())
        self.check(fit, lay)                                   # each corner takes its slow-down's own place

    def test_corners_either_side_of_the_line(self):
        # A corner 40 m after the game's line and one 60 m before it; the research's line is 180 m on.
        spots = [(40.0, 90.0), (1500.0, 100.0), (2600.0, 110.0), (3940.0, 120.0)]
        c = [{"n": str(k + 1), "dir": "R", "pos": round((p - 180.0) % 4000), "key": True, "tips": {"all": []}}
             for k, (p, _) in enumerate(spots)]
        c.sort(key=lambda r: r["pos"])
        fit = line_up(c, 4000, LENGTH, slowdowns(spots))
        self.assertTrue(fit["ok"])
        self.assertEqual(fit["matched"], 4)
        got = sorted(r["pos_m"] for r in fit["corners"])
        for want, have in zip(sorted(p for p, _ in spots), got):
            self.assertAlmostEqual(have, want, delta=12.0)
        first = next(r for r in fit["corners"] if abs(r["pos_m"] - 40.0) < 12.0)
        self.assertGreater(first["at_m"], 3800.0)              # its braking point is before the line

    def test_a_chicane_of_two_corners_takes_the_two_slow_downs_in_order(self):
        spots = [(1000.0, 90.0), (1090.0, 85.0), (2200.0, 100.0), (3000.0, 120.0)]
        c = [{"n": str(k + 1), "dir": "R", "pos": round(p - 100.0), "key": k != 1, "tips": {"all": []}}
             for k, (p, _) in enumerate(spots)]
        fit = line_up(c, 4000, LENGTH, slowdowns(spots))
        self.assertTrue(fit["ok"])
        one, two = fit["corners"][0], fit["corners"][1]
        self.assertEqual((one["i"], two["i"]), (0, 1))
        self.assertTrue(one["matched"] and two["matched"])
        self.assertAlmostEqual(one["pos_m"], 1000.0, delta=12.0)
        self.assertAlmostEqual(two["pos_m"], 1090.0, delta=12.0)
        self.assertLess(one["at_m"], 900.0)
        self.assertTrue(1000.0 < two["at_m"] < 1090.0)

    def test_a_chicane_named_once_takes_one_of_the_two_slow_downs(self):
        spots = [(1000.0, 90.0), (1090.0, 85.0), (2200.0, 100.0), (3000.0, 120.0)]
        c = [{"n": "1", "dir": "chicane", "pos": 900, "key": True}, {"n": "2", "dir": "R", "pos": 2100, "key": True},
             {"n": "3", "dir": "L", "pos": 2900, "key": True}]
        fit = line_up(c, 4000, LENGTH, slowdowns(spots))
        self.assertTrue(fit["ok"])
        self.assertEqual(fit["matched"], 3)
        self.assertAlmostEqual(fit["corners"][0]["pos_m"], 1000.0, delta=12.0)
        self.assertLess(fit["corners"][0]["at_m"], 900.0)

    def test_pairs_never_cross(self):
        # Two corners and two slow-downs where the nearest-first choice would cross them over.
        pairs = trackguide._pairs([(0.0, "a"), (10.0, "b")], [(9.0, 0), (11.0, 1)], 4000.0, 120.0)
        self.assertEqual({k: v[0] for k, v in pairs.items()}, {"a": 0, "b": 1})
        self.assertEqual(trackguide._pairs([], [(9.0, 0)], 4000.0, 120.0), {})
        self.assertEqual(trackguide._pairs([(5.0, "a")], [], 4000.0, 120.0), {})
        self.assertEqual(trackguide._pairs([(5.0, "a")], [(3995.0, 0)], 4000.0, 120.0), {"a": (0, 10.0)})

    def test_no_key_corner_marked_uses_all_of_them(self):
        c = [{"n": str(k + 1), "pos": round(p - 180.0)} for k, (p, _) in enumerate(SLOW)]
        fit = line_up(c, 4000, LENGTH, slowdowns())
        self.assertTrue(fit["ok"])
        self.assertEqual((fit["key_matched"], fit["key_total"]), (5, 5))
        self.assertFalse(line_up(c, 4000, LENGTH, slowdowns(SLOW[:2]))["ok"])

    def test_nothing_to_fit(self):
        lay = layout()
        found = slowdowns()
        for research, game in ((None, LENGTH), (0, LENGTH), (4000, 0), (4000, None), (float("nan"), LENGTH),
                               (4000, float("inf")), ("x", LENGTH)):
            self.assertIsNone(line_up(lay["c"], research, game, found))
        self.assertIsNone(line_up([], 4000, LENGTH, found))
        self.assertIsNone(line_up(None, 4000, LENGTH, found))
        self.assertIsNone(line_up([{"n": "1", "pos": None}, "x", None], 4000, LENGTH, found))
        self.assertFalse(line_up(lay["c"], 4000, LENGTH, None)["ok"])
        self.assertFalse(line_up(lay["c"], 4000, LENGTH, [{"min_m": None}, "x", {}])["ok"])


# -- when the mode works ----------------------------------------------------------------------------------

class EligibilityTests(unittest.TestCase):
    def test_off_is_nothing_at_all(self):
        car = Car(TrackGuide(False, layout=layout()))
        car.warm_up()
        self.assertIsNone(car.st)
        self.assertEqual(car.said, [])
        self.assertEqual(car.tg.lines_to_premake(), ())
        self.assertIsNone(car.tg.last_line())

    def test_the_state_before_the_car_moves(self):
        car = Car()
        car.sit(3)
        self.assertEqual(car.st, {"on": True, "status": "waiting", "reason": None,
                                  "warmup": {"crossings": 0, "label": "Out lap"}, "layout": "Test Circuit",
                                  "next": None, "last": None, "corners": 0})
        self.assertEqual(car.said, [])

    def test_only_le_mans_ultimate(self):
        for game in ("iracing", "sim", None, "LMU", 1):
            with self.subTest(game=game):
                car = Car(game=game)
                car.warm_up()
                self.assertEqual(car.texts(), [DISABLED_WORDS])
                self.assertEqual(car.st["status"], "disabled")
                self.assertEqual(car.st["reason"], trackguide.WHY_GAME)
                self.assertEqual(car.said[0]["tick"], 1)          # said at once

    def test_only_practice_or_a_test_day(self):
        for session in (5, 8, 9, 10, 13, -1, None, True, False, "1", 1.0):
            with self.subTest(session=session):
                car = Car(session=session)
                car.warm_up()
                self.assertEqual(car.texts(), [DISABLED_WORDS])
                self.assertEqual(car.st["status"], "disabled")
                self.assertEqual(car.st["reason"], trackguide.WHY_SESSION)
        for session in (0, 1, 2, 3, 4):
            with self.subTest(session=session):
                car = Car(session=session)
                car.leave_garage()
                self.assertEqual(car.texts(), [OPENING])
                self.assertEqual(car.st["status"], "warmup")

    def test_another_car_on_track_at_the_start(self):
        car = Car()
        car.others = [other_car(2, in_pit=True), other_car(3, in_pit=False)]
        car.warm_up()
        self.assertEqual(car.texts(), [DISABLED_WORDS])
        self.assertEqual(car.st["status"], "disabled")
        self.assertEqual(car.st["reason"], trackguide.WHY_CARS)
        self.assertIsNone(car.st["next"])
        self.assertEqual(car.tg.last_line(), DISABLED_WORDS)
        self.assertEqual(car.st["last"], DISABLED_WORDS)

    def test_other_cars_in_the_pits_or_their_garage_do_not_count(self):
        car = Car()
        car.others = [other_car(2), other_car(3), other_car(4, cls="Hypercar")]
        car.warm_up()
        self.assertEqual(car.st["status"], "guiding")
        self.assertNotIn(DISABLED_WORDS, car.texts())

    def test_another_car_leaving_the_pits_mid_session_disables_it_for_good(self):
        car = Car()
        rival = other_car(2)
        car.others = [rival]
        car.warm_up()
        car.to(1500.0)
        self.assertEqual(car.st["status"], "guiding")
        before = len(car.said)
        rival.in_pit = False                                   # it drives out of the pit lane
        car.to(1540.0)
        self.assertEqual(car.st["status"], "disabled")
        self.assertEqual(car.texts()[before:], [DISABLED_WORDS])
        rival.in_pit = True                                    # and back in: still disabled
        car.laps_on_track(2)
        car.to_garage()
        car.leave_garage()
        car.laps_on_track(5)
        self.assertEqual(car.st["status"], "disabled")
        self.assertEqual(car.texts()[before:], [DISABLED_WORDS])  # said once, and nothing after it
        self.assertEqual(car.tg.lines_to_premake(), ())

    def test_the_players_own_car_is_never_another_car(self):
        car = Car()
        car.leave_garage()
        car.laps_on_track(1)
        self.assertEqual(car.st["status"], "warmup")

    def test_one_bad_reading_of_another_cars_pit_flag_does_not_cost_the_session(self):
        car = Car()
        rival = other_car(2)
        car.others = [rival]
        car.leave_garage()
        for _ in range(3):
            rival.in_pit = False                               # out for two updates, then in again
            car.move(200.0)
            car.move(200.0)
            rival.in_pit = True
            car.move(200.0)
        self.assertEqual(car.st["status"], "warmup")
        rival.in_pit = False                                   # out for good: the third update running
        car.move(200.0)
        car.move(200.0)
        self.assertEqual(car.st["status"], "warmup")
        car.move(200.0)
        self.assertEqual(car.st["status"], "disabled")
        self.assertEqual(car.texts(), [OPENING, DISABLED_WORDS])

    def test_a_car_whose_pit_flag_is_not_known_is_not_on_track(self):
        car = Car()
        rival = other_car(2)
        rival.in_pit = None
        car.others = [rival, SimpleNamespace(id=9)]
        car.leave_garage()
        car.laps_on_track(1)
        self.assertEqual(car.st["status"], "warmup")
        self.assertIsNone(car.tg.fault)

    def test_cars_but_no_player_decides_nothing_about_the_cars(self):
        tg = TrackGuide(True, layout=layout())
        car = Car(tg)
        snap = car.snapshot()
        snap.cars = [other_car(2, in_pit=False)]
        st, lines = tg.update(snap, {})
        self.assertEqual((st["status"], lines), ("waiting", []))
        self.assertIsNone(tg.fault)


# -- the opening call ----------------------------------------------------------------------------------

class OpeningTests(unittest.TestCase):
    def test_it_is_the_drivers_own_words(self):
        self.assertEqual(OPENING, "Out lap and then 3 laps before we start. Warm up slowly. Don't push until the "
                                  "tyres are warm. I'll guide you through the rest of the track after lap 3.")
        self.assertEqual(OPENING_NO_DATA, "Out lap and then 3 laps before we start. Warm up slowly. Don't push until "
                                          "the tyres are warm. No track guide for this layout yet.")
        self.assertEqual(DISABLED_WORDS, "Track Guide Mode disabled.")
        self.assertEqual(ON_WORDS, "Track guide on.")

    def test_it_is_said_as_the_car_starts_to_move_away(self):
        car = Car()
        car.sit(20)
        self.assertEqual(car.said, [])
        car.in_pit, car.garage = True, True
        car.move(3.0)                                          # creeping: not yet
        self.assertEqual(car.said, [])
        car.move(12.0)
        self.assertEqual(car.texts(), [OPENING])
        line = car.said[0]["line"]
        self.assertEqual((line.kind, line.tag, line.until), ("opening", "guide", None))
        self.assertGreaterEqual(line.stale_s, 10.0)
        self.assertTrue(car.said[0]["in_pit"])                 # well before the pit exit
        car.leave_garage()
        car.laps_on_track(1)
        self.assertEqual(car.texts("opening"), [OPENING])      # once a run
        self.assertEqual(car.tg.last_line(), OPENING)
        self.assertEqual(car.st["last"], OPENING)

    def test_not_at_the_garage_screen(self):
        car = Car()
        car.extra["in_realtime"] = False
        car.sit(5)
        car.in_pit = True
        car.move(20.0)                                         # the AI moving the car, the driver at the monitor
        self.assertEqual(car.said, [])
        car.extra["in_realtime"] = True
        car.extra["player_control"] = "ai"
        car.move(20.0)
        self.assertEqual(car.said, [])
        car.extra["player_control"] = "player"
        car.move(20.0)
        self.assertEqual(car.texts(), [OPENING])

    def test_at_once_when_the_app_starts_with_the_car_on_track(self):
        car = Car()
        car.in_pit, car.garage, car.m = False, False, 2000.0
        car.move(200.0)
        self.assertEqual(car.texts(), [OPENING])
        self.assertEqual(car.st["status"], "warmup")
        self.assertEqual(car.st["warmup"], {"crossings": 0, "label": "Out lap"})

    def test_a_layout_with_no_data(self):
        cases = {"no layout": None, "a guess": layout(sure="guess"), "no length": layout(len=None),
                 "no places": layout(c=[{"n": "1", "pos": None, "tips": {"all": ["x"]}}])}
        for name, lay in cases.items():
            with self.subTest(name):
                car = Car(TrackGuide(True, lookup=lambda track, length, lay=lay: lay))
                car.sit(3)
                self.assertEqual(car.st["status"], "no_data")
                self.assertEqual(car.st["reason"], NO_DATA_WORDS)
                car.leave_garage()
                self.assertEqual(car.texts(), [OPENING_NO_DATA])
                car.laps_on_track(5)
                self.assertEqual(car.texts(), [OPENING_NO_DATA])          # no "Track guide on.", no tips
                self.assertEqual(car.st["status"], "no_data")
                self.assertEqual(car.st["warmup"]["crossings"], 4)
                self.assertIsNone(car.st["next"])
                self.assertIsNone(car.tg.fault)
                self.assertEqual(car.tg.lines_to_premake(), (OPENING_NO_DATA, DISABLED_WORDS))

    def test_the_lookup_is_asked_once_with_the_games_name_and_length(self):
        asked = []

        def lookup(track, length):
            asked.append((track, length))
            return layout()

        car = Car(TrackGuide(True, lookup=lookup))
        car.leave_garage()
        car.laps_on_track(1)
        self.assertEqual(asked, [("Test Circuit", LENGTH)])
        self.assertEqual(car.st["layout"], "Test Circuit")
        self.assertEqual(car.texts(), [OPENING])

    def test_a_lookup_that_fails_is_no_data_not_a_fault(self):
        def lookup(track, length):
            raise OSError("no file")

        car = Car(TrackGuide(True, lookup=lookup))
        car.leave_garage()
        self.assertEqual(car.texts(), [OPENING_NO_DATA])
        self.assertIsNone(car.tg.fault)
        self.assertIsNone(car.st["layout"])

    def test_the_layout_can_be_given_under_the_specs_name(self):
        self.assertEqual(Car(TrackGuide(True, data=layout())).warm_up().st["status"], "guiding")
        self.assertEqual(Car(TrackGuide(True, data=lambda track, length: layout())).warm_up().st["status"], "guiding")


# -- the count of crossings ------------------------------------------------------------------------------

class CrossingTests(unittest.TestCase):
    def test_the_out_lap_and_three_laps_then_the_guide(self):
        car = Car()
        car.leave_garage()
        seen = []
        for _ in range(4):
            seen.append((car.st["status"], dict(car.st["warmup"])))
            car.laps_on_track(1)
        self.assertEqual(seen, [("warmup", {"crossings": 0, "label": "Out lap"}),
                                ("warmup", {"crossings": 1, "label": "Lap 1 of 3"}),
                                ("warmup", {"crossings": 2, "label": "Lap 2 of 3"}),
                                ("warmup", {"crossings": 3, "label": "Lap 3 of 3"})])
        self.assertEqual(car.st["status"], "guiding")
        self.assertEqual(car.st["warmup"], {"crossings": 4, "label": "Done"})
        self.assertEqual(car.texts(), [OPENING, ON_WORDS])
        on = car.said[1]
        self.assertEqual(on["crossings"], 4)
        self.assertLess(on["m"], 10.0)                         # as the car crosses the line
        self.assertEqual(on["line"].kind, "on")
        self.assertEqual(on["line"].until, {"track": True})
        car.laps_on_track(3)
        self.assertEqual(car.st["warmup"], {"crossings": 4, "label": "Done"})
        self.assertEqual(car.texts("on"), [ON_WORDS])          # once

    def test_the_line_crossed_in_the_pit_lane_is_not_a_crossing(self):
        car = Car()
        car.sit(3)
        car.to(100.0, in_pit=True, speed=60.0)                 # out of the garage and over the line in the lane
        self.assertEqual(car.laps, 1)                          # the game counted a lap there
        car.in_pit = False
        car.to(2000.0)
        self.assertEqual(car.st["warmup"]["crossings"], 0)
        car.laps_on_track(1)
        self.assertEqual(car.st["warmup"]["crossings"], 1)

    def test_the_games_lap_number_is_not_trusted(self):
        car = Car()
        car.game_laps = False                                  # the game never counts a lap
        car.warm_up()
        self.assertEqual(car.laps, 0)
        self.assertEqual(car.st["status"], "guiding")
        car = Car()
        car.leave_garage()
        car.to(2000.0)
        car.laps += 7                                          # a lap count that jumps in the middle of the lap
        car.to(2500.0)
        self.assertEqual(car.st["warmup"]["crossings"], 0)

    def test_the_lap_number_and_the_place_changing_on_different_updates_count_once(self):
        for lap_first in (True, False):
            with self.subTest(lap_first=lap_first):
                car = Car()
                car.leave_garage()
                car.to(3990.0)
                car.game_laps = False
                if lap_first:
                    car.laps += 1                              # the count goes up just before the line...
                    car.move(200.0)
                    car.go(20.0)                               # ...and the place wraps after it
                else:
                    car.go(20.0)
                    car.laps += 1
                    car.move(200.0)
                car.to(500.0)
                self.assertEqual(car.st["warmup"]["crossings"], 1)

    def test_a_pit_exit_that_joins_before_the_line(self):
        car = Car()
        car.sit(3)
        car.go(100.0, in_pit=True, speed=60.0)                 # the lane ends 50 m before the line
        car.in_pit = False
        car.to(300.0)
        self.assertEqual(car.st["warmup"]["crossings"], 0)     # that was not the end of the out-lap
        car.laps_on_track(1)
        self.assertEqual(car.st["warmup"]["crossings"], 1)

    def test_a_pit_stop_driven_into_keeps_the_count(self):
        car = Car()
        car.leave_garage()
        car.laps_on_track(2)
        self.assertEqual(car.st["warmup"]["crossings"], 2)
        car.to(3900.0)
        car.to(3950.0, in_pit=True, speed=60.0)                # into the pit lane at the limiter
        self.assertEqual(car.st["warmup"]["crossings"], 2)
        car.garage = True                                      # standing at its own box
        car.sit(50)
        car.to(100.0, in_pit=True, speed=60.0)                 # out again, over the line in the lane
        car.in_pit = False
        car.to(2000.0)
        self.assertEqual(car.st["warmup"]["crossings"], 2)     # not reset, and the lane's line not counted
        self.assertEqual(car.st["status"], "warmup")
        self.assertEqual(car.texts(), [OPENING])               # no second opening call
        car.laps_on_track(2)
        self.assertEqual(car.st["status"], "guiding")

    def test_laps_with_the_ai_driving_are_not_counted(self):
        car = Car()
        car.leave_garage()
        car.laps_on_track(1)
        car.extra["player_control"] = "ai"
        car.laps_on_track(4)
        self.assertEqual(car.st["warmup"]["crossings"], 1)
        self.assertEqual(car.texts(), [OPENING])
        car.extra["player_control"] = "player"
        car.laps_on_track(3)
        self.assertEqual(car.st["status"], "guiding")


# -- back to the garage ---------------------------------------------------------------------------------

class GarageTests(unittest.TestCase):
    def test_esc_on_track_starts_the_warm_up_again(self):
        car = Car()
        car.leave_garage()
        car.laps_on_track(2)
        car.to(1500.0)
        car.to_garage()
        self.assertEqual(car.st["status"], "waiting")
        self.assertEqual(car.st["warmup"], {"crossings": 0, "label": "Out lap"})
        self.assertEqual(car.texts(), [OPENING])
        car.leave_garage()
        self.assertEqual(car.texts(), [OPENING, OPENING])      # the opening call again
        car.laps_on_track(3)
        self.assertEqual(car.st["status"], "warmup")
        self.assertEqual(car.st["warmup"]["crossings"], 3)
        car.laps_on_track(1)
        self.assertEqual(car.st["status"], "guiding")
        self.assertEqual(car.texts(), [OPENING, OPENING, ON_WORDS])

    def test_put_in_the_pits_standing_still_without_the_garage_flag(self):
        car = Car()
        car.leave_garage()
        car.laps_on_track(2)
        car.to(1500.0)
        car.in_pit, car.speed, car.m = True, 0.0, car.length - 150.0     # the flag never comes on
        car.sit(3)
        self.assertEqual(car.st["status"], "waiting")
        self.assertEqual(car.st["warmup"]["crossings"], 0)

    def test_the_garage_screen_after_a_stop_driven_into(self):
        car = Car()
        car.leave_garage()
        car.laps_on_track(2)
        car.to(3900.0)
        car.to(3950.0, in_pit=True, speed=60.0)
        car.garage = True
        car.sit(10)
        self.assertEqual(car.st["warmup"]["crossings"], 2)     # a stop so far
        car.extra["in_realtime"] = False                       # Esc at the box
        car.sit(3)
        self.assertEqual(car.st["status"], "waiting")
        self.assertEqual(car.st["warmup"]["crossings"], 0)
        car.extra["in_realtime"] = True
        car.leave_garage()
        self.assertEqual(car.texts(), [OPENING, OPENING])

    def test_esc_while_guiding_then_the_guide_comes_back_after_a_new_warm_up(self):
        car = Car().warm_up()
        car.laps_on_track(1)
        self.assertTrue(car.texts("tip"))
        car.to(900.0)
        car.to_garage()
        self.assertEqual(car.st["status"], "waiting")
        self.assertIsNone(car.st["next"])
        mark = len(car.said)
        car.leave_garage()
        car.laps_on_track(3)
        car.to(3900.0)
        self.assertEqual(car.texts()[mark:], [OPENING])        # no tip during the new warm-up
        car.laps_on_track(2)
        self.assertEqual(car.texts()[mark:mark + 2], [OPENING, ON_WORDS])
        self.assertTrue(car.texts("tip")[-1])
        self.assertGreater(len(car.said), mark + 4)            # and the tips are back


# -- the corner guide ---------------------------------------------------------------------------------

class GuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.car = Car().warm_up()
        cls.car.laps_on_track(4)                               # four guided laps
        cls.tips = [r for r in cls.car.said if r["kind"] == "tip"]

    def lap_tips(self, lap):
        """The tips said on guided lap `lap` (1 = the first), by the place they were said."""
        first = next(r for r in self.car.said if r["kind"] == "on")["laps"]
        return [r["text"] for r in self.tips if r["laps"] == first + lap - 1]

    def test_nothing_but_the_opening_call_during_the_warm_up(self):
        kinds = [r["kind"] for r in self.car.said]
        self.assertEqual(kinds[:2], ["opening", "on"])
        self.assertTrue(all(k == "tip" for k in kinds[2:]))
        self.assertTrue(all(r["crossings"] == 4 for r in self.tips))

    def test_each_corner_gets_its_line_in_lap_order(self):
        self.assertEqual(self.lap_tips(1), ["First Corner. Trail the brake in.", "Turn 2. Lift, no brake.",
                                            "Turn 3, left.", "Turn 4. Flat, stay left.", "Hairpin. Brake early.",
                                            "Turn 6. Use all the kerb."])

    def test_a_flat_kink_with_no_tip_and_a_corner_with_no_place_are_never_spoken(self):
        said = " ".join(r["text"] for r in self.car.said)
        self.assertNotIn("Turn 7", said)
        self.assertNotIn("Ghost", said)
        self.assertNotIn("Never said", said)

    def test_the_tips_rotate_lap_by_lap(self):
        firsts = [self.lap_tips(n)[0] for n in (1, 2, 3, 4)]
        self.assertEqual(firsts, ["First Corner. Trail the brake in.", "First Corner. Brake at the 100 board.",
                                  "First Corner. Late apex.", "First Corner. Trail the brake in."])
        hairpin = [next(t for t in self.lap_tips(n) if t.startswith("Hairpin")) for n in (1, 2, 3, 4)]
        self.assertEqual(hairpin, ["Hairpin. Brake early.", "Hairpin. Patient on the power."] * 2)
        for n in (1, 2, 3, 4):                                 # one line a lap for each corner
            self.assertEqual(len(self.lap_tips(n)), 6)
            self.assertIn("Turn 3, left.", self.lap_tips(n))

    def test_no_tip_starts_too_late_or_too_early(self):
        places = {r["i"]: r for r in self.car.tg._places}
        lay = layout()
        self.assertGreater(len(self.tips), 20)
        for r in self.tips:
            i = next(i for i, c in enumerate(lay["c"]) if r["text"] in corner_lines(c, "gt"))
            dur = speech_s(r["text"])
            left = true_time(self.car.speed_at, r["m"], places[i]["at_m"])
            # It ends at least 1.5 s before the braking point (dropped if it could not end 1 s before),
            # and starts no earlier than the margin for a quicker driver and one update allow.
            self.assertGreaterEqual(left, dur + END_BEFORE_S, r["text"])
            self.assertLessEqual(left, (dur + END_BEFORE_S + START_SLACK_S) / trackguide.PACE_MARGIN + 0.25, r["text"])

    def test_the_braking_points_are_the_drivers_own(self):
        places = {layout()["c"][r["i"]]["n"]: r for r in self.car.tg._places}
        for n, (pos, _) in zip("12356", SLOW):
            self.assertTrue(places[n]["matched"])
            self.assertAlmostEqual(places[n]["at_m"], pos - 150.0, delta=25.0)
            self.assertAlmostEqual(places[n]["pos_m"], pos, delta=12.0)
        self.assertFalse(places["4"]["matched"])
        self.assertEqual(self.car.st["corners"], 7)

    def test_each_tip_can_be_dropped_by_the_voice_when_late(self):
        for r in self.tips:
            line = r["line"]
            self.assertEqual((line.kind, line.tag, line.urgent, line.priority), ("tip", "guide", False, 0))
            self.assertTrue(trackguide.MIN_STALE_S <= line.stale_s <= 1.0, line.stale_s)
            self.assertIs(line.until["track"], True)
            # "at" is in the voice's own count (the lap in progress plus the share of it done): after
            # where the car is now, and no further on than it goes in the wait allowed.
            self.assertGreater(line.until["at"], r["moment"])
            self.assertLessEqual(line.until["at"], r["moment"] + 1.05 * r["speed"] / 3.6 / LENGTH + 1e-4)

    def test_never_two_lines_in_one_update(self):
        ticks = [r["tick"] for r in self.car.said]
        self.assertEqual(len(ticks), len(set(ticks)))

    def test_the_voice_is_never_given_a_tip_while_the_last_line_is_still_being_said(self):
        rows = [r for r in self.car.said if r["kind"] in ("on", "tip")]
        for a, b in zip(rows, rows[1:]):
            self.assertGreaterEqual(b["t"] - a["t"], speech_s(a["text"]) + GAP_S - 0.11, (a["text"], b["text"]))

    def test_the_state_for_the_screens(self):
        car = Car().warm_up()
        car.to(200.0)
        st = car.st
        self.assertEqual(st["status"], "guiding")
        self.assertIsNone(st["reason"])
        self.assertEqual(st["layout"], "Test Circuit")
        self.assertEqual(st["corners"], 7)
        nxt = st["next"]
        self.assertEqual((nxt["n"], nxt["name"], nxt["dir"], nxt["tip"]),
                         ("1", "First Corner (the old one)", "right", "Trail the brake in."))
        self.assertAlmostEqual(nxt["dist_m"], 400, delta=15)
        self.assertEqual(st["last"], car.tg.last_line())
        self.assertEqual(st["last"], "First Corner. Trail the brake in.")
        car.to(700.0)
        self.assertEqual((car.st["next"]["n"], car.st["next"]["name"], car.st["next"]["dir"]), ("2", None, "left"))
        car.to(1750.0)
        self.assertEqual((car.st["next"]["n"], car.st["next"]["dir"], car.st["next"]["tip"]),
                         ("4", "kink", "Flat, stay left."))
        car.to(3600.0)
        self.assertEqual((car.st["next"]["n"], car.st["next"]["tip"]), ("7", None))
        car.to(3900.0)
        self.assertEqual(car.st["next"]["n"], "1")              # the next lap's first corner...
        self.assertEqual(car.st["next"]["tip"], "Brake at the 100 board.")      # ...with the next lap's tip
        import json
        json.dumps(car.st)                                     # it goes to the pages as it is

    def test_prototypes_and_unknown_classes_hear_their_own_tips(self):
        proto = Car(cls="Hypercar").warm_up()
        proto.to(1000.0)
        self.assertEqual(proto.texts("tip")[0], "First Corner. Brake at the bridge.")
        unknown = Car(cls="Unknown").warm_up()
        unknown.to(1000.0)
        self.assertEqual(unknown.texts("tip")[0], "First Corner. Brake at the 100 board.")

    def test_a_slow_warm_up_then_pushing_is_still_told_in_time(self):
        car = Car()
        car.pace = 0.8                                         # "Warm up slowly."
        car.warm_up()
        car.pace = 1.0
        car.laps_on_track(2)
        tips = [r for r in car.said if r["kind"] == "tip"]
        self.assertEqual(len(tips), 12)
        places = {r["i"]: r for r in car.tg._places}
        lay = layout()
        for r in tips:
            i = next(i for i, c in enumerate(lay["c"]) if r["text"] in corner_lines(c, "gt"))
            left = true_time(car.speed_at, r["m"], places[i]["at_m"])
            self.assertGreaterEqual(left, speech_s(r["text"]) + LATEST_END_S - 0.05, r["text"])

    def test_a_faster_or_slower_driver_is_still_told_in_time(self):
        for pace in (1.1, 0.85):
            with self.subTest(pace=pace):
                car = Car().warm_up()
                car.pace = pace                                # the warm-up was learnt at the lap's own pace
                mark = len(car.said)
                car.laps_on_track(2)
                tips = [r for r in car.said[mark:] if r["kind"] == "tip"]
                self.assertGreaterEqual(len(tips), 10)
                places = {r["i"]: r for r in car.tg._places}
                lay = layout()
                for r in tips:
                    i = next(i for i, c in enumerate(lay["c"]) if r["text"] in corner_lines(c, "gt"))
                    left = true_time(car.speed_at, r["m"], places[i]["at_m"], pace=pace)
                    self.assertGreaterEqual(left, speech_s(r["text"]) + LATEST_END_S - 0.05, (pace, r["text"]))

    def test_a_tip_that_would_be_late_is_dropped_not_said(self):
        car = Car().warm_up()
        car.laps_on_track(1)
        car.to(3900.0)
        mark = len(car.said)
        # A slow run to within 120 m of the first braking point, then flat out: under 2 s to it.
        car.go(430.0, speed=25.0)
        self.assertEqual(car.said[mark:], [])                  # nothing to a car that slow
        car.go(300.0, speed=250.0)
        self.assertEqual([r["text"] for r in car.said[mark:] if r["text"].startswith("First")], [])
        car.to(1000.0)
        self.assertTrue(any(r["text"].startswith("Turn 2") for r in car.said[mark:]))   # the next one is said


class CloseCornerTests(unittest.TestCase):
    """A flat kink with a tip 100 m before a corner's braking point: the two lines cannot both fit."""

    def run_laps(self, kink_key, corner_key):
        slow = [(1250.0, 90.0), (2400.0, 100.0), (3300.0, 110.0)]
        lay = {"key": "T/T", "title": "Close", "len": 4000, "sure": "ok", "c": [
            {"n": "1", "dir": "kink", "pos": 1000, "key": kink_key, "tips": {"all": ["Flat, keep it to the left."]}},
            {"n": "2", "dir": "R", "pos": 1250, "key": corner_key,
             "tips": {"all": ["Brake at the second marker board, late apex."]}},
            {"n": "3", "dir": "L", "pos": 2400, "key": True, "tips": {"all": ["Brake early."]}},
            {"n": "4", "dir": "L", "pos": 3300, "key": True, "tips": {"all": ["Wide in."]}},
        ]}
        car = Car(speed_at=profile(slow), lay=lay).warm_up()
        car.laps_on_track(2)
        return [r["text"] for r in car.said if r["kind"] == "tip"]

    def test_the_key_corner_wins(self):
        tips = self.run_laps(kink_key=False, corner_key=True)
        self.assertEqual(sum(t.startswith("Turn 2.") for t in tips), 2)
        self.assertEqual(sum(t.startswith("Turn 1.") for t in tips), 0)
        self.assertEqual(sum(t.startswith("Turn 3.") for t in tips), 2)

    def test_else_the_earlier_one(self):
        for keys in ((False, False), (True, True), (True, False)):
            with self.subTest(keys=keys):
                tips = self.run_laps(*keys)
                self.assertEqual(sum(t.startswith("Turn 1.") for t in tips), 2)
                self.assertEqual(sum(t.startswith("Turn 2.") for t in tips), 0)

    def test_corners_far_enough_apart_are_both_said(self):
        slow = [(1900.0, 90.0), (3300.0, 110.0), (600.0, 100.0)]
        lay = {"key": "T/T", "title": "Apart", "len": 4000, "sure": "ok", "c": [
            {"n": "1", "dir": "L", "pos": 600, "key": True, "tips": {"all": ["Brake early."]}},
            {"n": "2", "dir": "kink", "pos": 1200, "key": False, "tips": {"all": ["Flat, keep it to the left."]}},
            {"n": "3", "dir": "R", "pos": 1900, "key": True, "tips": {"all": ["Brake at the second marker board."]}},
            {"n": "4", "dir": "L", "pos": 3300, "key": True, "tips": {"all": ["Wide in."]}},
        ]}
        car = Car(speed_at=profile(slow), lay=lay).warm_up()
        car.laps_on_track(1)
        tips = [r["text"] for r in car.said if r["kind"] == "tip"]
        self.assertEqual([t.split(".")[0] for t in tips], ["Turn 1", "Turn 2", "Turn 3", "Turn 4"])


class QuietTests(unittest.TestCase):
    def test_no_tips_in_the_pit_lane(self):
        car = Car().warm_up()
        car.laps_on_track(1)
        car.to(3300.0)
        mark = len(car.said)
        # Down a long pit lane past the last corner and the first one's braking point, and a stop.
        car.to(3950.0, in_pit=True, speed=60.0)
        car.garage = True
        car.sit(30)
        self.assertEqual(car.st["status"], "guiding")
        self.assertIsNone(car.st["next"])
        car.to(700.0, in_pit=True, speed=60.0)
        self.assertEqual(car.said[mark:], [])
        car.in_pit = False
        car.laps_on_track(1)
        after = [r for r in car.said[mark:]]
        self.assertTrue(after)
        self.assertTrue(all(r["kind"] == "tip" and not r["in_pit"] for r in after))      # no opening, no "on" again
        self.assertEqual(car.st["warmup"]["crossings"], 4)

    def test_no_tips_at_the_monitor_or_with_the_ai_driving(self):
        for key, value, back in (("in_realtime", False, True), ("player_control", "ai", "player")):
            with self.subTest(key):
                car = Car().warm_up()
                car.to(100.0)
                car.extra[key] = value
                mark = len(car.said)
                car.to(3000.0)
                self.assertEqual(car.said[mark:], [])
                self.assertIsNone(car.st["next"])
                car.extra[key] = back
                car.to(3900.0)
                self.assertEqual([r["text"] for r in car.said[mark:]], ["Turn 6. Use all the kerb."])

    def test_no_tips_while_the_track_is_still_being_learnt(self):
        # The layout's corners are another circuit's: no shift puts 3 of its 4 key corners on a slow-down.
        lay = layout()
        for c, pos, key in zip(lay["c"], (0, 250, 500, 750, 2000, 2100, 2200, None),
                               (True, False, True, False, True, True, False, False)):
            c["pos"], c["key"] = pos, key
        car = Car(lay=lay).warm_up()
        car.laps_on_track(2)
        self.assertEqual(car.texts(), [OPENING])
        self.assertEqual(car.st["status"], "learning")
        self.assertEqual(car.st["corners"], 0)
        self.assertIsNone(car.st["next"])

    def test_the_guide_comes_on_later_once_the_laps_line_up(self):
        car = Car()
        car.leave_garage()
        flat = lambda m: 200.0                                 # three laps with no braking at all
        real, car.speed_at = car.speed_at, flat
        car.laps_on_track(4)
        self.assertEqual(car.st["status"], "learning")
        self.assertEqual(car.texts(), [OPENING])
        car.speed_at = real
        car.laps_on_track(1)                                   # still two of the last three laps flat
        self.assertEqual(car.st["status"], "learning")
        car.laps_on_track(1)
        self.assertEqual(car.st["status"], "guiding")
        self.assertEqual(car.texts()[:2], [OPENING, ON_WORDS])
        self.assertLess(car.said[1]["m"], 10.0)                # said at the line

    def test_the_lines_to_make_ahead(self):
        tg = TrackGuide(True, layout=layout())
        any_car = tg.lines_to_premake()
        self.assertEqual(any_car[:3], (OPENING, ON_WORDS, DISABLED_WORDS))
        self.assertEqual(any_car[3], "First Corner. Brake at the 100 board.")     # class not known yet
        car = Car(tg)
        car.sit(2)
        self.assertEqual(tg.lines_to_premake(), (
            OPENING, ON_WORDS, DISABLED_WORDS,
            "First Corner. Trail the brake in.", "Turn 2. Lift, no brake.", "Turn 3, left.",
            "Turn 4. Flat, stay left.", "Hairpin. Brake early.", "Turn 6. Use all the kerb.", "Turn 7, kink.",
            "First Corner. Brake at the 100 board.", "Hairpin. Patient on the power.",
            "First Corner. Late apex."))
        self.assertEqual(tg.lines_to_premake(5), tg.lines_to_premake()[:5])
        self.assertEqual(tg.lines_to_premake(0), ())
        self.assertEqual(tg.lines_to_premake(), tg.lines_to_premake())
        car = Car().warm_up()
        car.laps_on_track(3)
        made = set(car.tg.lines_to_premake())
        self.assertTrue(all(r["text"] in made for r in car.said))                 # everything said was made ahead


# -- nothing may ever raise ------------------------------------------------------------------------------

class DefensiveTests(unittest.TestCase):
    def guide(self):
        return TrackGuide(True, layout=layout())

    def test_no_snapshot_and_no_state(self):
        tg = self.guide()
        for snap, state in ((None, None), (None, {}), (object(), None), (SimpleNamespace(), "x"), ("x", 3)):
            st, lines = tg.update(snap, state)
            self.assertIsInstance(st, dict)
            self.assertEqual(lines, [d for d in lines if isinstance(d, GuideLine)])
        self.assertIsNone(tg.fault)

    def test_no_player_and_no_cars(self):
        tg = self.guide()
        car = Car(tg)
        for cars, pid in (([], 1), (None, 1), ([None], 1), ("x", 1), ([other_car(2)], 1), ([other_car(2)], None)):
            snap = car.snapshot()
            snap.cars, snap.player_id = cars, pid
            st, lines = tg.update(snap, car.state())
            self.assertEqual((st["status"], lines), ("waiting", []))
        self.assertIsNone(tg.fault)

    def test_a_player_who_goes_missing_mid_lap_and_comes_back(self):
        car = Car().warm_up()
        car.to(1000.0)
        snap = car.snapshot()
        snap.cars = []
        for _ in range(5):
            st, lines = car.tg.update(snap, {})
            self.assertEqual(lines, [])
            self.assertIsNone(st["next"])
        car.laps_on_track(2)
        self.assertEqual(car.st["status"], "guiding")
        self.assertIsNone(car.tg.fault)

    def test_bad_numbers_never_raise(self):
        nan = float("nan")
        for field, values in (("lap_frac", (nan, None, -0.5, 7.0, "x", True)),
                              ("speed_kph", (nan, None, -30.0, float("inf"), "x")),
                              ("laps", (None, nan, 2.5, "x", True)),
                              ("in_pit", (None, 0, "yes")),
                              ("pit_detail", (None, "x", [], {"garage": "yes"})),
                              ("cls", (None, 7, ""))):
            for value in values:
                with self.subTest(field=field, value=value):
                    car = Car().warm_up()
                    car.to(300.0)
                    real = car.snapshot

                    def broken(real=real, field=field, value=value):
                        snap = real()
                        setattr(snap.cars[0], field, value)
                        return snap

                    car.snapshot = broken
                    car.go(600.0)
                    car.snapshot = real
                    car.laps_on_track(2)
                    self.assertIsNone(car.tg.fault)
                    self.assertIsInstance(car.st, dict)

    def test_a_track_of_no_length_or_no_name(self):
        for field, values in (("track_length_m", (0, 0.0, -5.0, None, float("nan"), float("inf"), "x")),
                              ("track_name", (None, "", 7)),
                              ("elapsed_s", (None, float("nan"), "x")),
                              ("extra", (None, "x", []))):
            for value in values:
                with self.subTest(field=field, value=value):
                    asked = []
                    car = Car(TrackGuide(True, lookup=lambda t, n: asked.append((t, n)) or layout()))
                    real = car.snapshot

                    def broken(real=real, field=field, value=value):
                        snap = real()
                        setattr(snap, field, value)
                        return snap

                    car.snapshot = broken
                    car.leave_garage()
                    car.laps_on_track(2)
                    self.assertIsNone(car.tg.fault)
                    self.assertIsInstance(car.st, dict)
                    if field in ("track_length_m", "track_name"):
                        self.assertEqual(asked, [])            # nothing to look a layout up by
                        self.assertEqual(car.st["status"], "no_data")
                        self.assertEqual(car.texts(), [OPENING_NO_DATA])
                    if field == "extra":
                        self.assertEqual(car.st["status"], "disabled")    # no game named: not Le Mans Ultimate

    def test_a_snapshot_with_fields_missing(self):
        tg = self.guide()
        bare = SimpleNamespace(extra={"game": "lmu", "session": 1}, cars=[SimpleNamespace(id=1)], player_id=1)
        for _ in range(3):
            st, lines = tg.update(bare, {})
            self.assertEqual((st["status"], lines), ("waiting", []))
        moving = SimpleNamespace(extra={"game": "lmu", "session": 1}, player_id=1, track_name="X",
                                 cars=[SimpleNamespace(id=1, in_pit=False, speed_kph=100.0, lap_frac=0.5)])
        st, lines = tg.update(moving, None)
        self.assertEqual([str(d) for d in lines], [OPENING])
        self.assertIsNone(tg.fault)

    def test_layouts_full_of_rubbish(self):
        rubbish = [
            {"sure": "ok", "len": 4000, "c": [{"n": "1", "pos": 420, "key": "yes", "tips": ["x"]}, None, "x", 4]},
            {"sure": "ok", "len": 4000, "c": [{"pos": 420}, {"pos": 920, "tips": {"all": "x", "gt": [None, 5]}},
                                               {"pos": 1520, "n": None, "say": 5, "dir": 9, "name": 7},
                                               {"pos": 2620}, {"pos": 3320}, {"pos": float("nan")}, {"pos": "x"}]},
            {"sure": "ok", "len": "long", "c": [{"pos": 5}]},
            {"sure": "ok", "len": 4000, "c": {"pos": 5}},
            {"sure": "ok", "len": 4000, "title": 9, "key": None, "c": [{"n": "1", "pos": 420, "tips": {"all": ["A."]}}]},
            [], "x", 7,
        ]
        for lay in rubbish:
            with self.subTest(lay=str(lay)[:60]):
                car = Car(TrackGuide(True, lookup=lambda t, n, lay=lay: lay))
                car.warm_up()
                car.laps_on_track(2)
                self.assertIsNone(car.tg.fault)
                self.assertIsInstance(car.st, dict)
                self.assertIsInstance(car.tg.lines_to_premake(), tuple)
                for r in car.said:
                    self.assertTrue(r["text"].strip())

    def test_a_fault_inside_is_kept_and_the_loop_goes_on(self):
        car = Car()
        car.sit(2)
        before = car.st

        def boom(*a, **k):
            raise RuntimeError("made up")

        car.tg._publish = boom
        st, lines = car.tg.update(car.snapshot(), car.state())
        self.assertEqual((st, lines), (before, []))
        self.assertIn("RuntimeError", car.tg.fault)

    def test_the_clock_going_back_or_standing_still(self):
        car = Car().warm_up()
        car.t -= 500.0                                         # a clock that jumps back
        car.laps_on_track(2)
        self.assertIsNone(car.tg.fault)
        self.assertGreater(len(car.texts("tip")), 6)
        car = Car().warm_up()
        car.t = float("nan")                                   # no clock at all: it counts its own updates
        car.laps_on_track(2)
        self.assertIsNone(car.tg.fault)
        self.assertGreater(len(car.texts("tip")), 6)

    def test_a_different_update_rate(self):
        for dt in (0.2, 0.05):
            with self.subTest(dt=dt):
                car = Car(dt=dt).warm_up()
                car.laps_on_track(2)
                tips = [r for r in car.said if r["kind"] == "tip"]
                self.assertEqual(len(tips), 12)
                places = {r["i"]: r for r in car.tg._places}
                lay = layout()
                for r in tips:
                    i = next(i for i, c in enumerate(lay["c"]) if r["text"] in corner_lines(c, "gt"))
                    left = true_time(car.speed_at, r["m"], places[i]["at_m"])
                    self.assertGreaterEqual(left, speech_s(r["text"]) + LATEST_END_S - 0.05)

    def test_the_module_does_no_input_or_output(self):
        src = (Path(trackguide.__file__)).read_text(encoding="utf-8")
        for word in ("open(", "import os", "import json", "socket", "urllib", "pathlib", "print(", "time.time"):
            self.assertNotIn(word, src, word)
        self.assertFalse(math.isnan(speech_s("one two three")))
        self.assertAlmostEqual(speech_s("one two three four five six seven eight nine ten eleven twelve thirteen"), 5.0)

    def test_a_line_is_timed_by_the_words_she_says(self):
        # A figure is said in words ("150" is "one hundred and fifty"): the line is that much longer,
        # and a tip timed on the written words would end that much nearer the braking point.
        line = "Prima Variante. Brake at the 150 board or just after."
        self.assertEqual(len(line.split()), 10)
        self.assertEqual(voice.spoken(voice.plain(line)),
                         "Prima Variante. Brake at the one hundred and fifty board or just after.")
        self.assertAlmostEqual(speech_s(line), 13 / trackguide.WORDS_PER_S)
        self.assertAlmostEqual(speech_s("The Hairpin. Slow to just under 31 mph."), 8 / trackguide.WORDS_PER_S)
        self.assertAlmostEqual(speech_s(GuideLine(line)), 13 / trackguide.WORDS_PER_S)
        # With no figure in it: the written words, as before.
        for plain_line in (ON_WORDS, DISABLED_WORDS, "Turn 6, left.", "Les Combes. Late apex."):
            self.assertAlmostEqual(speech_s(plain_line), len(plain_line.split()) / trackguide.WORDS_PER_S)
        self.assertEqual(speech_s(""), 0.0)


# -- nasty cases -----------------------------------------------------------------------------------------

class WholeLapTests(unittest.TestCase):
    """Every kept lap is whole, so the middle value of the laps is never taken over fewer of them."""

    def lap(self, rec, speed_at, start, step=13.0):
        m = start
        while m < LENGTH:
            rec.note(m, speed_at(m))
            m += step
        return m - LENGTH                                      # where the next lap's first reading falls

    def test_a_kept_lap_has_no_empty_piece(self):
        rec = SpeedRecorder(LENGTH)
        start, filled = 0.0, []
        for _ in range(3):                                     # readings 13 m apart: a piece by the line is missed
            start = self.lap(rec, profile(), start)
            filled.append(rec.coverage())
            self.assertTrue(rec.lap_done())
        self.assertLess(min(filled), 1.0)
        for lap in rec.laps:
            self.assertNotIn(None, lap)
        self.assertNotIn(None, rec.trace())

    def test_one_slow_lap_of_three_is_not_a_slow_down_at_the_line(self):
        # With a piece by the line missing from one quick lap, the middle value there would be half
        # way between the other quick lap and the slow one: a slow-down that no lap had.
        rec = SpeedRecorder(LENGTH)
        start = 0.0
        for pace in (1.0, 1.0, 0.3):
            start = self.lap(rec, lambda m, pace=pace: profile()(m) * pace, start)
            self.assertTrue(rec.lap_done())
        trace = rec.trace()
        self.assertAlmostEqual(min(trace[-4:] + trace[:4]), TOP, delta=1.0)
        found = find_slowdowns(trace, rec.bin_m)
        self.assertEqual(len(found), len(SLOW))
        self.assertIsNone(near(found, 0.0, tol=150.0))

    def test_the_end_of_the_lap_before_is_not_carried_into_the_next(self):
        rec = SpeedRecorder(LENGTH)
        self.lap(rec, lambda m: 200.0, 0.0)                    # its last reading is 9 m before the line
        rec.lap_done()
        rec.note(4.0, 90.0)                                    # the next lap's first, joined on over the line
        self.assertIsNone(rec._cur[-1])                        # the piece before the line is not this lap's
        self.assertEqual(rec._cur[0], 90.0)
        self.assertEqual(rec.coverage(), 1 / rec.n)


class NastyTests(unittest.TestCase):
    def test_the_first_update_with_the_car_mid_lap_at_speed(self):
        # Seen first in the last tenth of the lap, the line a little further on does not end an out-lap.
        for m, crossings in ((2000.0, 4), (50.0, 4), (450.0, 4), (3900.0, 3), (3990.0, 3)):
            with self.subTest(m=m):
                car = Car()
                car.in_pit, car.garage, car.m = False, False, m
                car.move(200.0)
                self.assertEqual(car.texts(), [OPENING])
                self.assertEqual(car.said[0]["tick"], 1)       # at once
                self.assertEqual(car.st["warmup"], {"crossings": 0, "label": "Out lap"})
                car.laps_on_track(4)
                self.assertEqual(car.st["warmup"]["crossings"], crossings)
                self.assertEqual(car.texts("opening"), [OPENING])

    def test_the_app_starting_with_the_car_in_the_pit_lane_or_stopped_on_track(self):
        car = Car()
        car.in_pit, car.garage, car.m = True, False, 3900.0
        car.move(60.0)                                         # driving down the pit lane
        self.assertEqual(car.texts(), [OPENING])
        car = Car()
        car.in_pit, car.garage, car.m = True, False, 3900.0
        car.sit(5)                                             # standing in the pit lane: not yet
        self.assertEqual(car.said, [])
        car = Car()
        car.in_pit, car.garage, car.m = False, False, 2000.0
        car.sit(2)                                             # stopped out on the track: at once
        self.assertEqual(car.texts(), [OPENING])

    def test_the_place_jumping_about_at_the_line_is_one_crossing(self):
        for laps_too in (False, True):
            with self.subTest(laps_too=laps_too):
                car = Car()
                car.leave_garage()
                car.to(3990.0)
                car.game_laps = False
                was = car.laps
                for _ in range(6):                             # over the line and back, six times
                    car.m, car.speed, car.laps = 3998.0, 200.0, was
                    car.tick()
                    car.m, car.laps = 2.0, (was + 1 if laps_too else was)
                    car.tick()
                self.assertEqual(car.st["warmup"]["crossings"], 1)
                car.game_laps = True
                car.laps_on_track(1)
                self.assertEqual(car.st["warmup"]["crossings"], 2)

    def test_the_games_lap_number_going_back_or_flickering(self):
        car = Car()
        car.leave_garage()
        car.laps_on_track(1)
        car.game_laps = False
        car.to(2000.0)
        car.laps = 0                                           # it goes back...
        car.to(2100.0)
        car.laps = 9                                           # ...and jumps on, in the middle of the lap
        car.to(3700.0)
        self.assertEqual(car.st["warmup"]["crossings"], 1)
        for _ in range(5):                                     # 10, 9, 10, 9 ... in the last tenth of the lap
            car.laps = 10
            car.move(200.0)
            car.laps = 9
            car.move(200.0)
        car.to(500.0)
        self.assertEqual(car.st["warmup"]["crossings"], 2)     # the one line, once
        self.assertIsNone(car.tg.fault)

    def test_a_spin_on_track_is_not_the_garage_and_not_a_lap(self):
        car = Car().warm_up()
        car.to(1500.0)
        mark, last = len(car.said), car.tg._rec.laps[-1]
        for k in range(100):                                   # ten seconds nearly still, creeping back and on
            car.speed, car.m = 1.0, 1500.0 + (k % 2) * 0.5
            car.tick()
        self.assertEqual(car.said[mark:], [])
        self.assertEqual((car.st["status"], car.st["warmup"]["crossings"]), ("guiding", 4))
        car.laps_on_track(1)
        self.assertIs(car.tg._rec.laps[-1], last)              # the lap with the spin in it is not learnt from
        self.assertEqual(car.texts("opening"), [OPENING])
        self.assertEqual(car.texts("on"), [ON_WORDS])

    def test_a_spin_at_a_corner_does_not_skip_its_next_tip(self):
        car = Car().warm_up()
        place = next(r for r in car.tg._places if r["c"]["n"] == "1")
        car.to(place["pos_m"] - 5.0)
        for k in range(40):                                    # back and forth over the corner's slowest point
            car.speed, car.m = 2.0, place["pos_m"] + (3.0 if k % 2 else -3.0)
            car.tick()
        car.laps_on_track(1)
        car.to(1000.0)
        self.assertEqual([t for t in car.texts("tip") if t.startswith("First Corner")],
                         ["First Corner. Trail the brake in.", "First Corner. Brake at the 100 board."])

    def test_rolling_back_over_the_line_and_on_again_is_no_crossing(self):
        for m in (200.0, 700.0):                               # before and after a tenth of the lap
            with self.subTest(m=m):
                car = Car()
                car.leave_garage()
                car.laps_on_track(1)
                car.to(m)
                at = car.m
                while at > -100.0:                             # backwards over the line, to 100 m before it
                    at -= 2.0
                    car.m, car.speed = at % LENGTH, 20.0
                    car.tick()
                car.to(450.0)
                self.assertEqual(car.st["warmup"]["crossings"], 1)
                car.laps_on_track(1)
                self.assertEqual(car.st["warmup"]["crossings"], 2)

    def test_put_back_in_the_garage_from_the_middle_of_the_lap(self):
        cases = {"the flag, standing": dict(garage=True, speed=0.0),
                 "the flag, the speed not yet down": dict(garage=True, speed=150.0),
                 "no flag, standing": dict(garage=False, speed=0.0),
                 "the garage screen, the speed not yet down": dict(garage=False, speed=150.0, screen=True)}
        for name, how in cases.items():
            with self.subTest(name):
                car = Car()
                car.leave_garage()
                car.laps_on_track(2)
                car.to(2000.0)
                car.in_pit, car.garage, car.speed = True, how["garage"], how["speed"]     # its place still mid-lap
                if how.get("screen"):
                    car.extra["in_realtime"] = False
                car.tick()
                self.assertEqual(car.texts(), [OPENING])       # and no opening call in that same update
                car.sit(3)
                car.extra.pop("in_realtime", None)
                self.assertEqual(car.st["status"], "waiting")
                self.assertEqual(car.st["warmup"]["crossings"], 0)
                car.m = car.length - 150.0
                car.leave_garage()
                self.assertEqual(car.texts(), [OPENING, OPENING])
                car.laps_on_track(4)
                self.assertEqual(car.st["status"], "guiding")

    def test_the_car_missing_for_an_update_as_it_is_put_back(self):
        car = Car()
        car.leave_garage()
        car.laps_on_track(2)
        car.to(2000.0)
        snap = car.snapshot()
        snap.cars = [other_car(2)]                             # the player's car is not in this one
        car.tg.update(snap, {})
        car.in_pit, car.garage, car.speed, car.m = True, False, 0.0, car.length - 150.0
        car.sit(3)                                             # and then it stands in the pits, no flag
        self.assertEqual(car.st["status"], "waiting")
        self.assertEqual(car.st["warmup"]["crossings"], 0)
        car.leave_garage()
        self.assertEqual(car.texts(), [OPENING, OPENING])

    def test_the_car_missing_for_an_update_on_track_resets_nothing(self):
        car = Car()
        car.leave_garage()
        car.laps_on_track(1)
        car.to(2000.0)
        snap = car.snapshot()
        snap.cars = []
        for _ in range(3):
            car.tg.update(snap, {})
        car.to(2200.0)
        self.assertEqual((car.st["status"], car.st["warmup"]["crossings"]), ("warmup", 1))
        car.laps_on_track(1)
        self.assertEqual(car.st["warmup"]["crossings"], 2)
        self.assertEqual(car.texts(), [OPENING])

    def test_the_session_changing_under_the_same_guide(self):
        car = Car()
        car.leave_garage()
        car.laps_on_track(2)
        car.session = 2                                        # practice 1 to practice 2: still allowed
        car.laps_on_track(1)
        self.assertEqual((car.st["status"], car.st["warmup"]["crossings"]), ("warmup", 3))
        car.session = 10                                       # a race: disabled, and it stays so
        car.laps_on_track(1)
        self.assertEqual((car.st["status"], car.st["reason"]), ("disabled", trackguide.WHY_SESSION))
        car.session = 1
        car.laps_on_track(2)
        self.assertEqual(car.st["status"], "disabled")
        self.assertEqual(car.texts(), [OPENING, DISABLED_WORDS])

    def test_another_car_out_for_the_first_updates_only(self):
        for n, status in ((1, "guiding"), (2, "guiding"), (3, "disabled")):
            with self.subTest(n=n):
                car = Car()
                rival = other_car(2, in_pit=False)
                car.others = [rival]
                for _ in range(n):
                    car.tick()
                rival.in_pit = True
                car.warm_up()
                self.assertEqual(car.st["status"], status)

    def test_a_lap_a_little_longer_than_the_researchs(self):
        game = LENGTH * 1.006                                  # 0.6% longer: the research places are scaled
        slow = [(pos * 1.006, low) for pos, low in SLOW]
        car = Car(lay=layout(offset=0.0), length=game, speed_at=profile(slow, length=game)).warm_up()
        self.assertEqual(car.st["status"], "guiding")
        self.assertAlmostEqual(car.tg._fit["scale"], 1.006, places=6)
        self.assertEqual(car.tg._fit["matched"], 5)
        self.assertLessEqual(abs(car.tg._fit["shift_m"]), 10.0)
        car.laps_on_track(1)
        self.assertEqual(len(car.texts("tip")), 6)

    def test_the_lap_length_changing_starts_the_learning_again(self):
        car = Car().warm_up()
        car.to(500.0)
        car.length = LENGTH + 1.0
        car.to(900.0)
        self.assertEqual((car.st["status"], car.st["corners"], car.st["next"]), ("learning", 0, None))
        mark = len(car.said)
        car.laps_on_track(1)                                   # a part of a lap: nothing to learn from yet
        self.assertEqual(car.said[mark:], [])
        car.laps_on_track(1)
        self.assertEqual(car.st["status"], "guiding")
        self.assertEqual(car.texts()[mark:], [ON_WORDS])       # said again as the guide comes back
        self.assertIsNone(car.tg.fault)

    def test_one_lap_far_slower_than_the_others_changes_nothing(self):
        car = Car().warm_up()
        places = [(r["i"], r["pos_m"], r["at_m"], r["matched"]) for r in car.tg._places]
        car.pace = 0.4
        car.laps_on_track(1)
        car.pace = 1.0
        self.assertEqual([(r["i"], r["pos_m"], r["at_m"], r["matched"]) for r in car.tg._places], places)
        mark = len(car.said)
        car.laps_on_track(1)
        self.assertEqual(len(car.said) - mark, 6)
        self.assertNotIn("Turn 7", " ".join(car.texts()))      # no slow-down was made up for the kink by the line

    def test_a_rough_speed_feed_still_lines_up(self):
        rng, base = random.Random(7), profile()
        car = Car(speed_at=lambda m: max(20.0, base(m) + rng.uniform(-6.0, 6.0))).warm_up()
        car.laps_on_track(2)
        self.assertEqual(car.st["status"], "guiding")
        self.assertEqual(car.tg._fit["matched"], 5)
        self.assertEqual(len(car.texts("tip")), 12)
        places = {layout()["c"][r["i"]]["n"]: r for r in car.tg._places}
        for n, (pos, _) in zip("12356", SLOW):
            self.assertAlmostEqual(places[n]["pos_m"], pos, delta=20.0)
            self.assertAlmostEqual(places[n]["at_m"], pos - 150.0, delta=30.0)

    def test_two_slow_downs_80_m_apart_with_a_tip_each(self):
        slow = [(600.0, 90.0), (1500.0, 100.0), (1580.0, 100.0), (2800.0, 120.0), (3500.0, 100.0)]
        lay = {"key": "T/T", "title": "Chicane", "len": 4000, "sure": "ok", "c": [
            {"n": "1", "dir": "R", "pos": 600, "key": True, "tips": {"all": ["Brake at the board."]}},
            {"n": "2", "dir": "L", "pos": 1500, "key": True, "tips": {"all": ["Brake hard, first part tight."]}},
            {"n": "3", "dir": "R", "pos": 1580, "key": False, "tips": {"all": ["Second part, hold a tight line out."]}},
            {"n": "4", "dir": "R", "pos": 2800, "key": True, "tips": {"all": ["Brake early."]}},
            {"n": "5", "dir": "L", "pos": 3500, "key": True, "tips": {"all": ["Wide in."]}}]}
        car = Car(speed_at=profile(slow, brake=60.0, accel=60.0), lay=lay).warm_up()
        car.laps_on_track(2)
        self.assertEqual([r["matched"] for r in car.tg._places], [True] * 5)      # both parts are found
        tips = car.texts("tip")
        self.assertEqual(sum(t.startswith("Turn 2.") for t in tips), 2)          # the key one is said...
        self.assertEqual(sum(t.startswith("Turn 3.") for t in tips), 0)          # ...and the other cannot fit
        self.assertEqual(len(tips), 8)
        ticks = [r["tick"] for r in car.said]
        self.assertEqual(len(ticks), len(set(ticks)))

    def test_a_crawl_still_gets_each_tip_once_and_in_time(self):
        car = Car().warm_up()
        mark = len(car.said)
        car.go(LENGTH - 20.0, speed=35.0)                      # a whole lap at 35 km/h
        rows = car.said[mark:]
        self.assertEqual([r["text"] for r in rows],
                         ["First Corner. Trail the brake in.", "Turn 2. Lift, no brake.", "Turn 3, left.",
                          "Turn 4. Flat, stay left.", "Hairpin. Brake early.", "Turn 6. Use all the kerb."])
        places = {r["i"]: r for r in car.tg._places}
        lay = layout()
        for r in rows:
            i = next(i for i, c in enumerate(lay["c"]) if r["text"] in corner_lines(c, "gt"))
            left = ((places[i]["at_m"] - r["m"]) % LENGTH) / (35.0 / 3.6)
            self.assertGreaterEqual(left, speech_s(r["text"]) + END_BEFORE_S)
        mark = len(car.said)
        car.go(1500.0, speed=25.0)                             # slower still: nothing
        self.assertEqual(car.said[mark:], [])

    def test_track_guide_on_and_a_tip_are_never_given_in_one_update(self):
        # A corner that is only named, its braking point two and a half seconds after the line: its
        # line is due just as "Track guide on." is said.
        slow = [(330.0, 90.0), (1700.0, 80.0), (2800.0, 120.0)]
        lay = {"key": "T/T", "title": "Early", "len": 4000, "sure": "ok", "c": [
            {"n": "1", "dir": "R", "pos": 330, "key": True, "tips": {"all": []}},
            {"n": "2", "dir": "L", "pos": 1700, "key": True, "tips": {"all": ["Brake early."]}},
            {"n": "3", "dir": "L", "pos": 2800, "key": True, "tips": {"all": ["Wide in."]}}]}
        car = Car(speed_at=profile(slow), lay=lay).warm_up()
        car.laps_on_track(1)
        car.to(1000.0)
        ticks = [r["tick"] for r in car.said]
        self.assertEqual(len(ticks), len(set(ticks)))
        rows = [r for r in car.said if r["kind"] in ("on", "tip")]
        self.assertEqual(rows[0]["kind"], "on")
        for a, b in zip(rows, rows[1:]):
            self.assertGreaterEqual(b["t"] - a["t"], speech_s(a["text"]) + GAP_S - 0.11, (a["text"], b["text"]))
        self.assertEqual(sum(r["text"] == "Turn 1, right." for r in rows), 1)     # dropped once, said the lap after

    def test_a_corner_beyond_a_braking_zone_is_not_timed_by_the_speed_before_it(self):
        # A hairpin, and 350 m after it a corner with a long line. On the straight before the hairpin
        # the distance over the speed says the second corner is 6 s away; it is nearer 10.
        slow = [(600.0, 70.0), (950.0, 140.0), (1700.0, 80.0), (2800.0, 120.0), (3500.0, 100.0)]
        lay = {"key": "T/T", "title": "Two", "len": 4000, "sure": "ok", "c": [
            {"n": "1", "dir": "R", "pos": 600, "key": True, "tips": {"all": []}},
            {"n": "2", "dir": "L", "pos": 950, "key": True,
             "tips": {"all": ["Short shift, stay left, back to power very early."]}},
            {"n": "3", "dir": "L", "pos": 1700, "key": True, "tips": {"all": ["Brake early."]}},
            {"n": "4", "dir": "R", "pos": 2800, "key": True, "tips": {"all": ["Wide in."]}},
            {"n": "5", "dir": "L", "pos": 3500, "key": True, "tips": {"all": ["Use the kerb."]}}]}
        car = Car(speed_at=profile(slow), lay=lay).warm_up()
        car.laps_on_track(2)
        place = {r["c"]["n"]: r for r in car.tg._places}
        two = [r for r in car.said if r["text"].startswith("Turn 2.")]
        self.assertEqual(len(two), 2)
        for r in two:
            dur = speech_s(r["text"])
            left = true_time(car.speed_at, r["m"], place["2"]["at_m"])
            self.assertGreaterEqual(left, dur + LATEST_END_S)
            self.assertLessEqual(left, (dur + END_BEFORE_S + START_SLACK_S) / trackguide.PACE_MARGIN + 0.25)
            self.assertGreater(r["m"], place["1"]["at_m"])     # not before the car is slowing for the hairpin

    def test_a_very_slow_warm_up_then_a_hard_push(self):
        # The laps learnt from were half as quick again as slow: each line still ends its full 1.5 s
        # before the braking point, since the car is seen to be going quicker than those laps did.
        car = Car()
        car.pace = 0.7                                         # "Warm up slowly."
        car.warm_up()
        car.pace = 1.07
        car.laps_on_track(2)
        tips = [r for r in car.said if r["kind"] == "tip"]
        self.assertGreaterEqual(len(tips), 11)
        places = {r["i"]: r for r in car.tg._places}
        lay = layout()
        for r in tips:
            i = next(i for i, c in enumerate(lay["c"]) if r["text"] in corner_lines(c, "gt"))
            left = true_time(car.speed_at, r["m"], places[i]["at_m"], pace=1.07)
            self.assertGreaterEqual(left, speech_s(r["text"]) + END_BEFORE_S, r["text"])


class _Watched(Car):
    """A made-up car that checks the driver's rules at every update."""

    def __init__(self):
        super().__init__()
        self.owed, self.back, self.gone = True, False, False

    def tick(self):
        was = (self.st or {}).get("warmup", {}).get("crossings", 0)
        lines = super().tick()
        test, st = self.test, self.st
        driven = self.extra.get("in_realtime") is not False and self.extra.get("player_control") != "ai"
        test.assertIsNone(self.tg.fault)
        test.assertLessEqual(len(lines), 1)                    # never two lines in one update
        for line in lines:
            test.assertTrue(driven and not self.gone)
            if line.kind == "tip":                             # only when guiding, on track, at speed
                test.assertEqual(st["status"], "guiding")
                test.assertFalse(self.in_pit)
                test.assertGreaterEqual(self.speed, trackguide.MIN_TIP_KPH)
            elif line.kind == "on":
                test.assertEqual((st["warmup"]["crossings"], self.in_pit), (4, False))
            elif line.kind == "opening":                       # once for each time out of the garage
                test.assertTrue(self.owed)
                self.owed = False
            else:
                test.fail(str(line))
        now = st["warmup"]["crossings"]
        if now < was:
            test.assertTrue(self.back)                         # the count goes down only in the garage
        elif now > was:
            test.assertTrue(now == was + 1 and driven and not self.in_pit)
        self.back = False
        return lines


class RandomRunTests(unittest.TestCase):
    """Made-up sessions of random driving, stops, returns to the garage, spins and bad readings."""

    def run_one(self, seed):
        rng = random.Random(seed)
        car = _Watched()
        car.test = self
        rival = other_car(2)
        car.others = [rival]
        car.sit(3)
        for _ in range(rng.randint(15, 30)):
            a = rng.random()
            if car.in_pit and car.garage:                      # in the garage: out again
                if a < 0.3:                                    # after a while at the garage screen
                    car.extra["in_realtime"], car.back, car.owed = False, True, True
                    car.sit(rng.randint(1, 5))
                    car.extra["in_realtime"] = True
                car.leave_garage(exit_m=rng.choice([60.0, 100.0, 250.0, 450.0]))
            elif a < 0.50:
                car.go(rng.uniform(50.0, 6000.0))
            elif a < 0.60:                                     # a pit stop driven into
                car.to(3900.0)
                car.to(3950.0, in_pit=True, speed=60.0)
                car.garage = rng.random() < 0.5                # the garage flag at its own box, or not
                car.sit(rng.randint(5, 30))
                if rng.random() < 0.25:                        # Esc at the box
                    car.extra["in_realtime"], car.back, car.owed, car.garage = False, True, True, True
                    car.sit(3)
                    car.extra["in_realtime"] = True
                else:
                    car.to(rng.choice([60.0, 120.0, 300.0]), in_pit=True, speed=60.0)
                    car.go(30.0)
            elif a < 0.72:                                     # Esc out on the track
                car.go(30.0)
                how = rng.choice(["flag", "no flag", "screen"])
                car.back, car.owed = True, True
                car.in_pit, car.speed, car.m, car.garage = True, 0.0, LENGTH - 150.0, how != "no flag"
                if how == "screen":
                    car.extra["in_realtime"] = False
                car.sit(3)
                car.extra["in_realtime"], car.garage = True, True
            elif a < 0.78:                                     # the monitor or the AI for a while, on track
                key, value, back = rng.choice([("in_realtime", False, True), ("player_control", "ai", "player")])
                car.extra[key] = value
                car.go(rng.uniform(20.0, 5000.0))
                car.extra[key] = back
            elif a < 0.84:                                     # a spin: nearly still, a little back and on
                at = car.m
                for _ in range(rng.randint(5, 60)):
                    car.m, car.speed = (at + rng.uniform(-8.0, 8.0)) % LENGTH, rng.uniform(0.0, 12.0)
                    car.tick()
            elif a < 0.90:                                     # the player's car missing for a few updates
                real = car.snapshot

                def without(real=real):
                    snap = real()
                    snap.cars = [c for c in snap.cars if c.id != 1]
                    return snap

                car.snapshot, car.gone = without, True
                for _ in range(rng.randint(1, 5)):
                    car.move(car.speed)
                car.snapshot, car.gone = real, False
            elif a < 0.95:                                     # another car's pit flag wrong for an update or two
                rival.in_pit = False
                for _ in range(rng.randint(1, 2)):
                    car.move(max(car.speed, 60.0))
                rival.in_pit = True
                car.move(max(car.speed, 60.0))
            else:                                              # rubbish numbers for a moment
                real = car.snapshot
                field, value = rng.choice([("lap_frac", float("nan")), ("speed_kph", float("nan")),
                                           ("laps", None), ("lap_frac", None)])

                def broken(real=real, field=field, value=value):
                    snap = real()
                    setattr(snap.cars[0], field, value)
                    return snap

                car.snapshot = broken
                for _ in range(rng.randint(1, 3)):
                    car.move(car.speed)
                car.snapshot = real
        self.assertNotEqual(car.st["status"], "disabled")

    def test_the_rules_hold_through_random_sessions(self):
        for seed in range(12):
            with self.subTest(seed=seed):
                self.run_one(seed)


if __name__ == "__main__":
    unittest.main()
