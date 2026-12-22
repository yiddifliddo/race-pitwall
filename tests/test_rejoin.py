"""Where the player comes back out after a stop (rejoin.py, and its use in the Engineer, the
voice and the pages).

Every stop of every plan, and of the locked plan, carries `rejoin`: the place and class place
the car comes out in, and the cars just ahead and behind with the gaps. The other cars are
taken to stay out, except a car in the pit lane now. The made-up cars below use the lap
profile's starting rule (distance as time), so a car at lap 10 and 0.5 of a lap round is 10.5
laps of time into its race.
"""
from __future__ import annotations

import re
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from race_engineer.engineer import Engineer
from race_engineer.model import CarSnap, Snapshot
from race_engineer.pitcalls import PitCalls, next_stop, rejoin_words
from race_engineer.plans import Assumptions
from race_engineer.rejoin import (LANE_SE_S, PARKED_S, RIVAL_SERVICE_S, Field, Rival, after_box_unseen, own_cost_se,
                                  pit_lane_car, place_phrase, player_in_pit)
from race_engineer.simulator import PIT_ENTRY, Simulator

WEB = Path(__file__).resolve().parents[1] / "race_engineer" / "web"
# With the range of the place (lo, hi; class_lo, class_hi: cars stopping about the same time) and
# `unknown`, the class's cars counted ahead with no stop known yet (their stops would put them behind).
REJOIN_KEYS = {"place", "class_place", "ahead", "behind", "class_ahead", "class_behind", "t_s",
               "lo", "hi", "class_lo", "class_hi", "unknown"}
# A plan's stop also carries `cycle`: the place once the cars ahead that are due in have stopped
# (None unless that is better than the place it comes out in). Field.rejoin itself does not.
STOP_REJOIN_KEYS = REJOIN_KEYS | {"cycle"}


def car(car_id, place, laps, frac, *, cls="LMGT3", in_pit=False, speed=200.0, best=None):
    return CarSnap(id=car_id, number=str(car_id * 11), driver=f"Driver {car_id}", cls=cls, place=place,
                   laps=laps, lap_frac=frac, x=0.0, y=0.0, speed_kph=speed, in_pit=in_pit, best_lap_s=best)


def snapshot(t, cars):
    return Snapshot(elapsed_s=t, time_left_s=3600.0 - t, flag="green", yellow_sectors=[False] * 3, cars=cars,
                    player_id=1, fuel_l=60.0, fuel_capacity_l=100.0, energy_pct=None, track_name="Test Ring",
                    track_length_m=5000.0)


class Field5:
    """The player (car 1) at lap 10 and half a lap round, 100 s laps; five other cars."""
    PACE = {2: 100.0, 3: 100.0, 4: 95.0, 5: 105.0, 6: 100.0}

    @staticmethod
    def cars(classes=None):
        classes = classes or {}
        spots = {1: (10, 0.5), 2: (11, 0.0), 3: (10, 0.2), 4: (10, 0.0), 5: (9, 0.9), 6: (9, 0.5)}
        order = sorted(spots, key=lambda i: -(spots[i][0] + spots[i][1]))
        return [car(i, order.index(i) + 1, *spots[i], cls=classes.get(i, "LMGT3")) for i in spots]


def rejoins(cars, stops, *, paces=None, ref=100.0, save_pct=0.0, t=1000.0, eng=None):
    """Put `cars` through an Engineer (so it knows where they are), give the cars their pace, and
    work out the rejoin for each of `stops` ([(lap, est_stop_s), ...]) as one plan."""
    eng = eng or Engineer(log_dir=None)
    snap = snapshot(t, cars)
    eng.update(snap)
    for cid, pace in (paces or {}).items():
        eng._car_laps[cid][2].append(pace)
    plan = {"stops": [{"lap": lap, "est_stop_s": est} for lap, est in stops], "save_pct": save_pct}
    order = sorted(snap.cars, key=lambda c: c.place)
    player = next(c for c in snap.cars if c.id == 1)
    eng._add_rejoins(snap, order, player, ref, Assumptions(), [plan], None)
    return [s["rejoin"] for s in plan["stops"]]


class HandWorkedTests(unittest.TestCase):
    def test_a_stop_worked_by_hand(self):
        # The player is P2 at lap 10.5 and stops at the end of lap 12 for 60 s (pit lane and
        # standing). It gets there in 1.5 laps x 100 s = 150 s and comes out 60 s later: 210 s
        # from now, where it would have been at that line without the stop (12.0).
        # The others, 210 s on at their own pace:
        #   car 2: 11.0 + 210/100 = 13.10   ahead
        #   car 3: 10.2 + 210/100 = 12.30   ahead
        #   car 4: 10.0 + 210/95  = 12.21   ahead (the nearest: 0.21 lap at the player's 100 s = 21.1 s)
        #   car 5:  9.9 + 210/105 = 11.90   behind (0.10 lap at its own 105 s = 10.5 s)
        #   car 6:  9.5 + 210/100 = 11.60   behind
        r = rejoins(Field5.cars(), [(12, 60)], paces=Field5.PACE)[0]
        self.assertEqual((r["place"], r["class_place"]), (4, 4))
        self.assertEqual(r["ahead"], {"id": 4, "number": "44", "cls": "LMGT3", "gap_s": 21.1})
        self.assertEqual(r["behind"], {"id": 5, "number": "55", "cls": "LMGT3", "gap_s": 10.5})
        self.assertEqual((r["class_ahead"], r["class_behind"]), (r["ahead"], r["behind"]))
        self.assertEqual(set(r), STOP_REJOIN_KEYS)
        self.assertIsNone(r["cycle"])                   # nobody here is due to stop

    def test_later_stops_count_the_time_lost_at_the_earlier_ones(self):
        # Second stop at the end of lap 20 for 50 s: 9.5 laps x 100 s + 60 s + 50 s = 1060 s.
        # Car 2 is then at 11.0 + 1060/101 = 21.495, 149.5 s up the road (without the first
        # stop's 60 s it would have been 21.0, 100 s).
        first, second = rejoins([car(1, 2, 10, 0.5), car(2, 1, 11, 0.0)], [(12, 60), (20, 50)], paces={2: 101.0})
        self.assertEqual(second["ahead"]["gap_s"], 149.5)
        self.assertEqual(first["ahead"]["gap_s"], round((11.0 + 210 / 101 - 12.0) * 100, 1))

    def test_a_plan_that_saves_fuel_laps_slower(self):
        # Saving 10% costs 0.09 s a lap per 1%: 100.9 s laps, so 1.5 x 100.9 + 60 = 211.35 s.
        # Car 3: 10.2 + 211.35/100 = 12.3135, 0.3135 lap ahead at the player's 100.9 s.
        r = rejoins([car(1, 1, 10, 0.5), car(3, 2, 10, 0.2)], [(12, 60)], paces={3: 100.0}, save_pct=10.0)[0]
        self.assertEqual(r["ahead"]["gap_s"], 31.6)

    def test_a_car_with_no_laps_of_its_own_goes_at_its_class_pace(self):
        # Car 5 has no ordinary lap yet. The others in its class go at 100, 104, 95 and 110 s, so
        # it is taken at their middle, 102 s: 9.9 + 210/102 = 11.959, behind the player by
        # 0.041 lap at 102 s = 4.2 s. (At the 105 s it really does, it would be 10.5 s back.)
        r = rejoins(Field5.cars(), [(12, 60)], paces={2: 100.0, 3: 104.0, 4: 95.0, 6: 110.0})[0]
        self.assertEqual((r["behind"]["id"], r["behind"]["gap_s"]), (5, 4.2))
        self.assertEqual((r["place"], r["ahead"]["id"]), (4, 4))           # car 4 at 12.211, car 3 at 12.219

    def test_unknown_with_no_pace_yet(self):
        self.assertEqual(rejoins(Field5.cars(), [(12, 60)], ref=None), [None])


