"""The rejoin place and the stop time (stoptime.py, rejoin.py, pitcalls.py, pitlog.py) and the gaps key.

The figures of the Barcelona race of 16 December 2026 are copied in (no real log is read): the
game's pit menu said "Repair Body (30s)" with 18.2 s of refuel, the app reckoned the stop at 50 s
standing with an assumed 32 s pit lane and said "Rejoin P4", the car stood 51.0 s and came out
P14; the pit lane cost about 29.7 s.
"""
import json
import sys
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from race_engineer import keys, stoptime  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.lmu_source import parse_menu_repair_text, parse_pit_estimate  # noqa: E402
from race_engineer.pitcalls import (PitCalls, gaps_now_words, next_stop, out_place_words,  # noqa: E402
                                    rejoin_point, to_entry)
from race_engineer.pitlog import session_stops  # noqa: E402
from race_engineer.rejoin import player_in_pit  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402

# The game's figures as the stop was set in the real race (the driver's screen: Refuel +18.2 s,
# Repair 30.0 s, Total est. +48.2 s; the web API's estimate the app read at the pit entry was 18.2 s
# and held no repair: whether the menu was set to repair at that moment is not known).
BARCELONA = {"game": "lmu", "damage": 3, "repair_set": True, "pit_repair_s": 0.0, "pit_menu_stop_s": 18.2457,
             "pit_menu_estimate": {"total": 18.2457, "fuel": 18.2457, "tires": 0.0}, "pit_menu_repair_s": 30.0}

# Laps 12 to 18 of that race: lap 15 the in-lap (no lap time from the game: timed from the clock
# left), 16 the out-lap with the stop in it.
RACE_LAPS = [
    {"lap": 12, "lap_time_s": 105.825, "clean": True, "pitted": False, "time_left_s": 7327.4},
    {"lap": 13, "lap_time_s": 106.169, "clean": True, "pitted": False, "time_left_s": 7221.2},
    {"lap": 14, "lap_time_s": 106.422, "clean": True, "pitted": False, "time_left_s": 7115.0},
    {"lap": 15, "lap_time_s": None, "clean": False, "pitted": True, "time_left_s": 7001.6},
    {"lap": 16, "lap_time_s": 181.136, "clean": False, "pitted": True, "time_left_s": 6820.5},
    {"lap": 17, "lap_time_s": 107.663, "clean": True, "pitted": False, "time_left_s": 6712.8},
    {"lap": 18, "lap_time_s": 107.673, "clean": True, "pitted": False, "time_left_s": 6605.2},
]
# The stop record of that race (lap 15), with the damage it repaired.
RACE_STOP = {"n": 1, "lap": 15, "in_s": 1716.6, "out_s": 1793.4, "lane_s": 76.8, "still_s": 51.0,
             "menu_still_s": 18.2457, "expected_s": 50, "repaired": True, "damage_before": 3}


def track_with_lane(d: Path, snap, loss=(29.7, 30.3), to_box=(12.0,)) -> Path:
    """A track file holding the pit lane measured at this (simulated) track, as an LMU track."""
    me = next(c for c in snap.cars if c.id == snap.player_id)
    f = stoptime.track_file(d, snap.track_name, "lmu")
    f.write_text(json.dumps({"name": snap.track_name, "outline": [[0, 0, 0]],
                             "pit_lane": {"by_class": {me.cls: {"loss_s": list(loss), "to_box_s": list(to_box)}}}}),
                 encoding="utf-8")
    return f


def lmu_race(extra, *, seed=1, lock="long", tracks=None, until=None, eng=None, each=None):
    """A simulated race read as Le Mans Ultimate with `extra` on every snapshot (the game's pit figures),
    a plan locked on lap 5. Runs until `until(state, snap, eng)` is true; returns (state, snap, eng, sim)."""
    sim = Simulator(race_minutes=40, seed=seed)
    d = tracks or Path(tempfile.mkdtemp())
    if tracks is None:
        track_with_lane(d, sim.snapshot())
    eng = eng or Engineer(log_dir=None, tracks_dir=d)
    while not sim.finished:
        sim.step(0.5)
        snap = sim.snapshot()
        snap.extra = {**snap.extra, **(each(snap) if each else extra)}
        st = eng.update(snap)
        sim.follow(eng.orders)
        if st["guide"] is None and st["player"]["lap"] >= 5:
            p = next((p for p in st["plans"] if p["key"] == lock), None)
            if p:
                eng.select_plan(p["id"])
        if until(st, snap, eng):
            return st, snap, eng, sim
    raise AssertionError("never got there")


def one_lap_out(st, snap, eng):
    ns = st["next_stop"]
    return ns.get("take") is not None and ns["laps_until"] is not None and ns["laps_until"] <= 1


