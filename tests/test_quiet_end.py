"""The quiet end of a race (radio.py END_LAPS, END_GAP_S, END_DROP_TAGS, end_laps; pitcalls.py END_DROP;
racelength.py most): in the last 3 laps of a race (a timed race only once the app is sure of it) the
calls that no longer matter are not said -- the tyre report, the tyre temperatures and wear, the pace
and the rest of the routine reports, the damage reports -- but a puncture or a lost wheel still is, and
so is fuel or energy that will not reach the flag; a gap call leaves out a car more than 30 s away.

No game, no server, no sound: the radio and the pit calls are fed made-up updates."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer.model import CarSnap, Snapshot  # noqa: E402
from race_engineer.pitcalls import PitCalls, next_stop  # noqa: E402
from race_engineer.racelength import RaceLength, Runner  # noqa: E402
from race_engineer.radio import END_GAP_S, END_LAPS, END_WHY, Radio, end_laps, end_quiet, end_rivals  # noqa: E402
from race_engineer.radiolog import RadioLog  # noqa: E402

LENGTH = 5000.0
TREAD = [61.2, 69.1, 64.1, 70.0]
SPIN = {"n": 1, "open": False, "kind": "spin", "lap": 12, "at_s": 100.0, "ago_s": 10.0,
        "before_pct": [69.3, 69.4, 69.3, 70.2], "after_pct": [61.2, 69.1, 64.1, 70.0],
        "lost_pct": [8.0, 0.2, 5.1, 0.1], "damage_before": 0, "damage_after": 3, "points": None,
        "uneven_pct": 8.8, "stops_before": {}, "current": True}
GAPS = {"ahead": {"number": "7", "gap_s": 35.0, "closing_s_per_lap": 0.2},
        "behind": {"number": "9", "gap_s": 4.0, "closing_s_per_lap": -0.3}}
FAR = {"ahead": {"number": "7", "gap_s": 35.0}, "behind": {"number": "9", "gap_s": 41.0}}


class Events:
    """A RadioLog that keeps what it would write, in memory."""

    def __init__(self):
        self.log = RadioLog()
        self.rows = []
        self.log._write = self.rows.append

    def dropped(self, why=END_WHY):
        """The tags of the calls dropped for `why`."""
        made = {r["id"]: r.get("tag") for r in self.rows if r["event"] == "made"}
        return [made.get(r["id"]) for r in self.rows if r["event"] == "dropped" and r.get("why") == why]


def car(cid, frac, laps=12):
    return CarSnap(id=cid, number=str(cid), driver="", cls="GT3", place=cid, laps=laps, lap_frac=frac % 1.0,
                   x=0.0, y=0.0, speed_kph=200.0, in_pit=False, last_lap_s=None, best_lap_s=None,
                   last_sectors=None, out=None)


def snap(t):
    """The player alone on the road (no car near: nothing waits for one)."""
    return Snapshot(elapsed_s=t, time_left_s=3600, flag="green", yellow_sectors=[False] * 3,
                    cars=[car(1, 0.3 + (t % 100) / 400)], player_id=1, fuel_l=50, fuel_capacity_l=100,
                    energy_pct=None, track_name="Test", track_length_m=LENGTH, tyre_tread_pct=list(TREAD),
                    tyre_compound="Medium", weather=None, extra={})


def radio_state(t, laps_left, incident=None, rivals=None, done=12):
    """A race with `done` laps done and `laps_left` still to run, counting the one in progress (the
    most the race can still run: player "race_laps_most")."""
    return {"session": {"elapsed_s": t, "race": True, "finished": False},
            "player": {"id": 1, "lap": done + 1, "laps_done": done, "place": 1, "class_place": 1,
                       "in_pit": False, "finished": False, "race_laps": done + laps_left,
                       "race_laps_most": done + laps_left},
            "tyres": {"tread_pct": list(TREAD)}, "rivals": rivals or {}, "cars": [],
            "incident": incident, "damage": None, "claude_status": "ready", "plans": [], "call": {}}


LINE = {"lap": 12, "lap_time_s": 101.4, "clean": True, "pitted": False, "tread_pct": list(TREAD)}


def over_the_line(r, laps_left, incident=None, rivals=None, seconds=40):
    """One update before the line, the line (lap 12 done: the tyre report is due), then `seconds` more;
    the calls heard as (tag, words)."""
    r.update(snap(99), radio_state(99, laps_left, None, rivals), [])
    heard = []
    for t in range(100, 100 + seconds):
        r.update(snap(t), radio_state(t, laps_left, incident, rivals), [dict(LINE)])
        heard += [(c.tag, str(c)) for c in r.calls]
    return heard


class LapsLeftTests(unittest.TestCase):
    def test_a_lap_race_is_quiet_from_three_laps_to_go(self):
        rl = RaceLength()
        self.assertEqual(rl.update(time_left_s=None, me=Runner(17, 50.0, 100.0), max_laps=20), 20)
        self.assertEqual(rl.most, 20)                         # a lap race: exact
        st = radio_state(0, 0)
        st["player"].update(laps_done=17, race_laps_most=rl.most)
        self.assertEqual(end_laps(st), END_LAPS)
        self.assertTrue(end_quiet(st))
        st["player"]["laps_done"] = 16
        self.assertFalse(end_quiet(st))                       # 4 to go: as ever

    def test_a_timed_race_is_quiet_only_once_the_app_is_sure(self):
        # 20 laps done, the line in 50 s, 100 s laps. With 245 s left the held count says 23 laps
        # (3 to go), but a little quicker and there is a 24th: not sure yet, nothing changes.
        rl = RaceLength()
        self.assertEqual(rl.update(time_left_s=245.0, me=Runner(20, 50.0, 100.0)), 23)
        self.assertEqual(rl.most, 24)
        st = radio_state(0, 0)
        st["player"].update(laps_done=20, race_laps=rl.total, race_laps_most=rl.most)
        self.assertEqual(end_laps(st), 4)
        self.assertFalse(end_quiet(st))
        # A lap on (21 done), the same race: 24 laps at most, so 3 to go at most: sure, quiet.
        rl.update(time_left_s=195.0, me=Runner(21, 100.0, 100.0), now_s=50.0)
        self.assertEqual(rl.most, 24)
        st["player"].update(laps_done=21, race_laps_most=rl.most)
        self.assertEqual(end_laps(st), 3)
        self.assertTrue(end_quiet(st))
        # The flag 30 s after the clock runs out (220 s left): no 24th lap even with twice the band of
        # doubt, so 3 to go with 20 done is sure: quiet.
        rl = RaceLength()
        rl.update(time_left_s=220.0, me=Runner(20, 50.0, 100.0))
        self.assertEqual((rl.total, rl.most), (23, 23))
        st["player"].update(laps_done=20, race_laps_most=rl.most)
        self.assertEqual(end_laps(st), 3)
        self.assertTrue(end_quiet(st))

    def test_never_outside_a_race_nor_with_the_laps_not_known(self):
        st = radio_state(0, 2)
        self.assertTrue(end_quiet(st))
        st["session"]["race"] = False                         # practice, qualifying, warm-up
        self.assertFalse(end_quiet(st))
        st = radio_state(0, 2)
        st["player"]["race_laps_most"] = None
        self.assertFalse(end_quiet(st))
        self.assertIsNone(end_laps(st))

    def test_end_rivals_leaves_out_a_side_over_thirty_seconds(self):
        self.assertEqual(list(end_rivals(GAPS)), ["behind"])
        self.assertEqual(end_rivals(FAR), {})
        near = {"ahead": {"gap_s": END_GAP_S}, "behind": {"gap_s": 12.0}}
        self.assertEqual(end_rivals(near), near)              # 30 s itself is still said


class RadioTests(unittest.TestCase):
    def test_two_laps_left_no_tyre_report_and_no_damage_report(self):
        ev = Events()
        r = Radio(log=ev.log)
        heard = over_the_line(r, 2, incident=SPIN)
        self.assertEqual([tag for tag, _ in heard], ["lap_time"])     # the lap time at the line, nothing more
        self.assertTrue(heard[0][1].startswith("Lap 1:41.4"))
        self.assertIn("tyre_report", ev.dropped())
        self.assertIn("incident", ev.dropped())
        self.assertEqual(r.state["held"], 0)
        self.assertEqual([row["laps_left"] for row in ev.rows if row["event"] == "quiet_end"], [2])

    def test_with_more_laps_to_go_they_are_said_as_ever(self):
        r = Radio()
        tags = [tag for tag, _ in over_the_line(r, 10, incident=SPIN, seconds=90)]
        self.assertIn("incident", tags)
        self.assertIn("tyre_report", tags)

    def test_waiting_calls_are_dropped_as_the_last_laps_begin(self):
        ev = Events()
        r = Radio(log=ev.log)
        r.update(snap(99), radio_state(99, 4), [])
        r._hold("Track temperature down 6 degrees, now 24.", 99, 120, "temps")
        r._hold("Car #7 is out, from P3 in class.", 99, 180, None)
        r.update(snap(100), radio_state(100, 3), [], voice_free=False)
        self.assertIn("temps", ev.dropped())
        self.assertEqual(r.state["held"], 1)                  # a retirement is not a routine report

    def test_gaps_only_the_car_within_thirty_seconds(self):
        ev = Events()
        heard = over_the_line(Radio(log=ev.log), 2, rivals=GAPS)
        lap = [w for tag, w in heard if tag == "lap"]
        self.assertEqual(len(lap), 1)
        self.assertIn("Gap behind 4.0 seconds", lap[0])
        self.assertNotIn("ahead", lap[0])
        # Made so at the line, not only worded so as it is said.
        made = [r["words"] for r in ev.rows if r["event"] == "made" and r.get("tag") == "lap"]
        self.assertEqual(len(made), 1)
        self.assertTrue(made[0].startswith("Gap behind 4.0 seconds"))
        self.assertNotIn("ahead", made[0])

    def test_both_cars_over_thirty_seconds_no_gap_call(self):
        ev = Events()
        heard = over_the_line(Radio(log=ev.log), 2, rivals=FAR)
        self.assertEqual([tag for tag, _ in heard], ["lap_time"])
        self.assertEqual([r for r in ev.rows if r["event"] == "made" and r.get("tag") == "lap"], [])

    def test_a_gap_call_waiting_as_the_last_laps_begin_leaves_out_the_far_car(self):
        # Made with 4 laps to go (both gaps, the voice busy), said once the last laps have begun:
        # worded again then, the car 35 s ahead left out.
        r = Radio()
        r._lap_variant = 1                                    # the gaps' turn of the lap call
        r.update(snap(99), radio_state(99, 4, rivals=GAPS), [])
        heard = []
        for t in range(100, 105):
            r.update(snap(t), radio_state(t, 4, rivals=GAPS), [dict(LINE)], voice_free=False)
            heard += [(c.tag, str(c)) for c in r.calls]
        self.assertEqual([tag for tag, _ in heard], ["lap_time"])
        self.assertTrue(any(h.tag == "lap" for h in r._held))
        for t in range(105, 145):
            r.update(snap(t), radio_state(t, 3, rivals=GAPS), [dict(LINE)])
            heard += [(c.tag, str(c)) for c in r.calls]
        lap = [w for tag, w in heard if tag == "lap"]
        self.assertEqual(len(lap), 1)
        self.assertTrue(lap[0].startswith("Gap behind 4.0 seconds"))
        self.assertNotIn("ahead", lap[0])

    def test_with_more_laps_to_go_both_gaps_are_said(self):
        r = Radio()
        r._lap_variant = 1                                    # the gaps' turn of the lap call
        lap = [w for tag, w in over_the_line(r, 10, rivals=GAPS) if tag == "lap"]
        self.assertEqual(len(lap), 1)
        self.assertIn("Gap ahead 35.0 seconds", lap[0])
        self.assertIn("Gap behind 4.0 seconds", lap[0])


def pit_state(t, laps_left, lap=13, **player):
    """A race on lap `lap` with `laps_left` to run (counting this one), no plans."""
    state = {"session": {"elapsed_s": t, "finished": False, "race": True, "in_car": True},
             "player": dict({"id": 1, "lap": lap, "laps_done": lap - 1, "in_pit": False,
                             "race_laps_most": lap - 1 + laps_left}, **player),
             "cars": [{"id": 1, "frac": 0.3}], "plans": [], "call": {}, "guide": None,
             "tyres": {"laps_left": None, "worst_wheel": None, "sets_used": 1, "failed": [], "punctured": []},
             "rivals": {}}
    state["next_stop"] = next_stop(state)
    return state


def run(calls, states):
    said = []
    for st in states:
        said += [str(w) for w in calls.update(st)]
    return said


class PitCallTests(unittest.TestCase):
    def test_a_puncture_is_still_said(self):
        st = pit_state(100.0, 2)
        st["tyres"]["punctured"] = ["RL"]
        self.assertEqual(run(PitCalls(), [st]), ["Puncture, rear left. Box this lap."])

    def test_a_lost_wheel_is_still_said_the_bodywork_alone_is_not(self):
        def lost(t, wheels, bodywork, n):
            st = pit_state(t, 2)
            st["damage"] = {"major": True, "lost_wheels": wheels, "lost_bodywork": bodywork, "lost_n": n}
            return st
        said = run(PitCalls(), [lost(100.0 + i * 0.5, ["FL"], False, 1) for i in range(6)])
        self.assertEqual(len(said), 1)
        self.assertIn("front left wheel", said[0])
        ev = Events()
        calls = PitCalls(log=ev.log)
        self.assertEqual(run(calls, [lost(100.0 + i * 0.5, [], True, 1) for i in range(6)]), [])
        self.assertEqual(ev.dropped(), ["lost"])
        # With more laps to go the bodywork call is said as ever.
        st = lost(100.0, [], True, 1)
        st["player"]["race_laps_most"] = 30
        self.assertEqual(len(run(PitCalls(), [st])), 1)

    def test_what_the_damage_costs_and_a_best_sector_are_not_said(self):
        ev = Events()
        calls = PitCalls(log=ev.log)
        states = []
        for i in range(10):
            st = pit_state(100.0 + i * 0.5, 2)
            st["damage"] = {"level": 3, "repair_s": 33.0, "cost": {"n": 1, "status": "measured", "cost_s": 0.8,
                            "advice": {"repair": False, "words": "Damage costs 0.8 a lap. Not worth repairing."}}}
            st["fastest_sector"] = {"lap": 13, "sector": 2, "time_s": 31.42, "at_s": 100.0}
            states.append(st)
        self.assertEqual(run(calls, states), [])
        self.assertEqual(sorted(ev.dropped()), ["damage_cost", "sector"])

    def test_a_fuel_shortfall_is_still_said(self):
        st = pit_state(100.0, 2, fuel_per_lap=3.4, laps_to_finish=2.0, status="short", limiting="fuel")
        self.assertEqual(st["next_stop"]["phase"], "box")
        said = run(PitCalls(), [dict(st, session=dict(st["session"], elapsed_s=100.0 + i * 0.5)) for i in range(11)])
        self.assertEqual(said, ["Box now. Not enough fuel to complete another lap."])

    def gap_run(self, laps_left, rivals):
        calls, said = PitCalls(), []
        calls.update(dict(pit_state(99.0, laps_left + 1, lap=12), rivals=rivals))     # the line not seen yet
        for i in range(10):
            said += [str(w) for w in calls.update(dict(pit_state(100.0 + i * 0.5, laps_left), rivals=rivals))]
        return said

    def test_the_gap_call_only_the_car_within_thirty_seconds(self):
        self.assertEqual(self.gap_run(2, GAPS), ["Gap behind 4.0 seconds."])
        self.assertEqual(self.gap_run(2, FAR), [])
        self.assertEqual(self.gap_run(10, GAPS), ["Gap ahead 35.0 seconds. Gap behind 4.0 seconds."])

    def test_a_timed_race_not_yet_sure_is_not_quiet(self):
        # The held count says 3 to go but the race may still run a 4th: the routine calls go as ever.
        rl = RaceLength()
        rl.update(time_left_s=245.0, me=Runner(20, 50.0, 100.0))
        st = pit_state(100.0, 0, lap=21)
        st["player"]["race_laps_most"] = rl.most
        st["fastest_sector"] = {"lap": 21, "sector": 2, "time_s": 31.42, "at_s": 100.0}
        self.assertEqual(run(PitCalls(), [st]), ["Fastest sector 2, 31.42."])


class TogetherTests(unittest.TestCase):
    """The radio's lap call and the pit calls in the server's order, two laps left."""

    def test_two_laps_left_the_puncture_and_the_car_behind(self):
        r, calls, heard = Radio(), PitCalls(gap_calls=False), []
        r.update(snap(99), radio_state(99, 2, rivals=GAPS), [])
        for t in range(100, 130):
            st = radio_state(t, 2, incident=SPIN, rivals=GAPS)
            r.update(snap(t), st, [dict(LINE)])
            heard += [str(c) for c in r.calls]
            pit = pit_state(float(t), 2)
            pit["tyres"]["punctured"] = ["RL"]
            pit["radio"] = r.state
            heard += [str(w) for w in calls.update(pit)]
        self.assertIn("Puncture, rear left. Box this lap.", heard)
        self.assertTrue(any("Gap behind 4.0 seconds" in w for w in heard))
        self.assertFalse(any("ahead" in w or "Spin" in w or "Tyre report" in w for w in heard))


if __name__ == "__main__":
    unittest.main()