class FieldTests(unittest.TestCase):
    def test_more_than_one_class(self):
        # Cars 2 and 4 are Hypercars: overall the player comes out P4 as before; in its class
        # only car 3 is ahead (30.0 s up the road), so P2 in class. Behind it, overall and in
        # class, is car 5.
        r = rejoins(Field5.cars({2: "Hypercar", 4: "Hypercar"}), [(12, 60)], paces=Field5.PACE)[0]
        self.assertEqual((r["place"], r["class_place"]), (4, 2))
        self.assertEqual((r["ahead"]["id"], r["ahead"]["cls"]), (4, "Hypercar"))
        self.assertEqual(r["class_ahead"], {"id": 3, "number": "33", "cls": "LMGT3", "gap_s": 30.0})
        self.assertEqual(r["class_behind"]["id"], 5)

    def test_lapped_cars_are_placed_by_laps_not_by_the_road(self):
        # The player comes out at 12.0, on the line. Just ahead of it on the road is a car a lap
        # down (11.05); just behind it on the road is the leader, a lap up (12.97). The race
        # order is what counts: the leader is ahead, the lapped car behind.
        cars = [Rival(2, "2", "LMGT3", 11.05, 100.0),       # lapped: on the road 5 s ahead
                Rival(3, "3", "LMGT3", 12.97, 100.0),       # the leader: on the road 3 s behind
                Rival(4, "4", "LMGT3", 12.30, 100.0),       # on the same lap, 30 s ahead
                Rival(5, "5", "LMGT3", 11.98, 100.0)]       # on the same lap, 2 s behind
        r = Field(cars, "LMGT3").rejoin(0.0, 12.0, 100.0)
        self.assertEqual(r["place"], 3)                      # behind the leader and car 4
        self.assertEqual((r["ahead"]["id"], r["ahead"]["gap_s"]), (4, 30.0))
        self.assertEqual((r["behind"]["id"], r["behind"]["gap_s"]), (5, 2.0))

    def test_the_player_leading(self):
        cars = [Rival(2, "2", "LMGT3", 11.5, 100.0), Rival(3, "3", "LMGT3", 11.0, 100.0)]
        r = Field(cars, "LMGT3").rejoin(0.0, 12.0, 100.0)
        self.assertEqual((r["place"], r["class_place"], r["ahead"], r["class_ahead"]), (1, 1, None, None))
        self.assertEqual((r["behind"]["id"], r["behind"]["gap_s"]), (2, 50.0))
        # Back at that line 70 s from now instead (a longer stop): car 2, half a lap behind, has
        # gone by, and is 0.2 lap up the road.
        r = Field(cars, "LMGT3").rejoin(70.0, 12.0, 100.0)
        self.assertEqual((r["place"], r["ahead"]["id"], r["ahead"]["gap_s"]), (2, 2, 20.0))

    def test_a_car_due_to_stop_first_loses_its_stop(self):
        # Car 2, 0.3 lap up the road, is due to stop 50 s from now, and its stop costs 62 s. The
        # player is back at 12.0 210 s from now: car 2 is then at 11.8 + 210/100 - 62/100 = 13.28
        # (ahead); with a stop it has not reached yet by then (due in 300 s), 13.9.
        due = Rival(2, "2", "LMGT3", 11.8, 100.0, stop_at_s=50.0, stop_s=62.0)
        later = Rival(2, "2", "LMGT3", 11.8, 100.0, stop_at_s=300.0, stop_s=62.0)
        self.assertEqual(Field([due], "LMGT3").rejoin(210.0, 12.0, 100.0)["ahead"]["gap_s"], 128.0)
        self.assertEqual(Field([later], "LMGT3").rejoin(210.0, 12.0, 100.0)["ahead"]["gap_s"], 190.0)
        # Only part of its stop by then: still in the pit lane 20 s after going in.
        part = Rival(2, "2", "LMGT3", 11.8, 100.0, stop_at_s=190.0, stop_s=62.0)
        self.assertEqual(Field([part], "LMGT3").rejoin(210.0, 12.0, 100.0)["ahead"]["gap_s"], 170.0)

    def test_a_car_past_its_due_lap_is_not_counted_as_stopping(self):
        from race_engineer.undercut import CarStint, next_stop_lap, rival_stop
        def due(st, cls=None, hist=None):
            return next_stop_lap(st, rival_stop(st, cls or {}, hist))
        st = CarStint(laps=20, in_pit=False, first_laps=0, stops=[10])       # one 10-lap stint seen
        self.assertEqual(due(CarStint(laps=17, in_pit=False, first_laps=0, stops=[10])), 20)
        self.assertIsNone(due(st))                                           # lap 21 already: more in hand
        self.assertIsNone(due(CarStint(laps=5, in_pit=False, first_laps=3)))   # nothing to go on
        # No stop of its own: never the player's plan. The class's first stops, else earlier races.
        fresh = CarStint(laps=5, in_pit=False, first_laps=0)
        self.assertIsNone(due(fresh))
        self.assertEqual(due(fresh, {"first": [12, 13], "first_open": 2}), 13)
        self.assertEqual(due(fresh, None, {"first": [11, 12, 12]}), 12)

    def test_alone(self):
        r = Field([], "LMGT3").rejoin(30.0, 5.0, 100.0)
        self.assertEqual((r["place"], r["class_place"], r["ahead"], r["behind"]), (1, 1, None, None))


class PitLaneTests(unittest.TestCase):
    def test_a_car_in_the_pit_lane_now_is_counted_with_its_stop(self):
        # Car 2 went into the pits 5 s ago at 10.55, just ahead of the player (10.5), and stands
        # in its box. Its stop is taken to cost 32 s of pit lane and 30 s standing: 62 s from
        # going in, so 57 s from now. The player stops at the end of lap 12 for 40 s: 190 s
        # from now. Car 2 is then at 10.55 + (190 - 57)/100 = 11.88: behind, 12.0 s back.
        # Taken to stay out it would have been 1.9 laps on from 10.553: 12.45, ahead.
        # (It is seen on the track first, for a few seconds: a car first seen already in the pit lane,
        # or in it a moment after the app first saw it, did not go in then.)
        eng = Engineer(log_dir=None)
        eng.update(snapshot(995.0, [car(1, 2, 10, 0.45), car(2, 1, 10, 0.50)]))
        eng.update(snapshot(999.0, [car(1, 2, 10, 0.49), car(2, 1, 10, 0.54)]))
        eng.update(snapshot(1000.0, [car(1, 2, 10, 0.5), car(2, 1, 10, 0.55, in_pit=True, speed=60.0)]))
        r = rejoins([car(1, 2, 10, 0.5), car(2, 1, 10, 0.553, in_pit=True, speed=0.0)], [(12, 40)],
                    paces={2: 100.0}, t=1005.0, eng=eng)[0]
        self.assertEqual(RIVAL_SERVICE_S, 30.0)
        self.assertEqual((r["place"], r["ahead"]), (1, None))
        self.assertEqual((r["behind"]["id"], r["behind"]["gap_s"]), (2, 12.0))
        out = rejoins([car(1, 2, 10, 0.5), car(2, 1, 10, 0.553)], [(12, 40)], paces={2: 100.0}, t=1005.0)[0]
        self.assertEqual((out["place"], out["ahead"]["id"]), (2, 2))           # on track: ahead

    def test_a_stop_that_overruns_or_a_car_parked_in_the_garage(self):
        kw = dict(went_in_s=1000.0, x_in=10.55, x_now=10.6, stop_s=62.0)
        self.assertEqual(pit_lane_car(now_s=1010.0, standing=True, **kw), (10.55, 52.0, False))
        # Still standing after 80 s: the stop costs at least that, and the car is not out yet.
        self.assertEqual(pit_lane_car(now_s=1080.0, standing=True, **kw), (10.55, 0.0, False))
        # Driving out after 80 s: its 62 s were up 18 s ago, it is on its way.
        self.assertEqual(pit_lane_car(now_s=1080.0, standing=False, **kw), (10.55, -18.0, False))
        # In there far longer than any stop: parked where it is, and it does not move.
        parked = pit_lane_car(now_s=1000.0 + 62.0 + PARKED_S + 1.0, standing=True, **kw)
        self.assertEqual(parked, (10.6, None, True))
        r = Field([Rival(2, "2", "LMGT3", 10.6, 100.0, None, True)], "LMGT3").rejoin(500.0, 12.0, 100.0)
        self.assertEqual((r["place"], r["behind"]["gap_s"]), (1, 140.0))

    def test_an_overrun_is_kept_once_the_car_drives_out_of_its_box(self):
        # It stood from 15 s to 65 s after going in: 50 s against the 30 s taken for a stop, so it
        # comes out 20 s later than planned, at 82 s. Driving out at 70 s: 12 s still to lose.
        kw = dict(went_in_s=1000.0, x_in=10.55, x_now=10.6, stop_s=62.0)
        self.assertEqual(pit_lane_car(now_s=1070.0, standing=False, stood=(1015.0, 1065.0), **kw),
                         (10.55, 12.0, False))
        # A stop no longer than planned is not made any shorter.
        self.assertEqual(pit_lane_car(now_s=1070.0, standing=False, stood=(1015.0, 1035.0), **kw),
                         (10.55, -8.0, False))

    def test_the_engineer_keeps_a_rivals_overrun_after_it_leaves_its_box(self):
        # Car 2 went in at 1000 s (10.55) and stood from 1015 s to 1105 s, 60 s longer than the
        # 30 s taken for a stop: out at 1000 + 62 + 60 = 1122 s, 12 s from now (1110 s). The
        # player stops at the end of lap 11 for 40 s, 90 s from now: car 2 is then at
        # 10.55 + (90 - 12)/100 = 11.33, 33 s ahead. (Forgetting the overrun put it at
        # 10.55 + (90 + 48)/100 = 11.93, 93 s ahead.)
        eng = Engineer(log_dir=None)
        eng.update(snapshot(995.0, [car(1, 2, 10, 0.5), car(2, 1, 10, 0.50)]))
        eng.update(snapshot(999.0, [car(1, 2, 10, 0.5), car(2, 1, 10, 0.54)]))       # seen driving in
        for t, speed in ((1000.0, 60.0), (1015.0, 0.0), (1060.0, 0.0), (1105.0, 0.0)):
            eng.update(snapshot(t, [car(1, 2, 10, 0.5), car(2, 1, 10, 0.55, in_pit=True, speed=speed)]))
        r = rejoins([car(1, 1, 10, 0.5), car(2, 2, 10, 0.56, in_pit=True, speed=60.0)], [(11, 40)],
                    paces={2: 100.0}, t=1110.0, eng=eng)[0]
        self.assertEqual((r["place"], r["ahead"]["id"], r["ahead"]["gap_s"]), (2, 2, 33.0))


class EngineerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sim, eng = Simulator(race_minutes=40, seed=3), Engineer(log_dir=None)
        cls.states = []
        for i in range(1200):
            sim.step(0.5)
            state = eng.update(sim.snapshot())
            if i == 700:
                eng.select_plan(state["plans"][0]["id"])
            if i in (600, 601, 1100):
                cls.states.append(state)

    def test_every_stop_of_every_plan_says_where_the_car_comes_out(self):
        state = self.states[0]
        self.assertTrue(state["plans"])
        for p in state["plans"]:
            for s in p["stops"]:
                self.assertEqual(set(s["rejoin"]), STOP_REJOIN_KEYS, (p["id"], s["lap"]))
                self.assertGreaterEqual(s["rejoin"]["place"], s["rejoin"]["class_place"])

    def test_the_locked_plan_and_the_next_stop_too(self):
        state = self.states[2]
        g = state["guide"]
        self.assertTrue(g["stops"])
        self.assertIs(g["take"], g["stops"][0])
        for s in g["stops"]:
            self.assertEqual(set(s["rejoin"]), STOP_REJOIN_KEYS)
        self.assertEqual(state["next_stop"]["take"]["rejoin"], g["take"]["rejoin"])
        self.assertEqual([s["lap"] for s in g["stops"][1:]], g["then"])

    def test_worked_out_again_on_every_update(self):
        a, b = self.states[0]["plans"][0]["stops"][0]["rejoin"], self.states[1]["plans"][0]["stops"][0]["rejoin"]
        self.assertIsNot(a, b)
        self.assertIsNotNone(a)
        self.assertNotEqual(a, self.states[2]["plans"][0]["stops"][0]["rejoin"])