class GameFiguresTests(unittest.TestCase):
    def test_the_menu_text_and_the_estimate(self):
        self.assertEqual(stoptime.menu_repair_text_s("Repair Body (30s)"), 30.0)
        self.assertEqual(stoptime.menu_repair_text_s("Repair All (75.5 s)"), 75.5)
        self.assertIsNone(stoptime.menu_repair_text_s("Do Not Repair"))
        menu = {"pitMenu": [{"name": "DAMAGE:", "currentSetting": 1,
                             "settings": [{"text": "Do Not Repair"}, {"text": "Repair Body (30s)"}]}]}
        self.assertEqual(parse_menu_repair_text(menu), {"s": 30.0})
        menu["pitMenu"][0]["currentSetting"] = 0
        self.assertEqual(parse_menu_repair_text(menu), {"s": 0.0})
        self.assertIsNone(parse_menu_repair_text({"pitMenu": []}))
        self.assertEqual(parse_pit_estimate({"total": 18.2457, "fuel": 18.2457, "ve": 0.0, "tires": 0.0}),
                         {"total": 18.2457, "fuel": 18.2457, "ve": 0.0, "tires": 0.0})

    def test_the_time_stood_still_holds_the_repair_once(self):
        # The estimate without the repair, the menu's text with it: 18.2 + 30 = 48.2.
        gs = stoptime.game_stop(BARCELONA)
        self.assertEqual((gs["base_s"], gs["repair_in_total_s"]), (18.2, 0.0))
        self.assertEqual(stoptime.game_repair_s(BARCELONA), (30.0, "menu"))
        # A total that already holds the repair (the driver's screen) is not counted twice.
        held = stoptime.game_stop({**BARCELONA, "pit_menu_estimate": {"total": 48.2, "fuel": 18.2, "tires": 0.0}})
        self.assertEqual((held["total_s"], held["base_s"]), (48.2, 18.2))
        part = stoptime.game_stop({"pit_menu_estimate": {"total": 48.2, "fuel": 18.2, "tires": 0.0, "damage": 30.0}})
        self.assertEqual(part["base_s"], 18.2)
        self.assertIsNone(stoptime.game_stop({}))

    def test_a_driver_swap_is_not_taken_for_the_repair(self):
        swap = {"pit_menu_repair_s": 30.0, "repair_set": True}
        # The swap on top of the refuel, the repair not in the total: 18.2 + 30 + 30 to stand.
        g = stoptime.game_stop({**swap, "pit_menu_estimate": {"total": 48.2, "fuel": 18.2, "tires": 0.0, "driverSwap": 30.0}})
        self.assertEqual((g["base_s"], g["repair_in_total_s"], g["swap_s"]), (48.2, 0.0, 30.0))
        # The total holding all three.
        h = stoptime.game_stop({**swap, "pit_menu_estimate": {"total": 78.2, "fuel": 18.2, "tires": 0.0, "driverSwap": 30.0}})
        self.assertEqual((h["base_s"], h["repair_in_total_s"]), (48.2, 30.0))
        # The game says the swap runs alongside the fuel: max(18.2, 30) + the repair 30 = 60 holds it.
        a = stoptime.game_stop({**swap, "swap_alongside": True,
                                "pit_menu_estimate": {"total": 60.0, "fuel": 18.2, "tires": 0.0, "driverSwap": 30.0}})
        self.assertEqual((a["base_s"], a["repair_in_total_s"]), (30.0, 30.0))
        # ... or on top: 48.2 is the swap and the fuel, the repair still to add.
        o = stoptime.game_stop({**swap, "swap_alongside": False,
                                "pit_menu_estimate": {"total": 48.2, "fuel": 18.2, "tires": 0.0, "driverSwap": 30.0}})
        self.assertEqual((o["base_s"], o["repair_in_total_s"]), (48.2, 0.0))

    def test_a_damage_part_of_0_with_the_menu_saying_30(self):
        # The estimate gives a damage part of 0 while the menu says "Repair Body (30s)": the repair is
        # the menu's (game_repair_s), and whether the total holds it is judged with that 30 s.
        left_out = {**BARCELONA, "pit_menu_estimate": {"total": 18.2457, "fuel": 18.2457, "tires": 0.0, "damage": 0.0}}
        self.assertEqual(stoptime.game_repair_s(left_out), (30.0, "menu"))
        gs = stoptime.game_stop(left_out)
        self.assertEqual((gs["base_s"], gs["repair_in_total_s"]), (18.2, 0.0))          # 18.2 + 30 to stand
        held = {**BARCELONA, "pit_menu_estimate": {"total": 48.2, "fuel": 18.2, "tires": 0.0, "damage": 0.0}}
        gs = stoptime.game_stop(held)
        self.assertEqual((gs["base_s"], gs["repair_in_total_s"]), (18.2, 30.0))         # not 48.2 + 30
        # Set not to repair: the menu's seconds are not taken.
        self.assertEqual(stoptime.game_stop({**held, "repair_set": False})["base_s"], 48.2)

    def test_a_total_above_its_parts_holds_the_repair_when_no_seconds_are_given(self):
        # Dents on the car, no repair seconds from the estimate or the menu's text, and a total 30 s
        # above its parts (the driver's screen: 18.2 + 30 = 48.2): the 30 s is the repair in the
        # total, not the app's 33 s for 3 dents on top of it (81.2 s stood).
        x = {"game": "lmu", "damage": 3, "repair_set": True, "pit_menu_repair_s": None,
             "pit_menu_estimate": {"total": 48.2, "fuel": 18.2, "tires": 0.0}}
        gs = stoptime.game_stop(x)
        self.assertEqual((gs["base_s"], gs["repair_in_total_s"]), (18.2, 30.0))
        self.assertEqual(stoptime.game_repair_s(x), (30.0, "total"))
        dmg = Engineer._damage_state(replace(Simulator(race_minutes=10, seed=1).snapshot(), extra=x))
        self.assertEqual((dmg["repair_s"], dmg["repair_from"]), (30.0, "game"))
        st, snap, eng, _ = lmu_race(x, until=one_lap_out)
        self.assertEqual(st["pit_times"]["game_stand_s"], 48.2)                       # not 81.2
        self.assertEqual(st["next_stop"]["take"]["stand_s"], 48.2)
        # No dents, the menu set not to repair, or a total within a second of its parts: none in it.
        for change in ({"damage": 0}, {"repair_set": False},
                       {"pit_menu_estimate": {"total": 18.9, "fuel": 18.2, "tires": 0.0}}):
            with self.subTest(change=change):
                self.assertEqual(stoptime.game_stop({**x, **change})["repair_in_total_s"], 0.0)
        # The Barcelona reading (18.2 s, its parts the same): nothing in it, the app's dent figure added.
        self.assertEqual(stoptime.game_stop({**x, "pit_menu_estimate": {"total": 18.2457, "fuel": 18.2457,
                                                                        "tires": 0.0}})["repair_in_total_s"], 0.0)

    def test_a_total_with_no_parts_is_not_given_the_repair_twice(self):
        held = stoptime.game_stop({"pit_menu_stop_s": 48.2, "pit_menu_repair_s": 30.0})
        self.assertEqual((held["base_s"], held["repair_in_total_s"]), (18.2, 30.0))     # 48.2 in all
        short = stoptime.game_stop({"pit_menu_stop_s": 18.2, "pit_menu_repair_s": 30.0})
        self.assertEqual((short["base_s"], short["repair_in_total_s"]), (18.2, 0.0))    # 18.2 + 30


