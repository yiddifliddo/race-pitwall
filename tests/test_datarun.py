"""The practice data run (datarun.py): the car book, the fits, the run plan and the run itself.

No server, no sound, no clock: the run is fed plain numbers by a made-up car (ScriptCar), and once by
the simulator the way the engineer feeds it. Then the run inside the engineer: a simulated practice
driven through the real Engineer, PitCalls and Simulator. Files go in temporary folders only.
"""
import contextlib
import io
import json
import os
import random
import re
import sys
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from race_engineer import datarun, plans, raceplan  # noqa: E402
from race_engineer import engineer as engmod  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.pitcalls import DATARUN_KEEP_S, PitCalls, _whole, datarun_calls, next_stop  # noqa: E402
from race_engineer.simulator import CAR_MODELS, CLASSES, Simulator  # noqa: E402

DAY = "2026-12-20"
# A 60 minute session on 124 s laps: 14 laps then the stop, so a light start on 14 laps and the margin
# (1.5 laps: the burn is known) at 3% a lap is 47%. The ratio is only the pit menu's (0.99, none
# measured yet): it is never said as the car's, nor the litres worked from it.
START_60 = ("Practice data run, 60 minutes. Virtual energy 47 percent, 16 laps. " + datarun.READ_RATIO_WORDS +
            " One stop, I will call it.")
START_RATIO_CAR = ("Practice data run. Virtual energy 100 percent, 33 laps. Fuel ratio 0.99. "
                   "You should see 96 litres. One stop, I will call it.")
START_MENU_CAR = ("Practice data run. Virtual energy 100 percent, 33 laps. " + datarun.READ_RATIO_WORDS +
                  " One stop, I will call it.")
# The out-lap check of the whole run (ScriptCar's 60 minute light start): what the car reads leaving.
SEEN_60 = ("The car reads virtual energy 47 percent. Fuel ratio 0.99. 46 litres. The energy runs out first. "
           "Box at the end of lap 14.")
START_LITRES_CAR = "Practice data run. Fuel 60 litres, 22 laps. One stop, I will call it."
# A run ended early, nothing in the car book: both practice sessions are still to do.
STILL_TO_DO = " 60 and 90 minute sessions still to do."
# ... and what it measured is kept all the same (its end line says so).
KEPT_STILL_TO_DO = " " + datarun.KEPT_WORDS + STILL_TO_DO


def fig(v, n=9, src="measured"):
    return {"v": v, "n": n, "from": src}


# -- the car book ------------------------------------------------------------------------------------

class CarBookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.file = self.folder / datarun.BOOK_NAME

    def test_sessions_gives_the_dates_only_and_sees_another_books_write(self):
        book = datarun.CarBook(self.folder)
        none = {"60": None, "90": None}
        self.assertEqual(book.sessions("lmu", "Sebring", "Model GT3 Evo"), none)          # no entry
        self.assertEqual(datarun.CarBook(None).sessions("lmu", "Sebring", "Model GT3 Evo"), none)
        self.assertEqual(book.sessions("lmu", None, "Model GT3 Evo"), none)                 # track not known
        other = datarun.CarBook(self.folder)                    # another copy of the app on the same file
        self.assertTrue(other.put("lmu", "Sebring", "Model GT3 Evo", "dry", "GT3", {"fuel_per_lap": fig(2.6)}, DAY, session="60"))
        self.assertEqual(book.sessions("lmu", "Sebring", "Model GT3 Evo"), {"60": DAY, "90": None})
        self.assertEqual(book.sessions("lmu", "Sebring", "Model GT3 Evo", "wet"), none)    # another kind: its own entry

    def test_a_run_put_in_the_book_comes_back_the_same_from_a_new_book(self):
        book = datarun.CarBook(self.folder)
        self.assertIsNone(book.entry("lmu", "Sebring", "Model GT3 Evo"))
        self.assertEqual(book.rows(), [])
        ok = book.put("lmu", "Sebring", "Model GT3 Evo", "dry", "GT3",
                      {"fuel_per_lap": fig(2.61), "fuel_ratio_lap": fig(0.861, 7), "capacity_l": fig(100.0, None, "game")}, DAY)
        self.assertTrue(ok)
        want = {"car": "Model GT3 Evo", "cls": "GT3", "runs": 1, "at": DAY, "kind": "dry", "car_known": True,
                "track_temp_c": None, "air_temp_c": None,
                "fig": {"fuel_per_lap": {"v": 2.61, "n": 9, "from": "measured", "at": DAY},
                        "fuel_ratio_lap": {"v": 0.861, "n": 7, "from": "measured", "at": DAY},
                        "capacity_l": {"v": 100.0, "n": None, "from": "game", "at": DAY}},
                "sessions": {"60": None, "90": None}}
        self.assertEqual(book.entry("lmu", "Sebring", "Model GT3 Evo"), want)
        again = datarun.CarBook(self.folder)                    # read from the file
        self.assertIsNone(again.problem)
        self.assertEqual(again.entry("lmu", "Sebring", "Model GT3 Evo", "dry"), want)
        self.assertEqual(again.rows(), [{"game": "lmu", "track": "Sebring", "car": "Model GT3 Evo", "cls": "GT3",
                                         "kind": "dry", "at": DAY, "runs": 1, "car_known": True,
                                         "track_temp_c": None, "air_temp_c": None,
                                         "sessions": {"60": None, "90": None}}])
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8"))["v"], datarun.BOOK_VERSION)
        # Another tyre, another track, another game: each its own entry.
        self.assertIsNone(again.entry("lmu", "Sebring", "Model GT3 Evo", "wet"))
        self.assertIsNone(again.entry("lmu", "Monza", "Model GT3 Evo"))
        self.assertIsNone(again.entry("iracing", "Sebring", "Model GT3 Evo"))

    def test_the_entry_is_what_the_race_plan_takes_as_its_car_entry(self):
        book = datarun.CarBook(self.folder)
        book.put("lmu", "Sebring", "Model GT3 Evo", "dry", "GT3",
                 {"fuel_per_lap": fig(2.61), "fuel_s_per_l": fig(0.031, 24), "capacity_l": fig(100.0, None, "game")}, DAY)
        got = raceplan.figures(car_entry=book.entry("lmu", "Sebring", "Model GT3 Evo"))
        self.assertEqual((got["fuel_per_lap"]["v"], got["fuel_per_lap"]["from"], got["fuel_per_lap"]["at"]),
                         (2.61, "measured", DAY))
        self.assertEqual((got["fuel_s_per_l"]["v"], got["fuel_s_per_l"]["n"]), (0.031, 24))
        self.assertEqual((got["capacity_l"]["v"], got["capacity_l"]["from"]), (100.0, "game"))
        self.assertEqual(set(got), set(raceplan.FIGURES))

    def test_a_second_run_replaces_what_it_measured_keeps_the_rest_and_counts_the_runs(self):
        book = datarun.CarBook(self.folder)
        book.put("lmu", "Sebring", "Model GT3 Evo", "dry", "GT3",
                 {"fuel_per_lap": fig(2.61), "fade_s_per_lap": fig(0.04, 20)}, "2026-12-01")
        self.assertTrue(book.put("lmu", "Sebring", "Model GT3 Evo", "dry", "GT3", {"fuel_per_lap": fig(2.50, 12)}, DAY))
        e = datarun.CarBook(self.folder).entry("lmu", "Sebring", "Model GT3 Evo")
        self.assertEqual((e["runs"], e["at"]), (2, DAY))
        self.assertEqual(e["fig"]["fuel_per_lap"], {"v": 2.5, "n": 12, "from": "measured", "at": DAY})
        self.assertEqual(e["fig"]["fade_s_per_lap"], {"v": 0.04, "n": 20, "from": "measured", "at": "2026-12-01"})

    def test_a_run_written_again_and_again_as_it_goes_is_one_run_in_the_book(self):
        book = datarun.CarBook(self.folder)
        # An earlier run, the 90 minute session.
        self.assertTrue(book.put("lmu", "Portimao", "Model GT3 Evo", "dry", "GT3",
                                 {"fuel_per_lap": fig(2.5), "fade_s_per_lap": fig(0.04, 20)}, "2026-12-01", session="90"))
        mark = "0123456789abcdef"
        # This run, written as it goes: the figures so far each time, never a session.
        for n, figs in enumerate(({"wear_per_lap": fig(1.9, 2)},
                                  {"wear_per_lap": fig(1.9, 7), "fuel_per_lap": fig(2.73, 5), "fade_s_per_lap": fig(0.06, 5)},
                                  {"wear_per_lap": fig(1.9, 8), "fuel_per_lap": fig(2.74, 6)})):
            self.assertTrue(book.put("lmu", "Portimao", "Model GT3 Evo", "dry", "GT3", figs, DAY, run=mark), n)
            e = book.entry("lmu", "Portimao", "Model GT3 Evo")
            self.assertEqual((e["runs"], e["sessions"]), (2, {"60": None, "90": "2026-12-01"}), n)
        self.assertEqual(e["fig"]["fuel_per_lap"]["v"], 2.74)
        # A figure an earlier write of this run gave and the latest does not: the one from before the run.
        self.assertEqual(e["fig"]["fade_s_per_lap"], {"v": 0.04, "n": 20, "from": "measured", "at": "2026-12-01"})
        self.assertNotIn("run", e)                               # its mark is the file's own, never given out
        # Read from the file by another book (the app started again): still the same run.
        again = datarun.CarBook(self.folder)
        self.assertTrue(again.put("lmu", "Portimao", "Model GT3 Evo", "dry", "GT3",
                                  {"fuel_per_lap": fig(2.73, 20), "fuel_s_per_l": fig(0.03, 24)}, DAY, session="60", run=mark))
        e = datarun.CarBook(self.folder).entry("lmu", "Portimao", "Model GT3 Evo")
        self.assertEqual((e["runs"], e["sessions"]), (2, {"60": DAY, "90": "2026-12-01"}))
        self.assertEqual((e["fig"]["fuel_per_lap"]["v"], e["fig"]["fuel_s_per_l"]["v"]), (2.73, 0.03))
        row = json.loads(self.file.read_text(encoding="utf-8"))["cars"][0]
        self.assertEqual(row["run"]["id"], mark)
        self.assertEqual(set(row["run"]["was"]), {"fuel_per_lap", "fade_s_per_lap"})
        # Another run (its own mark), and a write with no mark: each one more run.
        self.assertTrue(book.put("lmu", "Portimao", "Model GT3 Evo", "dry", "GT3", {"lap_s": fig(104.0)}, DAY,
                                 run="fedcba9876543210"))
        self.assertTrue(book.put("lmu", "Portimao", "Model GT3 Evo", "dry", "GT3", {"lap_s": fig(103.0)}, DAY))
        self.assertTrue(book.put("lmu", "Portimao", "Model GT3 Evo", "dry", "GT3", {"lap_s": fig(103.5)}, DAY,
                                 run="not a mark"))
        self.assertEqual(book.entry("lmu", "Portimao", "Model GT3 Evo")["runs"], 5)
        self.assertNotIn("run", json.loads(self.file.read_text(encoding="utf-8"))["cars"][0])
        # A mark edited by hand into something else is dropped, and the entry kept.
        data = json.loads(self.file.read_text(encoding="utf-8"))
        data["cars"][0]["run"] = {"id": "D:\\games\\x", "was": {"driver": "Someone"}}
        self.file.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(datarun.CarBook(self.folder).entry("lmu", "Portimao", "Model GT3 Evo")["runs"], 5)

    def test_the_book_keeps_which_practice_sessions_were_completed_and_when(self):
        book = datarun.CarBook(self.folder)
        # A 60 minute session completed, then a 90 minute one: both kept, each with its day, and both
        # runs' figures merged as ever.
        self.assertTrue(book.put("lmu", "Sebring", "Model GT3 Evo", "dry", "GT3",
                                 {"fuel_per_lap": fig(2.61), "fuel_s_per_l": fig(0.031, 24)}, "2026-12-01", session="60"))
        self.assertEqual(book.entry("lmu", "Sebring", "Model GT3 Evo")["sessions"], {"60": "2026-12-01", "90": None})
        self.assertTrue(book.put("lmu", "Sebring", "Model GT3 Evo", "dry", "GT3",
                                 {"fuel_per_lap": fig(2.55, 30)}, DAY, session="90"))
        e = datarun.CarBook(self.folder).entry("lmu", "Sebring", "Model GT3 Evo")
        self.assertEqual((e["runs"], e["sessions"]), (2, {"60": "2026-12-01", "90": DAY}))
        self.assertEqual((e["fig"]["fuel_per_lap"]["v"], e["fig"]["fuel_s_per_l"]["v"]), (2.55, 0.031))
        # A run ended early (no session) leaves the sessions as they were; a later one moves its day on.
        self.assertTrue(book.put("lmu", "Sebring", "Model GT3 Evo", "dry", "GT3", {"lap_s": fig(118.0)}, "2026-12-22"))
        self.assertEqual(book.entry("lmu", "Sebring", "Model GT3 Evo")["sessions"], {"60": "2026-12-01", "90": DAY})
        book.put("lmu", "Sebring", "Model GT3 Evo", "dry", "GT3", {"lap_s": fig(117.0)}, "2026-12-23", session="60")
        self.assertEqual(book.rows()[0]["sessions"], {"60": "2026-12-23", "90": DAY})
        # Only "60" and "90" are sessions; another car, track or tyre has its own.
        book.put("lmu", "Sebring", "Model GT3 Evo", "wet", "GT3", {"lap_s": fig(130.0)}, DAY, session="45")
        self.assertEqual(book.entry("lmu", "Sebring", "Model GT3 Evo", "wet")["sessions"], {"60": None, "90": None})
        self.assertIsNone(book.entry("lmu", "Monza", "Model GT3 Evo"))
        # The file holds the two dates and nothing else for them: no names.
        row = json.loads(self.file.read_text(encoding="utf-8"))["cars"][0]
        self.assertEqual(set(row["sessions"]), {"60", "90"})
        # A hand-edited file with sessions that are not dates: those are none.
        data = json.loads(self.file.read_text(encoding="utf-8"))
        data["cars"][0]["sessions"] = {"60": "yesterday", "90": 5, "driver": "Someone"}
        self.file.write_text(json.dumps(data), encoding="utf-8")
        got = datarun.CarBook(self.folder).rows()
        self.assertIn({"60": None, "90": None}, [r["sessions"] for r in got])
        self.assertEqual(datarun.sessions_words({"60": "2026-12-01", "90": None}),
                         "60 minute session done. 90 minute session still to do.")
        self.assertEqual(datarun.sessions_words({"60": None, "90": DAY}),
                         "90 minute session done. 60 minute session still to do.")
        self.assertEqual(datarun.sessions_words({"60": DAY, "90": DAY}), "Both practice sessions done.")
        self.assertEqual(datarun.sessions_words({}), "60 and 90 minute sessions still to do.")

    def test_what_the_book_gives_out_is_a_copy(self):
        book = datarun.CarBook(self.folder)
        book.put("lmu", "Sebring", "Model GT3 Evo", "dry", "GT3", {"fuel_per_lap": fig(2.61)}, DAY)
        e = book.entry("lmu", "Sebring", "Model GT3 Evo")
        e["fig"]["fuel_per_lap"]["v"] = 99.0
        e["runs"] = 50
        book.rows()[0]["car"] = "changed"
        self.assertEqual(book.entry("lmu", "Sebring", "Model GT3 Evo")["fig"]["fuel_per_lap"]["v"], 2.61)
        self.assertEqual(book.rows()[0]["car"], "Model GT3 Evo")
        self.assertEqual(book.rows()[0]["runs"], 1)

    def test_the_rows_are_the_newest_first(self):
        book = datarun.CarBook(self.folder)
        for day, car in (("2026-11-02", "Car B"), ("2026-12-19", "Car C"), ("2026-10-30", "Car A")):
            book.put("lmu", "Sebring", car, "dry", "GT3", {"fuel_per_lap": fig(2.6)}, day)
        self.assertEqual([r["car"] for r in book.rows()], ["Car C", "Car B", "Car A"])

    def test_a_damaged_file_is_put_aside_and_a_new_book_begun(self):
        self.file.write_bytes(b'{"v": 1, "cars": [{"game": "lmu", "tr')
        book = datarun.CarBook(self.folder)                     # never raises
        self.assertIn("damaged", book.problem)
        self.assertIn(datarun.BAD_NAME, book.problem)
        self.assertEqual(book.rows(), [])
        self.assertFalse(self.file.exists())
        self.assertEqual((self.folder / datarun.BAD_NAME).read_bytes(), b'{"v": 1, "cars": [{"game": "lmu", "tr')
        self.assertTrue(book.put("lmu", "Sebring", "Model GT3 Evo", "dry", "GT3", {"fuel_per_lap": fig(2.61)}, DAY))
        self.assertEqual(len(datarun.CarBook(self.folder).rows()), 1)

    def test_a_second_damaged_book_never_writes_over_the_first_one_put_aside(self):
        for n in range(1, datarun.BAD_KEEP + 3):               # (a bounded loop: two more than are kept)
            self.file.write_bytes(b"damaged %d" % n)
            book = datarun.CarBook(self.folder)
            self.assertIn("damaged", book.problem)
            self.assertFalse(self.file.exists())
        names = [self.folder / name for name in datarun._bad_names()]
        self.assertEqual(len(names), datarun.BAD_KEEP)
        self.assertEqual(names[1].name, "car-book.bad.2.json")
        self.assertEqual(names[0].read_bytes(), b"damaged 1")  # the first copy is the one kept
        self.assertEqual([p.read_bytes() for p in names[1:-1]], [b"damaged %d" % n for n in range(2, datarun.BAD_KEEP)])
        self.assertEqual(names[-1].read_bytes(), b"damaged %d" % (datarun.BAD_KEEP + 2))   # the last one replaced
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), sorted(p.name for p in names))

    def test_a_file_that_is_not_a_car_book_at_all_is_put_aside(self):
        for raw in (b"\xff\xfe not text", b"[1, 2, 3]", b'{"v": "one", "cars": []}', b'{"v": 1, "cars": {"a": 1}}',
                    b"[" * 50000):
            with self.subTest(raw=raw[:20]):
                self.file.write_bytes(raw)
                book = datarun.CarBook(self.folder)
                self.assertIsNotNone(book.problem)
                self.assertEqual(book.rows(), [])
                self.assertFalse(self.file.exists())
                self.assertTrue((self.folder / datarun.BAD_NAME).exists())

    def test_a_file_of_another_version_is_put_aside(self):
        self.file.write_text(json.dumps({"v": datarun.BOOK_VERSION + 1, "cars": []}), encoding="utf-8")
        book = datarun.CarBook(self.folder)
        self.assertIn("another version", book.problem)
        self.assertFalse(self.file.exists())
        self.assertTrue((self.folder / datarun.BAD_NAME).exists())
        self.assertTrue(book.put("lmu", "Sebring", "Model GT3 Evo", "dry", "GT3", {"fuel_per_lap": fig(2.61)}, DAY))

    def test_rows_and_values_of_the_wrong_type_in_the_file_are_dropped_one_by_one(self):
        good = {"game": "lmu", "track": "Sebring", "car": "Car A", "cls": "GT3", "kind": "dry", "car_known": True,
                "runs": 3, "at": DAY, "fig": {"fuel_per_lap": {"v": 2.6, "n": 9, "from": "measured", "at": DAY},
                                               "lap_s": {"v": "fast", "n": 9, "from": "measured", "at": DAY},
                                               "fuel_ratio_lap": {"v": 55.0, "n": 9, "from": "measured", "at": DAY},
                                               "wear_per_lap": {"v": True, "n": 9, "from": "measured", "at": DAY},
                                               "fade_s_per_lap": {"v": 0.03, "n": "many", "from": "guess", "at": DAY},
                                               "capacity_l": {"v": 100.0, "n": -4, "from": "game", "at": "yesterday"},
                                               "made_up": {"v": 1.0, "n": 1, "from": "measured", "at": DAY}}}
        rows = [good, "a row", 7, None, [], dict(good, game="another game"), dict(good, car=12), dict(good, at="20 Dec"),
                dict(good, kind="slick"), dict(good, track=None), dict(good, car="Car B", fig="none"),
                dict(good, car="Car C", runs="lots", fig={"fuel_per_lap": {"v": 2.7, "n": 1, "from": "measured", "at": DAY}})]
        self.file.write_text(json.dumps({"v": 1, "cars": rows}), encoding="utf-8")
        book = datarun.CarBook(self.folder)
        self.assertIsNone(book.problem)
        self.assertEqual(sorted(r["car"] for r in book.rows()), ["Car A", "Car C"])
        e = book.entry("lmu", "Sebring", "Car A")
        self.assertEqual(e["runs"], 3)
        self.assertEqual(e["fig"], {"fuel_per_lap": {"v": 2.6, "n": 9, "from": "measured", "at": DAY},
                                    "capacity_l": {"v": 100.0, "n": None, "from": "game", "at": DAY}})
        self.assertEqual(book.entry("lmu", "Sebring", "Car C")["runs"], 1)

    def test_values_that_are_not_figures_are_refused_on_the_way_in(self):
        book = datarun.CarBook(self.folder)
        put = lambda **kw: book.put(**{**dict(game="lmu", track="Sebring", car="Car A", kind="dry", cls="GT3",  # noqa: E731
                                              fig={"fuel_per_lap": fig(2.6)}, at=DAY), **kw})
        for bad in (dict(game="pacman"), dict(game=None), dict(track=""), dict(track=None), dict(track=7), dict(kind="slick"),
                    dict(at="20/12/2026"), dict(at=None), dict(at="2026-13-01"), dict(at=20261220), dict(fig=None),
                    dict(fig={}), dict(fig="2.6"), dict(fig={"fuel_per_lap": fig("2.6")}), dict(fig={"fuel_per_lap": fig(-1.0)}),
                    dict(fig={"fuel_per_lap": fig(float("nan"))}), dict(fig={"fuel_per_lap": fig(True)}),
                    dict(fig={"fuel_per_lap": fig(10 ** 400)}), dict(fig={"fuel_per_lap": fig(2.6, src="assumed")}),
                    dict(fig={"fuel_per_lap": fig(2.6, src=None)}), dict(fig={"not_a_figure": fig(2.6)}),
                    dict(car=None, cls=None), dict(car="///", cls=":::")):
            with self.subTest(bad=bad):
                self.assertFalse(put(**bad))
        self.assertFalse(self.file.exists())                    # nothing was written for any of them
        # One bad figure among good ones is dropped alone; a count that is not a count is not kept.
        self.assertTrue(put(fig={"fuel_per_lap": fig(2.6, n="nine"), "lap_s": fig(-5.0), "fade_s_per_lap": 0.03}))
        e = book.entry("lmu", "Sebring", "Car A")
        self.assertEqual(e["fig"], {"fuel_per_lap": {"v": 2.6, "n": None, "from": "measured", "at": DAY},
                                    "fade_s_per_lap": {"v": 0.03, "n": None, "from": "measured", "at": DAY}})

    def test_a_car_whose_model_is_not_known_is_kept_under_its_class_and_says_so(self):
        book = datarun.CarBook(self.folder)
        self.assertTrue(book.put("lmu", "Sebring", None, "dry", "GT3", {"fuel_per_lap": fig(2.6)}, DAY))
        self.assertTrue(book.put("lmu", "Monza", "GT3", "dry", "GT3", {"fuel_per_lap": fig(2.7)}, DAY))
        self.assertTrue(book.put("lmu", "Spa", "Model GT3 Evo", "dry", "GT3", {"fuel_per_lap": fig(2.8)}, DAY))
        known = {r["track"]: (r["car"], r["car_known"]) for r in datarun.CarBook(self.folder).rows()}
        self.assertEqual(known, {"Sebring": ("GT3", False), "Monza": ("GT3", False), "Spa": ("Model GT3 Evo", True)})
        self.assertFalse(book.entry("lmu", "Sebring", "GT3")["car_known"])

    def test_the_track_is_kept_by_its_short_name(self):
        book = datarun.CarBook(self.folder)
        long = "Circuit\tde la <Sarthe> | 24h"
        self.assertTrue(book.put("lmu", long, "Car A", "dry", "GT3", {"fuel_per_lap": fig(2.6)}, DAY))
        self.assertEqual(book.rows()[0]["track"], raceplan.short_name(long))
        self.assertNotIn("|", book.rows()[0]["track"])
        self.assertIsNotNone(book.entry("lmu", long, "Car A"))
        self.assertIsNotNone(book.entry("lmu", raceplan.short_name(long), "Car A"))

    def test_the_file_holds_no_names_no_paths_and_only_the_keys_it_is_meant_to(self):
        book = datarun.CarBook(self.folder)
        fig_in = {"fuel_per_lap": dict(fig(2.6), driver="Someone", path=str(self.folder)), "driver": "Someone",
                  "team": {"v": 1.0, "n": 1, "from": "measured"}}
        self.assertTrue(book.put("lmu", "D:\\games\\tracks/Sebring", "Model GT3 Evo #12\\x", "dry", "GT3", fig_in, DAY))
        text = self.file.read_text(encoding="utf-8")
        data = json.loads(text)
        self.assertEqual(set(data), {"v", "cars"})
        row = data["cars"][0]
        self.assertEqual(set(row), {"game", "track", "car", "cls", "kind", "car_known", "runs", "at",
                                    "track_temp_c", "air_temp_c", "fig", "sessions"})
        self.assertEqual(row["sessions"], {"60": None, "90": None})
        self.assertEqual(set(row["fig"]), {"fuel_per_lap"})
        self.assertEqual(set(row["fig"]["fuel_per_lap"]), {"v", "n", "from", "at"})
        for mark in ("\\", "/", ":\\", "#", "Someone", str(self.folder), self.folder.name, "driver", "team", "path"):
            self.assertNotIn(mark, text.replace('":', ""))
        self.assertLessEqual(len(row["car"]), datarun.CAR_MAX)
        self.assertLessEqual(len(row["track"]), raceplan.NAME_MAX)

    def test_the_track_and_air_temperature_of_the_run_are_kept_with_the_entry(self):
        book = datarun.CarBook(self.folder)
        self.assertTrue(book.put("lmu", "Sebring", "Car A", "dry", "GT3", {"fuel_per_lap": fig(2.6)}, DAY,
                                 temps={"track_temp_c": 31.04, "air_temp_c": 22.46}))
        e = datarun.CarBook(self.folder).entry("lmu", "Sebring", "Car A")
        self.assertEqual((e["track_temp_c"], e["air_temp_c"]), (31.0, 22.5))
        self.assertEqual((book.rows()[0]["track_temp_c"], book.rows()[0]["air_temp_c"]), (31.0, 22.5))
        # The next run's temperatures are the entry's (none given: none kept); nonsense is not a temperature.
        self.assertTrue(book.put("lmu", "Sebring", "Car A", "dry", "GT3", {"lap_s": fig(120.0)}, "2026-12-21",
                                 temps={"track_temp_c": "hot", "air_temp_c": 400.0}))
        e = datarun.CarBook(self.folder).entry("lmu", "Sebring", "Car A")
        self.assertEqual((e["track_temp_c"], e["air_temp_c"], e["at"], sorted(e["fig"])),
                         (None, None, "2026-12-21", ["fuel_per_lap", "lap_s"]))

    def test_every_entry_is_kept_for_good_however_many_there_are(self):
        # More than the 400 the book once kept: written in one go (one file write), then one more put.
        rows = [{"game": "lmu", "track": f"Track {n}", "car": "Car A", "cls": "GT3", "kind": "dry",
                 "car_known": True, "runs": 1, "at": "2025-01-01", "track_temp_c": 20.0 + n % 10, "air_temp_c": None,
                 "fig": {"fuel_per_lap": {"v": 2.6, "n": 9, "from": "measured", "at": "2025-01-01"}}} for n in range(450)]
        self.file.write_text(json.dumps({"v": datarun.BOOK_VERSION, "cars": rows}), encoding="utf-8")
        book = datarun.CarBook(self.folder)
        self.assertIsNone(book.problem)
        self.assertEqual(len(book.rows()), 450)
        self.assertTrue(book.put("lmu", "Sebring", "Car A", "dry", "GT3", {"fuel_per_lap": fig(2.7)}, DAY,
                                 temps={"track_temp_c": 31.0}))
        again = datarun.CarBook(self.folder)
        self.assertEqual(len(again.rows()), 451)
        self.assertIsNotNone(again.entry("lmu", "Track 0", "Car A"))            # the oldest is still there
        self.assertEqual(again.entry("lmu", "Track 7", "Car A")["track_temp_c"], 27.0)
        self.assertFalse(hasattr(datarun, "BOOK_MAX_CARS"))

    def test_a_put_that_would_make_the_file_too_large_to_read_is_refused_and_the_file_kept(self):
        book = datarun.CarBook(self.folder)
        self.assertTrue(book.put("lmu", "Sebring", "Car A", "dry", "GT3", {"fuel_per_lap": fig(2.6)}, DAY))
        before = self.file.read_bytes()
        with mock.patch.object(datarun, "BOOK_MAX_BYTES", len(before) + 10):
            self.assertFalse(book.put("lmu", "Monza", "Car B", "dry", "GT3", {"fuel_per_lap": fig(2.7)}, DAY))
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual([p.name for p in self.folder.iterdir()], [datarun.BOOK_NAME])
        self.assertEqual([r["car"] for r in datarun.CarBook(self.folder).rows()], ["Car A"])

    def test_the_newest_entry_on_any_kind_of_tyre(self):
        book = datarun.CarBook(self.folder)
        self.assertIsNone(book.newest("lmu", "Sebring", "Car A"))
        book.put("lmu", "Sebring", "Car A", "wet", "GT3", {"fuel_per_lap": fig(2.4)}, "2026-12-01")
        book.put("lmu", "Sebring", "Car A", "dry", "GT3", {"fuel_per_lap": fig(2.6)}, DAY)
        self.assertEqual(book.newest("lmu", "Sebring", "Car A")["kind"], "dry")
        self.assertIsNone(book.newest("lmu", "Monza", "Car A"))
        self.assertIsNone(book.newest("lmu", "Sebring", "Car B"))

    def test_two_writers_on_one_file_both_keep_their_runs(self):
        books = [datarun.CarBook(self.folder), datarun.CarBook(self.folder)]
        done = []

        def write(i):
            for n in range(12):
                done.append(books[i].put("lmu", "Sebring", f"Car {i} {n}", "dry", "GT3", {"fuel_per_lap": fig(2.0 + n / 10)}, DAY))

        threads = [threading.Thread(target=write, args=(i,), daemon=True) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
            self.assertFalse(t.is_alive())
        self.assertEqual((len(done), all(done)), (24, True))
        self.assertEqual(len(datarun.CarBook(self.folder).rows()), 24)
        self.assertEqual(len(books[0].rows()), 24)              # each sees what the other wrote
        self.assertEqual(len(books[1].rows()), 24)
        self.assertEqual([p.name for p in self.folder.iterdir()], [datarun.BOOK_NAME])     # no temporary file left

    def test_a_writer_that_read_the_file_earlier_does_not_lose_what_another_wrote_since(self):
        first, second = datarun.CarBook(self.folder), datarun.CarBook(self.folder)
        self.assertTrue(first.put("lmu", "Sebring", "Car A", "dry", "GT3", {"fuel_per_lap": fig(2.6)}, DAY))
        self.assertTrue(second.put("lmu", "Sebring", "Car B", "dry", "GT3", {"fuel_per_lap": fig(2.7)}, DAY))
        self.assertTrue(first.put("lmu", "Sebring", "Car B", "dry", "GT3", {"lap_s": fig(120.0)}, DAY))
        e = datarun.CarBook(self.folder).entry("lmu", "Sebring", "Car B")
        self.assertEqual((e["runs"], sorted(e["fig"])), (2, ["fuel_per_lap", "lap_s"]))
        self.assertEqual(len(second.rows()), 2)

    def test_with_no_folder_nothing_is_read_and_nothing_is_written(self):
        here = set(os.listdir(self.folder))
        with mock.patch.object(datarun.os, "replace", side_effect=AssertionError("a file was moved")), \
                mock.patch.object(datarun.Path, "write_text", side_effect=AssertionError("a file was written")), \
                mock.patch("builtins.open", side_effect=AssertionError("a file was opened")):
            for folder in (None, ""):
                book = datarun.CarBook(folder)
                self.assertIsNone(book.problem)
                self.assertFalse(book.put("lmu", "Sebring", "Car A", "dry", "GT3", {"fuel_per_lap": fig(2.6)}, DAY))
                self.assertIsNone(book.entry("lmu", "Sebring", "Car A"))
                self.assertEqual(book.rows(), [])
        self.assertEqual(set(os.listdir(self.folder)), here)

    def test_a_move_windows_refuses_for_a_moment_is_tried_again(self):
        book = datarun.CarBook(self.folder)
        real, calls = os.replace, []

        def replace(a, b):
            calls.append(1)
            if len(calls) == 1:
                raise PermissionError("in use")
            return real(a, b)

        with mock.patch.object(datarun.os, "replace", side_effect=replace), mock.patch.object(datarun.time, "sleep"):
            self.assertTrue(book.put("lmu", "Sebring", "Car A", "dry", "GT3", {"fuel_per_lap": fig(2.6)}, DAY))
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(datarun.CarBook(self.folder).rows()), 1)

    def test_a_save_the_disk_refuses_says_so_and_leaves_the_old_file_whole(self):
        book = datarun.CarBook(self.folder)
        book.put("lmu", "Sebring", "Car A", "dry", "GT3", {"fuel_per_lap": fig(2.6)}, DAY)
        before = self.file.read_bytes()
        with mock.patch.object(datarun.os, "replace", side_effect=PermissionError("in use")), \
                mock.patch.object(datarun.time, "sleep"):
            self.assertFalse(book.put("lmu", "Sebring", "Car B", "dry", "GT3", {"fuel_per_lap": fig(2.7)}, DAY))
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual([p.name for p in self.folder.iterdir()], [datarun.BOOK_NAME])
        self.assertEqual([r["car"] for r in book.rows()], ["Car A"])     # what was not saved is not shown as kept