class VoiceTests(unittest.TestCase):
    STOP = {"lap": 10, "in_laps": 3.0, "add_l": 62.4, "energy_to_pct": 100, "new_tyres": True, "est_stop_s": 70,
            "rejoin": {"place": 14, "class_place": 5, "ahead": None, "behind": None,
                       "class_ahead": None, "class_behind": None}}

    def state(self, t, frac, classes=("LMGT3",), rejoin=True):
        stop = dict(self.STOP) if rejoin else {k: v for k, v in self.STOP.items() if k != "rejoin"}
        plan = {"id": "A", "key": "long", "name": "Run long", "stop_count": 1, "tyre_risk": False, "stops": [stop]}
        cars = [{"id": 1, "frac": frac, "cls": classes[0]}] + [{"id": i + 2, "frac": 0.5, "cls": c}
                                                                for i, c in enumerate(classes)]
        state = {"session": {"elapsed_s": t, "finished": False}, "player": {"id": 1, "lap": 10, "in_pit": False},
                 "cars": cars, "plans": [plan], "call": {"recommended": "A"}, "guide": None, "tyres": None}
        state["next_stop"] = next_stop(state)
        return state

    def said(self, **kw):
        calls, out = PitCalls(), []
        for frac, t0 in ((0.1, 100.0), (0.8, 200.0)):
            for i in range(11):
                out += calls.update(self.state(t0 + i * 0.5, frac, **kw))
        return out

    def test_box_this_lap_then_where_the_car_comes_out_once(self):
        # A call of its own, straight after the box call (the pit entry assumed late in the lap).
        self.assertEqual(self.said(), ["Box this lap. Energy to 100 percent. Fuel, 62 litres. All New Tyres.",
                                       "Rejoin P14.", "Box, box. Box this lap."])

    def test_the_class_place_with_more_than_one_class(self):
        said = self.said(classes=("LMGT3", "Hypercar"))
        self.assertEqual(said[0], "Box this lap. Energy to 100 percent. Fuel, 62 litres. All New Tyres.")
        self.assertEqual(said[1:], ["Rejoin P5 in class.", "Box, box. Box this lap."])

    def test_nothing_said_about_it_when_it_is_not_known(self):
        self.assertEqual(self.said(rejoin=False), ["Box this lap. Energy to 100 percent. Fuel, 62 litres. All New Tyres.",
                                                   "Box, box. Box this lap."])
        self.assertEqual(rejoin_words({"rejoin": None}, False), "")
        self.assertEqual(rejoin_words(None, True), "")


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pit = (WEB / "pit.html").read_text(encoding="utf-8")
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")

    def test_the_pit_screen_shows_out_p14_big(self):
        self.assertIn('<div id="c-out"></div>', self.pit)
        self.assertIn("'Out ' + placeRange(r.place, r.lo, r.hi) +", self.pit)
        self.assertIn("(multi ? ' (' + placeRange(r.class_place, r.class_lo, r.class_hi) + ' in class)' : '')", self.pit)
        self.assertIn("(r.unknown ? ' if cars ahead stay out' : '')", self.pit)
        # The place once the cars ahead that are due in have stopped, when better: an estimate.
        self.assertIn("' after stops'", self.pit)
        self.assertIn("el('small', '', 'est.')", self.pit)
        # For the stop being counted down to (locked or recommended); in the pit lane, any stop, from
        # the live in-pit figures (state.pit_rejoin), else the locked plan's stop under way.
        self.assertIn("out = pitOut(s) || (n.source === 'locked' ? outText(n.take, s) : '')", self.pit)
        self.assertIn("const r = s.pit_rejoin;", self.pit)

    def test_each_plan_on_the_main_page_shows_where_it_comes_out(self):
        self.assertIn("'out ' + placeRange(r.place, r.lo, r.hi) +", self.main)
        self.assertIn("(r.unknown ? ' if the cars ahead stay out' : '')", self.main)
        self.assertIn("bits.push(outText(first.rejoin, multi))", self.main)
        self.assertIn("'Comes out '", self.main)

    def test_every_rejoin_field_the_pages_read_is_sent(self):
        r = rejoins(Field5.cars(), [(12, 60)], paces=Field5.PACE)[0]
        for page in (self.pit, self.main):
            for key in set(re.findall(r"\br\.([a-z_]+)\b", page)) & REJOIN_KEYS | {"place", "class_place"}:
                self.assertIn(key, r)
        for key in re.findall(r"\br\.(?:ahead|behind)\.([a-z_]+)\b", self.main):
            self.assertIn(key, r["ahead"])


class SimulatorTests(unittest.TestCase):
    def test_the_options_are_off_by_default_and_the_race_is_the_same(self):
        plain, exact = Simulator(race_minutes=20, seed=4), Simulator(race_minutes=20, seed=4, exact_pits=True)
        self.assertNotIn("pit_times", plain.snapshot().extra)
        self.assertEqual(exact.snapshot().extra["pit_times"], {"pit_lane_loss_s": round(exact.lane_loss_s, 2)})
        for _ in range(400):                           # no stop yet: the same race either way
            plain.step(0.5)
            exact.step(0.5)
        self.assertEqual([(c.laps, round(c.lap_frac, 6)) for c in plain.snapshot().cars],
                         [(c.laps, round(c.lap_frac, 6)) for c in exact.snapshot().cars])

    def test_a_rival_can_be_sent_in(self):
        sim = Simulator(race_minutes=20, seed=4, rival_stops={9: [2]})
        laps_in, was = [], False
        while sim.t < 400.0:
            sim.step(0.5)
            c = next(c for c in sim.snapshot().cars if c.id == 9)
            if c.in_pit and not was:
                laps_in.append(c.laps)
            was = c.in_pit
        self.assertEqual(laps_in, [1])                 # into the pits at the end of its lap 2
        self.assertEqual(next(c for c in sim.snapshot().cars if c.id == 9).pit_stops, 1)

    def test_exact_pits_stand_still_for_the_app_s_sums(self):
        sim = Simulator(race_minutes=20, seed=4, exact_pits=True, rival_stops={9: [2]})
        rival = sim.cars[9]
        while not rival.pit_release:                   # set as it crosses the line in the pits
            sim.step(0.25)
        self.assertAlmostEqual(rival.stopped_until - sim.t, RIVAL_SERVICE_S, delta=0.3)
        # The player: what it takes, timed as plans.py times it.
        p = sim.player
        p.pit_take = {"add_l": 22.0, "energy_to_pct": 80, "new_tyres": True}
        p.fuel, p.energy = 30.0, 20.0
        self.assertAlmostEqual(sim._stop_time(p), max(8.0 + 22.0 / 2.2, 60.0 / 2.5) + 18.0)
        # The pit lane: at 60 km/h from the entry round to the exit, against the usual pace.
        self.assertGreater(sim.lane_loss_s, 5.0)
        self.assertLess(sim.lane_loss_s, (1.0 - PIT_ENTRY + 0.035) * 5400.0 / 16.7)


def race_to_the_stop(seed, rival_stops=None):
    """Lock "Pit now" on lap 5 of a simulated race whose stops take what the app works out, and
    go through the stop. Returns what was predicted when the stop was first called (on the lap
    of the stop), the last prediction from inside the pits, and the place and class place on
    leaving the pit lane."""
    sim = Simulator(race_minutes=40, seed=seed, exact_pits=True, rival_stops=rival_stops)
    eng = Engineer(log_dir=None)
    first = in_pits = stop_lap = None
    was_in = False
    while not sim.finished:
        sim.step(0.5)
        snap = sim.snapshot()
        state = eng.update(snap)
        sim.follow(eng.orders)
        if state["guide"] is None and state["player"]["lap"] >= 5:
            now = next((p for p in state["plans"] if p["key"] == "now"), None)
            if now:
                eng.select_plan(now["id"])
        g = state["guide"]
        if g and g["phase"] == "box" and g["take"] and first is None:
            first, stop_lap = g["take"]["rejoin"], g["stop_lap"]
        if g and g["phase"] == "pit" and g["take"]:
            in_pits = g["take"]["rejoin"]
        me = next(c for c in snap.cars if c.id == snap.player_id)
        if was_in and not me.in_pit:
            return {"first": first, "in_pits": in_pits, "stop_lap": stop_lap,
                    "out": (me.place, state["player"]["class_place"])}
        was_in = me.in_pit
    raise AssertionError("no stop")


