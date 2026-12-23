"""Stopped or slow car ahead (hazards.py): the words, the speed normally done at each spot, which cars
count, when it is said, the pit calls, the Engineer, the simulator and the two game readers.

No game, no server, no sound: the watch is fed made-up snapshots, PitCalls made-up states, the simulator
its own race, and the Le Mans Ultimate and iRacing readers the test stand-ins for their shared memory.
"""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from race_engineer import hazards  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.hazards import (AHEAD_M, COOLDOWN_S, NEAR_M, REACH_S, STALE_S, CarsAhead,  # noqa: E402
                                   HazardWatch, SpotSpeeds, track_place, where_words, words)
from race_engineer.lapprofile import LapProfile  # noqa: E402
from race_engineer.model import CarSnap, Snapshot  # noqa: E402
from race_engineer.pitcalls import PitCalls  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402
from race_engineer.voice import URGENT  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
LENGTH = 5000.0


def usual(frac: float) -> float:
    """The player's speed round the test lap: a slow corner from 30% to 36%, flat out elsewhere."""
    return 80.0 if 0.30 <= frac % 1.0 < 0.36 else 250.0


def car(i, frac, speed, in_pit=False, side=None, off=None, out=None, detail=None, laps=5):
    return CarSnap(id=i, number=str(i), driver="", cls="LMGT3", place=i, laps=laps, lap_frac=frac % 1.0,
                   x=0.0, y=0.0, speed_kph=speed, in_pit=in_pit, out=out, pit_detail=detail, side=side,
                   off_track=off)


def snap(t, cars, finished=False, **extra):
    return Snapshot(elapsed_s=t, time_left_s=3000.0, flag="green", yellow_sectors=[False] * 3, cars=cars,
                    player_id=1, fuel_l=50.0, fuel_capacity_l=100.0, energy_pct=None, track_name="Test Ring",
                    track_length_m=LENGTH, finished=finished, extra=extra)


class Road:
    """The player driving round the test lap at its usual speeds, with other cars about: each step is one
    update `dt` seconds after the last. `said`: (time, words, the player's distance to the nearest car
    said, its time to reach it)."""

    def __init__(self, frac=0.0, learn_laps=0, t=100.0):
        self.ca, self.w = CarsAhead(), HazardWatch()
        self.t, self.frac, self.laps, self.said = t, frac, 3, []
        if learn_laps:
            self.drive(learn_laps * LENGTH)

    def pos(self) -> float:
        return (self.laps + self.frac) * LENGTH

    def step(self, others=(), dt=0.1, speed=None, in_pit=False, live=True, fcy=False, finished=False, **extra):
        v = usual(self.frac) if speed is None else speed
        cars = [car(1, self.frac, v, in_pit=in_pit, laps=self.laps)]
        cars += [o(self) if callable(o) else o for o in others]
        st = self.ca.update(snap(self.t, cars, finished=finished, **extra), live=live, fcy=fcy)
        got = self.w.update(self.t, st)
        if got:
            self.said.append((round(self.t, 1), got[0], got[1][0]["dist_m"], got[1][0]["reach_s"]))
        self.frac += v / 3.6 * dt / LENGTH
        if self.frac >= 1.0:
            self.frac -= 1.0
            self.laps += 1
        self.t += dt
        return st

    def drive(self, metres, others=(), **kw):
        start, st = self.pos(), None
        while self.pos() - start < metres:
            st = self.step(others, **kw)
        return st

    def words(self):
        return [w for _t, w, _d, _r in self.said]


