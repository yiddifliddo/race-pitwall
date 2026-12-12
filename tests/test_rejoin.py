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
from race_engineer.rejoin import PARKED_S, RIVAL_SERVICE_S, Field, Rival, pit_lane_car
from race_engineer.simulator import PIT_ENTRY, Simulator

WEB = Path(__file__).resolve().parents[1] / "race_engineer" / "web"
REJOIN_KEYS = {"place", "class_place", "ahead", "behind", "class_ahead", "class_behind"}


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
        self.assertEqual(set(r), REJOIN_KEYS)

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
        from race_engineer.undercut import CarStint, next_stop_lap
        st = CarStint(laps=20, in_pit=False, first_laps=0, stops=[10])       # one 10-lap stint seen
        self.assertEqual(next_stop_lap(CarStint(laps=17, in_pit=False, first_laps=0, stops=[10]), None), 20)
        self.assertIsNone(next_stop_lap(st, None))                           # lap 21 already: more in hand
        self.assertIsNone(next_stop_lap(CarStint(laps=5, in_pit=False, first_laps=3), None))   # nothing to go on
        self.assertEqual(next_stop_lap(CarStint(laps=5, in_pit=False, first_laps=0), 12), 12)  # the player's stints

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
        eng = Engineer(log_dir=None)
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
                self.assertEqual(set(s["rejoin"]), REJOIN_KEYS, (p["id"], s["lap"]))
                self.assertGreaterEqual(s["rejoin"]["place"], s["rejoin"]["class_place"])

    def test_the_locked_plan_and_the_next_stop_too(self):
        state = self.states[2]
        g = state["guide"]
        self.assertTrue(g["stops"])
        self.assertIs(g["take"], g["stops"][0])
        for s in g["stops"]:
            self.assertEqual(set(s["rejoin"]), REJOIN_KEYS)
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

    def test_box_this_lap_says_where_the_car_comes_out_once(self):
        self.assertEqual(self.said(), ["Box this lap. Energy to 100 percent. Fuel, 62 litres. New tyres. Rejoin P14.",
                                       "Box, box. Box this lap."])

    def test_the_class_place_with_more_than_one_class(self):
        said = self.said(classes=("LMGT3", "Hypercar"))
        self.assertEqual(said[0], "Box this lap. Energy to 100 percent. Fuel, 62 litres. New tyres. Rejoin P5 in class.")
        self.assertEqual(said[1], "Box, box. Box this lap.")

    def test_nothing_said_about_it_when_it_is_not_known(self):
        self.assertEqual(self.said(rejoin=False)[0], "Box this lap. Energy to 100 percent. Fuel, 62 litres. New tyres.")
        self.assertEqual(rejoin_words({"rejoin": None}, False), "")
        self.assertEqual(rejoin_words(None, True), "")


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pit = (WEB / "pit.html").read_text(encoding="utf-8")
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")

    def test_the_pit_screen_shows_out_p14_big(self):
        self.assertIn('<div id="c-out"></div>', self.pit)
        self.assertIn("'Out P' + r.place + (multiClass(s) ? ' (P' + r.class_place + ' in class)' : '')", self.pit)
        self.assertIn("el('small', '', 'est.')", self.pit)
        # For the stop being counted down to (locked or recommended), and for the stop under way
        # only when it is the locked plan's (the recommended plan's first stop is the next one).
        self.assertIn("out = n.source === 'locked' ? outText(n.take, s) : ''", self.pit)

    def test_each_plan_on_the_main_page_shows_where_it_comes_out(self):
        self.assertIn("'out P' + r.place + (multi ? ' (P' + r.class_place + ' in class)' : '') + ' est.'", self.main)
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
        # place the car comes out in.
        for seed, out in ((1, 3), (5, 5)):
            sim, eng = Simulator(race_minutes=60, seed=seed, exact_pits=True), Engineer(log_dir=None)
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


if __name__ == "__main__":
    unittest.main()
