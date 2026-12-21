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
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from race_engineer import datarun, plans, raceplan  # noqa: E402
from race_engineer import engineer as engmod  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.pitcalls import DATARUN_KEEP_S, PitCalls, datarun_calls, next_stop  # noqa: E402
from race_engineer.simulator import CAR_MODELS, CLASSES, Simulator  # noqa: E402

DAY = "2026-12-20"
START_RATIO_CAR = ("Practice data run. Virtual energy 100 percent, 33 laps. Fuel ratio 0.99. "
                   "You should see 96 litres. One stop, I will call it.")
START_LITRES_CAR = "Practice data run. Fuel 60 litres, 22 laps. One stop, I will call it."


def fig(v, n=9, src="measured"):
    return {"v": v, "n": n, "from": src}


# -- the car book ------------------------------------------------------------------------------------

class CarBookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.file = self.folder / datarun.BOOK_NAME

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
                        "capacity_l": {"v": 100.0, "n": None, "from": "game", "at": DAY}}}
        self.assertEqual(book.entry("lmu", "Sebring", "Model GT3 Evo"), want)
        again = datarun.CarBook(self.folder)                    # read from the file
        self.assertIsNone(again.problem)
        self.assertEqual(again.entry("lmu", "Sebring", "Model GT3 Evo", "dry"), want)
        self.assertEqual(again.rows(), [{"game": "lmu", "track": "Sebring", "car": "Model GT3 Evo", "cls": "GT3",
                                         "kind": "dry", "at": DAY, "runs": 1, "car_known": True,
                                         "track_temp_c": None, "air_temp_c": None}])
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
                                    "track_temp_c", "air_temp_c", "fig"})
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
        start = datarun.start_load(has_energy=True, capacity_l=96.0, fuel_per_lap=2.6, energy_per_lap=3.0, ratio_set=0.99)
        self.assertEqual(datarun.start_words(start), START_RATIO_CAR)
        self.assertEqual(datarun.start_words(datarun.start_load(**LITRES_CAR)), START_LITRES_CAR)
        # What is not known is left out, never guessed.
        self.assertEqual(datarun.start_words(datarun.start_load(**RATIO_CAR)),
                         "Practice data run. Virtual energy 100 percent, 33 laps. One stop, I will call it.")
        self.assertEqual(datarun.start_words(datarun.start_load(has_energy=False)),
                         "Practice data run. Full tank. One stop, I will call it.")
        self.assertEqual(datarun.start_words(datarun.start_load(**LITRES_CAR), stop=False),
                         "Practice data run. Fuel 60 litres, 22 laps. Not enough time for a stop.")

    def test_the_words_use_no_km_per_hour_no_dash_and_no_product_name(self):
        said = [START_RATIO_CAR, START_LITRES_CAR, datarun.RATIO_WORDS.format(ratio=0.86), datarun.GARAGE_WORDS,
                datarun.DONE_WORDS, datarun.ENDED_WORDS] + [c[1] + c[3] for c in datarun.CHECKS]
        for text in said:
            for bad in ("km/h", "kph", "\u2014", "\u2013", "Cl" + "aude", "pit this lap"):
                self.assertNotIn(bad.lower(), text.lower())
        self.assertEqual(datarun.RATIO_WORDS.format(ratio=0.86), "Fuel ratio measured: 0.86.")
        self.assertEqual(datarun.GARAGE_WORDS, "That was the garage, not a pit stop.")
        self.assertEqual(datarun.DONE_WORDS, "Data run complete.")


# -- the run -----------------------------------------------------------------------------------------