class WordsTests(unittest.TestCase):
    def test_the_words(self):
        self.assertEqual(words([{"kind": "stopped", "side": "left", "off_track": False}]),
                         "Stopped car ahead, on the left.")
        self.assertEqual(words([{"kind": "slow", "side": "right", "off_track": True}]),
                         "Slow car ahead, off track on the right.")
        self.assertEqual(words([{"kind": "stopped", "side": None, "off_track": True}]), "Stopped car ahead, off track.")
        self.assertEqual(words([{"kind": "stopped", "side": None, "off_track": None}]), "Stopped car ahead.")
        self.assertEqual(words([{"kind": "slow", "side": None, "off_track": False}]), "Slow car ahead.")
        self.assertEqual(words([{"kind": "stopped", "side": "middle", "off_track": False}]),
                         "Stopped car ahead, in the middle.")
        # Several at once: stopped if any is, the place only when they share it.
        self.assertEqual(words([{"kind": "slow", "side": "left", "off_track": False},
                                {"kind": "stopped", "side": "left", "off_track": False}]),
                         "Stopped cars ahead, on the left.")
        self.assertEqual(words([{"kind": "slow", "side": "left", "off_track": False},
                                {"kind": "slow", "side": "right", "off_track": False}]), "Slow cars ahead.")
        self.assertEqual(where_words("middle", True), ", off track")

    def test_every_call_is_made_beforehand(self):
        # The voice makes these ahead (voice.Speaker.precache, from server.py): said at once or not at all.
        got = hazards.phrases()
        self.assertEqual(len(got), len(set(got)))
        for w in ("Stopped car ahead, on the left.", "Slow car ahead, off track on the right.",
                  "Stopped car ahead, off track.", "Stopped car ahead.", "Stopped car ahead, in the middle.",
                  "Stopped cars ahead, on the left.", "Slow cars ahead."):
            self.assertIn(w, got)
        for w in got:
            self.assertNotRegex(w.lower(), r"box|safety|caution|yellow|km|mph")
        server = (ROOT / "race_engineer" / "server.py").read_text(encoding="utf-8")
        self.assertIn("hazards.phrases()", server)

    def test_where_across_the_road(self):
        # mPathLateral against mTrackEdge (the edge on the car's side): the sign is the side, positive right.
        self.assertEqual(track_place(-3.0, -6.0), ("left", False))
        self.assertEqual(track_place(4.0, 6.0), ("right", False))
        self.assertEqual(track_place(8.0, 6.0), ("right", True))
        self.assertEqual(track_place(-9.0, -6.0), ("left", True))
        self.assertEqual(track_place(0.5, 6.0), ("middle", False))
        self.assertEqual(track_place(-1.7, -6.0), ("middle", False))
        for bad in ((math.nan, 6.0), (2.0, 0.0), (None, 6.0), (2.0, math.inf), (True, 6.0)):
            self.assertEqual(track_place(*bad), (None, None), bad)


class SpotSpeedTests(unittest.TestCase):
    def test_the_median_of_the_last_passes(self):
        sp = SpotSpeeds(bins=10, keep=5)
        self.assertIsNone(sp.usual(0.15))
        self.assertFalse(sp.known())
        for lap, v in enumerate((200.0, 210.0, 30.0)):            # a spin on the third pass
            for f in (0.11, 0.15, 0.19, 0.25):
                sp.note(f, v, lap, ok=True)
        self.assertEqual(sp.usual(0.15), 200.0)                   # out-voted by the other two
        self.assertTrue(sp.known())

    def test_a_pass_that_is_not_racing_is_not_kept(self):
        sp = SpotSpeeds(bins=10, keep=5)
        for f in (0.11, 0.15):
            sp.note(f, 200.0, 1, ok=True)
        sp.note(0.18, 60.0, 1, ok=False)                          # into the pit lane: the pass is dropped
        sp.note(0.25, 60.0, 1, ok=True)
        self.assertIsNone(sp.usual(0.15))
        sp.note(0.35, 60.0, 1, ok=True)
        self.assertEqual(sp.usual(0.25), 60.0)

    def test_only_the_players_racing_laps_are_learnt(self):
        # A lap in the pit lane, at the monitor or with the AI driving, under a full-course yellow or
        # before the race is under way teaches nothing about the speed normally done.
        for kw in ({"in_pit": True}, {"live": False}, {"fcy": True}, {"no_racing": True}):
            road = Road(frac=0.0)
            st = road.drive(1.2 * LENGTH, **kw)
            self.assertEqual((st["usual_from"], road.ca.spots.known()), (None, False), kw)
        road = Road(frac=0.0)
        self.assertEqual(road.drive(1.2 * LENGTH)["usual_from"], "laps")

    def test_the_lap_profile_when_the_spot_is_not_learnt(self):
        prof = LapProfile()
        self.assertIsNone(hazards.profile_speed(prof, 0.5, 100.0, LENGTH))      # not learnt from laps
        for i in range(1, 1000):                                  # one even lap of 100 s
            prof.note(i / 1000, i / 10)
        prof.lap_done(100.0)
        self.assertEqual(prof.source, "laps")
        self.assertAlmostEqual(hazards.profile_speed(prof, 0.5, 100.0, LENGTH), 180.0, delta=1.0)  # 50 m/s
        self.assertIsNone(hazards.profile_speed(prof, 0.5, None, LENGTH))


