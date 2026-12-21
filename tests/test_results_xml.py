"""Le Mans Ultimate's results file (results_xml.py): finding the folder, reading it safely, matching the
race, the stops in it, the check of the live verdicts, and the pending list.

MADE-UP data only: tests/fixtures/results_*.xml come from tools/make_results_fixtures.py (an invented
track, invented cars, "Driver NN" and "Team NN"); the hostile and cut-short files are made-up strings.
Nothing here reads the game's folder, the registry or the repo's logs."""
import copy
import json
import os
import random
import re
import shutil
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer import results_xml as rx

FIX = Path(__file__).resolve().parent / "fixtures"
RACE = FIX / "results_race.xml"
HIDDEN = FIX / "results_online_hidden.xml"
LAPS = json.loads((FIX / "results_race_laps.json").read_text(encoding="utf-8"))
START = LAPS["session_start"]
LAPS_TOTAL = sum(t for _, t in LAPS["laps"])


def parsed(path=RACE, data=None):
    return rx.parse(rx.parse_bytes(data if data is not None else path.read_bytes()))


def no_time(data, num, p):
    """The fixture with one lap's time written as the game writes a missing one ("--.----")."""
    return re.sub(rb'(<Lap num="%d" p="%d"[^>]*>)[0-9.]+(</Lap>)' % (num, p), rb"\1--.----\2", data, count=1)


def zero_wear(data, nums, p):
    """The fixture with the wear of some laps written as all four 0.000 (not recorded)."""
    for n in nums:
        data = re.sub(rb'(<Lap num="%d" p="%d"[^>]*?)twfl="[^"]*" twfr="[^"]*" twrl="[^"]*" twrr="[^"]*"' % (n, p),
                      rb'\1twfl="0.000" twfr="0.000" twrl="0.000" twrr="0.000"', data, count=1)
    return data


def online(data):
    """The hidden-fuel fixture as real online files are: every car isPlayer 1, the humans PlayerControl."""
    data = data.replace(b"<isPlayer>0</isPlayer>", b"<isPlayer>1</isPlayer>")
    return data.replace(b">AIControl<", b">PlayerControl,Clutch<", 1)          # car #8: another human


def stops_of(ex, number):
    return next(c for c in ex["cars"] if c["number"] == number)["stops"]


def entry(**more):
    e = {"stamp": "20261209-121000", "track": "Made-up Raceway", "class": "Hyper", "session_start": START,
         "laps": [list(x) for x in LAPS["laps"]]}
    e.update(more)
    return e


def live_stops():
    """The race's stops as the live app recorded them (stopwatch.py), some guesses right, some wrong."""
    def stop(car, number, cls, lap, stand, verdict, **more):
        return {"type": "stop", "car": car, "number": number, "cls": cls, "n": 1, "lap": lap, "stand_s": stand,
                "own": more.pop("own", False), "drive_through": False, "partial": False,
                "compound_after": more.pop("compound_after", None), "verdict": verdict, **more}
    v = lambda **k: {"status": "final", "kind": "service", "tyres": None, "tyres_how": None, "side": None,   # noqa: E731
                     "fuel": None, "fuel_how": None, "repair": None, "swap": None, "penalty": None, **k}
    return [
        stop(10, "7", "Hyper", 6, 33.0, v(tyres=4, tyres_how="seen", fuel=0.5, fuel_how="seen"), own=True,
             compound_after="Medium"),
        stop(11, "8", "Hyper", 7, 31.0, v(tyres=4, tyres_how="guess", fuel=0.6, fuel_how="seen")),   # wrong
        stop(12, "50", "GT3", 6, 36.0, v(tyres=2, tyres_how="guess", side="front", fuel=0.45, fuel_how="seen")),
        stop(13, "51", "GT3", 8, 45.0, v(tyres=4, tyres_how="strong", fuel=0.6, fuel_how="seen", swap="seen")),
        stop(14, "52", "GT3", 5, 10.0, v(kind="penalty", tyres=0, tyres_how="strong",
                                         penalty={"how": "seen", "kind": "stop-go", "s": 10.0})),
        stop(15, "53", "GT3", 7, 52.0, v(tyres=4, tyres_how="seen", fuel=0.5, fuel_how="seen"),
             compound_after="Soft"),
        stop(15, "53", "GT3", 12, 30.0, v(tyres=0, tyres_how="guess", fuel=0.3, fuel_how="seen")),  # not in the file
    ]