class EndToEndTests(unittest.TestCase):
    """Simulated races in which a stop takes what the app's own sums say (exact_pits), so the
    place predicted can be checked against the place the car comes out in."""

    def test_the_place_predicted_is_the_place_the_car_comes_out_in(self):
        for seed in (1, 2):
            race = race_to_the_stop(seed)
            self.assertEqual((race["first"]["place"], race["first"]["class_place"]), race["out"], seed)
            self.assertEqual((race["in_pits"]["place"], race["in_pits"]["class_place"]), race["out"], seed)

    def test_a_rival_that_goes_in_ahead_of_the_player(self):
        # The car predicted just ahead is sent in at the end of the same lap. It goes in first,
        # but stands 30 s and comes out after the player. Before it went in, the prediction
        # had it ahead (it was taken to stay out); from inside the pits, with its stop counted,
        # the prediction is the place the player comes out in.
        plain = race_to_the_stop(1)
        ahead = plain["first"]["ahead"]["id"]
        race = race_to_the_stop(1, rival_stops={ahead: [plain["stop_lap"]]})
        self.assertEqual(race["first"]["place"], plain["first"]["place"])
        self.assertEqual(race["out"][0], plain["out"][0] - 1)              # one place better for its stop
        self.assertEqual((race["in_pits"]["place"], race["in_pits"]["class_place"]), race["out"])
        self.assertNotEqual(race["in_pits"]["ahead"]["id"], ahead)

    def test_cars_due_to_stop_first_are_counted_with_their_stop(self):
        # Run long locked on lap 3 of an hour's race: every car is on the same fuel, so the cars
        # ahead are all due in on about the same lap as the player. Taken to stay out, the place
        # said a lap before the stop was P7 in both races. With their stops counted, it is the
        # place the car comes out in. No car has stopped yet, and the player's own plan is never
        # taken for another car's (it was wrong at Barcelona): their stops come from an earlier
        # race here, logged by the app itself (history.class_stops reads the lap log's field_stops).
        import tempfile
        for seed, out in ((1, 3), (5, 5)):
            logs = tempfile.TemporaryDirectory()
            self.addCleanup(logs.cleanup)
            sim, eng = Simulator(race_minutes=60, seed=seed, exact_pits=True), Engineer(log_dir=logs.name)
            eng._log_stamp = "20260101-000000"            # the earlier race: its own file
            while sim.player.laps < 20:
                sim.step(1.0)
                eng.update(sim.snapshot())
            sim, eng = Simulator(race_minutes=60, seed=seed, exact_pits=True), Engineer(log_dir=logs.name)
            said = was_in = None
            while not sim.finished:
                sim.step(0.5)
                snap = sim.snapshot()
                state = eng.update(snap)
                sim.follow(eng.orders)
                if state["guide"] is None and state["player"]["lap"] >= 3:
                    eng.select_plan(next(p["id"] for p in state["plans"] if p["key"] == "long"))
                g = state["guide"]
                if g and g["phase"] != "pit" and g["laps_until"] == 1 and g["take"] and said is None:
                    said = g["take"]["rejoin"]["place"]
                me = next(c for c in snap.cars if c.id == snap.player_id)
                if was_in and not me.in_pit:
                    break
                was_in = me.in_pit
            self.assertEqual((said, me.place), (out, out), seed)

    def test_a_stop_that_overruns_keeps_its_place_on_the_way_out(self):
        # The usual random stop times (longer than the plan's 28 s here), with the pit lane's
        # real loss. Standing too long, the predicted place drops; driving from the box to the
        # exit it must stay there, not go back to the planned place.
        import dataclasses
        sim, eng = Simulator(race_minutes=40, seed=2), Engineer(log_dir=None)
        stood = was_in = False
        while not sim.finished:
            sim.step(0.25)
            snap = sim.snapshot()
            snap = dataclasses.replace(snap, extra=dict(snap.extra, pit_times={"pit_lane_loss_s": round(sim.lane_loss_s, 2)}))
            state = eng.update(snap)
            sim.follow(eng.orders)
            if state["guide"] is None and state["player"]["lap"] >= 5:
                now = next((p for p in state["plans"] if p["key"] == "now"), None)
                if now:
                    eng.select_plan(now["id"])
            me = next(c for c in snap.cars if c.id == snap.player_id)
            g = state["guide"]
            if was_in and not me.in_pit:
                break
            stood = stood or (me.in_pit and me.speed_kph < 5.0)
            if g and g["phase"] == "pit" and stood and me.speed_kph >= 5.0:
                driving_out = g["take"]["rejoin"]["place"]
            was_in = me.in_pit
        self.assertEqual(driving_out, me.place)


class SpreadAndWearTests(unittest.TestCase):
    """The place counted over a spread of stop laps, a car still in its stop at either end of the
    range, and the other cars' worn tyres (Field.rejoin). The player comes out 60 s from now at the
    line of lap 10, lapping in 100 s."""

    def five_due(self, bound=False):
        # Five cars 5 s short of that line: a stop there (70 s in all) puts each behind, no stop
        # ahead. Each could stop on laps 10 to 13 (seen: its own stint and the class's spread).
        return Field([Rival(i, str(i), "GT3", 9.95, 100.0, stop_at_s=5.0, stop_s=70.0, stop_lo_s=5.0,
                            stop_hi_s=305.0, bound=bound) for i in range(1, 6)], "GT3")

    def test_a_spread_of_stop_laps_counts_by_its_share(self):
        # Each stops on lap 10 one time in four: 3.75 cars ahead in all. Taking all five to stop on
        # lap 10 said P1 (at Barcelona: P16, and three ran on: P19).
        r = self.five_due().rejoin(60.0, 10.0, 100.0)
        self.assertEqual((r["place"], r["lo"], r["hi"]), (5, 1, 6))

    def test_a_bound_is_not_a_spread(self):
        # A tank (or earlier races here) says when it must stop at the latest, not how its stops spread.
        r = self.five_due(bound=True).rejoin(60.0, 10.0, 100.0)
        self.assertEqual((r["place"], r["lo"], r["hi"]), (1, 1, 6))

    def test_a_car_still_in_its_stop_is_behind_at_both_ends(self):
        # In its stop from 5 s to 75 s: when the player comes out at 60 s it is standing at the line,
        # 15 s from coming out. Its stand a few seconds either way does not make it "about".
        f = Field([Rival(1, "1", "GT3", 9.95, 100.0, stop_at_s=5.0, stop_s=70.0, stop_lo_s=5.0, stop_hi_s=5.0,
                         stand_se=5.0)], "GT3")
        r = f.rejoin(60.0, 10.0, 100.0)
        self.assertEqual((r["place"], r["lo"], r["hi"]), (1, 1, 1))

    def test_a_car_on_worn_tyres_is_slower_than_its_pace(self):
        # 0.5 s ahead at its pace; its pace laps were on a set a second a lap fresher.
        f = Field([Rival(1, "1", "GT3", 10.005 - 1.0, 100.0)], "GT3")
        self.assertEqual(f.rejoin(100.0, 10.0, 100.0)["place"], 2)
        f.set_wear({1: 1.0}, {1: 0.0})
        self.assertEqual(f.rejoin(100.0, 10.0, 100.0)["place"], 1)


def barcelona_race(seed: int = 1, *, stints: tuple = (16, 19), start_pct: float | None = None, spread: float = 0.06,
                   repair_s: float = 0.0, spin_lap: int | None = None, lane_s: float = 30.0, estimate: bool = True):
    """A Barcelona-shaped race (the race of 16 December 2026, LMGT3, 31 cars): 100 minutes, one class
    of 31 cars on 106 s laps, energy 3.05 % a lap (a tank of 32 laps), a pit lane that costs about
    `lane_s` and is not sent (as Le Mans Ultimate), the game's estimate of the stop sent (as Le Mans
    Ultimate's pit menu; `estimate` False: none, as iRacing), every other car stopping on `stints`
    lap stints (16 to 19) and standing 30 to 45 s, their paces `spread` apart car to car, tyres that
    fade 0.15 s a lap. Nothing locked: the player stops on lap 32. The race as it was run: the player
    starts on `start_pct` % of a tank (48: it boxes first, on lap 15) and spins on `spin_lap`, the
    dents taking `repair_s` to repair. Returns the first stop's record, the rejoin calls said and the
    pit timing at the stop."""
    import random
    from dataclasses import replace
    from unittest import mock
    import race_engineer.simulator as S

    class Barcelona(Simulator):
        def _stop_time(self, car):
            if not car.is_player:
                return random.Random(f"stand {car.id} {car.pit_stops}").uniform(30.0, 45.0)
            return super()._stop_time(car)

        def snapshot(self):
            s = super().snapshot()
            extra = dict(s.extra)
            extra.pop("pit_times", None)
            return replace(s, extra=extra)

    with mock.patch.dict(S.CLASSES, {"LMGT3": (106.0, 2.6, 100.0, 3.05)}), \
            mock.patch.object(S, "REPAIR_S_PER_DENT", repair_s / S.SPIN_DAMAGE if repair_s else S.REPAIR_S_PER_DENT):
        sim = Barcelona(race_minutes=100, seed=seed, exact_pits=True, grid=[("LMGT3", 31)], pit_lane_s=lane_s,
                        tyre_fade_s=0.15, cold_tyre_s=1.5, fuel_s_per_l=0.02, rival_stops={}, game_estimate=estimate,
                        player_spins=[spin_lap] if spin_lap else None)
        rr = random.Random(f"ai {seed}")
        for c in sim.cars:
            if c is not sim.player:
                a = rr.randint(*stints)
                b = a + rr.randint(*stints)
                sim.rival_stops[c.id] = {a, b, b + rr.randint(*stints)}
        sim.player.pace = 105.6
        for i, c in enumerate(sorted((c for c in sim.cars if c is not sim.player), key=lambda c: c.id)):
            c.pace = 105.8 + spread * i + random.Random(f"pace {seed} {c.id}").uniform(-0.15, 0.15)
        if start_pct is not None:
            sim.player.energy = start_pct
            sim.player.fuel = sim.player.tank * start_pct / 100.0
        eng, calls, said, pit = Engineer(log_dir=None), PitCalls(), [], None
        while not sim.finished:
            sim.step(1.0)
            st = eng.update(sim.snapshot())
            sim.follow(eng.orders)
            sim.advise(st.get("next_stop"), st.get("crossover"))
            said += [str(c) for c in calls.update(st) if str(c).startswith("Rejoin")]
            if st["player"]["in_pit"] and pit is None:
                pit = dict(st["pit_times"])
            if eng.pitstops.stops:
                return eng.pitstops.stops[0], said, pit
    raise AssertionError("no stop")