class CallTests(unittest.TestCase):
    def test_a_stopped_car_ahead_is_said_once_in_time(self):
        road = Road(frac=0.40)
        stopped = car(2, 0.50, 0.0, side="left", off=False)
        road.drive(0.12 * LENGTH, [stopped])
        self.assertEqual(road.words(), ["Stopped car ahead, on the left."])
        _t, _w, dist, reach = road.said[0]
        self.assertTrue(NEAR_M <= dist <= AHEAD_M, dist)
        self.assertLessEqual(reach, REACH_S)
        self.assertGreater(dist, 300)                             # at 250 km/h it is said as it comes in range

    def test_a_slower_approach_is_said_nearer(self):
        # At 100 km/h, 8 s is 222 m: said then, not at 400 m.
        road = Road(frac=0.40)
        road.drive(0.12 * LENGTH, [car(2, 0.50, 0.0)], speed=100.0)
        self.assertEqual(road.words(), ["Stopped car ahead."])
        self.assertTrue(200 <= road.said[0][2] <= 225, road.said)

    def test_too_close_or_not_closing_is_not_said(self):
        road = Road(frac=0.40)
        road.drive(0.02 * LENGTH, [lambda r: car(2, r.frac + 30 / LENGTH, 0.0)])   # always 30 m ahead
        road.drive(0.02 * LENGTH, [lambda r: car(2, r.frac + 300 / LENGTH, 245.0 if r.frac < 0.5 else 0.0)])
        self.assertEqual(road.words(), [])

    def test_never_the_pit_lane_the_garage_or_a_car_out_of_the_race(self):
        for other in (car(2, 0.5, 0.0, in_pit=True), car(2, 0.5, 0.0, detail={"garage": True}),
                      car(2, 0.5, 0.0, out="dnf")):
            road = Road(frac=0.40)
            road.drive(0.12 * LENGTH, [other])
            self.assertEqual(road.words(), [], other)

    def test_never_the_players_own_car(self):
        # The player's own car stopped (its own spin) is never in the list, nor said.
        road = Road(frac=0.40)
        st = road.drive(0.0, [])
        for _ in range(10):
            st = road.step(speed=0.0)
        self.assertEqual((st["cars"], road.words()), ([], []))

    def test_when_nothing_is_said(self):
        cases = [({"in_pit": True}, "pit"), ({"live": False}, "not driven"),
                 ({"lone_qualify": True}, "lone qualify"),
                 ({"no_racing": True}, "start"), ({"finished": True}, "finished"), ({"player_finished": True}, "finished"),
                 ({"speed": 30.0}, "slow")]
        for kw, why in cases:
            road = Road(frac=0.40)
            st = road.drive(0.08 * LENGTH, [car(2, 0.5, 0.0)], **kw)
            self.assertEqual((road.words(), st["quiet"], st["watch"]), ([], why, False), kw)
            self.assertTrue(st["cars"])                           # still shown
            self.assertFalse(any(c["due"] for c in st["cars"]))
        # Most of the field slow at once: a grid, a stopped session.
        road = Road(frac=0.40)
        st = road.drive(0.08 * LENGTH, [car(i, 0.5 + i / 1000, 0.0) for i in range(2, 6)])
        self.assertEqual((road.words(), st["quiet"]), ([], "field slow"))
        # Lone Qualify said False (iRacing, another session) is no reason.
        road = Road(frac=0.40)
        road.drive(0.12 * LENGTH, [car(2, 0.5, 0.0)], lone_qualify=False)
        self.assertEqual(road.words(), ["Stopped car ahead."])

    def test_a_slow_car_needs_the_speed_normally_done_there(self):
        # The first lap: nothing known of the spot, so a crawling car is not called (a stopped one is).
        road = Road(frac=0.40)
        road.drive(0.12 * LENGTH, [car(2, 0.5, 60.0, side="right", off=True)])
        self.assertEqual(road.words(), [])
        # Once a lap has been driven: 60 km/h where 250 is normal is slow.
        road = Road(frac=0.0, learn_laps=1)
        road.drive(0.4 * LENGTH)
        self.assertEqual(road.ca.update(snap(road.t, [car(1, 0.41, 250.0)]))["usual_from"], "laps")
        road.drive(0.12 * LENGTH, [car(2, 0.5, 60.0, side="right", off=True)])
        self.assertEqual(road.words(), ["Slow car ahead, off track on the right."])

    def test_a_car_in_a_slow_corner_is_not_slow(self):
        # 75 km/h through the 80 km/h corner while the player is flat out 300 m back: not slow. 20 km/h there is.
        road = Road(frac=0.0, learn_laps=1)
        road.drive(0.20 * LENGTH)
        road.drive(0.08 * LENGTH, [car(2, 0.32, 75.0)])
        self.assertEqual(road.words(), [])
        road = Road(frac=0.0, learn_laps=1)
        road.drive(0.20 * LENGTH)
        road.drive(0.08 * LENGTH, [car(2, 0.32, 20.0)])
        self.assertEqual(road.words(), ["Slow car ahead."])

    def test_a_car_braking_into_a_hairpin_at_the_end_of_a_long_straight_is_not_slow(self):
        # A 13.6 km lap: each of the 100 pieces is 136 m, the whole of a hard stop from 300 to 90 km/h
        # (110 m) and the straight before it. The piece's mean is about 210 km/h, so a car near its slow
        # end, braking a little earlier than the player, would be well under 55% of it: the pieces
        # either side count too (the next one is the corner's exit, at about 110).
        length = 13600.0

        def v_at(f):
            s, end = f * length, 0.5 * length
            if s < end - 110.0:
                return 300.0
            if s < end:
                v0, v1 = 300.0 / 3.6, 90.0 / 3.6
                return math.sqrt(v0 ** 2 - (v0 ** 2 - v1 ** 2) * (s - end + 110.0) / 110.0) * 3.6
            return 90.0 if s < end + 26.0 else min(300.0, 90.0 + (s - end - 26.0) * 0.6)

        def at(t, cars):
            return Snapshot(elapsed_s=t, time_left_s=3000.0, flag="green", yellow_sectors=[False] * 3, cars=cars,
                            player_id=1, fuel_l=50.0, fuel_capacity_l=100.0, energy_pct=None, track_name="Long Ring",
                            track_length_m=length, finished=False, extra={})
        for crawl, want in ((95.0, []), (30.0, ["Slow car ahead."])):
            ca, w, said = CarsAhead(), HazardWatch(), []
            t, frac, laps = 100.0, 0.0, 3
            while laps < 5 or frac < 0.485:                       # two laps learnt, then up to the stop
                v = v_at(frac)
                cars = [car(1, frac, v, laps=laps)]
                if laps == 5:
                    cars.append(car(2, 0.4995, crawl))              # at the slow end of the stop's piece
                got = w.update(t, ca.update(at(t, cars)))
                said += [got[0]] if got else []
                frac += v / 3.6 * 0.1 / length
                if frac >= 1.0:
                    frac, laps = frac - 1.0, laps + 1
                t += 0.1
            self.assertEqual(said, want, crawl)
        self.assertLess(ca.spots.usual(0.4995), 120.0)

    def test_the_lap_profile_judges_slow_without_learnt_spots(self):
        prof = LapProfile()
        for i in range(1, 1000):
            prof.note(i / 1000, i / 10)
        prof.lap_done(100.0)                                      # 180 km/h all the way round
        ca, w = CarsAhead(), HazardWatch()
        said = []
        for k in range(20):
            t = 100.0 + k * 0.1
            st = ca.update(snap(t, [car(1, 0.40, 250.0), car(2, 0.47, 50.0)]), profile=prof, lap_s=100.0)
            got = w.update(t, st)
            said += [got[0]] if got else []
        self.assertEqual(st["usual_from"], "profile")
        self.assertEqual(st["cars"][0]["usual_kph"], 180.0)
        self.assertEqual(said, ["Slow car ahead."])

    def test_slow_then_stopped_is_said_again_at_once(self):
        road = Road(frac=0.0, learn_laps=1)
        road.drive(0.4 * LENGTH)
        crawl = {"v": 60.0, "frac": 0.5}

        def other(r):
            crawl["frac"] += crawl["v"] / 3.6 * 0.1 / LENGTH
            return car(2, crawl["frac"], crawl["v"], side="left", off=False)
        road.drive(0.05 * LENGTH, [other])
        self.assertEqual(road.words(), ["Slow car ahead, on the left."])
        crawl["v"] = 0.0                                          # it stops
        road.drive(0.03 * LENGTH, [other])
        self.assertEqual(road.words(), ["Slow car ahead, on the left.", "Stopped car ahead, on the left."])
        self.assertLess(road.said[1][0] - road.said[0][0], COOLDOWN_S)
        road.drive(0.1 * LENGTH, [other])
        self.assertEqual(len(road.said), 2)

    def test_a_stopped_car_on_the_track_is_said_each_time_round_a_parked_one_once(self):
        road = Road(frac=0.40)
        road.drive(2.1 * LENGTH, [car(2, 0.5, 0.0, side="left", off=False)])
        self.assertEqual(road.words(), ["Stopped car ahead, on the left."] * 3)
        self.assertGreater(road.said[1][0] - road.said[0][0], COOLDOWN_S)
        road = Road(frac=0.40)
        road.drive(2.1 * LENGTH, [car(2, 0.5, 0.0, side="right", off=True)])
        self.assertEqual(road.words(), ["Stopped car ahead, off track on the right."])

    def test_the_same_car_not_again_within_the_cooldown(self):
        w = HazardWatch()
        due = {"watch": True, "length_m": LENGTH,
               "cars": [{"id": 2, "kind": "slow", "due": True, "lap_frac": 0.5, "side": None, "off_track": None,
                         "dist_m": 300, "reach_s": 5.0}]}
        self.assertEqual(w.update(100.0, due)[0], "Slow car ahead.")
        self.assertIsNone(w.update(100.0 + COOLDOWN_S - 1.0, due))
        self.assertEqual(w.update(100.0 + COOLDOWN_S + 1.0, due)[0], "Slow car ahead.")
        self.assertIsNone(w.update(50.0, {**due, "watch": False}))            # a clock gone back: a restart ...
        self.assertEqual(w.update(51.0, due)[0], "Slow car ahead.")           # ... and said again
        self.assertIsNone(w.update(52.0, None))

    def test_never_slow_on_the_way_into_or_out_of_the_pits_or_under_a_full_course_yellow(self):
        for detail in ({"pit_state": 1}, {"pit_state": 2}, {"approaching_pits": True}):
            road = Road(frac=0.0, learn_laps=1)
            road.drive(0.4 * LENGTH)
            road.drive(0.12 * LENGTH, [car(2, 0.5, 60.0, detail=detail)])
            self.assertEqual(road.words(), [], detail)
        road = Road(frac=0.0, learn_laps=1)
        road.drive(0.4 * LENGTH)
        road.drive(0.12 * LENGTH, [car(2, 0.5, 60.0)], fcy=True)
        self.assertEqual(road.words(), [])
        road.drive(0.9 * LENGTH)
        road.drive(0.12 * LENGTH, [car(2, 0.5, 0.0)], fcy=True)                # stopped is still said
        self.assertEqual(road.words(), ["Stopped car ahead."])
        # Just out of the pit lane: getting up to speed, not slow, for OUT_OF_PITS_S.
        road = Road(frac=0.0, learn_laps=1)
        road.drive(0.38 * LENGTH)
        road.step([car(2, 0.5, 60.0, in_pit=True)])
        road.drive(0.12 * LENGTH, [car(2, 0.5, 60.0)])
        self.assertEqual(road.words(), [])

    def test_several_cars_at_once_are_one_call(self):
        road = Road(frac=0.40)
        road.drive(0.12 * LENGTH, [car(2, 0.5, 0.0, side="left", off=True), car(3, 0.503, 0.0, side="left", off=True)])
        self.assertEqual(road.words(), ["Stopped cars ahead, off track on the left."])

    def test_the_state(self):
        road = Road(frac=0.40)
        st = road.drive(0.03 * LENGTH, [car(2, 0.5, 0.0, side="left", off=False), car(3, 0.45, 240.0)])
        # (the spots the player has just driven are learnt already)
        self.assertEqual((st["watch"], st["quiet"], st["usual_from"], st["length_m"]), (True, None, "laps", LENGTH))
        c = st["cars"][0]
        self.assertEqual({k: c[k] for k in ("id", "number", "kind", "speed_kph", "usual_kph", "side", "off_track")},
                         {"id": 2, "number": "2", "kind": "stopped", "speed_kph": 0.0, "usual_kph": None,
                          "side": "left", "off_track": False})
        self.assertEqual(len(st["cars"]), 1)                       # the moving car is not in it