class Reading(unittest.TestCase):
    def test_the_games_own_dtd_is_allowed_and_names_are_dropped(self):
        p = parsed()
        self.assertEqual(p["venue"], "Made-up Raceway")
        self.assertEqual(p["session_start"], START)
        self.assertEqual(len(p["cars"]), 6)
        text = json.dumps(p)
        for word in ("Driver 0", "Driver 1", "Team 0", "made-up chat", "Made-up Server"):
            self.assertNotIn(word, text)

    def test_chat_and_scoring_lines_are_dropped_as_read(self):
        root = rx.parse_bytes(RACE.read_bytes())
        tags = {e.tag for e in root.iter()}
        self.assertNotIn("ChatMessage", tags)
        self.assertNotIn("Score", tags)

    def test_an_outside_entity_is_refused(self):
        bad = (b'<?xml version="1.0"?>\n<!DOCTYPE rF [<!ENTITY x SYSTEM "file:///c:/windows/win.ini">]>\n'
               b'<rFactorXML><RaceResults><Race>&x;</Race></RaceResults></rFactorXML>')
        with self.assertRaises(rx.Refused):
            rx.parse_bytes(bad)

    def test_an_extra_entity_beside_rfactors_own_is_refused(self):
        bad = RACE.read_bytes().replace(b'<!ENTITY rFEnt "rFactor Entity">',
                                        b'<!ENTITY rFEnt "rFactor Entity">\r\n<!ENTITY lol "lol">', 1)
        with self.assertRaises(rx.Refused):
            rx.parse_bytes(bad)

    def test_a_dtd_later_in_the_file_is_refused(self):
        bad = RACE.read_bytes().replace(b"<Race>", b"<Race><!DOCTYPE x>", 1)
        with self.assertRaises(rx.Refused):
            rx.parse_bytes(bad)

    def test_the_parser_itself_refuses_a_dtd(self):
        # The second guard: even past the byte check, expat's handlers refuse any DTD or entity.
        with self.assertRaises(rx.Refused):
            rx._safe_tree(b'<!DOCTYPE a [<!ENTITY b "c">]><a>&b;</a>')

    def test_a_file_cut_short_is_not_ready(self):
        data = RACE.read_bytes()
        with self.assertRaises(rx.NotReady):
            rx.parse_bytes(data[: len(data) // 2])
        with self.assertRaises(rx.NotReady):
            rx.parse_bytes(data.replace(b"</Race>", b"", 1))           # malformed, end tag still there

    def test_junk_after_the_last_tag_is_cut_off(self):
        p = rx.parse(rx.parse_bytes(RACE.read_bytes() + b",\r\n"))
        self.assertEqual(len(p["cars"]), 6)

    def test_too_big_and_still_being_written(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "2026_12_09_12_30_00-11R1.xml"
            shutil.copyfile(RACE, f)
            with self.assertRaises(rx.NotReady):
                rx.read_results(f, now=f.stat().st_mtime + 1.0)        # changed a moment ago
            self.assertEqual(len(rx.parse(rx.read_results(f, now=f.stat().st_mtime + 10.0))["cars"]), 6)
            old = rx.MAX_BYTES
            rx.MAX_BYTES = 1000
            try:
                with self.assertRaises(rx.Refused):
                    rx.read_results(f, now=f.stat().st_mtime + 10.0)
            finally:
                rx.MAX_BYTES = old

    def test_a_practice_file_is_not_a_race(self):
        with self.assertRaises(rx.NotReady):
            rx.parse(rx.parse_bytes(b"<rFactorXML><RaceResults><Practice1/></RaceResults></rFactorXML>"))


class Matching(unittest.TestCase):
    def test_the_players_laps_pick_the_file_and_the_car(self):
        m = rx.match(parsed(), entry())
        self.assertIsNotNone(m)
        self.assertEqual(parsed()["cars"][m["car"]]["number"], "7")
        self.assertEqual(m["share"], 1.0)
        self.assertEqual(m["start_gap_s"], 0)

    def test_an_old_log_with_no_new_fields_still_matches(self):
        m = rx.match(parsed(), {"track": None, "session_start": None, "laps": LAPS["laps"]})
        self.assertIsNotNone(m)
        self.assertIsNone(m["start_gap_s"])

    def test_another_race_is_not_matched(self):
        other = [[n, t + 0.37] for n, t in LAPS["laps"]]
        self.assertIsNone(rx.match(parsed(), entry(laps=other)))

    def test_another_track_is_not_matched(self):
        self.assertIsNone(rx.match(parsed(), entry(track="Somewhere Else")))
        self.assertIsNotNone(rx.match(parsed(), entry(track="Made-up Raceway Grand Prix")))   # the course name

    def test_too_few_laps_is_no_match(self):
        self.assertIsNone(rx.match(parsed(), entry(laps=LAPS["laps"][:2])))
        self.assertIsNone(rx.match(parsed(), entry(laps=LAPS["laps"][:rx.MIN_LAPS - 1])))
        self.assertIsNotNone(rx.match(parsed(), entry(laps=LAPS["laps"][:rx.MIN_LAPS])))

    def test_a_long_race_in_a_tight_band_matches_by_lap_number(self):
        # 20 cars of one model, 180 laps each, every lap within one second: another car has nearly
        # every logged time somewhere in its race, but not on the same lap.
        rnd = random.Random(7)
        cars = []
        for i in range(20):
            laps = [{"n": n, "t": round(100.0 + rnd.random(), 3), "t_from_et": False} for n in range(1, 181)]
            cars.append({"i": i, "laps": laps})
        p = {"venue": "Made-up Raceway", "course": None, "session_start": START, "cars": cars}
        mine = [[lap["n"], lap["t"]] for lap in cars[5]["laps"]]
        m = rx.match(p, entry(laps=mine))
        self.assertIsNotNone(m)
        self.assertEqual((m["car"], m["share"]), (5, 1.0))
        self.assertLessEqual(m["next_share"], 0.1)
        # The live log's lap numbers one off the file's: one offset for the car, still found.
        m = rx.match(p, entry(laps=[[n + 1, t] for n, t in mine]))
        self.assertEqual((m["car"], m["share"]), (5, 1.0))
        # Two off: not the same laps.
        self.assertIsNone(rx.match(p, entry(laps=[[n + 2, t] for n, t in mine])))

    def test_a_time_worked_out_from_the_next_lap_is_never_matched(self):
        p = parsed(data=no_time(RACE.read_bytes(), 3, 1))
        lap3 = next(lap for lap in p["cars"][0]["laps"] if lap["n"] == 3)
        self.assertTrue(lap3["t_from_et"])
        m = rx.match(p, entry())
        self.assertEqual(m["share"], round(13 / 14, 3))


class Extraction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ex = rx.extract(parsed())
        cls.hidden = rx.extract(parsed(HIDDEN))

    def test_box_before_the_line(self):
        s = stops_of(self.ex, "7")[0]
        self.assertEqual(s["lap"], 6)
        self.assertAlmostEqual(s["loss_s"], 59.0, delta=1.0)     # lane 26 + stand 33
        self.assertEqual(s["tyres"], 4)
        self.assertAlmostEqual(s["fill"], 0.5, delta=0.03)
        self.assertFalse(s["fcy"])

    def test_box_after_the_line(self):
        s = stops_of(self.ex, "8")[0]
        self.assertEqual(s["lap"], 7)
        self.assertAlmostEqual(s["loss_s"], 57.0, delta=1.0)     # lane 26 + stand 31, the stand in the out-lap
        self.assertEqual(s["tyres"], 0)
        self.assertGreater(s["fill"], 0.5)

    def test_a_partial_tyre_change(self):
        s = stops_of(self.ex, "50")[0]
        self.assertEqual(s["tyres"], 2)
        self.assertEqual(s["side"], "front")
        self.assertEqual(s["changed"], [True, True, False, False])

    def test_a_driver_swap(self):
        self.assertTrue(stops_of(self.ex, "51")[0]["swap"])
        self.assertFalse(stops_of(self.ex, "50")[0]["swap"])

    def test_a_penalty_served(self):
        s = stops_of(self.ex, "52")[0]
        self.assertEqual(s["penalty"], {"kind": "stop-go", "s": 10.0})
        self.assertEqual(s["tyres"], 0)
        self.assertLess(s["fill"], rx.NO_FILL)

    def test_a_change_of_compound_and_the_contact_before_it(self):
        s = stops_of(self.ex, "53")[0]
        self.assertEqual((s["compound_before"], s["compound_after"]), ("Medium", "Soft"))
        self.assertEqual(s["contacts"], 1)

    def test_the_field_slow_yellow_is_found_and_its_stops_are_kept_out(self):
        self.assertEqual(len(self.ex["yellows"]), 1)
        self.assertTrue(stops_of(self.ex, "8")[1]["fcy"])
        sm = rx.samples(self.ex, None, True)
        laps = [x["lap"] for x in sm["Hyper"]["loss"]]
        self.assertNotIn(11, laps)
        self.assertIn(7, laps)

    def test_hidden_fuel_leaves_compounds_only(self):
        for c in self.hidden["cars"]:
            for s in c["stops"]:
                self.assertIsNone(s["fill"])
                if c["number"] != "53":
                    self.assertIsNone(s["tyres"])
        s = stops_of(self.hidden, "53")[0]
        self.assertEqual((s["tyres"], s["tyres_from"]), (4, "compound"))

    def test_a_small_rise_is_a_change(self):
        self.assertEqual(rx._rise([0.97] * 4, [0.995, 0.97, 0.972, 0.974]), [True, False, False, False])

    def test_a_pit_lane_start_is_not_a_stop(self):
        data = no_time(RACE.read_bytes(), 1, 1).replace(b'<Lap num="1" p="1"', b'<Lap pit="1" num="1" p="1"', 1)
        # started from the pit lane: no time written for lap 1
        self.assertNotIn(1, [s["lap"] for s in stops_of(rx.extract(parsed(data=data)), "7")])

    def test_a_lap_one_drive_through_is_a_stop(self):
        data = no_time(RACE.read_bytes(), 1, 1).replace(b'<Lap num="1" p="1"', b'<Lap pit="1" num="1" p="1"', 1)
        data = data.replace(b"<Stream>", b'<Stream>\r\n<Penalty et="150.0">Driver 01 served Drive Thru penalty</Penalty>', 1)
        s = stops_of(rx.extract(parsed(data=data)), "7")[0]
        self.assertEqual(s["lap"], 1)
        self.assertEqual(s["penalty"]["kind"], "drive-through")

    def test_a_lap_with_no_time_written_takes_it_from_the_next_lap(self):
        s = stops_of(rx.extract(parsed(data=no_time(RACE.read_bytes(), 6, 1))), "7")[0]    # the in-lap
        self.assertAlmostEqual(s["loss_s"], 59.0, delta=1.0)
        self.assertEqual(s["out_end_s"], stops_of(self.ex, "7")[0]["out_end_s"])
        s = stops_of(rx.extract(parsed(data=no_time(RACE.read_bytes(), 8, 2))), "8")[0]    # the out-lap
        self.assertAlmostEqual(s["loss_s"], 57.0, delta=1.0)

    def test_wear_all_at_zero_is_not_known(self):
        lap = rx._lap(ET.fromstring('<Lap num="3" et="1.0" twfl="0.000" twfr="0.000" twrl="0.000" twrr="0.000">'
                                    '100.0</Lap>'))
        self.assertIsNone(lap["wear"])
        # Car #8 keeps its tyres at lap 7: with the readings either side at 0.000 it is not "kept".
        ex = rx.extract(parsed(data=zero_wear(RACE.read_bytes(), (6, 7, 8), 2)))
        s = stops_of(ex, "8")[0]
        self.assertIsNone(s["tyres"])
        self.assertIsNone(s["tyres_from"])
        # Zero before, real after: not "4 tyres" either.
        s = stops_of(rx.extract(parsed(data=zero_wear(RACE.read_bytes(), (5,), 1))), "7")[0]
        self.assertIsNone(s["tyres"])

    def test_online_every_car_says_player_so_none_is_taken_as_ours(self):
        p = parsed(data=online(HIDDEN.read_bytes()))
        by = {c["number"]: c for c in p["cars"]}
        self.assertFalse(any(c["player"] for c in p["cars"]))
        self.assertEqual((by["7"]["control"], by["8"]["control"], by["50"]["control"]), ("online", "online", "ai"))
        self.assertEqual(by["7"]["control"], "online")
        self.assertTrue(parsed()["cars"][0]["player"])            # offline: isPlayer is right

    def test_samples_are_shaped_per_class(self):
        sm = rx.samples(self.ex, None, True)
        self.assertEqual(set(sm), {"Hyper", "GT3"})
        self.assertEqual(set(sm["GT3"]), {"loss", "lane", "fill", "tyres", "swap", "repair", "drive_through"})
        self.assertEqual(len(sm["GT3"]["swap"]), 1)
        self.assertEqual(sm["GT3"]["repair"][0]["contacts"], 1)
        self.assertNotIn(5, [x["lap"] for x in sm["GT3"]["loss"] if x["model"] == "Made-up GT3 E"])  # penalty stop
        self.assertEqual(sm["GT3"]["loss"][0].keys() >= {"contacts", "max_force", "control"}, True)
        # A drive-through penalty served (that stop, were it one): all it lost is the pit lane.
        ex = copy.deepcopy(self.ex)
        stops_of(ex, "52")[0]["penalty"] = {"kind": "drive-through", "s": None}
        self.assertEqual(rx.samples(ex, None, True)["GT3"]["drive_through"],
                         [{"loss_s": 34.0, "control": "ai", "model": "Made-up GT3 E", "lap": 5, "contacts": 0,
                           "max_force": None}])

    def test_a_slow_stop_after_contact_is_a_repair_only(self):
        ex = copy.deepcopy(self.ex)
        s = stops_of(ex, "53")[0]
        s["loss_s"] = 250.0                       # contact before it, and far slower than the class
        sm = rx.samples(ex, None, True)
        for k in ("loss", "fill", "tyres"):
            self.assertNotIn(("Made-up GT3 F", 7), [(x["model"], x["lap"]) for x in sm["GT3"][k]], k)
        rep = sm["GT3"]["repair"]
        self.assertEqual([(x["model"], x["loss_s"], x["contacts"]) for x in rep], [("Made-up GT3 F", 250.0, 1)])


class Checking(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p = parsed()
        cls.ex = rx.extract(p)
        cls.ours = rx.match(p, entry())["car"]
        cls.out = rx.check(live_stops(), cls.ex, cls.ours, True)
        cls.rows = {(r["number"], r["lap"]): r for r in cls.out["stops"]}

    def test_each_stop_agreed_or_differed_and_how(self):
        r = self.rows[("7", 6)]
        self.assertEqual(r["result"], "agreed")
        self.assertEqual(r["tyres"]["result"], "agreed")
        self.assertEqual(r["fill"]["result"], "agreed")
        wrong = self.rows[("8", 7)]
        self.assertEqual(wrong["result"], "differed")
        self.assertEqual(wrong["tyres"], {"live": 4, "how": "guess", "file": 0, "result": "differed"})
        self.assertIn("the file says kept", wrong["how"][0])

    def test_partial_swap_penalty_and_compound(self):
        self.assertEqual(self.rows[("50", 6)]["tyres"]["result"], "agreed")
        self.assertEqual(self.rows[("51", 8)]["swap"]["result"], "agreed")
        self.assertEqual(self.rows[("52", 5)]["penalty"], {"live": "stop-go", "file": "stop-go", "result": "agreed"})
        self.assertEqual(self.rows[("53", 7)]["compound"]["result"], "agreed")

    def test_a_stop_not_in_the_file_and_one_not_seen_live(self):
        self.assertEqual(self.rows[("53", 12)]["result"], "not in the file")
        self.assertIn({"number": "8", "cls": "Hyper", "lap": 11}, self.out["file_only"])
        self.assertIn({"number": "52", "cls": "GT3", "lap": 10}, self.out["file_only"])

    def test_the_pit_lane_sample_is_the_loss_less_the_live_stand(self):
        r = self.rows[("7", 6)]
        self.assertAlmostEqual(r["lane_s"], r["loss_s"] - 33.0, delta=0.11)
        self.assertAlmostEqual(r["lane_s"], 26.0, delta=1.0)
        self.assertIsNone(self.rows[("52", 5)]["lane_s"])        # a penalty in it: not a lane sample

    def test_the_summary(self):
        s = self.out["summary"]
        self.assertEqual(s["stops_live"], 7)
        self.assertEqual(s["paired"], 6)
        self.assertEqual(s["not_in_file"], 1)
        self.assertEqual(s["guesses"], {"right": 3, "wrong": 1})
        self.assertEqual(s["differed"], 1)
        self.assertLess(s["fill_error"], 0.1)

    def test_a_penalty_with_no_kind_live_agrees_with_the_files(self):
        live = live_stops()
        live[4]["verdict"]["penalty"] = {"how": "seen", "kind": None, "s": None}     # a kind the live side lacks
        rows = {(r["number"], r["lap"]): r for r in rx.check(live, self.ex, self.ours, True)["stops"]}
        self.assertEqual(rows[("52", 5)]["penalty"], {"live": "penalty", "file": "stop-go", "result": "agreed"})
        live[4]["verdict"]["penalty"] = {"how": "seen", "kind": "drive-through", "s": None}
        rows = {(r["number"], r["lap"]): r for r in rx.check(live, self.ex, self.ours, True)["stops"]}
        self.assertEqual(rows[("52", 5)]["penalty"]["result"], "differed")

    def test_hidden_fuel_checks_laps_loss_and_compounds_only(self):
        hp = parsed(HIDDEN)
        out = rx.check(live_stops(), rx.extract(hp), rx.match(hp, entry())["car"], hp["fuel_visible"])
        rows = {(r["number"], r["lap"]): r for r in out["stops"]}
        self.assertEqual(rows[("8", 7)]["tyres"]["result"], "unknown")      # the wrong guess cannot be told
        self.assertEqual(rows[("8", 7)]["fill"]["result"], "unknown")
        self.assertEqual(rows[("53", 7)]["tyres"]["result"], "agreed")      # the compound changed: seen
        self.assertIsNotNone(rows[("7", 6)]["loss_s"])


class Folder(unittest.TestCase):
    def test_the_setting_first_then_the_game_then_steam_with_race_files(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            empty = d / "LibA" / "steamapps" / "common" / "Le Mans Ultimate" / "UserData" / "Log" / "Results"
            full = d / "LibB" / "steamapps" / "common" / "Le Mans Ultimate" / "UserData" / "Log" / "Results"
            empty.mkdir(parents=True)
            full.mkdir(parents=True)
            (full / "2026_12_09_12_30_00-11R1.xml").write_text("x", encoding="utf-8")
            libs = lambda: [d / "LibA", d / "LibB"]     # noqa: E731
            self.assertEqual(rx.find_folder(None, exe_dirs=lambda: [], libraries=libs), (full, "steam"))
            game = d / "Game"
            game.joinpath(*rx.RESULTS_PARTS).mkdir(parents=True)
            self.assertEqual(rx.find_folder(None, exe_dirs=lambda: [game], libraries=libs),
                             (game.joinpath(*rx.RESULTS_PARTS), "game"))
            self.assertEqual(rx.find_folder(str(empty), exe_dirs=lambda: [game], libraries=libs), (empty, "setting"))
            self.assertEqual(rx.find_folder(str(game), exe_dirs=lambda: [], libraries=libs),
                             (game.joinpath(*rx.RESULTS_PARTS), "setting"))     # the game's own folder
            self.assertEqual(rx.find_folder(None, exe_dirs=lambda: [], libraries=lambda: []), (None, None))

    def test_the_setting_is_kept_with_the_rest_and_never_shown(self):
        with tempfile.TemporaryDirectory() as d:
            s = Path(d) / "settings.json"
            s.write_text(json.dumps({"voice": {"speed": 0.9}}), encoding="utf-8")
            rx.save_dir(s, d)
            self.assertEqual(rx.saved_dir(s), d)
            self.assertEqual(json.loads(s.read_text(encoding="utf-8"))["voice"], {"speed": 0.9})
            w = rx.Watcher(Path(d) / "logs", s, finder=lambda _s, **_k: (None, None))
            st = w.status()
            self.assertEqual((st["found"], st["how"], st["set"], st["set_ok"]), (True, "setting", True, True))
            self.assertNotIn(d, json.dumps(st))
            rx.save_dir(s, None)
            self.assertIsNone(rx.saved_dir(s))
            self.assertFalse(w.status()["found"])


class Pending(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.logs = root / "logs"
        self.results = root / "Results"
        self.results.mkdir()
        self.now = START + 3600.0
        self.game = False
        self.reads = 0
        real = rx.read_results

        def counting(path, now=None):
            self.reads += 1
            return real(path, now)
        rx.read_results = counting
        self.addCleanup(setattr, rx, "read_results", real)

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, src, name="2026_12_09_12_45_00-11R1.xml", data=None):
        f = self.results / name
        if data is not None:
            f.write_bytes(data)
        else:
            shutil.copyfile(src, f)
        os.utime(f, (START + 1900.0, START + 1900.0))       # written at the end of the race
        return f

    def watcher(self, **more):
        return rx.Watcher(self.logs, None, gate=lambda: self.game, wall=lambda: self.now,
                          finder=lambda _s, **_k: (self.results, "steam"), **more)

    def stops_file(self):
        folder = self.logs / "made-up-raceway"
        folder.mkdir(parents=True, exist_ok=True)
        f = folder / "20261209-121000-stops.jsonl"
        rows = [{"type": "stops", "game": "lmu", "track": "Made-up Raceway"}] + live_stops()
        f.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        return f

    def test_the_list_survives_a_restart_and_expires_after_seven_days(self):
        w = self.watcher()
        self.assertTrue(w.add(entry()))
        self.assertFalse(w.add(entry()))                     # the same race again: nothing new
        w2 = self.watcher()
        self.assertEqual([e["stamp"] for e in w2.races], ["20261209-121000"])
        self.now += rx.KEEP_S + 60.0
        got = w2.check()
        self.assertTrue(got["ran"])
        self.assertEqual(got["done"][0]["status"], "not found")
        self.assertEqual(w2.summary()["last"]["words"], "Results file not found")
        self.assertEqual(self.watcher().races, [])

    def test_never_while_a_game_runs_or_a_session_is_live(self):
        self.put(RACE)
        w = self.watcher()
        w.add(entry())
        self.game = True
        self.assertFalse(w.check(force=True)["ran"])
        self.assertEqual(self.reads, 0)
        self.game = False
        busy = self.watcher(busy=lambda: True)
        self.assertFalse(busy.check()["ran"])
        self.assertEqual(self.reads, 0)
        self.assertEqual(len(w.races), 1)

    def test_found_checked_written_and_summed_up(self):
        stops = self.stops_file()
        self.put(RACE)
        w = self.watcher()
        w.add(entry())
        got = w.check()
        self.assertEqual(got["done"][0]["status"], "checked")
        self.assertEqual(w.races, [])
        out = json.loads((self.logs / "made-up-raceway" / "20261209-121000-results.json").read_text(encoding="utf-8"))
        self.assertEqual(out["file"], "2026_12_09_12_45_00-11R1.xml")
        self.assertEqual(out["check"]["summary"]["paired"], 6)
        text = json.dumps(out)
        for word in ("Driver ", "Team ", str(self.results), "made-up chat"):
            self.assertNotIn(word, text)
        last = json.loads(stops.read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(last["type"], "check")
        self.assertEqual(last["agreed"], 5)
        s = w.summary()
        self.assertEqual(s["pending"], 0)
        self.assertEqual(s["last"]["agreed"], 5)
        self.assertIn("5 of 6 stops agreed", s["last"]["words"])

    def test_a_wrong_race_file_is_not_matched_and_not_read_again(self):
        other = RACE.read_bytes()
        for n, t in LAPS["laps"]:                            # the same race with the player's laps 0.4 s off
            other = other.replace(f">{t:.4f}</Lap>".encode(), f">{t + 0.4:.4f}</Lap>".encode())
        self.put(None, data=other)
        w = self.watcher()
        w.add(entry())
        self.assertEqual(w.check()["done"], [])
        self.assertEqual(self.reads, 1)
        w.check()
        self.assertEqual(self.reads, 1)                      # unchanged since: not read again
        self.assertEqual(len(w.races), 1)

    def test_a_file_cut_short_waits_until_it_changes(self):
        data = RACE.read_bytes()
        f = self.put(None, data=data[: len(data) // 2])
        w = self.watcher()
        w.add(entry())
        self.assertEqual(w.check()["done"], [])
        f.write_bytes(data)
        os.utime(f, (START + 1950.0, START + 1950.0))
        self.assertEqual(w.check()["done"][0]["status"], "checked")

    def test_a_file_from_before_the_race_is_not_looked_at(self):
        f = self.put(RACE)
        os.utime(f, (START - 3600.0, START - 3600.0))
        w = self.watcher()
        w.add(entry())
        w.check()
        self.assertEqual(self.reads, 0)

    def test_a_race_checked_is_never_added_back(self):
        # The App adds the race on every pass while it waits (its engineer lives on): once checked,
        # the race stays off the list, its results are written once and the stops file has one check.
        stops = self.stops_file()
        self.put(RACE)
        w = self.watcher()
        w.add(entry())
        self.assertEqual(w.check()["done"][0]["status"], "checked")
        out = self.logs / "made-up-raceway" / "20261209-121000-results.json"
        first = out.stat().st_mtime_ns
        self.assertFalse(w.add(entry()))
        self.assertEqual(w.races, [])
        self.assertEqual(w.check()["done"], [])
        self.assertFalse(self.watcher().add(entry()))                 # after a restart too
        self.assertEqual(out.stat().st_mtime_ns, first)
        checks = [ln for ln in stops.read_text(encoding="utf-8").splitlines() if json.loads(ln)["type"] == "check"]
        self.assertEqual(len(checks), 1)
        self.assertEqual(self.reads, 1)

    def test_a_race_given_up_on_is_never_added_back(self):
        w = self.watcher()
        w.add(entry())
        self.now += rx.KEEP_S + 60.0
        w.check()
        self.assertFalse(w.add(entry()))
        self.assertEqual(w.races, [])

    def test_a_file_written_long_after_the_race_is_not_looked_at(self):
        f = self.put(RACE)
        os.utime(f, (START + 2 * 86400.0, START + 2 * 86400.0))      # another race's, days later
        w = self.watcher()
        w.add(entry())                                       # added an hour after the start
        self.now = START + 3 * 86400.0
        self.assertEqual(w.check()["done"], [])
        self.assertEqual(self.reads, 0)
        # The race's length counts: a long race's file may come later.
        w2 = rx.Watcher(self.logs / "b", None, wall=lambda: self.now, finder=lambda _s, **_k: (self.results, "steam"))
        w2.add(entry(race_s=2 * 86400.0))
        self.assertEqual(w2.check()["done"][0]["status"], "checked")

    def test_a_race_paused_overnight_still_finds_its_file(self):
        # An offline race paused for hours: the session start does not move, so the file comes far
        # later than start + length. The App's update after the pause (the flag + 60 s) widens the window.
        late = START + LAPS_TOTAL + rx.RACE_SLACK_S + 4 * 3600.0     # 10 h past start + length
        f = self.put(RACE)
        os.utime(f, (late, late))
        w = self.watcher()
        self.now = START + 1800.0
        w.add(entry(laps=[list(x) for x in LAPS["laps"][:-1]]))      # before the pause
        self.now = late + 120.0
        self.assertEqual(w.check()["done"], [])                       # outside the window: not read
        self.assertEqual(self.reads, 0)
        self.assertTrue(w.add(entry()))                               # the flag + 60 s, after the pause
        self.assertEqual(w.races[0]["updated"], late + 120.0)
        self.assertEqual(w.races[0]["added"], START + 1800.0)         # the 7 days still count from the first
        self.assertEqual(self.watcher().races[0]["updated"], late + 120.0)   # kept over a restart
        self.assertEqual(w.check()["done"][0]["status"], "checked")
        # More than RACE_SLACK_S after that update too: not looked at.
        e = rx._clean_entry(dict(entry(), added=START + 1800.0, updated=late - rx.RACE_SLACK_S - 60.0))
        self.assertLess(rx.file_window(e)[1], late)

    def test_a_race_left_on_the_results_screen_still_finds_its_file(self):
        # Added at the flag + 60 s; the player leaves the results screen 8 h later and LMU writes the
        # file then. The game going (the same laps) saves that time, so the file is in the window.
        flag = START + LAPS_TOTAL + 60.0
        late = flag + 8 * 3600.0
        f = self.put(RACE)
        os.utime(f, (late, late))
        w = self.watcher()
        self.now = flag
        self.assertTrue(w.add(entry()))
        self.now = late + 60.0
        self.assertFalse(w.add(entry()))                              # the same laps, no touch: only the time
        self.assertEqual(w.races[0]["updated"], flag)
        self.assertEqual(w.check()["done"], [])                       # outside the window: not read
        self.assertEqual(self.reads, 0)
        self.assertTrue(w.add(entry(), touch=True))                   # the game gone at flag + 8 h + 1 min
        self.assertEqual(w.races[0]["updated"], late + 60.0)
        self.assertEqual(w.races[0]["added"], flag)
        self.assertEqual(self.watcher().races[0]["updated"], late + 60.0)   # kept over a restart
        self.assertFalse(w.add(entry(), touch=True))                  # no later than that: nothing to save
        self.now = late + 120.0
        self.assertEqual(w.check()["done"][0]["status"], "checked")

    def test_a_new_stops_file_or_length_updates_the_entry(self):
        w = self.watcher()
        self.assertTrue(w.add(entry()))
        self.assertIsNone(w.races[0]["stops_file"])
        self.assertTrue(w.add(entry(stops_file="20261209-121000-stops.jsonl")))   # the same laps
        self.assertEqual(w.races[0]["stops_file"], "20261209-121000-stops.jsonl")
        self.assertTrue(w.add(entry(stops_file="20261209-121000-stops.jsonl", race_s=3600.0)))
        self.assertEqual(w.races[0]["race_s"], 3600.0)
        self.now += 60.0
        self.assertFalse(w.add(entry(stops_file="20261209-121000-stops.jsonl", race_s=3600.0)))  # only the time
        self.assertEqual(self.watcher().races[0]["stops_file"], "20261209-121000-stops.jsonl")

    def test_one_bad_file_never_stops_the_pass(self):
        self.put(RACE, name="2026_12_09_12_44_00-11R1.xml")
        self.put(RACE)
        real = rx.read_results

        def bad(path, now=None):
            if Path(path).name.startswith("2026_12_09_12_44"):
                raise RuntimeError("made-up failure")
            return real(path, now)
        rx.read_results = bad
        w = self.watcher()
        w.add(entry())
        w.add(entry(stamp="20261209-130000", laps=[[n, t + 0.4] for n, t in LAPS["laps"]]))   # never found
        got = w.check()["done"]
        self.assertEqual([d["stamp"] for d in got], ["20261209-121000"])
        self.assertEqual([e["stamp"] for e in w.races], ["20261209-130000"])
        self.assertIn("2026_12_09_12_44_00-11R1.xml", w._tried["20261209-130000"])   # tried once, not again
        # A slot id the game could never write ("²") is not a number: no error.
        data = RACE.read_bytes().replace(b'ID="5"', 'ID="\u00b2"'.encode(), 1)
        self.assertEqual(len(parsed(data=data)["cars"]), 6)

    def test_a_damaged_list_never_stops_the_app(self):
        self.logs.mkdir(parents=True)
        bad = [{"races": 1, "last": 5, "done": 3},
               {"races": [{"stamp": "20261209-121000", "track": "X", "laps": 7}], "last": {"status": 1}},
               {"races": True, "done": {"x": 1, "20261209-121000": "y"}},
               [1]]
        for data in bad:
            (self.logs / rx.PENDING_NAME).write_text(json.dumps(data), encoding="utf-8")
            w = self.watcher()
            self.assertTrue(all(e["laps"] == [] for e in w.races), data)
            self.assertIsNone(w.last, data)
            self.assertEqual(w.done, {}, data)
        (self.logs / rx.PENDING_NAME).write_text(json.dumps(
            {"races": [], "last": {"status": "checked", "words": "w", "x": [1], "tyres": {"a": "b", "c": 2},
                                   "paired": [3]}}), encoding="utf-8")
        self.assertEqual(self.watcher().last, {"status": "checked", "words": "w", "tyres": {"c": 2}})

    def test_the_resumed_stops_file_is_the_one_checked(self):
        # A restart mid-race: the stopwatch went on with an older stops file (another stamp).
        old = self.stops_file()
        resumed = old.with_name("20261209-115500-stops.jsonl")
        old.rename(resumed)
        self.put(RACE)
        w = self.watcher()
        w.add(entry(stops_file=resumed.name))
        got = w.check()["done"][0]
        self.assertTrue(got["live_stops"])
        self.assertEqual(got["paired"], 6)
        self.assertEqual(json.loads(resumed.read_text(encoding="utf-8").splitlines()[-1])["type"], "check")
        self.assertIsNone(rx._clean_entry(dict(entry(), stops_file="..\\x-stops.jsonl"))["stops_file"])

    def test_online_the_matched_car_is_ours(self):
        self.put(None, data=online(HIDDEN.read_bytes()))
        w = self.watcher()
        w.add(entry())
        w.check()
        out = json.loads((self.logs / "made-up-raceway" / "20261209-121000-results.json").read_text(encoding="utf-8"))
        by = {c["number"]: c for c in out["cars"]}
        self.assertEqual((by["7"]["control"], by["7"]["player"]), ("player", True))
        self.assertEqual((by["8"]["control"], by["8"]["player"]), ("online", False))

    def test_no_logs_no_list(self):
        w = rx.Watcher(None, None, finder=lambda _s, **_k: (None, None))
        self.assertFalse(w.add(entry()))
        self.assertEqual(w.summary(), {"last": None, "pending": 0})


class FolderApi(unittest.TestCase):
    """POST /api/results-folder: this PC only, JSON only, a folder that is there; never the path back."""

    def setUp(self):
        from race_engineer.server import App
        from race_engineer.simulator import Simulator
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings = Path(self.tmp.name) / "settings.json"
        self.folder = Path(self.tmp.name) / "Results"
        self.folder.mkdir()
        self.app = App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None, use_claude=False,
                       settings_path=self.settings)
        self.app.results.finder = lambda _s, **_k: (None, None)

    def post(self, body, ip="127.0.0.1", ctype="application/json", origin=None):
        raw = json.dumps(body).encode()
        headers = {"Content-Type": ctype, "Content-Length": str(len(raw))}
        if origin:
            headers["Origin"] = origin
        return self.app.results_post(ip, headers, lambda n: raw[:n], 8770)

    def test_set_and_clear_from_this_pc(self):
        status, reply = self.post({"folder": str(self.folder)})
        self.assertEqual(status, 200)
        self.assertTrue(reply["found"])
        self.assertEqual(reply["how"], "setting")
        self.assertNotIn(self.tmp.name, json.dumps(reply))
        self.assertEqual(rx.saved_dir(self.settings), str(self.folder))
        status, reply = self.post({"folder": None})
        self.assertEqual(status, 200)
        self.assertFalse(reply["found"])
        self.assertIsNone(rx.saved_dir(self.settings))

    def test_the_race_is_queued_only_when_it_has_new_laps(self):
        # _wait runs about once a second while the game is closed: the entry is not built each time.
        calls = []
        eng = self.app.engineer
        eng.results_entry = lambda: calls.append(1)
        self.app._queue_results()
        self.app._queue_results()
        self.assertEqual(len(calls), 1)
        eng.lap_log.append({"lap": 1, "lap_time_s": 100.0})
        self.app._queue_results()
        self.app._queue_results()
        self.assertEqual(len(calls), 2)
        # Leaving the race (the game gone, a new session) counts once more with the same laps, then not again.
        self.app._queue_results(left=True)
        self.app._queue_results(left=True)
        self.assertEqual(len(calls), 3)

    def test_leaving_the_race_saves_its_time_with_no_new_laps(self):
        # The flag + 60 s add, then the game gone hours later with the same laps: `touch` reaches the Watcher.
        got = []
        self.app.results.add = lambda e, touch=False: got.append(touch)
        self.app.engineer.results_entry = lambda: {"stamp": "x"}
        self.app._queue_results()
        self.app._wait("waiting for the game")
        self.app._wait("waiting for the game")
        self.assertEqual(got, [False, True])

    def test_refused(self):
        self.assertEqual(self.post({"folder": str(self.folder)}, ip="192.0.2.10")[0], 403)
        self.assertEqual(self.post({"folder": str(self.folder)}, ctype="text/plain")[0], 415)
        self.assertEqual(self.post({"folder": str(self.folder)}, origin="http://evil.example")[0], 403)
        self.assertEqual(self.post({"folder": 3})[0], 400)
        self.assertEqual(self.post({"folder": str(self.folder), "x": 1})[0], 400)
        status, reply = self.post({"folder": str(self.folder / "nope")})
        self.assertEqual(status, 400)
        self.assertIsNone(rx.saved_dir(self.settings))
        self.assertFalse(self.app.results_info("192.0.2.10")["can_set"])


class EngineerEntry(unittest.TestCase):
    def test_an_lmu_race_with_laps_gives_an_entry_and_iracing_none(self):
        from race_engineer.engineer import Engineer
        e = Engineer(log_dir=None)
        self.assertIsNone(e.results_entry())
        e._stops_started = True
        e._log_stamp = "20261209-121000"
        e.stopwatch.info = {"game": "lmu", "track": "Made-up Raceway", "class": "Hyper", "session_start": START}
        e.lap_log = [{"lap": 1, "lap_time_s": 108.2}, {"lap": 2, "lap_time_s": None}, {"lap": 3, "lap_time_s": 100.1}]
        got = e.results_entry()
        self.assertEqual(got["laps"], [[1, 108.2], [3, 100.1]])
        self.assertEqual(got["session_start"], START)
        self.assertIsNone(got["stops_file"])
        e.stopwatch.path = Path("20261209-115500-stops.jsonl")       # resumed after a restart mid-race
        e.stopwatch.info["race_s"] = 3600
        got = e.results_entry()
        self.assertEqual((got["stops_file"], got["race_s"]), ("20261209-115500-stops.jsonl", 3600))
        e.stopwatch.info["game"] = "iracing"
        self.assertIsNone(e.results_entry())


if __name__ == "__main__":
    unittest.main()