# -- the fits ----------------------------------------------------------------------------------------

def two_stints(seed, *, per_l=0.03, fade=0.03, noise=0.2, loads=(96.0, 58.0), laps=(12, 12), burn=2.6, base=118.0):
    """Two stints of clean laps for a made-up car: (tyre age, lap time, fuel on board at mid lap)."""
    rnd = random.Random(seed)
    out = []
    for load, n in zip(loads, laps):
        rows = []
        for age in range(2, n + 2):              # (the out-lap is not a clean lap)
            fuel = load - burn * (age - 0.5)
            rows.append((age, base + fade * age + per_l * fuel + rnd.gauss(0.0, noise), fuel))
        out.append(rows)
    return out


class FuelRatioTests(unittest.TestCase):
    def test_the_ratio_is_the_thirstiest_recent_lap_with_the_margin_the_ratio_calls_carry(self):
        laps = [(2.50, 3.0), (2.55, 3.0), (2.52, 3.0), (2.58, 3.0), (2.55, 3.0), (2.54, 3.0)]
        got = datarun.fuel_ratio(laps, capacity_l=100.0)
        self.assertAlmostEqual(got["lap"], 2.58 / 3.0)
        self.assertEqual(got["n"], 6)
        # The margin is the engineer's own: fuel to last plans.RESERVE_LAPS longer than the energy.
        want = plans.stint_ratio(energy_to_pct=100.0, fuel_per_lap=got["fuel_per_lap"], energy_per_lap=3.0,
                                 lap_ratio=2.58 / 3.0, capacity_l=100.0)[0]
        self.assertEqual(got["say"], want)
        self.assertEqual(got["say"], 0.86)                      # never under the thirstiest lap
        self.assertFalse(got["capped"])
        # Laps all alike: the margin alone lifts the ratio over what a lap uses.
        same = datarun.fuel_ratio([(2.55, 3.0)] * 5, capacity_l=100.0)
        self.assertAlmostEqual(same["lap"], 0.85)
        self.assertEqual(same["say"], 0.86)                     # 0.85 + 0.15 lap of fuel over 100% is 0.8538: the next 0.01
        self.assertGreater(same["say"], same["lap"] + plans.RESERVE_LAPS * 2.55 / 100.0 - 1e-9)
        with mock.patch.object(plans, "RESERVE_LAPS", 2.0):     # the constant is the engineer's own, not a copy
            self.assertEqual(datarun.fuel_ratio([(2.55, 3.0)] * 5, capacity_l=100.0)["say"], 0.91)
        self.assertAlmostEqual(got["give"], (2.58 - 2.50) / 3.0 / 2.0)
        self.assertAlmostEqual(got["mid"], 2.545 / 3.0)

    def test_a_thirsty_lap_from_long_ago_no_longer_counts(self):
        laps = [(2.9, 3.0)] + [(2.55, 3.0)] * datarun.RATIO_LAPS
        self.assertAlmostEqual(datarun.fuel_ratio(laps)["lap"], 0.85)
        self.assertAlmostEqual(datarun.fuel_ratio(laps[:-1])["lap"], 2.9 / 3.0)

    def test_under_five_clean_laps_there_is_no_ratio(self):
        self.assertIsNone(datarun.fuel_ratio([(2.55, 3.0)] * 4))
        self.assertIsNone(datarun.fuel_ratio([]))
        self.assertIsNone(datarun.fuel_ratio(None))
        # Laps that used no fuel or no energy, or are not numbers, are not laps.
        self.assertIsNone(datarun.fuel_ratio([(2.55, 3.0)] * 4 + [(0.0, 3.0), (2.5, 0.0), (None, 3.0), ("a", "b"), 7, (2.5,)]))
        self.assertIsNotNone(datarun.fuel_ratio([(2.55, 3.0)] * 5))

    def test_the_ratio_never_goes_over_the_top_of_the_menu(self):
        got = datarun.fuel_ratio([(3.9, 3.0)] * 5, capacity_l=200.0, ratio_max=1.2)
        self.assertEqual((got["say"], got["capped"]), (1.2, True))
        self.assertAlmostEqual(got["lap"], 1.3)


class LoadFitTests(unittest.TestCase):
    def test_lap_time_per_litre_comes_out_within_a_fifth_of_the_truth_at_real_noise(self):
        for seed in range(1, 13):
            with self.subTest(seed=seed):
                got, why = datarun.load_fit(two_stints(seed))
                self.assertIsNone(why)
                self.assertLess(abs(got["fuel_s_per_l"] - 0.03), 0.2 * 0.03)
                self.assertLess(abs(got["fade_s_per_lap"] - 0.03), 0.03)
                self.assertEqual((got["n"], got["stints"]), (24, 2))
                self.assertAlmostEqual(got["gap_l"], 38.0, delta=1.0)
                self.assertLess(0.0, got["fuel_se"])
                self.assertLess(got["fuel_se"], 0.006)

    def test_heavy_tyre_fade_is_not_taken_for_the_fuels_effect(self):
        # Within a stint the fuel falls as the tyres age: a fit of lap time on fuel alone would mix the two.
        for seed in range(1, 7):
            with self.subTest(seed=seed):
                got, _ = datarun.load_fit(two_stints(seed, fade=0.12, noise=0.1))
                self.assertLess(abs(got["fuel_s_per_l"] - 0.03), 0.2 * 0.03)
                self.assertAlmostEqual(got["fade_s_per_lap"], 0.12, delta=0.02)

    def test_without_noise_the_fit_gives_the_truth_exactly(self):
        got, _ = datarun.load_fit(two_stints(1, per_l=0.021, fade=0.045, noise=0.0, base=101.0))
        self.assertAlmostEqual(got["fuel_s_per_l"], 0.021, places=6)
        self.assertAlmostEqual(got["fade_s_per_lap"], 0.045, places=6)
        self.assertAlmostEqual(got["base_s"], 101.0, places=4)

    def test_loads_too_close_give_no_figure_and_say_why(self):
        got, why = datarun.load_fit(two_stints(3, loads=(96.0, 90.0)))
        self.assertIsNone(got)
        self.assertIn("6 litres apart", why)
        self.assertIn("10 or more", why)
        # Just over the line is a figure, just under is not.
        self.assertIsNotNone(datarun.load_fit(two_stints(3, noise=0.0, loads=(96.0, 85.5)))[0])
        self.assertIsNone(datarun.load_fit(two_stints(3, noise=0.0, loads=(96.0, 86.5)))[0])

    def test_one_stint_or_a_stint_of_too_few_clean_laps_gives_no_figure(self):
        both = two_stints(4)
        for stints in ([both[0]], [both[0], both[1][:4]], [], None, [both[0], "laps"], [[(1, 2)], [None]]):
            with self.subTest(stints=str(stints)[:30]):
                got, why = datarun.load_fit(stints)
                self.assertIsNone(got)
                self.assertIn("two stints with 5 clean laps each", why)
        self.assertIsNotNone(datarun.load_fit([both[0], both[1][:5]])[0])

    def test_laps_that_cannot_tell_age_from_fuel_are_refused_and_never_divide_by_nothing(self):
        # Every lap at the same tyre age: there is no fade to see, and the sum would divide by zero.
        flat = [[(5, 121.0 + i * 0.01, 90.0) for i in range(6)], [(5, 120.0 + i * 0.01, 60.0) for i in range(6)]]
        got, why = datarun.load_fit(flat)
        self.assertIsNone(got)
        self.assertIn("cannot be told apart", why)
        # Every lap the same in every way: nothing to fit.
        got, why = datarun.load_fit([[(5, 121.0, 90.0)] * 6, [(5, 121.0, 90.0)] * 6])
        self.assertIsNone(got)
        self.assertIsNotNone(why)

    def test_a_figure_no_car_shows_is_not_kept(self):
        got, why = datarun.load_fit(two_stints(5, per_l=0.4, noise=0.0))
        self.assertIsNone(got)
        self.assertIn("not a figure a car shows", why)
        got, why = datarun.load_fit(two_stints(5, per_l=-0.05, noise=0.0))
        self.assertIsNone(got)

    def test_a_lap_lost_in_traffic_does_not_bend_the_fit(self):
        stints = two_stints(6, noise=0.05)
        age, t, fuel = stints[0][4]
        stints[0][4] = (age, t + 11.0, fuel)
        got, _ = datarun.load_fit(stints)
        self.assertEqual(got["n"], 23)
        self.assertLess(abs(got["fuel_s_per_l"] - 0.03), 0.2 * 0.03)

    def test_a_lap_a_few_seconds_slow_that_the_pace_rule_lets_through_is_left_out_of_the_fit(self):
        # A small spin: 3 s lost, under the 4 % (4.7 s) the pace rule takes out. Early in the heavy
        # stint it would pull the lap time per litre up by about a third; it is left out instead.
        for seed in range(1, 7):
            with self.subTest(seed=seed):
                stints = two_stints(seed, noise=0.05)
                age, t, fuel = stints[0][1]
                stints[0][1] = (age, t + 3.0, fuel)
                got, why = datarun.load_fit(stints)
                self.assertIsNone(why)
                self.assertEqual(got["n"], 23)
                self.assertLess(abs(got["fuel_s_per_l"] - 0.03), 0.1 * 0.03)
                self.assertLess(abs(got["fade_s_per_lap"] - 0.03), 0.01)
        # Ordinary laps are never cut: real noise, every seed, all 24 laps (the test above as well).
        self.assertEqual({datarun.load_fit(two_stints(seed))[0]["n"] for seed in range(1, 25)}, {24})

    def test_tyres_that_got_quicker_with_age_give_no_fade_but_still_the_fuel_figure(self):
        got, _ = datarun.load_fit(two_stints(7, fade=-0.02, noise=0.0))
        self.assertIsNone(got["fade_s_per_lap"])
        self.assertAlmostEqual(got["fuel_s_per_l"], 0.03, places=6)


class StandCheckTests(unittest.TestCase):
    def test_a_stand_more_than_three_seconds_from_the_games_estimate_replaces_it(self):
        got = datarun.stand_check(30.0, 20.0)
        self.assertEqual((got["replace"], got["v"], got["from"], got["diff_s"], got["scale"]), (True, 30.0, "measured", 10.0, 1.5))
        got = datarun.stand_check(15.9, 20.0)
        self.assertEqual((got["replace"], got["v"], got["from"]), (True, 15.9, "measured"))

    def test_a_stand_within_three_seconds_of_the_games_estimate_leaves_the_games_figure(self):
        for still in (20.0, 22.9, 17.1, 23.0, 17.0):
            with self.subTest(still=still):
                got = datarun.stand_check(still, 20.0)
                self.assertEqual((got["replace"], got["v"], got["from"], got["scale"]), (False, 20.0, "game", 1.0))
        self.assertTrue(datarun.stand_check(23.1, 20.0)["replace"])
        self.assertTrue(datarun.stand_check(16.9, 20.0)["replace"])

    def test_with_no_estimate_the_stand_measured_is_all_there_is_and_with_no_stand_there_is_nothing(self):
        got = datarun.stand_check(24.0, None)
        self.assertEqual((got["replace"], got["v"], got["from"], got["game_s"], got["diff_s"]), (False, 24.0, "measured", None, None))
        for still in (None, 0.0, -3.0, "long", True, float("nan")):
            self.assertIsNone(datarun.stand_check(still, 20.0))

    def test_the_games_own_pit_figures_add_up_the_way_the_plans_add_them(self):
        times = {"stationary_s": 6.0, "refuel_l_per_s": 2.0, "energy_pct_per_s": 4.0, "tyre_change_s": 20.0}
        self.assertAlmostEqual(datarun.stand_estimate(times, add_l=30.0, energy_added_pct=20.0, new_tyres=True), 6 + 15 + 20)
        self.assertAlmostEqual(datarun.stand_estimate(times, add_l=0.0, energy_added_pct=40.0, new_tyres=True), 10 + 20)
        self.assertAlmostEqual(datarun.stand_estimate(times, add_l=0.0, energy_added_pct=0.0, new_tyres=True), 20.0)
        self.assertAlmostEqual(datarun.stand_estimate(times, add_l=30.0), 21.0)
        # A figure the game did not give is the assumed one; with none of them there is no estimate.
        a = plans.Assumptions()
        self.assertAlmostEqual(datarun.stand_estimate({"tyre_change_s": 20.0}, add_l=22.0, new_tyres=True),
                               a.stationary_s + 22.0 / a.refuel_l_per_s + 20.0)
        for times in (None, {}, {"pit_lane_loss_s": 30.0}, "fast", {"tyre_change_s": "20"}):
            self.assertIsNone(datarun.stand_estimate(times, add_l=30.0, new_tyres=True))


# -- the run plan ------------------------------------------------------------------------------------

RATIO_CAR = dict(has_energy=True, capacity_l=100.0, fuel_per_lap=2.6, energy_per_lap=3.0)
LITRES_CAR = dict(has_energy=False, capacity_l=60.0, fuel_per_lap=2.7)


def planned(minutes, car, lap_s, **start_kw):
    """(the start load, the run, the stop's load) for a session of this length."""
    start = datarun.start_load(**car, **start_kw)
    run = datarun.run_plan(time_left_s=minutes * 60.0, lap_s=lap_s, reach_laps=start["full_laps"],
                           load_l=start["fuel_l"], fuel_per_lap=car["fuel_per_lap"])
    stop = datarun.stop_load(stint_laps=run["laps"][1], **car, **start_kw)
    return start, run, stop


class RunPlanTests(unittest.TestCase):
    def test_a_60_minute_session_for_an_energy_and_ratio_car(self):
        start, run, stop = planned(60, RATIO_CAR, 121.0, ratio_set=0.99)
        self.assertEqual(start, {"energy_pct": 100, "energy_laps": 33.3, "fuel_ratio": 0.99, "fuel_l": 99.0,
                                 "fuel_laps": 38.1, "ratio_from": "menu", "full_laps": 33.3})
        # 29 laps fit in the hour, one is kept for the stop: 28, half each.
        self.assertEqual(run, {"laps": [14, 14], "stop_lap": 14, "end_lap": 28, "session_laps": 28})
        self.assertEqual((stop["energy_to_pct"], stop["fuel_ratio"], stop["new_tyres"]), (47, 0.99, True))
        self.assertLess(stop["energy_to_pct"], start["energy_pct"])
        self.assertLess(stop["fuel_l"], start["fuel_l"] - datarun.LOAD_GAP_L)

    def test_a_90_minute_session_for_an_energy_and_ratio_car(self):
        start, run, stop = planned(90, RATIO_CAR, 121.0, ratio_set=0.99)
        self.assertEqual(run, {"laps": [22, 21], "stop_lap": 22, "end_lap": 43, "session_laps": 43})
        self.assertEqual((stop["energy_to_pct"], stop["energy_laps"], stop["new_tyres"]), (68, 22.7, True))
        self.assertLess(stop["energy_to_pct"], start["energy_pct"])
        self.assertAlmostEqual(stop["fuel_l"], 67.3)             # energy x ratio
        self.assertLess(stop["fuel_l"], start["fuel_l"] - datarun.LOAD_GAP_L)

    def test_a_60_minute_session_for_a_litres_car(self):
        start, run, stop = planned(60, LITRES_CAR, 100.0)
        self.assertEqual(start, {"energy_pct": None, "energy_laps": None, "fuel_ratio": None, "fuel_l": 60.0,
                                 "fuel_laps": 22.2, "ratio_from": None, "full_laps": 22.2})
        # 35 laps: 18 first, then no more than leaves the second load clearly lighter than the first.
        self.assertEqual(run, {"laps": [18, 15], "stop_lap": 18, "end_lap": 33, "session_laps": 35})
        self.assertEqual((stop["energy_to_pct"], stop["fuel_ratio"], stop["new_tyres"]), (None, None, True))
        self.assertAlmostEqual(stop["fuel_l"], 44.6)             # 15 laps and the margin, to the next 0.1 L
        self.assertLess(stop["fuel_l"], start["fuel_l"] - datarun.LOAD_GAP_L)

    def test_a_90_minute_session_for_a_litres_car(self):
        start, run, stop = planned(90, LITRES_CAR, 100.0)
        # 53 laps allowed, but a full tank reaches 22.2: the first stint is 21, never more.
        self.assertEqual(run, {"laps": [21, 15], "stop_lap": 21, "end_lap": 36, "session_laps": 53})
        self.assertLessEqual(run["laps"][0], start["full_laps"] - datarun.FULL_LOAD_SPARE_LAPS)
        self.assertLess(stop["fuel_l"], start["fuel_l"] - datarun.LOAD_GAP_L)

    def test_the_first_stint_is_never_under_eight_laps_and_a_session_too_short_has_no_stop(self):
        run = datarun.run_plan(time_left_s=13 * 121.0 + 5, lap_s=121.0)      # 12 laps allowed
        self.assertEqual(run["laps"], [8, 4])
        self.assertIsNone(datarun.run_plan(time_left_s=12 * 121.0 + 5, lap_s=121.0))     # 11: no time for a stop
        self.assertIsNone(datarun.run_plan(time_left_s=600.0, lap_s=121.0))
        self.assertIsNone(datarun.run_plan(time_left_s=3600.0, lap_s=None))              # no lap time, no plan
        self.assertIsNone(datarun.run_plan(time_left_s=3600.0, lap_s=-4.0))

    def test_a_session_with_no_clock_is_planned_as_an_hour(self):
        for left in (None, 0, 0.0):
            self.assertEqual(datarun.run_plan(time_left_s=left, lap_s=121.0),
                             datarun.run_plan(time_left_s=3600.0, lap_s=121.0))

    def test_a_run_planned_again_part_way_counts_from_the_lap_the_car_is_on(self):
        # 6 laps done, back in the garage with 46 minutes left: the stop moves, the laps are counted on.
        run = datarun.run_plan(time_left_s=46 * 60.0, lap_s=121.0, laps_done=6)
        self.assertEqual(run, {"laps": [11, 10], "stop_lap": 17, "end_lap": 27, "session_laps": 21})
        # The first stint under way (6 laps of it done): the laps driven are part of it.
        run = datarun.run_plan(time_left_s=46 * 60.0, lap_s=121.0, laps_done=6, stint_done=6)
        self.assertEqual(run, {"laps": [14, 13], "stop_lap": 14, "end_lap": 27, "session_laps": 21})

    def test_the_start_load_uses_the_measured_ratio_before_the_menus(self):
        got = datarun.start_load(**RATIO_CAR, ratio_lap=0.8667, ratio_set=0.99, ratio_max=1.2)
        self.assertEqual((got["energy_pct"], got["fuel_ratio"], got["ratio_from"], got["fuel_l"]), (100, 0.88, "measured", 88.0))
        got = datarun.start_load(**RATIO_CAR, ratio_set=0.99)
        self.assertEqual((got["fuel_ratio"], got["ratio_from"], got["fuel_l"]), (0.99, "menu", 99.0))
        got = datarun.start_load(**RATIO_CAR)
        self.assertEqual((got["energy_pct"], got["fuel_ratio"], got["ratio_from"], got["fuel_l"]), (100, None, None, None))
        # The litres carried are never more than the tank holds.
        got = datarun.start_load(has_energy=True, capacity_l=96.0, fuel_per_lap=2.6, energy_per_lap=3.0, ratio_set=0.99)
        self.assertEqual((got["fuel_ratio"], got["fuel_l"]), (0.99, 96.0))
        # A ratio that is not one (the menu not read, a broken reading) is no ratio.
        for bad in ("0.99", True, -1.0, 40.0, float("nan")):
            self.assertIsNone(datarun.start_load(**RATIO_CAR, ratio_set=bad)["fuel_ratio"])

    def test_the_start_line_is_in_the_games_order(self):
        start = datarun.start_load(has_energy=True, capacity_l=96.0, fuel_per_lap=2.6, energy_per_lap=3.0,
                                   ratio_lap=0.82, ratio_max=1.2)
        self.assertEqual(start["ratio_from"], "measured")
        self.assertEqual(datarun.start_words(dict(start, fuel_ratio=0.99, fuel_l=96.0)), START_RATIO_CAR)
        self.assertEqual(datarun.start_words(datarun.start_load(**LITRES_CAR)), START_LITRES_CAR)
        # Only the pit menu's ratio (none measured yet): never said as the car's, nor the litres from it.
        menu = datarun.start_load(has_energy=True, capacity_l=96.0, fuel_per_lap=2.6, energy_per_lap=3.0, ratio_set=0.99)
        self.assertEqual(menu["ratio_from"], "menu")
        self.assertEqual(datarun.start_words(menu), START_MENU_CAR)
        self.assertEqual(datarun.load_words(menu), "Set virtual energy 100 percent. " + datarun.READ_RATIO_WORDS)
        # What is not known is left out, never guessed.
        self.assertEqual(datarun.start_words(datarun.start_load(**RATIO_CAR)),
                         "Practice data run. Virtual energy 100 percent, 33 laps. " + datarun.READ_RATIO_WORDS +
                         " One stop, I will call it.")
        self.assertEqual(datarun.start_words(datarun.start_load(has_energy=False)),
                         "Practice data run. Full tank. One stop, I will call it.")
        self.assertEqual(datarun.start_words(datarun.start_load(**LITRES_CAR), stop=False),
                         "Practice data run. Fuel 60 litres, 22 laps. Not enough time for a stop.")

    def test_the_words_use_no_km_per_hour_no_dash_and_no_product_name(self):
        said = [START_RATIO_CAR, START_LITRES_CAR, datarun.GARAGE_WORDS, datarun.DONE_WORDS, datarun.ENDED_WORDS,
                datarun.KEPT_WORDS] + [c[1] + c[3] for c in datarun.CHECKS] + [
            datarun.ratio_line(0.86, on=on, stop_ratio=0.86, tyres="All New Mediums") for on in (0.6, 0.86, 1.1)]
        for text in said:
            for bad in ("km/h", "kph", "\u2014", "\u2013", "Cl" + "aude", "pit this lap"):
                self.assertNotIn(bad.lower(), text.lower())
        self.assertEqual(datarun.ratio_line(0.86), "This car needs fuel ratio 0.86.")
        self.assertEqual(datarun.GARAGE_WORDS, "That was the garage, not a pit stop.")
        self.assertEqual(datarun.DONE_WORDS, "Data run complete.")


# -- the run -----------------------------------------------------------------------------------------

class ScriptCar:
    """A made-up car in a made-up practice session, fed to a DataRun the way the engineer feeds it:
    update() at every step, lap() at every line. The lap time is base + fade x tyre age + per litre
    x fuel on board, so what the run should find is known. No simulator, no clock."""

    def __init__(self, run, *, session_s=3600.0, base=118.0, burn=2.6, eburn=3.0, tank=100.0, menu_ratio=0.99,
                 fade=0.03, per_l=0.03, noise=0.0, seed=1, plan_lap_s=124.0, est_s=None, pit_times=None,
                 garage_flag=True, extra=None, known=True, corners=None):
        self.corners = corners                   # each corner's wear a lap, FL FR RL RR (None: the worst only)
        self.run, self.session_s, self.base, self.burn, self.eburn, self.tank = run, session_s, base, burn, eburn, tank
        self.known = known                       # the burn fed is this session's own (else a first run's)
        self.menu_ratio, self.fade, self.per_l, self.noise = menu_ratio, fade, per_l, noise
        self.plan_lap_s, self.est_s, self.pit_times, self.garage_flag = plan_lap_s, est_s, pit_times, garage_flag
        self.extra = dict(extra or {})           # more to feed at every update
        self.rnd = random.Random(seed)
        self.t, self.laps, self.age, self.set_n = 0.0, 0, 0, 0
        self.fuel, self.energy = 0.0, (None if eburn is None else 0.0)
        self.in_pit = self.garage = True         # it starts in the garage
        self.out_lap = True
        self.words, self.plans, self.phases, self.box_lap = [], [], [], None
        self.stop_ratio = None                   # the ratio the driver sets at the stop (None: as the stop asks)

    def collect(self):
        self.words += self.run.take_words()
        got = self.run.take_baseline()
        if got is not None:
            self.plans.append(got[0])
            self.box_lap = got[0]["stop_laps"][0] if got[0] else None
        if not self.phases or self.phases[-1] != self.run.phase:
            self.phases.append(self.run.phase)

    def tick(self, dt=0.0, **over):
        self.t += dt
        kw = dict(laps=self.laps, in_pit=self.in_pit, in_garage=self.garage if self.garage_flag else None,
                  entry_seen=True, standing=False, elapsed_s=self.t, time_left_s=max(0.0, self.session_s - self.t),
                  over=self.t >= self.session_s, fuel_l=self.fuel, energy_pct=self.energy, capacity_l=self.tank,
                  tyre_age=self.age, tyre_set=self.set_n, lap_s=self.plan_lap_s, fuel_per_lap=self.burn,
                  energy_per_lap=self.eburn, ratio_set=self.menu_ratio if self.eburn else None,
                  ratio_max=1.2 if self.eburn else None, fuel_item=False if self.eburn else None,
                  est_stop_s=self.est_s, pit_times=self.pit_times, burn_measured=self.known)
        kw.update(self.extra)
        kw.update(over)
        self.run.update(**kw)
        self.collect()

    def set_car(self):
        """The driver sets the car in the garage as the run says."""
        start = self.run.state()["start"]
        if self.energy is not None:
            self.energy = float(start["energy_pct"])
            self.menu_ratio = start["fuel_ratio"] or self.menu_ratio
            self.fuel = min(self.tank, self.energy * self.menu_ratio)
        else:
            self.fuel = float(start["fuel_l"])
        self.age, self.set_n = 0, self.set_n + 1

    def leave(self):
        self.in_pit = self.garage = False
        self.out_lap = True
        self.tick(10.0)

    def lap_time(self, more=0.0):
        return self.base + self.fade * self.age + self.per_l * (self.fuel - self.burn / 2.0) + \
            self.rnd.gauss(0.0, self.noise) + more

    def use(self):
        self.fuel -= self.burn
        if self.energy is not None:
            self.energy -= self.eburn
        self.laps += 1

    def lap(self, more=0.0, clean=None):
        """One lap on the track, to the line."""
        self.age += 1
        t = self.lap_time(more + (8.0 if self.out_lap else 0.0))
        self.tick(t / 2.0)
        self.use()
        self.tick(t / 2.0)
        self.run.lap(lap=self.laps, lap_s=t, clean=(not self.out_lap) if clean is None else clean, fuel_l=self.fuel,
                     fuel_used_l=self.burn, energy_used=self.eburn, tyre_age=self.age,
                     wear=max(w for w in self.corners if w) if self.corners else 1.9, wear_corners=self.corners)
        self.out_lap = False
        self.collect()

    def box(self, stand_s=18, serve=True, garage_after=False):
        """The lap in, the stop as the run's state says to take it, and out of the pit lane."""
        self.age += 1
        t = self.lap_time(20.0)
        self.tick(t * 0.9)
        self.in_pit = True
        self.tick(t * 0.1 - 1.0)                 # in the pit lane, moving
        self.use()
        self.tick(1.0)                           # over the line, in the lane
        self.run.lap(lap=self.laps, lap_s=t, clean=False, fuel_l=self.fuel, fuel_used_l=self.burn,
                     energy_used=self.eburn, tyre_age=self.age, wear=1.9)
        self.collect()
        stop = self.run.state()["stop"] or {}
        for _ in range(int(stand_s) if serve else 0):
            self.tick(1.0, standing=True)
        if serve:
            if self.energy is not None and stop.get("energy_to_pct") is not None:
                ratio = self.stop_ratio or stop.get("fuel_ratio") or self.menu_ratio
                self.fuel = max(self.fuel, min(self.tank, stop["energy_to_pct"] * ratio))
                self.energy = max(self.energy, float(stop["energy_to_pct"]))
            elif stop.get("fuel_l") is not None:
                self.fuel = max(self.fuel, stop["fuel_l"])
            self.age, self.set_n = 0, self.set_n + 1
        self.tick(2.0)                           # rolling down the lane again
        if garage_after:
            self.garage = True
            self.tick(1.0)
            self.tick(5.0)
        self.in_pit = self.garage = False
        self.out_lap = True
        self.tick(8.0)

    def to_garage(self, **over):
        """Back to the garage by the menu, from wherever the car is."""
        self.in_pit = self.garage = True
        self.tick(1.0, **over)

    def session(self, until=None, max_laps=150):
        """Drive as the run says until it is done, or until `until` laps are completed."""
        for _ in range(max_laps):
            if self.run.phase == "done" or (until is not None and self.laps >= until):
                return self
            if self.in_pit:
                self.tick(1.0)
                self.set_car()
                self.leave()
            elif self.session_s - self.t < self.base + 12.0:
                self.tick(self.session_s - self.t + 1.0)        # the clock runs out
            elif self.box_lap is not None and self.laps + 1 >= self.box_lap:
                self.box()
            else:
                self.lap()
        raise AssertionError(f"the run did not end: phase {self.run.phase} after {self.laps} laps")