def pit_state(t, ahead, finished=False):
    state = {"session": {"elapsed_s": t, "finished": finished, "race": True},
             "player": {"id": 1, "lap": 7, "in_pit": False}, "cars": [{"id": 1, "frac": 0.5}],
             "plans": [], "call": {"recommended": None}, "guide": None, "next_stop": None,
             "tyres": {"laps_left": None, "worst_wheel": None, "sets_used": 1, "failed": [], "punctured": []},
             "limiter": None, "yellow_ahead": None, "car_ahead": ahead}
    return state


AHEAD = {"watch": True, "quiet": None, "length_m": LENGTH, "usual_from": "laps",
         "cars": [{"id": 2, "number": "12", "cls": "LMGT3", "kind": "stopped", "dist_m": 350, "lap_frac": 0.5,
                   "speed_kph": 0.0, "usual_kph": 240.0, "side": "left", "off_track": False, "reach_s": 5.0,
                   "due": True}]}


class PitCallTests(unittest.TestCase):
    def test_an_urgent_call_dropped_rather_than_late(self):
        calls = PitCalls()
        said = calls.update(pit_state(100.0, AHEAD))
        self.assertEqual(said, ["Stopped car ahead, on the left."])
        self.assertTrue(said[0].urgent)
        self.assertEqual(said[0].stale_s, STALE_S)
        self.assertEqual(said[0].figures["cars"][0], {"number": "12", "kind": "stopped", "dist_m": 350,
                                                      "speed_kph": 0.0, "usual_kph": 240.0, "side": "left",
                                                      "off_track": False, "reach_s": 5.0})
        self.assertIsNotNone(said[0].cid)
        self.assertEqual(calls.update(pit_state(100.5, AHEAD)), [])
        made = [e for e in calls.log.events if e.get("tag") == "hazard"] if hasattr(calls.log, "events") else None
        if made is not None:
            self.assertEqual(made[0]["priority"], URGENT)

    def test_first_of_the_urgent_calls_and_the_info_calls_wait(self):
        calls, seen = PitCalls(), []
        real = calls._update

        def spy(state, voice_free, speaker_free):
            seen.append((voice_free, speaker_free))
            return real(state, voice_free, speaker_free)

        calls._update = spy
        st = pit_state(100.0, AHEAD)
        st["yellow_ahead"] = {"sector": 2, "lit": [2], "ahead": [2], "lap": 6, "slow": False, "watch": True}
        said = calls.update(st, voice_free=True, speaker_free=True)
        self.assertEqual(said, ["Stopped car ahead, on the left.", "Yellow in sector two."])
        self.assertEqual(seen, [(False, False)])

    def test_nothing_after_the_flag_or_without_the_state(self):
        self.assertEqual(PitCalls().update(pit_state(100.0, AHEAD, finished=True)), [])
        self.assertEqual(PitCalls().update(pit_state(100.0, None)), [])
        self.assertEqual(PitCalls().update(pit_state(100.0, {**AHEAD, "watch": False})), [])