def said_range(words: str) -> tuple[int, int]:
    """The places a rejoin call says: "Rejoin P6 to P9" (6, 9), "Rejoin about P7" or "Rejoin P7" (7, 7)."""
    m = re.match(r"Rejoin (?:about )?P(\d+)(?: to P(\d+))?", words)
    return int(m.group(1)), int(m.group(2) or m.group(1))


class BarcelonaTests(unittest.TestCase):
    """The race the app said "Rejoin P4" in, shaped as it was: where the car comes out against what
    was said one lap and half a lap before the pit entry, and at it. Before: P21 said (P15 with the
    plan's stand) and the car came out P19: every other car taken to stay out (each one's 16-19 lap
    stint dropped as an early stop), five cars that might stop on the player's lap all taken to, the
    32 s lane assumed against 29 s, and every car's pace and the player's in-lap taken on fresher
    tyres than they were on."""

    @classmethod
    def setUpClass(cls):
        cls.stop, cls.said, cls.pit = barcelona_race(1)

    def test_the_place_said_is_where_the_car_comes_out(self):
        out = self.stop["out_place"]
        self.assertEqual((self.stop["lap"], out), (32, 19))
        got = {p["at"]: p for p in self.stop["predicted"]}
        for at in ("one lap", "half a lap", "pit entry"):
            self.assertLessEqual(abs(got[at]["place"] - out), 1, (at, self.stop["predicted"]))
            self.assertLessEqual(abs(got[at]["class_place"] - self.stop["out_class_place"]), 1, at)

    def test_the_words_cover_the_place(self):
        self.assertEqual(len(self.said), 2, self.said)
        for words in self.said:
            lo, hi = said_range(words)
            self.assertLessEqual(lo, self.stop["out_place"], words)
            self.assertGreaterEqual(hi, self.stop["out_place"], words)
            self.assertNotIn("if the cars ahead stay out", words)    # every car's stop is known by then

    def test_the_lane_is_the_one_the_other_cars_lost(self):
        # Not sent by the game, and no stop of the player's yet: the middle of what the class's other
        # cars lost in it (the lane costs about 29 s at the in-lap's pace), not the 32 s assumed.
        self.assertEqual(self.pit["pit_lane_loss_source"], "seen")
        self.assertAlmostEqual(self.pit["pit_lane_loss_s"], 29.1, delta=0.6)


STAY_OUT = "if the cars ahead stay out"


class BarcelonaAsRunTests(unittest.TestCase):
    """The race as it was run: the player started on half a tank (48 %), spun on lap 6 (a 30 s body
    repair) and boxed FIRST, on lap 15, before any car of the class had stopped and with no earlier
    race here; the field 0.35 s a lap apart. Nothing has stopped, so nothing says when the cars ahead
    will: their tanks only say the latest they can (32 laps). Before (the tank taken as a forecast):
    "Rejoin P18, about P1 after the stops." said flat, and with the field on 14 to 17 lap stints the
    car came out P11; "about P2 after the stops" was the place at the end of the tanks (lap 35), heard
    as after this round of stops and run in P7."""

    SHAPE = dict(start_pct=48.0, spread=0.35, repair_s=30.0, spin_lap=6)

    @classmethod
    def setUpClass(cls):
        cls.runs = {seed: barcelona_race(seed, **cls.SHAPE) for seed in (1, 2, 3)}
        cls.short = barcelona_race(5, stints=(14, 17), **cls.SHAPE)
        cls.lane35 = barcelona_race(1, lane_s=35.0, **cls.SHAPE)

    def test_it_boxes_first_with_the_repair(self):
        for seed, (stop, _said, pit) in self.runs.items():
            self.assertEqual(stop["lap"], 15, seed)
            self.assertAlmostEqual(stop["repair_s"], 30.0, delta=1.0)
            self.assertEqual(pit["pit_lane_loss_source"], "assumed", seed)   # no car has stopped: none seen

    def test_the_place_said_is_where_the_car_comes_out(self):
        # The field on 16 to 19 lap stints: no car stops before lap 16, so the place with the cars ahead
        # staying out is the place. One lap, half a lap and pit entry within one place (seed 1 within
        # two: a car within half a second of the exit went the other way).
        for seed, (stop, _said, _pit) in self.runs.items():
            got = {p["at"]: p["place"] for p in stop["predicted"]}
            for at in ("one lap", "half a lap", "pit entry"):
                self.assertLessEqual(abs(got[at] - stop["out_place"]), 2 if seed == 1 else 1,
                                     (seed, at, stop["out_place"], stop["predicted"]))

    def test_the_words_say_the_cars_ahead_could_stop(self):
        # Every call: the place, and that it holds if the cars ahead stay out. No "after the stops":
        # when the cars ahead will stop is not known.
        for seed, (stop, said, _pit) in self.runs.items():
            self.assertEqual(len(said), 2, (seed, said))
            for words in said:
                self.assertIn(STAY_OUT, words, (seed, words))
                self.assertNotIn("after the stops", words, (seed, words))
                lo, hi = said_range(words)
                self.assertLessEqual(stop["out_place"], hi + 1, (seed, words, stop["out_place"]))

    def test_a_field_on_shorter_stints_comes_out_higher_and_the_words_say_it_can(self):
        # 14 to 17 lap stints: cars ahead stopped on laps 14 and 15, before the player was out. The
        # flat "Rejoin P18" was 7 places out; with the cars ahead taken to stay out it is the worst
        # case, and the words say so.
        stop, said, _pit = self.short
        self.assertEqual(stop["lap"], 15)
        self.assertLess(stop["out_place"], min(p["place"] for p in stop["predicted"] if p["at"] != "leaving"))
        for words in said:
            self.assertIn(STAY_OUT, words, words)
            self.assertGreaterEqual(said_range(words)[1], stop["out_place"], words)

    def test_a_lane_not_yet_seen_is_not_said_flat(self):
        # A 35 s lane against the 32 s assumed, before any car's stop has shown it: the car comes out
        # lower than the place said, and the words are never a flat place (the lane is not known yet).
        stop, said, pit = self.lane35
        self.assertEqual(pit["pit_lane_loss_source"], "assumed")
        self.assertTrue(said)
        for words in said:
            lo, hi = said_range(words)
            self.assertTrue(lo <= stop["out_place"] <= hi or STAY_OUT in words, (words, stop["out_place"]))


class NoEstimateTests(unittest.TestCase):
    """No game estimate of the stop (as iRacing) and no plan locked: the app stands the car as the plan
    fills it (energy to 75 %, 46 litres: 47 s), but what goes in is what the pit menu is set to, which
    the app cannot read: here a full fill, 64 s. Before: "Rejoin P12 to P14" and the car came out P19
    (5 to 8 places lower in every seed); the range now reaches the place after a full fill."""

    @classmethod
    def setUpClass(cls):
        cls.stop, cls.said, cls.pit = barcelona_race(1, estimate=False)

    def test_the_words_hold_the_place_after_a_full_fill(self):
        self.assertEqual((self.stop["lap"], self.stop["out_place"]), (32, 19))
        self.assertTrue(all(p["stand_from"] == "plan" for p in self.stop["predicted"] if p["at"] != "leaving"))
        self.assertEqual(len(self.said), 2, self.said)
        for words in self.said:
            lo, hi = said_range(words)
            self.assertLessEqual(lo, self.stop["out_place"], words)
            self.assertGreaterEqual(hi, self.stop["out_place"], words)
            self.assertLess(lo, 17, words)               # the plan's fill: P14 or so, if it is set


class SpeedTests(unittest.TestCase):
    def test_sixty_cars_and_fifty_five_stops_well_inside_a_tenth_of_a_second(self):
        # What the app does ten times a second: 60 cars, three plans and a locked plan with 55
        # stops between them. Measured at about 0.5 ms on the sim PC; 20 ms would still leave
        # four fifths of each tick.
        rivals = [Rival(i, str(i), ("Hypercar", "LMP2", "LMGT3")[i % 3], 20.0 - i * 0.07, 100.0 + i * 0.2,
                        30.0 if i == 7 else None) for i in range(59)]
        n, start = 200, time.perf_counter()
        for _ in range(n):
            field = Field(rivals, "LMGT3")
            for k in range(55):
                field.rejoin(60.0 + k * 100.0, 21.0 + k, 101.0)
        per_update = (time.perf_counter() - start) / n
        self.assertLess(per_update, 0.020, per_update)