class ScriptCar:
    """A made-up car in a made-up practice session, fed to a DataRun the way the engineer feeds it:
    update() at every step, lap() at every line. The lap time is base + fade x tyre age + per litre
    x fuel on board, so what the run should find is known. No simulator, no clock."""

    def __init__(self, run, *, session_s=3600.0, base=118.0, burn=2.6, eburn=3.0, tank=100.0, menu_ratio=0.99,
                 fade=0.03, per_l=0.03, noise=0.0, seed=1, plan_lap_s=124.0, est_s=None, pit_times=None,
                 garage_flag=True, extra=None):
        self.run, self.session_s, self.base, self.burn, self.eburn, self.tank = run, session_s, base, burn, eburn, tank
        self.menu_ratio, self.fade, self.per_l, self.noise = menu_ratio, fade, per_l, noise
        self.plan_lap_s, self.est_s, self.pit_times, self.garage_flag = plan_lap_s, est_s, pit_times, garage_flag
        self.extra = dict(extra or {})           # more to feed at every update
        self.rnd = random.Random(seed)
        self.t, self.laps, self.age, self.set_n = 0.0, 0, 0, 0
        self.fuel, self.energy = 0.0, (None if eburn is None else 0.0)
        self.in_pit = self.garage = True         # it starts in the garage
        self.out_lap = True
        self.words, self.plans, self.phases, self.box_lap = [], [], [], None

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
                  est_stop_s=self.est_s, pit_times=self.pit_times)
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
                     fuel_used_l=self.burn, energy_used=self.eburn, tyre_age=self.age, wear=1.9)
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
                ratio = stop.get("fuel_ratio") or self.menu_ratio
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


