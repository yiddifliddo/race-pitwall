"""Tyre fade, the rivals' next stops, the undercut and the cover (undercut.py, and their use in
the Engineer, the pages, the voice and the server).

The undercut and the cover are plans the driver can lock ("U" and "D"); they are never the
recommendation, so they never move the countdown of a driver who has locked nothing.

Every other car's next stop comes from the rival-stop model (undercut.rival_stop): its own stints,
else its class's stops this session, else earlier races at the track (the lap logs), else not
known. Never the player's own plan. The simulated races below get their earlier race from the
app itself: a first run of the same race logs the stops (field_stops), and the race under test
reads them back from the same temporary log folder.
"""
from __future__ import annotations

import dataclasses
import json
import random
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from dataclasses import replace
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from race_engineer import history
from race_engineer import undercut as uc
from race_engineer.engineer import Engineer, _slug
from race_engineer.model import CarSnap
from race_engineer.pitcalls import PitCalls, rejoin_words, uc_calls
from race_engineer.rejoin import Field, Rival
from race_engineer.server import App, make_handler
from race_engineer.simulator import PIT_ENTRY, PIT_EXIT, Simulator

WEB = Path(__file__).resolve().parents[1] / "race_engineer" / "web"
DUE = r"(from their stints|est\. from the class's stops|est\. from earlier races here)"
# A place, sure or not (rejoin.place_phrase): "P7", "about P7", "P6 to P9".
PLACE = r"(P\d+|about P\d+|P\d+ to P\d+)"
OFFER = re.compile(r"^Undercut #\d+: box (lap \d+|next lap), [123] laps? before they're due \(lap \d+, " + DUE + r"\)\. "
                   r"Gain \d+(-\d+)? s on a \d+\.\d s gap\.( Out " + PLACE + r"( in class)?( if the cars ahead stay out)?"
                   r"(, (about P\d+|P\d+ to P\d+) after the stops)?(, ahead of #\d+)?\.)?$")
RISK = re.compile(r"^Undercut risk: #\d+ could get ahead by boxing lap (\d+) \(" + DUE + r"\)\. Cover it: box lap \1\.$")
COVER_NOW = re.compile(r"^#\d+ has boxed\. Cover: box (this|next) lap\.$")


def stint_laps(fade, n=10, fuel0=80.0, burn=3.0, base=100.0, c=0.02, noise=(0.2, -0.1, 0.15, -0.2, 0.05)):
    """Clean laps of one set: (age, lap time, fuel mid-lap), ages 2..n+1, with a little made-up
    scatter so the line has something to fit."""
    out = []
    for i in range(n):
        age, fuel = i + 2, fuel0 - burn * i
        out.append((age, base + fade * age + c * fuel + noise[i % len(noise)], fuel))
    return out


class FadeTests(unittest.TestCase):
    def test_the_fade_with_the_fuel_taken_out(self):
        # 0.1 s a lap per lap of age; the car also gets 3 L x 0.02 s = 0.06 s a lap lighter, so
        # the lap times alone only climb 0.04 s a lap.
        f = uc.fit_fade(stint_laps(0.1), 0.02)
        self.assertAlmostEqual(f["s_per_lap"], 0.1, delta=0.03)
        self.assertLess(f["se"], 0.05)
        self.assertTrue(f["fuel_corrected"])
        self.assertEqual(f["laps"], 10)

    def test_another_car_without_its_fuel(self):
        # Only lap times: the fuel is taken to fall by the burn given (the player's, same class).
        laps = [(a, t) for a, t, _ in stint_laps(0.1)]
        f = uc.fit_fade(laps, 0.02, burn_l=3.0)
        self.assertAlmostEqual(f["s_per_lap"], 0.1, delta=0.03)
        self.assertAlmostEqual(f["slope"], 0.04, delta=0.03)            # what the lap times show
        self.assertFalse(f["fuel_corrected"])

    def test_five_clean_laps_are_needed(self):
        self.assertIsNone(uc.fit_fade(stint_laps(0.1, n=4), 0.02))
        self.assertIsNotNone(uc.fit_fade(stint_laps(0.1, n=5), 0.02))

    def test_one_lap_in_traffic_does_not_tilt_it(self):
        laps = stint_laps(0.1)
        laps[-1] = (laps[-1][0], laps[-1][1] + 3.0, laps[-1][2])        # 3 s lost behind a slower car
        laps[-2] = (laps[-2][0], laps[-2][1] + 6.0, laps[-2][2])        # and 6 s (left out: over 4% slow)
        f = uc.fit_fade(laps, 0.02)
        self.assertAlmostEqual(f["s_per_lap"], 0.1, delta=0.05)
        self.assertEqual(f["laps"], 9)

    def test_the_uncertainty_grows_with_the_scatter(self):
        calm = uc.fit_fade(stint_laps(0.1), 0.02)
        rough = uc.fit_fade(stint_laps(0.1, noise=(0.8, -0.6, 0.7, -0.9, 0.3)), 0.02)
        self.assertGreater(rough["se"], 2 * calm["se"])

    def test_the_fuel_effect_is_measured_only_when_the_data_can_show_it(self):
        one_set = stint_laps(0.1, c=0.03)
        self.assertIsNone(uc.fuel_effect([one_set]))                      # fuel and age in lockstep
        # A stop that kept the tyres: on the same set, 60 L go in after the fifth lap.
        refuelled = [(a, t + (0.03 * 60 if i >= 5 else 0.0), f + (60 if i >= 5 else 0.0))
                     for i, (a, t, f) in enumerate(one_set)]
        c, n = uc.fuel_effect([refuelled])
        self.assertAlmostEqual(c, 0.03, delta=0.01)
        self.assertEqual(n, 10)

    def test_the_players_fade_in_a_simulated_race(self):
        # Every car's lap gets slower by its own fade for each lap on its tyres (the player's here
        # about 0.33 s), and 0.02 s for each litre on board, which the app takes off.
        sim = Simulator(race_minutes=40, seed=2, tyre_fade_s=0.35, fuel_s_per_l=0.02, tyre_wear=2.0)
        eng = Engineer(log_dir=None)
        while sim.player.laps < 12:
            sim.step(1.0)
            state = eng.update(sim.snapshot())
        f = state["undercut"]["fade"]
        self.assertLess(abs(f["s_per_lap"] - sim.player.fade), 3 * f["se"] + 0.05, (f, sim.player.fade))
        self.assertLess(f["se"], 0.15)
        self.assertEqual((f["fuel_s_per_l"], f["fuel_from"]), (uc.FUEL_S_PER_L, "assumed"))
        self.assertEqual((f["needed"], f["offer_needed"]), (uc.MIN_LAPS, uc.OFFER_MIN_LAPS))
        # The rivals' too, from their own lap times (or the class's middle one, short of five).
        for r in state["undercut"]["rivals"]:
            self.assertIn(r["fade_from"], ("laps", "class"))
            self.assertIsNotNone(r["fade_s_per_lap"])

    def test_the_cost_of_cold_tyres_when_it_can_be_seen(self):
        # The pit lane ends in sector 1, so sectors 2 and 3 of the out-lap are on track.
        found = {}
        for cold in (0.0, 3.0):
            sim = Simulator(race_minutes=40, seed=3, tyre_wear=2.0, cold_tyre_s=cold)
            eng = Engineer(log_dir=None)
            while sim.player.laps < 18:
                sim.step(1.0)
                state = eng.update(sim.snapshot())
            found[cold] = state["undercut"]["fade"]
        self.assertEqual(found[3.0]["cold_from"], "laps")
        self.assertAlmostEqual(found[3.0]["cold_tyre_s"], 3.0, delta=1.0)
        self.assertLess(found[0.0]["cold_tyre_s"], 1.0)
        # Before any stop it is the assumption.
        eng = Engineer(log_dir=None)
        sim = Simulator(race_minutes=40, seed=3)
        for _ in range(400):
            sim.step(1.0)
            state = eng.update(sim.snapshot())
        self.assertEqual((state["undercut"]["fade"]["cold_tyre_s"], state["undercut"]["fade"]["cold_from"]),
                         (uc.COLD_TYRE_S, "assumed"))


def car(laps, frac, in_pit=False, last=None, speed=200.0, cid=5):
    return CarSnap(id=cid, number="44", driver="Driver", cls="LMGT3", place=2, laps=laps, lap_frac=frac,
                   x=0.0, y=0.0, speed_kph=speed, in_pit=in_pit, last_lap_s=last)