class UnseenEntryTests(unittest.TestCase):
    """A pit visit whose entry was not seen (rejoin.py's notes): the sums, worked by hand."""

    def test_the_lane_after_the_box(self):
        # No drive to the box measured: half the lane.
        self.assertEqual(after_box_unseen(32.0, None), 16.0)
        # A 32 s lane, 21 s from the pit entry to the box over road that takes 5 s at racing pace:
        # the drive in loses 16 s, so 16 s are still to lose (not the 11 s of a car counted from the entry).
        self.assertEqual(after_box_unseen(32.0, 21.0, 5.0), 16.0)
        self.assertEqual(after_box_unseen(32.0, 21.0), 11.0)             # where the box is on the lap not known
        self.assertEqual(after_box_unseen(32.0, 21.0, 40.0), 11.0)       # longer than the drive in: not believed
        self.assertEqual(after_box_unseen(20.0, 30.0, 2.0), 0.0)         # never below 0

    def test_the_player_first_seen_standing_in_its_box(self):
        # Barcelona: the lane 32 s (assumed), 48 s to stand, first seen at 5000 s standing in the box.
        kw = dict(went_in_s=5000.0, lane_s=32.0, stand_s=48.0, to_box_s=None, entry_seen=False)
        got = player_in_pit(now_s=5000.0, standing=True, stood=(5000.0, 5000.0), **kw)
        self.assertEqual((got["phase"], got["cost_s"], got["out_in_s"], got["known"]), ("standing", 64.0, 64.0, True))
        # Taken as just driven in, as before: the whole lane again on top. 80 s, "out P26".
        old = player_in_pit(now_s=5000.0, standing=True, stood=(5000.0, 5000.0), **dict(kw, entry_seen=True))
        self.assertEqual(old["out_in_s"], 80.0)
        # 20 s on: 28 s left to stand and the 16 s of lane. The cost from when it was first seen holds.
        got = player_in_pit(now_s=5020.0, standing=True, stood=(5000.0, 5020.0), **kw)
        self.assertEqual((got["cost_s"], got["out_in_s"], got["stood_s"]), (64.0, 44.0, 20.0))
        # Still standing after 55 s: the stop has overrun, and the lane after the box is still to come.
        got = player_in_pit(now_s=5055.0, standing=True, stood=(5000.0, 5055.0), **kw)
        self.assertEqual((got["cost_s"], got["out_in_s"]), (71.0, 16.0))
        # Driving out, 4 s after standing 50 s: 50 + 16 in all, 12 s still to come.
        got = player_in_pit(now_s=5054.0, standing=False, stood=(5000.0, 5050.0), **kw)
        self.assertEqual((got["phase"], got["cost_s"], got["out_in_s"], got["known"]), ("leaving", 66.0, 12.0, True))
        # With the drive to the box measured (21 s, over 5 s of road at racing pace): the same 16 s.
        got = player_in_pit(now_s=5000.0, standing=True, stood=(5000.0, 5000.0),
                            **dict(kw, to_box_s=21.0, entry_to_box_s=5.0))
        self.assertEqual((got["after_box_s"], got["out_in_s"]), (16.0, 64.0))

    def test_the_player_first_seen_moving_in_the_lane(self):
        # Before its box or after it? Not known: no place is given (the engineer shows none).
        kw = dict(went_in_s=5000.0, lane_s=32.0, stand_s=48.0, to_box_s=None, entry_seen=False)
        got = player_in_pit(now_s=5003.0, standing=False, stood=None, **kw)
        self.assertFalse(got["known"])
        # Then it stops: it was on its way in. The whole stand from then, and the lane after the box.
        got = player_in_pit(now_s=5010.0, standing=True, stood=(5008.0, 5010.0), **kw)
        self.assertEqual((got["known"], got["phase"], got["out_in_s"]), (True, "standing", 46.0 + 16.0))
        # A stop whose entry was seen always has a place.
        self.assertTrue(player_in_pit(now_s=5003.0, standing=False, stood=None, **dict(kw, entry_seen=True))["known"])

    def test_another_car_first_seen_in_its_box(self):
        # A 30 s stand and 16 s of lane after the box. First seen standing: how long it had stood is not
        # known, so half the stand is taken to be left: 15 + 16 = 31 s (62 s as if it had just driven in).
        kw = dict(went_in_s=5000.0, x_in=20.02, x_now=20.02, stop_s=62.0, stand_s=30.0, after_s=16.0)
        car_in = lambda **k: pit_lane_car(entry_seen=False, **kw, **k)
        self.assertEqual(car_in(now_s=5000.0, standing=True, stood=(5000.0, 5000.0)), (20.02, 31.0, False))
        self.assertEqual(pit_lane_car(now_s=5000.0, standing=True, stood=(5000.0, 5000.0), **kw), (20.02, 62.0, False))
        self.assertEqual(car_in(now_s=5010.0, standing=True, stood=(5000.0, 5010.0)), (20.02, 21.0, False))
        # Still standing after 40 s: the lane after the box is still to come, never less.
        self.assertEqual(car_in(now_s=5040.0, standing=True, stood=(5000.0, 5040.0)), (20.02, 16.0, False))
        # It drives off after 4 s (the stop was nearly done): 16 s of lane, 2 s of it gone.
        self.assertEqual(car_in(now_s=5006.0, standing=False, stood=(5000.0, 5004.0)), (20.02, 14.0, False))
        # Seen driving up to its box for 5 s, then stopping: the whole stand is still to come.
        self.assertEqual(car_in(now_s=5015.0, standing=True, stood=(5005.0, 5015.0)), (20.02, 36.0, False))
        # Seen moving and never standing (before its box or past it): half a stand and the lane.
        self.assertEqual(car_in(now_s=5003.0, standing=False, stood=None), (20.02, 28.0, False))
        # In there far longer than a stop: parked, as any car.
        self.assertEqual(car_in(now_s=5000.0 + 62.0 + PARKED_S + 1.0, standing=True, stood=(5000.0, 5100.0)),
                         (20.02, None, True))

    def test_the_engineer_counts_a_rival_first_seen_in_its_box_from_then(self):
        # Car 2 is on the track in one update and standing in its box in the next (a saved race picked
        # up, a tow): it did not drive in then. Half a 30 s stand and half the 32 s lane: out in 31 s,
        # not 62 s. Car 3 is seen to drive in: the whole stop. Neither teaches the pit entry or the lane.
        eng = Engineer(log_dir=None)
        eng.update(snapshot(995.0, [car(1, 1, 10, 0.5), car(2, 2, 10, 0.02, speed=0.0), car(3, 3, 9, 0.91)]))
        eng.update(snapshot(1000.0, [car(1, 1, 10, 0.5), car(2, 2, 10, 0.02, speed=0.0), car(3, 3, 9, 0.96)]))
        cars = [car(1, 1, 10, 0.5), car(2, 2, 10, 0.02, in_pit=True, speed=0.0),
                car(3, 3, 9, 0.97, in_pit=True, speed=60.0)]
        rejoins(cars, [(12, 40)], paces={2: 100.0, 3: 100.0}, t=1001.0, eng=eng)
        field = eng._rejoin_ctx[0]
        self.assertEqual((field.stop_done_s(2), field.stop_done_s(3)), (31.0, 62.0))
        self.assertEqual((eng._stop_seen[2]["entry_seen"], eng._stop_seen[3]["entry_seen"]), (False, True))
        self.assertEqual(eng._pit_unseen, {2})
        # Out again 20 s later: no pit lane figure from a visit that was not timed from its entry.
        eng.update(snapshot(1021.0, [car(1, 1, 10, 0.7), car(2, 2, 10, 0.1), car(3, 3, 10, 0.02, in_pit=True, speed=0.0)]))
        self.assertEqual((eng._pit_unseen, eng._seen_lanes), (set(), {}))

    def test_another_cars_box_is_not_the_players(self):
        # The player's own drive to its box is measured here (21 s, the lane 32 s, the pit entry at
        # 0.99). Cars 2 and 3 are first seen standing: car 2 in the first box, half a second of road
        # past the pit entry, car 3 in the last, 12 s past it. The player's drive in says nothing about
        # where their boxes are: half the lane for each, with half a 30 s stand: 31 s. Put with each
        # car's own place it ran the wrong way: 11.5 s of lane left for car 2, which has nearly all of
        # it to drive, and 23 s for car 3, which has a few seconds (26.5 s and 38 s).
        eng = Engineer(log_dir=None)
        cars = [car(1, 1, 10, 0.5), car(2, 2, 9, 0.995, speed=0.0), car(3, 3, 10, 0.11, speed=0.0)]
        eng.update(snapshot(1000.0, cars))
        eng.lanes.add_stop("LMGT3", 32.0, 21.0)
        eng.lanes.add_entry(0.99, own=True)
        self.assertEqual((eng.lanes.to_box("LMGT3"), eng.lanes.entry_frac()), (21.0, (0.99, "measured")))
        cars = [car(1, 1, 10, 0.5), car(2, 2, 9, 0.995, in_pit=True, speed=0.0), car(3, 3, 10, 0.11, in_pit=True, speed=0.0)]
        rejoins(cars, [(12, 40)], paces={2: 100.0, 3: 100.0}, t=1000.1, eng=eng)
        field = eng._rejoin_ctx[0]
        self.assertEqual(eng._pit_unseen, {2, 3})
        self.assertAlmostEqual(field.stop_done_s(2), 31.0, delta=0.05)
        self.assertAlmostEqual(field.stop_done_s(3), 31.0, delta=0.05)