def new_run(**kw):
    return datarun.DataRun(**{**dict(game="lmu", track="Sebring", car="Model GT3 Evo", cls="GT3"), **kw})


# -- each corner's wear and the tyre names (the Race Day Brief) ---------------------------------------

CORNERS = [1.2, 1.9, 0.8, 0.9]             # FL FR RL RR: the front right wears fastest
NAMES = {"tyre_name": "Medium", "tyre_list": ["Medium", "Wet"]}


class CornerWearTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)

    def test_a_run_measures_each_corner_beside_the_worst_tyre_and_the_tyre_names(self):
        run = new_run()
        ScriptCar(run, corners=CORNERS, extra=NAMES).session()
        got = run.result()
        self.assertEqual([got["fig"][n]["v"] for n in raceplan.CORNER_FIGURES], CORNERS)
        self.assertEqual({got["fig"][n]["from"] for n in raceplan.CORNER_FIGURES}, {"measured"})
        self.assertEqual(got["fig"]["wear_per_lap"]["v"], 1.9)          # the worst tyre, kept for older readers
        self.assertEqual(got["tyres"], {"tyre_name": "Medium", "tyres": ["Medium", "Wet"]})
        book = datarun.CarBook(self.folder)
        self.assertTrue(book.put(got["game"], got["track"], got["car"], got["kind"], got["cls"], got["fig"], DAY,
                                 session=got["session"], run=got["run"], tyres=got["tyres"]))
        entry = datarun.CarBook(self.folder).entry("lmu", "Sebring", "Model GT3 Evo")
        self.assertEqual([entry["fig"][n]["v"] for n in raceplan.CORNER_FIGURES], CORNERS)
        self.assertEqual((entry["tyre_name"], entry["tyres"]), ("Medium", ["Medium", "Wet"]))
        # The race reads the figures it always read: the corners are for the Race Day Brief only.
        self.assertEqual(set(raceplan.figures(car_entry=entry)), set(raceplan.FIGURES))
        rows, was = datarun.read_book(self.folder)
        self.assertEqual(was, "ok")
        self.assertEqual((rows[0]["game"], rows[0]["track"], rows[0]["tyres"]), ("lmu", "Sebring", ["Medium", "Wet"]))

    def test_a_run_without_every_corner_is_the_worst_tyre_only(self):
        run = new_run()
        ScriptCar(run, corners=[1.2, None, 0.8, 0.9]).session()
        got = run.result()
        self.assertEqual(got["fig"]["wear_per_lap"]["v"], 1.2)
        self.assertFalse(set(got["fig"]) & set(raceplan.CORNER_FIGURES))
        self.assertEqual(got["tyres"], {})                              # no names given: none kept
        # The engineer's own rates for each corner, when it feeds them, are taken over the laps'.
        run = new_run()
        ScriptCar(run, corners=CORNERS, extra={"wear_rates": [1.0, 2.0, 0.5, None]}).session()
        got = run.result()
        self.assertEqual([got["fig"][n]["v"] for n in raceplan.CORNER_FIGURES], [1.0, 2.0, 0.5, 0.9])

    def test_the_book_keeps_the_corners_all_four_or_none_and_the_names_until_a_run_gives_new_ones(self):
        book = datarun.CarBook(self.folder)
        corners = {n: fig(v) for n, v in zip(raceplan.CORNER_FIGURES, CORNERS)}
        self.assertTrue(book.put("lmu", "Spa", "Model GT3 Evo", "dry", "LMGT3", {"wear_per_lap": fig(1.9), **corners},
                                 "2026-12-01", tyres={"tyre_name": "Medium", "tyres": ["Medium", "Wet", "wet", "", 7]}))
        entry = book.entry("lmu", "Spa", "Model GT3 Evo")
        self.assertEqual(entry["tyres"], ["Medium", "Wet"])            # checked: no repeat, no blank, no number
        # Three corners alone are not kept; the names stay when a run gives none.
        three = {n: fig(2.0) for n in raceplan.CORNER_FIGURES[:3]}
        self.assertTrue(book.put("lmu", "Spa", "Model GT3 Evo", "dry", "LMGT3", {"fuel_per_lap": fig(2.6), **three}, DAY))
        entry = book.entry("lmu", "Spa", "Model GT3 Evo")
        self.assertEqual([entry["fig"][n]["v"] for n in raceplan.CORNER_FIGURES], CORNERS)
        self.assertEqual((entry["tyre_name"], entry["tyres"]), ("Medium", ["Medium", "Wet"]))
        # A run that measures the worst tyre without the corners: the worst tyre only, never an older
        # run's corners beside it.
        self.assertTrue(book.put("lmu", "Spa", "Model GT3 Evo", "dry", "LMGT3", {"wear_per_lap": fig(2.4)}, DAY,
                                 tyres={"tyre_name": "Wet"}))
        entry = book.entry("lmu", "Spa", "Model GT3 Evo")
        self.assertFalse(set(entry["fig"]) & set(raceplan.CORNER_FIGURES))
        self.assertEqual((entry["tyre_name"], entry["tyres"]), ("Wet", ["Medium", "Wet"]))
        self.assertEqual(datarun.tyre_names({"tyres": [f"T{i}" for i in range(20)]})["tyres"],
                         [f"T{i}" for i in range(datarun.TYRES_MAX)])

    def test_an_older_book_still_loads_and_has_the_worst_tyre_only(self):
        # A book as 0.7.4 wrote it: one wear figure, no corners, no tyre names.
        old = {"game": "lmu", "track": "Spa", "car": "Model GT3 Evo", "cls": "LMGT3", "kind": "dry", "car_known": True,
               "runs": 2, "at": DAY, "track_temp_c": 24.0, "air_temp_c": 18.0,
               "fig": {"fuel_per_lap": fig(2.6), "wear_per_lap": fig(1.9), "capacity_l": fig(100.0, None, "game")},
               "sessions": {"60": DAY, "90": None}}
        (self.folder / datarun.BOOK_NAME).write_text(json.dumps({"v": datarun.BOOK_VERSION, "cars": [old]}), encoding="utf-8")
        entry = datarun.CarBook(self.folder).entry("lmu", "Spa", "Model GT3 Evo")
        self.assertEqual(entry["fig"]["wear_per_lap"]["v"], 1.9)
        self.assertNotIn("tyre_name", entry)
        self.assertNotIn("tyres", entry)
        rows, _ = datarun.read_book(self.folder)
        from race_engineer import raceday
        row = raceday.practice_rows(rows)[0]
        self.assertEqual((row["wear"], row["wear_words"]), ("worst", raceday.WORST_ONLY_WORDS))
        self.assertEqual(row["status"], "60 only: 90 not done yet.")

    def test_reading_the_book_for_the_brief_never_writes_or_moves_it(self):
        self.assertEqual(datarun.read_book(self.folder), ([], "none"))
        self.assertEqual(datarun.read_book(None), ([], "none"))
        path = self.folder / datarun.BOOK_NAME
        path.write_bytes(b"{not a car book")
        self.assertEqual(datarun.read_book(self.folder), ([], "damaged"))
        path.write_text(json.dumps({"v": datarun.BOOK_VERSION + 1, "cars": []}), encoding="utf-8")
        self.assertEqual(datarun.read_book(self.folder), ([], "version"))
        self.assertEqual([p.name for p in self.folder.iterdir()], [datarun.BOOK_NAME])     # never put aside
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["v"], datarun.BOOK_VERSION + 1)