class RivalStopTests(unittest.TestCase):
    def drive(self, sightings, timed=False):
        """Each sighting: a CarSnap, or (session time, CarSnap) with `timed`."""
        stints = uc.Stints()
        for s in sightings:
            if timed:
                stints.update([s[1]], False, 25.0, now_s=s[0])
            else:
                stints.update([s], False, 25.0)
        return stints

    def test_from_its_own_stints(self):
        # Seen from the start; into the pits before the line on laps 12 and 25: stints of 12 and 13.
        seq = [car(0, 0.5)]
        for lap in range(1, 27):
            seq += [car(lap, 0.5, last=100.0)]
            if lap in (11, 24):
                seq += [car(lap, 0.97, in_pit=True), car(lap + 1, 0.01, in_pit=True), car(lap + 1, 0.05)]
        st = self.drive(seq).cars[5]
        self.assertEqual(st.stops, [12, 25])
        self.assertEqual(st.lengths(), [12, 13])
        m = uc.rival_stop(st, {})
        self.assertEqual((m.due, m.lo, m.hi, m.src), (38, 37, 38, "its stints"))   # 25 + the longer of two
        self.assertEqual(uc.due_lap(st, m), (38, "its stints"))
        self.assertEqual(st.start, 25)                                  # tyre age counts from the last stop
        self.assertEqual(st.age(), 26 - 25 + 1)

    def towed(self, stand_s=40, then=()):
        """Seen from the start; on lap 6 it is on the track in one update and standing still in its
        box in the next (towed there, reset to the pits, or a saved race picked up in the box)."""
        seq = [(0.0, car(0, 0.5))] + [(100.0 * lap, car(lap, 0.5, last=100.0)) for lap in range(1, 6)]
        seq += [(560.0, car(5, 0.6))]
        seq += [(561.0 + i, car(5, 0.02, in_pit=True, speed=0.0)) for i in range(stand_s + 1)]
        t = 561.0 + stand_s
        seq += [(t + 1, car(5, 0.03, in_pit=True, speed=60.0)), (t + 12, car(5, 0.06))]
        return self.drive(seq + list(then), timed=True)

    def test_standing_in_its_box_when_first_seen_in_the_pit_lane(self):
        # It did not drive in then: the visit is not timed from its entry (partial), and nothing is
        # learnt from it. But it stood in its box, so its stint ends there and its tyres are not known.
        stints = self.towed()
        st = stints.cars[5]
        (_, visit), = stints.take_visits()
        self.assertEqual((visit["partial"], visit["counted"], visit["lap"], visit["drive_through"]), (True, True, 5, False))
        self.assertEqual((visit["in_s"], visit["box_s"], visit["stood_s"]), (561.0, 561.0, 40.0))
        self.assertEqual((st.stops, st.unseen, st.stands, st.kept, st.age_known, st.start, st.clean),
                         ([5], {5}, [None], [None], False, 5, []))
        self.assertEqual(stints.take_events(), [])                      # no first stop, no stand, for later races
        # Not a first stop for its class (a tow comes on any lap), nor a stint length.
        self.assertEqual((st.first_stop(), st.lengths(), st.between()), (None, [], []))
        cls = uc.class_stops(stints, [5])
        self.assertEqual((cls["first"], cls["lengths"], cls["stands"], cls["first_open"]), ([], [], [], 0))
        # Its next stop counts from there: a tank from lap 5, and the class's stint lengths from lap 5.
        self.assertEqual(uc.tank_stop(st, 30.0), 35)
        m = uc.rival_stop(st, {"lengths": [12, 13, 13], "lengths_open": 3})
        self.assertEqual((m.due, m.lo, m.hi, m.src, m.stand_from), (18, 17, 18, "class", "assumed"))

    def test_seen_standing_for_one_update_only_is_not_a_stop(self):
        # Seen standing in the pits for one update, its entry not seen: nothing says it stopped. Not a
        # stop and not a drive-through: its stint, its tyre age and its lap times go on.
        stints = self.towed(stand_s=0)
        (_, visit), = stints.take_visits()
        self.assertEqual((visit["partial"], visit["counted"], visit["drive_through"], visit["stood_s"]),
                         (True, False, False, 0.0))
        st = stints.cars[5]
        self.assertEqual((st.stops, st.unseen, st.stands, st.marks, st.start, st.age_known), ([], set(), [], [], 0, True))
        self.assertEqual(len(st.clean), 4)                              # laps 2 to 5: kept
        self.assertEqual(stints.take_events(), [])
        # Seen standing for a second or more (DRIVE_THROUGH_S, first to last): it stood in its box.
        self.assertEqual(self.towed(stand_s=1).cars[5].stops, [5])

    def test_a_car_that_blinks_out_for_one_update_keeps_its_stint(self):
        # iRacing gives a car that drops out of the world for a moment (a connection blink) as "in the
        # pits at 0 mph" for one update. A real stop on lap 16, the blink on lap 28: counted, the car
        # had stops on laps 16 and 28, tyres "not known", its next stop put 12 laps late, and when it
        # really stopped on lap 32 a 4-lap stint went into the lap log for later races.
        seq = [(0.0, car(0, 0.5))]
        t = 0.0
        for lap in range(1, 33):
            t = 100.0 * lap
            seq += [(t, car(lap, 0.5, last=100.0))]
            if lap in (15, 31):
                seq += [(t + 45, car(lap, 0.97, in_pit=True, speed=60.0)), (t + 55, car(lap + 1, 0.01, in_pit=True, speed=0.0)),
                        (t + 85, car(lap + 1, 0.01, in_pit=True, speed=0.0)), (t + 95, car(lap + 1, 0.05))]
            if lap == 27:
                seq += [(t + 10.0, car(27, 0.6, in_pit=True, speed=0.0)), (t + 10.1, car(27, 0.6))]
            if lap == 29:
                mid = self.drive(seq, timed=True)
        st = mid.cars[5]                                                # after the blink, before the next stop
        self.assertEqual((st.stops, st.unseen, len(st.marks), st.stands, st.age_known), ([16], set(), 1, [30.0], True))
        self.assertEqual(len(st.clean), 11)                             # its pace laps since lap 16: kept
        m = uc.rival_stop(st, {})
        self.assertEqual((m.due, m.src), (32, "its stints"))            # 16 + 16, not 28 + 16
        visits = [v for _, v in mid.take_visits()]
        self.assertEqual([(v["lap"], v["partial"], v["counted"], v["drive_through"]) for v in visits],
                         [(16, False, True, False), (28, True, False, False)])
        stints = self.drive(seq, timed=True)
        st = stints.cars[5]
        self.assertEqual((st.stops, st.lengths(), st.between()), ([16, 32], [16, 16], [16]))
        self.assertEqual([e for e in stints.take_events() if e[1] != "stands"],
                         [("LMGT3", "first", 16), ("LMGT3", "lengths", 16)])

    def test_first_seen_rolling_down_the_pit_lane(self):
        # The app started (or a saved race resumed) with the car part-way down the lane: "on track" for
        # the one update, then "in the pits" at 37 mph (60 km/h). Watched on the track for under two
        # seconds, it was not seen to drive in (rejoin.entry_seen, the test the engineer and the
        # pit-stop log use): not timed from its entry. Seen to stand in its box after that, its stint
        # ends there with nothing learnt; never seen to stand (it was on its way out), not a stop.
        def start(stand_s):
            seq = [(560.0, car(5, 0.97, speed=60.0)), (560.1, car(5, 0.975, in_pit=True, speed=60.0))]
            seq += [(570.0 + i, car(6, 0.01, in_pit=True, speed=0.0)) for i in range(stand_s + 1)] if stand_s else []
            return self.drive(seq + [(620.0, car(6, 0.02, in_pit=True, speed=60.0)), (630.0, car(6, 0.05))], timed=True)
        stints = start(30)
        (_, visit), = stints.take_visits()
        self.assertEqual((visit["partial"], visit["counted"], visit["lap"], visit["drive_through"]), (True, True, 6, False))
        self.assertEqual((visit["in_s"], visit["box_s"], visit["stood_s"]), (560.1, 570.0, 30.0))
        st = stints.cars[5]
        self.assertEqual((st.stops, st.unseen, st.stands, st.age_known), ([6], {6}, [None], False))
        self.assertEqual(stints.take_events(), [])
        stints = start(0)
        (_, visit), = stints.take_visits()
        self.assertEqual((visit["partial"], visit["counted"], visit["drive_through"]), (True, False, False))
        self.assertEqual((stints.cars[5].stops, stints.cars[5].unseen), ([], set()))
        # Watched on the track for two seconds before the pit entry: an ordinary stop, timed from it.
        seq = [(558.0, car(5, 0.9)), (560.0, car(5, 0.97, speed=60.0)), (560.1, car(5, 0.975, in_pit=True, speed=60.0)),
               (570.0, car(6, 0.01, in_pit=True, speed=0.0)), (600.0, car(6, 0.01, in_pit=True, speed=0.0)),
               (610.0, car(6, 0.05))]
        stints = self.drive(seq, timed=True)
        (_, visit), = stints.take_visits()
        self.assertEqual((visit["partial"], visit["counted"], stints.cars[5].unseen), (False, True, set()))

    def test_the_stint_after_it_is_a_stint(self):
        # Twelve laps on it drives in as usual: that stint is one (the car left its box with fuel),
        # the one before it is not.
        then = [(700.0 + 100.0 * (lap - 5), car(lap, 0.5, last=100.0)) for lap in range(6, 17)]
        then += [(1890.0, car(16, 0.97, in_pit=True, speed=60.0)), (1900.0, car(17, 0.01, in_pit=True, speed=0.0)),
                 (1930.0, car(17, 0.01, in_pit=True, speed=0.0)), (1940.0, car(17, 0.05))]
        stints = self.towed(then=then)
        st = stints.cars[5]
        self.assertEqual((st.stops, st.unseen, st.lengths(), st.between(), st.stands), ([5, 17], {5}, [12], [12], [None, 30.0]))
        self.assertEqual(stints.take_events(), [("LMGT3", "lengths", 12), ("LMGT3", "stands", 30.0)])

    def test_a_car_driving_in_or_with_no_clock_is_timed_as_before(self):
        # Moving at the pit entry: an ordinary stop. And a caller that gives no session time (nothing
        # can be timed): a stop that changed the tyres, as before.
        seq = [(0.0, car(0, 0.5)), (500.0, car(5, 0.5, last=100.0)), (560.0, car(5, 0.97, in_pit=True, speed=60.0)),
               (570.0, car(6, 0.01, in_pit=True, speed=0.0)), (600.0, car(6, 0.01, in_pit=True, speed=0.0)),
               (610.0, car(6, 0.05))]
        stints = self.drive(seq, timed=True)
        (_, visit), = stints.take_visits()
        self.assertEqual((visit["partial"], stints.cars[5].unseen, stints.cars[5].first_stop()), (False, set(), 6))
        untimed = self.drive([car(0, 0.5), car(5, 0.5), car(5, 0.02, in_pit=True, speed=0.0), car(5, 0.06)])
        st = untimed.cars[5]
        self.assertEqual((st.stops, st.unseen, st.kept, st.age_known), ([5], set(), [False], True))

    def test_never_the_players_plan(self):
        # C1: a car with no stop of its own and nothing from its class or earlier races: not known.
        st = self.drive([car(0, 0.5), car(3, 0.5)]).cars[5]
        m = uc.rival_stop(st, {}, None)
        self.assertEqual((m.due, m.src, m.next_lap()), (None, None, None))
        self.assertEqual(uc.due_words(m.src), "not known")

    def test_from_the_class_once_as_many_have_stopped_as_are_still_out(self):
        st = self.drive([car(0, 0.5), car(8, 0.5)]).cars[5]
        # Two cars stopped on laps 12 and 13, five still out on their first stint: only the early ones
        # are in, so their middle is too early. Not known yet.
        self.assertIsNone(uc.rival_stop(st, {"first": [12, 13], "first_open": 5}).due)
        m = uc.rival_stop(st, {"first": [12, 13, 13], "first_open": 3})
        self.assertEqual((m.due, m.lo, m.hi, m.src), (13, 12, 13, "class"))
        self.assertEqual(uc.due_words(m.src), "est. from the class's stops")

    def test_from_earlier_races_when_the_class_says_nothing_yet(self):
        st = self.drive([car(0, 0.5), car(12, 0.5)]).cars[5]
        hist = {"first": [22, 23, 24], "stands": [28.0, 30.0, 31.0]}
        m = uc.rival_stop(st, {"first": [9, 10], "first_open": 1}, hist)    # past the class's lap 10: history
        self.assertEqual((m.due, m.lo, m.hi, m.src), (23, 22, 24, "history"))
        self.assertEqual((m.stand_s, m.stand_from), (30.0, "history"))
        self.assertEqual(uc.due_words(m.src), "est. from earlier races here")

    def test_an_early_single_stint_is_no_guide(self):
        # One 9-lap stint, where the class stops from lap 22: a splash or damage. Its next is not known.
        st = self.drive([car(0, 0.5), car(8, 0.97, in_pit=True), car(9, 0.05), car(12, 0.5)]).cars[5]
        self.assertEqual(st.lengths(), [9])
        self.assertIsNone(uc.rival_stop(st, {}, {"first": [22, 23, 24]}).due)
        self.assertEqual(uc.rival_stop(st, {}, None).due, 18)            # with nothing to say otherwise

    def test_a_short_only_stint_against_the_tank_is_no_guide(self):
        # An early stopper, with nothing from the class or earlier races (history dropped: another
        # kind of race): a 9-lap stint against a 24-lap tank is a splash or damage, not its stint. In
        # one race it was taken as one, a cover was offered on it, and the car went long and got by.
        st = self.drive([car(0, 0.5), car(8, 0.97, in_pit=True), car(9, 0.05), car(12, 0.5)]).cars[5]
        self.assertEqual(uc.rival_stop(st, {}, None).due, 18)
        self.assertIsNone(uc.rival_stop(st, {}, None, tank_laps=24.0).due)
        self.assertEqual(uc.rival_stop(st, {}, None, tank_laps=11.0).due, 18)   # a short tank: its stint

    def test_a_stint_the_whole_class_ran_is_its_guide(self):
        # Barcelona: every car of the class stopped on laps 16 to 19 on a 32-lap tank (tyre stints). A
        # 16-lap stint is short against the tank, but not against the class's first stops: it is this
        # car's guide (it was dropped as an early stop, and every car was taken to stay out). One stint
        # has no spread of its own: its next could be as short or long as the class's (laps 32 to 35).
        st = self.drive([car(0, 0.5), car(15, 0.97, in_pit=True), car(16, 0.05), car(31, 0.5)]).cars[5]
        self.assertEqual(st.lengths(), [16])
        cls = {"first": [16, 16, 17, 17, 18, 18, 19, 19], "first_open": 0}
        m = uc.rival_stop(st, cls, None, tank_laps=32.8)
        self.assertEqual((m.due, m.lo, m.hi, m.src), (32, 32, 35, "its stints"))
        # Well short of the class's first stops (three quarters of their middle): still an early stop.
        self.assertIsNone(uc.rival_stop(st, {"first": [24, 25, 25, 26], "first_open": 0}, None, tank_laps=32.8).due)

    def test_the_latest_a_tank_goes(self):
        # Seen from the start (every car starts full), or since its last stop: that plus a tank's laps.
        fresh = self.drive([car(0, 0.5), car(5, 0.5)]).cars[5]
        self.assertEqual(uc.tank_stop(fresh, 13.5), 13)
        stopped = self.drive([car(0, 0.5), car(8, 0.97, in_pit=True), car(9, 0.05), car(12, 0.5)]).cars[5]
        self.assertEqual(uc.tank_stop(stopped, 13.5), 22)
        late = self.drive([car(6, 0.5), car(8, 0.5)]).cars[5]          # first seen mid-stint: its fill not known
        self.assertIsNone(uc.tank_stop(late, 13.5))
        self.assertIsNone(uc.tank_stop(fresh, None))                     # no burn measured yet

    def test_an_early_stop_in_the_class(self):
        # Two cars stopped on laps 9 and 12 where earlier races here say 22 to 24 (or, with none, against
        # a 23-lap tank): early stops. The class's first stops of 16 to 19 on a 32-lap tank are not.
        self.assertTrue(uc.early_stops({"first": [9, 12], "first_open": 23}, {"first": [22, 23, 24]}, 23.0))
        self.assertTrue(uc.early_stops({"first": [9, 12], "first_open": 23}, None, 23.0))
        self.assertFalse(uc.early_stops({"first": [16, 17, 18, 19], "first_open": 0}, None, 32.8))
        self.assertFalse(uc.early_stops({"first": [], "first_open": 25}, None, 23.0))

    def test_a_first_stint_is_not_a_stint_length(self):
        # The class's stint lengths are stints between two stops: an early stopper's first 9 laps
        # once stood for every car's next stint.
        st = self.drive([car(0, 0.5), car(8, 0.97, in_pit=True), car(9, 0.05), car(12, 0.5)]).cars[5]
        self.assertEqual(st.between(), [])
        stats = uc.class_stops(self.drive([car(0, 0.5), car(8, 0.97, in_pit=True), car(9, 0.05), car(12, 0.5)]), [5])
        self.assertEqual(stats["lengths"], [])

    def test_a_car_past_the_laps_seen_is_overdue(self):
        st = self.drive([car(0, 0.5), car(16, 0.5)]).cars[5]
        m = uc.rival_stop(st, {"first": [12, 13, 14], "first_open": 0})
        self.assertTrue(m.overdue)
        self.assertIsNone(m.next_lap())

    def test_a_drive_through_is_not_a_stop(self):
        # C15: through the pit lane without standing still: its stint and tyres go on.
        seq = [(0.0, car(0, 0.5)), (100.0, car(6, 0.5)), (150.0, car(6, 0.97, in_pit=True, speed=60.0)),
               (160.0, car(7, 0.01, in_pit=True, speed=60.0)), (170.0, car(7, 0.05)), (300.0, car(8, 0.5))]
        st = self.drive(seq, timed=True).cars[5]
        self.assertEqual((st.stops, st.start, st.stands), ([], 0, []))
        self.assertEqual(st.age(), 9)

    def test_a_stop_that_kept_the_tyres_ends_the_stint_not_the_tyre_age(self):
        # C15: stood 10 s. The stint ends (a new load of fuel); the tyres wait for the stop's final
        # verdict (stopwatch.py), which Stints is handed (apply_tyres): kept, the tyre age goes on.
        seq = [(0.0, car(0, 0.5)), (100.0, car(6, 0.5)), (150.0, car(6, 0.97, in_pit=True, speed=60.0)),
               (155.0, car(7, 0.0, in_pit=True, speed=0.0)), (165.0, car(7, 0.0, in_pit=True, speed=0.0)),
               (170.0, car(7, 0.02, in_pit=True, speed=60.0)), (180.0, car(7, 0.05)), (300.0, car(8, 0.5))]
        stints = self.drive(seq, timed=True)
        st = stints.cars[5]
        self.assertEqual((st.stops, st.kept, st.stands, st.start), ([7], [None], [10.0], 0))   # verdict pending
        visits = stints.take_visits()
        self.assertEqual(len(visits), 1)
        v = visits[0][1]
        self.assertEqual((v["lap"], v["in_s"], v["box_s"], v["box_out_s"], v["out_s"], v["stood_s"]),
                         (7, 150.0, 155.0, 165.0, 180.0, 10.0))
        self.assertTrue(stints.apply_tyres(5, 7, 0))
        self.assertEqual((st.kept, st.start, st.age_known), ([True], 0, True))
        self.assertEqual(st.age(), 9)
        self.assertIn(("LMGT3", "stands", 10.0), stints.take_events())
        # New tyres: the tyre age starts again (the out-lap is age 1); a revision back to kept undoes it.
        self.assertTrue(stints.apply_tyres(5, 7, 4))
        self.assertEqual((st.kept, st.start), ([False], 7))
        stints.apply_tyres(5, 7, 0)
        self.assertEqual(st.start, 0)
        # Not known: age 0, flagged "age?"; two tyres: the age halved.
        stints.apply_tyres(5, 7, None)
        self.assertEqual((st.kept, st.start, st.age_known), ([None], 7, False))
        stints.apply_tyres(5, 7, 2, "front")
        self.assertEqual((st.kept, st.start, st.age_known, st.marks[0]["side"]), ([False], 4, True, "front"))
        self.assertFalse(stints.apply_tyres(5, 9, 4))                     # no stop on lap 9

    def test_the_stand_its_own_then_the_class_then_assumed(self):
        st = uc.CarStint(laps=5, in_pit=False, first_laps=0)
        self.assertEqual((uc.rival_stop(st, {}).stand_s, uc.rival_stop(st, {}).stand_from), (uc.RIVAL_SERVICE_S, "assumed"))
        m = uc.rival_stop(st, {"stands": [28.0, 30.0, 32.0, 31.0, 11.0]})
        self.assertEqual((m.stand_s, m.stand_from), (30.0, "class"))
        self.assertLess(m.stand_se, 5.0)                 # the middle half: one fuel-only stop does not swamp it
        st.stands = [25.0]
        self.assertEqual(uc.rival_stop(st, {"stands": [30.0, 31.0]}).stand_s, 25.0)

    def test_in_a_simulated_race(self):
        # Before a car has stopped, its next stop is from earlier races here; after, its own. Never
        # the player's ("your stints").
        logs = tempfile.TemporaryDirectory()
        self.addCleanup(logs.cleanup)
        warm(logs.name, lambda: Simulator(race_minutes=40, seed=1, tyre_fade_s=0.3, tyre_wear=2.0), 18)
        sim = Simulator(race_minutes=40, seed=1, tyre_fade_s=0.3, tyre_wear=2.0)
        eng = Engineer(log_dir=logs.name)
        seen = set()
        while sim.player.laps < 18:
            sim.step(1.0)
            state = eng.update(sim.snapshot())
            for r in (state["undercut"] or {}).get("rivals", []):
                seen.add((r["due_from"], r["stops"] > 0))
        self.assertIn(("history", False), seen)
        self.assertIn(("its stints", True), seen)
        self.assertFalse({src for src, _ in seen} - {"history", "its stints", "class", None})