class OwnCostTests(unittest.TestCase):
    """The player's own stop is not sure to the second: a pit lane loss only assumed widens the range
    of the place (rejoin.own_cost_se, Field.rejoin's own_se_s). At Barcelona a car every 2.3 s."""

    def test_how_sure_the_stop_cost_is(self):
        self.assertEqual(LANE_SE_S["assumed"], 6.0)
        self.assertEqual([own_cost_se(k) for k in ("assumed", "seen", "measured once", "measured", "game", None)],
                         [6.0, 2.0, 2.0, 0.0, 0.0, 0.0])
        # Measured, with the stand the game's or the plan's: nothing changes.
        self.assertEqual((own_cost_se("measured", "game"), own_cost_se("game", "plan")), (0.0, 0.0))
        # A stand that is a flat guess, and a box that could be anywhere in the lane: they add as squares.
        self.assertEqual(own_cost_se("measured", "assumed"), 10.0)
        self.assertEqual(own_cost_se("assumed", "game", 8.0), 10.0)
        self.assertEqual(own_cost_se("assumed", "assumed"), 11.7)

    def field(self):
        # The player comes out at 21.0, 100 s from now; twenty cars 2.3 s apart either side of it, the
        # nearest 1.15 s ahead and 1.15 s behind. Ten are ahead: P11.
        return Field([Rival(k, str(k), "LMGT3", 20.0 + (2.3 * k - 1.15) / 100.0, 100.0) for k in range(-9, 11)], "LMGT3")

    def test_a_measured_lane_says_the_place_flat(self):
        r = self.field().rejoin(100.0, 21.0, 100.0)
        self.assertEqual((r["place"], r["lo"], r["hi"]), (11, 11, 11))
        self.assertEqual(place_phrase(r, False, "Out"), "Out P11")

    def test_an_assumed_lane_widens_the_range_and_leaves_the_place(self):
        # 6 s either way (and the half second of slack): the three cars within 6.5 s on each side could
        # be either side of the player. The place itself does not move.
        r = self.field().rejoin(100.0, 21.0, 100.0, own_se_s=own_cost_se("assumed"))
        self.assertEqual((r["place"], r["lo"], r["hi"], r["class_lo"], r["class_hi"]), (11, 8, 14, 8, 14))
        self.assertEqual(place_phrase(r, False, "Out"), "Out P8 to P14")
        self.assertAlmostEqual(r["ahead"]["gap_s"], 1.15, delta=0.06)   # the neighbours as before
        # Seen in the other cars' visits, or measured once: 2 s, one car either side.
        r = self.field().rejoin(100.0, 21.0, 100.0, own_se_s=own_cost_se("seen"))
        self.assertEqual((r["place"], r["lo"], r["hi"]), (11, 10, 12))

    def stoppers(self, at_s, stop_s=62.0, n=10, **kw):
        # `n` cars due in `at_s` from now for a `stop_s` stop, placed so that after it they are 2.3 s
        # apart round the player's exit (21.0, 100 s from now), half of them ahead.
        half = n // 2
        return Field([Rival(k, str(k), "LMGT3", 20.0 + (stop_s + 2.3 * k - 1.15) / 100.0, 100.0, stop_at_s=at_s,
                            stop_s=stop_s, **kw) for k in range(1 - half, half + 1)], "LMGT3")

    def test_the_lane_is_left_out_for_a_car_whose_own_stop_is_over_by_then(self):
        # Ten cars due in 20 s for a 62 s stop: out again 18 s before the player. Their stop is charged
        # the same assumed lane as the player's, so a lane 3 s shorter moves them all alike: P6, flat.
        # It was "P3 to P9", as if they stayed out.
        field = self.stoppers(20.0)
        field.own_se_s = field.own_lane_se_s = own_cost_se("assumed")
        r = field.rejoin(100.0, 21.0, 100.0)
        self.assertEqual((r["place"], r["lo"], r["hi"]), (6, 6, 6))
        self.assertEqual(field.with_stands({}, 1.0).own_lane_se_s, 6.0)                 # kept by with_stands
        # The lane's share not given (a field made by hand): the whole figure for every car, as before.
        field.own_lane_se_s = 0.0
        self.assertEqual((field.rejoin(100.0, 21.0, 100.0)["lo"], field.rejoin(100.0, 21.0, 100.0)["hi"]), (3, 9))
        # Cars that stay out: the lane's error moves the player against them. The whole 6 s.
        field = self.field()
        field.own_se_s = field.own_lane_se_s = 6.0
        r = field.rejoin(100.0, 21.0, 100.0)
        self.assertEqual((r["place"], r["lo"], r["hi"]), (11, 8, 14))
        # Still in their stop when the player is out (due in 60 s, 62 s long): the whole figure too.
        field = self.stoppers(60.0)
        field.own_se_s = field.own_lane_se_s = 6.0
        r = field.rejoin(100.0, 21.0, 100.0)
        self.assertEqual(r["lo"], 3)
        self.assertGreaterEqual(r["hi"], 9)
        # Out before the player at the middle of its range, but not at the late end of it (a lap
        # later), or not with its longest stand (20 s more): the whole figure.
        for kw in (dict(stop_lo_s=20.0, stop_hi_s=120.0), dict(stand_se=20.0)):
            field = self.stoppers(20.0, **kw)
            field.own_se_s = field.own_lane_se_s = 6.0
            got = field.rejoin(100.0, 21.0, 100.0)
            self.assertLess(got["lo"], got["hi"], kw)
        # A stand that is a guess and a box that could be anywhere (the stop under way) still widen
        # it: 6 s of lane in 11.7 s leaves 10 s for the cars that have stopped.
        field = self.stoppers(20.0)
        field.own_lane_se_s = 6.0
        r = field.rejoin(100.0, 21.0, 100.0, own_se_s=own_cost_se("assumed", "assumed"))
        self.assertEqual((r["place"], r["lo"], r["hi"]), (6, 1, 11))

    def test_the_engineer_gives_every_plan_the_range(self):
        # The field's own figure is used when none is passed, and is kept by with_stands.
        field = self.field()
        field.own_se_s = 6.0
        self.assertEqual((field.rejoin(100.0, 21.0, 100.0)["lo"], field.with_stands({}, 1.0).own_se_s), (8, 6.0))
        # A hand-made snapshot sends no pit lane loss and none is measured: assumed, 6 s. Ten cars
        # 2.3 s apart, from 29.65 s to 50.35 s behind; the stop costs 40 s, so five get by (P6) and the
        # three within 6.5 s on each side of that could be either side: P3 to P9.
        from dataclasses import replace
        cars = [car(1, 1, 10, 0.5)] + [car(i, i, 10, 0.5 - (40.0 + 2.3 * (i - 7) + 1.15) / 100.0) for i in range(2, 12)]
        eng = Engineer(log_dir=None)
        r = rejoins(cars, [(12, 40)], eng=eng)[0]
        self.assertEqual((eng._lane_from, eng._rejoin_ctx[0].own_se_s, eng._rejoin_ctx[0].own_lane_se_s),
                         ("assumed", 6.0, 6.0))
        self.assertEqual((r["place"], r["lo"], r["hi"]), (6, 3, 9))
        # The game's own pit lane loss (the simulator sends it): the place said flat, as before.
        eng = Engineer(log_dir=None)
        eng.update(replace(snapshot(999.0, cars), extra={"pit_times": {"pit_lane_loss_s": 32.0}}))
        self.assertEqual(eng._lane_from, "game")
        r = rejoins(cars, [(12, 40)], eng=eng)[0]       # (the helper's own snapshot sends none: set by hand)
        eng._lane_from = "game"
        plan = {"stops": [{"lap": 12, "est_stop_s": 40}], "save_pct": 0.0}
        snap = snapshot(1000.0, cars)
        eng._add_rejoins(snap, sorted(cars, key=lambda c: c.place), cars[0], 100.0, Assumptions(), [plan], None)
        r = plan["stops"][0]["rejoin"]
        self.assertEqual((eng._rejoin_ctx[0].own_se_s, r["place"], r["lo"], r["hi"]), (0.0, 6, 6, 6))


# Barcelona, 18 December 2026 (made-up cars shaped as that race was): 31 LMGT3 cars on 104 s laps. The
# player stands in its box just past the line (20.02 laps). Each other car's figure is how far behind
# that spot it is, in seconds: eight cars strung out behind, one at 61 s, a pack of sixteen 0.9 s
# apart from 66 s, five more to 89 s. The leader on the road is 17 s back and the last car 72 s behind it.
BOX_X, LAP_S = 20.02, 104.0
BEHIND_S = [17.0, 22.0, 27.0, 32.0, 37.0, 42.0, 47.0, 52.0, 61.0] + [66.0 + 0.9 * i for i in range(16)] + \
    [82.0, 84.0, 86.0, 88.0, 89.0]


def resumed_snapshot(t, *, in_pit, speed=0.0, x=BOX_X, t0=5000.0, stand_s=48.0):
    """The field `t` - t0 seconds after the app started, the player (car 1) at `x`."""
    spots = {1: x}
    for i, back in enumerate(BEHIND_S):
        spots[i + 2] = BOX_X - back / LAP_S + (t - t0) / LAP_S
    order = sorted(spots, key=lambda i: -spots[i])
    cars = [CarSnap(id=i, number=str(i), driver="Test Driver", cls="LMGT3", place=order.index(i) + 1,
                    laps=int(spots[i]), lap_frac=spots[i] % 1.0, x=0.0, y=0.0,
                    speed_kph=speed if i == 1 else 200.0, in_pit=in_pit and i == 1, last_lap_s=LAP_S, best_lap_s=LAP_S)
            for i in spots]
    return Snapshot(elapsed_s=t, time_left_s=3000.0, flag="green", yellow_sectors=[False] * 3, cars=cars,
                    player_id=1, fuel_l=40.0, fuel_capacity_l=100.0, energy_pct=None, track_name="Test Ring",
                    track_length_m=4657.0, extra={"game": "lmu", "pit_menu_stop_s": stand_s})