def eng_snap(t, other_frac=0.46, other_speed=0.0, extra=None, in_pit=False):
    me = CarSnap(id=1, number="7", driver="Test Driver", cls="LMGT3", place=1, laps=3, lap_frac=0.40,
                 x=0.0, y=0.0, speed_kph=250.0, in_pit=in_pit, last_lap_s=100.0, best_lap_s=100.0)
    other = CarSnap(id=2, number="12", driver="", cls="LMGT3", place=2, laps=3, lap_frac=other_frac, x=0.0,
                    y=0.0, speed_kph=other_speed, in_pit=False, side="right", off_track=True)
    ex = {"game": "lmu", "full_course_yellow": None}
    ex.update(extra or {})
    return Snapshot(elapsed_s=t, time_left_s=3000.0, flag="green", yellow_sectors=[False] * 3, cars=[me, other],
                    player_id=1, fuel_l=50.0, fuel_capacity_l=100.0, energy_pct=None, track_name="Test Ring",
                    track_length_m=LENGTH, finished=False, tyre_tread_pct=[90.0] * 4, tyre_compound="Medium",
                    extra=ex)


class EngineerTests(unittest.TestCase):
    def test_the_engineer_gives_it_and_the_call_follows(self):
        eng, calls = Engineer(log_dir=None), PitCalls()
        st = eng.update(eng_snap(100.0))
        self.assertEqual(st["car_ahead"]["cars"], [])                # not stopped long enough yet
        self.assertEqual([c for c in calls.update(st) if "car ahead" in c], [])
        st = eng.update(eng_snap(100.6))
        self.assertEqual((st["car_ahead"]["cars"][0]["dist_m"], st["car_ahead"]["cars"][0]["due"]), (300, True))
        self.assertIn("Stopped car ahead, off track on the right.", calls.update(st))

    def test_quiet_with_the_car_not_driven_or_in_the_pits(self):
        for extra, kw in (({"in_realtime": False}, {}), ({"player_control": "ai"}, {}), ({"no_racing": True}, {}),
                          ({}, {"in_pit": True})):
            eng, calls = Engineer(log_dir=None), PitCalls()
            eng.update(eng_snap(100.0, extra=extra, **kw))
            st = eng.update(eng_snap(100.6, extra=extra, **kw))
            self.assertFalse(st["car_ahead"]["watch"], (extra, kw))
            self.assertEqual([c for c in calls.update(st) if "car ahead" in c], [], (extra, kw))

    def test_the_plan_and_the_call_are_the_same_with_a_stopped_car_ahead(self):
        a, b = Engineer(log_dir=None), Engineer(log_dir=None)
        for t in (100.0, 100.6):
            sa, sb = a.update(eng_snap(t, other_speed=240.0)), b.update(eng_snap(t))
        for key in ("call", "next_stop", "plans", "guide", "pit_window"):
            self.assertEqual(sa.get(key), sb.get(key), key)