class HistoryTests(unittest.TestCase):
    def test_the_class_stops_of_earlier_races_are_read_back(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / "spa"
            folder.mkdir()
            rows = [{"type": "session", "track": "Spa", "cls": "GT3", "race": True},
                    {"lap": 12, "field_stops": {"GT3": {"first": [12, 12], "stands": [30.1]}}},
                    {"lap": 13, "field_stops": {"GT3": {"first": [13], "stands": [29.0, 31.0]}, "LMP2": {"first": [20]}}}]
            (folder / "20260101-120000.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
            practice = [{"type": "session", "track": "Spa", "race": False}, {"lap": 3, "field_stops": {"GT3": {"first": [3, 3]}}}]
            (folder / "20260102-120000.jsonl").write_text("\n".join(json.dumps(r) for r in practice), encoding="utf-8")
            got = history.class_stops(d, "spa", "GT3")
            self.assertEqual(got, {"first": [12, 12, 13], "lengths": [], "stands": [29.0, 30.1, 31.0], "sessions": 1})
            self.assertIsNone(history.class_stops(d, "spa", "Hypercar"))
            self.assertIsNone(history.class_stops(d, "spa", "GT3", skip_file="20260101-120000.jsonl"))


    def test_earlier_races_of_another_length_or_tank_are_left_out(self):
        # Finding 2: history is only a guide when it was this kind of race: the same length (within
        # a quarter) and the same laps on a tank (within 15 %). Others are left out.
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / "spa"
            folder.mkdir()

            def race(name, race_s, tank, first):
                rows = [{"type": "session", "track": "Spa", "cls": "GT3", "race": True, "race_s": race_s},
                        {"lap": 12, "tank_laps": tank, "field_stops": {"GT3": {"first": first, "stands": [30.0]}}}]
                (folder / name).write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")

            race("20260101-120000.jsonl", 3600.0, 24.0, [22, 23])
            race("20260102-120000.jsonl", 9000.0, 24.0, [30, 31])       # a 2.5-hour race: not this one
            race("20260103-120000.jsonl", 3500.0, 16.0, [14, 15])       # another tank (fuel rules)
            got = history.class_stops(d, "spa", "GT3", race_s=3600.0, tank_laps=24.0)
            self.assertEqual(got["first"], [22, 23])
            self.assertEqual(history.class_stops(d, "spa", "GT3")["first"], [14, 15, 22, 23, 30, 31])

    def test_earlier_races_stopping_later_than_a_tank_goes_are_dropped(self):
        hist = {"first": [30, 31, 32], "lengths": [], "stands": [30.0]}
        self.assertIsNone(uc.check_history(hist, 24.0))                  # later than the tank can go
        self.assertIs(uc.check_history(hist, 31.0), hist)
        self.assertIs(uc.check_history(hist, None), hist)               # tank not known yet: kept


class OfferRuleTests(unittest.TestCase):
    def test_the_gap_at_their_stop_worked_by_hand(self):
        # 2.0 s behind now, half-way round lap 10; they are due at the end of lap 13. The player
        # laps in 100.0 s, 0.3 s slower each lap; they lap in 99.8 s, 0.4 s slower each lap.
        # Rest of this lap: 0.5 x 0.2 = 0.1. Laps 11, 12, 13: 0.2 - 0.1 x i for i = 1, 2, 3:
        # 0.1 + 0.0 - 0.1. So 2.0 + 0.1 + 0.0 = 2.1 s.
        self.assertAlmostEqual(uc.project_gap(2.0, (100.0, 0.3), (99.8, 0.4), 0.5, 10, 13), 2.1)

    def test_the_gain_worked_by_hand(self):
        # Two laps early on tyres 12 laps old fading 0.3 s a lap: 2 x 3.6 s. The 10 L put in two
        # laps sooner weigh 2 x 0.2 s; the out-lap on cold tyres 1.5 s; the player's stop is 2.0 s
        # longer than theirs (C2: a repair, a bigger fill); the earlier stop costs 0.5 s more later.
        # 7.2 - 0.4 - 1.5 - 2.0 - 0.5 = 2.8 s.
        self.assertAlmostEqual(uc.undercut_gain(laps_early=2, fade=0.3, age_at_stop=12, fuel_s_per_l=0.02,
                                                add_l=10.0, cold_s=1.5, extra_cost_s=0.5, stop_diff_s=2.0), 2.8)

    def test_the_uncertainty_worked_by_hand(self):
        # C7: the fade's (2 x 12 x 0.05 = 1.2), the fuel effect's (0.01 x 2 x (3 x 12 + 10) = 0.92),
        # the cold tyres' (1.0) and their stand's (2.0), together: root of the squares.
        se = uc.gain_se(laps_early=2, age_at_stop=12, fade_se=0.05, fuel_se=0.01, burn_l=3.0, add_l=10.0,
                        cold_se=1.0, stand_se=2.0)
        self.assertAlmostEqual(se, (1.2 ** 2 + 0.92 ** 2 + 1.0 ** 2 + 2.0 ** 2) ** 0.5, places=6)
        self.assertEqual(uc.t90(1), 3.078)
        self.assertEqual(uc.t90(7), 1.415)
        self.assertEqual(uc.t90(13), 1.356)                 # between rows: the smaller df's (wider)
        self.assertEqual(uc.t90(500), 1.282)
        self.assertEqual(uc.range_words(9.6, 20.4), "10-20 s")
        self.assertEqual(uc.range_words(-3.0, 0.4), "0 s")
        self.assertGreaterEqual(uc.OFFER_MIN_LAPS, 8)

    def test_out_p6_words(self):
        r = {"place": 9, "class_place": 6}
        self.assertEqual(uc.place_words(r, True), "Out P6 in class")
        self.assertEqual(uc.place_words(r, False), "Out P9")
        self.assertEqual(uc.place_words(None, True), "")
        # Not sure: one car either side, more, and the class's cars ahead with no stop known yet.
        self.assertEqual(uc.place_words(dict(r, lo=8, hi=9), False), "Out about P9")
        self.assertEqual(uc.place_words(dict(r, lo=6, hi=11), False), "Out P6 to P11")
        self.assertEqual(uc.place_words(dict(r, class_lo=6, class_hi=8), True), "Out P6 to P8 in class")
        self.assertEqual(uc.place_words(dict(r, unknown=3), False), "Out P9 if the cars ahead stay out")

    def test_after_the_stops_words(self):
        self.assertEqual(uc.after_words({"place": 4, "class_place": 3, "lo": 4, "hi": 5}, False),
                         "about P4 after the stops")
        self.assertEqual(uc.after_words({"place": 4, "class_place": 3, "lo": 3, "hi": 6}, False),
                         "P3 to P6 after the stops")
        self.assertEqual(uc.after_words({"place": 4, "class_place": 3, "class_lo": 2, "class_hi": 3}, True),
                         "about P3 after the stops")
        self.assertEqual(uc.after_words(None, False), "")


class CycleTests(unittest.TestCase):
    def test_the_place_after_the_stops_worked_by_hand(self):
        # The player comes out 300 s from now at 12.0 laps of time (100 s laps). Cars 2 and 3 are
        # then at 9.5 + 3.0 = 12.5 and 9.3 + 3.0 = 12.3: P3. Car 2 is due in at 350 s for 60 s (out
        # at 410 s), car 3 at 320 s for 120 s (out at 440 s). Once both are out (440.5 s): car 2 at
        # 9.5 + 4.405 - 0.6 = 13.305, car 3 at 9.3 + 4.405 - 1.2 = 12.505, the player at
        # 12.0 + 140.5/100 = 13.405. P1, an estimate.
        rivals = [Rival(2, "2", "GT3", 9.5, 100.0, stop_at_s=350.0, stop_s=60.0),
                  Rival(3, "3", "GT3", 9.3, 100.0, stop_at_s=320.0, stop_s=120.0)]
        f = Field(rivals, "GT3")
        self.assertEqual(f.rejoin(300.0, 12.0, 100.0)["place"], 3)
        cyc = f.cycle(300.0, 12.0, 100.0, None)
        self.assertEqual((cyc["place"], cyc["t_s"], cyc["cars"], cyc["estimate"]), (1, 440.5, ["2", "3"], True))
        # Only the cars due in before the player's next stop (330 s here: car 3 only; car 2's stop
        # still counts by the time car 3 is out).
        self.assertEqual(f.cycle(300.0, 12.0, 100.0, 330.0)["cars"], ["3"])
        self.assertIsNone(f.cycle(300.0, 12.0, 100.0, 310.0))          # none before 310 s

    def test_ahead_of_the_target_only_when_it_ends_up_behind(self):
        # The worked example above, with car 4 too: 11.0 laps of time, due in at 330 s for 30 s. Once
        # every car counted is out (440.5 s) the player is at 13.405: car 2 (13.305) is behind it,
        # car 4 (11.0 + 4.405 - 0.3 = 15.105) still ahead. "Ahead of #2" may be said, never "ahead of
        # #4" (the undercut's offer adds it only when target_behind holds: _after_target).
        rivals = [Rival(2, "2", "GT3", 9.5, 100.0, stop_at_s=350.0, stop_s=60.0),
                  Rival(3, "3", "GT3", 9.3, 100.0, stop_at_s=320.0, stop_s=120.0),
                  Rival(4, "4", "GT3", 11.0, 100.0, stop_at_s=330.0, stop_s=30.0)]
        eng = Engineer(log_dir=None)
        eng._rejoin_ctx = (Field(rivals, "GT3"), 12.0, 100.0)
        stop = {"lap": 12, "rejoin": {"place": 4, "class_place": 4, "t_s": 300.0}}
        behind = eng._after_target(SimpleNamespace(id=2), stop)   # only the car's id is read
        ahead = eng._after_target(SimpleNamespace(id=4), stop)
        self.assertEqual((behind["place"], behind["t_s"], behind["target_behind"]), (2, 440.5, True))
        self.assertEqual((ahead["place"], ahead["target_behind"]), (2, False))

    def test_rejoin_words_say_the_place_after_the_stops_as_an_estimate(self):
        take = {"rejoin": {"place": 14, "class_place": 9, "cycle": {"place": 4, "class_place": 3}}}
        self.assertEqual(rejoin_words(take, False), "Rejoin P14, about P4 after the stops.")
        self.assertEqual(rejoin_words(take, True), "Rejoin P9 in class, about P3 after the stops.")
        take["rejoin"]["cycle"] = None
        self.assertEqual(rejoin_words(take, False), "Rejoin P14.")
        # Finding 16: before any class stop and no earlier races, the cars ahead are taken to stay
        # out: said so, never as fact. Finding 7: cars stopping the same lap: a range.
        take["rejoin"].update(unknown=4)
        self.assertEqual(rejoin_words(take, False), "Rejoin P14 if the cars ahead stay out.")
        take["rejoin"].update(unknown=0, lo=11, hi=16)
        self.assertEqual(rejoin_words(take, False), "Rejoin P11 to P16.")
        take["rejoin"].update(lo=14, hi=15, cycle={"place": 6, "class_place": 4, "lo": 4, "hi": 8})
        self.assertEqual(rejoin_words(take, False), "Rejoin about P14, P4 to P8 after the stops.")

    def test_the_place_out_has_a_range_when_cars_stop_about_the_same_time(self):
        # Car 2 is due in at 290 s (a lap either way: 190-390 s), 0.5 laps of time ahead of where the
        # player comes out at 300 s: as early as it could stop it is behind, as late ahead. Car 3,
        # far ahead and due later: surely ahead. Car 4 (0.5 laps ahead) has no stop known: taken to
        # stay out, and said so (a stop of 60 s would put it behind).
        rivals = [Rival(2, "2", "GT3", 11.6, 100.0, stop_at_s=290.0, stop_s=60.0, stop_lo_s=190.0, stop_hi_s=390.0),
                  Rival(3, "3", "GT3", 14.0, 100.0, stop_at_s=900.0, stop_s=60.0),
                  Rival(4, "4", "GT3", 11.5, 100.0, unknown=True, stop_s=60.0)]
        r = Field(rivals, "GT3").rejoin(300.0, 14.0, 100.0)
        self.assertEqual((r["place"], r["lo"], r["hi"]), (4, 3, 4))
        self.assertEqual(r["unknown"], 1)
        # Its stand's spread works the same way: 60 s +/- 20 s at the line.
        rivals = [Rival(2, "2", "GT3", 11.55, 100.0, stop_at_s=0.0, stop_s=60.0, stand_se=20.0)]
        r = Field(rivals, "GT3").rejoin(300.0, 14.0, 100.0)
        self.assertEqual((r["place"], r["lo"], r["hi"]), (1, 1, 2))


def write_history(log_dir: str, track: str, cls: str, *, first=(), lengths=(), stands=(), game="sim") -> None:
    """An earlier race at `track`, as the app's lap log has it: the class's stops (field_stops)."""
    folder = Path(log_dir) / _slug(track)
    folder.mkdir(parents=True, exist_ok=True)
    rows = [{"type": "session", "track": track, "cls": cls, "game": game, "race": True},
            {"lap": 1, "field_stops": {cls: {"first": list(first), "lengths": list(lengths), "stands": list(stands)}}}]
    (folder / "20260101-120000.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")


def warm(log_dir: str, make_sim, until_lap: int) -> None:
    """An earlier run of the same race, logged by the app itself into `log_dir` (its own file)."""
    sim, eng = make_sim(), Engineer(log_dir=log_dir)
    eng._log_stamp = "20260101-000000"
    while sim.player.laps < until_lap:
        sim.step(1.0)
        eng.update(sim.snapshot())
        sim.follow(eng.orders)


def own_logs(log_dir):
    """A copy of the earlier race's logs for one race: a race under test writes its own lap log,
    which must not become the next race's history."""
    import shutil
    tmp = tempfile.TemporaryDirectory()
    if log_dir:
        shutil.copytree(log_dir, tmp.name, dirs_exist_ok=True)
    return tmp


def undercut_sim(seed=1, target_pace=-0.15, wear=2.0):
    """A 40-minute simulated race with tyres that fade 0.4 s a lap per lap of age (and wear out
    twice as fast as usual, so the first stop takes new tyres), the other Hypercars set well
    clear, and car 1 (it starts just ahead of the player) lapping `target_pace` s quicker than
    the player. Every stop stands exactly what the app's sums say."""
    sim = Simulator(race_minutes=40, seed=seed, exact_pits=True, exact_rival_pits=True, tyre_fade_s=0.4,
                    cold_tyre_s=1.0, fuel_s_per_l=0.02, tyre_wear=wear)
    p, t = sim.player, sim.cars[1]
    for c in sim.cars:
        c.fade = 0.4
        if c.cls == "Hypercar" and c is not p and c is not t:
            c.pace = p.pace + (3.0 if c.id > 2 else -3.0)
    t.pace = p.pace + target_pace
    return sim


def undercut_race(log_dir, seed=1, lock=False, *, target_pace=-0.15, voice=False, until_lap=None, wear=2.0,
                  tamper=None):
    """undercut_sim, the class's stops from an earlier run (`log_dir`). With `lock`, the driver locks
    the undercut on car 1 as soon as it is offered, the very plan shown. Runs until car 1 is back
    out after its stop (or `until_lap`). `tamper(sim, snap, state)` may change the next snapshot."""
    sim = undercut_sim(seed, target_pace, wear)
    logs = own_logs(log_dir)
    try:
        return _undercut_race(sim, logs.name if log_dir else None, lock, voice, until_lap, tamper)
    finally:
        logs.cleanup()


def _undercut_race(sim, log_dir, lock, voice, until_lap, tamper):
    eng, calls = Engineer(log_dir=log_dir), PitCalls()
    out = {"offers": [], "texts": [], "said": [], "locked": None, "recommended": set(), "plan_keys": set(),
           "next_stop_sources": set(), "states": [], "eng": eng}
    was_in = me_in = False
    state = None
    while not sim.finished:
        sim.step(0.5)
        snap = sim.snapshot()
        if tamper and state is not None:
            snap = tamper(sim, snap, state) or snap
        state = eng.update(snap)
        sim.follow(eng.orders)
        if state["player"]["in_pit"] and not me_in:
            out["player_stop_lap"] = state["player"]["lap"]           # into the pits on this lap
        me_in = state["player"]["in_pit"]
        if voice:
            out["said"] += calls.update(state)
        out["recommended"].add(state["call"]["recommended"])
        out["plan_keys"] |= {pl["key"] for pl in state["plans"]}
        out["next_stop_sources"].add((state["next_stop"]["source"], state["next_stop"]["plan_id"]))
        u = state["undercut"]
        a = (u or {}).get("attack") or {}
        if a.get("text") and (not out["texts"] or out["texts"][-1] != a["text"]):
            out["texts"].append(a["text"])
        if a.get("offered"):
            me = next(c for c in snap.cars if c.id == snap.player_id)
            out["offers"].append((state["player"]["lap"], a, u["plans"], me.lap_frac,
                                  state["pit_times"]["entry_frac"]))
            if lock and out["locked"] is None and a["target"]["id"] == 1:
                chosen = next(o for o in u["plans"] if o["id"] == "U")
                out["locked"], out["locked_plan"] = a["box_lap"], eng.select_plan("U", chosen)
        out["state"] = state
        if until_lap:
            out["states"].append({"undercut": state["undercut"], "guide": state["guide"], "plans": state["plans"]})
        if until_lap and state["player"]["lap"] >= until_lap:
            return out
        tc = next(c for c in snap.cars if c.id == 1)
        if was_in and not tc.in_pit:
            me = next(c for c in snap.cars if c.id == snap.player_id)
            out["ahead"] = me.place < tc.place
            return out
        was_in = tc.in_pit
    raise AssertionError("car 1 never stopped")


class UndercutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.logs = tempfile.TemporaryDirectory()
        warm(cls.logs.name, undercut_sim, 17)
        cls.plain = undercut_race(cls.logs.name, lock=False)
        cls.locked = undercut_race(cls.logs.name, lock=True, voice=True)

    @classmethod
    def tearDownClass(cls):
        cls.logs.cleanup()

    def test_it_is_offered_in_the_drivers_words(self):
        lap, attack, offers, _, _ = self.plain["offers"][0]
        self.assertRegex(attack["text"], OFFER)
        self.assertEqual(attack["target"]["id"], 1)
        # C1: their due lap and where it came from, carried into the text. Here from an earlier race.
        self.assertEqual(attack["due_from"], "history")
        self.assertIn(f"(lap {attack['due_lap']}, est. from earlier races here)", attack["text"])
        # C7: offered only when the low end of the gain beats the gap plus the margin; shown as a range.
        self.assertGreater(attack["gain_lo_s"], attack["gap_s"] + uc.UNDERCUT_MARGIN_S - uc.HOLD_S - 0.15)
        self.assertIn(f"Gain {uc.range_words(attack['gain_lo_s'], attack['gain_hi_s'])} on a", attack["text"])
        self.assertLessEqual(attack["gain_se_s"], uc.HOLD_SHARE * attack["gain_s"] + 0.05)
        self.assertEqual(attack["box_lap"], attack["due_lap"] - attack["laps_early"])
        # C2: both stops weighed: the player's real one against theirs (the lane and their stand).
        self.assertIsNotNone(attack["your_stop_s"])
        self.assertIsNotNone(attack["their_stop_s"])
        u = next(o for o in offers if o["id"] == "U")
        self.assertEqual((u["key"], u["name"]), ("undercut", f"Undercut #{attack['target']['number']}"))
        self.assertEqual(u["stops"][0]["lap"], attack["box_lap"])
        self.assertTrue(u["stops"][0]["new_tyres"])
        self.assertIn("rejoin", u["stops"][0])
        self.assertEqual((u["target"]["id"], u["due_from"]), (1, "history"))

    def test_no_box_lap_already_past_its_pit_entry(self):
        # C10: never "box this lap" once past this lap's pit entry.
        for lap, a, _, frac, entry in self.plain["offers"] + self.locked["offers"]:
            self.assertFalse(a["box_lap"] == lap and frac >= entry, (lap, a["box_lap"], frac, entry))

    def test_locking_it_passes_the_car_ahead_at_the_stops(self):
        self.assertFalse(self.plain["ahead"])                   # stopping when the plan says: still behind
        self.assertIsNotNone(self.locked["locked"])
        self.assertTrue(self.locked["ahead"])                   # boxing early: ahead after their stop

    def test_the_plan_locked_is_the_one_said(self):
        # C10: the very plan shown and said is locked, not one worked out a moment later.
        chosen = self.locked["locked_plan"]
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["stops"][0]["lap"], self.locked["locked"])

    def test_never_the_recommendation(self):
        # V2: with nothing locked the countdown follows the recommended plan, which is only ever
        # one of A, B, C; the offers are not even in `plans`.
        for race in (self.plain, self.locked):
            self.assertTrue(race["recommended"] <= {"A", "B", "C", None}, race["recommended"])
            self.assertFalse(race["plan_keys"] & {"undercut", "cover"})
        self.assertTrue({pid for src, pid in self.plain["next_stop_sources"] if src == "recommended"} <= {"A", "B", "C"})

    def test_locked_its_countdown_is_the_normal_box_countdown(self):
        lap = self.locked["locked"]
        # The once-a-lap gaps, the new best sectors and a local yellow ahead (yellows.py) are said too;
        # they are not about the stop.
        allowed = re.compile(r"^(Box in [35] laps\. .*|Box next lap\. .*|Box, box\. Box this lap\.|"
                             r"Box this lap\. .*|Rejoin " + PLACE + r" in class( if the cars ahead stay out)?(, (about P\d+|P\d+ to P\d+) "
                             r"after the stops)?\.|Tyre warning\. .*|"
                             r"Gap (ahead|behind) .*|Fastest sector \d, .*|"
                             r"Yellow in sectors? (one|two|three)( and (one|two|three))?\.|Yellow in all three sectors\.)$")
        for line in self.locked["said"]:
            self.assertRegex(line, allowed)
            self.assertNotIn("ndercut", line)
        self.assertTrue(any(line.startswith("Box this lap. ") and "All New " in line for line in self.locked["said"]))
        self.assertEqual(self.locked["player_stop_lap"], lap)  # into the pits on the undercut's lap

    def test_no_undercut_when_the_gain_does_not_beat_the_gap(self):
        far = undercut_race(self.logs.name, target_pace=-2.0, until_lap=11)
        texts = [t for t in far["texts"] if " will be " in t]
        self.assertTrue(texts, far["texts"])
        self.assertRegex(texts[-1], r"^No undercut: #\d+ will be \d+\.\d s ahead at their stop on lap \d+\. "
                                    r"Boxing [123] laps? early gains \d+(-\d+)? s\.$")
        self.assertFalse(far["offers"])

    def test_no_offer_against_a_much_quicker_car_ahead(self):
        race = undercut_race(self.logs.name, seed=1, target_pace=-1.4)
        self.assertFalse([a for _, a, _, _, _ in race["offers"] if a["target"]["id"] == 1], race["texts"])
        self.assertFalse(race["ahead"])

    def test_the_gap_at_their_stop_from_recent_laps(self):
        # Five laps each already moved to the lap in progress: their middle, and 1.25 x the
        # spread / root 5 (the standard error of a middle value).
        now, se = uc.pace_now([100.0, 100.2, 99.8, 100.4, 99.6])
        self.assertEqual(now, 100.0)
        self.assertAlmostEqual(se, 1.25 * 0.31623 / 5 ** 0.5, places=4)
        self.assertIsNone(uc.pace_now([100.0, 100.1]))

    def test_no_guess_without_an_earlier_race(self):
        # C1: with no earlier race and no class stops yet, car 1's stop is not known: no offer, and
        # the reason says so.
        race = undercut_race(None, until_lap=12)
        self.assertFalse(race["offers"])
        self.assertTrue(any("their next stop is not known yet" in t for t in race["texts"]), race["texts"])

    def test_under_a_full_course_yellow_or_with_the_pits_closed_no_offer(self):
        # C6: every car's stop is cheap under the yellow; with the pits closed nobody can box.
        def yellow(sim, snap, state):
            if state["player"]["lap"] >= 9:
                return replace(snap, extra=dict(snap.extra, full_course_yellow=True))
        race = undercut_race(self.logs.name, until_lap=12, tamper=yellow)
        self.assertFalse(race["offers"])
        self.assertIn("No undercut under the full-course yellow: every car's stop is cheap now.", race["texts"])

    def test_yellows_in_every_sector_with_no_full_course_yellow_leave_the_undercut_on(self):
        # Le Mans Ultimate (and this simulator) has no full-course yellow: a yellow in all three
        # sectors is three local yellows and nobody slows, so a stop is no cheaper and the undercut
        # is still worth offering. Up to 0.7.1 the flag alone switched it off ("every car's stop is
        # cheap now"). Only the game's reader can say the field is slowed (the test above).
        def yellow(sim, snap, state):
            if state["player"]["lap"] >= 9:
                return replace(snap, flag="yellow", yellow_sectors=[True, True, True])
        green = undercut_race(self.logs.name, until_lap=12)
        race = undercut_race(self.logs.name, until_lap=12, tamper=yellow)
        self.assertTrue(green["offers"])
        self.assertTrue(race["offers"], race["texts"])
        self.assertTrue(any(lap >= 9 for lap, *_ in race["offers"]), [o[0] for o in race["offers"]])
        self.assertEqual(race["plan_keys"], green["plan_keys"])
        said = " ".join(race["texts"]).lower()
        for words in ("yellow", "cheap"):
            self.assertNotIn(words, said)
        for s in race["states"]:
            for side in ("attack", "defence"):
                text = ((s["undercut"] or {}).get(side) or {}).get("text") or ""
                self.assertNotIn("yellow", text.lower())
            self.assertFalse(any("yellow" in (p.get("idea") or "").lower() for p in s["plans"]))

        def closed(sim, snap, state):
            if state["player"]["lap"] >= 9:
                return replace(snap, extra=dict(snap.extra, pits_open=False))
        race = undercut_race(self.logs.name, until_lap=12, tamper=closed)
        self.assertFalse(race["offers"])
        self.assertIn("No undercut: the pits are closed.", race["texts"])


class LockedCheckTests(unittest.TestCase):
    def test_a_locked_undercut_whose_car_boxes_first_is_called_off(self):
        # C4: car 1 is sent in a lap after the undercut is locked, before the player's box lap. The
        # lock is checked again every update: the warning, the plan to lock instead, said once.
        logs = tempfile.TemporaryDirectory()
        self.addCleanup(logs.cleanup)
        warm(logs.name, undercut_sim, 17)
        seen = {}

        def early(sim, snap, state):
            lk = state.get("guide")
            if lk and lk["key"] == "undercut" and not seen:
                seen["lap"] = state["player"]["lap"]
                sim.rival_stops[1] = {state["player"]["lap"]}            # in at the end of this lap
        race = undercut_race(logs.name, lock=True, voice=True, tamper=early, until_lap=14)
        checks = [s["undercut"]["locked_check"] for s in race["states"] if s["undercut"]
                  and (s["undercut"].get("locked_check") or {}).get("off")]
        self.assertTrue(checks, race["texts"])
        # Called off with what to do now: the lock goes back to the recommended plan at once, and the
        # call says which and when to box (C-finding 12: no countdown left on a lock that is off).
        n = race['locked_plan']['target']['number']
        self.assertRegex(checks[0]["text"], rf"^Undercut on #{n} off: they've boxed\. Now plan [ABC], "
                                            r"(box (this lap|next lap|lap \d+)|no stop)\.$")
        plan = re.search(r"Now plan ([ABC])", checks[0]["text"]).group(1)
        i = next(i for i, s in enumerate(race["states"]) if (s["undercut"] or {}).get("locked_check") is checks[0])
        after = [s["guide"] for s in race["states"][i + 1:i + 4] if s.get("guide")]
        self.assertTrue(after and all(g["key"] != "undercut" for g in after), after)
        self.assertEqual(after[0]["name"], next(p["name"] for p in race["states"][i]["plans"] if p["id"] == plan))
        guides = [s["guide"] for s in race["states"] if s["guide"] and s["guide"].get("warning")
                  and "off: they've boxed" in s["guide"]["warning"]]
        self.assertTrue(guides)
        self.assertIsNotNone(guides[0]["alt"])                   # the recommended plan, to lock instead
        said = [line for line in race["said"] if "off: they've boxed" in line]
        self.assertEqual(len(said), 1, race["said"])

    def test_the_calls_for_the_cover_and_the_lock_are_keyed_to_say_once(self):
        st = {"undercut": {"locked_check": {"off": True, "text": "Undercut on #93 off: they've boxed.", "target": 1,
                                            "box_lap": 11, "why": "boxed"},
                           "defence": {"reactive": True, "plan_id": "D", "text": "#12 has boxed. Cover: box this lap.",
                                       "rival": {"id": 4, "number": "12"}, "due_lap": 10, "box_lap": 10}}}
        got = uc_calls(st)
        self.assertEqual(sorted(got.values()), ["#12 has boxed. Cover: box this lap.", "Undercut on #93 off: they've boxed."])
        st["undercut"]["defence"]["box_lap"] = 11             # next lap now: the same call, not a new one
        self.assertEqual(set(uc_calls(st)), set(got))

    def test_the_cover_call_is_said_at_most_once_a_lap_and_taken_back_only_if_said(self):
        # Finding 14: two cars behind boxing the same lap: one cover call, the first. Finding 9: a
        # cover that no longer holds is taken back ("Cover on #12 off: ...") only after its call.
        calls = PitCalls()
        clock = iter(range(100, 10000))

        def st(defence, lap=10):
            return {"session": {"elapsed_s": float(next(clock)), "finished": False},
                    "player": {"id": 1, "lap": lap, "in_pit": False}, "cars": [{"id": 1, "frac": 0.2}],
                    "plans": [], "call": {"recommended": None}, "guide": None, "next_stop": {"phase": "done"},
                    "undercut": {"defence": defence}}

        one = {"reactive": True, "plan_id": "D", "text": "#12 has boxed. Cover: box this lap.",
               "rival": {"id": 4, "number": "12"}, "due_lap": 10, "box_lap": 10}
        two = dict(one, text="#7 has boxed. Cover: box this lap.", rival={"id": 5, "number": "7"})
        said = []
        for _ in range(6):
            said += calls.update(st(one))
        for _ in range(6):
            said += calls.update(st(two))
        withdrawn = dict(two, withdrawn={"id": 5, "due_lap": 10, "text": "Cover on #7 off: it no longer keeps you ahead."})
        for _ in range(6):
            said += calls.update(st(withdrawn))               # #7's cover was never said: nor is its taking back
        covers = [x for x in said if "has boxed" in x or "off:" in x]
        self.assertEqual(covers, ["#12 has boxed. Cover: box this lap."], said)
        said = []
        back = dict(one, withdrawn={"id": 4, "due_lap": 10, "text": "Cover on #12 off: it no longer keeps you ahead."})
        for _ in range(6):
            said += calls.update(st(back))
        self.assertEqual([x for x in said if "off:" in x], ["Cover on #12 off: it no longer keeps you ahead."])
        self.assertIn("cover_now", PitCalls.LIVE)
        self.assertIn("uc_off", PitCalls.AT_ONCE)
        off = {"id": 9, "due_lap": 10, "text": "Cover on #33 off: it no longer keeps you ahead."}
        self.assertEqual(uc_calls({"undercut": {"defence": {"withdrawn": off}}}),
                         {("cover_off", 9, 10): off["text"]})


class ReasonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.logs = tempfile.TemporaryDirectory()
        warm(cls.logs.name, undercut_sim, 17)

    @classmethod
    def tearDownClass(cls):
        cls.logs.cleanup()

    def test_the_usual_wear_is_judged_on_new_tyres_too(self):
        # C14: at the usual wear the plan's first stop keeps the tyres; the undercut is still worked
        # out on new tyres (follow_plan), never ruled out because the plan keeps them.
        race = undercut_race(self.logs.name, wear=1.0, until_lap=12)
        self.assertNotIn("No undercut: tyres not changed.", race["texts"])
        self.assertTrue(any(t.startswith(("Undercut #", "No undercut: #", "No undercut on #", "No undercut needed",
                                          "No undercut: boxing", "No undercut: no earlier"))
                            for t in race["texts"]), race["texts"])
        for _, a, offers, _, _ in race["offers"]:
            self.assertTrue(next(o for o in offers if o["id"] == "U")["stops"][0]["new_tyres"])

    def test_before_the_wear_rate_and_the_laps_are_there(self):
        texts = undercut_race(self.logs.name, until_lap=8)["texts"]
        # Until the wear rate is measured (when it is not yet), then until 8 clean laps on the set.
        need = [t for t in texts if t.startswith("Need")]
        self.assertTrue(need)
        for t in need:
            self.assertRegex(t, r"^Need 8 clean laps on this set \([0-7] so far\)\.$")
        self.assertFalse(set(texts) - set(need) - {"No undercut: tyre wear not measured yet."}, texts)

    def test_nothing_in_the_pits_or_after_the_finish(self):
        sim = Simulator(race_minutes=10, seed=1)
        eng = Engineer(log_dir=None)
        while not sim.finished:
            sim.step(1.0)
            state = eng.update(sim.snapshot())
            if state["player"]["in_pit"] and state["undercut"]:
                self.assertIsNone(state["undercut"]["attack"])
                self.assertEqual(state["undercut"]["plans"], [])
        self.assertIsNone(state["undercut"])

    def test_claude_is_told(self):
        # C14: the undercut and the cover go in Claude's summary (from the update before).
        race = undercut_race(self.logs.name, until_lap=11)
        got = race["eng"].summary(race["state"])["undercut"]
        self.assertEqual(set(got), {"attack", "defence", "locked_check"})
        self.assertTrue(got["attack"]["text"])
        self.assertIn("due_from", got["attack"])


def defence_sim(seed=1):
    """A 60-minute simulated race: car 3 starts just behind the player at much the same pace, but
    uses more energy, so its stints are shorter: in two laps before the player at both stops."""
    sim = Simulator(race_minutes=60, seed=seed, exact_pits=True, exact_rival_pits=True, tyre_fade_s=0.4,
                    cold_tyre_s=1.0, fuel_s_per_l=0.02, tyre_wear=2.0)
    p, b = sim.player, sim.cars[3]
    for c in sim.cars:
        c.fade = 0.4
        if c.cls == "Hypercar" and c is not p and c is not b:
            c.pace = p.pace + (3.0 if c.id > 3 else -3.0)
    b.pace, b.eburn = p.pace + 0.1, 8.6
    return sim


def defence_race(log_dir, seed=1, lock_from=None, voice=False):
    """defence_sim with an earlier run's stops; runs to lap 28. With `lock_from`, the driver locks
    the first cover offered from that lap on. Returns what was shown and who is ahead then."""
    sim = defence_sim(seed)
    logs = own_logs(log_dir)
    try:
        return _defence_race(sim, logs.name, lock_from, voice)
    finally:
        logs.cleanup()


def _defence_race(sim, log_dir, lock_from, voice):
    eng, calls = Engineer(log_dir=log_dir), PitCalls()
    out = {"risks": [], "locked": None, "recommended": set(), "said": [], "defences": []}
    while not sim.finished:
        sim.step(0.5)
        snap = sim.snapshot()
        state = eng.update(snap)
        sim.follow(eng.orders)
        if voice:
            out["said"] += calls.update(state)
        out["recommended"].add(state["call"]["recommended"])
        d = (state["undercut"] or {}).get("defence") or {}
        if d.get("text"):
            out["defences"].append((state["player"]["lap"], d))
        if d.get("risk"):
            out["risks"].append((state["player"]["lap"], d, state["undercut"]["plans"], state["next_stop"]["lap"]))
            if lock_from is not None and out["locked"] is None and d["plan_id"] == "D" \
                    and state["player"]["lap"] >= lock_from:
                eng.select_plan("D", next(o for o in state["undercut"]["plans"] if o["id"] == "D"))
                out["locked"] = d["box_lap"]
        me = next(c for c in snap.cars if c.id == snap.player_id)
        if me.laps >= 27 and me.lap_frac > 0.2:
            bc = next(c for c in snap.cars if c.id == 3)
            out["ahead"] = me.place < bc.place
            out["stops"] = me.pit_stops
            return out
    raise AssertionError("race too short")


class DefenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.logs = tempfile.TemporaryDirectory()
        warm(cls.logs.name, defence_sim, 17)
        cls.plain = defence_race(cls.logs.name, voice=True)
        cls.covered = defence_race(cls.logs.name, lock_from=15)

    @classmethod
    def tearDownClass(cls):
        cls.logs.cleanup()

    def test_the_risk_is_shown_with_the_cover(self):
        lap, d, offers, planned = next(r for r in self.plain["risks"] if r[0] >= 15 and not r[1]["reactive"])
        self.assertRegex(d["text"], RISK)
        self.assertEqual(d["rival"]["id"], 3)
        self.assertEqual(d["due_from"], "its stints")
        self.assertLess(d["box_lap"], planned)                  # due before the player's own stop
        # C5: the risk is the gain the car behind makes, against the gap less its uncertainty.
        self.assertGreater(d["gain_s"] + uc.UNDERCUT_MARGIN_S + uc.HOLD_S, d["gap_s"] - d["gap_se_s"])
        cover = next(o for o in offers if o["id"] == "D")
        self.assertEqual((cover["key"], cover["stops"][0]["lap"]), ("cover", d["box_lap"]))
        self.assertTrue(d["checked"])                           # C11: every class car behind within reach

    def test_covering_keeps_the_place(self):
        self.assertFalse(self.plain["ahead"])                   # not covered: it gets ahead
        self.assertIsNotNone(self.covered["locked"])
        self.assertTrue(self.covered["ahead"])                  # boxed on the same lap: still ahead
        for race in (self.plain, self.covered):
            self.assertTrue(race["recommended"] <= {"A", "B", "C", None})

    def test_a_car_behind_that_boxes_is_covered_at_once(self):
        # C3: car 3 boxes before the player at its second stop: "#n has boxed. Cover: box next lap."
        # (the player is past its pit entry by then), said once.
        reactive = [d for _, d in self.plain["defences"] if d["reactive"] and d["plan_id"] == "D"]
        self.assertTrue(reactive, [d["text"] for _, d in self.plain["defences"]][-5:])
        self.assertRegex(reactive[0]["text"], COVER_NOW)
        said = [line for line in self.plain["said"] if COVER_NOW.match(line)]
        self.assertEqual(len(said), 1, said)

    def test_a_fuel_only_stop_behind_is_not_covered(self):
        # Car 3 boxes before the player as before, but for fuel only: it stands 44 to 46 s (a full fill)
        # and keeps its tyres. The old rule (stood 0.9 of a tyre change: boxed) covered it; now it is
        # in the lane until it stands longer than its fill plus 0.6 of a tyre change, and out again its
        # verdict (the wear did not rise: kept, seen) says it did not react.
        sim = defence_sim()
        sim.rival_plans[3] = {"stand": (44.0, 46.0), "tyres": False}
        logs = own_logs(self.logs.name)
        try:
            race = _defence_race(sim, logs.name, None, False)
        finally:
            logs.cleanup()
        self.assertFalse([d["text"] for _, d in race["defences"] if d["reactive"]])


def drive_through(snap, car_id: int, lap: int):
    """The snapshot with car `car_id` driving through the pit lane at the end of `lap` (80 km/h,
    never standing): as a drive-through penalty looks to the app."""
    cars = []
    for c in snap.cars:
        if c.id == car_id and ((c.laps + 1 == lap and c.lap_frac >= PIT_ENTRY)
                               or (c.laps == lap and c.lap_frac < PIT_EXIT + 0.01)):
            c = dataclasses.replace(c, in_pit=True, speed_kph=80.0)
        cars.append(c)
    return dataclasses.replace(snap, cars=cars)


class DriveThroughTests(unittest.TestCase):
    """Findings 4 and 13: a drive-through is not a stop. The car behind serving one is not "boxed"
    (no cover call); the locked undercut's car serving one has not "boxed" (no call-off)."""

    def test_a_drive_through_behind_is_not_covered(self):
        sim, h = outcome_sim(4, "D")
        with tempfile.TemporaryDirectory() as logs:
            write_history(logs, sim.track.name, "LMP2", first=h["first"])
            eng, calls = Engineer(log_dir=logs), PitCalls()
            dt, said, texts, lap = None, [], [], 15
            while not sim.finished:
                sim.step(1.0)
                snap = sim.snapshot()
                me = next(c for c in snap.cars if c.id == snap.player_id)
                if dt is None and me.laps + 1 == lap and me.lap_frac > 0.5:
                    run = sorted([c for c in snap.cars if not c.in_pit and c.cls == me.cls],
                                 key=lambda c: -(c.laps + c.lap_frac))
                    dt = run[run.index(me) + 1]                          # the class car just behind
                if dt is not None:
                    snap = drive_through(snap, dt.id, lap)
                state = eng.update(snap)
                sim.follow(eng.orders)
                said += [str(x) for x in calls.update(state)]
                d = (state["undercut"] or {}).get("defence") or {}
                if d.get("text"):
                    texts.append(d["text"])
                if me.laps + 1 > lap + 2:
                    break
            self.assertIsNotNone(dt)
            n = dt.number
            self.assertFalse([t for t in texts if t.startswith(f"#{n} has boxed")], texts)
            self.assertFalse([x for x in said if f"#{n} has boxed" in x], said)
            self.assertEqual(eng.stints.cars[dt.id].stops, [])           # and its stint goes on

    def test_the_locked_undercuts_car_serving_a_drive_through_has_not_boxed(self):
        logs = tempfile.TemporaryDirectory()
        self.addCleanup(logs.cleanup)
        warm(logs.name, undercut_sim, 17)
        seen = {}

        def tamper(sim, snap, state):
            lk = state.get("guide")
            if lk and lk["key"] == "undercut" and "lap" not in seen:
                seen["lap"] = state["player"]["lap"]
            if "lap" in seen:
                return drive_through(snap, 1, seen["lap"])          # car 1 drives through this lap
            return snap

        race = undercut_race(logs.name, lock=True, voice=True, tamper=tamper, until_lap=13)
        self.assertIn("lap", seen)
        offs = [s["undercut"]["locked_check"] for s in race["states"] if s["undercut"]
                and (s["undercut"].get("locked_check") or {}).get("off")]
        self.assertFalse([o for o in offs if o.get("why") == "boxed"], offs)
        self.assertFalse([x for x in race["said"] if "they've boxed" in x], race["said"])


class GapTests(unittest.TestCase):
    def test_the_gap_does_not_jump_as_the_car_ahead_crosses_the_line(self):
        # Finding 10: the gap was worked out with each car's own lap age, so it dipped 2-3 s as the
        # car ahead crossed the line before the player. Both are taken at the same moment now.
        logs = tempfile.TemporaryDirectory()
        self.addCleanup(logs.cleanup)
        warm(logs.name, undercut_sim, 17)
        sim = undercut_sim()
        tmp = own_logs(logs.name)
        self.addCleanup(tmp.cleanup)
        eng = Engineer(log_dir=tmp.name)
        rows = []
        while not sim.finished and sim.player.laps < 12:
            sim.step(0.5)
            snap = sim.snapshot()
            state = eng.update(snap)
            sim.follow(eng.orders)
            a = (state["undercut"] or {}).get("attack") or {}
            t = next(c for c in snap.cars if c.id == 1)
            if (a.get("target") or {}).get("id") == 1 and a.get("gap_s") is not None and not t.in_pit:
                rows.append((t.laps, a["gap_s"], a.get("due_lap")))
        jumps = [abs(b[1] - a[1]) for a, b in zip(rows, rows[1:]) if b[0] != a[0] and a[2] == b[2]]
        self.assertGreaterEqual(len(jumps), 2, rows[-5:])
        self.assertLess(max(jumps), 0.5, jumps)              # (was 1.4 here, and 2-3 s in a close pack)


# -- the outcome tests (C9): what the driver is told against what happens --------------------
def outcome_sim(seed: int, mode: str) -> tuple[Simulator, dict]:
    """One class of 26 LMP2s, pace within 0.9 s, laps within 0.3 % of it, a 30 s pit lane, tyres that
    fade 0.5 s a lap per lap of age. The other cars on their own plans: five stop early (laps 9 to
    13), four keep their tyres (a fuel-only stop, 10 to 13 s), the rest stand 26 to 32 s. No exact
    pits: the game's estimate of the player's stop (as Le Mans Ultimate gives it) is all the app
    gets; the others' stops it learns as it sees them, and from an earlier race here (written in
    the lap log's form). For an undercut, car 1 laps 0.2 s quicker than the player and stands
    28 to 30 s."""
    rr = random.Random(f"plans {seed}")
    plans, stops = {}, {}
    ids = [i for i in range(26) if i != 2]
    rr.shuffle(ids)
    for i in ids[:5]:
        stops[i] = [rr.randint(9, 13)]
        plans[i] = {"stand": (26.0, 32.0)}
    for i in ids[5:9]:
        plans[i] = {"stand": (10.0, 13.0), "tyres": False}
    for i in ids[9:]:
        plans[i] = {"stand": (26.0, 32.0)}
    if mode == "U":
        plans[1] = {"stand": (28.0, 30.0)}
        stops.pop(1, None)
    sim = Simulator(race_minutes=55, seed=seed, grid=[("LMP2", 26)], pace_spread=0.004, lap_noise=(0.997, 1.003),
                    pit_lane_s=30.0, rival_plans=plans, rival_stops=stops, tyre_fade_s=0.5, cold_tyre_s=1.0,
                    fuel_s_per_l=0.02, tyre_wear=2.0, game_estimate=True)
    if mode == "U":
        sim.cars[1].pace = sim.player.pace - 0.2
    hist = {"first": [rr.randint(22, 24) for _ in range(12)]}
    return sim, hist


def outcome_race(seed: int, mode: str, hist: str = "match", cover: bool = False) -> dict | None:
    """Lock the first undercut ("U") or cover ("D") offered, the very plan said, and see what
    happens: the place the player comes out in (the "Out P_" said, with its range), the place once
    every car has stopped against the "after the stops" said (with its range), whether the plan's
    car is behind then, and any call-off. None when none is offered.

    Nothing is given to the app that a live race would not give it: the pit lane is not set (the
    app has only the game's estimate of the stop and its own measure once it has stopped), and the
    earlier race here is `hist`: "match" (its first stops as this race's), "early" or "late" (three
    laps off: another strategy that day), or "none". With `cover`, the plan's car boxes on the same
    lap as the player (it covers the undercut): "ahead of #n" cannot come true."""
    logs = tempfile.TemporaryDirectory()
    try:
        sim, h = outcome_sim(seed, mode)
        shift = {"match": 0, "early": -3, "late": 3, "none": None}[hist]
        if shift is not None:
            write_history(logs.name, sim.track.name, "LMP2", first=[f + shift for f in h["first"]])
        eng = Engineer(log_dir=logs.name)
        promise, was, checked = None, {}, 0
        while not sim.finished:
            sim.step(1.0)
            snap = sim.snapshot()
            state = eng.update(snap)
            sim.follow(eng.orders)
            u = state["undercut"] or {}
            checked = max(checked, len((u.get("defence") or {}).get("checked") or []))
            me = next(c for c in snap.cars if c.id == snap.player_id)
            if promise is None:
                o = next((x for x in u.get("plans") or [] if x["id"] == mode), None)
                if o is not None:
                    eng.select_plan(mode, o)
                    r, after = o["stops"][0]["rejoin"], o.get("after") or {}
                    promise = {"seed": seed, "mode": mode, "hist": hist, "cover": cover,
                               "out": r["place"], "out_lo": r.get("lo", r["place"]), "out_hi": r.get("hi", r["place"]),
                               "unknown": r.get("unknown", 0), "words": uc.place_words(r, False),
                               "target": o["target"]["id"], "text": o["idea"], "lap": state["player"]["lap"],
                               "box": o["stops"][0]["lap"],
                               "ahead_of": mode == "D" or bool(after.get("target_behind")),
                               "after": after.get("place"), "after_lo": after.get("lo"), "after_hi": after.get("hi")}
            elif (u.get("locked_check") or {}).get("off"):
                promise.setdefault("called_off", u["locked_check"]["text"])
            if promise and cover and "covered" not in promise:
                promise["covered"] = promise["box"]
                sim.rival_stops[promise["target"]] = {promise["box"]}  # it boxes on the player's lap
            if promise and "real_out" not in promise and was.get(me.id) and not me.in_pit:
                promise["real_out"] = me.place
            if promise and "real_out" in promise and \
                    all(c.pit_stops >= 1 and not c.in_pit for c in snap.cars if c.id != me.id):
                tc = next(c for c in snap.cars if c.id == promise["target"])
                promise.update(real_ahead_of=me.place < tc.place, real_after=me.place, checked=checked)
                return promise
            was = {c.id: c.in_pit for c in snap.cars}
        return promise
    finally:
        logs.cleanup()


def out_kept(p: dict, places: int = 1) -> bool:
    """The place out is within the range said ("Out P20 to P26"), give or take `places`. Said "if the
    cars ahead stay out" (`unknown` cars counted ahead with no stop known, each of which a stop would
    put behind), the range said goes that many places better ("Out P25 if the cars ahead stay out":
    P25, or as good as P1 with 24 such cars)."""
    return p["out_lo"] - p.get("unknown", 0) - places <= p["real_out"] <= p["out_hi"] + places


def after_kept(p: dict, places: int = 1) -> bool:
    """The place once every car has stopped is within the "after the stops" range said, give or take
    `places`; True when none was said."""
    return p["after"] is None or p["after_lo"] - places <= p["real_after"] <= p["after_hi"] + places


def promise_kept(p: dict, places: int = 1) -> bool:
    """Everything said came true: the place out, the place after the stops (each within its range
    and `places`), and the car it is about ("ahead of #n" for the undercut, the car covered for the
    cover) behind once every car has stopped; and a lock called off only when it would not have
    held."""
    return (out_kept(p, places) and after_kept(p, places) and (p["real_ahead_of"] or not p["ahead_of"])
            and not (p.get("called_off") and p["real_ahead_of"]))


class OutcomeTests(unittest.TestCase):
    """C9: one class of 26 cars within 0.9 s, mixed strategies, no exact pits and no pit lane given
    (the app measures its own): the undercut with the earlier race as this one and three laps
    early, the undercut's car covering it, and the cover with the earlier race as this one and
    with none. Measured (17 December 2026): every "after the stops" within its range; "ahead of #n"
    left out whenever it rested on earlier races only, and never said when it did not come true;
    no lock called off that would have held; the place out exactly the place said in 16 of 18
    locks: the other 2 are one race (with both histories) where cars on plans of their own made an
    early stop on the player's lap, which nothing could foresee (3 places better than said), and
    the call said "if the cars ahead stay out" (a car of the class had stopped early). Since 0.7.3
    (stopwatch.py) one more cover is offered, seed 7, of the same kind: 2 places better than said,
    with the same words."""
    RACES = ([("U", s, "match", False) for s in range(1, 13)] + [("U", s, "early", False) for s in (1, 3, 9, 11)]
             + [("U", s, "match", True) for s in (1, 3)]
             + [("D", s, "match", False) for s in range(1, 13)] + [("D", s, "none", False) for s in range(1, 7)])

    @classmethod
    def setUpClass(cls):
        cls.races = [p for p in (outcome_race(s, m, h, c) for m, s, h, c in cls.RACES) if p]

    def test_locks_were_made(self):
        self.assertGreaterEqual(len([p for p in self.races if p["mode"] == "U" and not p["cover"]]), 5)
        self.assertGreaterEqual(len([p for p in self.races if p["mode"] == "U" and p["cover"]]), 1)
        self.assertGreaterEqual(len([p for p in self.races if p["mode"] == "D"]), 8)
        for p in self.races:
            if p["mode"] == "U":
                self.assertRegex(p["text"], OFFER)
            else:
                self.assertTrue(RISK.match(p["text"]) or COVER_NOW.match(p["text"]), p["text"])

    def test_the_car_it_is_about_ends_up_behind(self):
        for p in self.races:
            self.assertTrue(p["real_ahead_of"] or not p["ahead_of"], p)
            if p["mode"] == "U" and p["cover"]:
                self.assertFalse(p["real_ahead_of"], p)       # covered: it stays ahead ...
                self.assertFalse(p["ahead_of"], p)            # ... and "ahead of #n" was not said

    def test_the_place_after_the_stops_is_within_what_was_said(self):
        said = [p for p in self.races if p["after"] is not None]
        self.assertGreaterEqual(len(said), 5)
        for p in said:
            self.assertTrue(after_kept(p), p)
            self.assertLessEqual(p["after_lo"], p["after"])
            self.assertLessEqual(p["after"], p["after_hi"])

    def test_no_lock_called_off_that_would_have_held(self):
        for p in self.races:
            self.assertFalse(p.get("called_off") and p["real_ahead_of"], p)

    def test_the_place_out_is_the_place_said(self):
        # The place said is where the car comes out, give or take one, in every lock but two races:
        # the cover at seed 6 (with either history), where three cars ahead on plans of their own
        # stopped early on the player's lap (lap 13, where earlier races here said 22 to 24, or with
        # none their tanks said 23), with nothing to show it: 3 places better than said. Two cars of
        # the class had stopped early by then (laps 9 and 12), so the call said so: "Out P25 if the
        # cars ahead stay out" (24 cars ahead a stop would put behind), a range that holds P22. Before:
        # 2 to 3 places off allowed in it and in seed 3, and every place out within its range only.
        # Seed 7 is the same kind of race: since 0.7.3 (the stand judged against the car's own fill,
        # stopwatch.py) its cover is offered on lap 11, said "if the cars ahead stay out" with 15
        # cars not known, and the car came out 2 places better than said.
        rows = [(p["mode"], p["seed"], p["hist"], p["out_lo"], p["out"], p["out_hi"], p["unknown"], p["real_out"])
                for p in self.races]
        for p in self.races:
            self.assertTrue(out_kept(p, places=0), (p, rows))            # within what was said, every one
            if abs(p["out"] - p["real_out"]) > 1:
                self.assertIn((p["mode"], p["seed"]), (("D", 6), ("D", 7)), (p, rows))
                self.assertIn("if the cars ahead stay out", p["words"])
                self.assertGreaterEqual(p["unknown"], p["out"] - p["real_out"])
        self.assertGreaterEqual(sum(abs(p["out"] - p["real_out"]) <= 1 for p in self.races), len(self.races) - 3, rows)

    def test_the_cover_looks_at_more_than_the_car_straight_behind(self):
        for p in self.races:
            if p["mode"] == "D":
                self.assertGreaterEqual(p["checked"], 2, p)       # C11

    def test_a_wrong_figure_would_fail(self):
        # The checks above are not loose: the same races with "after the stops" ten places out, with
        # "ahead of #n" said every time, or with the place out ten places off, fail.
        said = [p for p in self.races if p["after"] is not None]
        self.assertFalse(all(after_kept(dict(p, after_lo=p["after_lo"] + 10, after_hi=p["after_hi"] + 10)) for p in said))
        self.assertFalse(all(promise_kept(dict(p, ahead_of=True)) for p in self.races))
        for p in self.races:
            self.assertFalse(out_kept(dict(p, out_lo=p["out_lo"] + 10, out_hi=p["out_hi"] + 10), places=3)
                             and out_kept(dict(p, out_lo=p["out_lo"] - 10, out_hi=p["out_hi"] - 10), places=3))
        # The place said two places off either way is out in most of them.
        for d in (-2, 2):
            self.assertGreater(sum(abs(p["out"] + d - p["real_out"]) > 1 for p in self.races), len(self.races) // 2)


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pit = (WEB / "pit.html").read_text(encoding="utf-8")
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")

    def test_the_offers_are_cards_and_buttons_to_lock(self):
        self.assertIn("s.plans.concat(offers)", self.main)
        self.assertIn("s.plans.concat((s.undercut || {}).plans || [])", self.pit)
        self.assertIn("$('uc-why').textContent = a && !a.offered && a.text ? a.text : ''", self.main)
        # C4: the line stays while an undercut or cover is locked.
        self.assertIn("d.risk || (lockedKey === 'cover' && d.text) ? d.text : (a.offered || lockedKey === 'undercut') && a.text ? a.text", self.pit)
        # C1: each rival's due lap with where it came from; not known when it is not.
        self.assertIn("' stop not known'", self.main)
        self.assertIn("'class': ' (est., class)'", self.main)

    def test_every_undercut_field_the_pages_read_is_sent(self):
        logs = tempfile.TemporaryDirectory()
        self.addCleanup(logs.cleanup)
        warm(logs.name, undercut_sim, 17)
        state = undercut_race(logs.name, until_lap=12)["state"]
        u = state["undercut"]
        for page in (self.main, self.pit):
            for key in set(re.findall(r"\bf\.([a-z_]+)\b", page)) & {"s_per_lap", "se", "laps", "needed",
                                                                     "fuel_s_per_l", "fuel_from", "cold_tyre_s",
                                                                     "cold_from"}:
                self.assertIn(key, u["fade"])
            for key in set(re.findall(r"\ba\.([a-z_]+)\b", page)) & {"offered", "text"}:
                self.assertIn(key, u["attack"])
            for key in set(re.findall(r"\br\.([a-z_]+)\b", page)) & {"due_lap", "due_from", "overdue", "number",
                                                                     "fade_s_per_lap", "fade_from"}:
                self.assertIn(key, u["rivals"][0])
        self.assertIn("plans", u)
        self.assertIn("locked_check", u)


class ServerTests(unittest.TestCase):
    def test_the_lock_over_http_says_what_happened(self):
        # C12: nothing on offer is not locked: 409 and locked null, and nothing changes.
        app = App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None, use_claude=False)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        base = f"http://127.0.0.1:{httpd.server_address[1]}"

        def post(body):
            req = urllib.request.Request(base + "/api/select", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=5) as resp:
                    return resp.status, json.loads(resp.read())
            except urllib.error.HTTPError as err:
                return err.code, json.loads(err.read())

        self.assertEqual(post({"id": "U"}), (409, {"ok": False, "locked": None, "error": "plan U is not on offer"}))
        self.assertEqual(post({"id": "D"})[0], 409)
        self.assertEqual(post({"id": "Z"})[0], 400)
        self.assertEqual(post({"id": None}), (200, {"ok": True, "locked": None}))
        self.assertIsNone(app.engineer._select or None)

    def test_a_tap_on_an_offer_that_has_moved_on_locks_nothing(self):
        # Finding 6: the page sends the car and the box lap it showed; the offer has moved on to
        # another car (or lap) since: 409, nothing locked. The same car and lap: locked.
        app = App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None, use_claude=False)
        offer = {"id": "U", "key": "undercut", "name": "Undercut #93", "stops": [{"lap": 11}], "save_pct": 0,
                 "target": {"id": 1, "number": "93"}}
        app.engineer._shown_plans, app.engineer._shown_offers = [], [offer]
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        base = f"http://127.0.0.1:{httpd.server_address[1]}"

        def post(body):
            req = urllib.request.Request(base + "/api/select", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=5) as resp:
                    return resp.status, json.loads(resp.read())
            except urllib.error.HTTPError as err:
                return err.code, json.loads(err.read())

        self.assertEqual(post({"id": "U", "target": 4, "box_lap": 11}),
                         (409, {"ok": False, "locked": None, "error": "plan U has changed: now #93, box lap 11"}))
        self.assertEqual(post({"id": "U", "target": 1, "box_lap": 12})[0], 409)
        self.assertFalse(app.engineer._select)
        self.assertEqual(post({"id": "U", "target": 1, "box_lap": 11}), (200, {"ok": True, "locked": "U"}))
        self.assertIs(app.engineer._select, offer)

    def test_the_pages_send_the_car_and_lap_they_showed(self):
        main = (WEB / "index.html").read_text(encoding="utf-8")
        pit = (WEB / "pit.html").read_text(encoding="utf-8")
        self.assertIn("body.target = +card.dataset.target; body.box_lap = +card.dataset.box || null;", main)
        self.assertIn("body.target = q.target.id; body.box_lap = q.stops[0] ? q.stops[0].lap : null;", pit)

    def test_an_offer_no_longer_shown_is_not_locked(self):
        eng = Engineer(log_dir=None)
        self.assertIsNone(eng.select_plan("U"))                 # nothing on offer
        self.assertIsNone(eng._select)

    def test_the_plan_chosen_is_the_one_locked(self):
        # C10: the plan the key said is locked as it was said, even if worked out again since.
        eng = Engineer(log_dir=None)
        said = {"id": "U", "key": "undercut", "name": "Undercut #93", "stops": [{"lap": 11}], "save_pct": 0,
                "target": {"id": 1, "number": "93"}}
        eng._shown_offers = [dict(said, stops=[{"lap": 12}])]   # worked out again a moment later
        self.assertIs(eng.select_plan("U", said), said)
        self.assertIs(eng._select, said)

    def test_already_locked_means_the_same_car_and_lap(self):
        app = App(lambda: Simulator(race_minutes=30), log_dir=None, use_claude=False)
        eng = app.engineer
        offer = {"id": "U", "key": "undercut", "name": "Undercut #93", "stops": [{"lap": 11}], "save_pct": 0,
                 "target": {"id": 1, "number": "93"}}
        eng._shown_plans, eng._shown_offers = [], [offer]
        eng._locked = {"key": "undercut", "target": {"id": 1, "number": "93"}, "stop_lap": 11}
        self.assertEqual(app.key_action("undercut")[1], "Undercut is locked already. Box lap 11.")
        eng._locked = {"key": "undercut", "target": {"id": 4, "number": "7"}, "stop_lap": 11}
        self.assertEqual(app.key_action("undercut")[1], "Undercut locked. Box lap 11.")
        self.assertIs(eng._select, offer)