class DataRunTests(unittest.TestCase):
    def test_a_whole_run_goes_through_its_phases_in_order_and_says_each_line_once(self):
        car = ScriptCar(new_run(), tank=96.0, burn=2.55).session()
        self.assertEqual(car.phases, ["garage", "run1", "box", "run2", "done"])
        self.assertEqual([k for k, _ in car.words], ["datarun_start", "datarun_seen", "datarun_ratio", "datarun_done"])
        self.assertEqual(car.words[0][1], START_60)
        self.assertEqual(car.words[1][1], SEEN_60)
        car.words.pop(1)
        self.assertEqual(car.words[1][1], "This car needs fuel ratio 0.86. You are on 0.99: the energy runs out before "
                                          "the fuel. Set 0.86 at the stop. All New Tyres.")
        self.assertEqual(car.words[2][1], "Data run complete. Measured fuel ratio 0.86, fuel use, tyre wear, tyre fade "
                                          "and lap time per litre. 60 minute session done. 90 minute session still to do.")
        self.assertTrue(car.run.complete)
        self.assertTrue(car.run.session_done)
        self.assertEqual(car.run.result()["session"], "60")
        self.assertFalse(car.run.active)
        self.assertEqual(car.laps, 28)                          # it ended at the end of its plan ...
        self.assertLess(car.t, car.session_s - 60.0)            # ... not because the clock ran out
        # Nothing more is said, however long it is fed afterwards.
        for _ in range(5):
            car.tick(1.0)
            car.run.end()
        self.assertEqual(len(car.words), 3)
        self.assertEqual(car.phases[-1], "done")
        # Both stints' loads as the car read them, the first never written over by the second.
        s = car.run.state()
        self.assertEqual(s["start"]["seen"], {"energy_pct": 47.0, "fuel_l": 46.5, "fuel_ratio": 0.99,
                                              "set_ratio": 0.99, "set_from": "menu"})
        self.assertEqual((s["stop"]["seen"]["fuel_ratio"], s["stop"]["seen"]["set_from"], s["ratio_on"]), (0.86, "said", 0.86))
        self.assertEqual(car.run.result()["start"], {"session": "60", "fill": "light", "ratio": 0.99, "ratio2": 0.86})

    def test_the_ratio_line_says_what_the_car_needs_what_it_is_on_and_the_stop(self):
        # The first real data run, a GT3 at Portimao: 3.36 % of energy and 2.73 L a lap, out of the
        # garage on 100 % and 60 L (a ratio of 0.60), the stop on lap 16. The line said "Fuel ratio
        # measured: 0.82." and nothing of the 0.60 the car was on.
        def drive(fuel_l, name="Medium"):
            run = new_run(track="Portimao")
            car = ScriptCar(run, burn=2.73, eburn=3.36, base=104.0, plan_lap_s=108.0,
                            extra={"tyre_name": name} if name else None)
            car.tick(1.0)
            car.energy, car.fuel, car.menu_ratio = 100.0, fuel_l, fuel_l / 100.0     # as the driver set it
            car.set_n += 1
            car.leave()
            while "datarun_ratio" not in [k for k, _ in car.words]:
                car.lap()
            return run, car

        run, car = drive(60.0)
        self.assertEqual(car.words[-1], ("datarun_ratio", "This car needs fuel ratio 0.82. You are on 0.60: the fuel runs "
                                                          "out before the energy. Set 0.82 at the stop. All New Mediums."))
        self.assertEqual((car.laps, run.phase), (6, "run1"))             # the out-lap and 5 clean laps
        stop = run.state()["stop"]
        self.assertEqual((stop["lap"], stop["fuel_ratio"], stop["new_tyres"]), (16, 0.82, True))  # what the box calls say
        self.assertEqual(run.state()["start"]["seen"], {"energy_pct": 100.0, "fuel_l": 60.0, "fuel_ratio": 0.6,
                                                        "set_ratio": 0.6, "set_from": "menu"})
        # On a ratio within 0.02 of the one needed: right. Higher: the energy runs out first.
        self.assertTrue(drive(83.0)[1].words[-1][1].startswith("This car needs fuel ratio 0.82. You are on 0.83: right. "
                                                               "Set 0.82 at the stop."))
        self.assertIn("You are on 0.95: the energy runs out before the fuel.", drive(95.0)[1].words[-1][1])
        # The compound not known: "All New Tyres".
        self.assertTrue(drive(60.0, name=None)[1].words[-1][1].endswith("Set 0.82 at the stop. All New Tyres."))
        # The words: the ratio on the car left out when it is not known, the stop when there is none to come.
        self.assertEqual(datarun.ratio_line(0.82), "This car needs fuel ratio 0.82.")
        self.assertEqual(datarun.ratio_line(0.8166, on=0.6049), "This car needs fuel ratio 0.82. You are on 0.60: "
                                                               "the fuel runs out before the energy.")
        self.assertEqual(datarun.ratio_line(0.82, on=0.80, stop_ratio=0.82, tyres="All New Wets"),
                         "This car needs fuel ratio 0.82. You are on 0.80: right. Set 0.82 at the stop. All New Wets.")
        self.assertEqual(datarun.ratio_line(0.82, on=0.79), "This car needs fuel ratio 0.82. You are on 0.79: "
                                                            "the fuel runs out before the energy.")
        # The car reads a ratio he was not given, or not the pit menu's: it says it is the car's figure.
        self.assertEqual(datarun.ratio_line(0.81, on=0.85, set_ratio=0.60, set_from="menu", stop_ratio=0.81),
                         "This car needs fuel ratio 0.81. The car reads 0.85, not the 0.60 in the pit menu: the energy "
                         "runs out before the fuel. Set 0.81 at the stop.")
        self.assertEqual(datarun.ratio_line(0.81, on=0.60, set_ratio=0.85, set_from="said"),
                         "This car needs fuel ratio 0.81. The car reads 0.60, not the 0.85 I gave: the fuel runs out "
                         "before the energy.")
        self.assertEqual(datarun.ratio_line(0.81, on=0.60, set_ratio=0.61, set_from="menu"),
                         "This car needs fuel ratio 0.81. You are on 0.60: the fuel runs out before the energy.")

    def test_the_figures_so_far_are_given_for_the_car_book_once_a_lap_and_at_the_stop(self):
        times = {"stationary_s": 8.0, "refuel_l_per_s": 2.2, "energy_pct_per_s": 2.5, "tyre_change_s": 18.0}
        run = new_run()
        car = ScriptCar(run, est_s=30.0, pit_times=times)
        self.assertIsNone(run.take_progress())
        car.session(until=2)                                    # the out-lap and one clean lap: nothing yet
        self.assertIsNone(run.take_progress())
        car.lap()                                               # two clean laps: the tyre wear
        got = run.take_progress()
        self.assertEqual(set(got), {"game", "track", "car", "cls", "kind", "fig", "temps", "session", "run", "tyres",
                                    "rules"})
        self.assertEqual(got["rules"], {"fuel_x": None, "wear_x": None})     # (no session settings fed)
        self.assertEqual((got["session"], got["run"]), (None, run.run_id))
        self.assertEqual({k for k, f in got["fig"].items() if f["from"] == "measured"}, {"wear_per_lap"})
        self.assertIsNone(run.take_progress())                  # once a lap
        car.tick(5.0)
        self.assertIsNone(run.take_progress())                  # (an update is not a lap)
        car.session(until=car.box_lap - 1)
        got = run.take_progress()
        self.assertIn("fuel_ratio_lap", got["fig"])
        self.assertIsNone(got["session"])
        car.box()                                               # the lap in, the stop and out
        got = run.take_progress()
        self.assertEqual(run.phase, "run2")
        self.assertEqual(got["fig"]["stationary_s"]["from"], "measured")      # the stop's own figures, at once
        self.assertIsNone(run.take_progress())
        car.session()
        self.assertIsNone(run.take_progress())                  # done: the result is the run's
        self.assertEqual((run.result()["run"], run.result()["session"]), (run.run_id, "60"))
        # Each run its own mark; a mark given is kept, one that is not one is not.
        self.assertNotEqual(new_run().run_id, new_run().run_id)
        self.assertEqual(new_run(run_id="00112233aabbccdd").run_id, "00112233aabbccdd")
        self.assertRegex(new_run(run_id="Someone").run_id, r"^[0-9a-f]{16}$")

    def test_a_run_ended_early_says_its_figures_are_kept_unless_there_is_no_car_book(self):
        for keeps, want in ((True, KEPT_STILL_TO_DO), (False, STILL_TO_DO)):
            run = new_run(keeps=keeps)
            ScriptCar(run).session(until=9)
            run.end()
            self.assertEqual(run.take_words()[-1][1], "Data run ended. Measured fuel ratio 0.88, fuel use and tyre wear." + want)
        # A run completed says it is complete (the screen's note says it was saved).
        run = new_run()
        car = ScriptCar(run).session()
        self.assertNotIn(datarun.KEPT_WORDS, car.words[-1][1])

    def test_a_90_minute_run_starts_full_and_tops_up_to_full_and_the_stop_is_called_earlier_when_needed(self):
        # A GT3 at 6.1 % of energy a lap (5.2 L) in a 90 minute session (the clock shows it: the 90
        # kind), nothing in the car book and no burn figure in the garage: it starts full and the plan
        # made there is 21 laps and 21. Once the burn is known the stop comes forward to lap 16 (all
        # 100% reaches), Bernie says so, and the second stint is no longer than a fill to 100% lasts.
        run = new_run()
        car = ScriptCar(run, session_s=5400.0, burn=5.2, eburn=6.1, menu_ratio=0.88,
                        extra={"fuel_per_lap": None, "energy_per_lap": None}, known=False)
        car.tick(1.0)
        s = run.state()
        self.assertEqual((s["session"], s["minutes"], s["start"]["energy_pct"], s["start"]["fill"]), ("90", None, 100, "full"))
        self.assertEqual(s["laps"]["plan"], [21, 21])
        self.assertTrue(car.words[0][1].startswith("Practice data run, 90 minutes. Virtual energy 100 percent."))
        car.session(until=1)
        car.extra = {}                                          # the burn of the first lap is known
        car.session(until=3)
        s = run.state()
        self.assertEqual(s["laps"]["plan"], [16, 16])
        self.assertEqual((s["stop"]["lap"], s["stop"]["energy_to_pct"], s["stop"]["fill"]), (16, 100, "full"))
        self.assertIn(("datarun_moved", "Box earlier, at the end of lap 16: the energy will not last to lap 21."),
                      car.words)
        car.session()
        s = run.state()
        self.assertEqual(s["phase"], "done")
        self.assertGreater(s["stop"]["fuel_added_l"], 40.0)     # the top-up put fuel in: the stop is measured
        self.assertGreater(s["stop"]["energy_added_pct"], 50.0)
        # Full and full: the loads are too close for the lap time per litre, left assumed and said why.
        check = {c["key"]: c for c in s["checks"]}["fuel_s_per_l"]
        self.assertEqual(check["state"], "assumed")
        self.assertIn("litres apart at the same tyre age", check["need"])
        self.assertEqual((run.session_done, run.result()["session"]), (True, "90"))
        self.assertTrue(car.words[-1][1].endswith("90 minute session done. 60 minute session still to do."))

    def test_a_lap_time_per_litre_the_noise_could_have_made_is_not_kept_and_the_checklist_says_why(self):
        # Laps a second apart from one another: the fit gives anything from 0.008 to 0.057 s a litre
        # (the truth is 0.03), give or take 0.008 or more. None of it is kept as measured. At the
        # 0.2 s of real laps every seed is kept.
        for seed in range(1, 6):
            with self.subTest(seed=seed, noise=1.0):
                run = new_run()
                car = ScriptCar(run, noise=1.0, seed=seed).session()
                check = {c["key"]: c for c in run.state()["checks"]}["fuel_s_per_l"]
                self.assertEqual((check["state"], check["v"]), ("assumed", None))
                self.assertRegex(check["need"], r"^The laps gave 0\.0\d\d seconds a litre, give or take 0\.0\d\d: "
                                                r"too unsure to keep\.$")
                self.assertNotIn("fuel_s_per_l", run.result()["fig"])
                self.assertFalse(car.words[-1][1].endswith("lap time per litre."))
        for seed in range(1, 11):
            with self.subTest(seed=seed, noise=0.2):
                run = new_run()
                ScriptCar(run, noise=0.2, seed=seed).session()
                got = run.result()["fig"]["fuel_s_per_l"]
                self.assertEqual(got["from"], "measured")
                self.assertAlmostEqual(got["v"], 0.03, delta=0.006)

    def test_a_run_that_never_leaves_the_garage_says_it_never_started(self):
        run = new_run()
        car = ScriptCar(run)
        car.tick(1.0)
        car.tick(3700.0)                                        # the session runs out in the garage
        run.end()
        car.collect()
        self.assertEqual([k for k, _ in car.words], ["datarun_start", "datarun_done"])
        self.assertEqual(car.words[-1][1], "Data run ended. " + datarun.NOT_STARTED_WORDS)
        self.assertEqual(datarun.NOT_STARTED_WORDS, "It never started: it starts in the pits or the garage.")
        self.assertEqual(run.state()["note"], car.words[-1][1])

    def test_the_plan_handed_to_the_engineer_is_the_one_stop_and_is_taken_away_after_it(self):
        run = new_run()
        car = ScriptCar(run)
        self.assertIsNone(run.take_baseline())                  # nothing before the first update
        car.tick(1.0)
        self.assertEqual(car.plans, [{"key": "datarun", "name": "Practice data run", "shape": "even", "stop_laps": [14],
                                      "new_tyres": [True],
                                      "start": {"energy_pct": 47, "energy_laps": 15.7, "fuel_ratio": 0.99, "fuel_l": 46.5,
                                                "fuel_laps": 17.9}}])
        self.assertEqual(run.baseline(), car.plans[0])
        self.assertIsNone(run.take_baseline())                  # handed out once, not at every update
        car.tick(1.0)
        self.assertEqual(len(car.plans), 1)
        car.session(until=14)
        self.assertEqual(car.phases, ["garage", "run1", "box", "run2"])
        self.assertEqual(car.plans[1:], [None])                 # the stop is made: the plan is taken away
        self.assertIsNone(run.baseline())
        car.session()
        self.assertEqual(car.plans[1:], [None, None])           # ... and again when the run is done
        self.assertEqual(car.laps, 28)

    def test_the_state_shows_the_load_the_stop_the_laps_and_a_checklist_that_fills_in(self):
        run = new_run()
        car = ScriptCar(run)
        car.tick(1.0)
        s = run.state()
        self.assertEqual(set(s), {"on", "phase", "start", "stop", "laps", "checks", "note", "car", "car_known",
                                  "session", "minutes", "session_done", "sessions", "ratio_on"})
        self.assertIsNone(s["ratio_on"])                        # never the menu's: none until the car is read
        self.assertEqual((s["on"], s["phase"], s["car"], s["car_known"]), (True, "garage", "Model GT3 Evo", True))
        self.assertEqual((s["session"], s["minutes"], s["session_done"], s["sessions"]),
                         ("60", None, False, {"60": None, "90": None}))
        # The 60 kind starts light: the first stint's 14 laps and the margin, in the game's order.
        self.assertEqual(s["start"], {"energy_pct": 47, "energy_laps": 15.7, "fuel_ratio": 0.99, "fuel_l": 46.5,
                                      "fuel_laps": 17.9, "ratio_from": "menu", "fill": "light", "margin_laps": 1.5,
                                      "fill_why": None, "seen": None, "how": None})
        # ... and the stop fills to 100% with four new tyres.
        self.assertEqual((s["stop"]["lap"], s["stop"]["energy_to_pct"], s["stop"]["new_tyres"], s["stop"]["made"],
                          s["stop"]["fill"]), (14, 100, True, False, "full"))
        self.assertGreater(s["stop"]["fuel_l"], s["start"]["fuel_l"] + 2 * datarun.LOAD_GAP_L)
        self.assertEqual(s["laps"], {"done": 0, "clean": 0, "plan": [14, 14]})
        self.assertEqual([c["key"] for c in s["checks"]], [c[0] for c in datarun.CHECKS])
        for c in s["checks"]:
            self.assertEqual(set(c), {"key", "label", "state", "v", "unit", "n", "need"})
        states = {c["key"]: c["state"] for c in s["checks"]}
        self.assertEqual({states.pop("capacity_l"), states.pop("fuel_ratio_max")}, {"game"})
        self.assertEqual(set(states.values()), {"waiting"})
        self.assertIn("Set the car as shown", s["note"])

        car.session(until=7)                                    # the out-lap and six clean laps
        s = run.state()
        self.assertEqual((s["phase"], s["laps"]["done"], s["laps"]["clean"]), ("run1", 7, 6))
        self.assertEqual(s["start"]["seen"], {"energy_pct": 47.0, "fuel_l": 46.5, "fuel_ratio": 0.99,
                                              "set_ratio": 0.99, "set_from": "menu"})
        self.assertEqual((s["start"]["how"], s["ratio_on"]), ("light", 0.99))
        got = {c["key"]: c for c in s["checks"]}
        self.assertEqual((got["fuel_ratio_lap"]["state"], got["fuel_ratio_lap"]["v"], got["fuel_ratio_lap"]["n"]), ("measured", 0.88, 6))
        self.assertEqual((got["fuel_per_lap"]["state"], got["fuel_per_lap"]["v"]), ("measured", 2.6))
        self.assertEqual((got["energy_per_lap"]["state"], got["energy_per_lap"]["v"]), ("measured", 3.0))
        self.assertEqual((got["wear_per_lap"]["state"], got["wear_per_lap"]["v"]), ("measured", 1.9))
        self.assertEqual(got["lap_s"]["state"], "measured")
        self.assertEqual((got["fuel_s_per_l"]["state"], got["fuel_s_per_l"]["v"]), ("waiting", None))
        self.assertEqual(got["stand"]["state"], "waiting")
        self.assertEqual(s["note"], "Stint 1 of 2. Box at the end of lap 14.")
        self.assertEqual(s["stop"]["fuel_ratio"], 0.88)          # the stop now uses the ratio measured

        car.session(until=13)
        self.assertEqual((run.phase, run.state()["note"]), ("box", "Box this lap: the data run's stop."))
        car.session()
        s = run.state()
        self.assertEqual((s["phase"], s["laps"]["done"], s["laps"]["plan"]), ("done", 28, [14, 14]))
        self.assertEqual((s["stop"]["made"], s["stop"]["lap"], s["stop"]["new_tyres"], s["stop"]["still_s"]), (True, 14, True, 18.0))
        got = {c["key"]: c for c in s["checks"]}
        self.assertEqual((got["fuel_s_per_l"]["state"], got["fuel_s_per_l"]["v"], got["fuel_s_per_l"]["n"]), ("measured", 0.03, 25))
        self.assertEqual((got["fade_s_per_lap"]["state"], got["fade_s_per_lap"]["v"]), ("measured", 0.03))
        self.assertEqual((got["stand"]["state"], got["stand"]["v"]), ("measured", 18.0))
        # What the run was never given stays unmeasured, and says so.
        self.assertEqual((got["pit_lane_loss_s"]["state"], got["cold_tyre_s"]["state"]), ("assumed", "assumed"))
        self.assertTrue(s["note"].startswith("Data run complete."))
        self.assertGreater(s["stop"]["energy_added_pct"], 40.0)  # the fill put energy and fuel in
        self.assertGreater(s["stop"]["fuel_added_l"], 40.0)
        self.assertEqual((s["session_done"], s["sessions"]), (True, {"60": None, "90": None}))   # (no day was given)
        json.dumps(s)                                           # plain enough to be sent to the page

    def test_the_result_keeps_the_mean_track_and_air_temperature_of_the_counted_laps(self):
        run = new_run()
        real = run.lap

        def lap(**kw):                           # 31 C on every counted lap, 50 C on the others
            return real(**kw, track_temp_c=31.0 if kw.get("clean") else 50.0, air_temp_c=20.0)

        run.lap = lap
        ScriptCar(run, noise=0.2, seed=4).session()
        self.assertEqual(run.result()["temps"], {"track_temp_c": 31.0, "air_temp_c": 20.0})
        with tempfile.TemporaryDirectory() as folder:
            book = datarun.CarBook(folder)
            self.assertTrue(book.put(**run.result(), at=DAY))
            e = book.entry("lmu", "Sebring", "Model GT3 Evo")
            self.assertEqual((e["track_temp_c"], e["air_temp_c"]), (31.0, 20.0))

    def test_the_result_is_made_once_at_the_end_and_goes_into_the_car_book(self):
        run = new_run()
        car = ScriptCar(run, noise=0.2, seed=4)
        car.session(until=20)
        self.assertEqual(run.phase, "run2")
        self.assertIsNone(run.result())                         # never while the run is on
        self.assertIsNone(run.take_result())
        car.session()
        got = run.result()
        self.assertEqual({k: got[k] for k in ("game", "track", "car", "cls", "kind")},
                         {"game": "lmu", "track": "Sebring", "car": "Model GT3 Evo", "cls": "GT3", "kind": "dry"})
        self.assertEqual(set(got), {"game", "track", "car", "cls", "kind", "fig", "temps", "session", "run", "tyres",
                                    "start", "rules"})
        self.assertEqual(got["start"], {"session": "60", "fill": "light", "ratio": 0.99, "ratio2": 0.88})
        self.assertEqual(got["tyres"], {})                      # (this made-up car never names its tyres)
        self.assertEqual(got["run"], run.run_id)                # the run's own mark: one run in the car book
        self.assertEqual(got["session"], "60")                  # completed by its plan: the 60 minute session
        self.assertTrue(set(got["fig"]) <= set(raceplan.FIGURES))
        self.assertEqual({f["from"] for f in got["fig"].values()}, {"measured", "game"})
        self.assertEqual({k for k, f in got["fig"].items() if f["from"] == "game"}, {"capacity_l", "fuel_ratio_max"})
        # (Seed 4's laps give a fade of 0.011 s, give or take 0.012: too unsure to keep, and said so.)
        self.assertEqual({k for k, f in got["fig"].items() if f["from"] == "measured"},
                         {"lap_s", "fuel_per_lap", "energy_per_lap", "fuel_ratio_lap", "wear_per_lap", "fuel_s_per_l"})
        fade = next(c for c in run.state()["checks"] if c["key"] == "fade_s_per_lap")
        self.assertEqual(fade["state"], "assumed")
        self.assertTrue(fade["need"].endswith("too unsure to keep."))
        self.assertLess(abs(got["fig"]["fuel_s_per_l"]["v"] - 0.03), 0.2 * 0.03)
        self.assertEqual(got["fig"]["fuel_s_per_l"]["n"], 25)    # 12 clean laps before the stop, 13 after
        self.assertAlmostEqual(got["fig"]["fuel_ratio_lap"]["v"], 2.6 / 3.0)     # the lap's own ratio: the margin is added when it is used
        self.assertAlmostEqual(got["fig"]["fuel_per_lap"]["v"], 2.6)
        self.assertEqual(run.take_result(), got)                # handed out once
        self.assertIsNone(run.take_result())
        got["fig"]["fuel_per_lap"]["v"] = 99.0                  # a copy
        self.assertAlmostEqual(run.result()["fig"]["fuel_per_lap"]["v"], 2.6)
        with tempfile.TemporaryDirectory() as folder:
            book = datarun.CarBook(folder)
            self.assertTrue(book.put(**run.result(), at=DAY))
            entry = book.entry("lmu", "Sebring", "Model GT3 Evo")
            self.assertEqual(sorted(entry["fig"]), sorted(run.result()["fig"]))
            self.assertEqual(entry["sessions"], {"60": DAY, "90": None})
            # How the run was loaded, so whether it counts stays decidable.
            self.assertEqual(entry["starts"], {"60": {"fill": "light", "ratio": 0.99, "ratio2": 0.88, "at": DAY}})
            figs = raceplan.figures(car_entry=entry)
            self.assertEqual((figs["fuel_s_per_l"]["from"], figs["capacity_l"]["from"]), ("measured", "game"))
            # The next run at this track starts on the ratio measured, with its margin, not the menu's,
            # and on the usual margin: the car book's burn is a measured one.
            again = new_run(car_entry=entry, minutes=90)
            ScriptCar(again, known=False).tick(1.0)
            start, stop = again.state()["start"], again.state()["stop"]
            self.assertEqual((start["fuel_ratio"], start["ratio_from"], start["fuel_l"]), (0.88, "measured", 88.0))
            self.assertEqual((stop["fuel_ratio"], stop["fuel_l"], again.state()["sessions"]), (0.88, 88.0, entry["sessions"]))
            light = new_run(car_entry=entry)
            ScriptCar(light, known=False).tick(1.0)
            self.assertEqual((light.state()["start"]["fill"], light.state()["start"]["margin_laps"]), ("light", 1.5))
            self.assertEqual(light.state()["start"]["ratio_from"], "measured")

    def test_a_litres_car_gets_litres_and_laps_and_no_ratio(self):
        run = new_run()
        car = ScriptCar(run, eburn=None, tank=60.0, burn=2.7, base=97.0, plan_lap_s=100.0).session()
        self.assertEqual(car.phases, ["garage", "run1", "box", "run2", "done"])
        self.assertEqual([k for k, _ in car.words], ["datarun_start", "datarun_seen", "datarun_done"])
        # A light start: the first stint and the margin in litres. Half of the 34 laps allowed (17) and
        # the margin would be 50 L, only 10 lighter than the 60 L tank: too close for the lap time per
        # litre. Stint 1 is cut to 15 laps, so 16.5 laps of 2.7 L (44.6) is 15 L lighter (light_enough).
        self.assertEqual(car.words[0][1], "Practice data run, 60 minutes. Fuel 45 litres, 16 laps. One stop, I will call it.")
        self.assertEqual(car.words[1][1], "The car reads 45 litres. Box at the end of lap 15.")
        self.assertEqual(car.words[2][1], "Data run complete. Measured fuel use, tyre wear, tyre fade and lap time "
                                          "per litre. 60 minute session done. 90 minute session still to do.")
        keys = [c["key"] for c in run.state()["checks"]]
        for gone in ("fuel_ratio_lap", "energy_per_lap", "fuel_ratio_max"):
            self.assertNotIn(gone, keys)
            self.assertNotIn(gone, run.result()["fig"])
        self.assertEqual(car.plans[0]["stop_laps"], [15])
        self.assertEqual(car.plans[0]["start"], {"fuel_l": 44.6, "fuel_laps": 16.5})
        self.assertEqual(run.state()["laps"]["plan"], [15, 19])
        stop = run.state()["stop"]
        # The stop fills the tank (60 L) with four new tyres.
        self.assertEqual((stop["made"], stop["energy_to_pct"], stop["fuel_l"], stop["fill"]), (True, None, 60.0, "full"))
        self.assertGreater(stop["fuel_added_l"], 40.0)
        self.assertIn("fuel_s_per_l", run.result()["fig"])
        # A bigger tank (100 L): the light start is 50 L lighter than the fill, and the lap time per
        # litre is measured.
        run = new_run()
        car = ScriptCar(run, eburn=None, tank=100.0, burn=2.7, base=97.0, plan_lap_s=100.0).session()
        self.assertEqual((run.state()["start"]["fuel_l"], run.state()["stop"]["fuel_l"]), (50.0, 100.0))
        self.assertAlmostEqual(run.result()["fig"]["fuel_s_per_l"]["v"], 0.03, places=4)
        self.assertEqual(car.words[-1][1], "Data run complete. Measured fuel use, tyre wear, tyre fade and lap time "
                                           "per litre. 60 minute session done. 90 minute session still to do.")

    def test_an_energy_reading_that_drops_out_for_a_moment_does_not_turn_the_car_into_a_litres_car(self):
        run = new_run()
        car = ScriptCar(run)
        car.tick(1.0)
        car.tick(1.0, energy_pct=None)                          # one reading missing
        self.assertEqual(run.state()["start"]["energy_pct"], 47)
        self.assertIn("fuel_ratio_lap", [c["key"] for c in run.state()["checks"]])
        self.assertEqual(len(car.words), 1)

    def test_going_back_to_the_garage_is_not_the_stop_and_the_stop_is_planned_again(self):
        run = new_run()
        car = ScriptCar(run).session(until=6)
        self.assertEqual((run.phase, car.plans[-1]["stop_laps"]), ("run1", [14]))
        car.lap()
        car.tick(60.0)
        car.to_garage()                                         # by the menu, part way round lap 8
        # The load to set is worked again (the ratio is measured now: 0.88, not the menu's 0.99; a light
        # start for the first stint that is left) and said with the line, so the driver does not set
        # the old one.
        self.assertEqual(car.words[-1], ("datarun_garage", "That was the garage, not a pit stop. Set virtual energy "
                                                           "35 percent. Fuel ratio 0.88. You should see 31 litres."))
        self.assertEqual(run.phase, "garage")
        s = run.state()
        self.assertTrue(s["note"].startswith("That was the garage, not a pit stop."))
        self.assertEqual((s["stop"]["made"], s["stop"]["lap"]), (False, car.plans[-1]["stop_laps"][0]))
        self.assertEqual(len(car.plans), 2)                     # a new plan was handed out ...
        self.assertGreater(car.plans[-1]["stop_laps"][0], 14)   # ... with the stop later, from where the session is
        self.assertEqual(car.plans[-1]["stop_laps"], [17])
        car.session()
        self.assertEqual(car.phases, ["garage", "run1", "garage", "run1", "box", "run2", "done"])
        # Out again after the garage: what the car reads then is said too (its own line).
        self.assertEqual([k for k, _ in car.words], ["datarun_start", "datarun_seen", "datarun_ratio", "datarun_garage",
                                                     "datarun_seen_g2", "datarun_done"])
        self.assertTrue(car.words[4][1].startswith("The car reads virtual energy 35 percent. Fuel ratio 0.88. 31 litres."),
                        car.words[4])
        self.assertTrue(car.words[-1][1].startswith("Data run complete."))
        self.assertTrue(run.state()["stop"]["made"])
        self.assertEqual(run.state()["stop"]["lap"], 17)
        self.assertAlmostEqual(run.result()["fig"]["fuel_s_per_l"]["v"], 0.03, places=4)

    def test_a_car_put_in_the_pits_without_driving_in_is_the_garage_too(self):
        # A game with no garage flag: the car is in the pits and its pit entry was not seen.
        run = new_run(game="iracing")
        car = ScriptCar(run, garage_flag=False).session(until=6)
        car.to_garage(entry_seen=False)
        self.assertEqual(car.words[-1][0], "datarun_garage")
        self.assertEqual(run.phase, "garage")

    def test_the_garage_line_is_said_once_however_often_the_car_goes_back(self):
        run = new_run()
        car = ScriptCar(run).session(until=4)
        car.to_garage()
        car.session(until=8)
        car.to_garage()
        self.assertEqual(run.phase, "garage")
        self.assertEqual([k for k, _ in car.words].count("datarun_garage"), 1)
        self.assertEqual([k for k, _ in car.words].count("datarun_start"), 1)

    def test_back_in_the_garage_with_no_time_left_the_run_ends_with_what_it_has(self):
        run = new_run()
        car = ScriptCar(run, session_s=2400.0).session(until=6)
        self.assertEqual((run.phase, car.plans[-1]["stop_laps"]), ("run1", [9]))
        car.tick(900.0)                                         # (the driver stood on the track a while)
        car.to_garage()
        self.assertEqual(run.phase, "done")
        self.assertEqual([k for k, _ in car.words], ["datarun_start", "datarun_seen", "datarun_ratio", "datarun_garage",
                                                     "datarun_done"])
        # (No tyre fade from one stint: within it the fuel falls as the tyres age, and with no lap time
        # per litre measured for this car the two cannot be told apart.)
        self.assertEqual(car.words[-1][1], "Data run ended. Measured fuel ratio 0.88, fuel use and tyre wear." + KEPT_STILL_TO_DO)
        self.assertFalse(run.complete)
        self.assertEqual(car.plans[-1], None)
        got = run.result()["fig"]
        self.assertIn("fuel_per_lap", got)
        self.assertNotIn("fuel_s_per_l", got)                   # one stint cannot give it
        self.assertFalse(run.state()["stop"] and run.state()["stop"].get("made"))

    def test_a_session_that_ends_early_ends_the_run_and_keeps_what_was_measured(self):
        run = new_run()
        car = ScriptCar(run).session(until=9)
        car.tick(1.0, over=True)                                # the session is over
        self.assertEqual(car.phases, ["garage", "run1", "done"])
        self.assertEqual(car.words[-1], ("datarun_done", "Data run ended. Measured fuel ratio 0.88, fuel use and tyre wear." + KEPT_STILL_TO_DO))
        self.assertEqual(run.state()["note"], "Data run ended. Measured fuel ratio 0.88, fuel use and tyre wear."
                         + STILL_TO_DO)                  # (the screen's note says what became of the write)
        self.assertEqual(car.plans[-1], None)                   # the plan is taken away
        self.assertEqual(sorted(k for k, f in run.result()["fig"].items() if f["from"] == "measured"),
                         ["energy_per_lap", "fuel_per_lap", "fuel_ratio_lap", "lap_s", "wear_per_lap"])
        got = {c["key"]: c for c in run.state()["checks"]}
        self.assertEqual((got["fuel_s_per_l"]["state"], got["fuel_s_per_l"]["need"]),
                         ("assumed", "Needs two stints with 5 clean laps each."))
        self.assertEqual((got["fade_s_per_lap"]["state"], got["fade_s_per_lap"]["need"]),
                         ("assumed", "Needs both stints for the lap time per litre, or a car book figure for it."))
        self.assertEqual(got["stand"]["state"], "assumed")
        self.assertEqual(got["fuel_per_lap"]["state"], "measured")

    def test_the_clock_running_out_in_the_second_stint_ends_a_run_that_is_still_complete(self):
        run = new_run()
        car = ScriptCar(run, session_s=3250.0, plan_lap_s=116.0).session()
        self.assertEqual(car.phases, ["garage", "run1", "box", "run2", "done"])
        self.assertLess(car.laps, car.run.state()["stop"]["lap"] + 14)
        self.assertTrue(run.complete)
        self.assertTrue(car.words[-1][1].startswith("Data run complete."))
        # ... but cut short by the session's end: not the 60 minute session completed by its plan.
        self.assertFalse(run.session_done)
        self.assertIsNone(run.result()["session"])
        self.assertTrue(car.words[-1][1].endswith(STILL_TO_DO))

    def test_the_driver_ending_the_run_gets_the_result_so_far_and_nothing_is_said_twice(self):
        run = new_run()
        car = ScriptCar(run).session(until=2)                   # the out-lap and one clean lap
        run.end()
        run.end()
        car.collect()
        self.assertEqual(run.phase, "done")
        self.assertEqual(car.words[-1], ("datarun_done", "Data run ended. Nothing could be measured: not enough clean laps."))
        self.assertEqual([k for k, _ in car.words].count("datarun_done"), 1)
        self.assertIsNone(run.result())                         # nothing measured: nothing for the car book
        self.assertEqual(car.plans[-1], None)
        run.lap(lap=3, lap_s=120.0, clean=True, fuel_l=80.0, fuel_used_l=2.6, energy_used=3.0, tyre_age=3)
        self.assertEqual(run.state()["laps"]["done"], 2)        # laps after the end are not the run's
        # Two clean laps are enough for the tyre wear, and then there is something to keep.
        run = new_run()
        car = ScriptCar(run).session(until=3)
        run.end()
        car.collect()
        self.assertEqual(car.words[-1], ("datarun_done", "Data run ended. Measured tyre wear." + KEPT_STILL_TO_DO))
        self.assertEqual([k for k, f in run.result()["fig"].items() if f["from"] == "measured"], ["wear_per_lap"])

    def test_a_stop_that_is_missed_is_planned_again_for_a_later_lap(self):
        # (A full start, the 90 kind: there is fuel to go on. A light start has none to spare.)
        run = new_run(minutes=90)
        car = ScriptCar(run).session(until=13)
        self.assertEqual((run.phase, car.box_lap), ("box", 14))
        car.lap()                                               # the driver stays out
        self.assertEqual(run.phase, "run1")
        self.assertEqual(car.plans[-1]["stop_laps"], [16])      # not the lap already begun: a lap's notice
        self.assertEqual(len(car.plans), 2)
        car.session()
        self.assertEqual((run.state()["stop"]["lap"], run.complete), (16, True))
        self.assertEqual(car.phases, ["garage", "run1", "box", "run1", "box", "run2", "done"])

    def test_a_stop_the_car_cannot_reach_is_brought_forward(self):
        run = new_run()
        car = ScriptCar(run)
        car.tick(1.0)
        self.assertEqual(car.box_lap, 14)
        car.set_car()
        car.fuel, car.energy = 30.0, 34.0                       # the driver left on far less than was said
        car.leave()
        self.assertEqual(car.plans[-1]["stop_laps"], [11])      # 11.3 laps of energy: box on lap 11, no later
        self.assertEqual(run.state()["stop"]["lap"], 11)
        self.assertEqual(car.words[-2], ("datarun_moved", "Box earlier, at the end of lap 11: the energy will not "
                                                          "last to lap 14."))
        # ... and the out-lap check says what the car reads, which runs out first and the lap.
        self.assertEqual(car.words[-1], ("datarun_seen", "The car reads virtual energy 34 percent. Fuel ratio 0.88. 30 "
                                                         "litres. Not the 0.99 in the pit menu: the run follows the car. "
                                                         "The energy runs out first. Box at the end of lap 11."))

    def test_driving_through_the_pit_lane_with_nothing_done_is_not_the_stop(self):
        run = new_run(minutes=90)                               # (a full start: fuel to go on after it)
        car = ScriptCar(run).session(until=13)
        car.box(serve=False)
        self.assertNotEqual(run.phase, "run2")
        self.assertFalse(run.state()["stop"]["made"])
        self.assertEqual(car.plans[-1]["stop_laps"], [16])      # still one stop to make
        car.session()
        self.assertTrue(run.complete)

    def test_a_stop_made_before_going_to_the_garage_still_counts(self):
        run = new_run()
        car = ScriptCar(run).session(until=13)
        car.box(garage_after=True)                              # serviced in its box, then the garage by the menu
        self.assertEqual(run.phase, "run2")
        self.assertTrue(run.state()["stop"]["made"])
        self.assertNotIn("datarun_garage", [k for k, _ in car.words])

    def test_standing_in_the_box_and_going_to_the_garage_before_anything_went_in_is_no_stop(self):
        run = new_run()
        car = ScriptCar(run).session(until=13)
        car.in_pit = True
        car.tick(100.0)                                         # into the pit lane ...
        car.tick(1.0, standing=True)                            # ... stood in its box, nothing done yet ...
        car.tick(1.0, standing=True)
        car.fuel, car.energy = 99.0, 100.0                      # ... and the garage puts the set-up's load back in
        car.to_garage()
        self.assertEqual(car.words[-1][0], "datarun_garage")
        self.assertEqual(run.phase, "garage")
        self.assertFalse(run.state()["stop"]["made"])

    def test_a_stand_far_from_the_games_estimate_replaces_the_games_pit_figures_for_this_car(self):
        times = {"stationary_s": 8.0, "refuel_l_per_s": 2.0, "energy_pct_per_s": 2.5, "tyre_change_s": 20.0}
        run = new_run()
        car = ScriptCar(run, est_s=20.0, pit_times=times).session(until=13)
        car.box(stand_s=30)
        car.session()
        stop = run.state()["stop"]
        self.assertEqual((stop["still_s"], stop["game_s"]), (30.0, 20.0))
        check = next(c for c in run.state()["checks"] if c["key"] == "stand")
        self.assertEqual((check["state"], check["v"]), ("measured", 30.0))
        self.assertIn("The game said 20.0 s", check["need"])
        got = run.result()["fig"]
        self.assertEqual(got["tyre_change_s"], {"v": 30.0, "n": 1, "from": "measured"})      # 20 s x 30/20
        self.assertEqual(got["stationary_s"], {"v": 12.0, "n": 1, "from": "measured"})
        self.assertAlmostEqual(got["refuel_l_per_s"]["v"], 2.0 / 1.5)
        self.assertAlmostEqual(got["energy_pct_per_s"]["v"], 2.5 / 1.5)

    def test_a_stand_the_game_estimated_well_keeps_the_games_pit_figures_as_the_games(self):
        times = {"stationary_s": 8.0, "refuel_l_per_s": 2.0, "energy_pct_per_s": 2.5, "tyre_change_s": 20.0}
        run = new_run()
        car = ScriptCar(run, est_s=20.0, pit_times=times).session(until=13)
        car.box(stand_s=22)
        car.session()
        check = next(c for c in run.state()["checks"] if c["key"] == "stand")
        self.assertEqual((check["state"], check["v"]), ("game", 22.0))
        self.assertIn("it agrees", check["need"])
        got = run.result()["fig"]
        self.assertEqual(got["tyre_change_s"], {"v": 20.0, "n": None, "from": "game"})
        self.assertEqual(got["refuel_l_per_s"], {"v": 2.0, "n": None, "from": "game"})

    def test_with_no_estimate_read_the_games_own_pit_figures_are_added_up_for_the_check(self):
        times = {"stationary_s": 8.0, "refuel_l_per_s": 2.0, "energy_pct_per_s": 2.5, "tyre_change_s": 20.0}
        run = new_run()
        car = ScriptCar(run, pit_times=times).session(until=13)
        car.box(stand_s=20)
        # The fill to 100% and four tyres, by the game's own figures: the longer of the energy and
        # the hose with the litres, and 20 s for the tyres.
        stop = run.state()["stop"]
        want = datarun.stand_estimate(times, add_l=stop["fuel_added_l"], energy_added_pct=stop["energy_added_pct"],
                                      new_tyres=True)
        self.assertEqual(stop["still_s"], 20.0)
        self.assertAlmostEqual(stop["game_s"], want, delta=0.11)
        self.assertAlmostEqual(want, max(stop["energy_added_pct"] / 2.5, 8.0 + stop["fuel_added_l"] / 2.0) + 20.0,
                               places=1)
        self.assertGreater(stop["energy_added_pct"], 50.0)

    def test_the_pit_lane_and_the_cold_lap_are_kept_once_the_stop_is_made(self):
        run = new_run()
        car = ScriptCar(run, extra={"lane_loss_s": 31.5, "cold_tyre_s": 1.2}).session(until=10)
        self.assertNotIn("pit_lane_loss_s", [c["key"] for c in run.state()["checks"] if c["state"] == "measured"])
        car.session()
        got = run.result()["fig"]
        self.assertEqual(got["pit_lane_loss_s"], {"v": 31.5, "n": 1, "from": "measured"})
        self.assertEqual(got["cold_tyre_s"], {"v": 1.2, "n": 1, "from": "measured"})
        self.assertEqual(car.words[-1][1], "Data run complete. Measured fuel ratio 0.88, fuel use, tyre wear, tyre fade, "
                                           "lap time per litre and the pit lane. 60 minute session done. "
                                           "90 minute session still to do.")

    def test_the_start_line_waits_a_moment_for_the_pit_menu_and_is_then_said_with_what_there_is(self):
        run = new_run()
        car = ScriptCar(run)
        car.tick(1.0, ratio_set=None)                           # the menu not read yet
        self.assertEqual(car.words, [])
        car.tick(1.0, ratio_set=0.99)
        self.assertEqual([k for k, _ in car.words], ["datarun_start"])
        # (The menu's ratio plans the load, but is never said as the car's.)
        self.assertEqual(car.words[0][1], START_60)
        # A menu that is never read: said without the ratio after the wait, never held for ever.
        run = new_run()
        car = ScriptCar(run)
        for _ in range(4):
            car.tick(1.0, ratio_set=None)
        self.assertEqual(car.words, [])
        car.tick(2.0, ratio_set=None)
        self.assertEqual(car.words, [("datarun_start", START_60)])

    def test_a_run_switched_on_out_on_the_track_asks_for_the_pits_first(self):
        run = new_run()
        car = ScriptCar(run)
        car.in_pit = car.garage = False
        car.fuel, car.energy = 80.0, 85.0
        car.tick(1.0)
        # Told once how the run begins (the engineer's own calls go on meanwhile).
        self.assertEqual((run.phase, car.words), ("garage", [("datarun_wait", "Data run: box to start it.")]))
        self.assertEqual(run.state()["note"], "Go to the pits or the garage to start the data run.")
        car.tick(1.0)
        self.assertEqual(len(car.words), 1)
        car.in_pit = True
        car.tick(1.0)
        self.assertEqual([k for k, _ in car.words], ["datarun_wait", "datarun_start"])

    def test_a_session_too_short_for_a_stop_says_so_and_measures_what_it_can(self):
        run = new_run()
        car = ScriptCar(run, session_s=1300.0).session()
        # (Too short for a stop: there is no first stint to start light for, and nothing more to say.)
        self.assertEqual(car.words[0][1], "Practice data run, 60 minutes. Virtual energy 100 percent, 33 laps. "
                                          + datarun.READ_RATIO_WORDS + " Not enough time for a stop.")
        self.assertEqual(car.plans, [None])                     # no stop was ever planned; the end takes nothing away twice
        self.assertEqual(car.phases, ["garage", "run1", "done"])
        self.assertIn("fuel_ratio_lap", run.result()["fig"])
        self.assertTrue(car.words[-1][1].startswith("Data run ended."))

    def test_with_no_lap_time_known_the_stop_is_planned_once_laps_are_driven(self):
        run = new_run()
        car = ScriptCar(run, plan_lap_s=None)
        car.tick(1.0)
        self.assertTrue(car.words[0][1].endswith("One stop, I will call it."))
        # No lap time: no first stint to start light for, so a full start, and said why.
        self.assertTrue(car.words[0][1].startswith("Practice data run, 60 minutes. Not enough known yet for a light "
                                                   "start: start full. Virtual energy 100 percent"), car.words[0])
        self.assertEqual(run.state()["start"]["fill"], "full")
        self.assertEqual(car.plans, [])                         # no lap time: no stop lap yet
        car.set_car()
        car.leave()
        self.assertIn("planned once a lap time is known", run.state()["note"])
        car.plan_lap_s = 121.5                                  # the engineer has one after a few laps
        car.session(until=3)
        self.assertEqual(len(car.plans), 1)
        self.assertEqual(car.plans[0]["stop_laps"], [14])
        car.session()
        self.assertTrue(run.complete)

    def test_a_car_whose_model_is_not_known_runs_under_its_class_and_never_takes_a_name_or_a_path(self):
        run = new_run(car=None)
        car = ScriptCar(run).session()
        self.assertEqual((run.result()["car"], run.result()["cls"], run.state()["car_known"]), ("GT3", "GT3", False))
        run = new_run(car="D:\\cars\\Model GT3 Evo|#7", track="Sebring\n| long")
        self.assertEqual((run.car, run.track), (raceplan.short_name("D:\\cars\\Model GT3 Evo|#7"),
                                                raceplan.short_name("Sebring\n| long")))
        for mark in ("\\", ":", "|", "#", "\n"):
            self.assertNotIn(mark, run.car + run.track)
        self.assertTrue(run.car_known)
        # Wrong kinds of thing for the names and the entry never raise.
        run = datarun.DataRun(game="pong", track=7, car=["x"], cls={}, kind="slick", car_entry="entry")
        self.assertEqual((run.game, run.track, run.car, run.cls, run.kind), (None, None, None, None, "dry"))
        ScriptCar(run).session(until=3)

    def test_numbers_that_are_not_numbers_never_raise(self):
        run = new_run()
        junk = ("x", None, True, float("nan"), float("inf"), -1.0, 10 ** 400, [], {})
        for i, bad in enumerate(junk):
            run.update(laps=bad, in_pit=bool(i % 2), in_garage=None, standing=bad, elapsed_s=bad, time_left_s=bad,
                       fuel_l=bad, energy_pct=bad, capacity_l=bad, tyre_age=bad, tyre_set=bad, lap_s=bad,
                       fuel_per_lap=bad, energy_per_lap=bad, ratio_set=bad, ratio_max=bad, fuel_item=bad,
                       still_s=bad, est_stop_s=bad, pit_times=bad, lane_loss_s=bad, cold_tyre_s=bad, wear_per_lap=bad)
            run.lap(lap=bad, lap_s=bad, clean=True, fuel_l=bad, fuel_used_l=bad, energy_used=bad, tyre_age=bad, wear=bad)
            json.dumps(run.state())
        run.end()
        self.assertEqual(run.phase, "done")


# -- the simulator's settings for a data run ---------------------------------------------------------

class DataRunMinutesTests(unittest.TestCase):
    """The session length chosen on Main's Practice Session button (60 or 90 minutes) is the run's
    planned session length: the game's clock wins when it shows less time left; with no clock the
    minutes take the place of DEFAULT_RUN_S. With none chosen the run is planned as it always was."""

    def garage_plan(self, minutes=None, *, clock_s=None):
        """The run's plan in the garage: (the stints, the stop lap). `clock_s` None: no clock."""
        run = new_run(minutes=minutes)
        extra = {} if clock_s is not None else {"time_left_s": None, "over": False}
        car = ScriptCar(run, session_s=clock_s or 99999.0, extra=extra)
        car.tick(1.0)
        st = run.state()
        return st["laps"]["plan"], (st["stop"] or {}).get("lap")

    def test_60_or_90_minutes_set_the_first_stint_and_the_stop_with_no_clock(self):
        # 124 s laps: an hour is 29 laps, one kept for the stop; an hour and a half 43.
        self.assertEqual(self.garage_plan(60), ([14, 14], 14))
        self.assertEqual(self.garage_plan(90), ([21, 21], 21))
        # None chosen and no clock: an hour, as ever (DEFAULT_RUN_S), the same as 60.
        self.assertEqual(self.garage_plan(None), self.garage_plan(60))
        self.assertEqual(datarun.DEFAULT_RUN_S, 3600.0)
        self.assertEqual(datarun.RUN_MINUTES, (60, 90))

    def test_a_game_clock_that_shows_less_time_wins(self):
        self.assertEqual(self.garage_plan(90, clock_s=3600.0), self.garage_plan(60, clock_s=3600.0))
        self.assertEqual(self.garage_plan(90, clock_s=3600.0), ([14, 14], 14))
        self.assertEqual(self.garage_plan(90, clock_s=1800.0), self.garage_plan(None, clock_s=1800.0))
        # A clock with more time on it than was chosen: the chosen length is the plan.
        self.assertEqual(self.garage_plan(60, clock_s=7200.0), ([14, 14], 14))
        self.assertNotEqual(self.garage_plan(None, clock_s=7200.0), ([14, 14], 14))

    def test_without_minutes_the_run_is_planned_on_the_clock_as_before(self):
        for clock in (1800.0, 3600.0, 5400.0, 7200.0):
            run = datarun.run_plan(time_left_s=clock - 1.0, lap_s=124.0, laps_done=0,
                                   reach_laps=33.3, reach2_laps=33.3)
            got = self.garage_plan(None, clock_s=clock)
            self.assertEqual(got, (run["laps"], run["stop_lap"]) if run else ([], None), clock)

    def test_only_60_or_90_are_taken(self):
        for minutes in (None, 45, 120, 0, "60", 60.0, True, [60]):
            self.assertIsNone(new_run(minutes=minutes).run_s, minutes)
        self.assertEqual(new_run(minutes=60).run_s, 3600.0)
        self.assertEqual(new_run(minutes=90).run_s, 5400.0)

    def test_the_chosen_length_counts_down_from_when_the_car_first_leaves_the_pits(self):
        run = new_run(minutes=90)
        run.update(laps=0, in_pit=True, elapsed_s=600.0)
        self.assertEqual(run._time_left(), 5400.0)
        run.update(laps=0, in_pit=True, elapsed_s=2400.0)                     # half an hour in the garage ...
        self.assertEqual(run._time_left(), 5400.0)                            # ... and the clock has not started
        run.update(laps=0, in_pit=False, elapsed_s=2410.0)                    # out of the pits: it starts here
        self.assertEqual((run.phase, run._time_left()), ("run1", 5400.0))
        run.update(laps=10, in_pit=False, elapsed_s=4210.0)                   # half an hour on the track
        self.assertEqual(run._time_left(), 3600.0)
        run.update(laps=10, in_pit=False, elapsed_s=4210.0, time_left_s=1200.0)   # a clock showing less wins
        self.assertEqual(run._time_left(), 1200.0)
        run.update(laps=10, in_pit=True, in_garage=True, elapsed_s=4300.0)    # back to the garage: it goes on
        self.assertEqual(run._time_left(), 5400.0 - 1890.0)
        run.update(laps=10, in_pit=False, elapsed_s=9000.0)                   # all gone: no laps, never "no clock"
        self.assertEqual(run._time_left(), 1.0)
        self.assertEqual(datarun.session_laps(run._time_left(), 124.0), 0)
        # The run's plan in the garage is the whole session's, however long the car stood there.
        late = new_run(minutes=60)
        car = ScriptCar(late, extra={"time_left_s": None})      # no game clock
        car.tick(1.0)
        car.tick(1500.0)                                        # 25 minutes in the garage
        self.assertEqual((late.state()["laps"]["plan"], late._run_from), ([14, 14], None))
        car.set_car()
        car.leave()
        self.assertEqual(late._run_from, car.t)                 # the update that saw it out of the pits
        self.assertEqual(late.state()["laps"]["plan"], [14, 14])
        # None chosen: the clock, or None with no clock (session_laps then takes DEFAULT_RUN_S).
        run = new_run()
        run.update(laps=0, in_pit=True, elapsed_s=600.0)
        self.assertIsNone(run._time_left())
        run.update(laps=0, in_pit=True, elapsed_s=600.0, time_left_s=2000.0)
        self.assertEqual(run._time_left(), 2000.0)