class DataRunTests(unittest.TestCase):
    def test_a_whole_run_goes_through_its_phases_in_order_and_says_each_line_once(self):
        car = ScriptCar(new_run(), tank=96.0, burn=2.55).session()
        self.assertEqual(car.phases, ["garage", "run1", "box", "run2", "done"])
        self.assertEqual([k for k, _ in car.words], ["datarun_start", "datarun_ratio", "datarun_done"])
        self.assertEqual(car.words[0][1], START_RATIO_CAR)
        self.assertEqual(car.words[1][1], "Fuel ratio measured: 0.86.")
        self.assertEqual(car.words[2][1], "Data run complete. Measured fuel ratio 0.86, fuel use, tyre wear, tyre fade "
                                          "and lap time per litre.")
        self.assertTrue(car.run.complete)
        self.assertFalse(car.run.active)
        self.assertEqual(car.laps, 28)                          # it ended at the end of its plan ...
        self.assertLess(car.t, car.session_s - 60.0)            # ... not because the clock ran out
        # Nothing more is said, however long it is fed afterwards.
        for _ in range(5):
            car.tick(1.0)
            car.run.end()
        self.assertEqual(len(car.words), 3)
        self.assertEqual(car.phases[-1], "done")

    def test_a_first_run_planned_before_the_burn_is_known_still_stops_on_a_lighter_load(self):
        # A GT3 at 6.1 % of energy a lap (5.2 L) in a 90 minute session, nothing in the car book and no
        # burn figure in the garage: the plan made there is 21 laps and 21. Once the burn is known the
        # stop comes forward to lap 16 (all the load reaches), and the second stint is cut to 11
        # laps so its load is clearly lighter. It used to stay 21 laps: the stop filled to 100 %,
        # the same 88 L as the start, and the lap time per litre could not be measured.
        run = new_run()
        car = ScriptCar(run, session_s=5400.0, burn=5.2, eburn=6.1, menu_ratio=0.88,
                        extra={"fuel_per_lap": None, "energy_per_lap": None})
        car.tick(1.0)
        self.assertEqual(run.state()["laps"]["plan"], [21, 21])
        car.session(until=1)
        car.extra = {}                                          # the burn of the first lap is known
        car.session(until=3)
        s = run.state()
        self.assertEqual(s["laps"]["plan"], [16, 11])
        self.assertEqual(datarun.lighter_laps(88.0, 5.2), 11)
        load = s["stop"]["energy_to_pct"] * s["stop"]["fuel_ratio"]
        self.assertGreaterEqual(s["start"]["fuel_l"] - load, 1.5 * datarun.LOAD_GAP_L)
        car.session()
        self.assertTrue(car.words[-1][1].endswith("tyre fade and lap time per litre."), car.words[-1])
        self.assertIn("fuel_s_per_l", {k for k, f in run.result()["fig"].items() if f["from"] == "measured"})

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
                                      "start": {"energy_pct": 100, "energy_laps": 33.3, "fuel_ratio": 0.99, "fuel_l": 99.0,
                                                "fuel_laps": 38.1}}])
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
        self.assertEqual(set(s), {"on", "phase", "start", "stop", "laps", "checks", "note", "car", "car_known"})
        self.assertEqual((s["on"], s["phase"], s["car"], s["car_known"]), (True, "garage", "Model GT3 Evo", True))
        self.assertEqual(s["start"], {"energy_pct": 100, "energy_laps": 33.3, "fuel_ratio": 0.99, "fuel_l": 99.0,
                                      "fuel_laps": 38.1, "ratio_from": "menu", "seen": None})
        self.assertEqual((s["stop"]["lap"], s["stop"]["energy_to_pct"], s["stop"]["new_tyres"], s["stop"]["made"]),
                         (14, 47, True, False))
        self.assertLess(s["stop"]["energy_to_pct"], s["start"]["energy_pct"])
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
        self.assertEqual(s["start"]["seen"], {"energy_pct": 100.0, "fuel_l": 99.0})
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
        self.assertEqual(set(got), {"game", "track", "car", "cls", "kind", "fig", "temps"})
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
            figs = raceplan.figures(car_entry=entry)
            self.assertEqual((figs["fuel_s_per_l"]["from"], figs["capacity_l"]["from"]), ("measured", "game"))
            # The next run at this track starts on the ratio measured, with its margin, not the menu's.
            again = new_run(car_entry=entry)
            ScriptCar(again).tick(1.0)
            start = again.state()["start"]
            self.assertEqual((start["fuel_ratio"], start["ratio_from"], start["fuel_l"]), (0.88, "measured", 88.0))

    def test_a_litres_car_gets_litres_and_laps_and_no_ratio(self):
        run = new_run()
        car = ScriptCar(run, eburn=None, tank=60.0, burn=2.7, base=97.0, plan_lap_s=100.0).session()
        self.assertEqual(car.phases, ["garage", "run1", "box", "run2", "done"])
        self.assertEqual([k for k, _ in car.words], ["datarun_start", "datarun_done"])
        self.assertEqual(car.words[0][1], START_LITRES_CAR)
        self.assertEqual(car.words[1][1], "Data run complete. Measured fuel use, tyre wear, tyre fade and lap time per litre.")
        keys = [c["key"] for c in run.state()["checks"]]
        for gone in ("fuel_ratio_lap", "energy_per_lap", "fuel_ratio_max"):
            self.assertNotIn(gone, keys)
            self.assertNotIn(gone, run.result()["fig"])
        self.assertEqual(car.plans[0]["stop_laps"], [17])       # 34 laps allowed: half
        self.assertEqual(car.plans[0]["start"], {"fuel_l": 60.0, "fuel_laps": 22.2})
        stop = run.state()["stop"]
        self.assertEqual((stop["made"], stop["energy_to_pct"], stop["fuel_l"]), (True, None, 44.6))
        self.assertGreater(stop["fuel_added_l"], 20.0)
        self.assertAlmostEqual(run.result()["fig"]["fuel_s_per_l"]["v"], 0.03, places=4)

    def test_an_energy_reading_that_drops_out_for_a_moment_does_not_turn_the_car_into_a_litres_car(self):
        run = new_run()
        car = ScriptCar(run)
        car.tick(1.0)
        car.tick(1.0, energy_pct=None)                          # one reading missing
        self.assertEqual(run.state()["start"]["energy_pct"], 100)
        self.assertIn("fuel_ratio_lap", [c["key"] for c in run.state()["checks"]])
        self.assertEqual(len(car.words), 1)

    def test_going_back_to_the_garage_is_not_the_stop_and_the_stop_is_planned_again(self):
        run = new_run()
        car = ScriptCar(run).session(until=6)
        self.assertEqual((run.phase, car.plans[-1]["stop_laps"]), ("run1", [14]))
        car.lap()
        car.tick(60.0)
        car.to_garage()                                         # by the menu, part way round lap 8
        # The load to set is worked again (the ratio is measured now: 0.88, not the menu's 0.99) and
        # said with the line, so the driver does not set the old one.
        self.assertEqual(car.words[-1], ("datarun_garage", "That was the garage, not a pit stop. Set virtual energy "
                                                           "100 percent. Fuel ratio 0.88. You should see 88 litres."))
        self.assertEqual(run.phase, "garage")
        s = run.state()
        self.assertTrue(s["note"].startswith("That was the garage, not a pit stop."))
        self.assertEqual((s["stop"]["made"], s["stop"]["lap"]), (False, car.plans[-1]["stop_laps"][0]))
        self.assertEqual(len(car.plans), 2)                     # a new plan was handed out ...
        self.assertGreater(car.plans[-1]["stop_laps"][0], 14)   # ... with the stop later, from where the session is
        self.assertEqual(car.plans[-1]["stop_laps"], [17])
        car.session()
        self.assertEqual(car.phases, ["garage", "run1", "garage", "run1", "box", "run2", "done"])
        self.assertEqual([k for k, _ in car.words], ["datarun_start", "datarun_ratio", "datarun_garage", "datarun_done"])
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
        self.assertEqual([k for k, _ in car.words], ["datarun_start", "datarun_ratio", "datarun_garage", "datarun_done"])
        # (No tyre fade from one stint: within it the fuel falls as the tyres age, and with no lap time
        # per litre measured for this car the two cannot be told apart.)
        self.assertEqual(car.words[-1][1], "Data run ended. Measured fuel ratio 0.88, fuel use and tyre wear.")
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
        self.assertEqual(car.words[-1], ("datarun_done", "Data run ended. Measured fuel ratio 0.88, fuel use and tyre wear."))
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
        self.assertEqual(car.words[-1], ("datarun_done", "Data run ended. Measured tyre wear."))
        self.assertEqual([k for k, f in run.result()["fig"].items() if f["from"] == "measured"], ["wear_per_lap"])

    def test_a_stop_that_is_missed_is_planned_again_for_a_later_lap(self):
        run = new_run()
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

    def test_driving_through_the_pit_lane_with_nothing_done_is_not_the_stop(self):
        run = new_run()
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
        car.box(stand_s=20)                                     # nothing went in: four tyres, 20 s by the game's figures
        self.assertEqual((run.state()["stop"]["still_s"], run.state()["stop"]["game_s"]), (20.0, 20.0))

    def test_the_pit_lane_and_the_cold_lap_are_kept_once_the_stop_is_made(self):
        run = new_run()
        car = ScriptCar(run, extra={"lane_loss_s": 31.5, "cold_tyre_s": 1.2}).session(until=10)
        self.assertNotIn("pit_lane_loss_s", [c["key"] for c in run.state()["checks"] if c["state"] == "measured"])
        car.session()
        got = run.result()["fig"]
        self.assertEqual(got["pit_lane_loss_s"], {"v": 31.5, "n": 1, "from": "measured"})
        self.assertEqual(got["cold_tyre_s"], {"v": 1.2, "n": 1, "from": "measured"})
        self.assertEqual(car.words[-1][1], "Data run complete. Measured fuel ratio 0.88, fuel use, tyre wear, tyre fade, "
                                           "lap time per litre and the pit lane.")

    def test_the_start_line_waits_a_moment_for_the_pit_menu_and_is_then_said_with_what_there_is(self):
        run = new_run()
        car = ScriptCar(run)
        car.tick(1.0, ratio_set=None)                           # the menu not read yet
        self.assertEqual(car.words, [])
        car.tick(1.0, ratio_set=0.99)
        self.assertEqual([k for k, _ in car.words], ["datarun_start"])
        self.assertIn("Fuel ratio 0.99.", car.words[0][1])
        # A menu that is never read: said without the ratio after the wait, never held for ever.
        run = new_run()
        car = ScriptCar(run)
        for _ in range(4):
            car.tick(1.0, ratio_set=None)
        self.assertEqual(car.words, [])
        car.tick(2.0, ratio_set=None)
        self.assertEqual(car.words, [("datarun_start", "Practice data run. Virtual energy 100 percent, 33 laps. "
                                                       "One stop, I will call it.")])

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
        self.assertEqual(car.words[0][1], "Practice data run. Virtual energy 100 percent, 33 laps. Fuel ratio 0.99. "
                                          "You should see 99 litres. Not enough time for a stop.")
        self.assertEqual(car.plans, [None])                     # no stop was ever planned; the end takes nothing away twice
        self.assertEqual(car.phases, ["garage", "run1", "done"])
        self.assertIn("fuel_ratio_lap", run.result()["fig"])
        self.assertTrue(car.words[-1][1].startswith("Data run ended."))

    def test_with_no_lap_time_known_the_stop_is_planned_once_laps_are_driven(self):
        run = new_run()
        car = ScriptCar(run, plan_lap_s=None)
        car.tick(1.0)
        self.assertTrue(car.words[0][1].endswith("One stop, I will call it."))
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
                                   reach_laps=33.3, load_l=99.0, fuel_per_lap=2.6)
            got = self.garage_plan(None, clock_s=clock)
            self.assertEqual(got, (run["laps"], run["stop_lap"]) if run else ([], None), clock)

    def test_only_60_or_90_are_taken(self):
        for minutes in (None, 45, 120, 0, "60", 60.0, True, [60]):
            self.assertIsNone(new_run(minutes=minutes).run_s, minutes)
        self.assertEqual(new_run(minutes=60).run_s, 3600.0)
        self.assertEqual(new_run(minutes=90).run_s, 5400.0)

    def test_the_chosen_length_counts_down_from_when_the_run_began(self):
        run = new_run(minutes=90)
        run.update(laps=0, in_pit=True, elapsed_s=600.0)
        self.assertEqual(run._time_left(), 5400.0)
        run.update(laps=0, in_pit=True, elapsed_s=2400.0)                     # half an hour later
        self.assertEqual(run._time_left(), 3600.0)
        run.update(laps=0, in_pit=True, elapsed_s=2400.0, time_left_s=1200.0)  # a clock showing less wins
        self.assertEqual(run._time_left(), 1200.0)
        run.update(laps=0, in_pit=True, elapsed_s=9000.0)                     # all gone: no laps, never "no clock"
        self.assertEqual(run._time_left(), 1.0)
        self.assertEqual(datarun.session_laps(run._time_left(), 124.0), 0)
        # None chosen: the clock, or None with no clock (session_laps then takes DEFAULT_RUN_S).
        run = new_run()
        run.update(laps=0, in_pit=True, elapsed_s=600.0)
        self.assertIsNone(run._time_left())
        run.update(laps=0, in_pit=True, elapsed_s=600.0, time_left_s=2000.0)
        self.assertEqual(run._time_left(), 2000.0)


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