class SimulatorTests(unittest.TestCase):
    def test_the_new_options_are_off_by_default_and_the_race_is_the_same(self):
        plain = Simulator(race_minutes=20, seed=4)
        same = Simulator(race_minutes=20, seed=4, exact_rival_pits=False, tyre_fade_s=0.0, cold_tyre_s=0.0,
                         fuel_s_per_l=0.0, tyre_wear=1.0, grid=None, pace_spread=None, lap_noise=None,
                         pit_lane_s=None, rival_plans=None, game_estimate=False)
        faded = Simulator(race_minutes=20, seed=4, tyre_fade_s=0.3)
        for _ in range(800):
            for s in (plain, same, faded):
                s.step(0.5)
        snap = lambda s: [(c.laps, round(c.lap_frac, 9), c.pit_stops) for c in s.snapshot().cars]
        self.assertEqual(snap(plain), snap(same))
        self.assertNotEqual(snap(plain), snap(faded))           # the fade does slow them
        self.assertTrue(all(0.85 * 0.3 <= c.fade <= 1.15 * 0.3 for c in faded.cars))

    def test_the_outcome_options(self):
        sim, _ = outcome_sim(1, "U")
        self.assertEqual(len(sim.cars), 26)
        self.assertTrue(all(c.cls == "LMP2" for c in sim.cars))
        paces = [c.pace for c in sim.cars if c is not sim.player and c.id != 1]
        self.assertLess(max(paces) - min(paces), 1.0)
        self.assertAlmostEqual(sim.lane_loss_s, 30.0, delta=0.05)
        est = sim.snapshot().extra["pit_menu_estimate"]
        self.assertEqual(set(est), {"total", "fuel", "ve", "tires", "driverSwap"})
        self.assertNotIn("pit_times", sim.snapshot().extra)     # no lane figure: as Le Mans Ultimate

    def test_fade_cold_tyres_and_fuel_weight_on_the_lap_time(self):
        def lap_time(**kw):
            sim = Simulator(race_minutes=20, seed=5, **kw)
            p = sim.player
            while p.laps < 3:
                sim.step(0.05)
            # One lap with no random part: tyres 5 laps old, 50 L on board.
            p.lap_target, p.tyre_age, p.fuel = p.pace, 5.0, 50.0
            p.fade = kw.get("tyre_fade_s", 0.0)
            while p.laps == 3:
                sim.step(0.05)
            return p.last_lap, (50.0 + p.fuel) / 2
        base, _ = lap_time()
        # Tyres 5 to 6 laps old: 5.5 x 0.4 s. And 0.02 s for each litre on board mid-lap.
        self.assertAlmostEqual(lap_time(tyre_fade_s=0.4)[0] - base, 0.4 * 5.5, delta=0.15)
        heavy, mid = lap_time(fuel_s_per_l=0.02)
        self.assertAlmostEqual(heavy - base, 0.02 * mid, delta=0.15)

    def test_rivals_stand_for_what_they_take(self):
        # Car 9 (an LMP2, no virtual energy) on fresh tyres with 30 L in a 75 L tank: the hose and
        # 45 L at 2.2 L/s. Without exact_rival_pits it is the 30 s the rejoin sums assume.
        sim = Simulator(race_minutes=20, seed=4, exact_pits=True, exact_rival_pits=True)
        rival = sim.cars[9]
        self.assertEqual((rival.cls, rival.energy), ("LMP2", None))
        rival.fuel = 30.0
        self.assertAlmostEqual(sim._stop_time(rival), 8.0 + 45.0 / 2.2)
        self.assertEqual(Simulator(race_minutes=20, seed=4, exact_pits=True)._stop_time(rival), 30.0)

    def test_tyre_wear_scales(self):
        sim = Simulator(race_minutes=20, seed=4, tyre_wear=2.0)
        plain = Simulator(race_minutes=20, seed=4)
        self.assertEqual([round(w, 9) for w in sim.player.wear], [round(2 * w, 9) for w in plain.player.wear])


if __name__ == "__main__":
    unittest.main()