class TwoSessionsTests(unittest.TestCase):
    """The two kinds of run: "60" starts light and fills to 100% at the stop, "90" starts full and
    tops up to 100%. Both stops take four new tyres and put fuel in."""

    GT3 = dict(has_energy=True, capacity_l=100.0, fuel_per_lap=2.6, energy_per_lap=3.0, ratio_set=0.99, ratio_max=1.2)

    def test_the_light_start_is_the_first_stint_and_its_margin(self):
        got = datarun.light_load(stint_laps=14, margin_laps=1.5, **self.GT3)
        self.assertEqual((got["energy_pct"], got["fuel_ratio"], got["fuel_l"], got["fill"], got["margin_laps"]),
                         (47, 0.99, 46.5, "light", 1.5))          # 15.5 laps at 3% = 46.5%, up to 47
        self.assertEqual(got["energy_laps"], 15.7)
        first = datarun.light_load(stint_laps=14, margin_laps=4.5, **self.GT3)
        self.assertEqual(first["energy_pct"], 56)                 # 18.5 laps: the first run's bigger margin
        self.assertEqual(datarun.STOP_MARGIN_LAPS + datarun.FIRST_RUN_EXTRA_LAPS, 4.5)
        litres = datarun.light_load(stint_laps=17, margin_laps=1.5, has_energy=False, capacity_l=60.0,
                                    fuel_per_lap=2.7)
        self.assertEqual((litres["energy_pct"], litres["fuel_l"], litres["fuel_laps"]), (None, 50.0, 18.5))
        # Nothing guessed: no burn, or no lighter than full, is no light start (the car starts full).
        self.assertIsNone(datarun.light_load(stint_laps=14, margin_laps=1.5, **dict(self.GT3, energy_per_lap=None)))
        self.assertIsNone(datarun.light_load(stint_laps=40, margin_laps=1.5, **self.GT3))
        self.assertIsNone(datarun.light_load(stint_laps=14, margin_laps=1.5, has_energy=False, capacity_l=60.0))
        self.assertIsNone(datarun.light_load(stint_laps=30, margin_laps=1.5, has_energy=False, capacity_l=60.0,
                                             fuel_per_lap=2.7))

    def test_the_stop_fills_to_100_percent_with_four_new_tyres(self):
        got = datarun.fill_load(**self.GT3)
        self.assertEqual((got["energy_to_pct"], got["fuel_ratio"], got["fuel_l"], got["new_tyres"], got["fill"]),
                         (100, 0.99, 99.0, True, "full"))
        got = datarun.fill_load(has_energy=False, capacity_l=75.0, fuel_per_lap=2.7)
        self.assertEqual((got["energy_to_pct"], got["fuel_l"], got["fill"]), (None, 75.0, "full"))

    def test_the_start_line_names_the_session(self):
        light = {"energy_pct": 50, "energy_laps": 16.0, "fuel_ratio": 0.99, "fuel_l": 49.5, "fill": "light"}
        self.assertEqual(datarun.start_words(dict(light, fuel_l=50.0), session="60"),
                         "Practice data run, 60 minutes. Virtual energy 50 percent, 16 laps. Fuel ratio 0.99. "
                         "You should see 50 litres. One stop, I will call it.")
        full = {"energy_pct": 100, "energy_laps": 33.3, "fuel_ratio": 0.99, "fuel_l": 99.0, "fill": "full",
                "fill_why": datarun.FULL_START_WORDS}
        self.assertEqual(datarun.start_words(full, session="90"),
                         "Practice data run, 90 minutes. Virtual energy 100 percent, 33 laps. Fuel ratio 0.99. "
                         "You should see 99 litres. One stop, I will call it.")
        self.assertTrue(datarun.start_words(full, session="60").startswith(
            "Practice data run, 60 minutes. Not enough known yet for a light start: start full. Virtual energy"))
        self.assertTrue(datarun.start_words(full).startswith("Practice data run. Virtual energy"))

    def test_a_run_with_no_minutes_is_the_90_kind_on_a_clock_of_75_minutes_or_more(self):
        # (A 75 minute clock read a moment after the press shows a little under 75:00: still the 90.)
        for clock, want in ((7200.0, "90"), (75 * 60.0 + 30.0, "90"), (75 * 60.0, "90"), (75 * 60.0 - 50.0, "90"),
                            (74 * 60.0, "60"), (3600.0, "60"), (None, "60")):
            with self.subTest(clock=clock):
                run = new_run()
                extra = {} if clock is not None else {"time_left_s": None, "over": False}
                ScriptCar(run, session_s=clock or 99999.0, extra=extra).tick(1.0)
                self.assertEqual((run.session, run.state()["session"]), (want, want))
                self.assertEqual(run.state()["start"]["fill"], "full" if want == "90" else "light")
        # Minutes chosen win over the clock.
        run = new_run(minutes=60)
        ScriptCar(run, session_s=7200.0).tick(1.0)
        self.assertEqual((run.session, run.state()["minutes"]), ("60", 60))

    def test_the_margin_is_bigger_when_the_burn_is_not_known(self):
        run = new_run()
        ScriptCar(run, known=False).tick(1.0)                   # earlier sessions' figures only
        self.assertEqual((run.margin_laps(), run.state()["start"]["energy_pct"]), (4.5, 56))
        run = new_run()
        ScriptCar(run).tick(1.0)                                # this session's laps
        self.assertEqual((run.margin_laps(), run.state()["start"]["energy_pct"]), (1.5, 47))
        book = {"fig": {"fuel_per_lap": {"v": 2.6, "n": 10, "from": "measured"},
                        "energy_per_lap": {"v": 3.0, "n": 10, "from": "measured"}}}
        run = new_run(car_entry=book)
        ScriptCar(run, known=False).tick(1.0)                   # the car book's
        self.assertEqual(run.margin_laps(), 1.5)

    def test_the_box_call_says_energy_to_100_percent_or_fuel_full_tank(self):
        from race_engineer.pitcalls import take_words
        self.assertEqual(take_words({"energy_to_pct": 100, "fuel_ratio": 0.88, "add_l": 30.0, "new_tyres": True,
                                     "fuel_after_l": 88.0, "energy_laps": 33.3}, "Medium"),
                         "Energy to 100 percent, 33 laps. Fuel ratio 0.88. 88 litres. All New Mediums.")
        self.assertEqual(take_words({"energy_to_pct": None, "add_l": 45.5, "new_tyres": True, "full_tank": True}),
                         "Fuel, full tank. All New Tyres.")
        # Without the mark (any other stop) the litres are said as ever.
        self.assertEqual(take_words({"energy_to_pct": None, "add_l": 45.5, "new_tyres": True}, "Medium"),
                         "Fuel, 46 litres. All New Mediums.")

    def test_a_session_is_done_only_when_its_plan_was_driven_to_the_end(self):
        run = new_run(minutes=60, day=DAY)
        ScriptCar(run).session()
        self.assertEqual((run.session_done, run.result()["session"]), (True, "60"))
        self.assertEqual(run.state()["sessions"], {"60": DAY, "90": None})
        run = new_run(minutes=60, day=DAY)
        ScriptCar(run).session(until=20)
        run.end()                                                # ended by the driver before the plan's end
        self.assertEqual((run.session_done, run.result()["session"]), (False, None))
        self.assertEqual(run.state()["sessions"], {"60": None, "90": None})

    def test_with_no_minutes_the_kind_waits_in_the_garage_for_a_clock(self):
        # No clock read yet: "60" for now, and the start line waits for a clock (up to START_WAIT_S).
        run = new_run(day=DAY)
        car = ScriptCar(run, session_s=5400.0, extra={"time_left_s": None})
        car.tick(1.0)
        self.assertEqual((run.session, car.words), ("60", []))
        car.extra = {}                                           # the clock is read: 90 minutes on it
        car.tick(1.0)
        self.assertEqual((run.session, run.state()["start"]["fill"]), ("90", "full"))
        self.assertTrue(car.words[0][1].startswith("Practice data run, 90 minutes. Virtual energy 100 percent"))
        # No clock at all: the start line is said after the wait, as the 60, and the kind stays that.
        run = new_run(day=DAY)
        car = ScriptCar(run, session_s=5400.0, extra={"time_left_s": None})
        car.tick(1.0)
        car.tick(datarun.START_WAIT_S + 1.0)
        self.assertTrue(car.words[0][1].startswith("Practice data run, 60 minutes. Virtual energy 47 percent"))
        car.extra = {}
        car.tick(1.0)
        self.assertEqual((run.session, run.state()["start"]["fill"]), ("60", "light"))
        # A clock that only comes once the car is out: the kind it left the garage as.
        run = new_run(day=DAY)
        car = ScriptCar(run, session_s=5400.0, extra={"time_left_s": None, "ratio_set": None})
        car.tick(1.0)
        car.set_car()
        car.leave()
        car.extra = {}
        car.tick(1.0)
        self.assertEqual((run.phase, run.session), ("run1", "60"))

    def test_before_this_session_s_laps_a_light_start_plans_on_the_car_book_s_measured_burn(self):
        # The engineer feeds earlier sessions' burn (10% low here) until a lap of this session is
        # counted. The car book has the car's measured burn: the light start is worked on that, with
        # the usual margin, not on the low figure.
        book = {"fig": {"fuel_per_lap": fig(2.6), "energy_per_lap": fig(3.0)}}
        seed = {"fuel_per_lap": 2.34, "energy_per_lap": 2.7}
        run = new_run(minutes=60, car_entry=book)
        ScriptCar(run, known=False, extra=seed).tick(1.0)
        start = run.state()["start"]
        self.assertEqual((start["fill"], start["margin_laps"], start["energy_pct"]), ("light", 1.5, 47))   # 15.5 x 3.0
        self.assertEqual(start["energy_laps"], 15.7)
        # No car book: the seed is all there is, with the first run's margin (18.5 x 2.7 = 50%).
        run = new_run(minutes=60)
        ScriptCar(run, known=False, extra=seed).tick(1.0)
        self.assertEqual((run.state()["start"]["margin_laps"], run.state()["start"]["energy_pct"]), (4.5, 50))
        # A book with the fuel measured but not the energy: the energy is the seed's, so a first run's margin.
        run = new_run(minutes=60, car_entry={"fig": {"fuel_per_lap": fig(2.6), "energy_per_lap": fig(3.0, src="game")}})
        ScriptCar(run, known=False, extra=seed).tick(1.0)
        self.assertEqual((run.margin_laps(), run.state()["start"]["energy_pct"]), (4.5, 50))
        # Once this session has its own laps, they are planned on.
        run = new_run(minutes=60, car_entry=book)
        ScriptCar(run, known=True, extra=seed).tick(1.0)
        self.assertEqual((run.margin_laps(), run.state()["start"]["energy_pct"]), (1.5, 42))           # 15.5 x 2.7

    def test_a_light_start_is_really_lighter_than_a_full_one(self):
        full = {"fuel_l": 99.0, "energy_pct": 100}
        self.assertTrue(datarun.light_enough({"fuel_l": 74.0, "energy_pct": 75}, full))     # 25 L: a quarter lighter
        self.assertFalse(datarun.light_enough({"fuel_l": 76.0, "energy_pct": 77}, full))
        self.assertFalse(datarun.light_enough({"fuel_l": 46.0}, {"fuel_l": 60.0}))         # 14 L: under 1.5 x 10
        self.assertTrue(datarun.light_enough({"fuel_l": 45.0}, {"fuel_l": 60.0}))
        self.assertTrue(datarun.light_enough({"energy_pct": 75}, {"energy_pct": 100}))      # no litres: on the energy
        self.assertFalse(datarun.light_enough({"energy_pct": 76}, {"energy_pct": 100}))
        self.assertFalse(datarun.light_enough(None, full))
        # A thirsty car (6.1% a lap): half the session's 28 laps and the margin would be 95%, as good
        # as full. Stint 1 is cut so the start is a quarter lighter: 10 laps and 1.5 is 71%.
        run = new_run(minutes=60)
        ScriptCar(run, eburn=6.1).tick(1.0)
        start = run.state()["start"]
        self.assertEqual((start["fill"], start["energy_pct"], start["fill_why"]), ("light", 71, None))
        self.assertEqual(run.state()["laps"]["plan"][0], 10)
        # Thirstier still (9% a lap): a light start would leave a first stint under LIGHT_MIN_LAPS.
        # The car starts full and the line and the note say why. Bernie called the full start, so it
        # is the 60 minute session. (The ratio in the menu is the car's own: both stints carry the
        # same load.)
        run = new_run(minutes=60, day=DAY)
        car = ScriptCar(run, eburn=9.0, burn=7.8, menu_ratio=0.88).session()
        start = run.state()["start"]
        self.assertEqual((start["fill"], start["energy_pct"], start["fill_why"], start["how"]),
                         ("full", 100, datarun.LIGHT_SHORT_WORDS, "full_called"))
        self.assertEqual(car.words[0][1], "Practice data run, 60 minutes. " + datarun.LIGHT_SHORT_WORDS +
                         " Virtual energy 100 percent, 11 laps. " + datarun.READ_RATIO_WORDS + " One stop, I will call it.")
        self.assertTrue(run.complete)
        self.assertEqual((run.session_done, run.result()["session"], run.state()["sessions"]),
                         (True, "60", {"60": DAY, "90": None}))
        self.assertTrue(car.words[-1][1].endswith(" 60 minute session done. 90 minute session still to do."))
        self.assertNotIn(datarun.SIXTY_FULL_WORDS, car.words[-1][1])
        run = new_run(minutes=60)
        ScriptCar(run, eburn=9.0).tick(1.0)
        self.assertEqual(run.state()["note"], datarun.LIGHT_SHORT_WORDS + " Set the car as shown, then drive out.")

    def test_a_60_that_started_full_because_nothing_was_known_counts_as_the_60_minute_session(self):
        # Bernie called the full start herself (nothing known yet for a light start): it is the 60.
        run = new_run(minutes=60, day=DAY, car_entry={"sessions": {"90": "2026-12-01"}})
        car = ScriptCar(run, extra={"lap_s": None}, menu_ratio=0.88)     # no lap time known in the garage
        car.tick(1.0)
        self.assertEqual(run.state()["start"]["fill_why"], datarun.FULL_START_WORDS)
        car.set_car()
        car.leave()                                              # out on the full start
        car.extra = {}
        car.session()
        self.assertTrue(run.complete)
        self.assertEqual((run.state()["start"]["fill"], run.state()["start"]["how"], run.session_done,
                          run.result()["session"]), ("full", "full_called", True, "60"))
        self.assertEqual(run.state()["sessions"], {"60": DAY, "90": "2026-12-01"})
        self.assertTrue(car.words[-1][1].endswith(" Both practice sessions done."), car.words[-1])
        self.assertNotIn(datarun.SIXTY_FULL_WORDS, car.words[-1][1])
        # Into the car book: the 60 with its day, and why the start was full (her call).
        with tempfile.TemporaryDirectory() as tmp:
            book = datarun.CarBook(tmp)
            got = run.result()
            self.assertTrue(book.put(got["game"], got["track"], got["car"], got["kind"], got["cls"], got["fig"], DAY,
                                     session=got["session"], start=got["start"]))
            entry = book.entry("lmu", "Sebring", "Model GT3 Evo")
            self.assertEqual(entry["sessions"], {"60": DAY, "90": None})
            self.assertEqual(entry["starts"]["60"]["fill"], "full_called")
            self.assertEqual(datarun.starts_of(entry)["90"], None)
        # The 90 kind starts full as it should: that is its session.
        run = new_run(minutes=90, day=DAY)
        ScriptCar(run, session_s=99999.0).session()
        self.assertEqual((run.session_done, run.result()["session"], run.result()["start"]["fill"]),
                         (True, "90", "full_called"))

    def test_a_full_start_the_driver_chose_against_a_light_call_is_not_the_60_minute_session(self):
        # Bernie calls a light start (47%); the driver takes the car out on 100% and the menu's 0.88.
        run = new_run(minutes=60, day=DAY)
        car = ScriptCar(run, menu_ratio=0.88)
        car.tick(1.0)
        self.assertEqual(run.state()["start"]["fill"], "light")
        car.energy, car.fuel, car.set_n = 100.0, 88.0, car.set_n + 1
        car.leave()
        self.assertEqual(run.state()["start"]["how"], "full_driver")
        car.session()
        self.assertTrue(run.complete)
        self.assertNotIn("fuel_s_per_l", run.result()["fig"])  # (both stints on 88 L: nothing to tell apart)
        self.assertEqual((run.session_done, run.result()["session"], run.state()["sessions"]),
                         (False, None, {"60": None, "90": None}))
        self.assertEqual(run.result()["start"], {"session": "60", "fill": "full_driver", "ratio": 0.88, "ratio2": 0.88})
        self.assertTrue(car.words[-1][1].endswith(datarun.SIXTY_FULL_WORDS + " 60 and 90 minute sessions still to do."))
        self.assertEqual(datarun.SIXTY_FULL_WORDS, "A full start against my light call is not the 60 minute session.")
        # The book keeps why, so it stays decidable; no 60 for it.
        with tempfile.TemporaryDirectory() as tmp:
            book = datarun.CarBook(tmp)
            got = run.result()
            self.assertTrue(book.put(**got, at=DAY))
            entry = book.entry("lmu", "Sebring", "Model GT3 Evo")
            self.assertEqual((entry["sessions"]["60"], entry["starts"]["60"]["fill"]), (None, "full_driver"))
        # A car that left a little heavier than called but still light is the light start it was called.
        run = new_run(minutes=60, day=DAY)
        car = ScriptCar(run)
        car.tick(1.0)
        car.set_car()
        car.energy, car.fuel = 52.0, 51.5
        car.leave()
        self.assertEqual(run.state()["start"]["how"], "light")


# -- the run follows what is really in the car (the Interlagos run of 22 December 2026) ---------------

# A 60 minute practice with nothing known (no car book, no lap time, no burn in the garage): Bernie
# calls the full start. The car needs 0.81 (4.0 L and 4.94% a lap: a made-up thirsty GT3, so a 0.60 load
# runs out of fuel before half the session); the pit menu shows 0.60.
NEED = 4.0 / 4.94


def interlagos(load_l=None, stop_ratio=None):
    """The 60 minute run, driven to its end: the car leaves on 100% and the menu's 0.60 (60 L), or on
    `load_l` litres when the game loads something else; at the stop the driver sets `stop_ratio`
    (None: what the stop asks for)."""
    run = new_run(track="Interlagos", car="Model 720S GT3 Evo", minutes=60, day=DAY)
    car = ScriptCar(run, burn=4.0, eburn=4.94, base=101.0, plan_lap_s=105.0, menu_ratio=0.60, known=False,
                    extra={"lap_s": None, "fuel_per_lap": None, "energy_per_lap": None})
    car.stop_ratio = stop_ratio
    car.tick(1.0)
    car.set_car()
    if load_l is not None:
        car.fuel = load_l
    car.leave()
    car.extra = {}                                           # out: the lap time and the burn come in
    return run, car.session()


class RealLoadTests(unittest.TestCase):
    def test_the_start_call_with_nothing_known_never_says_the_menu_s_litres_as_the_car_s(self):
        run, car = interlagos()
        self.assertEqual(car.words[0], ("datarun_start", "Practice data run, 60 minutes. " + datarun.FULL_START_WORDS +
                                        " Virtual energy 100 percent. " + datarun.READ_RATIO_WORDS +
                                        " One stop, I will call it."))
        self.assertNotIn("You should see", car.words[0][1])
        # Out of the pits: what the car reads, said once, plainly, in the game's order.
        self.assertEqual(car.words[1], ("datarun_seen", "The car reads virtual energy 100 percent. Fuel ratio 0.60. "
                                                        "60 litres."))

    def test_a_0_60_load_plans_the_stop_from_the_fuel_completes_and_counts_as_the_60(self):
        run, car = interlagos(stop_ratio=0.82)
        s = run.state()
        # The stop: 60 L at 4.0 a lap runs out of fuel long before 100% of energy at 4.94 (20 laps):
        # planned on the fuel, at lap 14, not half the session (17).
        self.assertEqual(s["stop"]["lap"], 14)
        # Nothing known as the car left (no lap time yet): the lap to box on is said once it is planned,
        # after the out-lap check and before the ratio line.
        self.assertEqual([k for k, _ in car.words], ["datarun_start", "datarun_seen", "datarun_plan", "datarun_ratio",
                                                     "datarun_done"])
        self.assertEqual(car.words[2], ("datarun_plan", "The fuel runs out first. Box at the end of lap 14."))
        ratio = next(w for k, w in car.words if k == "datarun_ratio")
        self.assertRegex(ratio, r"^This car needs fuel ratio 0\.8\d\. You are on 0\.60: the fuel runs out before the "
                                r"energy\. Set 0\.8\d at the stop\. All New Tyres\.$")
        # Done, and the 60 minute session: Bernie called the full start.
        self.assertTrue(run.complete)
        self.assertEqual((run.session_done, run.result()["session"], s["start"]["how"]), (True, "60", "full_called"))
        self.assertTrue(car.words[-1][1].startswith("Data run complete. Measured fuel ratio 0.8"))
        self.assertTrue(car.words[-1][1].endswith(" 60 minute session done. 90 minute session still to do."))
        self.assertNotIn(datarun.SIXTY_FULL_WORDS, car.words[-1][1])
        # Each stint keeps its own ratio: the start stays 0.60; stint 2 is what was set at the stop.
        self.assertEqual(s["start"]["seen"]["fuel_ratio"], 0.60)
        self.assertEqual((s["stop"]["seen"]["fuel_ratio"], s["ratio_on"]), (0.82, 0.82))
        self.assertEqual(run.result()["start"], {"session": "60", "fill": "full_called", "ratio": 0.60, "ratio2": 0.82})
        # The car never ran dry, and the start load the maths used is what was in the car.
        self.assertEqual(s["start"]["seen"]["fuel_l"], 60.0)

    def test_an_85_litre_load_with_the_menu_on_0_60_is_said_at_once_and_the_run_follows_the_car(self):
        run, car = interlagos(load_l=85.0)
        s = run.state()
        self.assertEqual(car.words[1], ("datarun_seen", "The car reads virtual energy 100 percent. Fuel ratio 0.85. "
                                                        "85 litres. Not the 0.60 in the pit menu: the run follows the "
                                                        "car."))
        # "You are on" is never said of a ratio he did not set: the line says it is the car's reading.
        ratio = next(w for k, w in car.words if k == "datarun_ratio")
        self.assertIn("The car reads 0.85, not the 0.60 in the pit menu: the energy runs out before the fuel.", ratio)
        self.assertNotIn("You are on", ratio)
        # The stop: neither runs out before half the session (energy 20 laps, fuel 21): lap 17.
        self.assertEqual(s["stop"]["lap"], 17)
        self.assertEqual(car.words[2], ("datarun_plan", "The energy runs out first. Box at the end of lap 17."))
        self.assertTrue(run.complete)
        self.assertEqual((run.session_done, run.result()["session"]), (True, "60"))
        self.assertEqual((s["start"]["seen"]["fuel_ratio"], s["start"]["seen"]["fuel_l"]), (0.85, 85.0))
        self.assertEqual(run.result()["start"]["ratio"], 0.85)  # never written over by the stint after the stop

    def test_a_full_start_planned_in_the_garage_is_planned_again_on_the_load_the_car_really_left_with(self):
        # The 90 kind (a full start Bernie calls), lap time and burn known in the garage: on the menu's
        # ratio the stop is planned where the fuel runs out. The car reads another load out of the pits,
        # and the stop follows the car, said once with the lap to box on.
        for menu, load_l, garage_lap, lap, what in ((0.60, 85.0, 14, 19, "energy"), (0.85, 60.0, 19, 14, "fuel")):
            with self.subTest(menu=menu, load_l=load_l):
                run = new_run(track="Interlagos", minutes=90, day=DAY)
                car = ScriptCar(run, burn=4.0, eburn=4.94, base=101.0, plan_lap_s=105.0, menu_ratio=menu,
                                session_s=5400.0)
                car.tick(1.0)
                self.assertEqual((run.state()["start"]["fill"], run.state()["stop"]["lap"]), ("full", garage_lap))
                car.set_car()
                car.fuel = load_l
                car.leave()
                self.assertEqual(run.state()["stop"]["lap"], lap)
                self.assertEqual(car.box_lap, lap)                   # the plan handed to the engineer too
                self.assertEqual(car.words[1], ("datarun_seen", f"The car reads virtual energy 100 percent. Fuel ratio "
                                                                f"{load_l / 100.0:.2f}. {load_l:.0f} litres. Not the "
                                                                f"{menu:.2f} in the pit menu: the run follows the car. The "
                                                                f"{what} runs out first. Box at the end of lap {lap}."))
                car.session()
                self.assertTrue(run.complete)
                self.assertEqual((run.session_done, run.result()["start"]["fill"], run.result()["start"]["ratio"]),
                                 (True, "full_called", round(load_l / 100.0, 2)))

    def test_the_tank_is_read_once_the_car_is_moving_out_of_the_pits_and_again_when_fuel_goes_in(self):
        run = new_run(track="Interlagos", minutes=90)
        car = ScriptCar(run, menu_ratio=0.60)
        car.tick(1.0)
        car.set_car()
        car.in_pit = car.garage = False
        car.fuel = 0.0                                       # the garage's junk: no load yet
        car.tick(1.0, speed_kph=60.0)
        self.assertIsNone(run.state()["start"]["seen"])
        car.fuel = 60.0
        car.tick(1.0, speed_kph=20.0)                        # not moving yet: not read
        self.assertIsNone(run.state()["start"]["seen"])
        car.tick(1.0, speed_kph=60.0)
        self.assertEqual(run.state()["start"]["seen"]["fuel_l"], 60.0)
        car.fuel = 85.0                                      # the game puts its load in late, on the out-lap
        car.tick(1.0, speed_kph=200.0)
        self.assertEqual((run.state()["start"]["seen"]["fuel_l"], run.state()["ratio_on"]), (85.0, 0.85))
        self.assertEqual([k for k, _ in car.words].count("datarun_seen"), 1)     # said once
        car.lap()
        car.fuel = 99.0                                      # after a lap: never taken again
        car.tick(1.0, speed_kph=200.0)
        self.assertEqual(run.state()["start"]["seen"]["fuel_l"], 85.0)

    def test_the_book_keeps_how_each_kind_of_run_was_loaded_and_checks_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = datarun.CarBook(tmp)
            self.assertTrue(book.put("lmu", "Interlagos", "Model GT3 Evo", "dry", "LMGT3", {"fuel_per_lap": fig(2.4)}, DAY,
                                     session="60", start={"session": "60", "fill": "full_called", "ratio": 0.6,
                                                          "ratio2": 0.82}))
            # A run that does not say how it was loaded leaves it as it was.
            self.assertTrue(book.put("lmu", "Interlagos", "Model GT3 Evo", "dry", "LMGT3", {"fuel_per_lap": fig(2.5)}, DAY))
            entry = datarun.CarBook(tmp).entry("lmu", "Interlagos", "Model GT3 Evo")
            self.assertEqual(entry["starts"], {"60": {"fill": "full_called", "ratio": 0.6, "ratio2": 0.82, "at": DAY}})
            rows, _ = datarun.read_book(tmp)
            self.assertEqual(rows[0]["starts"]["60"]["fill"], "full_called")
        self.assertEqual(datarun.starts_of({"starts": {"60": {"fill": "guess"}, "90": {"fill": "light", "ratio": 9.0}}}),
                         {"60": None, "90": {"fill": "light", "ratio": None, "ratio2": None, "at": None}})

    def test_the_screens_lines_say_what_is_done_in_one_and_only_what_is_still_to_do_in_the_other(self):
        lines = datarun.sessions_lines
        self.assertEqual(lines({"60": DAY, "90": None}), ("60 minute session done", "90 minute session still to do"))
        self.assertEqual(lines({"60": None, "90": DAY}), ("90 minute session done", "60 minute session still to do"))
        self.assertEqual(lines({"60": DAY, "90": DAY}), ("60 and 90 minute sessions done", ""))
        self.assertEqual(lines({"60": None, "90": None}), ("", "60 and 90 minute sessions still to do"))
        self.assertEqual(lines(None), ("", "60 and 90 minute sessions still to do"))
        self.assertEqual(datarun.sessions_words({"60": DAY}), "60 minute session done. 90 minute session still to do.")
        self.assertEqual(datarun.sessions_words({"60": DAY, "90": DAY}), "Both practice sessions done.")