def drive(sim, run, *, lap_s, fpl, epl, max_steps=9000, dt=0.5):
    """Feed a DataRun from the simulator the way the engineer does, and drive the car as the run
    says: out of the garage on the load shown, the one stop on the lap of the plan it hands out."""
    said, phases, plans_out = [], [], []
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
        run.update(laps=me.laps, in_pit=me.in_pit, in_garage=me.pit_detail["garage"], entry_seen=True,
                   standing=me.in_pit and me.speed_kph < 3.0, elapsed_s=snap.elapsed_s, time_left_s=snap.time_left_s,
                   over=snap.finished, fuel_l=snap.fuel_l, energy_pct=snap.energy_pct, capacity_l=ex.get("capacity_l"),
                   tyre_age=set_laps, tyre_set=set_n, lap_s=lap_s, fuel_per_lap=fpl, energy_per_lap=epl,
                   ratio_set=ex.get("fuel_ratio_set"), ratio_max=ex.get("fuel_ratio_max"),
                   fuel_item=ex.get("pit_menu_fuel_item"), est_stop_s=(ex.get("pit_menu_estimate") or {}).get("total"),
                   pit_times=ex.get("pit_times"))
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
                                 "new_tyres": True, "add_l": 0.0}} if got[0] else None)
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
        said, phases, plans_out = drive(sim, run, lap_s=CLASSES["LMGT3"][0] + 4.0, fpl=2.6, epl=3.0)
        self.assertEqual(phases, ["garage", "run1", "box", "run2", "done"])
        self.assertEqual([k for k, _ in said], ["datarun_start", "datarun_ratio", "datarun_done"])
        self.assertEqual(said[0][1], "Practice data run. Virtual energy 100 percent, 33 laps. Fuel ratio 0.99. "
                                     "You should see 99 litres. One stop, I will call it.")
        self.assertEqual(said[1][1], "Fuel ratio measured: 0.88.")
        self.assertTrue(run.complete)
        self.assertEqual([p and p["stop_laps"] for p in plans_out], [[14], None, None])
        state = run.state()
        self.assertEqual((state["stop"]["made"], state["stop"]["lap"], state["stop"]["new_tyres"]), (True, 14, True))
        self.assertAlmostEqual(state["stop"]["still_s"], state["stop"]["game_s"], delta=1.0)     # the stand the game said
        self.assertEqual(sim.player.pit_stops, 1)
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


