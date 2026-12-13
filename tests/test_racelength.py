"""How many laps the player's race will run: the leader decides, and the answer is held steady."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer.racelength import RaceLength, Runner


def me(to_line_s, laps=5, lap_s=100.0):
    return Runner(laps, to_line_s, lap_s)


class PlayerLeadsTests(unittest.TestCase):
    def test_finish_is_the_first_crossing_after_the_clock_runs_out(self):
        # Crossings at 50, 150 ... 950, 1050 s: with 1000 s left the one at 1050 is the finish.
        r = RaceLength()
        self.assertEqual(r.update(time_left_s=1000.0, me=me(50.0)), 5 + 1 + 10)
        self.assertEqual(r.plain, 16)

    def test_too_close_to_call_plans_for_the_extra_lap(self):
        # The line comes up 3 s after the clock runs out: a little quicker and there is another lap.
        r = RaceLength()
        self.assertEqual(r.update(time_left_s=1047.0, me=me(50.0)), 17)
        self.assertEqual(r.plain, 16)

    def test_the_answer_does_not_flick_between_two_counts(self):
        r = RaceLength()
        seen = [r.update(time_left_s=t, me=me(50.0)) for t in (1030.0, 1041.0, 1043.0, 1041.0, 1043.0, 1036.0, 1043.0)]
        # Up once the extra lap is within the band (8 s here); after that, small moves change nothing.
        self.assertEqual(seen, [16, 16, 17, 17, 17, 17, 17])
        self.assertEqual(r.update(time_left_s=1033.0, me=me(50.0)), 16)      # ruled out by twice the band
        self.assertEqual(r.update(time_left_s=1041.0, me=me(50.0)), 16)

    def test_the_band_narrows_as_the_finish_nears(self):
        # The same 5 s margin: too close to call with ten laps to go, clear on the last lap.
        self.assertEqual(RaceLength().update(time_left_s=1045.0, me=me(50.0)), 17)
        self.assertEqual(RaceLength().update(time_left_s=106.0, me=me(111.0, laps=23, lap_s=111.0)), 24)

    def test_last_lap_holds_no_stale_extra_lap(self):
        r = RaceLength()
        self.assertEqual(r.update(time_left_s=219.0, me=me(111.0, laps=22, lap_s=111.0)), 25)   # 3 s in it: either
        self.assertEqual(r.update(time_left_s=160.0, me=me(56.0, laps=22, lap_s=111.0)), 24)    # 7 s in it, band 3 s
        seen = [r.update(time_left_s=106.0 - t, me=me(111.0 - t, laps=23, lap_s=111.0)) for t in range(0, 105, 5)]
        self.assertEqual(set(seen), {24})
        self.assertEqual(r.update(time_left_s=0.0, me=me(2.0, laps=23, lap_s=111.0)), 24)

    def test_never_fewer_laps_than_the_one_being_driven(self):
        r = RaceLength()
        self.assertEqual(r.update(time_left_s=40.0, me=me(60.0)), 6)
        self.assertEqual(r.update(time_left_s=50.0, me=me(99.0, laps=6)), 7)   # raced on over the line after all

    def test_lap_limit(self):
        r = RaceLength()
        self.assertEqual(r.update(time_left_s=None, me=me(50.0, laps=3), max_laps=10), 10)
        self.assertEqual(r.update(time_left_s=120.0, me=me(50.0, laps=3), max_laps=10), 5)   # the clock comes first
        self.assertIsNone(RaceLength().update(time_left_s=None, me=me(50.0)))                # nothing to go on
        done = RaceLength()
        self.assertEqual(done.update(time_left_s=None, me=me(99.0, laps=10), max_laps=10), 10)


class LeaderDecidesTests(unittest.TestCase):
    def test_leader_crossing_just_before_time_gives_everyone_another_lap(self):
        # Leader crosses 5 s before the clock runs out, the player 15 s after it. On the player's
        # own clock that crossing looks like the finish; in fact the leader still has a lap to do.
        alone, real = RaceLength(), RaceLength()
        self.assertEqual(alone.update(time_left_s=305.0, me=me(20.0, laps=20)), 24)
        self.assertEqual(real.update(time_left_s=305.0, me=me(20.0, laps=20), leader=Runner(21, 100.0, 100.0),
                                     leader_id=1), 25)                 # the leader has just started lap 22
        self.assertEqual(real.plain, 25)

    def test_a_car_close_behind_the_leader_gets_the_leaders_laps_not_one_more(self):
        # The player's lap average is a little quicker than the leader's, so a naive forecast has
        # the player reach the line first on the last lap. That would make the player the leader.
        r = RaceLength()
        total = r.update(time_left_s=2000.0, me=me(51.0, laps=5, lap_s=99.5), leader=Runner(5, 50.0, 100.0), leader_id=1)
        self.assertEqual(total, 5 + 1 + 20)

    def test_a_lapped_car_finishes_a_lap_down(self):
        r = RaceLength()
        total = r.update(time_left_s=1000.0, me=me(60.0, laps=4, lap_s=104.0), leader=Runner(5, 50.0, 100.0), leader_id=1)
        self.assertEqual(total, 15)       # leader: 16 laps, flag at 1050 s; the player's 15th lap ends at 1100 s

    def test_once_the_leader_has_the_flag_the_next_crossing_is_the_finish(self):
        r = RaceLength()
        r.update(time_left_s=30.0, me=me(70.0, laps=20), leader=Runner(20, 40.0, 100.0), leader_id=1)
        self.assertEqual(r.update(time_left_s=0.0, me=me(40.0, laps=20), leader=Runner(20, 10.0, 100.0), leader_id=1), 21)
        # The leader crosses: a fact now, however long the leader's next lap would take.
        self.assertEqual(r.update(time_left_s=0.0, me=me(25.0, laps=20), leader=Runner(21, 95.0, 100.0), leader_id=1), 21)
        self.assertEqual(r.update(time_left_s=0.0, me=me(1.0, laps=20), leader=Runner(21, 71.0, 100.0), leader_id=1), 21)

    def test_lap_limit_is_the_leaders(self):
        r = RaceLength()
        lead = Runner(6, 50.0, 100.0)
        self.assertEqual(r.update(time_left_s=None, me=me(70.0, laps=6, lap_s=101.0), leader=lead, leader_id=1, max_laps=10), 10)
        lapped = RaceLength()
        self.assertEqual(lapped.update(time_left_s=None, me=me(90.0, laps=5, lap_s=104.0), leader=lead, leader_id=1,
                                       max_laps=10), 9)


class OneLapOfDoubtTests(unittest.TestCase):
    def test_a_lapped_car_right_behind_the_leader_is_given_one_lap_of_doubt_not_two(self):
        # The leader is due over the line 2.7 s after the clock runs out, and the player, a lap
        # down, is 2 s behind on the road: two close calls. Each was given a lap: 26 shown for
        # a race of 24, and that was enough to call a stop nobody needed.
        r = RaceLength()
        total = r.update(time_left_s=1054.3, me=Runner(14, 60.0, 111.0), leader=Runner(15, 58.0, 111.0), leader_id=7)
        self.assertEqual((r.plain, total), (24, 25))
        for lap in range(1, 9):                                     # and it stays so, lap after lap
            total = r.update(time_left_s=1054.3 - 111.0 * lap, me=Runner(14 + lap, 60.0, 111.0),
                             leader=Runner(15 + lap, 58.0, 111.0), leader_id=7)
            self.assertEqual((r.plain, total), (24, 25), lap)

    def test_each_close_call_still_counts_on_its_own(self):
        # The leader against the clock (the player well clear of the leader's flag)...
        r = RaceLength()
        self.assertEqual(r.update(time_left_s=1047.0, me=Runner(4, 90.0, 100.0), leader=Runner(5, 50.0, 100.0),
                                  leader_id=1), 16)
        self.assertEqual(r.plain, 15)
        # ...and the player against the leader's flag (the leader well clear of the clock).
        r = RaceLength()
        self.assertEqual(r.update(time_left_s=1000.0, me=Runner(4, 53.0, 100.0), leader=Runner(5, 50.0, 100.0),
                                  leader_id=1), 16)
        self.assertEqual(r.plain, 15)

    def test_a_lower_count_has_to_stand_for_a_few_seconds(self):
        # With the session time given, a count that is on its way down for an instant (one car
        # over the line with a new lap time, the other not yet) is not shown and taken back.
        r = RaceLength()
        self.assertEqual(r.update(time_left_s=1043.0, me=me(50.0), now_s=0.0), 17)
        self.assertEqual(r.update(time_left_s=1033.0, me=me(50.0), now_s=0.1), 17)    # ruled out, but only just now
        self.assertEqual(r.update(time_left_s=1043.0, me=me(50.0), now_s=0.4), 17)    # and back again
        self.assertEqual(r.update(time_left_s=1033.0, me=me(50.0), now_s=1.0), 17)
        self.assertEqual(r.update(time_left_s=1033.0, me=me(50.0), now_s=5.9), 17)
        self.assertEqual(r.update(time_left_s=1033.0, me=me(50.0), now_s=6.0), 16)    # five seconds on: taken
        self.assertEqual(r.update(time_left_s=1047.0, me=me(50.0), now_s=6.1), 17)    # up is never held back


class ClockAndLapLimitTests(unittest.TestCase):
    def test_a_clock_that_has_run_out_is_remembered_when_it_is_no_longer_sent(self):
        # A race with a lap limit of 30 and a clock that runs out on lap 24. The reader sends no
        # clock once it is at zero. That is not "no clock": it put the total up to 30 on the last lap.
        r = RaceLength()
        self.assertEqual(r.update(time_left_s=40.0, me=me(60.0, laps=23), max_laps=30), 24)
        self.assertEqual(r.update(time_left_s=None, me=me(20.0, laps=23), max_laps=30), 24)
        self.assertFalse(r.flag_out)
        self.assertEqual(r.update(time_left_s=None, me=me(99.0, laps=24), max_laps=30), 24)
        self.assertTrue(r.flag_out)                                  # over the line after time ran out
        # A race that never had a clock is another thing.
        laps_only = RaceLength()
        self.assertEqual(laps_only.update(time_left_s=None, me=me(20.0, laps=23), max_laps=30), 30)
        self.assertFalse(laps_only.clock_seen)

    def test_whether_the_clock_or_the_lap_limit_ends_the_race(self):
        # (For the plans: in a race the clock ends, quicker tyres fit more laps; under a lap limit not.)
        self.assertIsNone(RaceLength().clock_binds)                                     # no forecast yet
        r = RaceLength()
        r.update(time_left_s=1000.0, me=me(50.0))                                       # a clock, no limit
        self.assertTrue(r.clock_binds)
        r = RaceLength()
        r.update(time_left_s=1000.0, me=me(50.0), max_laps=100000 - 1)                  # a limit far off (LMU, iRacing)
        self.assertTrue(r.clock_binds)
        r = RaceLength()
        r.update(time_left_s=1000.0, me=me(50.0), max_laps=12)                          # 6 laps to the limit, 10 on the clock
        self.assertFalse(r.clock_binds)
        r = RaceLength()
        r.update(time_left_s=None, me=me(50.0), max_laps=12)                            # laps only
        self.assertFalse(r.clock_binds)
        # Once the clock has run out it ends the race at the next crossing, whatever the limit.
        r = RaceLength()
        r.update(time_left_s=40.0, me=me(60.0, laps=23), max_laps=30)
        self.assertTrue(r.clock_binds)
        r.update(time_left_s=None, me=me(20.0, laps=23), max_laps=30)
        self.assertTrue(r.clock_binds)


if __name__ == "__main__":
    unittest.main()