class EngineerDataRunMinutesTests(unittest.TestCase):
    def test_the_engineer_hands_the_minutes_to_the_run_it_starts(self):
        for minutes, want in ((60, 3600.0), (90, 5400.0), (None, None), (45, None), ("90", None)):
            with self.subTest(minutes=minutes):
                sim = Simulator(race_minutes=120, seed=3, session=1, in_garage=True)
                eng = Engineer(log_dir=None)
                eng.update(sim.snapshot())
                self.assertIs(eng.data_run(True, minutes) if minutes is not None else eng.data_run(True), True)
                eng.update(sim.snapshot())
                self.assertEqual(eng._run.run_s, want)
                self.assertEqual(eng.update(sim.snapshot())["data_run"]["phase"], "garage")
                eng.close()

    def test_a_shorter_session_clock_wins_over_the_minutes(self):
        sim = Simulator(race_minutes=30, seed=3, session=1, in_garage=True)
        eng = Engineer(log_dir=None)
        eng.update(sim.snapshot())
        self.assertIs(eng.data_run(True, 90), True)
        state = eng.update(sim.snapshot())
        left = state["session"].get("time_left_s")
        self.assertIsNotNone(left)
        self.assertLessEqual(eng._run._time_left(), 30 * 60.0)
        self.assertAlmostEqual(eng._run._time_left(), left, delta=1.0)
        eng.close()


def positions(sim):
    return [(c.id, c.laps, round(c.frac, 9), round(c.fuel, 9)) for c in sim.cars]


class SimulatorDataRunSettingsTests(unittest.TestCase):
    def test_the_new_settings_left_alone_change_nothing_and_the_session_setting_only_names_the_session(self):
        plain, practice = Simulator(seed=5), Simulator(seed=5, session=1)
        for _ in range(1500):
            plain.step(0.5)
            practice.step(0.5)
        self.assertEqual(positions(plain), positions(practice))
        a, b = plain.snapshot(), practice.snapshot()
        self.assertNotIn("session", a.extra)                    # as before: the app takes a race
        self.assertEqual(b.extra["session"], 1)
        self.assertEqual({k: v for k, v in b.extra.items() if k != "session"}, a.extra)
        me = next(c for c in a.cars if c.id == a.player_id)
        self.assertEqual((me.pit_detail["garage"], me.in_pit), (False, False))
        self.assertFalse(any(c.pit_detail["garage"] for c in a.cars))

    def test_the_snapshot_names_a_made_up_car_model_and_the_tank(self):
        s = Simulator(seed=5).snapshot()
        self.assertEqual((s.extra["car"], s.extra["capacity_l"]), ("Sim Hypercar", 90.0))
        s = Simulator(seed=5, grid=[("LMGT3", 4)]).snapshot()
        self.assertEqual((s.extra["car"], s.extra["capacity_l"]), ("Sim GT3", 100.0))
        self.assertEqual(s.extra["capacity_l"], s.fuel_capacity_l)
        self.assertEqual(CAR_MODELS["LMP2"], "Sim LMP2")
        names = {c.driver for c in s.cars}
        self.assertFalse(names & set(CAR_MODELS.values()))      # a model, never a driver

    def test_a_car_started_in_the_garage_stands_there_until_it_is_driven_out_on_the_load_set(self):
        sim = Simulator(seed=5, grid=[("LMGT3", 4)], fuel_ratio=0.99, session=1, in_garage=True, race_minutes=60)
        for _ in range(120):
            sim.step(0.5)
        s = sim.snapshot()
        me = next(c for c in s.cars if c.id == s.player_id)
        self.assertEqual((me.pit_detail["garage"], me.in_pit, me.laps, me.speed_kph, me.lap_frac), (True, True, 0, 0.0, 0.0))
        self.assertEqual(sum(c.pit_detail["garage"] for c in s.cars), 1)       # only the player's car
        self.assertEqual((s.fuel_l, s.energy_pct), (99.0, 100.0))              # nothing is used standing there
        sim.leave_garage(energy_pct=80, fuel_ratio=0.9)
        self.assertEqual((sim.player.fuel, sim.player.energy, sim.fuel_ratio, sim.player.garage), (72.0, 80.0, 0.9, False))
        seen = []
        for _ in range(400):
            sim.step(0.5)
            me = next(c for c in sim.snapshot().cars if c.id == sim.player.id)
            seen.append(me.in_pit)
            if not me.in_pit:
                break
        self.assertTrue(seen[0])                                # down the pit lane first ...
        self.assertFalse(seen[-1])                              # ... and out onto the track
        self.assertEqual((sim.player.pit_stops, sim.player.laps), (0, 0))
        self.assertLess(sim.player.fuel, 72.0)
        sim.leave_garage(energy_pct=100)                        # not in the garage: nothing happens
        self.assertLess(sim.player.energy, 80.0)

    def test_a_litres_car_leaves_the_garage_on_the_litres_asked_for_or_a_full_tank(self):
        sim = Simulator(seed=5, grid=[("LMP2", 3)], in_garage=True)
        sim.leave_garage(fuel_l=44.5)
        self.assertEqual((sim.player.fuel, sim.player.energy), (44.5, None))
        sim.to_garage()
        sim.player.tread = [70.0] * 4
        sim.leave_garage(new_tyres=False)
        self.assertEqual((sim.player.fuel, sim.player.tread), (75.0, [70.0] * 4))
        sim.to_garage()
        sim.leave_garage()
        self.assertEqual(sim.player.tread, [100.0] * 4)

    def test_going_back_to_the_garage_by_the_menu_is_no_pit_stop_and_ends_the_lap_it_was_on(self):
        sim = Simulator(seed=5, grid=[("LMGT3", 4)], fuel_ratio=0.99, exact_pits=True)
        for _ in range(2000):
            sim.step(0.5)
            if sim.player.laps >= 2 and 0.4 < sim.player.frac < 0.6:
                break
        laps, fuel = sim.player.laps, sim.player.fuel
        self.assertGreaterEqual(laps, 2)
        sim.to_garage()
        for _ in range(60):
            sim.step(0.5)
        s = sim.snapshot()
        me = next(c for c in s.cars if c.id == s.player_id)
        self.assertEqual((me.pit_detail["garage"], me.in_pit, me.speed_kph, me.lap_frac), (True, True, 0.0, 0.0))
        self.assertEqual((me.laps, me.pit_stops, s.fuel_l), (laps, 0, fuel))   # no lap completed, no stop, nothing put in
        sim.leave_garage()
        self.assertEqual((sim.player.fuel, sim.player.energy), (99.0, 100.0))
        for _ in range(4000):
            sim.step(0.5)
            if sim.player.laps > laps:
                break
        self.assertEqual((sim.player.laps, sim.player.pit_stops), (laps + 1, 0))

    def test_a_stop_can_fit_new_tyres_and_a_chosen_energy_lower_than_the_car_started_on(self):
        sim = Simulator(seed=5, grid=[("LMGT3", 4)], fuel_ratio=0.99, exact_pits=True, in_garage=True, session=1,
                        tyre_fade_s=0.03, fuel_s_per_l=0.03)
        sim.leave_garage(energy_pct=50)
        self.assertEqual((sim.player.energy, sim.player.fuel), (50.0, 49.5))
        sim.follow({"stop_lap": 3, "take": {"energy_to_pct": 60, "fuel_ratio": 0.9, "new_tyres": True}})
        for _ in range(3000):
            sim.step(0.5)
            if sim.player.pit_stops and not sim.player.in_pit:
                break
        p = sim.player
        self.assertEqual((p.pit_stops, p.laps), (1, 3))
        self.assertLess(p.energy, 60.0)                         # filled to 60, not to 100, and some used since
        self.assertGreater(p.energy, 55.0)
        self.assertLess(p.fuel, 54.01)                          # 60 x 0.9
        self.assertGreater(p.fuel, 50.0)
        self.assertGreater(min(p.tread), 99.0)                  # the new set
        self.assertEqual((sim.fuel_ratio, sim.snapshot().extra["fuel_ratio_set"]), (0.9, 0.9))


def drive(sim, run, *, lap_s, fpl, epl, max_steps=9000, dt=0.5, known=True, guess=None, low=None):
    """Feed a DataRun from the simulator the way the engineer does, and drive the car as the run
    says: out of the garage on the load shown, the one stop on the lap of the plan it hands out.
    `known`: the burn fed is this session's own. `guess`: (fuel, energy) a lap fed until the first
    lap is done (earlier sessions' figures, not this session's: burn_measured False), then `fpl` and
    `epl` as measured. `low`: a list given the lowest fuel and energy the car had on the track."""
    said, phases, plans_out = [], [], []
    lowest = [None, None]
    last_laps = line_fuel = line_energy = line_tread = prev_tread = None
    set_n = set_laps = 0
    pit_in_lap, out_lap = False, True
    for _ in range(max_steps):
        snap = sim.snapshot()
        me = next(c for c in snap.cars if c.id == snap.player_id)
        ex = snap.extra
        tread = min(snap.tyre_tread_pct)
        if prev_tread is not None and tread > prev_tread + 10:
            set_n, set_laps = set_n + 1, 0
        prev_tread = tread
        pit_in_lap = pit_in_lap or me.in_pit
        if not me.in_pit and run.phase != "garage":
            lowest[0] = snap.fuel_l if lowest[0] is None else min(lowest[0], snap.fuel_l)
            if snap.energy_pct is not None:
                lowest[1] = snap.energy_pct if lowest[1] is None else min(lowest[1], snap.energy_pct)
        guessing = guess is not None and me.laps < 1
        run.update(laps=me.laps, in_pit=me.in_pit, in_garage=me.pit_detail["garage"], entry_seen=True,
                   standing=me.in_pit and me.speed_kph < 3.0, elapsed_s=snap.elapsed_s, time_left_s=snap.time_left_s,
                   over=snap.finished, fuel_l=snap.fuel_l, energy_pct=snap.energy_pct, capacity_l=ex.get("capacity_l"),
                   tyre_age=set_laps, tyre_set=set_n, lap_s=lap_s, fuel_per_lap=guess[0] if guessing else fpl,
                   energy_per_lap=guess[1] if guessing else epl,
                   ratio_set=ex.get("fuel_ratio_set"), ratio_max=ex.get("fuel_ratio_max"),
                   fuel_item=ex.get("pit_menu_fuel_item"), est_stop_s=(ex.get("pit_menu_estimate") or {}).get("total"),
                   pit_times=ex.get("pit_times"), burn_measured=known and not guessing)
        if low is not None:
            low[:] = lowest
        if last_laps is not None and me.laps > last_laps:
            set_laps += 1
            run.lap(lap=me.laps, lap_s=me.last_lap_s, clean=not pit_in_lap and not out_lap, fuel_l=snap.fuel_l,
                    fuel_used_l=None if line_fuel is None else line_fuel - snap.fuel_l,
                    energy_used=None if line_energy is None or snap.energy_pct is None else line_energy - snap.energy_pct,
                    tyre_age=set_laps, wear=None if line_tread is None else line_tread - tread)
            out_lap, pit_in_lap = False, me.in_pit
            line_fuel, line_energy, line_tread = snap.fuel_l, snap.energy_pct, tread
        if me.in_pit:
            out_lap, line_fuel = True, None
        last_laps = me.laps
        said += run.take_words()
        got = run.take_baseline()
        if got is not None:
            plans_out.append(got[0])
            stop = run.state()["stop"]
            sim.follow({"stop_lap": got[0]["stop_laps"][0],
                        "take": {"energy_to_pct": stop["energy_to_pct"], "fuel_ratio": stop["fuel_ratio"],
                                 "new_tyres": True,     # (a litres car: the fill is a full tank)
                                 "add_l": 0.0 if stop["energy_to_pct"] is not None else 999.0}} if got[0] else None)
        if not phases or phases[-1] != run.phase:
            phases.append(run.phase)
        if run.phase == "done":
            return said, phases, plans_out
        if sim.player.garage and any(k == "datarun_start" for k, _ in said):
            start = run.state()["start"]
            sim.leave_garage(energy_pct=start["energy_pct"], fuel_l=start["fuel_l"], fuel_ratio=start["fuel_ratio"])
        sim.step(dt)
    raise AssertionError(f"the run did not end: phase {run.phase}")


class SimulatorDataRunTests(unittest.TestCase):
    def test_an_hour_of_practice_in_the_simulator_measures_the_car_it_was_given(self):
        sim = Simulator(race_minutes=60, seed=12, grid=[("LMGT3", 3)], session=1, in_garage=True, exact_pits=True,
                        game_estimate=True, fuel_ratio=0.99, tyre_fade_s=0.03, fuel_s_per_l=0.03, cold_tyre_s=1.5,
                        lap_noise=(0.9992, 1.0008))
        sim.player.burn, sim.player.eburn = 2.6, 3.0
        snap = sim.snapshot()
        self.assertEqual(snap.extra["session"], 1)
        run = datarun.DataRun(game=snap.extra["game"], track=snap.track_name, car=snap.extra["car"], cls="LMGT3")
        low = []
        said, phases, plans_out = drive(sim, run, lap_s=CLASSES["LMGT3"][0] + 4.0, fpl=2.6, epl=3.0, low=low)
        self.assertEqual(phases, ["garage", "run1", "box", "run2", "done"])
        # The out-lap check after the start; after the stop the simulator kept its menu's 0.99, not the
        # 0.88 the stop asked for, and that is said too: the second stint follows the car.
        self.assertEqual([k for k, _ in said], ["datarun_start", "datarun_seen", "datarun_ratio", "datarun_seen2",
                                                "datarun_done"])
        # The 60 kind (the clock shows an hour): a light start for the 14 laps of stint 1 and the margin.
        self.assertEqual(said[0][1], "Practice data run, 60 minutes. Virtual energy 47 percent, 16 laps. "
                                     "I will read the fuel ratio from the car and measure it. One stop, I will call it.")
        self.assertTrue(said[1][1].startswith("The car reads virtual energy 47 percent. Fuel ratio 0.99. 46 litres. "
                                              "The energy runs out first. Box at the end of lap 14."), said[1])
        self.assertEqual(said[2][1], "This car needs fuel ratio 0.88. You are on 0.99: the energy runs out before the "
                                     "fuel. Set 0.88 at the stop. All New Tyres.")
        self.assertTrue(said[3][1].startswith("The car reads virtual energy 100 percent. Fuel ratio 0.99."), said[3])
        self.assertIn("Not the 0.88 I gave: the run follows the car.", said[3][1])
        self.assertTrue(run.complete)
        self.assertTrue(said[4][1].endswith("60 minute session done. 90 minute session still to do."))
        self.assertEqual(run.result()["start"], {"session": "60", "fill": "light", "ratio": 0.99, "ratio2": 0.99})
        self.assertEqual([p and p["stop_laps"] for p in plans_out], [[14], None, None])
        state = run.state()
        self.assertEqual((state["stop"]["made"], state["stop"]["lap"], state["stop"]["new_tyres"]), (True, 14, True))
        self.assertEqual((state["stop"]["energy_to_pct"], state["stop"]["fuel_ratio"]), (100, 0.88))
        self.assertGreater(state["stop"]["energy_added_pct"], 50.0)                              # the fill went in
        self.assertGreater(state["stop"]["fuel_added_l"], 40.0)
        self.assertAlmostEqual(state["stop"]["still_s"], state["stop"]["game_s"], delta=1.0)     # the stand the game said
        self.assertEqual(sim.player.pit_stops, 1)
        self.assertGreater(min(low), 1.0)                       # never ran dry: fuel and energy left at the stop
        got = run.result()
        self.assertEqual((got["game"], got["car"], got["cls"]), ("sim", "Sim GT3", "LMGT3"))
        f = got["fig"]
        self.assertLess(abs(f["fuel_s_per_l"]["v"] - 0.03), 0.2 * 0.03)
        self.assertAlmostEqual(f["fuel_per_lap"]["v"], 2.6, delta=0.02)
        self.assertAlmostEqual(f["energy_per_lap"]["v"], 3.0, delta=0.02)
        self.assertAlmostEqual(f["fuel_ratio_lap"]["v"], 2.6 / 3.0, delta=0.005)
        self.assertAlmostEqual(f["fade_s_per_lap"]["v"], sim.player.fade, delta=0.012)
        self.assertAlmostEqual(f["wear_per_lap"]["v"], 1.9, delta=0.1)
        self.assertEqual((f["capacity_l"], f["fuel_ratio_max"]), ({"v": 100.0, "n": None, "from": "game"},
                                                                  {"v": 1.2, "n": None, "from": "game"}))
        self.assertEqual(got["session"], "60")

    def sim(self, minutes, burn=2.6, eburn=3.0, grid="LMGT3", seed=12):
        sim = Simulator(race_minutes=minutes, seed=seed, grid=[(grid, 3)], session=1, in_garage=True, exact_pits=True,
                        game_estimate=True, fuel_ratio=0.99 if eburn else None, tyre_fade_s=0.03, fuel_s_per_l=0.03,
                        cold_tyre_s=1.5, lap_noise=(0.9992, 1.0008))
        sim.player.burn, sim.player.eburn = burn, eburn
        return sim

    def test_a_first_run_on_a_burn_that_is_too_low_starts_light_never_runs_dry_and_boxes_earlier(self):
        # A first run: earlier sessions say 2.0 % of energy a lap (1.8 L); the car uses 3.0 (2.6 L).
        # The light start takes the bigger first-run margin (4.5 laps, not 1.5): 14 laps and 4.5 at
        # 2.0% is 37%, which lasts 12.3 laps at the true burn. Once the first lap shows the burn the
        # stop is brought forward and said, and the car never runs dry; the stop fills to 100%.
        for minutes in (60, 90):
            with self.subTest(minutes=minutes):
                sim = self.sim(60)
                snap = sim.snapshot()
                run = datarun.DataRun(game="sim", track=snap.track_name, car=snap.extra["car"], cls="LMGT3",
                                      minutes=60)
                low = []
                said, phases, plans_out = drive(sim, run, lap_s=CLASSES["LMGT3"][0] + 4.0, fpl=2.6, epl=3.0,
                                                known=True, guess=(1.8, 2.0), low=low)
                self.assertEqual(phases, ["garage", "run1", "box", "run2", "done"])
                start = run.state()["start"]
                self.assertEqual((start["fill"], start["margin_laps"], start["energy_pct"]),
                                 ("light", datarun.STOP_MARGIN_LAPS + datarun.FIRST_RUN_EXTRA_LAPS, 37))
                self.assertEqual(datarun.FIRST_RUN_EXTRA_LAPS, 3.0)
                moved = [w for k, w in said if k.startswith("datarun_moved")]
                self.assertTrue(moved, said)
                self.assertRegex(moved[0], r"^Box earlier, at the end of lap 1[12]: the (energy|fuel) will not last "
                                           r"to lap 14\.$")
                stop = run.state()["stop"]
                self.assertLess(stop["lap"], 14)
                self.assertTrue(stop["made"])
                self.assertEqual(sim.player.pit_stops, 1)
                self.assertGreater(min(low), 0.0, low)          # never ran dry
                self.assertGreater(stop["energy_added_pct"], 60.0)
                self.assertGreater(stop["fuel_added_l"], 50.0)
                self.assertIn("fuel_s_per_l", {k for k, f in run.result()["fig"].items() if f["from"] == "measured"})
                self.assertEqual(run.result()["session"], "60")

    def test_a_90_minute_session_starts_full_tops_up_to_full_and_records_the_90(self):
        sim = self.sim(90)
        snap = sim.snapshot()
        run = datarun.DataRun(game="sim", track=snap.track_name, car=snap.extra["car"], cls="LMGT3", minutes=90,
                              car_entry={"sessions": {"60": "2026-12-01"}}, day=DAY)
        low = []
        said, phases, plans_out = drive(sim, run, lap_s=CLASSES["LMGT3"][0] + 4.0, fpl=2.6, epl=3.0, low=low,
                                        max_steps=14000)      # (an hour and a half at 0.5 s)
        self.assertEqual(phases, ["garage", "run1", "box", "run2", "done"])
        self.assertEqual(said[0][1], "Practice data run, 90 minutes. Virtual energy 100 percent, 33 laps. "
                                     "I will read the fuel ratio from the car and measure it. One stop, I will call it.")
        self.assertTrue(said[-1][1].endswith("Both practice sessions done."), said[-1])
        state = run.state()
        self.assertEqual((state["stop"]["energy_to_pct"], state["stop"]["made"], state["laps"]["plan"]),
                         (100, True, [21, 21]))
        self.assertGreater(state["stop"]["energy_added_pct"], 50.0)                    # the top-up went in
        self.assertGreater(min(low), 1.0)
        self.assertEqual((state["session"], state["session_done"], state["sessions"]),
                         ("90", True, {"60": "2026-12-01", "90": DAY}))
        self.assertEqual(run.result()["session"], "90")

    def book_run(self, sim, grid, minutes, entry=None):
        snap = sim.snapshot()
        return datarun.DataRun(game="sim", track=snap.track_name, car=snap.extra["car"], cls=grid, minutes=minutes,
                               car_entry=entry, day=DAY)

    def test_with_a_car_book_entry_and_a_low_seed_the_light_start_keeps_its_margin_to_the_stop(self):
        # The car uses 3.0% a lap (2.6 L), as the car book measured. Earlier sessions say 10% less,
        # and that is what the engineer feeds until this session's first lap. The light start is
        # worked on the book's figure: 14 laps and 1.5 at 3.0% is 47%, and the car comes in for the
        # stop with about 1.5 laps of energy in hand, never on fumes, with no stop moved.
        book = {"fig": {"fuel_per_lap": fig(2.6), "energy_per_lap": fig(3.0)}}
        sim = self.sim(60)
        run = self.book_run(sim, "LMGT3", 60, book)
        low = []
        said, phases, _ = drive(sim, run, lap_s=CLASSES["LMGT3"][0] + 4.0, fpl=2.6, epl=3.0, guess=(2.34, 2.7), low=low)
        self.assertEqual(phases, ["garage", "run1", "box", "run2", "done"])
        self.assertEqual(said[0][1], "Practice data run, 60 minutes. Virtual energy 47 percent, 16 laps. "
                                     "I will read the fuel ratio from the car and measure it. One stop, I will call it.")
        self.assertFalse([w for k, w in said if k.startswith("datarun_moved")])
        stop = run.state()["stop"]
        self.assertEqual((stop["lap"], stop["made"], stop["energy_to_pct"]), (14, True, 100))
        # The lowest energy on the track is at the stop (stint 2 ends on a full load well before empty).
        self.assertGreater(low[1] / 3.0, 1.2, low)
        self.assertLess(low[1] / 3.0, 2.0, low)
        self.assertGreater(stop["energy_added_pct"], 90.0)
        self.assertEqual(run.result()["session"], "60")

    def test_a_thirsty_car_s_60_starts_light_on_a_shorter_first_stint_or_full_and_says_why(self):
        # The simulator's Hypercar: 7.4% a lap, a full load lasts 13.5 laps.
        hyper = (3.6, 7.4)
        book = {"fig": {"fuel_per_lap": fig(3.6), "energy_per_lap": fig(7.4)}}
        lap = CLASSES["Hypercar"][0] + 4.0
        # With the car book's burn: stint 1 cut to 7 laps so the start (63%) is a quarter lighter
        # than full; the lap time per litre is measured and it is the 60 minute session.
        sim = self.sim(60, burn=3.6, eburn=7.4, grid="Hypercar")
        run = self.book_run(sim, "Hypercar", 60, book)
        low = []
        said, phases, _ = drive(sim, run, lap_s=lap, fpl=3.6, epl=7.4, guess=(3.24, 6.66), low=low)
        start, plan = run.state()["start"], run.state()["laps"]["plan"]
        self.assertEqual((start["fill"], start["energy_pct"], start["margin_laps"], plan[0]), ("light", 63, 1.5, 7))
        self.assertTrue(said[0][1].startswith("Practice data run, 60 minutes. Virtual energy 63 percent, 8 laps."))
        self.assertGreater(min(low), 0.0)
        self.assertGreater(run.state()["stop"]["energy_added_pct"], 60.0)
        self.assertIn("fuel_s_per_l", {k for k, f in run.result()["fig"].items() if f["from"] == "measured"})
        self.assertEqual((run.session_done, run.result()["session"]), (True, "60"))
        self.assertTrue(said[-1][1].endswith("60 minute session done. 90 minute session still to do."))
        # A first run: the bigger margin leaves no room for a light start. It starts full, says why,
        # still measures the stop, and it is the 60 minute session: Bernie called the full start.
        sim = self.sim(60, burn=3.6, eburn=7.4, grid="Hypercar")
        run = self.book_run(sim, "Hypercar", 60)
        said, phases, _ = drive(sim, run, lap_s=lap, fpl=3.6, epl=7.4, guess=hyper)
        self.assertEqual(phases, ["garage", "run1", "box", "run2", "done"])
        self.assertEqual(said[0][1], "Practice data run, 60 minutes. " + datarun.LIGHT_SHORT_WORDS + " Virtual energy "
                                     "100 percent, 14 laps. I will read the fuel ratio from the car and measure it. One stop, I will call it.")
        self.assertTrue(run.complete)
        self.assertGreater(run.state()["stop"]["energy_added_pct"], 60.0)          # the stop still puts fuel in
        self.assertEqual((run.session_done, run.result()["session"], run.result()["start"]["fill"]),
                         (True, "60", "full_called"))
        self.assertTrue(said[-1][1].endswith("60 minute session done. 90 minute session still to do."))
        # The simulator's own GT3 (6.1% a lap) on a first run: stint 1 of 7 laps and the first run's
        # margin, 71%, a light start that reaches the stop.
        sim = self.sim(60, burn=2.6, eburn=6.1)
        run = self.book_run(sim, "LMGT3", 60)
        said, phases, _ = drive(sim, run, lap_s=CLASSES["LMGT3"][0] + 4.0, fpl=2.6, epl=6.1, guess=(2.6, 6.1))
        start = run.state()["start"]
        self.assertEqual((start["fill"], start["energy_pct"], start["margin_laps"], run.state()["laps"]["plan"][0]),
                         ("light", 71, 4.5, 7))
        self.assertEqual((run.session_done, run.result()["session"]), (True, "60"))

    def test_a_litres_car_starts_light_and_the_stop_fills_the_tank(self):
        # The simulator's LMP2: no virtual energy, a 75 L tank.
        sim = self.sim(60, burn=2.7, eburn=None, grid="LMP2")
        snap = sim.snapshot()
        run = datarun.DataRun(game="sim", track=snap.track_name, car=snap.extra["car"], cls="LMP2", minutes=60)
        low = []
        lap = CLASSES["LMP2"][0] + 4.0
        said, phases, plans_out = drive(sim, run, lap_s=lap, fpl=2.7, epl=None, low=low)
        self.assertEqual(phases, ["garage", "run1", "box", "run2", "done"])
        start, stop = run.state()["start"], run.state()["stop"]
        self.assertEqual((start["fill"], start["energy_pct"]), ("light", None))
        self.assertLess(start["fuel_l"], 75.0 - datarun.LOAD_GAP_L)
        self.assertRegex(said[0][1], r"^Practice data run, 60 minutes\. Fuel \d+ litres, \d+ laps\. One stop, I will call it\.$")
        self.assertEqual((stop["fuel_l"], stop["fill"], stop["made"]), (75.0, "full", True))
        self.assertGreater(stop["fuel_added_l"], 30.0)
        self.assertGreater(min(x for x in low if x is not None), 0.0)
        self.assertEqual(run.result()["session"], "60")


# -- the run inside the engineer ---------------------------------------------------------------------

REPO = Path(__file__).resolve().parent.parent
ON = ("garage", "run1", "box", "run2")
RUN_LINES = ("Practice data run", "This car needs fuel ratio", "That was the garage", "Data run ")
GARAGE_LINE = "That was the garage, not a pit stop."
# ... with the load to set when it is not the one said at the start (the ratio measured since, and a
# light start now that the burn is this session's own).
GARAGE_AGAIN = GARAGE_LINE + " Set virtual energy 35 percent. Fuel ratio 0.88. You should see 31 litres."
# practice() has no car book entry and no earlier sessions: nothing to start light on.
FULL_START = "Practice data run, 60 minutes. " + datarun.FULL_START_WORDS
SIXTY_DONE = " 60 minute session done. 90 minute session still to do."
NEVER_SAID = ("Plan changed", "Race plan", "Data run plan off", "Missed", "missed")
SIM_PER_L, SIM_RATIO = 0.03, 2.6 / 3.0        # what practice() gives the simulator's GT3


# The ratio line in practice(): the simulator's GT3 leaves the garage on the menu's 0.99 (full: nothing
# known yet), the laps measure 0.88, and the stop fits four new Mediums.
SIM_RATIO_LINE = ("This car needs fuel ratio 0.88. You are on 0.99: the energy runs out before the fuel. "
                  "Set 0.88 at the stop. All New Mediums.")


class CountingBook(datarun.CarBook):
    """A car book that counts its writes: True for one that was made, False for one that failed;
    `given` has each write's session and run mark."""

    def __init__(self, folder):
        super().__init__(folder)
        self.puts = []
        self.given = []

    def put(self, *a, **kw):
        ok = super().put(*a, **kw)
        self.puts.append(ok)
        self.given.append((kw.get("session"), kw.get("run")))
        return ok


def files_under(folder):
    folder = Path(folder)
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file()) if folder.is_dir() else []