class SimulatorTests(unittest.TestCase):
    def test_the_simulators_stopped_cars_are_called_on_the_road_ahead(self):
        sim = Simulator(race_minutes=30, seed=3)
        eng, calls, made = Engineer(log_dir=None), PitCalls(), []
        while not sim.finished:
            sim.step(0.5)
            state = eng.update(sim.snapshot())
            for c in calls.update(state):
                if "car ahead" in c or "cars ahead" in c:
                    ahead = state["car_ahead"]
                    due = [x for x in ahead["cars"] if x["due"]]
                    made.append((state["session"]["elapsed_s"], str(c), due))
                    self.assertTrue(ahead["watch"])
                    self.assertFalse(state["player"]["in_pit"])
                    self.assertTrue(due)
                    for x in due:
                        self.assertTrue(NEAR_M <= x["dist_m"] <= AHEAD_M, x)
                        self.assertLessEqual(x["reach_s"], REACH_S)
            sim.follow(eng.orders)
        self.assertTrue(made, "the simulator's race should have a stopped car ahead at some point")
        for _t, w, _due in made:
            self.assertRegex(w, r"^(Stopped|Slow) cars? ahead\.$")      # the simulator gives no side


class _End(BaseException):
    pass


class AppTests(unittest.TestCase):
    def test_the_app_makes_the_phrases_beforehand_and_publishes_the_state(self):
        # The server's loop hands the voice the traffic calls and these to make beforehand, whatever
        # kind of sequence the traffic calls come as, and the update goes on to the published state.
        from race_engineer.server import App
        from race_engineer.voice import PiperVoice, Speaker
        sim = Simulator(race_minutes=30, seed=3)
        cached = []

        class Source:
            n = 0

            def poll(self):
                self.n += 1
                if self.n > 3:
                    raise _End
                sim.step(2.0)
                return sim.snapshot()

            def track_outline(self):
                return sim.track_outline()

        class Ear(Speaker):
            def __init__(self):
                super().__init__(on=False, piper=PiperVoice(None))

            def precache(self, texts):
                cached.append(tuple(texts))

        app = App(Source, log_dir=None, use_claude=False, hz=1000.0)
        self.addCleanup(app.close)
        app.speaker = Ear()
        app.traffic.phrases = lambda: ["Blue flag."]           # a list, as a stand-in may give
        with self.assertRaises(_End):
            app.run_forever()
        self.assertTrue(cached)
        self.assertEqual(cached[-1][0], "Blue flag.")
        self.assertIn("Stopped car ahead, on the left.", cached[-1])
        self.assertIn("car_ahead", json.loads(app.state_json))


