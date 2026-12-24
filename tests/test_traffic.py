"""Traffic calls (race_engineer/traffic.py): a faster class closing from behind, slower classes ahead
being caught, and the blue flag."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import iracing_source  # noqa: E402
from race_engineer.model import CarSnap, Snapshot  # noqa: E402
from race_engineer.traffic import (Traffic, ahead_words, approach_words, class_places, class_word,  # noqa: E402
                                   faster_classes, lapping_words, laps_up, save_traffic, saved_traffic,
                                   slower_classes)
from race_engineer.voice import INFO, TRAFFIC, URGENT, Announcer, Line  # noqa: E402

LENGTH = 5000.0                 # metres; GT3 laps 120 s, Hypercar laps 100 s


def car(i, cls, frac, best, in_pit=False, number=None, place=None, speed=200.0, out=None, laps=5):
    return CarSnap(id=i, number=number or str(i), driver="", cls=cls, place=place or i, laps=laps,
                   lap_frac=frac % 1.0, x=0.0, y=0.0, speed_kph=speed, in_pit=in_pit, last_lap_s=best,
                   best_lap_s=best, out=out)


def snap(t, cars, **extra):
    return Snapshot(elapsed_s=t, time_left_s=3600, flag="green", yellow_sectors=[False] * 3, cars=cars,
                    player_id=1, fuel_l=50, fuel_capacity_l=100, energy_pct=None, track_name="Test",
                    track_length_m=LENGTH, extra=extra)


def chase(tr, start_gap_s, until_gap_s, others=(), dt=0.1, t0=100.0, **extra):
    """A Hypercar starting `start_gap_s` behind the GT3 player and gaining 0.2 s a second; returns
    [(time, gap, words), ...] of everything said."""
    said, t = [], t0
    me_frac, hy_frac = 0.5, 0.5 - start_gap_s / 100.0
    while True:
        gap = (me_frac - hy_frac) * 100.0
        if gap < until_gap_s:
            break
        cars = [car(1, "GT3", me_frac, 120.0), car(2, "Hypercar", hy_frac, 100.0, number="7")]
        cars += [c(me_frac, hy_frac) for c in others]
        tr.update(snap(t, cars, **extra))
        said += [(round(t, 1), round(gap, 2), str(c)) for c in tr.calls]
        me_frac += dt / 120.0
        hy_frac += dt / 120.0 + 0.2 * dt / 100.0          # gains 0.2 s of gap a second
        t += dt
    return said


class WordsTests(unittest.TestCase):
    def test_words(self):
        self.assertEqual(class_word("Hypercar", 2), "Two Hypercars")
        self.assertEqual(class_word("LMP2", 3), "Three LMP2 cars")
        self.assertEqual(class_word("LMGT3"), "GT3")
        self.assertEqual(approach_words(["Hypercar"], 5.0), "Hypercar behind, 5 seconds.")
        self.assertEqual(approach_words(["Hypercar", "Hypercar"], 3.0), "Two Hypercars, 3 seconds.")
        self.assertEqual(approach_words(["Hypercar", "LMP2"], 1.0), "Hypercar and LMP2, 1 second.")


class FasterTests(unittest.TestCase):
    def test_from_laps_names_and_the_game(self):
        cars = [car(1, "GT3", 0.5, 120.0), car(2, "Hypercar", 0.1, 100.0), car(3, "GT4", 0.2, 130.0)]
        self.assertEqual(faster_classes(cars, "GT3", {}), ({"Hypercar"}, "laps"))
        cars = [car(1, "GT3", 0.5, None), car(2, "LMP2", 0.1, None)]
        self.assertEqual(faster_classes(cars, "GT3", {}), ({"LMP2"}, "names"))
        self.assertEqual(faster_classes(cars, "GT3", {"class_rel_speed": {"GT3": 80, "LMP2": 90}})[0], {"LMP2"})
        self.assertEqual(faster_classes(cars, "GT3", {"class_est_lap_s": {"GT3": 120.0, "LMP2": 125.0}})[0], set())
        self.assertEqual(faster_classes([car(1, "GT3", 0.5, 120.0)], "GT3", {}), (set(), None))


class CallTests(unittest.TestCase):
    def test_five_three_one(self):
        said = chase(Traffic(), 7.0, 0.3)
        self.assertEqual([w for _t, _g, w in said],
                         ["Hypercar behind, 5 seconds.", "Hypercar, 3 seconds.", "Hypercar, 1 second."])
        for (_t, gap, _w), step in zip(said, (5.0, 3.0, 1.0)):
            self.assertTrue(step - 0.3 < gap <= step + 0.2, (gap, step))      # a little early, never late

    def test_first_seen_close_gets_the_step_it_is_at(self):
        said = chase(Traffic(), 2.6, 0.3)
        self.assertEqual([w for _t, _g, w in said], ["Hypercar, 3 seconds.", "Hypercar, 1 second."])

    def test_two_together(self):
        second = lambda me, hy: car(3, "Hypercar", hy - 0.008, 100.0)      # 0.8 s further back
        said = chase(Traffic(), 6.0, 2.5, others=[second])
        self.assertIn("Two Hypercars, 3 seconds.", [w for _t, _g, w in said])

    def test_not_closing_says_nothing(self):
        tr = Traffic()
        for i in range(100):
            tr.update(snap(100 + i * 0.1, [car(1, "GT3", 0.5 + i * 0.001, 120.0), car(2, "Hypercar", 0.48 + i * 0.001, 100.0)]))
            self.assertEqual(tr.calls, [])
        self.assertEqual(tr.update(snap(111, [car(1, "GT3", 0.6, 120.0), car(2, "Hypercar", 0.58, 100.0)]))["cars"][0]["cls"],
                         "Hypercar")

    def test_slower_class_and_off_and_quiet(self):
        tr = Traffic(calls_on=False)
        self.assertEqual(chase(tr, 7.0, 0.3), [])
        self.assertIsNotNone(tr._last_call)                              # steps go on quietly
        self.assertEqual(chase(Traffic(), 7.0, 0.3, full_course_yellow=True), [])
        self.assertEqual(chase(Traffic(), 7.0, 0.3, no_racing=True), [])

    def test_blue_flag_once(self):
        tr = Traffic()
        cars = [car(1, "GT3", 0.5, 120.0)]
        heard = []
        for i, blue in enumerate([False, True, True, True, False, True]):
            tr.update(snap(100 + i, cars, blue_flag=blue))
            heard += [str(c) for c in tr.calls]
        self.assertEqual(heard, ["Blue flag."])                         # gone for 1 s only: the same one
        for i in range(10):
            tr.update(snap(200 + i, cars, blue_flag=False))
        tr.update(snap(300, cars, blue_flag=True))
        self.assertEqual([str(c) for c in tr.calls], ["Blue flag."])
        st = tr.update(snap(301, cars, blue_flag=True))
        self.assertEqual((st["blue_flag"], st["blue_count"]), (True, 2))

    def test_state(self):
        tr = Traffic()
        chase(tr, 7.0, 3.5)
        st = tr._state(None, set(), None, [], False, None)
        self.assertEqual(st["cars"], [])
        st = tr.update(snap(1000, [car(1, "GT3", 0.5, 120.0), car(2, "Hypercar", 0.47, 100.0, number="7")]))
        self.assertEqual((st["active"], st["faster_classes"], st["cars"][0]["number"]), (True, ["Hypercar"], "7"))
        self.assertIn("Hypercar, 1 second.", tr.phrases())


def catch(tr, slow, until_gap_s=0.5, dt=0.1, t0=100.0, me_laps=5, others=(), free=lambda t: True,
          t_end=None, extra_at=lambda t: {}, spaced=lambda t: False, **extra):
    """A Hypercar player (laps of 100 s) catching GT3s (laps of 120 s): 1/6 s of gap a second.
    `slow`: [(id, gap_s, kwargs for car())] where gap_s is how far ahead each starts at the player's
    pace. Runs until the last of them is `until_gap_s` ahead (or `t_end`); returns
    [(time, gap of the nearest, words, priority), ...] of everything said."""
    said, t = [], t0
    me_frac = 0.2
    fracs = {i: me_frac + g / 100.0 for i, g, _kw in slow}
    while True:
        gaps = {i: (fracs[i] - me_frac) * 100.0 for i in fracs}
        if t_end is None and max(gaps.values()) < until_gap_s:
            break
        if t_end is not None and t >= t_end:
            break
        cars = [car(1, "Hypercar", me_frac, 100.0, laps=me_laps)]
        cars += [car(i, "GT3", fracs[i], 120.0, **kw) for i, _g, kw in slow]
        cars += [c(me_frac) for c in others]
        tr.update(snap(t, cars, **extra, **extra_at(t)), voice_free=free(t), info_spaced=spaced(t))
        ahead = [g for g in gaps.values() if g > 0]
        said += [(round(t, 1), round(min(ahead), 2) if ahead else None, str(c), c.priority) for c in tr.calls]
        me_frac += dt / 100.0
        for i in fracs:
            fracs[i] += dt / 120.0
        t += dt
    return said


FAR_LEADER = (9, -40.0, {"place": 1})      # the GT3s' class leader, far round the lap behind (never in a group)


class SlowerAheadTests(unittest.TestCase):
    def test_words(self):
        self.assertEqual(ahead_words(["GT3"], 3.1), "GT3 ahead, 3 seconds.")
        self.assertEqual(ahead_words(["LMGT3", "LMGT3"], 2.6), "GT3s ahead, two cars, 3 seconds.")
        self.assertEqual(ahead_words(["GT3", "GT3"], 3.0, fighting=True), "GT3s ahead, two cars, 3 seconds, they're fighting.")
        self.assertEqual(ahead_words(["GT3"], 3.0, leader=True), "GT3 ahead, 3 seconds, their class leader.")
        self.assertEqual(ahead_words(["GT3", "GT3", "GT3"], 3.0, leader=True, fighting=True),
                         "GT3s ahead, three cars, 3 seconds, they're fighting, one is their class leader.")
        self.assertEqual(ahead_words(["LMP2", "GT3", "GT3"], 2.0), "LMP2 and GT3 ahead, three cars, 2 seconds.")
        self.assertEqual(ahead_words(["GT3"], 1.2), "GT3 ahead, 1 second.")
        self.assertEqual(ahead_words(["GT3"], 3.0, fighting=True), "GT3 ahead, 3 seconds.")    # one car fights no one

    def test_slower_classes_and_class_places(self):
        cars = [car(1, "Hypercar", 0.5, 100.0), car(2, "GT3", 0.1, 120.0, place=4), car(3, "LMP2", 0.2, 110.0, place=2),
                car(4, "GT3", 0.3, 120.0, place=3), car(5, "GT3", 0.4, 120.0, place=1, out="dnf")]
        self.assertEqual(slower_classes(cars, "Hypercar", {}), {"GT3", "LMP2"})
        self.assertEqual(slower_classes(cars, "LMP2", {}), {"GT3"})
        self.assertEqual(slower_classes(cars, "GT3", {}), set())                   # a GT3 has nothing slower
        self.assertEqual(class_places(cars), {1: 1, 2: 2, 3: 1, 4: 1})             # the retired car counts for nothing

    def test_one_car_once_at_three_seconds_at_the_info_level(self):
        said = catch(Traffic(), [(2, 6.0, {}), FAR_LEADER])
        self.assertEqual([w for _t, _g, w, _p in said], ["GT3 ahead, 3 seconds."])
        _t, gap, _w, priority = said[0]
        self.assertTrue(2.8 < gap <= 3.2, gap)
        self.assertEqual(priority, INFO)

    def test_a_group_once_and_no_repeats(self):
        said = catch(Traffic(), [(2, 6.0, {"place": 10}), (3, 7.5, {"place": 14}), FAR_LEADER])
        self.assertEqual([w for _t, _g, w, _p in said], ["GT3s ahead, two cars, 3 seconds."])

    def test_fighting_and_the_class_leader_in_a_race_only(self):
        fight = [(2, 6.0, {"place": 10}), (3, 6.6, {"place": 11}), FAR_LEADER]
        self.assertEqual([w for _t, _g, w, _p in catch(Traffic(), fight)],
                         ["GT3s ahead, two cars, 3 seconds, they're fighting."])
        apart = [(2, 6.0, {"place": 10}), (3, 7.3, {"place": 11}), FAR_LEADER]           # 1.3 s apart: not fighting
        self.assertEqual([w for _t, _g, w, _p in catch(Traffic(), apart)], ["GT3s ahead, two cars, 3 seconds."])
        lapped = [(2, 6.0, {"place": 10}), (3, 6.6, {"place": 11, "laps": 4}), FAR_LEADER]  # a lap apart
        self.assertEqual([w for _t, _g, w, _p in catch(Traffic(), lapped)], ["GT3s ahead, two cars, 3 seconds."])
        between = [(2, 6.0, {"place": 10}), (3, 6.6, {"place": 14}), FAR_LEADER, (8, -30.0, {"place": 12})]
        self.assertEqual([w for _t, _g, w, _p in catch(Traffic(), between)],      # a GT3 between them in the class
                         ["GT3s ahead, two cars, 3 seconds."])
        self.assertEqual([w for _t, _g, w, _p in catch(Traffic(), [(2, 6.0, {"place": 3})])],
                         ["GT3 ahead, 3 seconds, their class leader."])
        self.assertEqual([w for _t, _g, w, _p in catch(Traffic(), fight, session=2)],      # practice: no context
                         ["GT3s ahead, two cars, 3 seconds."])

    def test_never_stopped_in_the_pits_or_out(self):
        for kw in ({"speed": 10.0}, {"in_pit": True}, {"out": "dnf"}):
            self.assertEqual(catch(Traffic(), [(2, 6.0, kw), FAR_LEADER]), [], kw)
        # A stopped car is left out of the group: the one beyond it is called alone.
        said = catch(Traffic(), [(2, 6.0, {"speed": 0.0}), (3, 6.8, {"place": 14}), FAR_LEADER])
        self.assertEqual([w for _t, _g, w, _p in said], ["GT3 ahead, 3 seconds."])

    def test_not_too_often(self):
        # A second group 20 s after the first: not said; with its class leader in it, said (15 s).
        plain = catch(Traffic(), [(2, 3.5, {"place": 10}), (3, 6.9, {"place": 14}), FAR_LEADER])
        self.assertEqual([w for _t, _g, w, _p in plain], ["GT3 ahead, 3 seconds."])
        news = catch(Traffic(), [(2, 3.5, {"place": 10}), (3, 6.9, {"place": 1})])
        self.assertEqual([w for _t, _g, w, _p in news], ["GT3 ahead, 3 seconds.", "GT3 ahead, 3 seconds, their class leader."])
        self.assertGreater(news[1][0] - news[0][0], 15.0)

    def test_hovering_is_not_a_new_group(self):
        tr, t = Traffic(), 100.0
        me_frac = 0.2
        heard = []
        # Close to 2.5 s, drop back to 5 s, close again (after more than the 15 s a class leader
        # needs between calls): one call.
        for gap in [6.0 - i * 0.1 for i in range(36)] + [2.5 + i * 0.1 for i in range(26)] + [5.0 - i * 0.1 for i in range(30)]:
            cars = [car(1, "Hypercar", me_frac, 100.0), car(2, "GT3", me_frac + gap / 100.0, 120.0, place=5)]
            tr.update(snap(t, cars))
            heard += [str(c) for c in tr.calls]
            t += 0.5
        self.assertEqual(heard, ["GT3 ahead, 3 seconds, their class leader."])

    def test_quiet_rules(self):
        group = [(2, 6.0, {}), FAR_LEADER]
        self.assertEqual(catch(Traffic(calls_on=False), group), [])
        self.assertEqual(catch(Traffic(), group, no_racing=True), [])
        self.assertEqual(catch(Traffic(), group, full_course_yellow=True), [])
        self.assertEqual(catch(Traffic(), group, me_laps=0), [])                    # a race's first lap
        # Seen while quiet counts as said: no call as the quiet lifts with the group still in reach.
        self.assertEqual(catch(Traffic(), group, extra_at=lambda t: {"no_racing": t < 119.0}), [])
        self.assertEqual(len(catch(Traffic(), group, me_laps=0, session=2)), 1)     # practice: from the start
        # The voice busy: it waits, worded with the gap of the moment it goes.
        said = catch(Traffic(), group, free=lambda t: t > 120.0)
        self.assertEqual(len(said), 1)
        self.assertTrue(said[0][0] > 120.0 and said[0][1] < 2.8, said)
        self.assertTrue(said[0][2].startswith("GT3 ahead, "))
        # Busy until the nearest car is within 1.5 s: dropped, never said late.
        self.assertEqual(catch(Traffic(), group, free=lambda t: t > 128.0), [])
        # A car alongside (here a Hypercar 0.3 s behind): the radio's close quarters, it waits.
        mate = lambda me: car(4, "Hypercar", me - 0.003, 100.0)
        self.assertEqual(catch(Traffic(), group, others=[mate]), [])

    def test_the_radio_pause_after_its_last_call(self):
        # The radio's pause after an info call (Radio.spacing, handed over as info_spaced): it waits,
        # and goes once the pause is over, worded with the gap of then.
        group = [(2, 6.0, {}), FAR_LEADER]
        tr = Traffic()
        said, t, me_frac, gap = [], 100.0, 0.2, 6.0
        while gap > 0.5:
            cars = [car(1, "Hypercar", me_frac, 100.0), car(2, "GT3", me_frac + gap / 100.0, 120.0),
                    car(9, "GT3", me_frac - 0.4, 120.0, place=1)]
            st = tr.update(snap(t, cars), info_spaced=t < 122.0)
            if 119.0 < t < 122.0 and gap > 1.6:
                self.assertEqual(st["ahead_wait"], "radio")
            said += [(t, gap, str(c)) for c in tr.calls]
            t, me_frac, gap = t + 0.1, me_frac + 0.001, gap - 0.1 / 6.0
        self.assertEqual(len(said), 1, said)
        self.assertTrue(said[0][0] >= 122.0 and said[0][2] == "GT3 ahead, 2 seconds.", said)
        # Under the pause until the nearest car is within 1.5 s: dropped, never said late.
        self.assertEqual(catch(Traffic(), group, spaced=lambda t: t <= 128.0), [])
        self.assertEqual(len(catch(Traffic(), group, spaced=lambda t: t <= 118.0)), 1)

    def test_hold_back_takes_the_call_back_and_makes_it_again(self):
        # An urgent pit call in the same update: the call is taken back with what making it changed
        # undone, and made again at the next update with the gap of then.
        tr, t, me_frac, gap, said = Traffic(), 100.0, 0.2, 6.0, []
        held = False
        while gap > 0.5:
            cars = [car(1, "Hypercar", me_frac, 100.0), car(2, "GT3", me_frac + gap / 100.0, 120.0),
                    car(9, "GT3", me_frac - 0.4, 120.0, place=1)]
            tr.update(snap(t, cars))
            if tr.calls and not held:
                held = True
                self.assertTrue(tr.hold_back("pit"))
                self.assertEqual((tr.calls, tr._ahead_said, tr._ahead_last), ([], set(), None))
                self.assertFalse(tr.hold_back("pit"))                    # nothing to take back now
                t0 = t
            said += [(t, str(c)) for c in tr.calls]
            t, me_frac, gap = t + 0.1, me_frac + 0.001, gap - 0.1 / 6.0
        self.assertTrue(held)
        self.assertEqual([w for _t, w in said], ["GT3 ahead, 3 seconds."])
        self.assertAlmostEqual(said[0][0] - t0, 0.1, places=5)
        # A faster car's call is never taken back.
        self.assertFalse(Traffic().hold_back("pit"))

    def test_a_car_out_of_the_race_does_not_crowd_the_call(self):
        # A retired car sitting where the player is (here 0.3 s behind) is no car alongside.
        group = [(2, 6.0, {}), FAR_LEADER]
        wreck = lambda me: car(4, "Hypercar", me - 0.003, 100.0, out="dnf")
        self.assertEqual([w for _t, _g, w, _p in catch(Traffic(), group, others=[wreck])], ["GT3 ahead, 3 seconds."])

    def test_the_blue_flag_goes_first(self):
        # Both due in the same update: the blue flag now, the slower cars at the next one.
        said = catch(Traffic(), [(2, 6.0, {}), FAR_LEADER], free=lambda t: t >= 119.0,
                     extra_at=lambda t: {"blue_flag": t >= 119.0})
        self.assertEqual([w for _t, _g, w, _p in said], ["Blue flag.", "GT3 ahead, 3 seconds."])
        self.assertAlmostEqual(said[1][0] - said[0][0], 0.1, places=5)

    def test_a_gt3_hears_nothing_of_hypercars_ahead(self):
        tr, t, heard = Traffic(), 100.0, []
        for i in range(100):
            cars = [car(1, "GT3", 0.2 + i * 0.001, 120.0), car(2, "Hypercar", 0.25 + i * 0.0005, 100.0)]
            tr.update(snap(t + i * 0.1, cars))
            heard += [str(c) for c in tr.calls]
        self.assertEqual(heard, [])

    def test_state_and_phrases(self):
        tr = Traffic()
        catch(tr, [(2, 6.0, {"number": "91"}), FAR_LEADER], until_gap_s=2.5)
        st = tr.update(snap(200.0, [car(1, "Hypercar", 0.2, 100.0), car(2, "GT3", 0.225, 120.0, number="91")]))
        self.assertEqual(st["slower_classes"], ["GT3"])
        self.assertEqual((st["ahead"][0]["number"], st["ahead"][0]["gap_s"]), ("91", 2.5))
        self.assertIn("GT3 ahead, 3 seconds.", tr.phrases())
        self.assertIn("GT3s ahead, two cars, 3 seconds.", tr.phrases())
        self.assertIsNone(tr._state(None, set(), None, [], False, None)["ahead_wait"])


def lap_up(tr, gaps, t0=100.0, dt=0.5, up=1, place=1, me_place=3, lap_in_pit=lambda t: False,
           me_in_pit=lambda t: False, others=(), urgent=lambda t: False, **extra):
    """A car of the GT3 player's own class (#7, laps of 118 s), `up` laps up on it, at each of `gaps`
    seconds behind on the road in turn, one update every `dt`; returns [(time, gap, call), ...] of
    everything said (the calls themselves, so their figures can be looked at)."""
    said, t = [], t0
    for gap in gaps:
        me_frac = 0.5
        cars = [car(1, "GT3", me_frac, 120.0, place=me_place, in_pit=me_in_pit(t)),
                car(2, "GT3", me_frac - gap / 118.0, 118.0, number="7", place=place, laps=5 + up,
                    in_pit=lap_in_pit(t))]
        cars += [c(t) for c in others]
        tr.update(snap(t, cars, **extra), urgent_busy=urgent(t))
        said += [(round(t, 1), gap, c) for c in tr.calls]
        t += dt
    return said


def closing(start_s, end_s, step=0.1):
    """Gaps from `start_s` down to `end_s`, `step` apart."""
    out, g = [], start_s
    while g >= end_s - 1e-9:
        out.append(round(g, 3))
        g -= step
    return out


class LappingTests(unittest.TestCase):
    """A car of the player's own class at least a lap up, 0.6 to 4 s behind: "He's lapping you."."""

    def test_words(self):
        self.assertEqual(lapping_words("7", 2.0, leader=True), "Class leader behind, car #7, 2 seconds. He's lapping you.")
        self.assertEqual(lapping_words("7", 2.2), "Car #7 behind, a lap up, 2 seconds. He's lapping you.")
        self.assertEqual(lapping_words("#23", 0.6), "Car #23 behind, a lap up, 1 second. He's lapping you.")
        self.assertEqual(lapping_words("", 3.6, leader=True), "Class leader behind, 4 seconds. He's lapping you.")
        me = car(1, "GT3", 0.5, 120.0, laps=5)
        self.assertEqual(laps_up(car(2, "GT3", 0.48, 118.0, laps=6), me, 0.02), 1)
        self.assertEqual(laps_up(car(2, "GT3", 0.48, 118.0, laps=5), me, 0.02), 0)
        self.assertEqual(laps_up(car(2, "GT3", 0.48, 118.0, laps=7), me, 0.02), 2)
        self.assertEqual(laps_up(car(2, "GT3", 0.98, 118.0, laps=5), car(1, "GT3", 0.01, 120.0, laps=6), 0.03), 0)
        self.assertEqual(laps_up(car(2, "GT3", 0.98, 118.0, laps=6), car(1, "GT3", 0.01, 120.0, laps=6), 0.03), 1)

    def test_class_leader_a_lap_up_two_seconds_behind_is_called_once(self):
        tr = Traffic()
        said = lap_up(tr, [2.0] * 30)
        self.assertEqual([str(c) for _t, _g, c in said], ["Class leader behind, car #7, 2 seconds. He's lapping you."])
        call = said[0][2]
        self.assertEqual((call.priority, call.tag, call.stale_s), (TRAFFIC, "lapping", 2.0))
        self.assertEqual(call.figures, {"gap_s": 2.0, "car": "7", "laps_up": 1, "leader": True})
        self.assertGreaterEqual(said[0][0], 100.5)                  # seen half a second first
        st = tr.update(snap(200.0, [car(1, "GT3", 0.5, 120.0, place=3),
                                    car(2, "GT3", 0.5 - 2.0 / 118.0, 118.0, number="7", place=1, laps=6)]))
        self.assertEqual([(d["number"], d["gap_s"], d["laps_up"], d["leader"], d["called"]) for d in st["lapping"]],
                         [("7", 2.0, 1, True, True)])

    def test_any_other_car_of_the_class_and_the_window(self):
        leader_far = lambda t: car(3, "GT3", 0.8, 118.0, place=1, laps=6)     # ahead on the road
        said = lap_up(Traffic(), closing(6.0, 0.3), place=2, me_place=5, others=[leader_far])
        self.assertEqual([str(c) for _t, _g, c in said], ["Car #7 behind, a lap up, 4 seconds. He's lapping you."])
        self.assertTrue(3.9 <= said[0][1] <= 4.0, said[0][1])
        # First seen under 0.6 s: too late, nothing.
        self.assertEqual(lap_up(Traffic(), [0.5] * 10), [])
        # Two laps up: still a lap up (and more).
        self.assertEqual(len(lap_up(Traffic(), [2.0] * 5, up=2, place=2, me_place=5)), 1)

    def test_again_within_four_minutes_none_after_it_yes(self):
        tr = Traffic()
        first = lap_up(tr, [2.0] * 4, t0=100.0)
        self.assertEqual(len(first), 1)
        # It drops back beyond 6.5 s (a new approach), then comes again 100 s later: not said.
        self.assertEqual(lap_up(tr, [7.0] * 4, t0=150.0), [])
        self.assertEqual(lap_up(tr, [2.0] * 4, t0=200.0), [])
        # Hovering round the window on the same approach: nothing more either.
        self.assertEqual(lap_up(tr, [3.9, 4.4, 3.8, 4.5, 3.0] * 4, t0=230.0), [])
        # Gone into the pit lane and out again, more than 4 minutes after the call: said again.
        self.assertEqual(lap_up(tr, [2.0] * 2, t0=345.0, lap_in_pit=lambda t: True), [])
        again = lap_up(tr, [2.0] * 4, t0=350.0)
        self.assertEqual([str(c) for _t, _g, c in again], ["Class leader behind, car #7, 2 seconds. He's lapping you."])

    def test_same_lap_none(self):
        self.assertEqual(lap_up(Traffic(), closing(6.0, 0.3), up=0, place=2), [])
        self.assertEqual(lap_up(Traffic(), [2.0] * 10, up=0), [])

    def test_in_the_pit_lane_none(self):
        self.assertEqual(lap_up(Traffic(), [2.0] * 10, lap_in_pit=lambda t: True), [])
        self.assertEqual(lap_up(Traffic(), [2.0] * 10, me_in_pit=lambda t: True), [])
        # The player's out of the pit lane with it still 2 s behind: said then.
        tr = Traffic()
        said = lap_up(tr, [2.0] * 10, me_in_pit=lambda t: t < 102.0)
        self.assertEqual(len(said), 1)
        self.assertGreaterEqual(said[0][0], 102.5)                  # seen half a second after the pit exit
        # Nothing followed or shown while the player is in the pit lane.
        tr = Traffic()
        lap_up(tr, [2.0] * 4, me_in_pit=lambda t: True)
        st = tr.update(snap(102.0, [car(1, "GT3", 0.5, 120.0, place=3, in_pit=True),
                                    car(2, "GT3", 0.5 - 2.0 / 118.0, 118.0, number="7", place=1, laps=6)]))
        self.assertEqual(st["lapping"], [])
        self.assertEqual(tr._lap_cars, {})

    def test_once_per_approach_even_when_it_stays_behind_past_four_minutes(self):
        # It sits 3 s behind for 5 minutes without getting by: said once, not again at 4 minutes.
        said = lap_up(Traffic(), [3.0] * 600, dt=0.5)
        self.assertEqual(len(said), 1)

    def test_still_there_when_the_quiet_ends_is_called_then(self):
        # An iRacing full-course yellow: nothing then, nothing counted; called once it ends, if still true.
        tr, said = Traffic(), []
        for i in range(20):
            t = 100.0 + i * 0.5
            cars = [car(1, "GT3", 0.5, 120.0, place=3),
                    car(2, "GT3", 0.5 - 2.0 / 118.0, 118.0, number="7", place=1, laps=6)]
            tr.update(snap(t, cars, full_course_yellow=t < 104.0))
            said += [(t, str(c)) for c in tr.calls]
        self.assertEqual(said, [(104.0, "Class leader behind, car #7, 2 seconds. He's lapping you.")])

    def test_never_outside_a_race_off_or_quiet(self):
        for kind in (1, 3, 6, 9, 0):                                  # practice, qualifying, warm-up, test day
            self.assertEqual(lap_up(Traffic(), [2.0] * 10, session=kind), [], kind)
        self.assertEqual(lap_up(Traffic(), [2.0] * 10, lone_qualify=True), [])
        self.assertEqual(lap_up(Traffic(calls_on=False), [2.0] * 10), [])
        self.assertEqual(lap_up(Traffic(), [2.0] * 10, full_course_yellow=True), [])
        self.assertEqual(lap_up(Traffic(), [2.0] * 10, no_racing=True), [])
        self.assertEqual(lap_up(Traffic(), [2.0] * 10, player_finished=True), [])
        stopped = Traffic()
        for i in range(10):
            stopped.update(snap(100 + i * 0.5, [car(1, "GT3", 0.5, 120.0, place=3),
                                                car(2, "GT3", 0.5 - 2.0 / 118.0, 118.0, number="7", place=1,
                                                    laps=6, speed=5.0)]))
            self.assertEqual(stopped.calls, [])

    def test_the_faster_classes_first(self):
        # A Hypercar closing from behind is called as before; the lapping call is never in the same update.
        tr = Traffic()
        heard, t = [], 100.0
        hy_gap = 7.0
        for _i in range(80):
            cars = [car(1, "GT3", 0.5, 120.0, place=3),
                    car(2, "GT3", 0.5 - 2.0 / 118.0, 118.0, number="7", place=1, laps=6),
                    car(5, "Hypercar", 0.5 - hy_gap / 100.0, 100.0, number="50", place=4)]
            tr.update(snap(t, cars))
            heard.append([str(c) for c in tr.calls])
            hy_gap -= 0.2 * 0.1 * 5
            t += 0.5
        flat = [w for ws in heard for w in ws]
        self.assertIn("Hypercar behind, 5 seconds.", flat)
        self.assertIn("Hypercar, 3 seconds.", flat)
        self.assertEqual(flat.count("Class leader behind, car #7, 2 seconds. He's lapping you."), 1)
        self.assertTrue(all(len(ws) <= 1 for ws in heard), heard)
        # Both due in the same update: the Hypercar's step goes, the lapping call waits for the next.
        tr, heard, waits, t, hy_gap = Traffic(), [], [], 100.0, 2.8
        for _i in range(6):
            cars = [car(1, "GT3", 0.5, 120.0, place=3),
                    car(2, "GT3", 0.5 - 2.0 / 118.0, 118.0, number="7", place=1, laps=6),
                    car(5, "Hypercar", 0.5 - hy_gap / 100.0, 100.0, number="50", place=4)]
            waits.append(tr.update(snap(t, cars))["lapping_wait"])
            heard.append([str(c) for c in tr.calls])
            hy_gap -= 0.1
            t += 0.5
        self.assertEqual(heard[:3], [[], ["Hypercar, 3 seconds."],
                                     ["Class leader behind, car #7, 2 seconds. He's lapping you."]])
        self.assertEqual(waits[1], "traffic")

    def test_waits_for_an_urgent_line_and_for_a_faster_car_call(self):
        tr = Traffic()
        said = lap_up(tr, [2.0] * 10, urgent=lambda t: t < 102.0)
        self.assertEqual(len(said), 1)
        self.assertGreaterEqual(said[0][0], 102.0)
        tr = Traffic()
        lap_up(tr, [2.0] * 2, urgent=lambda t: True)
        self.assertEqual(tr.update(snap(101.0, [car(1, "GT3", 0.5, 120.0, place=3),
                                                car(2, "GT3", 0.5 - 2.0 / 118.0, 118.0, number="7", place=1,
                                                    laps=6)]), urgent_busy=True)["lapping_wait"], "urgent")

    def test_dropped_unsaid_said_again_once(self):
        tr = Traffic()
        said = lap_up(tr, [2.0] * 2)
        call = said[0][2]
        self.assertFalse(call.retry)
        call.cid = 41
        tr.voice_event(41, "dropped", "stale")
        again = lap_up(tr, [2.0], t0=110.0)
        self.assertEqual(len(again), 1)
        self.assertTrue(again[0][2].retry)
        again[0][2].cid = 42
        tr.voice_event(42, "dropped", "stale")
        self.assertEqual(lap_up(tr, [2.0] * 4, t0=111.0), [])         # one retry, never a loop
        # Replaced by a newer call: not due again.
        tr = Traffic()
        call = lap_up(tr, [2.0] * 2)[0][2]
        call.cid = 43
        tr.voice_event(43, "dropped", "a newer call came")
        self.assertEqual(lap_up(tr, [2.0] * 4, t0=110.0), [])