def practice(cls="LMGT3", *, minutes=60, ratio=0.99, book=None, session=1, garage=True, steer=None, obey=None,
             stop_when=None, log_dir=None, seed=12):
    """A simulated session driven through the real Engineer, PitCalls and Simulator, two updates a
    second, the simulated driver doing as Engineer.orders say. The data run is asked for after the
    first update; the driver leaves the garage on the load the run shows once Bernie has said it.
    `steer(sim, eng, state)` runs after every update, `obey(orders, state)` changes what the driver
    is told, `stop_when(state)` ends the drive early. `ratio` None: a car filled in litres.

    Returns {"rows": one an update, "said": [(lap, phase, words)], "taken": what data_run(True)
    returned, "errors": everything printed to stderr, "eng", "sim", "state": the last, "track"}."""
    kw = {"fuel_ratio": ratio, "follow_ratio": True} if ratio else {}
    sim = Simulator(race_minutes=minutes, seed=seed, grid=[(cls, 3)], session=session, in_garage=garage,
                    exact_pits=True, game_estimate=True, tyre_fade_s=SIM_PER_L, fuel_s_per_l=SIM_PER_L,
                    cold_tyre_s=1.5, lap_noise=(0.9992, 1.0008), **kw)
    if cls == "LMGT3":
        sim.player.burn, sim.player.eburn = 2.6, 3.0
    eng, calls = Engineer(log_dir=log_dir), PitCalls(sector_calls=False)
    eng.set_car_book(book)
    asked, ask = [], eng.strategist.maybe_ask

    def maybe_ask(*a, **k):                  # the plan picker, counted (nothing is sent anywhere)
        asked.append(1)
        return ask(*a, **k)

    eng.strategist.maybe_ask = maybe_ask
    rows, said, taken, err, state, track = [], [], None, io.StringIO(), None, None
    with contextlib.redirect_stderr(err):
        for n in range(int(minutes * 120) + 400):      # bounded: the session, and a margin
            snap = sim.snapshot()
            track, before = snap.track_name, len(asked)
            state = eng.update(snap)
            if n == 0:
                taken = eng.data_run(True)
            orders = eng.orders
            sim.follow(orders if obey is None else obey(orders, state))
            p, car, run = state["player"], sim.player, state["data_run"]
            phase = run["phase"] if run else None
            said += [(p["lap"], phase, str(w)) for w in calls.update(state)]
            rows.append({"lap": p["lap"], "t": snap.elapsed_s, "in_pit": p["in_pit"], "phase": phase, "run": run,
                         "base": state["baseline"], "guide": state["guide"],
                         "take": (state["next_stop"] or {}).get("take"), "asked": len(asked) > before,
                         "countdown": (state["next_stop"] or {}).get("countdown"),
                         "puts": len(getattr(book, "puts", ())), "ratio": p.get("ratio_recommended"),
                         "calls": state["data_run_calls"],
                         "car": {"energy": car.energy, "fuel": car.fuel, "tread": min(car.tread)}})
            lines = (state["data_run_calls"] or {}).get("lines") or []
            due = [x["text"] for x in lines if x["key"] in ("datarun_start", "datarun_garage")]
            heard = [w for _, _, w in said]
            if phase == "garage" and car.garage and due and all(w in heard for w in due):
                start = run["start"]
                sim.leave_garage(energy_pct=start["energy_pct"], fuel_l=start["fuel_l"],
                                 fuel_ratio=start["fuel_ratio"])
            if steer is not None:
                steer(sim, eng, state)
            if state["session"]["finished"] or (stop_when is not None and stop_when(state)):
                break
            sim.step(0.5)
    return {"rows": rows, "said": said, "taken": taken, "errors": err.getvalue(), "eng": eng, "sim": sim,
            "state": state, "track": track}


def phases(rows):
    out = []
    for r in rows:
        if not out or out[-1] != r["phase"]:
            out.append(r["phase"])
    return out


def run_words(said):
    """The data run's own lines among everything said."""
    return [w for _, _, w in said if w.startswith(RUN_LINES)]


def box_words(said):
    """The box countdown among everything said (not "Box, box.", said at the pit entry, nor the data
    run's own line with the lap to box on: "Box at the end of lap 14.")."""
    return [w for _, _, w in said if w.startswith("Box ") and not w.startswith("Box at the end of lap")]


def box_call(take, head="Box this lap."):
    """The data run's stop as each countdown call says it: the energy with the laps it lasts, the
    ratio, the litres the cockpit will show, then the tyres (the simulator's GT3 is on Mediums)."""
    return (f"{head} Energy to {take['energy_to_pct']} percent, {_whole(take['energy_laps'])} laps. "
            f"Fuel ratio {take['fuel_ratio']:.2f}. {_whole(take['fuel_after_l'])} litres. All New Mediums.")


COUNT_HEADS = ("Box in 5 laps.", "Box in 3 laps.", "Box next lap.", "Box this lap.")


def countdown(take):
    """The whole countdown for the data run's stop: 5 laps, 3 laps, next lap and this lap, each with the set-up."""
    return [box_call(take, head) for head in COUNT_HEADS]


class EngineerDataRunTests(unittest.TestCase):
    """An hour of practice in a GT3 with fade, a lap time cost for every litre and a fuel ratio,
    driven once for the whole class."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.real_before = (files_under(REPO / "logs"), files_under(REPO / "tracks"))
        cls.book = CountingBook(cls.tmp.name)
        cls.got = practice(book=cls.book)
        cls.puts_n = len(cls.book.puts)
        cls.real_after = (files_under(REPO / "logs"), files_under(REPO / "tracks"))
        cls.rows, cls.said = cls.got["rows"], cls.got["said"]
        cls.final = cls.rows[-1]["run"] or {}
        cls.entry = cls.book.entry("sim", cls.got["track"], CAR_MODELS["LMGT3"]) or {"fig": {}}

    def test_the_run_is_taken_in_practice_and_its_phases_come_in_order(self):
        self.assertIs(self.got["taken"], True)
        self.assertEqual(phases(self.rows), [None, "garage", "run1", "box", "run2", "done"])

    def test_the_state_is_none_until_the_run_is_on_and_then_as_the_design_gives_it(self):
        self.assertIsNone(self.rows[0]["run"])
        self.assertIsNone(self.rows[0]["calls"])
        run = self.final
        self.assertLessEqual({"on", "phase", "start", "stop", "laps", "checks", "note"}, set(run))
        self.assertEqual((run["on"], run["phase"]), (True, "done"))
        self.assertEqual(set(run["laps"]), {"done", "clean", "plan"})
        self.assertEqual(len(run["laps"]["plan"]), 2)
        self.assertGreaterEqual(run["laps"]["clean"], 10)
        for check in run["checks"]:
            self.assertLessEqual({"key", "label", "state", "v", "unit", "n", "need"}, set(check))
            self.assertIn(check["state"], ("measured", "waiting", "game", "assumed"))
        # The start, in the game's order: virtual energy, the fuel ratio, the litres carried.
        start = self.rows[10]["run"]["start"]
        order = [k for k in start if k in ("energy_pct", "fuel_ratio", "fuel_l")]
        self.assertEqual(order, ["energy_pct", "fuel_ratio", "fuel_l"])
        self.assertEqual((start["energy_pct"], start["fuel_ratio"], start["fuel_l"]), (100, 0.99, 99.0))
        self.assertEqual((start["fill"], start["fill_why"]), ("full", datarun.FULL_START_WORDS))
        self.assertEqual((run["session"], run["minutes"], run["session_done"]), ("60", None, True))
        self.assertEqual(run["stop"]["fill"], "full")
        seen = run["start"]["seen"]              # what the car left the pits with: what was shown
        self.assertAlmostEqual(seen["energy_pct"], 100.0, delta=0.2)
        self.assertAlmostEqual(seen["fuel_l"], 99.0, delta=0.2)

    def test_bernie_says_each_of_the_run_s_lines_once_and_in_order(self):
        words = run_words(self.said)
        self.assertEqual(len(words), 3, words)
        # Nothing known: she never says the menu's ratio or litres as the car's.
        self.assertEqual(words[0], FULL_START + " Virtual energy 100 percent. " + datarun.READ_RATIO_WORDS +
                                   " One stop, I will call it.")
        # Out of the pits, once, on the out-lap: what the car reads.
        seen = [(lap, phase, w) for lap, phase, w in self.said if w.startswith("The car reads")]
        self.assertEqual(len(seen), 1, seen)
        self.assertEqual(seen[0][:2], (1, "run1"))       # (lap 1: the out-lap)
        self.assertTrue(seen[0][2].startswith("The car reads virtual energy 100 percent. Fuel ratio 0.99. 99 litres."),
                        seen)
        # No lap time as the car left: the lap to box on is said once the stop is planned, once.
        box_at = [(phase, w) for _, phase, w in self.said if w.startswith("Box at the end of lap")]
        self.assertEqual(box_at, [("run1", f"Box at the end of lap {self.final['stop']['lap']}.")])
        self.assertLess(self.said.index(seen[0]), next(i for i, x in enumerate(self.said) if x[2] == box_at[0][1]))
        self.assertEqual(words[1], SIM_RATIO_LINE)
        self.assertEqual(words[2], "Data run complete. Measured fuel ratio 0.88, fuel use, tyre wear, tyre fade, "
                                   "lap time per litre and the pit lane." + SIXTY_DONE)
        # Said where they belong: the load in the garage, the ratio after 5 clean laps, the end at the end.
        where = [(phase, lap) for lap, phase, w in self.said if w.startswith(RUN_LINES)]
        self.assertEqual([p for p, _ in where], ["garage", "run1", "done"])
        self.assertEqual(where[1][1], 7)                 # the out-lap and 5 clean laps are done
        self.assertFalse([w for _, _, w in self.said if any(x in w for x in NEVER_SAID)])

    def test_the_stop_is_called_like_any_stop_on_the_planned_lap_and_nothing_else_is_called_in(self):
        stop = self.final["stop"]
        planned = {r["base"]["stop_laps"][0] for r in self.rows if r["base"] and r["base"]["stop_laps"]}
        self.assertEqual(planned, {stop["lap"]})         # one plan, never moved
        self.assertEqual({r["base"]["key"] for r in self.rows if r["base"]}, {"datarun"})
        self.assertEqual({r["base"]["changed"] for r in self.rows if r["base"]}, {None})
        take = next(r["take"] for r in self.rows if r["phase"] == "box" and not r["in_pit"])
        self.assertEqual(box_words(self.said), countdown(take))
        # What is called is the run's own stop: its energy, its ratio and the litres it fills to.
        self.assertEqual((take["energy_to_pct"], take["fuel_ratio"]), (stop["energy_to_pct"], stop["fuel_ratio"]))
        self.assertEqual(_whole(take["fuel_after_l"]), _whole(stop["fuel_l"]))
        said_at = {w.split(".")[0]: lap for lap, _, w in self.said if w.startswith(COUNT_HEADS)}
        self.assertEqual(said_at, {"Box in 5 laps": stop["lap"] - 5, "Box in 3 laps": stop["lap"] - 3,
                                   "Box next lap": stop["lap"] - 1, "Box this lap": stop["lap"]})
        said_on = [lap for lap, _, w in self.said if w.startswith("Box this lap.")]
        self.assertEqual(said_on, [stop["lap"]])
        self.assertEqual(self.got["sim"].player.pit_stops, 1)
        self.assertIs(stop["made"], True)

    def test_the_stop_fills_to_100_percent_with_four_new_tyres_and_puts_fuel_in(self):
        take = next(r["take"] for r in self.rows if r["phase"] == "box" and not r["in_pit"])
        self.assertIs(take["new_tyres"], True)
        self.assertEqual(take["energy_to_pct"], 100)
        self.assertEqual(take["fuel_ratio"], 0.88)       # the measured one, not the garage's 0.99
        self.assertGreater(take["add_l"], 20.0)
        self.assertNotIn("full_tank", take)              # (a car with virtual energy: "Energy to 100 percent")
        before = [r["car"] for r in self.rows if r["phase"] == "box" and not r["in_pit"]][-1]
        after = next(r["car"] for r in self.rows if r["phase"] == "run2")
        self.assertLess(before["tread"], 85.0)           # worn by the first stint ...
        self.assertGreater(after["tread"], 99.0)         # ... and all four new out of the pits
        self.assertGreater(after["energy"], 99.0)        # ... and full again
        self.assertGreater(after["fuel"], before["fuel"] + 20.0)
        stop = self.final["stop"]
        self.assertEqual((stop["energy_to_pct"], stop["fuel_ratio"], stop["new_tyres"], stop["fill"]),
                         (100, take["fuel_ratio"], True, "full"))
        self.assertGreater(stop["fuel_added_l"], 20.0)
        self.assertGreater(stop["energy_added_pct"], 30.0)
        self.assertAlmostEqual(stop["still_s"], stop["game_s"], delta=1.0)
        # The car never ran low before the stop.
        self.assertGreater(min(r["car"]["energy"] for r in self.rows if r["phase"] in ON), 30.0)

    def test_the_sessions_done_are_in_the_state_for_the_session_s_own_car(self):
        today = time.strftime("%Y-%m-%d")
        self.assertIsNone(self.rows[0]["run"])
        got = self.got["state"]["data_run_sessions"]
        self.assertEqual(got, {"track": self.got["track"], "car": "Sim GT3", "car_known": True, "kind": "dry",
                               "sessions": {"60": today, "90": None}, "missing": ["90"], "both_done": False,
                               "done_words": "60 minute session done", "todo_words": "90 minute session still to do"})
        self.assertEqual(self.entry["sessions"], {"60": today, "90": None})
        self.assertEqual(self.final["sessions"], {"60": today, "90": None})

    def test_the_figures_measured_are_the_simulator_s_own(self):
        fig, car = self.entry["fig"], self.got["sim"].player
        self.assertLess(abs(fig["fuel_s_per_l"]["v"] - SIM_PER_L), 0.2 * SIM_PER_L)
        self.assertLess(abs(fig["fuel_ratio_lap"]["v"] - SIM_RATIO), 0.03 * SIM_RATIO)
        self.assertAlmostEqual(fig["fuel_per_lap"]["v"], car.burn, delta=0.02 * car.burn)
        self.assertAlmostEqual(fig["energy_per_lap"]["v"], car.eburn, delta=0.02 * car.eburn)
        self.assertAlmostEqual(fig["fade_s_per_lap"]["v"], car.fade, delta=0.012)
        self.assertEqual((fig["capacity_l"]["v"], fig["fuel_ratio_max"]["v"]), (100.0, 1.2))
        for name in ("lap_s", "wear_per_lap", "cold_tyre_s", "pit_lane_loss_s"):
            self.assertEqual(fig[name]["from"], "measured", name)

    def test_the_car_book_is_written_as_the_run_goes_and_holds_it_as_one_run(self):
        # Written as soon as something is measured (2 clean laps: the tyre wear), then once a lap at
        # most (and at the stop), and once more at the end: every write the same run.
        puts = self.book.puts
        self.assertGreater(len(puts), 10)
        self.assertEqual(set(puts), {True})
        laps = self.rows[-1]["lap"]
        self.assertLessEqual(len(puts), laps + 2)
        self.assertEqual({r["puts"] for r in self.rows if r["phase"] in (None, "garage")}, {0})
        first = next(r for r in self.rows if r["puts"])
        self.assertEqual((first["phase"], first["lap"]), ("run1", 4))    # the out-lap and 2 clean laps done
        by_lap = {}
        for r in self.rows:
            by_lap.setdefault(r["lap"], set()).add(r["puts"])
        for lap, seen in by_lap.items():                 # never more than twice in one lap (a lap and the stop)
            self.assertLessEqual(max(seen) - min(seen), 2, lap)
        runs = {run for _, run in self.book.given}
        self.assertEqual(len(runs), 1)                   # one run's own mark on every write
        self.assertRegex(runs.pop(), r"^[0-9a-f]{16}$")
        # Never a session done until the run was completed by its plan: only the last write says "60".
        self.assertEqual([s for s, _ in self.book.given], [None] * (len(puts) - 1) + ["60"])
        self.assertEqual(os.listdir(self.tmp.name), [datarun.BOOK_NAME])
        entry = self.entry
        self.assertEqual((entry["car"], entry["cls"], entry["runs"], entry["kind"]), ("Sim GT3", "LMGT3", 1, "dry"))
        self.assertNotIn("run", entry)                   # (its mark stays in the file, never given out)
        self.assertLessEqual(set(entry["fig"]), set(raceplan.BOOK_FIGURES))
        self.assertEqual(sorted(entry["fig"]), sorted(["capacity_l", "cold_tyre_s", "energy_per_lap", "fade_s_per_lap",
                                                       "fuel_per_lap", "fuel_ratio_lap", "fuel_ratio_max", "fuel_s_per_l",
                                                       "lap_s", "pit_lane_loss_s", "wear_per_lap",
                                                       *raceplan.CORNER_FIGURES]))
        # Each corner's wear beside the worst tyre's, and the tyres the car ran on and has.
        corners = [entry["fig"][name]["v"] for name in raceplan.CORNER_FIGURES]
        self.assertEqual({entry["fig"][name]["from"] for name in raceplan.CORNER_FIGURES}, {"measured"})
        self.assertLessEqual(max(corners), entry["fig"]["wear_per_lap"]["v"] * 1.05)
        self.assertGreater(min(corners), 0.0)
        self.assertGreater(len(set(corners)), 1)             # the simulator wears each corner differently
        self.assertEqual((entry["tyre_name"], entry["tyres"]), ("Medium", ["Medium", "Wet"]))
        self.assertEqual(self.book.rows()[0]["runs"], 1)
        self.assertTrue(self.final["note"].startswith("Data run complete."))
        self.assertTrue(self.final["note"].endswith(engmod.DATARUN_SAVED), self.final["note"])
        self.assertEqual(self.rows[-1]["calls"]["note"], engmod.DATARUN_SAVED)

    def test_the_plan_picker_is_quiet_while_the_run_is_on_and_only_then(self):
        self.assertTrue(self.rows[0]["asked"])
        self.assertFalse([r["phase"] for r in self.rows if r["phase"] in ON and r["asked"]])
        self.assertTrue(all(r["asked"] for r in self.rows[:-1] if r["phase"] == "done"))
        self.assertEqual({r["guide"]["key"] for r in self.rows if r["phase"] in ON}, {"datarun"})
        self.assertEqual({r["guide"] and r["guide"]["key"] for r in self.rows if r["phase"] == "done"}, {None})

    def test_nothing_is_written_to_the_real_logs_and_the_loop_reports_no_error(self):
        self.assertEqual(self.got["errors"], "")
        self.assertEqual(self.real_after, self.real_before)
        self.assertTrue(self.got["state"]["session"]["finished"])

    def test_the_next_run_starts_on_the_ratio_the_car_book_holds(self):
        got = practice(book=datarun.CarBook(self.tmp.name), stop_when=lambda s: (s["data_run"] or {}).get("phase") == "run1")
        words = run_words(got["said"])
        self.assertEqual(len(words), 1, words)
        # The car book has this car's burn: a light start, on the usual margin (1.5 laps).
        self.assertEqual(words[0], "Practice data run, 60 minutes. Virtual energy 47 percent, 16 laps. "
                                   "Fuel ratio 0.88. You should see 41 litres. One stop, I will call it.")
        start = got["rows"][-1]["run"]["start"]
        self.assertEqual((start["fill"], start["margin_laps"], start["ratio_from"]), ("light", 1.5, "measured"))
        self.assertAlmostEqual(start["seen"]["fuel_l"], 41.4, delta=0.2)
        self.assertEqual(len(self.book.puts), self.puts_n)


class EngineerDataRunEarlyStopTests(unittest.TestCase):
    """The first real data run (a GT3 at Portimao, 60 minutes): "Box in 3 laps.", "Fuel ratio too
    low. Set 0.82." and "Box next lap.", and the driver came in at the next pit entry, a lap before
    the stop planned. The state at the stop showed it: the take worked for lap 15, while the run's
    stop and its plan were still lap 16. The box call with the fill is made only on the stop's own
    lap, so it was never made, and no earlier call had the fill in it: the driver came in with no
    instructions. Here the same, in the simulator: the driver boxes as soon as the stop is a lap
    away, with the pit menu's ratio below the one measured."""

    @classmethod
    def setUpClass(cls):
        def early(orders, state):
            ns = state.get("next_stop") or {}
            if orders and orders.get("stop_lap") is not None and ns.get("laps_until") == 1:
                return dict(orders, stop_lap=orders["stop_lap"] - 1)      # in at the next pit entry
            return orders
        with tempfile.TemporaryDirectory() as tmp:
            cls.got = practice(book=CountingBook(tmp), ratio=0.80, obey=early)
        cls.rows, cls.said = cls.got["rows"], cls.got["said"]
        cls.at = next(r for r in cls.rows if r["in_pit"] and r["phase"] == "box")
        cls.planned = cls.at["run"]["stop"]["lap"]

    def test_the_car_came_in_a_lap_before_the_stop_planned_as_it_did_in_the_game(self):
        self.assertEqual(self.got["errors"], "")
        self.assertEqual(self.at["lap"], self.planned - 1)
        self.assertEqual(self.at["take"]["lap"], self.planned - 1)       # worked for the lap it came in on
        self.assertEqual(self.at["base"]["stop_laps"], [self.planned])  # ... the plan still the lap after
        self.assertIn("Fuel ratio too low. Set 0.88.", [w for _, _, w in self.said])

    def test_every_call_before_it_had_the_set_up_and_the_pit_lane_says_it_again(self):
        take = next(r["take"] for r in self.rows if r["phase"] == "run1" and r["take"] and r["lap"] == self.planned - 1)
        self.assertEqual(box_words(self.said), countdown(take)[:3])     # 5 laps, 3 laps, next lap: all with the fill
        pit = [(lap, w) for lap, phase, w in self.said if w.startswith("In the pits.")]
        fill = box_call(self.at["take"], "In the pits.")
        self.assertEqual(pit, [(self.planned - 1, fill)])               # once, as the car came in
        self.assertTrue(fill.endswith("Fuel ratio 0.88. 88 litres. All New Mediums."), fill)

    def test_mains_stop_box_shows_the_stop_until_the_car_leaves_the_pits(self):
        card = self.at["countdown"]
        self.assertEqual((card["head"], card["tyres"], card["fuel"]),
                         ("IN THE PITS", "All New Mediums", "Energy 100% · Ratio 0.88 · 88 L"))
        before = [r["countdown"]["head"] for r in self.rows if not r["in_pit"] and r["countdown"]
                  and r["phase"] == "run1"]
        self.assertEqual(list(dict.fromkeys(before)), ["BOX IN 5 LAPS", "BOX IN 4 LAPS", "BOX IN 3 LAPS",
                                                        "BOX IN 2 LAPS", "BOX NEXT LAP"])
        out = next(i for i, r in enumerate(self.rows) if r["phase"] == "run2" and not r["in_pit"])
        self.assertIsNone(self.rows[out]["countdown"])                   # gone once out of the pit lane
        self.assertTrue(all(r["countdown"] for r in self.rows[self.rows.index(self.at):out]))


class EngineerDataRunGarageTests(unittest.TestCase):
    def back_to_the_garage_on(self, lap):
        went = []

        def steer(sim, eng, state):
            p = state["player"]
            if not went and p["lap"] == lap and not p["in_pit"] and sim.player.frac > 0.5:
                went.append(lap)
                sim.to_garage()

        with tempfile.TemporaryDirectory() as tmp:
            book = CountingBook(tmp)
            got = practice(book=book, steer=steer)
            got["entry"] = book.entry("sim", got["track"], CAR_MODELS["LMGT3"])
        self.assertEqual(went, [lap])
        self.assertEqual(got["errors"], "")
        self.assertEqual(set(book.puts), {True})
        self.assertEqual(got["entry"]["runs"], 1)        # written as it went: one run
        return got

    def check_no_plan_change(self, got):
        words = [w for _, _, w in got["said"]]
        self.assertEqual(sum(1 for w in words if w.startswith(GARAGE_LINE)), 1)
        self.assertFalse([w for w in words if any(x in w for x in NEVER_SAID)])
        bases = [r["base"] for r in got["rows"] if r["base"]]
        self.assertEqual({b["key"] for b in bases}, {"datarun"})
        self.assertEqual({b["changed"] for b in bases}, {None})
        self.assertNotIn("suspended", {b["status"] for b in bases})
        self.assertEqual(got["sim"].player.pit_stops, 1)
        self.assertEqual(got["rows"][-1]["phase"], "done")

    def test_a_car_put_back_in_the_garage_is_told_so_once_and_the_stop_is_planned_again(self):
        got = self.back_to_the_garage_on(9)
        rows = got["rows"]
        self.assertEqual(phases(rows), [None, "garage", "run1", "garage", "run1", "box", "run2", "done"])
        self.check_no_plan_change(got)
        self.assertEqual(run_words(got["said"])[1:], [SIM_RATIO_LINE, GARAGE_AGAIN,
                                                      "Data run complete. Measured fuel ratio 0.88, fuel use, tyre wear, "
                                                      "tyre fade, lap time per litre and the pit lane." + SIXTY_DONE])
        # The light start that is left still reaches the stop: never dry.
        self.assertGreater(min(r["car"]["fuel"] for r in rows if r["phase"] in ON), 1.0)
        back = next(i for i, r in enumerate(rows) if r["car"] and r["in_pit"] and r["lap"] == 9)
        first = {r["base"]["stop_laps"][0] for r in rows[:back] if r["base"]}
        again = {r["base"]["stop_laps"][0] for r in rows[back:] if r["base"]}
        self.assertEqual(len(first), 1)
        self.assertEqual(len(again), 1)                  # planned once more, from where the session is
        self.assertGreater(min(again), max(first))
        self.assertIn("the stop is planned again", rows[back]["run"]["note"])
        self.assertEqual(rows[back]["base"]["status"], "waiting")
        stop = rows[-1]["run"]["stop"]
        self.assertEqual({stop["lap"]}, again)
        take = [r["take"] for r in rows if r["phase"] == "box" and not r["in_pit"]][-1]
        self.assertEqual(box_words(got["said"])[-4:], countdown(take))
        self.assertEqual([lap for lap, _, w in got["said"] if w.startswith("Box this lap.")], [stop["lap"]])
        self.assertLess(abs(got["entry"]["fig"]["fuel_ratio_lap"]["v"] - SIM_RATIO), 0.03 * SIM_RATIO)

    def test_the_garage_on_the_lap_of_the_stop_is_not_the_stop_and_not_a_missed_one(self):
        got = self.back_to_the_garage_on(14)
        rows = got["rows"]
        self.assertEqual(phases(rows), [None, "garage", "run1", "box", "garage", "run1", "box", "run2", "done"])
        self.check_no_plan_change(got)
        stop = rows[-1]["run"]["stop"]
        self.assertGreater(stop["lap"], 15)
        called = [(lap, w) for lap, _, w in got["said"] if w.startswith("Box this lap.")]
        self.assertEqual([lap for lap, _ in called], [14, stop["lap"]])
        take = [r["take"] for r in rows if r["phase"] == "box" and not r["in_pit"]][-1]
        self.assertEqual(called[1][1], box_call(take))
        self.assertIs(take["new_tyres"], True)
        self.assertEqual(take["energy_to_pct"], 100)
        self.assertGreater(take["add_l"], 20.0)
        self.assertGreater(min(r["car"]["fuel"] for r in rows if r["phase"] in ON), 1.0)

    def test_a_stop_the_driver_drives_past_is_planned_again_without_a_plan_change_call(self):
        def obey(orders, state):                 # the driver stays out until lap 15, whatever is called
            return orders if state["player"]["lap"] > 15 else None

        with tempfile.TemporaryDirectory() as tmp:
            book = CountingBook(tmp)
            got = practice(book=book, obey=obey)
        rows = got["rows"]
        self.assertEqual(got["errors"], "")
        self.assertFalse([w for _, _, w in got["said"] if any(x in w for x in NEVER_SAID)])
        laps = []
        for r in rows:
            lap = r["base"]["stop_laps"][0] if r["base"] and r["base"]["stop_laps"] else None
            if lap is not None and (not laps or laps[-1] != lap):
                laps.append(lap)
        self.assertEqual(laps[0], 14)
        self.assertGreater(len(laps), 1)
        self.assertEqual(laps, sorted(laps))
        self.assertEqual({r["base"]["changed"] for r in rows if r["base"]}, {None})
        stop = rows[-1]["run"]["stop"]
        self.assertEqual((stop["made"], stop["lap"]), (True, laps[-1]))
        self.assertGreater(stop["lap"], 15)
        self.assertEqual(got["sim"].player.pit_stops, 1)
        self.assertEqual(set(book.puts), {True})