# -- the run inside the engineer ---------------------------------------------------------------------

REPO = Path(__file__).resolve().parent.parent
ON = ("garage", "run1", "box", "run2")
RUN_LINES = ("Practice data run.", "Fuel ratio measured", "That was the garage", "Data run ")
GARAGE_LINE = "That was the garage, not a pit stop."
# ... with the load to set when it is not the one said at the start (the ratio measured since).
GARAGE_AGAIN = GARAGE_LINE + " Set virtual energy 100 percent. Fuel ratio 0.88. You should see 88 litres."
NEVER_SAID = ("Plan changed", "Race plan", "Data run plan off", "Missed", "missed")
SIM_PER_L, SIM_RATIO = 0.03, 2.6 / 3.0        # what practice() gives the simulator's GT3


class CountingBook(datarun.CarBook):
    """A car book that counts its writes: True for one that was made, False for one that failed."""

    def __init__(self, folder):
        super().__init__(folder)
        self.puts = []

    def put(self, *a, **kw):
        ok = super().put(*a, **kw)
        self.puts.append(ok)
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
    """The box countdown among everything said (not "Box, box.", said at the pit entry)."""
    return [w for _, _, w in said if w.startswith("Box ")]


def box_call(take):
    return (f"Box this lap. Energy to {take['energy_to_pct']} percent. Fuel ratio {take['fuel_ratio']:.2f}. "
            "New tyres.")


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
        seen = run["start"]["seen"]              # what the car left the pits with: what was shown
        self.assertAlmostEqual(seen["energy_pct"], 100.0, delta=0.2)
        self.assertAlmostEqual(seen["fuel_l"], 99.0, delta=0.2)

    def test_bernie_says_each_of_the_run_s_lines_once_and_in_order(self):
        words = run_words(self.said)
        self.assertEqual(len(words), 3, words)
        self.assertEqual(words[0], "Practice data run. Virtual energy 100 percent. Fuel ratio 0.99. "
                                   "You should see 99 litres. One stop, I will call it.")
        self.assertEqual(words[1], "Fuel ratio measured: 0.88.")
        self.assertEqual(words[2], "Data run complete. Measured fuel ratio 0.88, fuel use, tyre wear, tyre fade, "
                                   "lap time per litre and the pit lane.")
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
        self.assertEqual(box_words(self.said), ["Box in 3 laps.", "Box next lap.", box_call(take)])
        self.assertEqual(box_call(take), box_call(stop))     # what is called is the run's own stop
        said_on = [lap for lap, _, w in self.said if w.startswith("Box this lap.")]
        self.assertEqual(said_on, [stop["lap"]])
        self.assertEqual(self.got["sim"].player.pit_stops, 1)
        self.assertIs(stop["made"], True)

    def test_the_stop_takes_four_new_tyres_and_less_energy_than_the_car_started_on(self):
        take = next(r["take"] for r in self.rows if r["phase"] == "box" and not r["in_pit"])
        started = next(r["car"] for r in self.rows if r["phase"] == "run1")
        self.assertIs(take["new_tyres"], True)
        self.assertLess(take["energy_to_pct"], started["energy"] - 10)
        self.assertEqual(take["fuel_ratio"], 0.88)       # the measured one, not the garage's 0.99
        before = [r["car"] for r in self.rows if r["phase"] == "box" and not r["in_pit"]][-1]
        after = next(r["car"] for r in self.rows if r["phase"] == "run2")
        self.assertLess(before["tread"], 85.0)           # worn by the first stint ...
        self.assertGreater(after["tread"], 99.0)         # ... and all four new out of the pits
        # Only what the second stint needs, and half a session's laps left more than that in the car:
        # nothing goes in, where a race plan's stop would have filled it.
        self.assertLess(take["energy_to_pct"], before["energy"])
        self.assertEqual(take["add_l"], 0.0)
        self.assertLessEqual(after["energy"], before["energy"])
        self.assertLessEqual(after["fuel"], before["fuel"])
        self.assertLess(after["energy"], started["energy"] - 10)
        stop = self.final["stop"]
        self.assertEqual((stop["energy_to_pct"], stop["fuel_ratio"], stop["new_tyres"]),
                         (take["energy_to_pct"], take["fuel_ratio"], True))
        self.assertEqual((stop["fuel_added_l"], stop["energy_added_pct"]), (0.0, 0.0))
        self.assertAlmostEqual(stop["still_s"], stop["game_s"], delta=1.0)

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

    def test_the_car_book_is_written_once_and_only_when_the_run_is_done(self):
        self.assertEqual(self.book.puts, [True])
        self.assertEqual({r["puts"] for r in self.rows if r["phase"] != "done"}, {0})
        self.assertEqual({r["puts"] for r in self.rows if r["phase"] == "done"}, {1})
        self.assertEqual(os.listdir(self.tmp.name), [datarun.BOOK_NAME])
        entry = self.entry
        self.assertEqual((entry["car"], entry["cls"], entry["runs"], entry["kind"]), ("Sim GT3", "LMGT3", 1, "dry"))
        self.assertLessEqual(set(entry["fig"]), set(raceplan.FIGURES))
        self.assertEqual(sorted(entry["fig"]), ["capacity_l", "cold_tyre_s", "energy_per_lap", "fade_s_per_lap",
                                                "fuel_per_lap", "fuel_ratio_lap", "fuel_ratio_max", "fuel_s_per_l",
                                                "lap_s", "pit_lane_loss_s", "wear_per_lap"])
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
        self.assertIn("Fuel ratio 0.88. You should see 88 litres.", words[0])
        self.assertAlmostEqual(got["rows"][-1]["run"]["start"]["seen"]["fuel_l"], 88.0, delta=0.2)
        self.assertEqual(self.book.puts, [True])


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
        self.assertEqual(book.puts, [True])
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
        self.assertEqual(run_words(got["said"])[1:], ["Fuel ratio measured: 0.88.", GARAGE_AGAIN,
                                                      "Data run complete. Measured fuel ratio 0.88, fuel use, tyre wear, "
                                                      "tyre fade, lap time per litre and the pit lane."])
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
        self.assertEqual(box_words(got["said"]), ["Box in 3 laps.", "Box next lap.", box_call(take)])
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
        self.assertLess(take["energy_to_pct"], 90)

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
        self.assertEqual(book.puts, [True])


