"""Rival pit stops and rival laps (rivallaps.py, engineer._update_rivals, radio.gap_part): a stop is
never said or shown as pace gained or lost, one rule for which of another car's laps count, and a
driver change starts a car's laps again. Le Mans Ultimate (the game's own gaps) and iRacing (the
app's estimate, the caution). Nothing here makes a sound or opens a port."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from race_engineer.engineer import Engineer
from race_engineer.model import CarSnap, Snapshot
from race_engineer.radio import Radio, gap_part, lap_detail
from race_engineer.rivallaps import MARGIN, RivalLaps

ROOT = Path(__file__).resolve().parent.parent


def car(car_id, place, laps, frac=0.5, *, last=None, best=None, cls="LMGT3", in_pit=False, speed=200.0,
        driver=None, stops=0, **kw):
    return CarSnap(id=car_id, number=str(car_id), driver=driver if driver is not None else f"Driver {car_id}",
                   cls=cls, place=place, laps=laps, lap_frac=frac, x=0.0, y=0.0, speed_kph=speed, in_pit=in_pit,
                   last_lap_s=last, best_lap_s=best if best is not None else last, pit_stops=stops, **kw)


def snap(et, cars, **extra):
    return Snapshot(elapsed_s=et, time_left_s=3600.0 - et, flag="green", yellow_sectors=[False] * 3, cars=cars,
                    player_id=1, fuel_l=60.0, fuel_capacity_l=100.0, energy_pct=None, track_name="Test Ring",
                    track_length_m=5000.0, extra=extra)


def laps_of(store, car_id):
    return [(x["lap"], x["lap_time_s"]) for x in store.laps(car_id)]


class RuleTests(unittest.TestCase):
    """The one rule, on its own."""

    @staticmethod
    def drive(rows):
        """`rows`: (laps, last lap, CarSnap keywords) for car 2, one update each (its best 100 s)."""
        store = RivalLaps()
        for laps, last, extra in rows:
            store.update([car(2, 2, laps, last=last, **dict({"best": 100.0}, **extra))])
        return store

    def test_ordinary_laps_count(self):
        store = self.drive([(3, 100.0, {}), (4, 100.4, {}), (5, 100.2, {})])
        self.assertEqual(laps_of(store, 2), [(4, 100.4), (5, 100.2)])
        self.assertEqual(store.times(2), [100.4, 100.2])
        self.assertAlmostEqual(store.pace(2), 100.3)

    def test_no_opening_lap(self):
        store = self.drive([(0, None, {}), (1, 130.0, {"best": 130.0}), (2, 100.0, {})])
        self.assertEqual(laps_of(store, 2), [(2, 100.0)])

    def test_no_lap_through_the_pits(self):
        store = RivalLaps()
        for laps, last, pit in ((3, 100.0, False), (4, 100.0, False), (4, 100.0, True),   # in on lap 5
                                (5, 130.0, True), (5, 130.0, False),                        # ... out on lap 6
                                (6, 125.0, False), (7, 100.3, False)):
            store.update([car(2, 2, laps, last=last, best=100.0, in_pit=pit)])
        self.assertEqual(laps_of(store, 2), [(4, 100.0), (7, 100.3)])

    def test_no_lap_under_a_full_course_yellow(self):
        store = RivalLaps()
        store.update([car(2, 2, 3, last=100.0)])
        store.update([car(2, 2, 4, last=100.0)])
        store.update([car(2, 2, 4, last=100.0)], fcy=True)        # iRacing's caution
        store.update([car(2, 2, 5, last=104.0)])
        store.update([car(2, 2, 6, last=100.1)])
        self.assertEqual(laps_of(store, 2), [(4, 100.0), (6, 100.1)])

    def test_no_lap_the_car_nearly_stopped_on(self):
        store = RivalLaps()
        for laps, last, speed in ((3, 100.0, 200.0), (4, 100.0, 200.0), (4, 100.0, 5.0), (5, 106.0, 200.0),
                                  (6, 100.2, 200.0)):
            store.update([car(2, 2, laps, last=last, best=100.0, speed=speed)])
        self.assertEqual(laps_of(store, 2), [(4, 100.0), (6, 100.2)])

    def test_no_lap_the_game_did_not_count_even_said_after_the_line(self):
        store = RivalLaps()
        store.update([car(2, 2, 3, last=100.0)])
        store.update([car(2, 2, 4, last=100.0)])
        store.update([car(2, 2, 5, last=99.0, best=99.0)])                       # counted at first ...
        store.update([car(2, 2, 5, last=99.0, best=99.0, last_lap_counts=False)])  # ... then not
        store.update([car(2, 2, 6, last=100.5, best=99.0, last_lap_counts=True)])
        self.assertEqual(laps_of(store, 2), [(4, 100.0), (6, 100.5)])

    def test_laps_missed_between_two_updates_count_for_nothing(self):
        store = RivalLaps()
        store.update([car(2, 2, 3, last=100.0)])
        store.update([car(2, 2, 4, last=100.0)])
        store.update([car(2, 2, 6, last=100.0)])         # lap 5 not seen at all, lap 6 not from its start
        store.update([car(2, 2, 3, last=100.0)])         # a count that goes back: nothing either
        self.assertEqual(laps_of(store, 2), [(4, 100.0)])

    def test_a_lap_far_off_the_cars_pace_is_not_its_pace(self):
        store = RivalLaps()
        times = [100.0, 100.2, 99.9, 108.0, 100.1, 93.0, 100.0]     # a lift for a yellow, a timing slip
        store.update([car(2, 2, 2, last=100.0)])
        for n, t in enumerate(times, start=3):
            store.update([car(2, 2, n, last=t, best=99.9)])
        self.assertEqual([t for _, t in laps_of(store, 2)], [100.0, 100.2, 99.9, 100.1, 100.0])
        # Before three laps: no more than the margin over its best.
        early = RivalLaps()
        early.update([car(3, 3, 2, last=100.0)])
        early.update([car(3, 3, 3, last=100.0 * (1 + MARGIN) + 0.5, best=100.0)])
        early.update([car(3, 3, 4, last=101.0, best=100.0)])
        self.assertEqual(laps_of(early, 3), [(4, 101.0)])

    def test_laps_that_really_are_slower_soon_count_again(self):
        # Rain: 100 s laps, then 110 s ones. The first two wet laps are off the pace, the third makes it.
        store = RivalLaps()
        store.update([car(2, 2, 2, last=100.0)])
        for n, t in enumerate([100.0, 100.0, 100.0, 110.0, 110.0, 110.0, 110.5], start=3):
            store.update([car(2, 2, n, last=t, best=100.0)])
        self.assertEqual([t for _, t in laps_of(store, 2)], [100.0, 100.0, 100.0, 110.0, 110.5])

    def test_the_lap_time_changing_after_the_line_replaces_it(self):
        store = RivalLaps()
        store.update([car(2, 2, 19, last=109.0, best=108.9)])
        store.update([car(2, 2, 20, last=109.31, best=108.9)])
        store.update([car(2, 2, 20, last=109.3127, best=108.9)])
        self.assertEqual(laps_of(store, 2), [(20, 109.3127)])

    def test_a_lap_time_that_comes_only_after_the_line_still_counts(self):
        # iRacing's reader with no crossing of its own to time from, or the game a moment late: no time
        # at the line, the figure an update later. The lap was a clean one: it counts when it comes.
        store = RivalLaps()
        store.update([car(2, 2, 19, last=109.0, best=108.9)])
        store.update([car(2, 2, 20, last=None, best=108.9)])
        store.update([car(2, 2, 20, last=109.2, best=108.9)])
        self.assertEqual(laps_of(store, 2), [(20, 109.2)])
        # Not so a lap through the pits whose time comes late.
        store.update([car(2, 2, 20, last=109.2, best=108.9, in_pit=True)])
        store.update([car(2, 2, 21, last=None, best=108.9)])
        store.update([car(2, 2, 21, last=130.0, best=108.9)])
        self.assertEqual(laps_of(store, 2), [(20, 109.2)])

    def test_a_driver_change_starts_the_cars_laps_again(self):
        store = RivalLaps()
        for laps, who, pit in ((3, "A", False), (4, "A", False), (5, "A", False), (5, "A", True),
                               (5, "B", True), (6, "B", False), (7, "B", False), (8, "B", False)):
            store.update([car(2, 2, laps, last=100.0 + laps / 10, best=100.0, driver=who, in_pit=pit)])
        self.assertEqual(laps_of(store, 2), [(7, 100.7), (8, 100.8)])
        self.assertEqual(store.restarts(2), 1)

    def test_the_sources_driver_key_wins_and_a_name_gone_for_a_moment_is_no_change(self):
        store = RivalLaps()
        rows = ((3, "k1", "A"), (4, "k1", "A"), (5, "k1", ""), (6, "k1", "B"), (7, "k2", "B"), (8, "k2", "B"))
        for laps, key, name in rows:
            store.update([car(2, 2, laps, last=100.0, best=100.0, driver=name, pit_detail={"driver_key": key})])
        self.assertEqual(store.restarts(2), 1)               # only the key's change, at lap 7
        self.assertEqual(laps_of(store, 2), [(8, 100.0)])
        # With no key from the source, the name (hashed: never kept).
        named = RivalLaps()
        for laps, name in ((3, "A"), (4, "A"), (5, None), (6, "A"), (7, "B"), (8, "B")):
            named.update([car(2, 2, laps, last=100.0, best=100.0, driver=name or "")])
        self.assertEqual(named.restarts(2), 1)
        self.assertEqual(laps_of(named, 2), [(8, 100.0)])
        self.assertNotEqual(named._cars[2].driver, "B")      # a salted hash, never the name


class OneRuleTests(unittest.TestCase):
    """The engineer, the radio's stint pace and the store keep the same laps."""

    def test_engineer_and_radio_keep_the_same_laps(self):
        eng, radio = Engineer(log_dir=None), Radio()
        rows = [  # (et, car 2's laps, last, keywords, extra)
            (0.0, 0, None, {}, {}), (110.0, 1, 125.0, {}, {}),            # the opening lap
            (210.0, 2, 104.0, {}, {}), (310.0, 3, 104.2, {}, {}),
            # The caution lap and the lap the car nearly stopped on are both within the margin of its
            # pace: only their own rules leave them out.
            (360.0, 3, 104.2, {}, {"game": "iracing", "full_course_yellow": True}),
            (420.0, 4, 105.0, {}, {"game": "iracing"}),                  # the caution lap
            (470.0, 4, 105.0, {"speed": 4.0}, {}), (560.0, 5, 106.0, {}, {}),   # nearly stopped
            (660.0, 6, 104.1, {}, {}), (760.0, 7, 112.5, {}, {}),         # far off its pace
            (860.0, 8, 104.3, {}, {}),
        ]
        for et, laps, last, kw, extra in rows:
            s = snap(et, [car(1, 2, laps, 0.0, last=100.0), car(2, 1, laps, 0.3, last=last, best=104.0, **kw)],
                     **extra)
            eng.update(s)
            radio.note_laps(s)
        want = [104.0, 104.2, 104.1, 104.3]
        self.assertEqual(eng.rival_laps.times(2), want)
        self.assertEqual([x["lap_time_s"] for x in radio.rival_laps.laps(2)], want)

    def test_the_radio_leaves_out_the_players_laps_not_driven_live(self):
        radio = Radio()
        for et, laps, last, extra in ((0.0, 2, 100.0, {}), (100.0, 3, 100.1, {}), (150.0, 3, 100.1, {"in_realtime": False}),
                                      (200.0, 4, 100.3, {}), (300.0, 5, 100.2, {})):
            radio.note_laps(snap(et, [car(1, 1, laps, 0.0, last=last, best=100.0)], **extra))
        self.assertEqual(laps_of(radio.rival_laps, 1), [(3, 100.1), (5, 100.2)])

    def test_a_driver_change_restarts_the_engineers_pace_for_the_car(self):
        eng = Engineer(log_dir=None)
        et = 0.0
        for laps, who, last, pit in ((3, "A", 104.0, False), (4, "A", 104.0, False), (5, "A", 104.0, False),
                                     (5, "A", 104.0, True), (5, "B", 104.0, True), (6, "B", 130.0, False),
                                     (7, "B", 101.0, False)):
            et += 50.0
            eng.update(snap(et, [car(1, 2, laps, 0.0, last=100.0),
                                 car(2, 1, laps, 0.3, last=last, best=100.0, driver=who, in_pit=pit)]))
        self.assertEqual(eng.rival_laps.times(2), [101.0])
        self.assertEqual(eng._car_lap(car(2, 1, 7, last=101.0), 99.0), 101.0)


