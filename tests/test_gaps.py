"""Gaps between cars, and who is ahead and behind.

A gap in seconds is the time the car behind needs to reach where the car ahead is now.
In the app's first real race it was worked out as distance times the player's lap time,
which read 66 s for a car that was 76 s behind; the cars named ahead and behind were only
looked up once a lap; and an unknown gap was shown as 0.0. These tests use made-up cars.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer.engineer import Engineer
from race_engineer.model import CarSnap, Snapshot


def car(car_id, place, laps, frac, *, last=None, best=None, cls="LMGT3", in_pit=False, speed=200.0):
    return CarSnap(id=car_id, number=str(car_id), driver=f"Driver {car_id}", cls=cls, place=place, laps=laps,
                   lap_frac=frac, x=0.0, y=0.0, speed_kph=speed, in_pit=in_pit, last_lap_s=last,
                   best_lap_s=best if best is not None else last)


def update(eng, et, cars, **extra):
    """One update with the player as car 1."""
    return eng.update(Snapshot(
        elapsed_s=et, time_left_s=3600.0 - et, flag="green", yellow_sectors=[False] * 3, cars=cars, player_id=1,
        fuel_l=60.0, fuel_capacity_l=100.0, energy_pct=None, track_name="Test Ring", track_length_m=5000.0,
        extra=extra))


def row(state, car_id):
    return next(c for c in state["cars"] if c["id"] == car_id)


class GapTests(unittest.TestCase):
    def test_a_gap_is_the_time_the_car_behind_needs_at_its_own_pace(self):
        # Watkins Glen, as measured: the first 39.7% of the lap is 35% of the lap time. The
        # player (111.6 s laps) is on the line; a slower car (116.8 s laps) is 0.595 of a lap
        # behind by distance. Distance times the player's lap time made that 66.4 s.
        eng = Engineer(log_dir=None)
        eng.profile.use_sectors((0.397, 0.7), (35.0, 32.662, 32.338))     # even speed after sector 1
        me = car(1, 1, 20, 0.0, last=111.6)
        slower = car(2, 2, 19, 0.405, last=116.8)
        state = update(eng, 2300.0, [me, slower])
        self.assertAlmostEqual(0.595 * 111.6, 66.4, delta=0.05)           # the old sum
        behind = state["rivals"]["behind"]
        # 0.3586 of its lap time done, 0.6414 to do, at 116.8 s a lap.
        self.assertAlmostEqual(behind["gap_s"], 74.9, delta=0.1)
        self.assertAlmostEqual(behind["gap_s"], 76.0, delta=1.5)          # the game had it 76.2 s behind
        self.assertEqual(row(state, 2)["gap_s"], behind["gap_s"])         # the timing table agrees
        self.assertEqual(row(state, 2)["int_s"], behind["gap_s"])
        self.assertEqual((row(state, 1)["gap_laps"], row(state, 1)["gap_s"]), (0, 0.0))

    def test_the_gap_does_not_swing_as_the_cars_go_round_an_uneven_lap(self):
        # A car a steady 20 s behind on a lap whose first 40% of distance takes 60% of the time.
        eng = Engineer(log_dir=None)
        eng.profile.use_sectors((0.4, 0.7), (60.0, 20.0, 20.0))

        def where(seconds_into_lap):                 # distance fraction a car has reached
            s = seconds_into_lap % 100.0
            return 0.4 * s / 60.0 if s <= 60.0 else 0.4 + 0.6 * (s - 60.0) / 40.0

        gaps, by_distance = [], []
        for t in range(0, 100, 5):
            mine, theirs = where(t + 20.0), where(t)
            laps = 10 if t + 20 < 100 else 11
            state = update(eng, 1000.0 + t, [car(1, 1, laps, mine, last=100.0), car(2, 2, 10, theirs, last=100.0)])
            gaps.append(state["rivals"]["behind"]["gap_s"])
            by_distance.append(((laps + mine) - (10 + theirs)) * 100.0)
        self.assertTrue(all(abs(g - 20.0) <= 0.1 for g in gaps), gaps)
        self.assertGreater(max(by_distance) - min(by_distance), 15.0)     # what distance alone would show

    def test_whole_laps_count_as_whole_laps(self):
        eng = Engineer(log_dir=None)
        state = update(eng, 900.0, [car(1, 1, 12, 0.50, last=100.0), car(2, 2, 10, 0.25, last=104.0)])
        lapped = row(state, 2)
        self.assertEqual((lapped["gap_laps"], lapped["gap_s"]), (2, None))          # shown as "+2 laps"
        self.assertAlmostEqual(state["rivals"]["behind"]["gap_s"], 2.25 * 104.0, delta=0.1)
        # Just short of a lap down is still seconds.
        state = update(eng, 901.0, [car(1, 1, 12, 0.50, last=100.0), car(2, 2, 11, 0.55, last=104.0)])
        self.assertEqual((row(state, 2)["gap_laps"], row(state, 2)["gap_s"]), (0, 98.8))

    def test_each_car_is_timed_at_its_own_pace(self):
        eng = Engineer(log_dir=None)

        def state(et, laps, last, in_pit=False):
            return update(eng, et, [car(1, 1, laps + 1, 0.0, last=100.0),
                                    car(2, 2, laps, 0.9, last=last, best=108.0, in_pit=in_pit)])

        gap = lambda s: s["rivals"]["behind"]["gap_s"]
        self.assertAlmostEqual(gap(state(0.0, 3, 109.0)), 10.8, delta=0.05)     # nothing seen yet: its best
        self.assertAlmostEqual(gap(state(110.0, 4, 110.0)), 11.0, delta=0.05)   # its last lap, an ordinary one
        self.assertAlmostEqual(gap(state(221.0, 5, 111.0)), 11.1, delta=0.05)
        # A lap with a spin in it is not its pace: the middle of its last few is.
        self.assertAlmostEqual(gap(state(371.0, 6, 150.0)), 11.1, delta=0.05)
        # Nor is a lap through the pits.
        state(400.0, 6, 150.0, in_pit=True)
        self.assertAlmostEqual(gap(state(541.0, 7, 170.0)), 11.1, delta=0.05)
        self.assertAlmostEqual(gap(state(651.0, 8, 109.0)), 10.9, delta=0.05)   # back to its last lap

    def test_laps_on_which_a_car_stopped_on_track_are_not_its_pace(self):
        # A rival that comes to a stop on two laps running: 127 and 133 s among its usual 105.
        # Kept as ordinary laps they made its pace 127 s, and a gap of 18 s read as 22.
        eng = Engineer(log_dir=None)

        def state(et, laps, last, frac=0.9, speed=200.0):
            return update(eng, et, [car(1, 1, laps + 1, 0.0, last=100.0),
                                    car(2, 2, laps, frac, last=last, best=104.6, speed=speed)])

        gap = lambda s: s["rivals"]["behind"]["gap_s"]
        state(0.0, 3, 106.0)
        self.assertAlmostEqual(gap(state(105.0, 4, 105.0)), 10.5, delta=0.05)
        state(150.0, 4, 105.0, frac=0.4, speed=3.0)                   # stopped on track
        self.assertAlmostEqual(gap(state(232.0, 5, 127.0)), 10.5, delta=0.05)
        state(280.0, 5, 127.0, frac=0.4, speed=3.0)                   # and again
        self.assertAlmostEqual(gap(state(365.0, 6, 132.6)), 10.5, delta=0.05)
        self.assertEqual(list(eng._car_laps[2][2]), [105.0])          # neither lap was kept
        self.assertAlmostEqual(gap(state(470.0, 7, 105.2)), 10.5, delta=0.05)

    def test_a_lap_behind_the_safety_car_is_not_a_cars_pace(self):
        eng = Engineer(log_dir=None)
        cars = lambda laps, last: [car(1, 1, laps + 1, 0.0, last=100.0), car(2, 2, laps, 0.9, last=last, best=104.6)]
        update(eng, 0.0, cars(3, 106.0))
        update(eng, 105.0, cars(4, 105.0))
        update(eng, 200.0, cars(4, 105.0), full_course_yellow=True)
        state = update(eng, 300.0, cars(5, 190.0))
        self.assertEqual(list(eng._car_laps[2][2]), [105.0])
        self.assertAlmostEqual(state["rivals"]["behind"]["gap_s"], 10.5, delta=0.05)

    def test_the_car_ahead_is_timed_at_the_players_pace(self):
        eng = Engineer(log_dir=None)
        state = update(eng, 500.0, [car(2, 1, 6, 0.30, last=95.0), car(1, 2, 6, 0.20, last=100.0, best=99.0)])
        self.assertAlmostEqual(state["rivals"]["ahead"]["gap_s"], 9.9, delta=0.05)  # the player has to drive it
        self.assertAlmostEqual(row(state, 1)["gap_s"], 9.9, delta=0.05)


class GapOrderTests(unittest.TestCase):
    """The Gap column goes down the page in the order of the places. Barcelona, 40 s behind the
    leader: P5 +41.1, P6 +42.0, P7 +40.9, P8 +45.2. Each gap is the time that car needs to reach where
    the leader is at its own pace, and the car in P7, just out on new tyres, was lapping 3 s quicker
    than the car a few tenths ahead of it."""

    def cars(self):
        # 104 s laps. P6 is 0.396 of a lap behind the leader on worn tyres (106 s laps: 42.0 s); P7 is
        # 0.3 s further back on the road on new tyres (102.5 s laps: 0.399 of a lap, 40.9 s).
        return [car(2, 1, 20, 0.500, last=104.0), car(3, 2, 20, 0.105, last=104.0), car(4, 3, 20, 0.104, last=106.0),
                car(1, 4, 20, 0.101, last=102.5), car(5, 5, 20, 0.066, last=104.0), car(6, 6, 18, 0.9, last=104.0)]

    def test_a_car_is_never_shown_nearer_the_leader_than_the_car_ahead_of_it(self):
        eng = Engineer(log_dir=None)
        state = update(eng, 5000.0, self.cars())
        gaps = [row(state, i)["gap_s"] for i in (2, 3, 4, 1, 5)]
        self.assertEqual(gaps, [0.0, 41.1, 42.0, 42.0, 45.1])             # P7's own sum: 0.399 x 102.5 = 40.9
        self.assertEqual(gaps, sorted(gaps))
        # The gap to the car a place ahead is its own figure still, and the lapped car is laps, not seconds.
        self.assertAlmostEqual(row(state, 1)["int_s"], 0.3, delta=0.05)
        self.assertEqual(state["rivals"]["ahead"]["gap_s"], row(state, 1)["int_s"])
        self.assertEqual((row(state, 6)["gap_laps"], row(state, 6)["gap_s"]), (1, None))

    def test_not_in_practice_where_the_places_are_by_lap_time(self):
        # Second on lap times but well up the road from the third car: nothing to put in order.
        eng = Engineer(log_dir=None)
        cars = [car(2, 1, 5, 0.9, last=100.0), car(3, 2, 5, 0.3, last=101.0), car(1, 3, 5, 0.7, last=102.0)]
        state = update(eng, 600.0, cars, session=1)
        self.assertEqual([row(state, i)["gap_s"] for i in (2, 3, 1)], [0.0, 60.6, 20.4])
        race = update(Engineer(log_dir=None), 600.0, cars)
        self.assertEqual([row(race, i)["gap_s"] for i in (2, 3, 1)], [0.0, 60.6, 60.6])


class UnknownGapTests(unittest.TestCase):
    def test_an_unknown_gap_is_none_never_zero(self):
        # The first lap of a race: nobody has a lap time, so there is nothing to turn distance into seconds.
        eng = Engineer(log_dir=None)
        state = update(eng, 150.0, [car(2, 1, 0, 0.50), car(3, 2, 0, 0.45), car(1, 3, 0, 0.30)])
        self.assertEqual((row(state, 2)["gap_laps"], row(state, 2)["gap_s"]), (0, 0.0))     # the leader itself
        for car_id in (3, 1):
            self.assertEqual((row(state, car_id)["gap_laps"], row(state, car_id)["gap_s"]), (0, None))
            self.assertIsNone(row(state, car_id)["int_s"])
        ahead = state["rivals"]["ahead"]
        self.assertEqual((ahead["number"], ahead["gap_s"], ahead["closing_s_per_lap"]), ("3", None, None))
        # Even level on the grid, where every car reads as the very start of lap 1.
        state = update(eng, 151.0, [car(2, 1, 0, 0.0), car(1, 2, 0, 0.0)])
        self.assertIsNone(row(state, 1)["gap_s"])

    def test_a_figure_appears_with_the_first_lap_time_in_the_class(self):
        # The class leader has finished lap 1; the player, still on lap 1, has no lap time of their own.
        eng = Engineer(log_dir=None)
        state = update(eng, 150.0, [car(2, 1, 1, 0.05, last=113.0), car(1, 2, 0, 0.85)])
        self.assertEqual(state["player"]["avg_lap_from"], "class")
        self.assertAlmostEqual(row(state, 1)["gap_s"], 0.2 * 113.0, delta=0.05)

    def test_an_opening_lap_is_not_the_multiplier_when_there_is_something_better(self):
        # Lap 2. The player's opening lap took 140 s (formation running, a spin); the best in class is 113 s.
        eng = Engineer(log_dir=None)
        state = update(eng, 300.0, [car(2, 1, 1, 0.40, last=113.0), car(1, 2, 1, 0.30, last=140.0),
                                    car(3, 3, 1, 0.20, last=131.0)])
        self.assertAlmostEqual(row(state, 1)["gap_s"], 11.3, delta=0.05)        # not 14.0
        self.assertAlmostEqual(state["rivals"]["behind"]["gap_s"], 11.3, delta=0.05)   # not 13.1
        # With nothing better, the opening lap is still better than no figure at all.
        alone = update(Engineer(log_dir=None), 300.0, [car(1, 1, 1, 0.30, last=140.0), car(3, 2, 1, 0.20, last=None)])
        self.assertAlmostEqual(row(alone, 3)["gap_s"], 14.0, delta=0.05)

    def test_a_car_in_another_class_is_timed_on_its_own_class(self):
        eng = Engineer(log_dir=None)
        state = update(eng, 300.0, [
            car(4, 1, 1, 0.60, last=95.0, cls="Hypercar"), car(5, 2, 1, 0.50, last=99.0, cls="Hypercar"),
            car(2, 3, 1, 0.40, last=113.0), car(1, 4, 1, 0.30, last=140.0)])
        self.assertAlmostEqual(row(state, 5)["gap_s"], 9.5, delta=0.05)         # 0.1 of a 95 s lap, not of 113 s
        self.assertAlmostEqual(row(state, 1)["gap_s"], 0.3 * 113.0, delta=0.05)

    def test_an_order_that_was_not_set_on_the_road_gives_no_gap(self):
        # Practice: second on lap times, but far up the road from the fastest car.
        eng = Engineer(log_dir=None)
        state = update(eng, 600.0, [car(2, 1, 3, 0.20, last=100.0), car(1, 2, 5, 0.60, last=101.0)])
        self.assertEqual((row(state, 1)["gap_laps"], row(state, 1)["gap_s"]), (0, None))
        self.assertIsNone(state["rivals"]["ahead"]["gap_s"])
        # Two cars swapping places, the places a moment behind the road: level, not unknown.
        state = update(eng, 601.0, [car(2, 1, 5, 0.600, last=100.0), car(1, 2, 5, 0.605, last=101.0)])
        self.assertEqual(row(state, 1)["gap_s"], 0.0)


class RivalTests(unittest.TestCase):
    """Who is ahead and behind in class, kept up to date between crossings of the line."""

    def test_ahead_and_behind_follow_the_road_all_the_way_round_the_lap(self):
        eng = Engineer(log_dir=None)

        def names(state):
            r = state["rivals"]
            return (r["ahead"] and r["ahead"]["number"], r["behind"] and r["behind"]["number"])

        fast = car(9, 1, 6, 0.90, last=90.0, cls="Hypercar")              # another class: never a rival
        state = update(eng, 100.0, [fast, car(2, 2, 6, 0.30, last=100.0), car(3, 3, 6, 0.25, last=100.0),
                                    car(1, 4, 6, 0.20, last=100.0)])
        self.assertEqual(names(state), ("3", None))
        # Same lap, no crossing of the line: the player passes car 3...
        state = update(eng, 120.0, [fast, car(2, 2, 6, 0.50, last=100.0), car(1, 3, 6, 0.46, last=100.0),
                                    car(3, 4, 6, 0.44, last=100.0)])
        self.assertEqual(names(state), ("2", "3"))
        self.assertAlmostEqual(state["rivals"]["ahead"]["gap_s"], 4.0, delta=0.05)
        self.assertAlmostEqual(state["rivals"]["behind"]["gap_s"], 2.0, delta=0.05)
        # ...and then car 2, to lead the class: nobody is ahead, though a Hypercar is up the road.
        state = update(eng, 140.0, [fast, car(1, 2, 6, 0.72, last=100.0), car(2, 3, 6, 0.70, last=100.0),
                                    car(3, 4, 6, 0.64, last=100.0)])
        self.assertEqual(names(state), (None, "2"))
        self.assertAlmostEqual(state["rivals"]["behind"]["gap_s"], 2.0, delta=0.05)

    def test_closing_rate_needs_two_crossings_of_the_line_against_the_same_car(self):
        eng = Engineer(log_dir=None)

        def behind(et, my_laps, my_frac, *others):
            """others: (car id, laps, frac) in the order they follow the player."""
            cars = [car(1, 1, my_laps, my_frac, last=100.0)]
            cars += [car(cid, i + 2, laps, frac, last=100.0) for i, (cid, laps, frac) in enumerate(others)]
            b = update(eng, et, cars)["rivals"]["behind"]
            return b["number"], b["gap_s"], b["closing_s_per_lap"]

        x, y = 2, 3
        self.assertEqual(behind(50.0, 5, 0.50, (x, 5, 0.40), (y, 5, 0.30)), ("2", 10.0, None))
        self.assertEqual(behind(100.0, 6, 0.00, (x, 5, 0.90), (y, 5, 0.80)), ("2", 10.0, None))    # first crossing
        self.assertEqual(behind(150.0, 6, 0.50, (x, 6, 0.38), (y, 6, 0.30)), ("2", 12.0, None))    # no rate mid-lap
        self.assertEqual(behind(200.0, 7, 0.00, (x, 6, 0.86), (y, 6, 0.80)), ("2", 14.0, -4.0))    # second: 10 -> 14
        self.assertEqual(behind(250.0, 7, 0.50, (x, 7, 0.35), (y, 7, 0.30)), ("2", 15.0, -4.0))    # gap live, rate held
        # Car 3 gets past car 2: the rate belonged to car 2 and is not shown against car 3.
        self.assertEqual(behind(270.0, 7, 0.70, (y, 7, 0.56), (x, 7, 0.54)), ("3", 14.0, None))
        self.assertEqual(behind(300.0, 8, 0.00, (y, 7, 0.87), (x, 7, 0.80)), ("3", 13.0, None))    # its first crossing
        self.assertEqual(behind(400.0, 9, 0.00, (y, 8, 0.90), (x, 8, 0.80)), ("3", 10.0, 3.0))     # closing: 13 -> 10

    def test_nothing_to_close_on_when_leading_and_the_rate_restarts_after(self):
        eng = Engineer(log_dir=None)

        def ahead(et, cars):
            return update(eng, et, cars)["rivals"]["ahead"]

        ahead(50.0, [car(2, 1, 5, 0.55, last=100.0), car(1, 2, 5, 0.50, last=100.0)])
        first = ahead(100.0, [car(2, 1, 6, 0.05, last=100.0), car(1, 2, 6, 0.00, last=100.0)])
        self.assertEqual((first["gap_s"], first["closing_s_per_lap"]), (5.0, None))
        second = ahead(200.0, [car(2, 1, 7, 0.04, last=100.0), car(1, 2, 7, 0.00, last=100.0)])
        self.assertEqual((second["gap_s"], second["closing_s_per_lap"]), (4.0, 1.0))
        self.assertIsNone(ahead(300.0, [car(1, 1, 8, 0.00, last=100.0), car(2, 2, 7, 0.99, last=100.0)]))   # led over the line
        again = ahead(400.0, [car(2, 1, 9, 0.02, last=100.0), car(1, 2, 9, 0.00, last=100.0)])
        self.assertEqual((again["number"], again["gap_s"], again["closing_s_per_lap"]), ("2", 2.0, None))

    def test_each_state_keeps_its_own_rivals(self):
        # The server turns a state into text after the next update may have begun.
        eng = Engineer(log_dir=None)
        first = update(eng, 100.0, [car(2, 1, 6, 0.30, last=100.0), car(1, 2, 6, 0.20, last=100.0)])
        update(eng, 101.0, [car(1, 1, 6, 0.32, last=100.0), car(2, 2, 6, 0.31, last=100.0)])
        self.assertEqual(first["rivals"]["ahead"]["number"], "2")
        self.assertIsNone(first["rivals"]["behind"])


class PitTimesTests(unittest.TestCase):
    def test_pit_lane_loss_says_where_it_came_from(self):
        eng = Engineer(log_dir=None)
        cars = [car(1, 1, 3, 0.2, last=100.0)]
        assumed = update(eng, 10.0, cars)["pit_times"]
        self.assertEqual((assumed["source"], assumed["pit_lane_loss_source"]), ("assumed", "assumed"))
        # The game gives the fuel and tyre figures. The pit lane loss is still the app's own.
        game = update(eng, 11.0, cars, pit_times={"refuel_l_per_s": 4.0, "tyre_change_s": 12.0})["pit_times"]
        self.assertEqual((game["source"], game["pit_lane_loss_source"]), ("game", "assumed"))
        self.assertEqual((game["refuel_l_per_s"], game["pit_lane_loss_s"]), (4.0, assumed["pit_lane_loss_s"]))
        # Only a source that sends the figure itself may call it its own.
        sent = update(eng, 12.0, cars, pit_times={"refuel_l_per_s": 4.0, "pit_lane_loss_s": 27.0})["pit_times"]
        self.assertEqual((sent["pit_lane_loss_s"], sent["pit_lane_loss_source"]), (27.0, "game"))


if __name__ == "__main__":
    unittest.main()
