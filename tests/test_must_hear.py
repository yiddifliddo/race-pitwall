"""Must-hear warnings in a fight (radio.py MUST_HEAR_TAGS and FIGHT_WAIT_S, pitcalls.py MUST_HEAR): in a
long close fight the routine calls wait as they always have, but a must-hear warning (fuel or energy
running short, damage, a lost wheel or bodywork, a puncture, a penalty to serve, the box countdown and
the box calls, the pit limiter) waits at most 10 s, is never said while a car is right alongside (then
as soon as it is not), and is never dropped for the wait while it is still true.

No game, no server, no sound: the radio and the pit calls are fed made-up updates."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer.limiter import limiter_state  # noqa: E402
from race_engineer.model import CarSnap, Snapshot  # noqa: E402
from race_engineer.pitcalls import PitCalls, next_stop  # noqa: E402
from race_engineer.radio import FIGHT_WAIT_S, TYRE_KEEP_S, Radio  # noqa: E402
from race_engineer.radiolog import RadioLog  # noqa: E402
from race_engineer.voice import URGENT_STALE_S  # noqa: E402

LENGTH = 5000.0
TREAD = [61.2, 69.1, 64.1, 70.0]
SPIN = {"n": 1, "open": False, "kind": "spin", "lap": 12, "at_s": 100.0, "ago_s": 10.0,
        "before_pct": [69.3, 69.4, 69.3, 70.2], "after_pct": [61.2, 69.1, 64.1, 70.0],
        "lost_pct": [8.0, 0.2, 5.1, 0.1], "damage_before": 0, "damage_after": 3, "points": None,
        "uneven_pct": 8.8, "stops_before": {}, "current": True}
CLOSE_M = -20.0              # a car 20 m behind at 200 km/h: 0.36 s, close (CLOSE_S), not alongside
ALONGSIDE_M = -5.0           # right alongside (radio.ALONGSIDE_M)
FAR_M = -400.0               # well back: no fight


class Events:
    """A RadioLog that keeps what it would write, in memory."""

    def __init__(self):
        self.log = RadioLog()
        self.rows = []
        self.log._write = self.rows.append

    def kinds(self, cid):
        return [r["event"] for r in self.rows if r["id"] == cid]

    def of(self, kind):
        return [r for r in self.rows if r["event"] == kind]


def car(cid, frac, laps=11, speed=200.0):
    return CarSnap(id=cid, number=str(cid), driver="", cls="GT3", place=cid, laps=laps, lap_frac=frac % 1.0,
                   x=0.0, y=0.0, speed_kph=speed, in_pit=False, last_lap_s=None, best_lap_s=None,
                   last_sectors=None, out=None)


def snap(t, gap_m, speed=200.0):
    """The player and one car of the class `gap_m` metres away on the road (- behind), or alone."""
    me = 0.3 + (t % 100) / 400
    cars = [car(1, me, speed=speed)] + ([] if gap_m is None else [car(2, me + gap_m / LENGTH, speed=speed)])
    return Snapshot(elapsed_s=t, time_left_s=3600, flag="green", yellow_sectors=[False] * 3,
                    cars=cars, player_id=1, fuel_l=50, fuel_capacity_l=100, energy_pct=None,
                    track_name="Test", track_length_m=LENGTH, tyre_tread_pct=list(TREAD), tyre_compound="Medium",
                    weather=None, extra={})


def radio_state(t, incident=None):
    return {"session": {"elapsed_s": t, "race": True, "finished": False},
            "player": {"id": 1, "lap": 12, "laps_done": 11, "place": 1, "class_place": 1,
                       "in_pit": False, "finished": False},
            "tyres": {"tread_pct": list(TREAD)}, "rivals": {}, "cars": [],
            "incident": incident, "damage": None, "claude_status": "ready", "plans": [], "call": {}}


def drive(r, t0, t1, gap, incident=lambda t: SPIN):
    """Updates from t0 to t1 (whole seconds), the other car at gap(t) metres; the calls, as (t, words, tag)."""
    heard = []
    for t in range(t0, t1):
        r.update(snap(t, gap(t)), radio_state(t, incident(t)), [])
        heard += [(t, str(c), c.tag) for c in r.calls]
    return heard


class RadioTests(unittest.TestCase):
    def test_a_damage_call_in_a_long_fight_is_said_within_ten_seconds(self):
        ev = Events()
        r = Radio(lap_calls=False, log=ev.log)
        heard = drive(r, 100, 170, lambda t: CLOSE_M)        # a car on the bumper all the way
        self.assertEqual([h[2] for h in heard], ["incident"])
        self.assertLessEqual(heard[0][0], 100 + FIGHT_WAIT_S)
        self.assertTrue(r.state["fight"])
        self.assertFalse(r.state["alongside"])
        row = ev.of("must_hear")[0]
        self.assertEqual((row["tag"], row["why"]), ("incident", "10 s up in a fight"))
        self.assertLessEqual(row["waited_s"], FIGHT_WAIT_S)

    def test_never_while_a_car_is_alongside_then_as_soon_as_it_is_not(self):
        ev = Events()
        r = Radio(lap_calls=False, log=ev.log)
        heard = drive(r, 100, 140, lambda t: ALONGSIDE_M)    # side by side for 40 s
        self.assertEqual(heard, [])
        self.assertTrue(r.state["alongside"])
        heard = drive(r, 140, 150, lambda t: CLOSE_M)        # still close behind, no longer alongside
        self.assertEqual([(h[0], h[2]) for h in heard], [(140, "incident")])
        row = ev.of("must_hear")[0]
        self.assertEqual(row["why"], "no longer alongside")
        self.assertIn("car alongside", [x.get("why") for x in ev.of("held")])

    def test_never_dropped_while_it_is_still_true(self):
        # Alongside for longer than the call's own keep (TYRE_KEEP_S), the incident ageing all the while:
        # still said once the car is not alongside, and not dropped.
        ev = Events()
        r = Radio(lap_calls=False, log=ev.log)
        end = 100 + int(TYRE_KEEP_S) + 60
        heard = drive(r, 100, end, lambda t: ALONGSIDE_M, incident=lambda t: dict(SPIN, ago_s=t - 90.0))
        self.assertEqual(heard, [])
        self.assertEqual(ev.of("dropped"), [])
        heard = drive(r, end, end + 5, lambda t: CLOSE_M, incident=lambda t: dict(SPIN, ago_s=t - 90.0))
        self.assertEqual([h[2] for h in heard], ["incident"])

    def test_dropped_when_no_longer_true(self):
        # The car into the pits (the repair): the waiting call is no longer news.
        r = Radio(lap_calls=False)
        drive(r, 100, 120, lambda t: ALONGSIDE_M)
        self.assertEqual(r.state["held"], 1)
        r._drop_tags(("incident",), "out of the pits")       # as the pit exit does
        self.assertEqual(drive(r, 120, 130, lambda t: CLOSE_M, incident=lambda t: None), [])

    def test_a_routine_call_still_waits_in_the_fight(self):
        r = Radio(lap_calls=False)
        r.update(snap(99, CLOSE_M), radio_state(99), [])
        r._hold("Track temperature down 6 degrees, now 24.", 99, 120, "temps")
        heard = drive(r, 100, 170, lambda t: CLOSE_M)        # the damage call and the temperature wait
        self.assertEqual([h[2] for h in heard], ["incident"])  # only the must-hear one goes
        heard = drive(r, 170, 200, lambda t: FAR_M, incident=lambda t: None)
        self.assertEqual([h[2] for h in heard], ["temps"])   # the routine one once the fight is over

    def test_alongside_in_a_slow_corner_is_not_a_fight_but_still_holds_it(self):
        # 50 km/h, the other car 9.5 m away: alongside, but not close (CLOSE_S) and no pack, so no
        # fight; still nothing said until it is not alongside.
        ev = Events()
        r = Radio(lap_calls=False, log=ev.log)
        heard = []
        for t in range(100, 130):
            r.update(snap(t, -9.5, speed=50.0), radio_state(t, SPIN), [])
            heard += [c.tag for c in r.calls]
        self.assertEqual(heard, [])
        self.assertTrue(r.state["alongside"])
        self.assertFalse(r.state["fight"])
        heard = drive(r, 130, 135, lambda t: FAR_M)
        self.assertEqual([(h[0], h[2]) for h in heard], [(130, "incident")])
        self.assertEqual(ev.of("must_hear")[0]["why"], "no longer alongside")

    def test_past_its_keep_then_the_voice_busy_it_is_still_not_dropped(self):
        # Alongside until past the call's keep, then the voice busy a few updates: still held, then said.
        ev = Events()
        r = Radio(lap_calls=False, log=ev.log)
        inc = lambda t: dict(SPIN, ago_s=t - 90.0)            # noqa: E731
        end = 100 + int(TYRE_KEEP_S) + 20
        self.assertEqual(drive(r, 100, end, lambda t: ALONGSIDE_M, incident=inc), [])
        for t in range(end, end + 4):                         # no longer alongside, the voice busy
            r.update(snap(t, CLOSE_M), radio_state(t, inc(t)), [], voice_free=False)
            self.assertEqual(r.calls, [])
        self.assertEqual(ev.of("dropped"), [])
        heard = drive(r, end + 4, end + 6, lambda t: CLOSE_M, incident=inc)
        self.assertEqual([(h[0], h[2]) for h in heard], [(end + 4, "incident")])

    def test_lost_by_the_voice_after_waiting_past_its_keep_it_is_said_again(self):
        ev = Events()
        r = Radio(lap_calls=False, log=ev.log)
        inc = lambda t: dict(SPIN, ago_s=t - 90.0)            # noqa: E731
        end = 100 + int(TYRE_KEEP_S) + 20
        drive(r, 100, end, lambda t: ALONGSIDE_M, incident=inc)
        r.update(snap(end, CLOSE_M), radio_state(end, inc(end)), [])
        first = [c for c in r.calls if c.tag == "incident"]
        self.assertEqual(len(first), 1)
        r.voice_event(first[0].cid, "playing")
        r.voice_event(first[0].cid, "interrupted", "an urgent call came")   # cut off part way
        heard = drive(r, end + 1, end + 5, lambda t: CLOSE_M, incident=inc)
        self.assertEqual([h[2] for h in heard], ["incident"])
        self.assertIn("retry", ev.kinds(first[0].cid))
        self.assertEqual(ev.of("dropped"), [])

    def test_with_the_close_calls_off_nothing_waits_for_a_car(self):
        r = Radio(lap_calls=False, close_calls=False)
        heard = drive(r, 100, 105, lambda t: ALONGSIDE_M)
        self.assertEqual([(h[0], h[2]) for h in heard], [(100, "incident")])
        self.assertFalse(r.state["alongside"])


def fuel_state(lap=7, t=100.0, radio=None, until_lap=10):
    """Three laps out, the fuel ratio too low: "Box in 3 laps. ..." and "Fuel ratio too low. ..."."""
    stop = {"lap": until_lap, "in_laps": 3.0, "add_l": 40.0, "energy_to_pct": 85, "new_tyres": False,
            "est_stop_s": 40, "fuel_ratio": 0.95, "fuel_after_l": 80.8}
    state = {"session": {"elapsed_s": t, "finished": False},
             "player": {"id": 1, "lap": lap, "in_pit": False, "ratio_status": "low", "ratio_recommended": 0.95},
             "cars": [{"id": 1, "frac": 0.2}],
             "plans": [{"id": "A", "key": "long", "name": "Run long", "stop_count": 1, "tyre_risk": False,
                        "stops": [stop]}],
             "call": {"recommended": "A"}, "guide": None, "tyres": None}
    if radio is not None:
        state["radio"] = radio
    state["next_stop"] = next_stop(state)
    return state


FIGHT = {"busy": True, "fight": True, "alongside": False}
SIDE = {"busy": True, "fight": True, "alongside": True}
FUEL = "Fuel ratio too low. Set 0.95."


class PitCallTests(unittest.TestCase):
    def test_a_fuel_warning_in_a_long_fight_is_said_within_ten_seconds(self):
        calls, said = PitCalls(), []
        for i in range(60):                                   # 30 s of a close fight
            t = 100.0 + i * 0.5
            said += [(t, str(w)) for w in calls.update(fuel_state(t=t, radio=FIGHT))]
        fuel = [t for t, w in said if w == FUEL]
        self.assertEqual(len(fuel), 1)
        self.assertLessEqual(fuel[0] - 100.0, FIGHT_WAIT_S)
        self.assertTrue(any(w.startswith("Box in 3 laps.") for _, w in said))

    def test_not_while_a_car_is_alongside_and_never_dropped_while_true(self):
        ev = Events()
        calls, said = PitCalls(log=ev.log), []
        for i in range(int(URGENT_STALE_S * 2) + 20):        # alongside for longer than an urgent line may wait
            said += calls.update(fuel_state(t=100.0 + i * 0.5, radio=SIDE))
        self.assertEqual(said, [])
        self.assertEqual(ev.of("dropped"), [])
        said = calls.update(fuel_state(t=200.0, radio=FIGHT))
        self.assertEqual([str(w) for w in said][-1], FUEL)
        self.assertTrue(any(str(w).startswith("Box in 3 laps.") for w in said))
        self.assertTrue(all(w.urgent for w in said))
        whys = {r["tag"]: r["why"] for r in ev.of("must_hear")}
        self.assertEqual(whys.get("ratio"), "no longer alongside")
        self.assertIn("car alongside", [r.get("why") for r in ev.of("held")])

    def test_a_held_warning_no_longer_true_is_dropped(self):
        calls = PitCalls()
        for i in range(8):
            self.assertEqual(calls.update(fuel_state(t=100.0 + i * 0.5, radio=SIDE)), [])
        st = fuel_state(t=110.0, radio=FIGHT)
        st["player"]["ratio_status"] = "ok"                   # the driver set the ratio meanwhile
        self.assertNotIn(FUEL, [str(w) for w in calls.update(st)])

    def damage_state(self, t, radio, rain=False):
        adv = {"repair": False, "words": "Damage costs 0.8 a lap. 11 laps after the stop: not worth repairing."}
        plan = {"id": "A", "key": "long", "name": "Run long", "stop_count": 1, "tyre_risk": False,
                "stops": [{"lap": 20, "add_l": 40.0, "energy_to_pct": None, "new_tyres": False, "est_stop_s": 60}]}
        state = {"session": {"elapsed_s": t, "finished": False, "race": True, "in_car": True},
                 "player": {"id": 1, "lap": 9, "in_pit": False}, "cars": [{"id": 1, "frac": 0.3}],
                 "plans": [plan], "call": {"recommended": "A"}, "guide": None,
                 "tyres": {"laps_left": None, "worst_wheel": None, "sets_used": 1, "failed": [], "punctured": []},
                 "damage": {"level": 3, "repair_s": 33.0, "repair_from": "estimate",
                            "cost": {"n": 1, "status": "measured", "cost_s": 0.8, "advice": adv}},
                 "radio": radio}
        if rain:
            state["weather"] = {"raining": True, "episodes": {"rain": 1}}
        state["next_stop"] = next_stop(state)
        return state

    def test_what_the_damage_costs_waits_ten_seconds_at_most_a_routine_call_waits_on(self):
        calls, said = PitCalls(), []
        for i in range(80):                                   # 40 s of a close fight
            t = 100.0 + i * 0.5
            said += [(t, str(w)) for w in calls.update(self.damage_state(t, FIGHT, rain=True))]
        self.assertEqual([w for _, w in said], ["Damage costs 0.8 a lap. 11 laps after the stop: not worth repairing."])
        self.assertGreaterEqual(said[0][0] - 100.0, FIGHT_WAIT_S - 0.5)   # it did wait for the fight...
        self.assertLessEqual(said[0][0] - 100.0, FIGHT_WAIT_S + 0.5)      # ... 10 s at most
        quiet = {"busy": False, "fight": False, "alongside": False}
        said = [str(w) for w in calls.update(self.damage_state(141.0, quiet, rain=True))]
        self.assertEqual(said, ["Rain starting."])            # the routine call once the fight is over

    def test_what_the_damage_costs_never_with_a_car_alongside(self):
        calls = PitCalls()
        for i in range(60):
            self.assertEqual(calls.update(self.damage_state(100.0 + i * 0.5, SIDE)), [])
        said = [str(w) for w in calls.update(self.damage_state(131.0, FIGHT))]
        self.assertEqual(said, ["Damage costs 0.8 a lap. 11 laps after the stop: not worth repairing."])

    def test_what_the_damage_costs_lost_then_a_long_wait_alongside_is_still_said(self):
        # Said, cut off by the voice, then a car alongside for longer than a lost call may wait
        # (RETRY_FRESH_S), then the voice busy: never dropped while still true, said once it may be.
        ev = Events()
        calls, quiet = PitCalls(log=ev.log), {"busy": False, "fight": False, "alongside": False}
        words = "Damage costs 0.8 a lap. 11 laps after the stop: not worth repairing."
        said = []
        for i in range(10):
            said += calls.update(self.damage_state(100.0 + i * 0.5, quiet))
        self.assertEqual([str(w) for w in said], [words])
        calls.voice_event(said[0].cid, "interrupted", "an urgent call came")
        for i in range(90):                                   # 45 s alongside
            self.assertEqual(calls.update(self.damage_state(106.0 + i * 0.5, SIDE)), [])
        for i in range(3):                                    # no longer alongside, the voice busy
            self.assertEqual(calls.update(self.damage_state(151.0 + i * 0.5, FIGHT), voice_free=False), [])
        self.assertEqual(ev.of("dropped"), [])
        self.assertEqual([str(w) for w in calls.update(self.damage_state(153.0, FIGHT))], [words])

    def test_the_limiter_off_waits_for_a_car_alongside(self):
        def st(t, in_pit, on, radio):
            s = fuel_state(lap=8, t=t, radio=radio, until_lap=30)
            s["player"]["ratio_status"] = "ok"
            s["limiter"] = limiter_state({"available": True, "on": on, "live": True, "near_pits": False},
                                         in_pit, 60.0 if in_pit else 150.0)
            s["player"]["in_pit"] = in_pit
            return s
        ev = Events()
        calls, said = PitCalls(log=ev.log), []
        for i in range(6):
            said += calls.update(st(100.0 + i * 0.5, True, True, None))
        for i in range(1, 30):                                # out of the pits, limiter still on, a car alongside
            said += calls.update(st(103.0 + i * 0.5, False, True, SIDE))
        self.assertEqual(said, [])
        said = calls.update(st(118.0, False, True, FIGHT))
        self.assertEqual([str(w) for w in said], ["Limiter off."])
        self.assertTrue(said[0].urgent)
        self.assertEqual(ev.of("must_hear")[0]["why"], "no longer alongside")
        # Switched off while it waits: no longer true, dropped.
        calls = PitCalls()
        for i in range(6):
            calls.update(st(200.0 + i * 0.5, True, True, None))
        for i in range(1, 10):
            calls.update(st(203.0 + i * 0.5, False, True, SIDE))
        self.assertEqual(calls.update(st(208.0, False, False, FIGHT)), [])
        self.assertEqual(calls.update(st(209.0, False, False, FIGHT)), [])


class TogetherTests(unittest.TestCase):
    """The radio and the pit calls in the server's order: the radio's state says a car is alongside."""

    def test_a_real_car_alongside_holds_the_fuel_warning(self):
        r, calls, said = Radio(lap_calls=False), PitCalls(), []
        for t in range(100, 140):
            gap = ALONGSIDE_M if t < 130 else CLOSE_M
            r.update(snap(t, gap), radio_state(t), [])
            got = [str(w) for w in calls.update(fuel_state(t=float(t), radio=r.state))]
            said += [(t, w) for w in got]
        self.assertEqual([w for t, w in said if w == FUEL], [FUEL])
        self.assertEqual(next(t for t, w in said if w == FUEL), 130)


if __name__ == "__main__":
    unittest.main()