def race(eng, rows, game="lmu"):
    """Drive a race: rows of (et, player laps, rival laps, rival frac, keywords for the rival, game gap,
    player keywords). The rival is car 2, `side` "ahead" (place 1) or "behind" (place 3) by its place."""
    states = []
    for et, mine, theirs, frac, kw, gap, me_kw in rows:
        place = kw.pop("place", 1)
        game_kw = {}
        if game == "lmu" and gap is not None:
            if place == 1:
                me_kw = dict(me_kw, behind_next=(0, gap))
            else:
                game_kw = {"behind_next": (0, gap)}
        me = car(1, 2, mine, round((et % 100.0) / 100.0, 3), last=100.0, **me_kw)     # 100 s laps
        rival = car(2, place, theirs, frac, last=100.0, best=100.0, **dict(kw, **game_kw))
        states.append(eng.update(snap(et, [me, rival], game="lemansultimate" if game == "lmu" else "iracing")))
    return states


class StopIsNoPaceTests(unittest.TestCase):
    """A stop in the lap: no "gained" or "lost", not on the radio, on Main or to Claude."""

    def ahead_stops(self, game, rows=8):
        eng = Engineer(log_dir=None)
        s = race(eng, ([
            (0.0, 5, 5, 0.40, {}, 40.0, {}),
            (100.0, 6, 6, 0.40, {}, 40.0, {}),
            (200.0, 7, 7, 0.395, {}, 39.5, {}),                           # the player gains 0.5
            (250.0, 7, 7, 0.90, {"in_pit": True, "stops": 0}, None, {}),  # in the pit lane
            (280.0, 7, 7, 0.95, {"in_pit": True, "stops": 1}, None, {}),
            (290.0, 7, 7, 0.99, {"stops": 1}, None, {}),                   # out, still ahead
            (300.0, 8, 8, 0.10, {"stops": 1}, 10.0, {}),
            (400.0, 9, 9, 0.098, {"stops": 1}, 9.8, {}),
        ])[:rows], game)
        return eng, s

    def test_the_car_ahead_stopping_is_no_gain_le_mans_ultimate(self):
        eng, s = self.ahead_stops("lmu")
        self.assertEqual(s[2]["rivals"]["ahead"]["closing_s_per_lap"], 0.5)
        after = s[6]["rivals"]["ahead"]
        self.assertEqual((after["gap_from"], after["gap_s"]), ("game", 10.0))
        self.assertEqual((after["closing_s_per_lap"], after["stop_in_lap"]), (None, "rival"))
        self.assertEqual(gap_part(after, "ahead"), "Gap ahead 10.0 seconds, they boxed.")
        # The next clean lap: back to the change over it.
        nxt = s[7]["rivals"]["ahead"]
        self.assertEqual((nxt["closing_s_per_lap"], nxt["stop_in_lap"]), (0.2, None))
        self.assertEqual(gap_part(nxt, "ahead"), "Gap ahead 9.8 seconds, gained 2 tenths.")

    def test_the_car_ahead_stopping_is_no_gain_iracing(self):
        eng, s = self.ahead_stops("iracing")
        self.assertEqual(s[6]["rivals"]["ahead"]["gap_from"], "estimate")
        self.assertIsNotNone(s[2]["rivals"]["ahead"]["closing_s_per_lap"])
        after = s[6]["rivals"]["ahead"]
        self.assertEqual((after["closing_s_per_lap"], after["stop_in_lap"]), (None, "rival"))
        self.assertNotIn("gained", gap_part(after, "ahead"))
        self.assertNotIn("lost", gap_part(after, "ahead"))
        self.assertIsNotNone(s[7]["rivals"]["ahead"]["closing_s_per_lap"])

    def test_claude_and_ask_bernie_see_no_closing_rate_over_the_stop(self):
        eng, s = self.ahead_stops("lmu", rows=7)            # the update after the line past the stop
        summary = eng.summary(s[-1])
        self.assertEqual(summary["class_rivals"]["ahead"]["closing_s_per_lap"], None)
        self.assertEqual(summary["class_rivals"]["ahead"]["stop_in_lap"], "rival")
        payload = eng.ask_payload({"ask": {"box_lap": 10}, "stops": []})
        self.assertEqual(payload["race"]["class_rivals"]["ahead"]["stop_in_lap"], "rival")
        self.assertIsNone(payload["race"]["class_rivals"]["ahead"]["closing_s_per_lap"])

    def test_the_car_behind_stopping_is_no_gain(self):
        eng = Engineer(log_dir=None)
        s = race(eng, [
            (0.0, 5, 4, 0.90, {"place": 3}, 10.0, {}),
            (100.0, 6, 5, 0.90, {"place": 3}, 10.0, {}),
            (200.0, 7, 6, 0.905, {"place": 3}, 9.5, {}),
            (300.0, 8, 7, 0.60, {"place": 3, "stops": 1}, None, {}),       # a stop never seen in the lane
        ], "iracing")
        self.assertIsNotNone(s[2]["rivals"]["behind"]["closing_s_per_lap"])
        after = s[3]["rivals"]["behind"]
        self.assertEqual((after["closing_s_per_lap"], after["stop_in_lap"]), (None, "rival"))
        self.assertTrue(gap_part(after, "behind").endswith(", they boxed."))

    def test_the_players_own_stop_is_no_gain_either(self):
        eng = Engineer(log_dir=None)
        s = race(eng, [
            (0.0, 5, 5, 0.40, {}, 40.0, {}),
            (100.0, 6, 6, 0.40, {}, 40.0, {}),
            (200.0, 7, 7, 0.40, {}, 40.0, {}),
            (250.0, 7, 7, 0.90, {}, None, {"in_pit": True}),
            (300.0, 8, 8, 0.70, {}, 70.0, {}),
            (400.0, 9, 9, 0.70, {}, 70.2, {}),
        ])
        after = s[4]["rivals"]["ahead"]
        self.assertEqual((after["closing_s_per_lap"], after["stop_in_lap"]), (None, "player"))
        self.assertEqual(gap_part(after, "ahead"), "Gap ahead 70.0 seconds.")
        self.assertEqual(s[5]["rivals"]["ahead"]["closing_s_per_lap"], -0.2)

    def test_a_pit_lane_across_the_line_spoils_the_lap_after_too(self):
        eng = Engineer(log_dir=None)
        s = race(eng, [
            (0.0, 5, 5, 0.40, {}, 40.0, {}),
            (100.0, 6, 6, 0.40, {}, 40.0, {}),
            (200.0, 7, 7, 0.40, {}, 40.0, {}),
            (300.0, 8, 8, 0.10, {"in_pit": True, "stops": 0}, 10.0, {}),   # in the lane at the crossing
            (320.0, 8, 8, 0.25, {"stops": 1}, None, {}),
            (400.0, 9, 9, 0.11, {"stops": 1}, 11.0, {}),
            (500.0, 10, 10, 0.112, {"stops": 1}, 11.2, {}),
        ])
        self.assertEqual(gap_part(s[3]["rivals"]["ahead"], "ahead"), "")            # in the pits: not said
        self.assertEqual(s[3]["rivals"]["ahead"]["stop_in_lap"], "rival")
        self.assertEqual((s[5]["rivals"]["ahead"]["closing_s_per_lap"], s[5]["rivals"]["ahead"]["stop_in_lap"]),
                         (None, "rival"))
        self.assertEqual((s[6]["rivals"]["ahead"]["closing_s_per_lap"], s[6]["rivals"]["ahead"]["stop_in_lap"]),
                         (-0.2, None))

    def test_a_car_in_the_pit_lane_at_the_line_spoils_the_lap_after_with_no_count_going_up(self):
        # iRacing counts a stop as the car goes onto pit road: here before the line, so the count does
        # not go up in the lap after, and the car is out of the lane by the next update. Being in the
        # lane at the crossing is enough.
        eng = Engineer(log_dir=None)
        s = race(eng, [
            (0.0, 5, 5, 0.40, {}, 40.0, {}),
            (100.0, 6, 6, 0.40, {}, 40.0, {}),
            (200.0, 7, 7, 0.40, {}, 40.0, {}),
            (300.0, 8, 8, 0.10, {"in_pit": True, "stops": 1}, 10.0, {}),   # in the lane at the crossing
            (320.0, 8, 8, 0.25, {"stops": 1}, None, {}),
            (400.0, 9, 9, 0.11, {"stops": 1}, 11.0, {}),
            (500.0, 10, 10, 0.112, {"stops": 1}, 11.2, {}),
        ])
        self.assertEqual((s[5]["rivals"]["ahead"]["closing_s_per_lap"], s[5]["rivals"]["ahead"]["stop_in_lap"]),
                         (None, "rival"))
        self.assertEqual(s[6]["rivals"]["ahead"]["closing_s_per_lap"], -0.2)

    def test_the_lap_call_says_no_gain_for_a_stop(self):
        rivals = {"ahead": {"number": "7", "gap_s": 32.4, "laps_apart": 0, "closing_s_per_lap": None,
                            "stop_in_lap": "rival", "in_pit": False},
                  "behind": {"number": "9", "gap_s": 12.4, "laps_apart": 0, "closing_s_per_lap": 28.0,
                             "stop_in_lap": "player", "in_pit": False}}
        entry = {"lap": 8, "lap_time_s": 100.0, "clean": True}
        words = lap_detail(entry, [], rivals, race=True, gaps=True, prev_s=None, variant="gaps")
        self.assertEqual(words, "Gap ahead 32.4 seconds, they boxed. Gap behind 12.4 seconds.")

    def test_main_shows_boxed_never_a_closing_rate_over_a_stop(self):
        page = (ROOT / "race_engineer" / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn("r[k].stop_in_lap === 'rival' ? ', boxed' : r[k].closing_s_per_lap == null ? ''", page)


if __name__ == "__main__":
    unittest.main()
