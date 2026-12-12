"""How lap time is spread round the lap: learning it, the fall-backs, and the answers it gives."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer.engineer import Engineer
from race_engineer.lapprofile import LapProfile
from race_engineer.simulator import Simulator

LAP_S = 100.0


def shape(frac):
    """A lap whose first 40% of distance is quick (30% of the time) and the rest slow."""
    return 0.75 * frac if frac < 0.4 else 0.3 + (frac - 0.4) * 0.7 / 0.6


def drive(profile, lap_s=LAP_S, step=0.002, counts=True, stop_at=None, stop_s=0.0, skip=None):
    """One lap of sightings; optionally the car stands still for `stop_s` at `stop_at`, or is not
    seen at all between the two fractions in `skip`."""
    frac, lost = step, 0.0
    while frac < 1.0:
        if stop_at is not None and lost == 0.0 and frac >= stop_at:
            lost = stop_s
        if not (skip and skip[0] < frac < skip[1]):
            profile.note(frac, shape(frac) * lap_s + lost)
        frac += step
    profile.lap_done(lap_s + lost, counts=counts)


class LapProfileTests(unittest.TestCase):
    def test_distance_is_time_until_something_better_is_known(self):
        p = LapProfile()
        self.assertEqual(p.source, "distance")
        self.assertAlmostEqual(p.time_fraction(0.4), 0.4)
        self.assertAlmostEqual(p.seconds_to_line(0.25, 80.0), 60.0)

    def test_sector_split_is_the_first_fall_back(self):
        p = LapProfile()
        p.use_sectors([0.4, 0.65], (35.0, 25.0, 40.0))       # 40% of the distance in 35% of the time
        self.assertEqual(p.source, "sectors")
        self.assertAlmostEqual(p.time_fraction(0.4), 0.35)
        self.assertAlmostEqual(p.time_fraction(0.2), 0.175)
        self.assertAlmostEqual(p.time_fraction(0.65), 0.60)
        self.assertAlmostEqual(p.time_fraction(1.0), 1.0)
        p.use_sectors(None, (35.0, 25.0, 40.0))               # no sector ends for this track: back to distance
        self.assertEqual(p.source, "distance")
        p.use_sectors([0.7, 0.3], (35.0, 25.0, 40.0))         # nonsense is refused
        self.assertEqual(p.source, "distance")

    def test_learns_the_shape_of_the_lap_from_one_lap(self):
        p = LapProfile()
        p.use_sectors([0.4, 0.65], (50.0, 25.0, 25.0))
        drive(p)
        self.assertEqual(p.source, "laps")                    # the car's own lap beats the sector split
        for frac in (0.0, 0.1, 0.4, 0.5, 0.77, 1.0):
            self.assertAlmostEqual(p.time_fraction(frac), shape(frac), delta=0.004, msg=frac)
        self.assertAlmostEqual(p.seconds_to_line(0.4, 110.0), 77.0, delta=0.5)

    def test_sightings_five_seconds_apart_are_enough(self):
        p = LapProfile()
        drive(p, step=0.045)
        for frac in (0.2, 0.4, 0.6, 0.9):
            self.assertAlmostEqual(p.time_fraction(frac), shape(frac), delta=0.02, msg=frac)

    def test_laps_that_do_not_count_or_were_not_watched_teach_nothing(self):
        p = LapProfile()
        drive(p, counts=False)                                # an opening lap, a lap through the pits
        self.assertEqual(p.source, "distance")
        drive(p, skip=(0.3, 0.6))                             # a long stretch with no sightings
        self.assertEqual(p.source, "distance")
        p.note(0.5, 50.0)                                     # first seen half-way round
        p.lap_done(LAP_S)
        self.assertEqual(p.source, "distance")
        drive(p)                                              # and it recovers on the next whole lap
        self.assertEqual(p.source, "laps")

    def test_one_lap_with_a_spin_does_not_bend_the_profile(self):
        p = LapProfile()
        drive(p)
        drive(p, stop_at=0.5, stop_s=20.0)                    # 20 s standing still half-way round
        drive(p)
        self.assertAlmostEqual(p.time_fraction(0.4), shape(0.4), delta=0.004)
        self.assertAlmostEqual(p.time_fraction(0.8), shape(0.8), delta=0.004)

    def test_a_lap_with_the_car_stood_still_on_it_teaches_nothing(self):
        # A spin on the first lap kept: 30 s at one spot. Taken as the shape of the lap it put
        # every time across that spot out by up to 11 s until two more laps out-voted it.
        p = LapProfile()
        p.use_sectors([0.4, 0.65], (30.0, 25.0, 45.0))
        frac, lost = 0.002, 0
        while frac < 1.0:
            if not lost and frac >= 0.5:
                for lost in range(1, 31):                         # seen once a second, going nowhere
                    p.note(frac, shape(frac) * LAP_S + lost)
            p.note(frac, shape(frac) * LAP_S + lost)
            frac += 0.002
        p.lap_done(LAP_S + lost)
        self.assertEqual(p.source, "sectors")
        drive(p)                                                  # the next lap is a proper one
        self.assertEqual(p.source, "laps")
        self.assertAlmostEqual(p.time_fraction(0.6), shape(0.6), delta=0.004)

    def test_a_lap_well_off_the_pace_is_left_out_until_that_is_the_pace(self):
        p = LapProfile()
        drive(p)
        for _ in range(2):                                        # 20% slower, with the time lost in one place
            drive(p, stop_at=0.5, stop_s=20.0)
            self.assertAlmostEqual(p.time_fraction(0.8), shape(0.8), delta=0.004)
        drive(p, stop_at=0.5, stop_s=20.0)                        # three in a row: this is how the lap goes now
        self.assertAlmostEqual(p.time_fraction(0.8), (shape(0.8) * LAP_S + 20.0) / (LAP_S + 20.0), delta=0.004)

    def test_seconds_between_two_points_goes_over_the_line(self):
        p = LapProfile()
        drive(p)
        self.assertAlmostEqual(p.seconds_between(0.2, 0.4, LAP_S), 15.0, delta=0.4)
        self.assertAlmostEqual(p.seconds_between(0.9, 0.1, LAP_S), (1 - shape(0.9)) * 100 + 7.5, delta=0.6)
        self.assertEqual(p.seconds_between(0.3, 0.3, LAP_S), 0.0)

    def test_the_engineer_learns_the_simulated_circuit(self):
        sim, eng = Simulator(race_minutes=20, seed=4), Engineer(log_dir=None)
        while sim.player.laps < 4:
            sim.step(0.5)
            eng.update(sim.snapshot())
        self.assertEqual(eng.profile.source, "laps")
        track = sim.track
        for frac in (0.25, 0.5, 0.75):
            upto = next(i for i, d in enumerate(track.cum) if d >= frac * track.length)   # stretches of track before it
            true = sum(s / v for s, v in zip(track.seg[:upto], track.profile[:upto])) / track.t0
            self.assertAlmostEqual(eng.profile.time_fraction(frac), true, delta=0.01, msg=frac)


if __name__ == "__main__":
    unittest.main()