@unittest.skipUnless(sys.platform == "win32", "the game and its shared memory are Windows only")
class LmuTests(unittest.TestCase):
    def setUp(self):
        import test_lmu_source as t
        from race_engineer import lmu_source as lmu
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.game = t.FakeGame(f"RaceEngineerTest_LmuHazards_{os.getpid()}_{id(self)}")
        self.addCleanup(self.game.close)
        self.me, self.tele = self.game.add_car(7, b"Test Driver", b"Test Car #7", b"GT3", 1, player=True)
        self.other, _ = self.game.add_car(3, b"A Rival", b"Other Car #8", b"GT3", 2)
        self.tele.mFuel, self.tele.mFuelCapacity = 60.0, 100.0
        self.game.place_car(self.me, 2000.0, 3, speed=70.0)
        self.game.place_car(self.other, 2300.0, 3, speed=0.0)
        self.src = lmu.LmuSource(cache_dir=self.tmp.name, map_name=self.game.name, web_api_port=None)

    def test_the_side_and_off_the_track_from_the_game(self):
        for lat, edge, want in ((-4.0, -6.0, ("left", False)), (9.0, 6.5, ("right", True)), (0.0, 0.0, (None, None))):
            self.other.mPathLateral, self.other.mTrackEdge = lat, edge
            self.game.publish(500.0)
            o = next(c for c in self.src.poll().cars if c.id == 3)
            self.assertEqual((o.side, o.off_track), want, (lat, edge))

    def test_a_stopped_car_from_the_game_is_called(self):
        self.other.mPathLateral, self.other.mTrackEdge = -4.0, -6.0
        eng, calls, said = Engineer(log_dir=None), PitCalls(), []
        for et in (500.0, 520.0, 520.3, 520.6, 520.9):           # past the first seconds of the race
            self.game.publish(et)
            said += [c for c in calls.update(eng.update(self.src.poll())) if "car ahead" in c]
        self.assertEqual(said, ["Stopped car ahead, on the left."])