class ResumedInTheBoxTests(unittest.TestCase):
    """The driver resumed a saved race with the car standing in its pit box and started the app then.
    The first update said "not in the pits", the second "in the pits" at 0 mph. The app took that as
    the pit entry: the whole 32 s lane (assumed) on top of the 48 s to stand, 80 s, "out P26" and then
    "P27". The stop cost 58 s from then and the car came out P9."""

    @classmethod
    def setUpClass(cls):
        cls.eng = eng = Engineer(log_dir=None)
        eng.update(resumed_snapshot(5000.0, in_pit=False))               # the game: not in the pits yet
        cls.first = eng.update(resumed_snapshot(5000.1, in_pit=True))
        cls.field, cls.x0, cls.ref = eng._rejoin_ctx
        t = 5001.0
        while t <= 5048.0:                                               # standing, as the pit menu said
            cls.standing = eng.update(resumed_snapshot(t, in_pit=True))
            t += 1.0
        while t <= 5058.0:                                               # down the rest of the lane
            cls.leaving = eng.update(resumed_snapshot(t, in_pit=True, speed=60.0, x=BOX_X + (t - 5048.0) * 0.0005))
            t += 1.0
        cls.out = eng.update(resumed_snapshot(t, in_pit=False, speed=150.0, x=BOX_X + 0.01))

    def test_the_place_is_about_p9_not_p26(self):
        pr = self.first["pit_rejoin"]
        self.assertEqual((pr["entry_seen"], pr["phase"], pr["stand_s"], pr["stand_from"]), (False, "standing", 48.0, "game"))
        self.assertEqual((pr["lane_loss_s"], self.first["pit_times"]["pit_lane_loss_source"]), (32.0, "assumed"))
        # 48 s to stand and half the lane: 64 s from now (58 s as it was: the box is past half-way).
        self.assertEqual((pr["t_s"], pr["cost_s"], pr["after_box_s"]), (64.0, 64.0, 16.0))
        self.assertLessEqual(abs(pr["place"] - 9), 1, pr)
        self.assertEqual(pr["place"], 10)                                # the car at 61 s: the wrong side by 3 s
        # As before (the lane charged again): sixteen places lower.
        lost = pr["t_s"] + (self.x0 - BOX_X) * self.ref
        self.assertEqual((self.x0, self.field.rejoin(lost + 16.0, self.x0, self.ref)["place"]), (20.0, 26))
        # And what it really cost, 58 s: P9.
        self.assertEqual(self.field.rejoin(lost - 6.0, self.x0, self.ref)["place"], 9)

    def test_the_range_says_how_unsure_it_is(self):
        # The lane only assumed (6 s) and the box anywhere in it (a quarter of the lane, 8 s): 10 s
        # either way, in a field with a car every second or two. Never a flat "Out P10".
        pr = self.first["pit_rejoin"]
        self.assertEqual(pr["own_se_s"], 10.0)
        self.assertEqual((pr["lo"], pr["hi"]), (pr["rejoin"]["lo"], pr["rejoin"]["hi"]))
        self.assertLessEqual(pr["lo"], 9)
        self.assertGreaterEqual(pr["hi"], 9)
        self.assertLess(pr["hi"], 26)
        from race_engineer.pitcalls import out_place_words
        # (No car has stopped yet in this made-up field, so the call also says what it rests on.)
        self.assertEqual((pr["lo"], pr["hi"]), (9, 20))
        self.assertEqual(out_place_words(pr, False), "Out P9 to P20 if the cars ahead stay out.")
        # The plans' stops still to come get the lane's 6 s (the field's own figure).
        self.assertEqual(self.field.own_se_s, 6.0)

    def test_it_holds_through_the_stop(self):
        # Standing 48 s, then leaving: the place does not move as the time runs down.
        for state, phase in ((self.standing, "standing"), (self.leaving, "leaving")):
            pr = state["pit_rejoin"]
            self.assertEqual((pr["phase"], pr["entry_seen"]), (phase, False))
            self.assertEqual(pr["place"], 10, pr)
        self.assertAlmostEqual(self.standing["pit_rejoin"]["t_s"], 16.0, delta=0.2)   # the stand is done
        self.assertAlmostEqual(self.leaving["pit_rejoin"]["t_s"], 6.0, delta=0.2)     # 10 s of the lane gone
        self.assertIsNone(self.out["pit_rejoin"])

    def test_a_guessed_stand_stops_widening_the_range_once_the_car_has_left_its_box(self):
        # No pit menu estimate and no plan (iRacing; the app started in the box): the time to stand is
        # a flat guess, 10 s either way on top of the lane's 6 and the box's 8: 14.1 s. Once the car
        # is driving out the stand has been timed: only the lane and the box are left, 10 s, as with
        # the game's estimate. It was kept: "P8 to P24" ten seconds from the pit exit.
        eng = Engineer(log_dir=None)
        eng.update(resumed_snapshot(5000.0, in_pit=False, stand_s=None))
        st = eng.update(resumed_snapshot(5000.1, in_pit=True, stand_s=None))
        pr = st["pit_rejoin"]
        self.assertEqual((pr["stand_from"], pr["phase"], pr["own_se_s"]), ("assumed", "standing", 14.1))
        t = 5001.0
        while t <= 5048.0:
            st = eng.update(resumed_snapshot(t, in_pit=True, stand_s=None))
            t += 1.0
        self.assertEqual((st["pit_rejoin"]["phase"], st["pit_rejoin"]["own_se_s"]), ("standing", 14.1))
        st = eng.update(resumed_snapshot(5054.0, in_pit=True, speed=60.0, x=BOX_X + 0.003, stand_s=None))
        pr = st["pit_rejoin"]
        self.assertEqual((pr["stand_from"], pr["phase"], pr["stood_s"], pr["own_se_s"]), ("assumed", "leaving", 47.9, 10.0))
        # The same moment with the stand from the game: the same range.
        game = self.leaving["pit_rejoin"]
        self.assertEqual((game["stand_from"], game["phase"], game["own_se_s"]), ("game", "leaving", 10.0))

    def test_nothing_is_learnt_from_it(self):
        eng = self.eng
        # The player's own record: kept and shown, marked, never measured for the lane or a repair.
        stop = self.out["pit_log"]["stops"][0]
        self.assertEqual((stop["entry_seen"], stop["lap"], stop["in_s"]), (False, 21, 5000.1))
        self.assertEqual((eng.lanes.entry, eng.lanes.seen_entry, eng.lanes.by_class), ([], [], {}))
        # The field's stops: not a timed stop, not in the list (so never in the stops file).
        self.assertEqual(eng.stopwatch.stops, [])
        visit = eng.stopwatch.cars[1].last_visit
        self.assertEqual((visit["partial"], visit["counted"], visit["stand_s"], visit["lane_s"], visit["drive_through"]),
                         (True, True, None, None, False))
        self.assertEqual(visit["verdict"]["kind"], "partial")
        # The stint ends there all the same: the car left its box with what it took on.
        st = eng.stints.cars[1]
        self.assertEqual((st.stops, st.stands, st.unseen, st.age_known, st.start), ([20], [None], {20}, False, 20))

    def test_first_seen_moving_in_the_lane_gives_no_place(self):
        # The app started with the car rolling down the lane: before its box or after it is not known.
        eng = Engineer(log_dir=None)
        st = eng.update(resumed_snapshot(5000.0, in_pit=True, speed=60.0))
        pr = st["pit_rejoin"]
        self.assertEqual((pr["entry_seen"], pr["place"], pr["rejoin"]), (False, None, None))
        self.assertNotIn("lo", pr)

    def test_rolling_down_the_lane_with_one_update_on_the_track_first(self):
        # The same start with the car rolling to its box at 37 mph (60 km/h): the game says "not in the
        # pits" for the first update, as it did at Barcelona, then "in the pits". Taken as the pit
        # entry, the whole 32 s lane was charged again from there (80 s, "P27"), the place it was
        # first seen went into the track file as the player's own pit entry, and the stop was one to
        # learn the pit lane from. Watched on the track for under two seconds, it was not seen to
        # drive in: no place until it stands in its box, then the stand and the lane after the box.
        eng = Engineer(log_dir=None)
        eng.update(resumed_snapshot(5000.0, in_pit=False, speed=60.0, x=BOX_X - 0.004))
        st = eng.update(resumed_snapshot(5000.1, in_pit=True, speed=60.0, x=BOX_X - 0.004))
        pr = st["pit_rejoin"]
        self.assertEqual((pr["entry_seen"], pr["place"], pr["rejoin"]), (False, None, None))
        self.assertEqual((eng._pit_unseen, eng.lanes.entry, eng.lanes.seen_entry), ({1}, [], []))
        for t in (5004.0, 5008.0):
            st = eng.update(resumed_snapshot(t, in_pit=True, speed=60.0 if t < 5008.0 else 0.0))
        pr = st["pit_rejoin"]
        self.assertEqual((pr["entry_seen"], pr["phase"], pr["after_box_s"]), (False, "standing", 16.0))
        # 48 s to stand and half the lane from here, 71.9 s from when it was first seen (taken as the
        # pit entry: 80 s, the whole lane on top of the stand).
        self.assertAlmostEqual(pr["t_s"], 64.0, delta=0.1)
        self.assertEqual((pr["cost_s"], pr["place"] is not None), (71.9, True))
        t = 5009.0
        while t <= 5056.0:
            eng.update(resumed_snapshot(t, in_pit=True))
            t += 1.0
        eng.update(resumed_snapshot(5062.0, in_pit=True, speed=60.0, x=BOX_X + 0.003))
        out = eng.update(resumed_snapshot(5068.0, in_pit=False, speed=150.0, x=BOX_X + 0.01))
        # The three that follow a car into the pits agree: the pit-stop log, the field's stops, the stints.
        stop = out["pit_log"]["stops"][0]
        self.assertEqual((stop["entry_seen"], stop["in_s"], stop["box_at_s"]), (False, 5000.1, 5008.0))
        self.assertEqual((eng.lanes.entry, eng.lanes.seen_entry, eng.lanes.by_class), ([], [], {}))
        self.assertEqual(eng.stopwatch.stops, [])
        visit = eng.stopwatch.cars[1].last_visit
        self.assertEqual((visit["partial"], visit["counted"], visit["lane_s"]), (True, True, None))
        self.assertEqual((eng.stints.cars[1].stops, eng.stints.cars[1].unseen), ([20], {20}))

    def test_watched_on_the_track_first_it_is_an_ordinary_stop(self):
        # The same drive in with the car watched on the track for five seconds before: its entry was
        # seen, the whole stop is charged from there and the place it went in says where the lane begins.
        eng = Engineer(log_dir=None)
        for t in (4995.0, 4998.0, 5000.0):
            eng.update(resumed_snapshot(t, in_pit=False, speed=60.0, x=BOX_X - 0.004 - (5000.0 - t) * 0.0005))
        st = eng.update(resumed_snapshot(5000.1, in_pit=True, speed=60.0, x=BOX_X - 0.004))
        pr = st["pit_rejoin"]
        self.assertEqual((pr["entry_seen"], pr["phase"], pr["cost_s"]), (True, "to the box", 80.0))
        self.assertEqual((eng._pit_unseen, eng.lanes.entry), (set(), [0.016]))


if __name__ == "__main__":
    unittest.main()