class EngineerDataRunLitresCarTests(unittest.TestCase):
    def test_a_car_filled_in_litres_is_given_litres_and_no_ratio(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = CountingBook(tmp)
            got = practice("LMP2", ratio=None, book=book)
            entry = book.entry("sim", got["track"], CAR_MODELS["LMP2"])
        rows, said = got["rows"], got["said"]
        self.assertEqual(got["errors"], "")
        self.assertEqual(phases(rows), [None, "garage", "run1", "box", "run2", "done"])
        self.assertEqual(run_words(said), ["Practice data run. Fuel 75 litres. One stop, I will call it.",
                                           "Data run complete. Measured fuel use, tyre wear, tyre fade, "
                                           "lap time per litre and the pit lane."])
        on = [(lap, w) for lap, phase, w in said if phase in ON]
        self.assertFalse([w for _, w in on if "ratio" in w.lower() or "nergy" in w])
        stop = rows[-1]["run"]["stop"]
        called = [(lap, w) for lap, w in on if w.startswith("Box this lap.")]
        self.assertEqual(len(called), 1, called)
        found = re.fullmatch(r"Box this lap\. Fuel, (\d+) litres\. New tyres\.", called[0][1])
        self.assertTrue(found, called)
        self.assertEqual(called[0][0], stop["lap"])
        self.assertAlmostEqual(int(found.group(1)), stop["fuel_added_l"], delta=1.0)
        started = next(r["car"] for r in rows if r["phase"] == "run1")
        after = next(r["car"] for r in rows if r["phase"] == "run2")
        self.assertLess(after["fuel"], started["fuel"] - 10)     # less than the car started on
        self.assertGreater(after["tread"], 99.0)
        self.assertEqual(book.puts, [True])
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
        self.assertEqual(run_words(got["said"])[1:], ["Fuel ratio measured: 0.88.",
                                                      "Data run ended. Measured fuel ratio 0.88, fuel use and tyre wear."])
        self.assertFalse([w for _, _, w in got["said"] if any(x in w for x in NEVER_SAID)])
        self.assertFalse(box_words(got["said"]))         # the stop was three laps off or more: never called
        after = rows[next(i for i, r in enumerate(rows) if r["lap"] == 10 and r["phase"] is None):]
        self.assertEqual({(r["run"], r["base"], r["guide"]) for r in after}, {(None, None, None)})
        self.assertTrue(all(r["asked"] for r in after))  # the plan picker is asked again
        # Written once, on the update the run went off.
        self.assertEqual(book.puts, [True])
        self.assertEqual({r["puts"] for r in rows if r["phase"] in ON}, {0})
        self.assertEqual({r["puts"] for r in after}, {1})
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
            self.assertEqual(book.puts, [])
            got["eng"].close()
            got["eng"].close()                   # again: nothing more
            entry = book.entry("sim", got["track"], CAR_MODELS["LMGT3"])
        self.assertEqual(book.puts, [True])
        self.assertEqual(entry["runs"], 1)
        self.assertLess(abs(entry["fig"]["fuel_ratio_lap"]["v"] - SIM_RATIO), 0.03 * SIM_RATIO)

    def test_a_session_that_ends_before_the_stop_ends_the_run_and_saves_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = CountingBook(tmp)
            # (An hour is planned for; the flag comes after 19 minutes: lap 10.)
            got = practice(book=book, steer=lambda sim, eng, state: setattr(sim, "finished", sim.t >= 19 * 60))
            entry = book.entry("sim", got["track"], CAR_MODELS["LMGT3"])
        self.assertEqual(got["errors"], "")
        self.assertEqual(phases(got["rows"]), [None, "garage", "run1", "done"])
        self.assertEqual(book.puts, [True])
        self.assertEqual({r["puts"] for r in got["rows"] if r["phase"] != "done"}, {0})
        self.assertTrue(run_words(got["said"])[-1].startswith("Data run ended. Measured fuel ratio 0.88"))
        self.assertIn("fuel_ratio_lap", entry["fig"])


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
        self.assertRegex(called[0], r"^Box this lap\. Energy to \d+ percent\. Fuel, \d+ litres\. New tyres\.$")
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
        self.assertLessEqual(len(book.puts), engmod.DATARUN_WRITE_TRIES)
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
        self.assertEqual(book.puts, [False])
        self.assertEqual(got["rows"][-1]["calls"]["note"], engmod.DATARUN_NOT_SAVED)
        self.assertEqual(run_words(got["said"])[-1], "Data run ended. Measured fuel ratio 0.88, fuel use and tyre wear.")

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

RATIO_LINE, DONE_LINE = "Fuel ratio measured: 0.86.", "Data run complete. Measured fuel ratio 0.86 and fuel use."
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