@unittest.skipUnless(sys.platform == "win32", "the game and its shared memory are Windows only")
class IracingTests(unittest.TestCase):
    def setUp(self):
        import test_iracing_source as t
        from race_engineer import iracing_source as ir
        self.t, self.ir = t, ir
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.game = t.FakeIracing(f"RaceEngineerTest_iRacingHazards_{os.getpid()}_{id(self)}")
        self.addCleanup(self.game.close)
        self.drivers = [t.driver(0, "Pace Car", 0, cls="", screen="Safety Car", class_id=11, pace=1),
                        t.driver(7, "Test Driver", 42), t.driver(3, "A Rival", 8)]
        self.game.values.update(
            SessionTime=500.0, SessionNum=2, SessionState=4, SessionFlags=0x4, SessionUniqueID=1,
            SessionTimeRemain=3100.0, SessionLapsTotal=32767, SessionLapsRemainEx=32767, PlayerCarIdx=7,
            IsOnTrack=True, FuelLevel=60.0, Speed=70.0, PlayerTrackSurface=3)
        self.src = ir.IracingSource(cache_dir=self.tmp.name, map_name=self.game.name)

    def info(self, **kw):
        self.game.set_info(self.t.to_yaml(self.t.session_doc(self.drivers, **kw)))

    def poll(self, t, me_dist, surface=3):
        length = 6000.0
        self.game.set_car(7, laps=3, pct=me_dist / length, surface=3, pit=False)
        self.game.set_car(3, laps=3, pct=2300.0 / length, surface=surface, pit=False)
        self.game.values.update(LapDist=me_dist, LapDistPct=me_dist / length)
        self.game.publish(SessionTime=t)
        return self.src.poll()

    def test_off_the_track_with_no_side_and_the_pit_approach(self):
        self.info()
        s = self.poll(500.0, 2000.0, surface=self.ir.SURF_OFF_TRACK)
        o = next(c for c in s.cars if c.id == 3)
        self.assertEqual((o.side, o.off_track, o.pit_detail["approaching_pits"]), (None, True, False))
        s = self.poll(500.5, 2035.0, surface=self.ir.SURF_ON_TRACK)
        o = next(c for c in s.cars if c.id == 3)
        self.assertEqual((o.off_track, o.pit_detail["approaching_pits"]), (False, False))
        s = self.poll(501.0, 2070.0, surface=self.ir.SURF_APPROACHING_PITS)
        self.assertTrue(next(c for c in s.cars if c.id == 3).pit_detail["approaching_pits"])
        self.assertFalse(s.extra["lone_qualify"])

    def test_a_stopped_car_off_the_track_is_called(self):
        self.info()
        eng, calls, said = Engineer(log_dir=None), PitCalls(), []
        self.poll(480.0, 1500.0)                                  # the green: its first seconds are quiet
        for k in range(6):
            s = self.poll(500.0 + k * 0.3, 2000.0 + k * 21.0, surface=self.ir.SURF_OFF_TRACK)
            said += [c for c in calls.update(eng.update(s)) if "car ahead" in c]
        self.assertEqual(said, ["Stopped car ahead, off track."])

    def test_lone_qualify_is_quiet(self):
        self.info(session_type="Lone Qualify")
        eng, calls, said = Engineer(log_dir=None), PitCalls(), []
        self.poll(480.0, 1500.0)
        for k in range(6):
            s = self.poll(500.0 + k * 0.3, 2000.0 + k * 21.0, surface=self.ir.SURF_OFF_TRACK)
            st = eng.update(s)
            said += [c for c in calls.update(st) if "car ahead" in c]
        self.assertTrue(s.extra["lone_qualify"])
        self.assertEqual(s.extra["session"], 5)
        self.assertEqual((st["car_ahead"]["quiet"], said), ("lone qualify", []))


class SourceTextTests(unittest.TestCase):
    def test_read_only(self):
        text = (ROOT / "race_engineer" / "hazards.py").read_text(encoding="utf-8")
        for bad in ("urlopen", "requests", "mmap", "write(", "import socket"):
            self.assertNotIn(bad, text)

    def test_no_safety_car_and_mph_in_the_manual(self):
        doc = (ROOT / "docs" / "USER-MANUAL.md").read_text(encoding="utf-8")
        part = next(line for line in doc.splitlines() if "Stopped car ahead, on the left." in line)
        self.assertNotIn("safety car", part.lower())
        self.assertNotIn("km/h", part)


if __name__ == "__main__":
    unittest.main()