class BarcelonaTests(unittest.TestCase):
    """The stop of the real race, worked out as the app works it out now."""

    def test_refuel_and_the_menu_repair_with_the_measured_lane(self):
        st, snap, eng, _ = lmu_race(BARCELONA, until=one_lap_out)
        self.assertEqual((st["damage"]["repair_s"], st["damage"]["repair_from"]), (30.0, "game"))
        pt = st["pit_times"]
        self.assertEqual((pt["pit_lane_loss_s"], pt["pit_lane_loss_source"]), (30.0, "measured"))
        self.assertEqual(pt["game_stand_s"], 48.2)
        take = st["next_stop"]["take"]
        self.assertEqual((take["stand_s"], take["stand_from"], take["est_stop_s"]), (48.2, "game", 78))
        self.assertIsNotNone(take["rejoin"]["place"])

    def test_the_repair_is_in_every_plan_the_stop_and_the_record(self):
        # The game's estimate held no repair (18.2 s) with the menu set to repair: the app adds the menu's
        # 30 s to the first stop of every plan, the stop counted down to and the time stood in the box,
        # and the stop record says the estimate left it out. The dents go once the crew has worked 10 s.
        t0 = {"t": None}
        seen = []

        def each(snap):
            me = next(c for c in snap.cars if c.id == snap.player_id)
            if me.in_pit and me.speed_kph < 3 and t0["t"] is None:
                t0["t"] = snap.elapsed_s
            done = t0["t"] is not None and snap.elapsed_s - t0["t"] >= 10.0
            return {**BARCELONA, "damage": 0 if done else 3, "pit_menu_repair_s": None if done else 30.0}

        def until(st, snap, eng):
            if one_lap_out(st, snap, eng) and not seen:
                seen.append([p["stops"][0] for p in st["plans"] if p["stops"]])
                seen.append(dict(st["next_stop"]["take"]))
            if st["pit_rejoin"] and st["pit_rejoin"]["phase"] == "standing":
                seen.append(st["pit_rejoin"])
            return bool(eng.pitstops.stops)

        st, snap, eng, _ = lmu_race(None, each=each, until=until)
        firsts, take, standing = seen[0], seen[1], seen[2:]
        self.assertTrue(firsts and all(s.get("repair_s") == 30 for s in firsts), firsts)
        self.assertEqual((take["stand_s"], take["est_stop_s"]), (48.2, 78))
        self.assertTrue(standing and {(r["stand_s"], r["repair_s"]) for r in standing} == {(48.2, 30.0)}, standing)
        stop = eng.pitstops.stops[0]
        self.assertEqual((stop["menu_repair_in_s"], stop["repair_s"], stop["repaired"]), (0.0, 30.0, True))
        self.assertIn("the pit menu's estimate (18 s) left out the repair (30 s)", stop["why"])

    def test_three_dents_and_the_game_saying_0_uses_the_learnt_repair(self):
        extra = {**BARCELONA, "pit_menu_repair_s": None}      # the menu gives no seconds; the estimate 0
        eng = Engineer(log_dir=None, tracks_dir=None)
        eng.repair_rates.learn("", None)                      # (nothing learnt from no figure)
        sim0 = Simulator(race_minutes=40, seed=1).snapshot()
        cls = next(c for c in sim0.cars if c.id == sim0.player_id).cls
        eng.repair_rates.learn(cls, stoptime.repair_rate(RACE_STOP["still_s"], RACE_STOP["menu_still_s"], 3))
        st, *_ = lmu_race(extra, until=one_lap_out, eng=eng)
        dmg = st["damage"]
        self.assertEqual((dmg["repair_s"], dmg["repair_from"], dmg["per_dent_from"]), (32.8, "estimate", "learnt"))
        self.assertEqual(st["pit_times"]["game_stand_s"], 51.0)
        self.assertEqual(st["next_stop"]["take"]["stand_s"], 51.0)
        # Nothing learnt: about 11 s a dent, shown as an estimate.
        st2, *_ = lmu_race(extra, until=one_lap_out)
        self.assertEqual((st2["damage"]["repair_s"], st2["damage"]["per_dent_from"]), (33.0, "assumed"))

    def test_the_repair_rate_is_learnt_from_the_saved_logs(self):
        self.assertEqual(stoptime.repair_rate(51.0, 18.2457, 3), 10.92)
        d = Path(tempfile.mkdtemp())
        (d / "circuit").mkdir()
        rows = [{"type": "session", "cls": "LMGT3", "game": "lmu"},
                {"lap": 6, "incident": {"damage_after": 3}},
                {"lap": 16, "stops": [{k: v for k, v in RACE_STOP.items() if k != "damage_before"}]}]
        (d / "circuit" / "20261216-193451.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
        self.assertEqual(stoptime.RepairRates(d, "lmu", background=False).rate("LMGT3"), (10.92, "learnt"))
        self.assertEqual(stoptime.RepairRates(d, "lmu", background=False).rate("Hypercar"), (11.0, "assumed"))
        # In the app the saved logs are read on a thread of their own, started when the class is
        # known: never in the update that asks for the figure (straight after a hit, in a race).
        rates = stoptime.RepairRates(d, "lmu")
        self.assertEqual(rates.rate("LMGT3"), (11.0, "assumed"))          # not read in the asking call
        rates.preload("LMGT3")
        for _ in range(200):
            if rates.rate("LMGT3")[1] == "learnt":
                break
            time.sleep(0.01)
        self.assertEqual(rates.rate("LMGT3"), (10.92, "learnt"))

    def test_tyres_chosen_in_the_box_are_not_learnt_as_repair(self):
        # The estimate at the pit entry is the energy alone (18.2 s); in the box the driver adds tyres
        # (+25 s). The figure the repair a dent point is learnt against is 43.2, not 18.2.
        stood = {"t0": None}
        seen = []

        def each(snap):
            me = next(c for c in snap.cars if c.id == snap.player_id)
            if me.in_pit and me.speed_kph < 3 and stood["t0"] is None:
                stood["t0"] = snap.elapsed_s
            tyres = stood["t0"] is not None and me.in_pit and snap.elapsed_s - stood["t0"] >= 2.0
            est = {"total": 43.2, "fuel": 18.2, "tires": 25.0} if tyres else {"total": 18.2, "fuel": 18.2, "tires": 0.0}
            return {**BARCELONA, "pit_menu_estimate": est, "pit_menu_stop_s": est["total"]}

        def until(st, snap, eng):
            if st["pit_rejoin"] and st["pit_rejoin"]["phase"] == "standing":
                seen.append(st["pit_rejoin"]["stand_s"])
            return bool(eng.pitstops.stops)

        st, snap, eng, _ = lmu_race(None, each=each, until=until)
        self.assertEqual(eng.pitstops.stops[0]["menu_base_s"], 43.2)
        self.assertEqual((seen[0], seen[-1]), (48.2, 73.2))               # tyres added at once



class PitLaneTests(unittest.TestCase):
    def test_the_pit_lane_loss_from_the_race_laps(self):
        got = stoptime.lane_loss(RACE_LAPS, 15, 51.0)
        self.assertEqual(got["in_lap_s"], 113.4)              # from the clock left: no lap time given
        self.assertEqual(got["before_s"], 106.169)
        self.assertEqual(got["after_s"], 107.668)
        self.assertAlmostEqual(got["loss_s"], 29.7, delta=0.05)
        # A lap spoiled by a full-course yellow or a hit is not used.
        self.assertIsNone(stoptime.lane_loss(RACE_LAPS, 15, 51.0, spoiled={16}))

    def test_kept_in_the_track_file_with_the_map(self):
        d = Path(tempfile.mkdtemp())
        f = stoptime.track_file(d, "Circuit de Barcelona", "lmu")
        f.write_text(json.dumps({"name": "Circuit de Barcelona", "outline": [[1, 2, 0.5]]}), encoding="utf-8")
        book = stoptime.LaneBook(f)
        self.assertIsNone(book.loss("LMGT3"))
        book.add_stop("LMGT3", 29.7, 11.5)
        book.add_entry(0.93, own=True)
        again = stoptime.LaneBook(f)
        self.assertEqual((again.loss("LMGT3"), again.to_box("LMGT3")), (29.7, 11.5))
        self.assertEqual(again.entry_frac(), (0.93, "measured"))
        self.assertEqual(json.loads(f.read_text(encoding="utf-8"))["outline"], [[1, 2, 0.5]])   # the map kept
        # The map saved again keeps the pit lane.
        stoptime.merge_write(f, {"outline": [[3, 4, 0.5]]})
        self.assertEqual(stoptime.LaneBook(f).loss("LMGT3"), 29.7)
        self.assertIsNone(stoptime.track_file(d, "Sim", "sim"))   # never for the simulator

    def test_every_list_is_kept_across_our_own_stop(self):
        # LaneBook is the one writer of the pit lane block: it loads, keeps and writes back every list,
        # the other cars' samples and lists a later version adds, so our next stop wipes nothing.
        d = Path(tempfile.mkdtemp())
        f = stoptime.track_file(d, "Circuit de Barcelona", "lmu")
        f.write_text(json.dumps({"outline": [[1, 2, 0.5]], "pit_lane": {
            "by_class": {"LMGT3": {"loss_s": [29.5], "to_box_s": [11.0],
                                   "results_s": [{"s": 30.1, "src": "ai", "file": "x"}],
                                   "future_s": [1, 2, 3]}},
            "entry_frac": [0.93], "version_note": "kept"}}), encoding="utf-8")
        book = stoptime.LaneBook(f)
        self.assertTrue(book.add_field("LMGT3", "field", 31.4, "online", save=False))
        self.assertTrue(book.dirty)
        self.assertTrue(book.add_field("LMGT3", "drive_through", 24.0, "ai", save=False))
        self.assertFalse(book.add_field("LMGT3", "field", 400.0, "ai"))          # not a pit lane
        self.assertFalse(book.add_field("LMGT3", "nonsense", 30.0, "ai"))
        book.add_stop("LMGT3", 29.9, 11.4)                                       # our own stop saves it all
        data = json.loads(f.read_text(encoding="utf-8"))["pit_lane"]
        cls = data["by_class"]["LMGT3"]
        self.assertEqual(cls["loss_s"], [29.5, 29.9])
        self.assertEqual(cls["field_s"], [{"s": 31.4, "src": "online"}])
        self.assertEqual(cls["drive_through_s"], [{"s": 24.0, "src": "ai"}])
        self.assertEqual(cls["results_s"], [{"s": 30.1, "src": "ai", "file": "x"}])
        self.assertEqual(cls["future_s"], [1, 2, 3])
        self.assertEqual(data["version_note"], "kept")
        self.assertEqual(data["entry_frac"], [0.93])
        again = stoptime.LaneBook(f)
        self.assertEqual(again.field_samples("LMGT3", "field"), [(31.4, "online")])
        self.assertEqual(again.loss("LMGT3"), 29.7)                              # own figures only, as before
        # The last FIELD_KEEP are kept; an unknown source is tagged so.
        for i in range(stoptime.FIELD_KEEP + 5):
            again.add_field("LMGT3", "field", 30.0 + i * 0.1, "someone", save=False)
        again.save_if_dirty()
        got = stoptime.LaneBook(f).field_samples("LMGT3", "field")
        self.assertEqual(len(got), stoptime.FIELD_KEEP)
        self.assertEqual(got[-1][1], "unknown")
        self.assertEqual(json.loads(f.read_text(encoding="utf-8"))["outline"], [[1, 2, 0.5]])   # the map kept

    def test_an_old_track_file_still_reads(self):
        d = Path(tempfile.mkdtemp())
        f = d / "old.json"
        f.write_text(json.dumps({"pit_lane": {"by_class": {"LMGT3": {"loss_s": [30.0, 30.4], "to_box_s": [12.0]}},
                                              "entry_frac": [0.95]}}), encoding="utf-8")
        book = stoptime.LaneBook(f)
        self.assertEqual((book.loss("LMGT3"), book.loss_from("LMGT3"), book.to_box("LMGT3")), (30.2, "measured", 12.0))
        self.assertEqual(book.field_samples("LMGT3", "field"), [])
        f.write_text(json.dumps({"pit_lane": "broken"}), encoding="utf-8")
        self.assertIsNone(stoptime.LaneBook(f).loss("LMGT3"))

    def test_one_bad_list_wipes_nothing(self):
        # One list that cannot be read (a hand edit, a later version's shape): kept as it was, and every
        # other class, the entries and the unknown keys are still written back by our own stop.
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "track.json"
            f.write_text(json.dumps({"outline": [[1, 2, 0.5]], "pit_lane": {
                "by_class": {"A": {"loss_s": [30.0]}, "B": {"loss_s": [31.0], "field_s": 5},
                             "C": {"to_box_s": [12.0], "field_s": [{"s": 30.5, "src": "ai"}]}, "D": "odd"},
                "entry_frac": [0.93], "note": "kept"}}), encoding="utf-8")
            book = stoptime.LaneBook(f)
            self.assertEqual((book.loss("A"), book.loss("B"), book.to_box("C")), (30.0, 31.0, 12.0))
            self.assertEqual(book.entry_frac(), (0.93, "measured"))
            book.add_stop("A", 30.4, 11.0)
            data = json.loads(f.read_text(encoding="utf-8"))
            lane = data["pit_lane"]
            self.assertEqual(lane["by_class"]["A"]["loss_s"], [30.0, 30.4])
            self.assertEqual(lane["by_class"]["B"], {"loss_s": [31.0], "field_s": 5})
            self.assertEqual(lane["by_class"]["C"]["field_s"], [{"s": 30.5, "src": "ai"}])
            self.assertEqual(lane["by_class"]["D"], "odd")
            self.assertEqual((lane["entry_frac"], lane["note"], data["outline"]), ([0.93], "kept", [[1, 2, 0.5]]))
            # A file that is not JSON at all (its map too): never written over.
            f.write_text("{not json", encoding="utf-8")
            book = stoptime.LaneBook(f)
            self.assertTrue(book.read_only)
            book.add_stop("A", 30.0, 11.0)
            self.assertEqual(f.read_text(encoding="utf-8"), "{not json")

    def test_a_messy_stop_is_not_kept(self):
        d = Path(tempfile.mkdtemp())
        book = stoptime.LaneBook(stoptime.track_file(d, "Circuit de Barcelona", "lmu"))
        # One stop so far: used, shown as one measurement.
        self.assertTrue(book.add_stop("LMGT3", 29.7, 12.0))
        self.assertEqual((book.loss("LMGT3"), book.loss_from("LMGT3")), (29.7, "measured once"))
        # A spin on the in-lap (+12 s) before a second clean stop: the smallest is used meanwhile.
        self.assertTrue(book.add_stop("LMGT3", 41.7, 12.0))
        self.assertEqual((book.loss("LMGT3"), book.loss_from("LMGT3")), (29.7, "measured once"))
        self.assertTrue(book.add_stop("LMGT3", 30.3, 11.0))
        self.assertEqual((book.loss("LMGT3"), book.loss_from("LMGT3")), (30.0, "measured"))
        # Two agree now: traffic on an out-lap (+6 s) is not kept.
        self.assertFalse(book.add_stop("LMGT3", 35.7, 12.0))
        self.assertEqual(book.by_class["LMGT3"]["loss_s"], [29.7, 41.7, 30.3])
        self.assertEqual(stoptime.LaneBook(book.path).loss("LMGT3"), 30.0)

    def test_a_spin_or_an_off_spoils_the_lap(self):
        eng = Engineer(log_dir=None)
        sim = Simulator(race_minutes=40, seed=1)
        for _ in range(400):
            sim.step(0.5)
        snap = sim.snapshot()
        me = next(c for c in snap.cars if c.id == snap.player_id)
        self.assertFalse(me.in_pit)
        snap = replace(snap, yellow_sectors=[False, False, False], extra={**snap.extra, "lap_invalid": False})
        self.assertFalse(eng._messy_now(snap, me))
        self.assertTrue(eng._messy_now(snap, replace(me, speed_kph=8.0)))                 # a spin: nearly stopped
        here = len(me.cur_sectors or ())
        ys = [i == here for i in range(3)]
        self.assertTrue(eng._messy_now(replace(snap, yellow_sectors=ys), me))           # a yellow where the car is
        self.assertFalse(eng._messy_now(replace(snap, yellow_sectors=[not y for y in ys]), me))
        # The lap-invalid flag set during the lap (it was clear): an off.
        self.assertTrue(eng._messy_now(replace(snap, extra={**snap.extra, "lap_invalid": True}), me))
        # Set from the start of a new lap (carried over the line): not counted.
        nxt = replace(me, laps=me.laps + 1)
        self.assertFalse(eng._messy_now(replace(snap, extra={**snap.extra, "lap_invalid": True}), nxt))
        self.assertFalse(eng._messy_now(snap, replace(me, speed_kph=8.0, in_pit=True)))   # the pit lane: no

    def test_two_writers_of_the_track_file_lose_nothing(self):
        d = Path(tempfile.mkdtemp())
        f = d / "track.json"

        def write(k):
            for i in range(25):
                stoptime.merge_write(f, {f"k{k}": i})

        threads = [threading.Thread(target=write, args=(k,)) for k in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(json.loads(f.read_text(encoding="utf-8")), {f"k{k}": 24 for k in range(6)})
        self.assertEqual([x.name for x in d.iterdir()], ["track.json"])        # no temporary file left

    def test_the_engineer_measures_the_lane_from_the_stop(self):
        d = Path(tempfile.mkdtemp())
        snap0 = Simulator(race_minutes=40, seed=1).snapshot()
        f = track_with_lane(d, snap0, loss=(), to_box=())
        st, snap, eng, sim = lmu_race({"game": "lmu"}, tracks=d,
                                      until=lambda st, snap, eng: bool(eng._lane_measured))
        me = next(c for c in snap.cars if c.id == snap.player_id)
        got = stoptime.LaneBook(f).loss(me.cls)
        self.assertIsNotNone(got)
        self.assertAlmostEqual(got, sim.lane_loss_s, delta=3.0)   # the simulator's own pit lane
        self.assertEqual(eng.pitstops.stops[0]["lane_loss_s"], got)


class FirstSeenInTheBoxTests(unittest.TestCase):
    """A stop the app first saw with the car already standing in its box (the pit log's "entry_seen"
    false: a saved race resumed, a tow, a reset to the pits). Its time in the lane and the time it
    stood run only from then, so the pit lane and the repair a dent takes are never learnt from it."""

    def test_no_pit_lane_from_it(self):
        from types import SimpleNamespace
        eng = Engineer(log_dir=None)
        eng.lanes = stoptime.LaneBook(None)
        eng.lap_log = [dict(r) for r in RACE_LAPS]
        eng.pitstops.stops.append(dict(RACE_STOP, box_at_s=1716.6, entry_seen=False))
        player = SimpleNamespace(laps=18, cls="LMGT3")
        eng._measure_lane(player)
        self.assertEqual((eng._lane_measured, eng.lanes.loss("LMGT3"), eng.lanes.to_box("LMGT3")), ({1}, None, None))
        self.assertNotIn("lane_loss_s", eng.pitstops.stops[0])
        # The same stop with its pit entry seen is measured, as before.
        eng.pitstops.stops.append(dict(RACE_STOP, n=2, box_at_s=1730.0, entry_seen=True))
        eng._measure_lane(player)
        self.assertAlmostEqual(eng.lanes.loss("LMGT3"), 29.7, delta=0.05)
        self.assertEqual(eng.lanes.to_box("LMGT3"), 13.4)

    def test_no_repair_rate_from_it(self):
        from types import SimpleNamespace
        rows = [{"lap": 16, "stops": [dict(RACE_STOP)]}]
        self.assertEqual(stoptime.log_repair_rates(rows), [10.92])
        rows[0]["stops"][0]["entry_seen"] = False
        self.assertEqual(stoptime.log_repair_rates(rows), [])                  # a saved log read back
        eng = Engineer(log_dir=None)
        snap, player = SimpleNamespace(extra={"game": "lmu"}), SimpleNamespace(cls="LMGT3")
        eng._learn_repair(snap, player, dict(RACE_STOP, menu_base_s=18.2457, entry_seen=False))
        self.assertEqual(eng.repair_rates.rate("LMGT3"), (11.0, "assumed"))    # live
        eng._learn_repair(snap, player, dict(RACE_STOP, menu_base_s=18.2457))
        self.assertEqual(eng.repair_rates.rate("LMGT3"), (10.92, "learnt"))


class WebApiTests(unittest.TestCase):
    def test_the_pit_lane_pass_reads_only_the_stop_figures(self):
        # In the pit lane the web API is read once a second for the pit menu and its estimate only;
        # the large garage screens keep their pace of the clock (every sixth 5 s pass).
        from unittest import mock
        from race_engineer import lmu_source
        api = lmu_source._WebApi(1)
        asked = []

        def urlopen(url, timeout=None):
            asked.append(url[len(api.base):])
            raise OSError("not here")

        def one_pass():
            asked.clear()
            api._closed = False
            api._wake.wait = lambda t=None: setattr(api, "_closed", True)
            with mock.patch.object(lmu_source.urllib.request, "urlopen", urlopen):
                api.run()
            return set(asked)

        full = one_pass()                                    # the first pass: everything
        self.assertIn("/rest/garage/UIScreen/TireManagement", full)
        api.set_fast(True)
        fast = one_pass()                                    # a second later, in the pit lane
        self.assertEqual(fast, set(api.FAST_PATHS))
        api._full_at -= api.CYCLE_S                          # 5 s on by the clock: a full pass (the second)
        again = one_pass()
        self.assertIn("/rest/garage/UIScreen/RepairAndRefuel", again)        # (until it answers)
        self.assertNotIn("/rest/garage/UIScreen/TireManagement", again)      # every sixth full pass


class InThePitTests(unittest.TestCase):
    def test_the_split_of_the_lane_at_the_box(self):
        # Standing: time since the entry + the lane after the box + what is left of the standing.
        got = player_in_pit(now_s=120.0, went_in_s=100.0, lane_s=30.0, stand_s=48.2, standing=True,
                            stood=(110.0, 120.0), to_box_s=10.0)
        self.assertEqual(got["phase"], "standing")
        self.assertAlmostEqual(got["cost_s"], 20 + 20 + 38.2, places=6)
        leaving = player_in_pit(now_s=170.0, went_in_s=100.0, lane_s=30.0, stand_s=48.2, standing=False,
                                stood=(110.0, 165.0), to_box_s=10.0)
        self.assertEqual(leaving["phase"], "leaving")
        self.assertAlmostEqual(leaving["cost_s"], 65 + 20, places=6)   # stood 55 s: longer than planned

    def test_a_repair_chosen_in_the_box_changes_the_rejoin_at_once(self):
        chosen = {"on": False}
        before = {"game": "lmu", "pit_menu_estimate": {"total": 18.2, "fuel": 18.2, "tires": 0.0}}
        after = {"game": "lmu", "damage": 3, "repair_set": True,
                 "pit_menu_estimate": {"total": 48.2, "fuel": 18.2, "tires": 0.0, "damage": 30.0}}
        seen = []

        def until(st, snap, eng):
            pr = st["pit_rejoin"]
            if pr and pr["phase"] == "standing":
                seen.append(pr)
                if not chosen["on"]:
                    chosen["on"] = True                          # the driver sets the repair now
                    return False
                return True
            return False

        lmu_race(None, each=lambda snap: after if chosen["on"] else before, until=until)
        first, then = seen[0], seen[1]
        self.assertEqual((first["stand_s"], first["stand_from"]), (18.2, "game"))
        self.assertEqual((then["stand_s"], then["stand_from"], then["repair_s"]), (48.2, "game", 30.0))
        self.assertAlmostEqual(then["t_s"] - first["t_s"], 30.0 - 0.5, delta=0.6)   # the next update, 0.5 s on
        # 30 s more in the box: cars that were coming out behind now come out ahead.
        self.assertGreater(then["place"], first["place"])

    def standing(self, each):
        """The rejoin worked out at each update standing in the box: (session time, stand_s, t_s, place)."""
        rows = []

        def until(st, snap, eng):
            pr = st["pit_rejoin"]
            if pr and pr["phase"] == "standing":
                rows.append((snap.elapsed_s, pr["stand_s"], pr["t_s"], pr["place"]))
            return bool(eng.pitstops.stops)

        lmu_race(None, each=each, until=until)
        self.assertGreater(len(rows), 20)
        return rows

    @staticmethod
    def stood_for():
        t0 = {"t": None}

        def stood(snap):
            me = next(c for c in snap.cars if c.id == snap.player_id)
            if me.in_pit and me.speed_kph < 3:
                if t0["t"] is None:
                    t0["t"] = snap.elapsed_s
                return snap.elapsed_s - t0["t"]
            return 0.0
        return stood

    def test_a_repair_counting_down_is_not_counted_twice(self):
        # iRacing's PitRepairLeft is the repair still to do: 60 s at the box, falling as it is done.
        stood = self.stood_for()
        rows = self.standing(lambda snap: {"game": "iracing", "repair_set": True,
                                           "pit_repair_s": max(0.0, 60.0 - stood(snap))})
        (t0, stand0, out0, _), (t1, stand1, out1, _) = rows[0], rows[-1]
        self.assertEqual(stand0, stand1)                                   # the stop has not got shorter
        self.assertAlmostEqual(out0 - out1, t1 - t0, delta=0.6)            # one second a second, not two

    def test_an_estimate_counting_down_is_not_counted_twice(self):
        # Le Mans Ultimate's energy part, if it falls as the energy goes in; and the dents gone (0)
        # once the repair is done, 10 s in: the repair stays counted.
        stood = self.stood_for()

        def each(snap):
            s = stood(snap)
            fuel = max(0.0, 18.2 - s)
            return {"game": "lmu", "damage": 3 if s < 10 else 0, "repair_set": True,
                    "pit_menu_estimate": {"total": fuel, "fuel": fuel, "tires": 0.0},
                    "pit_menu_repair_s": 30.0 if s < 10 else None}

        rows = self.standing(each)
        self.assertEqual({r[1] for r in rows}, {48.2})
        (t0, _, out0, _), (t1, _, out1, _) = rows[0], rows[-1]
        self.assertAlmostEqual(out0 - out1, t1 - t0, delta=0.6)

    def test_less_chosen_in_the_box_is_taken_off(self):
        # A fall faster than the clock is the menu set to do less (a smaller fill): taken at once.
        stood = self.stood_for()

        def each(snap):
            fuel = 18.2 if stood(snap) < 10 else 8.2
            return {"game": "lmu", "pit_menu_estimate": {"total": fuel, "fuel": fuel, "tires": 0.0}}

        rows = self.standing(each)
        self.assertEqual((rows[0][1], rows[-1][1]), (18.2, 8.2))


def call_state(frac, place, *, lap=10, entry=0.95, in_pit=False, pit_rejoin=None, classes=("LMGT3",), t=100.0):
    """A state for the pit calls: the stop at the end of lap 10, the pit entry at `entry`."""
    stop = {"lap": 10, "in_laps": 1.0, "add_l": 40.0, "energy_to_pct": None, "new_tyres": False, "est_stop_s": 78,
            "rejoin": {"place": place, "class_place": place - 1, "t_s": 80.0}}
    plan = {"id": "A", "key": "long", "name": "Run long", "stop_count": 1, "tyre_risk": False, "stops": [stop]}
    cars = [{"id": 1, "frac": frac, "cls": classes[0]}] + [{"id": i + 2, "frac": 0.5, "cls": c}
                                                            for i, c in enumerate(classes)]
    state = {"session": {"elapsed_s": t, "finished": False}, "player": {"id": 1, "lap": lap, "in_pit": in_pit},
             "cars": cars, "plans": [plan], "call": {"recommended": "A"}, "guide": None, "tyres": None,
             "pit_times": {"entry_frac": entry}, "pit_rejoin": pit_rejoin}
    state["next_stop"] = next_stop(state)
    return state


class RejoinCallTests(unittest.TestCase):
    def run_calls(self, steps, calls=None, heard=lambda words: True):
        """Each step 4 s of updates; each call handed over is "heard" (the voice starts it) unless
        `heard(words)` says it was dropped. A step may say the voice is busy ("busy": True)."""
        calls, out, t = calls or PitCalls(), [], 100.0
        for kw in steps:
            kw = dict(kw)
            busy = kw.pop("busy", False)
            for _ in range(8):
                t += 0.5
                got = calls.update(call_state(t=t, **kw), voice_free=not busy)
                for c in got:
                    calls.voice_event(c.cid, "playing" if heard(str(c)) else "dropped")
                out += got
        return out, calls

    def test_the_points(self):
        self.assertEqual(to_entry(10, 10, 0.1, 0.95), 0.85)
        self.assertEqual(to_entry(10, 10, 0.9, 0.3), 0.4)        # a pit entry just after the line
        self.assertEqual(rejoin_point(0.85, 0, 0.95), "one lap")
        self.assertEqual(rejoin_point(0.45, 0, 0.95), "half a lap")
        self.assertIsNone(rejoin_point(0.2, 0, 0.95))            # too late: not said
        self.assertIsNone(rejoin_point(0.97, 1, 0.95))           # the lap before: after the box call instead
        self.assertEqual(rejoin_point(0.9, 1, 0.6), "one lap")   # an early pit entry: on the lap before
        self.assertEqual(rejoin_point(0.63, 0, 0.8), "one lap")  # a late one: straight after the box call
        self.assertIsNone(rejoin_point(0.55, 0, 0.8))

    def test_the_box_call_says_no_place_the_rejoin_follows_it(self):
        said, _ = self.run_calls([{"frac": 0.05, "place": 6}])
        self.assertEqual(said[:2], ["Box this lap. Fuel, 40 litres. Keep These Tyres.", "Rejoin P6."])
        self.assertTrue(said[1].urgent)
        self.assertEqual(said[1].stale_s, 3.0)                    # dropped rather than said late

    def test_one_lap_and_half_a_lap_each_say_the_place_of_that_moment(self):
        # One lap before the pit entry: P6; a car passes; half a lap before: P7.
        said, _ = self.run_calls([{"frac": 0.05, "place": 6}, {"frac": 0.47, "place": 7}])
        self.assertEqual([w for w in said if w.startswith("Rejoin")], ["Rejoin P6.", "Rejoin P7."])
        # More than one class: the class place.
        said, _ = self.run_calls([{"frac": 0.05, "place": 6, "classes": ("LMGT3", "Hypercar")},
                                  {"frac": 0.47, "place": 7, "classes": ("LMGT3", "Hypercar")}])
        self.assertIn("Rejoin P5 in class.", said)
        self.assertIn("Rejoin P6 in class.", said)

    def test_the_rejoin_waits_for_the_voice_and_says_the_place_then(self):
        # The voice is busy as the one-lap point comes (P6); a car passes (P8); then it is free.
        said, _ = self.run_calls([{"frac": 0.03, "place": 6, "busy": True}, {"frac": 0.05, "place": 6, "busy": True},
                                  {"frac": 0.08, "place": 8}])
        self.assertEqual([w for w in said if w.startswith("Rejoin")], ["Rejoin P8."])
        # Busy until the point has gone by: dropped, never said late.
        said, _ = self.run_calls([{"frac": 0.03, "place": 6, "busy": True}, {"frac": 0.05, "place": 6, "busy": True},
                                  {"frac": 0.3, "place": 8}])
        self.assertEqual([w for w in said if w.startswith("Rejoin")], [])

    def test_an_early_pit_entry_gets_its_own_one_lap_call(self):
        said, _ = self.run_calls([{"frac": 0.75, "place": 9, "lap": 9, "entry": 0.6}])
        self.assertEqual([w for w in said if w.startswith("Rejoin")], ["Rejoin P9."])

    def test_not_said_late(self):
        said, _ = self.run_calls([{"frac": 0.05, "place": 6}, {"frac": 0.8, "place": 7}])
        self.assertNotIn("Rejoin P7.", said)                      # half a lap went by: not said then

    def in_box(self, calls, place):
        pit = {"place": place, "class_place": place, "phase": "standing", "t_s": 40.0}
        return self.run_calls([{"frac": 0.0, "place": 4, "lap": 11, "in_pit": True,
                                "pit_rejoin": dict(pit, phase="to the box")},
                               {"frac": 0.0, "place": 4, "lap": 11, "in_pit": True, "pit_rejoin": pit},
                               {"frac": 0.0, "place": 4, "lap": 11, "in_pit": True,
                                "pit_rejoin": dict(pit, place=place - 1, phase="leaving")}], calls)[0]

    def test_out_p14_from_the_box(self):
        said, calls = self.run_calls([{"frac": 0.05, "place": 4}])
        self.assertIn("Rejoin P4.", said)
        out = self.in_box(calls, 14)
        self.assertEqual(out, ["Out P14."])                       # once; moved 1 place since: not again
        self.assertTrue(out[0].urgent)
        self.assertEqual(out_place_words({"place": 14, "class_place": 5}, True), "Out P5 in class.")

    def test_out_follows_what_was_heard_not_a_call_dropped_unsaid(self):
        # "Rejoin P4." heard; "Rejoin P14." handed to the voice and dropped (stale): the driver
        # still has P4 in mind, so "Out P14." from the box.
        said, calls = self.run_calls([{"frac": 0.05, "place": 4}, {"frac": 0.47, "place": 14}],
                                     heard=lambda w: w != "Rejoin P14.")
        self.assertIn("Rejoin P14.", said)
        self.assertEqual(self.in_box(calls, 14), ["Out P14."])
        # Heard, it needs no correction.
        said, calls = self.run_calls([{"frac": 0.05, "place": 4}, {"frac": 0.47, "place": 14}])
        self.assertEqual(self.in_box(calls, 14), [])

    def test_no_out_call_when_the_place_holds(self):
        said, calls = self.run_calls([{"frac": 0.05, "place": 4}])
        out, _ = self.run_calls([{"frac": 0.0, "place": 4, "lap": 11, "in_pit": True,
                                  "pit_rejoin": {"place": 5, "class_place": 5, "phase": "standing"}}], calls)
        self.assertEqual(out, [])


class GapsKeyTests(unittest.TestCase):
    def test_the_words(self):
        ahead, behind = {"number": "7", "gap_s": 0.84, "laps_apart": 0}, {"number": "9", "gap_s": 2.26, "laps_apart": 0}
        self.assertEqual(gaps_now_words({"ahead": ahead, "behind": behind}),
                         "Gap ahead 0.8 seconds, car 7. Gap behind 2.3 seconds.")
        self.assertEqual(gaps_now_words({"ahead": None, "behind": behind}), "Leading. Gap behind 2.3.")
        self.assertEqual(gaps_now_words({"ahead": ahead, "behind": None}), "Gap ahead 0.8 seconds, car 7. Nobody behind.")
        self.assertEqual(gaps_now_words({"ahead": dict(ahead, gap_s=130.0, laps_apart=1), "behind": behind}),
                         "Car 7, a lap ahead. Gap behind 2.3 seconds.")
        self.assertEqual(gaps_now_words({"ahead": None, "behind": None}, True), "Leading in class. Nobody behind in class.")
        self.assertEqual(gaps_now_words({"ahead": ahead, "behind": None}, True),
                         "Gap ahead 0.8 seconds, car 7. Nobody behind in class.")
        self.assertEqual(gaps_now_words({"ahead": dict(ahead, gap_s=None), "behind": None}),
                         "Gap ahead not known, car 7. Nobody behind.")

    def app(self):
        from race_engineer.server import App
        from race_engineer.strategist import Strategist
        d = Path(tempfile.mkdtemp())
        app = App(lambda: Simulator(race_minutes=20, speed=1000), log_dir=str(d), use_claude=False,
                  strategist=Strategist(enabled=False), settings_path=d / "settings.json")
        self.addCleanup(app.radio_log.close)
        return app

    def test_the_key_says_the_live_gaps_at_once(self):
        app = self.app()
        self.assertEqual(app.key_action("gaps"), (False, "No data yet."))
        multi, checked = None, 0
        for i in range(600):
            st = app.engineer.update(app.source.poll())
            multi = len({c["cls"] for c in st["cars"]}) > 1
            if i in (300, 450, 599) and not st["player"]["in_pit"]:
                done, words = app.key_action("gaps")
                self.assertTrue(done)
                # Worked out from the figures of this very update.
                self.assertEqual(words, gaps_now_words(st["rivals"], multi))
                checked += 1
        self.assertTrue(multi)                                   # the demo race has classes
        self.assertGreaterEqual(checked, 2)
        self.assertIn("Gaps now", keys.ACTIONS.values())

    def test_below_the_pit_calls_above_the_info_calls(self):
        from race_engineer import voice
        app = self.app()
        got = []
        app._say = lambda words, **kw: got.append((str(words), kw))
        app.engineer.update(app.source.poll())
        app.key_action("gaps")
        kw = got[-1][1]
        self.assertEqual((kw["priority"], kw["urgent"], kw["stale_s"]), (voice.TRAFFIC, False, voice.LIVE_STALE_S))

    def test_old_gaps_are_never_said(self):
        app = self.app()
        app.engineer.update(app.source.poll())
        app.engineer.car_seen_at -= 5.0                       # no update with the car for 5 s
        self.assertEqual(app.key_action("gaps"), (False, "No data yet."))

    def test_in_the_pit_lane_it_says_where_the_car_comes_out(self):
        app = self.app()
        st = app.engineer.update(app.source.poll())
        multi = len({c["cls"] for c in st["cars"]}) > 1
        st["player"]["in_pit"] = True
        st["pit_rejoin"] = {"place": 7, "class_place": 6, "phase": "standing", "t_s": 30.0}
        self.assertEqual(app.key_action("gaps"), (True, "In the pits. Out P6 in class." if multi else "In the pits. Out P7."))
        st["pit_rejoin"] = None
        self.assertEqual(app.key_action("gaps")[1], "In the pits. Gaps not known until the pit exit.")

    def test_outside_a_race_the_gaps_are_best_laps(self):
        # Practice, qualifying, warm-up: the places are by best lap, and so are the gaps (engineer._best_gap),
        # whether that car or the player's is in the pits.
        best = lambda num, gap: {"number": num, "gap_s": gap, "laps_apart": 0, "in_pit": True, "gap_from": "best_lap"}
        self.assertEqual(gaps_now_words({"ahead": best("3", 0.438), "behind": best("4", None)}),
                         "Gap ahead 0.4 seconds on best lap, car 3. Gap behind on best lap not known.")
        self.assertEqual(gaps_now_words({"ahead": None, "behind": best("4", 0.512)}), "Leading. Gap behind 0.5 on best lap.")
        self.assertEqual(gaps_now_words({"ahead": best("3", 1.25), "behind": None}, True),
                         "Gap ahead 1.3 seconds on best lap, car 3. Nobody behind in class.")
        app = self.app()
        self.addCleanup(app.close)
        st = app.engineer.update(app.source.poll())
        st["player"]["in_pit"] = True
        st["session"]["race"] = False
        app.engineer._rivals = {"ahead": best("3", 0.438), "behind": None}
        self.assertEqual(app.key_action("gaps")[1], "Gap ahead 0.4 seconds on best lap, car 3. Nobody behind in class.")


def damaged_race(seed, exact=True):
    """A simulated race whose stops take what the app's sums say (exact_pits), the player spinning on
    lap 3 (3 dents, a repair), a plan locked on lap 5; through the stop with the calls running (each
    call heard as it is handed over). Returns (calls said, the stop record, the place and class place
    on leaving the pit lane, the engineer)."""
    sim = Simulator(race_minutes=40, seed=seed, exact_pits=exact, player_spins=[3])
    eng, calls = Engineer(log_dir=None), PitCalls()
    said, was_in = [], False
    while not sim.finished:
        sim.step(0.25)
        snap = sim.snapshot()
        st = eng.update(snap)
        sim.follow(eng.orders)
        if st["guide"] is None and st["player"]["lap"] >= 5 and not eng.pitstops.stops:
            p = next((p for p in st["plans"] if p["key"] == "long"), None)
            if p:
                eng.select_plan(p["id"])
        got = calls.update(st)
        for c in got:
            calls.voice_event(c.cid, "playing")
        said += [str(c) for c in got]
        me = next(c for c in snap.cars if c.id == snap.player_id)
        if was_in and not me.in_pit:
            return said, eng.pitstops.stops[-1], (me.place, st["player"]["class_place"]), eng
        was_in = me.in_pit
    raise AssertionError("no stop")


class EndToEndTests(unittest.TestCase):
    def test_damaged_the_half_lap_rejoin_is_where_the_car_comes_out(self):
        for seed in (1, 2):
            said, stop, out, eng = damaged_race(seed)
            self.assertEqual(stop["damage_before"], 3, seed)
            self.assertTrue(stop["repaired"], seed)
            half = next(p for p in stop["predicted"] if p["at"] == "half a lap")
            self.assertTrue(any(w.startswith("Rejoin P") for w in said), said)
            self.assertLessEqual(abs(half["place"] - out[0]), 1, (seed, stop["predicted"], out))
            self.assertLessEqual(abs(half["class_place"] - out[1]), 1, (seed, stop["predicted"], out))
            # The stop record: predicted at each point against the actual exit place.
            self.assertEqual([p["at"] for p in stop["predicted"]],
                             ["one lap", "half a lap", "pit entry", "stopped", "leaving"])
            self.assertEqual((stop["out_place"], stop["out_class_place"]), out)
            self.assertTrue(stop["estimates"] == [] or stop["estimates"][0]["at_s"] == 0.0)
            # The radio log gets the same moments.
            whats = {e["what"] for e in eng.pit_events}
            self.assertLessEqual({"rejoin", "exit"}, whats)
            # Each with the stop's number, and each prediction with the plan and whether it was locked.
            self.assertTrue(all(e.get("stop") == 1 for e in eng.pit_events if e["what"] in ("rejoin", "exit")))
            self.assertTrue(all(p["plan"] == "Run long" and p["locked"] for p in stop["predicted"]), stop["predicted"])
            # And the review page's rows have them (the lap log as written: the in-lap and out-lap pitted).
            rows = [{"lap": stop["lap"], "pitted": True}, {"lap": stop["lap"] + 1, "pitted": True, "stops": [stop]}]
            got = session_stops(rows)[0]
            self.assertEqual((got["predicted"], got["out_place"]), (stop["predicted"], out[0]))


    def test_a_stop_that_takes_longer_than_said_gets_out_p(self):
        # The simulator's own stop times (not the app's sums): where the place said before the stop
        # and the place worked out in the box are 2 or more apart, "Out P_" corrects it.
        moved = 0
        for seed in (1, 2, 3, 4):
            said, stop, out, eng = damaged_race(seed, exact=False)
            # ("Rejoin P7 ...", or "Rejoin about P7 ..." while the pit lane's loss is only assumed.)
            heard = [int(w.split("P")[1].split()[0].rstrip(".")) for w in said if w.startswith(("Rejoin P", "Rejoin about P"))]
            box = [p["class_place"] for p in stop["predicted"] if p["at"] in ("stopped", "leaving")]
            if heard and any(abs(b - heard[-1]) >= 2 for b in box):
                moved += 1
                self.assertTrue(any(w.startswith(("Out P", "Out about P")) for w in said), (seed, said, stop["predicted"]))
        self.assertGreaterEqual(moved, 1)


if __name__ == "__main__":
    unittest.main()