class VoiceOrderTests(unittest.TestCase):
    def test_traffic_goes_ahead_of_info_behind_urgent_and_a_newer_one_replaces_it(self):
        clock = [0.0]

        class P:
            def start(self, h): pass
            def stop(self): pass
            def busy(self): return True
            def prepare(self, line): return line

        a = Announcer(P(), clock=lambda: clock[0])
        a.current = Line("a gap line", False, 0.0, 1)
        a.add(Line("info 2", False, 0.0, 2))
        a.add(Line("box", True, 0.0, 3))
        a.add(Line("Hypercar, 3 seconds.", False, 0.0, 4, priority=TRAFFIC, stale_s=1.5, tag="traffic"))
        a.add(Line("Hypercar, 1 second.", False, 0.0, 5, priority=TRAFFIC, stale_s=0.8, tag="traffic"))
        self.assertEqual([(l.text, l.rank) for l in a.queue], [("box", URGENT), ("Hypercar, 1 second.", TRAFFIC)])


class SettingsAndGameTests(unittest.TestCase):
    def test_saved_choice(self):
        d = Path(tempfile.mkdtemp())
        p = d / "settings.json"
        self.assertIsNone(saved_traffic(p))
        p.write_text(json.dumps({"launcher": {"speak": True}}), encoding="utf-8")
        save_traffic(p, False)
        data = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual((data["traffic_calls"], data["launcher"]["traffic_calls"]), (False, False))
        self.assertIs(saved_traffic(p), False)

    def test_iracing_class_speeds(self):
        drivers = [{"CarClassShortName": "GTP", "CarClassRelSpeed": 100, "CarClassEstLapTime": 95.0},
                   {"CarClassShortName": "GT3", "CarClassRelSpeed": 80, "CarClassEstLapTime": 110.0},
                   {"CarClassShortName": "", "CarIsPaceCar": 1, "CarClassRelSpeed": 1}]
        got = iracing_source.class_speeds(drivers)
        self.assertEqual(len(got["class_rel_speed"]), 2)
        self.assertEqual(sorted(got["class_est_lap_s"].values()), [95.0, 110.0])


class ServerTests(unittest.TestCase):
    def test_switch_through_the_voice_api(self):
        from race_engineer.server import App
        from race_engineer.simulator import Simulator
        from race_engineer.strategist import Strategist
        d = Path(tempfile.mkdtemp())
        app = App(lambda: Simulator(race_minutes=20, speed=1000), log_dir=str(d), use_claude=False,
                  strategist=Strategist(enabled=False), settings_path=d / "settings.json")
        self.addCleanup(app.close)
        self.assertEqual(app.set_voice({"traffic": "yes"})[0], 400)
        status, reply = app.set_voice({"traffic": False})
        self.assertEqual((status, reply["traffic"], app.traffic.calls_on), (200, False, False))
        self.assertIs(saved_traffic(d / "settings.json"), False)


class CreditTests(unittest.TestCase):
    def test_crewchief_is_credited_for_the_slower_cars_call(self):
        text = (ROOT / "docs" / "LE-MANS-ULTIMATE.md").read_text(encoding="utf-8")
        self.assertIn("slower classes ahead", text.lower())
        self.assertIn("CrewChief", text)


if __name__ == "__main__":
    unittest.main()