class EngineerDataRunLitresCarTests(unittest.TestCase):
    def test_a_car_filled_in_litres_is_given_litres_and_no_ratio(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = CountingBook(tmp)
            # An earlier run measured this car's burn (2.7 L a lap) and lap time here: a light start on them.
            self.assertTrue(book.put("sim", Simulator(race_minutes=60, seed=12).track.name, CAR_MODELS["LMP2"], "dry",
                                     "LMP2", {"fuel_per_lap": {"v": 2.7, "n": 10, "from": "measured"},
                                              "lap_s": {"v": CLASSES["LMP2"][0] + 4.0, "n": 10, "from": "measured"}},
                                     "2026-12-01"))
            book.puts.clear()
            got = practice("LMP2", ratio=None, book=book)
            entry = book.entry("sim", got["track"], CAR_MODELS["LMP2"])
        rows, said = got["rows"], got["said"]
        self.assertEqual(got["errors"], "")
        self.assertEqual(phases(rows), [None, "garage", "run1", "box", "run2", "done"])
        words = run_words(said)
        self.assertEqual(len(words), 2, words)
        self.assertRegex(words[0], r"^Practice data run, 60 minutes\. Fuel \d+ litres, \d+ laps\. "
                                   r"One stop, I will call it\.$")
        self.assertEqual(words[1], "Data run complete. Measured fuel use, tyre wear, tyre fade, "
                                   "lap time per litre and the pit lane." + SIXTY_DONE)
        on = [(lap, w) for lap, phase, w in said if phase in ON]
        self.assertFalse([w for _, w in on if "ratio" in w.lower() or "nergy" in w])
        run = rows[-1]["run"]
        stop = run["stop"]
        self.assertEqual((run["start"]["fill"], run["start"]["margin_laps"]), ("light", 1.5))
        called = [(lap, w) for lap, w in on if w.startswith("Box this lap.")]
        self.assertEqual(called, [(stop["lap"], "Box this lap. Fuel, full tank. All New Mediums.")])
        take = [r["take"] for r in rows if r["phase"] == "box" and not r["in_pit"]][-1]
        self.assertIs(take["full_tank"], True)
        self.assertEqual((stop["fuel_l"], stop["fill"]), (75.0, "full"))
        started = next(r["car"] for r in rows if r["phase"] == "run1")
        before = [r["car"] for r in rows if r["phase"] == "box" and not r["in_pit"]][-1]
        after = next(r["car"] for r in rows if r["phase"] == "run2")
        self.assertLess(started["fuel"], 75.0 - datarun.LOAD_GAP_L)     # a light start ...
        self.assertGreater(before["fuel"], 1.0)                          # ... that reached the stop
        self.assertGreater(after["fuel"], 74.0)                          # ... and a full tank after it
        self.assertGreater(stop["fuel_added_l"], 40.0)
        self.assertGreater(after["tread"], 99.0)
        self.assertEqual(set(book.puts), {True})
        self.assertEqual(entry["runs"], 2)               # the earlier run, and this one once however often written
        self.assertEqual(entry["sessions"]["60"], time.strftime("%Y-%m-%d"))
        fig, car = entry["fig"], got["sim"].player
        self.assertNotIn("fuel_ratio_lap", fig)
        self.assertNotIn("energy_per_lap", fig)
        self.assertNotIn("fuel_ratio_max", fig)
        self.assertAlmostEqual(fig["fuel_per_lap"]["v"], car.burn, delta=0.02 * car.burn)
        self.assertLess(abs(fig["fuel_s_per_l"]["v"] - SIM_PER_L), 0.2 * SIM_PER_L)
        self.assertEqual(fig["capacity_l"]["v"], 75.0)


class EngineerDataRunOffTests(unittest.TestCase):
    def test_a_run_turned_off_half_way_keeps_what_it_measured(self):
        off = []

        def steer(sim, eng, state):
            if not off and state["player"]["lap"] == 10 and sim.player.frac > 0.3:
                off.append(eng.data_run(False))
                sim.player.burn *= 0.9           # from here the car is thrifty: only the run saw it thirsty

        with tempfile.TemporaryDirectory() as tmp:
            book = CountingBook(tmp)
            got = practice(book=book, steer=steer, stop_when=lambda s: s["player"]["lap"] >= 18)
            entry = book.entry("sim", got["track"], CAR_MODELS["LMGT3"])
        rows = got["rows"]
        self.assertEqual((off, got["errors"]), ([True], ""))
        self.assertEqual(phases(rows), [None, "garage", "run1", None])
        self.assertEqual(run_words(got["said"])[1:], [SIM_RATIO_LINE,
                                                      "Data run ended. Measured fuel ratio 0.88, fuel use and tyre wear."
                                                      + KEPT_STILL_TO_DO])
        self.assertFalse([w for _, _, w in got["said"] if any(x in w for x in NEVER_SAID)])
        # The stop was four laps off when the run went off: "Box in 5 laps." only, never the rest.
        self.assertEqual([w.split(".")[0] for w in box_words(got["said"])], ["Box in 5 laps"])
        after = rows[next(i for i, r in enumerate(rows) if r["lap"] == 10 and r["phase"] is None):]
        self.assertEqual({(r["run"], r["base"], r["guide"]) for r in after}, {(None, None, None)})
        self.assertTrue(all(r["asked"] for r in after))  # the plan picker is asked again
        # Written as it went, and once more on the update the run went off: one run, no session.
        self.assertEqual(set(book.puts), {True})
        on = [r["puts"] for r in rows if r["phase"] in ON]
        self.assertGreater(max(on), 3)
        self.assertEqual({r["puts"] for r in after}, {max(on) + 1})
        self.assertEqual({s for s, _ in book.given}, {None})
        self.assertEqual(entry["sessions"], {"60": None, "90": None})
        self.assertEqual(after[-1]["calls"]["note"], engmod.DATARUN_SAVED)
        fig = entry["fig"]
        self.assertEqual(entry["runs"], 1)
        self.assertLess(abs(fig["fuel_ratio_lap"]["v"] - SIM_RATIO), 0.03 * SIM_RATIO)
        self.assertAlmostEqual(fig["fuel_per_lap"]["v"], 2.6, delta=0.05)
        self.assertNotIn("fuel_s_per_l", fig)            # one stint: no lap time per litre
        self.assertNotIn("pit_lane_loss_s", fig)
        # The measured ratio is the floor of the ordinary ratio figures for the rest of the session.
        eng = got["eng"]
        self.assertLess(max(eng.ratio_laps), 0.80)       # the laps now say 0.78 ...
        self.assertAlmostEqual(eng._thirstiest_ratio(), SIM_RATIO, delta=0.01)
        self.assertGreaterEqual(after[-1]["ratio"], 0.87)        # ... and the figure shown stays the run's

    def test_a_run_with_no_car_book_says_its_figures_are_not_saved(self):
        off = []

        def steer(sim, eng, state):
            if not off and state["player"]["lap"] == 8:
                off.append(eng.data_run(False))

        got = practice(book=None, minutes=30, steer=steer, stop_when=lambda s: s["player"]["lap"] >= 9)
        self.assertEqual((off, got["errors"]), ([True], ""))
        self.assertEqual(got["rows"][-1]["calls"]["note"], engmod.DATARUN_NO_BOOK)
        self.assertIsNone(got["rows"][-1]["run"])

    def test_an_engineer_that_is_closed_in_the_middle_of_a_run_keeps_what_the_run_measured(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = CountingBook(tmp)
            got = practice(book=book, stop_when=lambda s: s["player"]["lap"] >= 9)
            n = len(book.puts)
            got["eng"].close()
            got["eng"].close()                   # again: nothing more
            entry = book.entry("sim", got["track"], CAR_MODELS["LMGT3"])
        self.assertEqual(book.puts, [True] * (n + 1))
        self.assertEqual(entry["runs"], 1)
        self.assertLess(abs(entry["fig"]["fuel_ratio_lap"]["v"] - SIM_RATIO), 0.03 * SIM_RATIO)
        self.assertEqual(run_words(got["said"])[-1], SIM_RATIO_LINE)       # (the end line: made, not yet said)
        done = got["eng"]._run_lines[-1]
        self.assertEqual(done["key"], "datarun_done")
        self.assertTrue(done["text"].startswith("Data run ended. Measured fuel ratio 0.88"), done)
        self.assertIn(datarun.KEPT_WORDS, done["text"])

    def test_a_session_that_ends_before_the_stop_ends_the_run_and_saves_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = CountingBook(tmp)
            # (An hour is planned for; the flag comes after 19 minutes: lap 10.)
            got = practice(book=book, steer=lambda sim, eng, state: setattr(sim, "finished", sim.t >= 19 * 60))
            entry = book.entry("sim", got["track"], CAR_MODELS["LMGT3"])
        self.assertEqual(got["errors"], "")
        self.assertEqual(phases(got["rows"]), [None, "garage", "run1", "done"])
        self.assertEqual(set(book.puts), {True})
        self.assertEqual({s for s, _ in book.given}, {None})                 # ended early: no session done
        self.assertEqual(entry["runs"], 1)
        self.assertTrue(run_words(got["said"])[-1].startswith("Data run ended. Measured fuel ratio 0.88"))
        self.assertTrue(run_words(got["said"])[-1].endswith(KEPT_STILL_TO_DO))
        self.assertIn("fuel_ratio_lap", entry["fig"])


class EngineerDataRunKeptTests(unittest.TestCase):
    """The first real data run was lost: the app was stopped by closing its console window, which
    ends the process, and the run's figures were only ever written at its end. Now they are written
    as the run goes, the console window's close writes the run, and so does the game going away."""

    def kept(self, until):
        """A simulated practice driven to the end of lap `until` and then cut off: no close(), no end."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        book = CountingBook(tmp.name)
        got = practice(book=book, stop_when=lambda s: s["player"]["lap"] >= until)
        got["book"], got["folder"] = book, tmp.name
        return got

    def test_a_run_cut_off_with_no_end_has_its_figures_in_the_book_after_the_lap_before(self):
        for until, phase in ((9, "run1"), (20, "run2")):
            got = self.kept(until)
            run = got["rows"][-1]["run"]
            self.assertEqual((got["errors"], run["phase"]), ("", phase), until)
            # As the app finds it after a kill: a new book reading the file.
            entry = datarun.CarBook(got["folder"]).entry("sim", got["track"], CAR_MODELS["LMGT3"])
            fig = entry["fig"]
            self.assertEqual(entry["runs"], 1, until)
            self.assertEqual(entry["sessions"], {"60": None, "90": None}, until)   # never a session for a part run
            self.assertLess(abs(fig["fuel_ratio_lap"]["v"] - SIM_RATIO), 0.03 * SIM_RATIO, until)
            self.assertEqual(fig["lap_s"]["n"], run["laps"]["clean"], until)          # every clean lap so far
            self.assertEqual(set(got["book"].puts), {True})
            self.assertEqual({s for s, _ in got["book"].given}, {None})
            if phase == "run2":
                for name in ("pit_lane_loss_s", "cold_tyre_s"):        # measured at the stop and after it
                    self.assertIn(name, fig, name)

    def app(self, got):
        from race_engineer import server
        from race_engineer.strategist import Strategist
        app = server.App(lambda: Simulator(race_minutes=60, seed=12), log_dir=None, use_claude=False,
                         strategist=Strategist(enabled=False), voice=False)
        app.engineer, app.car_book = got["eng"], got["book"]
        return app, server

    def ended(self, got):
        """The run ended and written: its done line, the last write one of the same run, one run in the book."""
        eng = got["eng"]
        self.assertEqual(eng._run.phase, "done")
        done = eng._run_lines[-1]
        self.assertEqual(done["key"], "datarun_done")
        self.assertTrue(done["text"].startswith("Data run ended. Measured fuel ratio 0.88"), done)
        self.assertIn(datarun.KEPT_WORDS, done["text"])
        self.assertEqual(len({r for _, r in got["book"].given}), 1)
        self.assertEqual(datarun.CarBook(got["folder"]).entry("sim", got["track"], CAR_MODELS["LMGT3"])["runs"], 1)
        self.assertEqual(eng._run_calls_state()["note"], engmod.DATARUN_SAVED)

    def test_closing_the_console_window_puts_the_volume_back_writes_the_run_and_closes_the_radio_log(self):
        from race_engineer import ducking
        got = self.kept(9)
        app, server = self.app(got)
        order, eng = [], got["eng"]
        close = eng.close
        eng.close = lambda: (order.append("run"), close())
        app.ducker = mock.Mock(close=lambda: order.append("volume"))
        app.radio_log = mock.Mock(close=lambda: order.append("radio log"))
        n = len(got["book"].puts)
        self.assertFalse(ducking.console_close_handler(app.console_close)(ducking.CTRL_CLOSE_EVENT))
        self.assertEqual(order, ["volume", "run", "radio log"])
        self.assertEqual(len(got["book"].puts), n + 1)
        self.ended(got)
        self.assertTrue(app._closing)                   # the update loop makes no more passes

    def test_the_console_close_never_waits_long_for_a_loop_that_is_stuck(self):
        from race_engineer import ducking
        got = self.kept(9)
        app, server = self.app(got)
        app._loop_lock.acquire()                        # a pass of the loop that never ends
        try:
            with mock.patch.object(server, "CLOSE_WAIT_S", 0.2):
                began = time.monotonic()
                ducking.console_close_handler(app.console_close)(ducking.CTRL_CLOSE_EVENT)
                self.assertLess(time.monotonic() - began, 2.0)
        finally:
            app._loop_lock.release()
        self.ended(got)                                 # written all the same

    def test_the_game_going_away_ends_the_run_and_writes_it(self):
        got = self.kept(9)
        app, server = self.app(got)
        closed = []
        close = got["eng"].close
        got["eng"].close = lambda: (closed.append(1), close())
        app._live = True                                # a session was on ...
        app._wait("Waiting for Le Mans Ultimate. The game has been closed.")     # ... and the game went away
        self.assertEqual(closed, [1])
        self.ended(got)
        n = len(got["book"].puts)
        app._wait("Waiting for Le Mans Ultimate. The game has been closed.")     # still waiting: nothing more
        self.assertEqual((closed, len(got["book"].puts)), ([1], n))

    def test_a_short_wait_leaves_the_run_on_and_the_same_session_goes_on_counting_laps(self):
        # A replay (either game's), iRacing's data stalling, the car not in the session yet: the same
        # session comes back. The run was ended for good on any wait, so a 60 or 90 minute session was lost.
        from race_engineer import iracing_source, lmu_source
        got = self.kept(8)
        app, server = self.app(got)
        eng, sim = got["eng"], got["sim"]
        closed = []
        close = eng.close
        eng.close = lambda: (closed.append(1), close())
        laps = eng._run.state()["laps"]["clean"]
        app._live = True
        for message in (iracing_source.REPLAY, lmu_source.REPLAY, iracing_source.STALLED, iracing_source.NO_CAR,
                        iracing_source.NO_SESSION, "Session found. Waiting for your car to join it."):
            app._wait(message)
            self.assertFalse(server.game_gone(message), message)
        self.assertEqual(closed, [])
        self.assertEqual(eng._run.phase, "run1")
        n = len(got["book"].puts)
        state = None
        for _ in range(600):                            # the same session back: two more laps
            sim.step(0.5)
            state = eng.update(sim.snapshot())
            sim.follow(eng.orders)
            if state["player"]["lap"] >= 10:
                break
        run = state["data_run"]
        self.assertIn(run["phase"], ("run1", "box"))
        self.assertGreater(run["laps"]["clean"], laps)  # still counting laps
        self.assertGreater(len(got["book"].puts), n)    # and still written as it goes, as one run
        self.assertEqual(len({r for _, r in got["book"].given}), 1)
        self.assertEqual(closed, [])

    def test_only_the_game_gone_or_its_session_over_is_an_end(self):
        from race_engineer import auto_source, iracing_source, lmu_source, server
        for message in (auto_source.WAITING, iracing_source.WAITING, lmu_source.NO_SESSION,
                        "Waiting for Le Mans Ultimate. The game has been closed.",
                        'Waiting for Le Mans Ultimate. Start the game (with "Enable external plugins" on in its settings).'):
            self.assertTrue(server.game_gone(message), message)
        for message in (iracing_source.REPLAY, lmu_source.REPLAY, iracing_source.STALLED, iracing_source.NO_CAR,
                        iracing_source.NO_SESSION, "Session found. Waiting for your car to join it.", None, ""):
            self.assertFalse(server.game_gone(message), message)

    def test_the_game_going_away_after_a_short_wait_still_ends_the_run(self):
        from race_engineer import iracing_source
        got = self.kept(9)
        app, server = self.app(got)
        app._live = True
        app._wait(iracing_source.REPLAY)                # a replay ...
        self.assertEqual(got["eng"]._run.phase, "run1")
        app._wait(iracing_source.WAITING)               # ... then iRacing closed
        self.ended(got)

    def test_a_run_ended_early_never_says_kept_when_the_book_could_not_be_written(self):
        got = self.kept(9)
        eng = got["eng"]
        with mock.patch.object(got["book"], "put", return_value=False):
            eng.close()
        done = eng._run_lines[-1]
        self.assertEqual(done["key"], "datarun_done")
        self.assertTrue(done["text"].startswith("Data run ended. Measured fuel ratio 0.88"), done)
        self.assertNotIn(datarun.KEPT_WORDS, done["text"])
        self.assertTrue(done["text"].endswith(STILL_TO_DO), done)
        self.assertIn(engmod.DATARUN_NOT_SAVED, eng._run_calls_state()["note"])


class EngineerDataRunOnTrackTests(unittest.TestCase):
    def test_a_run_switched_on_out_on_the_track_leaves_the_engineers_own_calls_until_the_car_pits(self):
        # The run waits for the pits ("Data run: box to start it."). Until then its stop is not the
        # one followed (it was: the screen showed the run's stop as locked, and the plan picker and
        # the practice plans were quiet for a run that had not begun).
        seen = []

        def steer(sim, eng, state):
            seen.append(((state["data_run"] or {}).get("phase"), state["player"]["in_pit"],
                         (state["next_stop"] or {}).get("source"), len(state["plans"] or [])))

        got = practice(garage=False, steer=steer, stop_when=lambda st: st["player"]["lap"] >= 4)
        self.assertEqual(got["errors"], "")
        self.assertEqual([w for _, _, w in got["said"] if w.startswith("Data run")], ["Data run: box to start it."])
        waiting = [(s, r) for s, r in zip(seen, got["rows"]) if s[0] == "garage" and not s[1]]
        self.assertGreater(len(waiting), 300)                   # (laps 1 to 4, two updates a second)
        self.assertNotIn("locked", {s[2] for s, _ in waiting})
        with_plans = [(s, r) for s, r in waiting if s[3]]
        self.assertGreater(len(with_plans), 200)
        self.assertEqual({s[2] for s, _ in with_plans}, {"recommended"})
        self.assertTrue(all(r["asked"] for _, r in with_plans))  # the plan picker is asked as in any session

    def test_a_car_with_no_fuel_ratio_in_its_menu_is_never_told_a_ratio_at_the_stop(self):
        # A Hypercar whose pit menu has neither a ratio nor a fuel item set: the box call gives the
        # energy and the litres, as every other box call for such a car does. It used to say
        # "Fuel ratio 0.49.", a setting the car does not have.
        got = practice("Hypercar", ratio=None, stop_when=lambda st: (st["data_run"] or {}).get("phase") == "run2")
        self.assertEqual(got["errors"], "")
        called = [w for _, _, w in got["said"] if w.startswith("Box this lap.")]
        self.assertEqual(len(called), 1, called)
        self.assertRegex(called[0], r"^Box this lap\. Energy to \d+ percent, \d+ laps\. Fuel, \d+ litres\. "
                                    r"All New Mediums\.$")
        self.assertFalse([w for _, _, w in got["said"] if w.startswith("Box") and "ratio" in w])
        take = [r["take"] for r in got["rows"] if r["phase"] == "box" and r["take"]][-1]
        self.assertIsNone(take["fuel_ratio"])


class EngineerDataRunSpoiledLapTests(unittest.TestCase):
    def test_a_lap_the_game_marks_invalid_half_way_round_is_not_a_clean_lap_for_the_run(self):
        # Track limits on lap 4 (the flag clear as the lap began, set half way round): the run used
        # to count it clean and fit lap times on it.
        def flagged(lap):
            def steer(sim, eng, state):
                if not hasattr(eng, "_test_wrapped"):
                    update = eng.update

                    def wrapped(snap):
                        p = next(c for c in snap.cars if c.id == snap.player_id)
                        if p.laps + 1 == lap and p.lap_frac > 0.5:
                            snap = replace(snap, extra={**snap.extra, "lap_invalid": True})
                        return update(snap)

                    eng.update, eng._test_wrapped = wrapped, True
            return steer

        def clean_by(lap, got):
            return max(r["run"]["laps"]["clean"] for r in got["rows"] if r["run"] and r["lap"] <= lap)

        until = (lambda st: st["player"]["lap"] >= 7)
        plain, spoiled = practice(stop_when=until), practice(steer=flagged(4), stop_when=until)
        self.assertEqual((plain["errors"], spoiled["errors"]), ("", ""))
        self.assertEqual(clean_by(4, spoiled), clean_by(4, plain))      # the same until lap 4 is done
        self.assertEqual(clean_by(7, spoiled), clean_by(7, plain) - 1)  # and one fewer after it
        self.assertGreaterEqual(clean_by(7, plain), 4)


class EngineerDataRunRefusedTests(unittest.TestCase):
    def refused(self, session):
        with tempfile.TemporaryDirectory() as tmp:
            book = CountingBook(tmp)
            sim = Simulator(race_minutes=30, seed=3, session=session)
            eng = Engineer(log_dir=None)
            eng.set_car_book(book)
            self.assertIs(eng.data_run(True), False)     # before the first update: not known to be practice
            answers, states = [], []
            for _ in range(40):
                state = eng.update(sim.snapshot())
                answers.append(eng.data_run(True))
                states.append((state["data_run"], state["data_run_calls"], state["baseline"]))
                sim.step(0.5)
            self.assertIs(eng.data_run(False), False)
            eng.close()
            self.assertEqual(book.puts, [])
            self.assertEqual(os.listdir(tmp), [])
        return state, set(answers), states

    def test_a_run_asked_for_in_a_race_is_refused(self):
        for session in (None, 10, 13):
            state, answers, states = self.refused(session)
            self.assertEqual(state["session"]["kind"], "Race")
            self.assertEqual(answers, {False})
            self.assertEqual(set(states), {(None, None, None)})

    def test_a_run_asked_for_in_qualifying_is_refused(self):
        state, answers, states = self.refused(5)
        self.assertEqual(state["session"]["kind"], "Qualifying")
        self.assertEqual(answers, {False})
        self.assertEqual(set(states), {(None, None, None)})

    def test_a_run_is_taken_on_a_test_day_and_in_the_warm_up(self):
        for session in (0, 9):
            sim = Simulator(race_minutes=30, seed=3, session=session, in_garage=True)
            eng = Engineer(log_dir=None)
            eng.update(sim.snapshot())
            self.assertIs(eng.data_run(True), True)
            self.assertEqual(eng.update(sim.snapshot())["data_run"]["phase"], "garage")


class EngineerDataRunFailureTests(unittest.TestCase):
    def test_a_car_book_that_cannot_be_written_is_a_plain_note_and_never_stops_the_loop(self):
        with tempfile.TemporaryDirectory() as tmp:
            blocker = Path(tmp) / "a-file"
            blocker.write_text("not a folder")
            book = CountingBook(blocker)
            got = practice(book=book, minutes=40)
            got["eng"].close()                   # the last try, and no raise here either
        rows = got["rows"]
        self.assertEqual(got["errors"], "")
        self.assertEqual(phases(rows), [None, "garage", "run1", "box", "run2", "done"])
        self.assertTrue(got["state"]["session"]["finished"])
        self.assertTrue(book.puts)
        self.assertEqual(set(book.puts), {False})
        # Written as it went (once a lap at most, never tried again), then the end a few times at most.
        self.assertLessEqual(len(book.puts), rows[-1]["lap"] + 2 + engmod.DATARUN_WRITE_TRIES)
        self.assertLessEqual(sum(1 for s, _ in book.given if s), engmod.DATARUN_WRITE_TRIES)
        note = rows[-1]["run"]["note"]
        self.assertTrue(note.startswith("Data run complete."))
        self.assertTrue(note.endswith(engmod.DATARUN_NOT_SAVED), note)
        self.assertIn(engmod.DATARUN_NOT_SAVED, rows[-1]["calls"]["note"])
        for text in (note, rows[-1]["calls"]["note"]):
            self.assertNotIn(str(tmp), text)             # plain words: no path
            self.assertNotIn("Errno", text)

    def test_a_car_book_that_raises_is_a_plain_note_too(self):
        class BrokenBook:
            problem = None

            def __init__(self):
                self.puts = []

            def entry(self, *a, **kw):
                raise OSError("the disk is gone")

            def put(self, *a, **kw):
                self.puts.append(False)
                raise OSError("the disk is gone")

        off, book = [], BrokenBook()

        def steer(sim, eng, state):
            if not off and state["player"]["lap"] == 8:
                off.append(eng.data_run(False))

        got = practice(book=book, steer=steer, stop_when=lambda s: s["player"]["lap"] >= 9)
        self.assertEqual((off, got["errors"]), ([True], ""))
        self.assertEqual(phases(got["rows"]), [None, "garage", "run1", None])
        self.assertTrue(book.puts)
        self.assertEqual(set(book.puts), {False})
        self.assertEqual(got["rows"][-1]["calls"]["note"], engmod.DATARUN_NOT_SAVED)
        # Never "Kept in the car book." when the book could not be written (the screen note says so).
        self.assertEqual(run_words(got["said"])[-1], "Data run ended. Measured fuel ratio 0.88, fuel use and tyre wear." + STILL_TO_DO)

    def test_a_fault_in_the_run_stops_the_run_and_not_the_engineer(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = CountingBook(tmp)
            with mock.patch.object(datarun.DataRun, "update", side_effect=RuntimeError("the run broke")):
                got = practice(book=book, minutes=3)
        rows = got["rows"]
        self.assertGreater(len(rows), 300)               # every update was made
        self.assertTrue(got["state"]["session"]["finished"])
        self.assertEqual(got["errors"].count("Traceback"), 1)
        self.assertIn("RuntimeError: the run broke", got["errors"])
        self.assertEqual({r["phase"] for r in rows}, {None})
        self.assertEqual({r["base"] for r in rows}, {None})
        self.assertEqual(rows[-1]["calls"]["note"], engmod.DATARUN_FAULT)
        self.assertEqual(book.puts, [])
        self.assertFalse(run_words(got["said"]))


class LapLogHeaderTests(unittest.TestCase):
    def header(self, cls, ratio):
        with tempfile.TemporaryDirectory() as tmp:
            got = practice(cls, ratio=ratio, minutes=10, log_dir=tmp, stop_when=lambda s: s["player"]["lap"] >= 3)
            self.assertEqual(got["errors"], "")
            heads = []
            for path in sorted(Path(tmp).rglob("*.jsonl")):
                first = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
                if first.get("type") == "session":
                    heads.append(first)
        self.assertEqual(len(heads), 1)
        return heads[0]

    def test_the_lap_log_says_which_car_it_measured_its_tank_and_the_top_of_the_ratio_menu(self):
        head = self.header("LMGT3", 0.99)
        self.assertEqual((head["car"], head["capacity_l"], head["fuel_ratio_max"]), ("Sim GT3", 100.0, 1.2))
        self.assertEqual((head["cls"], head["session_kind"], head["race"]), ("LMGT3", "Practice", False))

    def test_a_car_with_no_ratio_menu_has_no_top_of_it_in_the_lap_log(self):
        head = self.header("LMP2", None)
        self.assertEqual((head["car"], head["capacity_l"]), ("Sim LMP2", 75.0))
        self.assertNotIn("fuel_ratio_max", head)

    def test_only_a_model_name_goes_in_as_the_car(self):
        self.assertEqual(engmod._car_model("  Sim GT3 "), "Sim GT3")
        self.assertEqual(len(engmod._car_model("x" * 500)), datarun.CAR_MAX)
        for nothing in (None, "", "   ", 5, ["Sim GT3"], {"car": "Sim GT3"}):
            self.assertIsNone(engmod._car_model(nothing))


# -- the run's lines in the pit calls ----------------------------------------------------------------

RATIO_LINE, DONE_LINE = "This car needs fuel ratio 0.86.", "Data run complete. Measured fuel ratio 0.86 and fuel use."
START_LINE = "Practice data run. Fuel 60 litres. One stop, I will call it."


def calls_state(lines, *, n=1, t=100.0, in_pit=False, finished=False):
    """A state with the data run's lines ([(key, words, made at)]) and nothing else to call."""
    state = {"session": {"elapsed_s": t, "finished": finished},
             "player": {"id": 1, "lap": 4, "in_pit": in_pit},
             "cars": [{"id": 1, "frac": 0.2}], "plans": [], "call": {}, "guide": None, "tyres": None,
             "data_run_calls": {"n": n, "note": None,
                                "lines": [{"key": k, "text": w, "at_s": at} for k, w, at in lines]}}
    state["next_stop"] = next_stop(state)
    return state


class DataRunCallsTests(unittest.TestCase):
    def hear(self, calls, lines, *, t=100.0, updates=12, **kw):
        """The same lines for six seconds of session time; everything said."""
        said = []
        for i in range(updates):
            said += calls.update(calls_state(lines, t=t + i * 0.5, **kw))
        return said

    def test_a_line_is_said_once_however_long_it_stays_in_the_state(self):
        calls = PitCalls()
        lines = [("datarun_ratio", RATIO_LINE, 99.0)]
        said = self.hear(calls, lines)
        self.assertEqual(said, [RATIO_LINE])
        self.assertIs(said[0].urgent, False)
        self.assertEqual(self.hear(calls, lines, t=110.0), [])
        self.assertEqual(self.hear(calls, lines, t=120.0, in_pit=True), [])      # nor in the pits later

    def test_lines_come_in_the_order_the_run_made_them(self):
        lines = [("datarun_ratio", RATIO_LINE, 99.0), ("datarun_done", DONE_LINE, 99.5)]
        self.assertEqual(self.hear(PitCalls(), lines), [RATIO_LINE, DONE_LINE])
        self.assertEqual(self.hear(PitCalls(), lines, in_pit=True), [RATIO_LINE, DONE_LINE])

    def test_the_lines_for_the_garage_are_said_in_the_pits_and_never_on_the_track(self):
        lines = [("datarun_start", START_LINE, 10.0), ("datarun_garage", GARAGE_LINE, 10.0)]
        self.assertEqual(self.hear(PitCalls(), lines), [])
        self.assertEqual(self.hear(PitCalls(), lines, in_pit=True), [START_LINE, GARAGE_LINE])
        # However long the car has stood there: what to set is still what to set.
        self.assertEqual(self.hear(PitCalls(), lines, in_pit=True, t=10.0 + 10 * DATARUN_KEEP_S),
                         [START_LINE, GARAGE_LINE])

    def test_a_line_that_could_not_be_said_for_two_minutes_is_let_go(self):
        lines = [("datarun_ratio", RATIO_LINE, 100.0)]
        self.assertEqual(self.hear(PitCalls(), lines, t=100.0 + DATARUN_KEEP_S + 1.0), [])
        self.assertEqual(self.hear(PitCalls(), lines, t=100.0 + DATARUN_KEEP_S - 10.0), [RATIO_LINE])

    def test_a_line_waits_for_the_voice(self):
        calls = PitCalls()
        lines = [("datarun_ratio", RATIO_LINE, 99.0)]
        for in_pit in (False, True):
            for i in range(8):
                state = calls_state(lines, t=100.0 + i * 0.5, in_pit=in_pit)
                self.assertEqual(calls.update(state, voice_free=False), [])
        self.assertEqual(self.hear(calls, lines, t=104.0), [RATIO_LINE])

    def test_the_end_of_the_run_is_said_after_the_flag_too(self):
        calls = PitCalls()
        lines = [("datarun_done", "Data run ended. Measured fuel use.", 99.0)]
        self.assertEqual(self.hear(calls, lines, finished=True), ["Data run ended. Measured fuel use."])
        self.assertEqual(self.hear(calls, lines, t=110.0, finished=True), [])

    def test_the_next_run_of_the_session_says_its_own_lines(self):
        calls = PitCalls()
        lines = [("datarun_ratio", RATIO_LINE, 99.0)]
        self.assertEqual(self.hear(calls, lines), [RATIO_LINE])
        self.assertEqual(self.hear(calls, [("datarun_ratio", RATIO_LINE, 109.0)], n=2, t=110.0), [RATIO_LINE])

    def test_no_run_means_no_lines(self):
        state = calls_state([])
        self.assertEqual(datarun_calls(state, False), {})
        state["data_run_calls"] = None
        self.assertEqual(datarun_calls(state, True), {})
        self.assertEqual(PitCalls().update(state), [])
        del state["data_run_calls"]
        self.assertEqual(PitCalls().update(state), [])
        self.assertEqual(datarun_calls(calls_state([(None, "x", 1.0), ("datarun_ratio", "", 1.0)]), True), {})


if __name__ == "__main__":
    unittest.main()
