"""The pit cycle result (race_engineer/pitcycle.py, its use in the Engineer and the radio): once the
player and a class rival have both really stopped within 3 laps of each other and the gap has settled
after both out-laps, Bernie says once whether the place was kept, won or lost, the gap now and the net
seconds over the cycle. Nothing after a drive-through, a penalty or a repair that makes it unfair,
nothing for stops 4 laps apart, nothing in the pit lane. No game, no server, no sound."""
from __future__ import annotations

import copy
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from race_engineer import pitcycle  # noqa: E402
from race_engineer.pitcycle import PitCycle, cycle_words, outcome_of, seconds_words  # noqa: E402
from race_engineer.radio import Radio  # noqa: E402

LAP = 100.0
ME, RIVAL = 1, 23


def lap_at(t: float) -> tuple[int, float]:
    """Both cars' laps done and the share of the lap in progress at session time t (5 laps at 0)."""
    return int(t // LAP) + 5, (t % LAP) / LAP


def rec_for(enter: float, leave: float, more: dict | None = None) -> dict:
    """A stop record as stopwatch.FieldStops keeps it: a real stop for service, its final verdict."""
    laps, frac = lap_at(enter)
    rec = {"in_s": round(enter, 1), "out_s": round(leave, 1), "lap": laps + (1 if frac > 0.5 else 0),
           "laps_out": lap_at(leave)[0], "counted": True, "drive_through": False, "garage": False,
           "partial": False, "second_visit": False,
           "verdict": {"kind": "service", "status": "final", "penalty": None, "repair": None}}
    for k, v in (more or {}).items():
        if k == "verdict":
            rec["verdict"].update(v)
        else:
            rec[k] = v
    return rec


def run(rivals: dict, my_stop=(1090.0, 1130.0), until=2300.0, my_rec=None, own=lambda t: {},
        fcy=lambda t: False, race=True, my_more_stops=(), pc=None):
    """Every half second up to `until`: the player stops `my_stop` (pit entry, pit exit), each rival
    {id: {"gap": gap(t) (+: the player ahead), "stop": (entry, exit) or None, "rec": overrides,
    "target": bool, "number": "23"}}. Every car the player's neighbour. Returns (the results as they
    first came: [(t, result)], the PitCycle)."""
    pc = pc or PitCycle()
    stops = {ME: [], **{rid: [] for rid in rivals}}
    visits = {ME: [my_stop, *my_more_stops], **{rid: [r["stop"]] if r.get("stop") else [] for rid, r in rivals.items()}}
    recs = {ME: my_rec, **{rid: r.get("rec") for rid, r in rivals.items()}}
    seen, out, t = set(), [], 0.0
    while t <= until:
        laps, frac = lap_at(t)

        def in_pit(cid):
            return any(v and v[0] <= t < v[1] for v in visits[cid])

        for cid, vs in visits.items():
            for v in vs:
                if v and v[1] <= t < v[1] + 0.5:
                    stops[cid].append(rec_for(v[0], v[1], recs[cid] if v is vs[0] else None))
        me = SimpleNamespace(id=ME, number="7", laps=laps, lap_frac=frac, in_pit=in_pit(ME), out=None)
        cars = {rid: SimpleNamespace(id=rid, number=r.get("number", str(rid)), laps=laps, lap_frac=frac,
                                     in_pit=in_pit(rid), out=None) for rid, r in rivals.items()}
        gaps = {rid: r["gap"](t) for rid, r in rivals.items()}
        targets = [rid for rid, r in rivals.items() if r.get("target")]
        res = pc.update(t, me=me, cars=cars, gaps=gaps, stops=lambda cid: stops.get(cid, []), lap_s=LAP,
                        race=race, quiet=fcy(t), own=own(t), neighbours=list(rivals), targets=targets)
        if res and res["id"] not in seen:
            seen.add(res["id"])
            out.append((t, copy.deepcopy(res)))
        t += 0.5
    return out, pc


def whys(pc: PitCycle) -> list[str]:
    """Why each cycle followed was let go, oldest first."""
    return [e["why"] for e in pc.ended]


def steps(before: float, after: float, at: float = 1090.0):
    """A gap of `before` until the stops begin at `at`, `after` from then on."""
    return lambda t: before if t < at else after


class WordsTests(unittest.TestCase):
    def test_the_words(self):
        self.assertEqual(cycle_words("won", "you", "23", 1.8, 3.8),
                         "Undercut worked. You're ahead of car #23 by 1.8, you gained 4 seconds in the stops.")
        self.assertEqual(cycle_words("won", "them", "23", 1.8, 3.8)[:16], "Overcut worked. ")
        self.assertEqual(cycle_words("won", "same", "23", 1.8, 3.8)[:24], "Place won in the stops. ")
        self.assertEqual(cycle_words("lost", "you", "23", -0.9, -2.0),
                         "Car #23 got ahead in the stops. 0.9 behind, you lost 2 seconds in the stops.")
        self.assertEqual(cycle_words("behind", "you", "23", -0.9, 0.6),
                         "Car #23 stayed ahead. 0.9 behind, you gained 0.6 seconds in the stops.")
        self.assertEqual(cycle_words("kept", "them", "23", 4.2, 0.3),
                         "Place kept. You're ahead of car #23 by 4.2, the stops were even.")
        self.assertEqual([seconds_words(x) for x in (0.6, 1.0, 1.44, 1.96, 2.4, 2.5, 13.2)],
                         ["0.6 seconds", "1 second", "1.4 seconds", "2 seconds", "2 seconds", "3 seconds",
                          "13 seconds"])
        self.assertEqual([outcome_of(b, a) for b, a in ((-2, 1.8), (1.1, -0.9), (3, 2), (-3, -1))],
                         ["won", "lost", "kept", "behind"])


class CycleTests(unittest.TestCase):
    def test_undercut_won(self):
        out, _ = run({RIVAL: {"gap": steps(-2.0, 1.8), "stop": (1290.0, 1330.0), "target": True}})
        self.assertEqual(len(out), 1, out)
        t, r = out[0]
        self.assertEqual(r["words"],
                         "Undercut worked. You're ahead of car #23 by 1.8, you gained 4 seconds in the stops.")
        self.assertEqual((r["outcome"], r["first"], r["your_lap"], r["their_lap"]), ("won", "you", 16, 18))
        self.assertEqual((r["before_s"], r["gap_s"], r["net_s"], r["rival"]), (-2.0, 1.8, 3.8, {"id": RIVAL, "number": "23"}))
        # After both out-laps (the rival over the line at 1400) and a lap of a steady gap.
        self.assertGreaterEqual(t, 1400.0 + pitcycle.SETTLE_SHARE * LAP)
        self.assertLess(t, 1400.0 + LAP + 5)

    def test_lost_and_kept_and_stayed_behind(self):
        out, _ = run({RIVAL: {"gap": steps(1.1, -0.9), "stop": (1290.0, 1330.0)}})
        self.assertEqual([r["words"] for _, r in out],
                         ["Car #23 got ahead in the stops. 0.9 behind, you lost 2 seconds in the stops."])
        out, _ = run({RIVAL: {"gap": steps(3.0, 2.0), "stop": (1290.0, 1330.0)}})
        self.assertEqual([r["words"] for _, r in out],
                         ["Place kept. You're ahead of car #23 by 2.0, you lost 1 second in the stops."])
        # The rival stopped first (lap 14), the player later (lap 16): an overcut won.
        out, _ = run({RIVAL: {"gap": steps(-1.0, 1.5, at=890.0), "stop": (890.0, 930.0)}})
        self.assertEqual([r["words"][:16] for _, r in out], ["Overcut worked. "])
        out, _ = run({RIVAL: {"gap": steps(-1.5, -0.9), "stop": (1290.0, 1330.0)}})
        self.assertEqual([r["words"] for _, r in out],
                         ["Car #23 stayed ahead. 0.9 behind, you gained 0.6 seconds in the stops."])

    def test_stops_four_laps_apart_no_call(self):
        # The player boxes on lap 16; the rival on lap 20: four laps apart.
        out, pc = run({RIVAL: {"gap": steps(-2.0, 1.8), "stop": (1490.0, 1530.0)}}, until=2600.0)
        self.assertEqual(out, [])
        self.assertIn("stops more than 3 laps apart", whys(pc))
        # Lap 19: three laps apart, said.
        out, _ = run({RIVAL: {"gap": steps(-2.0, 1.8), "stop": (1390.0, 1430.0)}}, until=2600.0)
        self.assertEqual(len(out), 1)
        # The rival never stops: let go once it is more than three laps on.
        out, pc = run({RIVAL: {"gap": steps(-2.0, -30.0), "stop": None}}, until=2600.0)
        self.assertEqual(out, [])
        self.assertIn("stops more than 3 laps apart", whys(pc))

    def test_an_unsettled_gap_waits(self):
        # Traffic after the stops: the gap jumps 1.5 s every 20 s until 1700, then holds at 1.8.
        def gap(t):
            if t < 1090:
                return -2.0
            return 1.8 + (1.5 if t < 1700 and int(t / 20) % 2 else 0.0)
        out, _ = run({RIVAL: {"gap": gap, "stop": (1290.0, 1330.0)}})
        self.assertEqual(len(out), 1, out)
        t, r = out[0]
        self.assertGreaterEqual(t, 1680.0 + pitcycle.SETTLE_SHARE * LAP - 1)   # (the last jump: 1660 to 1680)
        self.assertEqual(r["gap_s"], 1.8)
        # Never steady: let go after GIVE_UP_LAPS laps, nothing said.
        out, pc = run({RIVAL: {"gap": lambda t: -2.0 if t < 1090 else 1.8 + (1.5 if int(t / 20) % 2 else 0.0),
                               "stop": (1290.0, 1330.0)}}, until=2400.0)
        self.assertEqual(out, [])
        self.assertIn("the gap never settled", whys(pc))
        # A car alongside (under MIN_GAP_S) is no place won yet.
        out, _ = run({RIVAL: {"gap": steps(-2.0, 0.1), "stop": (1290.0, 1330.0)}})
        self.assertEqual(out, [])

    def test_drive_through_no_call(self):
        dt = {"drive_through": True, "verdict": {"kind": "drive-through"}}
        out, pc = run({RIVAL: {"gap": steps(-2.0, 1.8), "stop": (1290.0, 1300.0), "rec": dt}})
        self.assertEqual(out, [])
        self.assertIn("a drive-through", whys(pc))
        out, pc = run({RIVAL: {"gap": steps(-2.0, 1.8), "stop": (1290.0, 1330.0)}}, my_rec=dt)
        self.assertEqual(out, [])
        self.assertIn("a drive-through", whys(pc))

    def test_a_penalty_or_a_repair_says_nothing(self):
        pen = {"verdict": {"kind": "penalty", "penalty": {"how": "seen", "kind": "stop-go", "s": 10}}}
        out, pc = run({RIVAL: {"gap": steps(-2.0, 1.8), "stop": (1290.0, 1330.0), "rec": pen}})
        self.assertEqual(out, [])
        self.assertIn("a penalty served", whys(pc))
        # A penalty served in a stop for service (a long stand with a fill: the verdict stays "service").
        pen = {"verdict": {"penalty": {"how": "seen", "kind": "stop-go", "s": 10}}}
        for kw in ({"rivals": {RIVAL: {"gap": steps(-2.0, 1.8), "stop": (1290.0, 1330.0), "rec": pen}}},
                   {"rivals": {RIVAL: {"gap": steps(-2.0, 1.8), "stop": (1290.0, 1330.0)}}, "my_rec": pen}):
            out, pc = run(**kw)
            self.assertEqual(out, [])
            self.assertIn("a penalty served", whys(pc))
        rep = {"verdict": {"repair": {"how": "strong", "s": 14.0}}}
        out, pc = run({RIVAL: {"gap": steps(-2.0, 1.8), "stop": (1290.0, 1330.0), "rec": rep}})
        self.assertEqual(out, [])
        self.assertIn("a repair", whys(pc))
        small = {"verdict": {"repair": {"how": "guess", "s": 2.0}}}           # a second or two: still fair
        out, _ = run({RIVAL: {"gap": steps(-2.0, 1.8), "stop": (1290.0, 1330.0), "rec": small}})
        self.assertEqual(len(out), 1)
        # The player: a penalty still to serve as it went in, or a repair on the car.
        out, pc = run({RIVAL: {"gap": steps(-2.0, 1.8), "stop": (1290.0, 1330.0)}},
                      own=lambda t: {"penalty_due": t < 1100})
        self.assertEqual(out, [])
        self.assertIn("a penalty served", whys(pc))
        out, pc = run({RIVAL: {"gap": steps(-2.0, 1.8), "stop": (1290.0, 1330.0)}},
                      own=lambda t: {"repair_s": 25.0 if t < 1100 else 0.0})
        self.assertEqual(out, [])
        self.assertIn("a repair", whys(pc))
        out, pc = run({RIVAL: {"gap": steps(-2.0, 1.8), "stop": (1290.0, 1330.0)}},
                      own=lambda t: {"served_s": [1120.0] if t > 1120 else []})
        self.assertEqual(out, [])
        self.assertIn("a penalty served", whys(pc))

    def test_kept_while_true_never_in_the_pit_lane(self):
        out, pc = run({RIVAL: {"gap": steps(-2.0, 1.8), "stop": (1290.0, 1330.0)}},
                      my_more_stops=[(1560.0, 1600.0)], until=1580.0)
        self.assertEqual(len(out), 1)
        self.assertLess(out[0][0], 1560.0)
        self.assertIsNone(pc.result)                     # the player back in the pit lane: dropped
        self.assertIsNone(pc.state()["result"])
        # Kept RESULT_KEEP_S at most.
        out, pc = run({RIVAL: {"gap": steps(-2.0, 1.8), "stop": (1290.0, 1330.0)}}, until=1900.0)
        self.assertIsNone(pc.result)

    def test_not_in_practice_nor_under_a_full_course_yellow(self):
        out, _ = run({RIVAL: {"gap": steps(-2.0, 1.8), "stop": (1290.0, 1330.0)}}, race=False)
        self.assertEqual(out, [])
        out, pc = run({RIVAL: {"gap": steps(-2.0, 1.8), "stop": (1290.0, 1330.0)}}, fcy=lambda t: 1200 < t < 1250)
        self.assertEqual(out, [])
        self.assertIn("full-course yellow", whys(pc))

    def test_once_a_stop_the_undercuts_car_first(self):
        # The car behind settles first, but the undercut was about car 23: said for car 23 only.
        out, _ = run({RIVAL: {"gap": steps(-2.0, 1.8), "stop": (1290.0, 1330.0), "target": True},
                      31: {"gap": steps(3.0, 4.0), "stop": (1190.0, 1230.0), "number": "31"}})
        self.assertEqual([r["rival"]["number"] for _, r in out], ["23"])
        # With no undercut or cover: the nearest car as the stops began, once.
        out, _ = run({RIVAL: {"gap": steps(-2.0, 1.8), "stop": (1290.0, 1330.0)},
                      31: {"gap": steps(1.0, 4.0), "stop": (1190.0, 1230.0), "number": "31"}})
        self.assertEqual([r["rival"]["number"] for _, r in out], ["31"])

    def test_the_gap_before_needs_the_cars_seen_first(self):
        # A rival first seen as the player goes in: nothing to measure the stops against.
        out, _ = run({RIVAL: {"gap": lambda t: None if t < 1089 else 1.8, "stop": (1290.0, 1330.0)}})
        self.assertEqual(out, [])


def rcar(i, frac, laps=5, in_pit=False):
    from race_engineer.model import CarSnap
    return CarSnap(id=i, number=str(i), driver="", cls="GT3", place=i, laps=laps, lap_frac=frac % 1.0,
                   x=0.0, y=0.0, speed_kph=200.0, in_pit=in_pit)


def rsnap(t, cars):
    from race_engineer.model import Snapshot
    return Snapshot(elapsed_s=t, time_left_s=3600, flag="green", yellow_sectors=[False] * 3, cars=cars,
                    player_id=1, fuel_l=50, fuel_capacity_l=100, energy_pct=None, track_name="Test",
                    track_length_m=5000.0, tyre_tread_pct=[90] * 4, tyre_compound="Medium", extra={})


def rstate(t, result, in_pit=False, race=True):
    return {"session": {"elapsed_s": t, "race": race, "finished": False},
            "player": {"id": 1, "lap": 20, "laps_done": 19, "place": 2, "class_place": 2,
                       "in_pit": in_pit, "finished": False, "avg_lap_s": 110.0},
            "tyres": {"tread_pct": [90] * 4}, "rivals": {}, "cars": [],
            "pit_cycle": {"result": result, "watching": [], "last": None}}


RESULT = {"id": "1090.0-23", "rival": {"id": 23, "number": "23"}, "before_s": -2.0, "first": "you",
          "your_lap": 16, "their_lap": 18, "target": True, "at_s": 100.0, "gap_s": 1.8, "net_s": 3.8,
          "outcome": "won",
          "words": "Undercut worked. You're ahead of car #23 by 1.8, you gained 4 seconds in the stops."}


class RadioTests(unittest.TestCase):
    def run_radio(self, result, until=60.0, radio=None, in_pit=lambda t: False, race=True):
        r = radio or Radio()
        heard, t = [], 100.0
        while t < 100.0 + until:
            rel = t - 100.0
            res = result(rel) if callable(result) else result
            r.update(rsnap(t, [rcar(1, rel / 110.0, laps=19, in_pit=in_pit(rel)), rcar(23, rel / 110.0 + 0.3, laps=19)]),
                     rstate(t, res, in_pit=in_pit(rel), race=race), [])
            heard += [(rel, str(c), c.tag) for c in r.calls]
            t += 0.5
        return r, heard

    def test_said_once_with_the_gap_of_then(self):
        live = lambda t: dict(RESULT, gap_s=2.0, words=RESULT["words"].replace("1.8", "2.0")) if t > 3 else RESULT  # noqa: E731
        r, heard = self.run_radio(live)
        self.assertEqual(len(heard), 1, heard)
        at, words, tag = heard[0]
        self.assertEqual(tag, "cycle")
        self.assertIn(words, (RESULT["words"], RESULT["words"].replace("1.8", "2.0")))

    def test_not_in_the_pit_lane_and_dropped_when_gone(self):
        _, heard = self.run_radio(lambda t: RESULT if t < 10 else None, in_pit=lambda t: True)
        self.assertEqual(heard, [])
        # In the pit lane for a while, then out with the result still standing: said then.
        _, heard = self.run_radio(RESULT, in_pit=lambda t: t < 20)
        self.assertEqual(len(heard), 1)
        self.assertGreaterEqual(heard[0][0], 20.0)

    def test_the_gap_calls_setting_covers_it_and_only_in_a_race(self):
        _, heard = self.run_radio(RESULT, radio=Radio(gap_calls=False))
        self.assertEqual(heard, [])
        _, heard = self.run_radio(RESULT, race=False)
        self.assertEqual(heard, [])


class EngineerTests(unittest.TestCase):
    """The undercut race of test_undercut.py, locked: the Engineer's state["pit_cycle"] says it worked."""

    @classmethod
    def setUpClass(cls):
        from test_undercut import undercut_sim, warm
        from race_engineer.engineer import Engineer
        cls.logs = tempfile.TemporaryDirectory()
        warm(cls.logs.name, undercut_sim, 17)
        run_logs = tempfile.TemporaryDirectory()
        shutil.copytree(cls.logs.name, run_logs.name, dirs_exist_ok=True)
        sim = undercut_sim()
        eng = Engineer(log_dir=run_logs.name)
        radio = Radio()
        cls.results, cls.heard, cls.number = [], [], None
        locked = None
        try:
            while not sim.finished:
                sim.step(0.5)
                snap = sim.snapshot()
                st = eng.update(snap)
                sim.follow(eng.orders)
                st["radio"] = radio.update(snap, st, eng.lap_log)
                cls.heard += [str(c) for c in radio.calls if c.tag == "cycle"]
                u = st["undercut"] or {}
                a = u.get("attack") or {}
                if a.get("offered") and locked is None and a["target"]["id"] == 1:
                    locked = eng.select_plan("U", next(o for o in u["plans"] if o["id"] == "U"))
                    cls.number = a["target"]["number"]
                res = (st.get("pit_cycle") or {}).get("result")
                if res and all(res["id"] != x["id"] for x in cls.results):
                    cls.results.append(res)
        finally:
            eng.close()
            run_logs.cleanup()
        cls.locked = locked

    @classmethod
    def tearDownClass(cls):
        cls.logs.cleanup()

    def test_the_locked_undercut_worked(self):
        self.assertIsNotNone(self.locked)
        first = self.results[0]
        self.assertEqual(first["rival"]["id"], 1)
        self.assertTrue(first["target"])
        self.assertEqual((first["outcome"], first["first"]), ("won", "you"))
        self.assertRegex(first["words"], rf"^Undercut worked\. You're ahead of car #{self.number} by \d+\.\d, "
                                         r"you gained \d+(\.\d)? seconds? in the stops\.$")
        # One result a stop, said once by the radio, with car numbers only.
        self.assertEqual(len({r["your_lap"] for r in self.results}), len(self.results))
        self.assertEqual(len(self.heard), 1, self.heard)
        self.assertTrue(self.heard[0].startswith("Undercut worked."))


if __name__ == "__main__":
    unittest.main()
