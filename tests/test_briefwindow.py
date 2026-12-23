"""The Race Day Brief dialog (briefwindow.py): the practice data list read from the car book (read
only), the race list and the race rules boxes read back with where each rule came from, the plan
being changed and checked (a change that does not work says why, and cannot be saved), saving and
opening a plan again, the strategy lines' layout, and the window itself, opened without being shown.

Every file is in a temporary folder. No game, no server, no sound, no network.
"""
import json
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import briefwindow as bw  # noqa: E402
from race_engineer import datarun, pitbook, raceday, raceplan, savedplans, schedule  # noqa: E402

DAY = "2026-12-21"
SPA = "Circuit de Spa-Francorchamps"
FIXTURE = ROOT / "tests" / "fixtures" / "lmuportal-schedule.json"
NOW = datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc)
WORDING = {"All New Mediums", "Keep These Tyres", "Front Mediums. Keep Rears.", "Rear Mediums. Keep Fronts.",
           "Left Mediums. Keep Rights.", "Right Mediums. Keep Lefts.", "Just Front Left.", "Just Front Right.",
           "Just Rear Left.", "Just Rear Right."}


def f(v, src="measured"):
    return {"v": v, "n": 9, "from": src, "at": DAY}


def car(track=SPA, name="McLaren 720S GT3", cls="LMGT3", kind="dry", sessions=(DAY, DAY), corners=(2.6, 3.0, 1.4, 1.6),
        tyres=("Medium", "Wet"), litres=False, game="lmu", worst=None) -> dict:
    """A car book entry as the file keeps it: a GT3 on 138 s laps, 2.87 L and 3.24% a lap, a 110 L
    tank, ratio 0.89, each corner's wear (None: worst tyre only, `worst` a lap)."""
    fig = {"lap_s": f(138.0), "fuel_per_lap": f(2.87), "capacity_l": f(110.0, "game")}
    if not litres:
        fig.update(energy_per_lap=f(3.24), fuel_ratio_lap=f(0.89))
    if corners:
        fig["wear_per_lap"] = f(max(corners))
        fig.update({n: f(v) for n, v in zip(raceplan.CORNER_FIGURES, corners)})
    elif worst:
        fig["wear_per_lap"] = f(worst)
    e = {"game": game, "track": track, "car": name, "cls": cls, "kind": kind, "at": DAY, "runs": 2,
         "track_temp_c": 24.0, "fig": fig, "sessions": {"60": sessions[0], "90": sessions[1]}}
    if tyres:
        e["tyres"], e["tyre_name"] = list(tyres), tyres[0]
    return e


def write_book(folder, cars) -> None:
    (Path(folder) / datarun.BOOK_NAME).write_text(json.dumps({"v": datarun.BOOK_VERSION, "cars": cars}),
                                                  encoding="utf-8")


class Folder(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.folder = Path(d.name)


def rows_of(folder) -> list:
    return bw.practice(folder)["rows"]


def mclaren(rows) -> dict:
    return next(r for r in rows if r["car"] == "McLaren 720S GT3" and r["kind"] == "dry")


RULES = {"minutes": 60, "tyre_sets": 3, "dry_tyre": "Medium", "wets": True, "wear_x": 1, "fuel_x": 1,
         "formation_laps": 1}
SOURCES = {k: "typed" for k in schedule.RULES}


# -- step 1 ------------------------------------------------------------------------------------------

class PracticeTests(Folder):
    def test_the_rows_come_from_the_car_book_read_only(self):
        write_book(self.folder, [car(), car(name="Ferrari 296 LMGT3", sessions=(DAY, None), corners=None, worst=2.9,
                                            tyres=None),
                                 car(track="Paul Ricard", sessions=(None, None))])
        before = sorted(p.name for p in self.folder.iterdir())
        raw = (self.folder / datarun.BOOK_NAME).read_bytes()
        got = bw.practice(self.folder)
        self.assertEqual(got["words"], "")
        self.assertEqual(len(got["rows"]), 3)
        for r in got["rows"]:
            self.assertEqual(r["entry"]["car"], r["car"])             # each row with its own entry
        # Nothing written, renamed or put aside.
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), before)
        self.assertEqual((self.folder / datarun.BOOK_NAME).read_bytes(), raw)
        lines = {r["car"] + r["track"]: bw.practice_lines(r) for r in got["rows"]}
        done = lines["McLaren 720S GT3" + SPA]
        self.assertEqual((done["s60"], done["s90"], done["temp"], done["level"]), ("DONE 21 Dec", "DONE 21 Dec",
                                                                                 "track 24 C", ""))
        self.assertEqual(done["wear"], "Tyre wear: each corner.")
        self.assertEqual(done["tyres"], "Tyres: Medium, Wet")
        self.assertEqual(done["title"], f"{SPA} · McLaren 720S GT3 · Dry")
        part = lines["Ferrari 296 LMGT3" + SPA]
        # The 60 shown done the way Main shows it (big and green), the amber words only what is still to do.
        self.assertEqual((part["s90"], part["level"], part["status"]), ("not done", "part", "90 minute session still to do"))
        self.assertEqual((part["done"], part["todo"]), ("60 minute session done", "90 minute session still to do"))
        self.assertEqual((done["done"], done["todo"], done["status"]), ("60 and 90 minute sessions done", "", ""))
        self.assertEqual(part["wear"], raceday.WORST_ONLY_WORDS)
        need = lines["McLaren 720S GT3Paul Ricard"]
        self.assertEqual(need["level"], "need")
        self.assertTrue(need["status"].startswith("PRACTICE TRACK DATA REQUIRED"))
        # Step 1 shows the selected row's sessions done in its own big green label, as Main does.
        src = Path(bw.__file__).read_text(encoding="utf-8")
        self.assertIn('st.configure("BriefDone.TLabel", font=("Segoe UI", 16, "bold"), foreground="#1a7f37")', src)
        self.assertIn('self.p_done = ttk.Label(page, text="", style="BriefDone.TLabel"', src)
        self.assertIn('self.p_done.config(text=v["done"])', src)

    def test_no_book_or_a_damaged_one_says_so(self):
        self.assertEqual(bw.practice(self.folder), {"rows": [], "words": bw.BOOK_WORDS["none"]})
        (self.folder / datarun.BOOK_NAME).write_text("{not json", encoding="utf-8")
        got = bw.practice(self.folder)
        self.assertEqual((got["rows"], got["words"]), ([], bw.BOOK_WORDS["damaged"]))
        self.assertTrue((self.folder / datarun.BOOK_NAME).is_file())     # never put aside from here

    def test_the_wet_entry_goes_with_its_dry_row(self):
        write_book(self.folder, [car(), car(kind="wet", tyres=("Wet",)), car(name="Other GT3")])
        rows = rows_of(self.folder)
        dry = mclaren(rows)
        self.assertEqual(bw.wet_entry(rows, dry)["kind"], "wet")
        self.assertIsNone(bw.wet_entry(rows, next(r for r in rows if r["kind"] == "wet")))
        self.assertIsNone(bw.wet_entry(rows, next(r for r in rows if r["car"] == "Other GT3")))


# -- step 2 ------------------------------------------------------------------------------------------

class RaceTests(Folder):
    def setUp(self):
        super().setUp()
        write_book(self.folder, [car(), car(name="Hyper", cls="Hypercar", tyres=("Soft", "Medium", "Hard", "Wet")),
                                 car(game="iracing", track="Sebring", name="Porsche 963", cls="GTP")])
        self.rows = rows_of(self.folder)
        self.row = mclaren(self.rows)

    def test_the_calendar_list_is_for_the_track_and_class_with_its_age(self):
        feed = json.loads(FIXTURE.read_text(encoding="utf-8"))
        cache = {"fetched": "2026-12-22T09:11:00Z", "checked": "2026-12-22T09:11:00Z", "etag": None,
                 "schedule": schedule.parse(feed), "feed": feed}
        got = bw.calendar(cache, self.row, now=NOW, tz=timezone.utc)
        self.assertTrue(got["races"])
        for r in got["races"]:
            self.assertTrue(schedule.same_track(r["race"], SPA))
            self.assertNotEqual(r["race"].get("class_ok"), False)
            self.assertEqual(set(r["text"]), {"when", "name", "type", "detail", "notes", "info"})
        self.assertEqual(got["age"], "Schedule: lmuportal.com - fetched Tue 22 Dec 09:11 (your time)")
        self.assertEqual(got["words"], "")

    def test_no_copy_and_another_game(self):
        self.assertEqual(bw.calendar(None, self.row)["words"], schedule.NO_COPY_WORDS)
        ir = next(r for r in self.rows if r["game"] == "iracing")
        self.assertEqual(bw.calendar(None, ir)["words"], bw.NOT_LMU_WORDS)
        self.assertIn("iRacing", bw.row_title(ir))

    def test_a_gt3_is_only_offered_medium(self):
        self.assertEqual(bw.dry_choices(self.row["entry"]), ["Medium"])
        hyper = next(r for r in self.rows if r["car"] == "Hyper")
        self.assertEqual(bw.dry_choices(hyper["entry"]), ["Soft", "Medium", "Hard"])
        self.assertEqual(bw.dry_choices({"cls": "Hypercar"}), list(bw.OTHER_DRY))     # no list kept: pick one
        self.assertEqual(bw.dry_choices({"cls": "LMGT3"}), ["Medium"])

    def test_the_rules_boxes_keep_their_sources_until_changed(self):
        pre = schedule.race_rules({"minutes": 60}, self.row["entry"], 3)
        boxes = bw.rule_boxes(pre["rules"])
        self.assertEqual(boxes, {"minutes": "60", "laps": "", "tyre_sets": "3", "dry_tyre": "Medium", "wets": True,
                                 "wear_x": "1", "fuel_x": "1", "formation_laps": "1"})
        rules, sources, errors = bw.read_rules(boxes, self.row, self.rows, pre)
        self.assertEqual(errors, [])
        self.assertEqual(rules, pre["rules"])
        self.assertEqual(sources, pre["sources"])
        boxes.update(wear_x="1,5", tyre_sets="", formation_laps="2")         # a decimal comma too
        rules, sources, _ = bw.read_rules(boxes, self.row, self.rows, pre)
        self.assertEqual((rules["wear_x"], rules["tyre_sets"], rules["formation_laps"]), (1.5, None, 2))
        self.assertEqual((sources["wear_x"], sources["tyre_sets"], sources["formation_laps"]), ("typed",) * 3)
        self.assertEqual((sources["length"], sources["fuel_x"]), ("calendar", "default"))
        boxes.update(minutes="", laps="25")
        rules, sources, _ = bw.read_rules(boxes, self.row, self.rows, pre)
        self.assertEqual((rules.get("laps"), "minutes" in rules, sources["length"]), (25, False, "typed"))
        # The same sums for an offline race's prefill, and nothing prefilled is all yours.
        self.assertEqual(bw.rule_sources(pre["rules"], pre), pre["sources"])
        self.assertEqual(bw.rule_sources(pre["rules"], None), {k: "typed" for k in schedule.RULES})
        self.assertEqual([bw.box_rule(b) for b in ("minutes", "laps", "len", "wear_x", "wets")],
                         ["length", "length", "length", "wear_x", "wets"])

    def test_wrong_boxes_say_why_and_a_gt3_is_never_given_another_tyre(self):
        boxes = bw.rule_boxes(raceday.rules(RULES))
        boxes.update(wear_x="lots", formation_laps="9", dry_tyre="Soft")
        rules, sources, errors = bw.read_rules(boxes, self.row, self.rows)
        self.assertIsNone(rules)
        self.assertIn("Wear x: a number from 0.1 to 10 (the race's own: 1 is normal).", errors)
        self.assertIn("Formation laps: a whole number from 0 to 5.", errors)
        self.assertIn("The McLaren 720S GT3 has no Soft tyre: pick Medium.", errors)
        boxes = bw.rule_boxes(raceday.rules(RULES))
        boxes.update(minutes="")
        self.assertIn("Give the race length in minutes or in laps (one of them).", bw.read_rules(boxes, self.row,
                                                                                                 self.rows)[2])

    def test_the_rules_in_words(self):
        r = raceday.rules(dict(RULES, wear_x=2))
        self.assertEqual([bw.rules_text(r, k) for k, _ in bw.RULE_ROWS],
                         ["60 min", "3", "Medium", "yes", "2x", "1x", "1 lap"])
        self.assertEqual(bw.rules_text(raceday.rules({"laps": 26, "tyre_sets": None}), "length"), "26 laps")
        self.assertEqual(bw.rules_text(raceday.rules({"laps": 26}), "tyre_sets"), "no limit")
        self.assertEqual(bw.source_words("calendar"), "calendar")
        self.assertEqual(bw.source_words("typed"), "you")

    def test_an_offline_race_is_planned_on_its_own_track_and_car(self):
        race, errors = schedule.offline_race({"name": "League round 3", "game": "lmu", "track": SPA,
                                              "car": "McLaren 720S GT3", "minutes": "45"}, self.rows)
        self.assertEqual(errors, [])
        self.assertIs(bw.offline_row(self.rows, race), self.row)
        self.assertIsNone(bw.offline_row(self.rows, dict(race, car="Nobody")))


# -- step 4 ------------------------------------------------------------------------------------------

class DraftTests(Folder):
    def setUp(self):
        super().setUp()
        write_book(self.folder, [car()])
        self.rows = rows_of(self.folder)
        self.row = mclaren(self.rows)
        self.result = raceday.plan_race(self.row["entry"], RULES)
        self.assertTrue(self.result["ok"])
        self.a = next(p for p in self.result["plans"] if p["letter"] == "A")

    def draft(self, card=None, **kw) -> bw.Draft:
        return bw.Draft(row=self.row, rules=raceday.rules(RULES), sources=SOURCES, race={"name": "ELMS Super 60"},
                        card=card or self.a, name="ELMS Super 60 Spa - Plan A", **kw)

    def test_a_plan_picked_works_and_can_be_saved(self):
        d = self.draft()
        self.assertTrue(d.ok)
        self.assertEqual(d.reason(), "")
        self.assertTrue(d.can_save("ELMS Super 60 Spa - Plan A"))
        self.assertFalse(d.can_save("   "))                  # a name is needed
        self.assertEqual(d.stop_laps, self.a["stop_laps"])
        self.assertEqual(d.start, self.a["start"]["energy_pct"])
        self.assertFalse(d.litres)

    def test_a_stop_moved_too_far_is_red_with_one_line_and_cannot_be_saved(self):
        d = self.draft()
        start = d.start
        d.move(0, 40)
        self.assertFalse(d.ok)
        self.assertFalse(d.can_save("x"))
        self.assertTrue(d.reason())
        self.assertNotIn("\n", d.reason())
        self.assertEqual(d.start, start)                     # the start load is held, never changed quietly
        d.move(0, -40)
        self.assertTrue(d.ok)

    def test_the_start_energy_typed_is_held_and_checked(self):
        d = self.draft()
        self.assertIsNone(d.set_start("30"))
        self.assertEqual(d.start, 30)
        self.assertFalse(d.ok)
        self.assertRegex(d.reason(), r"^Lap \d+ is too far on 30% energy: latest lap is \d+\.$")
        self.assertIn("number", d.set_start("lots"))
        self.assertEqual(d.start, 30)
        d.set_start(str(self.a["start"]["energy_pct"]))
        self.assertTrue(d.ok)
        d.nudge_start(1)
        self.assertEqual(d.start, self.a["start"]["energy_pct"] + 1)
        d.start = 100
        d.nudge_start(5)
        self.assertEqual(d.start, 100)                       # never past a full tank

    def test_the_tyres_picked_are_never_swapped(self):
        d = self.draft()
        for words, corners in bw.tyre_choices("Medium"):
            d.set_tyres(0, corners)
            self.assertEqual(d.tyres[0], [c for c in raceday.WHEELS if c in corners], words)
            if d.result.get("stops"):
                self.assertEqual(d.result["stops"][0]["tyres"], words)
            if not d.ok:
                self.assertTrue(d.reason())
        self.assertEqual({w for w, _ in bw.tyre_choices("Medium")}, WORDING)
        self.assertEqual(bw.tyre_choices("Medium")[0][0], "All New Mediums")

    def test_a_stop_added_and_taken_away(self):
        d = self.draft()
        n = len(d.stop_laps)
        self.assertIsNone(d.add_stop())
        self.assertEqual(len(d.stop_laps), n + 1)
        self.assertEqual(len(d.tyres), n + 1)
        self.assertTrue(d.ok, d.reason())
        self.assertIsNone(d.remove_stop())
        self.assertEqual(len(d.stop_laps), n)
        for _ in range(raceday.MORE_STOPS + 2):
            why = d.add_stop()
        self.assertEqual(why, f"No more stops: at most {raceday.MORE_STOPS} more than the race needs.")
        while d.remove_stop() is None:
            pass
        self.assertEqual(len(d.stop_laps), self.result["fewest_stops"])

    def test_a_car_on_litres_holds_its_litres(self):
        write_book(self.folder, [car(litres=True)])
        row = rows_of(self.folder)[0]
        res = raceday.plan_race(row["entry"], RULES)
        d = bw.Draft(row=row, rules=raceday.rules(RULES), sources=SOURCES, race=None, card=res["plans"][0])
        self.assertTrue(d.litres)
        self.assertEqual(d.start, res["plans"][0]["start"]["fuel_l"])
        self.assertTrue(d.ok)
        self.assertEqual(bw.fuel_lines(res["plans"][0]["start"]), [raceday.fuel_text(res["plans"][0]["start"])])
        for typed in ("lots", "nan", "inf"):                   # said in litres, the load as it was
            self.assertEqual(d.set_start(typed), "The start fuel is a number of litres.")
            self.assertEqual(d.start, res["plans"][0]["start"]["fuel_l"])

    def test_saved_then_opened_again_the_same(self):
        d = self.draft()
        d.set_tyres(0, ("FL", "FR"))
        plan = d.saved_plan("ELMS Super 60 Spa - Plan A")
        kept, words = savedplans.save(self.folder, plan)
        self.assertIsNotNone(kept, words)
        self.assertEqual(kept["plan"]["letter"], "A")
        self.assertEqual(kept["plan"]["stop_laps"], d.stop_laps)
        self.assertEqual(kept["plan"]["tyres"], [["FL", "FR"]])
        self.assertEqual(kept["plan"]["fig"]["corners"], [2.6, 3.0, 1.4, 1.6])
        self.assertEqual(kept["rules"]["tyre_sets"], 3)
        again, why = bw.draft_from_saved(kept, self.rows)
        self.assertEqual(why, "")
        self.assertEqual((again.stop_laps, again.tyres, again.start), (d.stop_laps, [["FL", "FR"]], d.start))
        self.assertEqual(again.plan_id, kept["id"])
        self.assertEqual(again.ok, d.ok)
        # Save keeps its id (the plan replaced); Save as new does not.
        self.assertEqual(again.saved_plan("Renamed")["id"], kept["id"])
        self.assertIsNone(again.saved_plan("Copy", as_new=True)["id"])
        self.assertEqual(bw.saved_line(kept)["where"], f"{SPA} · McLaren 720S GT3")
        self.assertEqual(bw.race_from_saved(kept)["name"], "ELMS Super 60")
        # No wet practice in the car book: no wet figures kept, and the brief's wet fills are estimates.
        self.assertIsNone(kept["plan"]["wet_fig"])
        self.assertTrue(all(s["wet"]["estimate"] for s in raceday.brief(kept)["stops"]))

    def test_the_wet_figures_go_with_the_saved_plan(self):
        wet = car(kind="wet")
        wet["fig"]["lap_s"] = f(152.0)
        wet["fig"]["fuel_per_lap"] = f(2.6)
        write_book(self.folder, [car(), wet])
        rows = rows_of(self.folder)
        row = mclaren(rows)
        res = raceday.plan_race(row["entry"], dict(RULES, fuel_x=1.5), bw.wet_entry(rows, row))
        d = bw.Draft(row=row, rules=raceday.rules(dict(RULES, fuel_x=1.5)), sources=SOURCES, race=None,
                     card=res["plans"][0], wet=bw.wet_entry(rows, row), name="Wet figures")
        self.assertFalse(d.result["stops"][0]["wet"]["estimate"])
        kept, words = savedplans.save(self.folder, d.saved_plan("Wet figures"))
        self.assertIsNotNone(kept, words)
        # Kept with the race's fuel multiplier in, as the plan's own figures are.
        self.assertEqual((kept["plan"]["wet_fig"]["lap_s"], kept["plan"]["wet_fig"]["fuel_per_lap"]), (152.0, 2.6 * 1.5))
        self.assertNotIn("corners", kept["plan"]["wet_fig"])
        # The brief says the same wet fills as the dialog, none of them an estimate.
        b = raceday.brief(kept)
        self.assertEqual([s["wet"] for s in b["stops"]], [s["wet"] for s in d.result["stops"]])
        self.assertFalse(any(s["wet"]["estimate"] for s in b["stops"]))

    def test_the_learnt_two_tyre_time_goes_from_the_stand_book_to_the_plans_and_the_saved_plan(self):
        # A stand book in the logs folder that has learnt GT3 stops: two tyres about 5 s, four about 12.
        sys.path.insert(0, str(ROOT / "tests"))
        import test_pitbook as tp
        book = pitbook.Book(self.folder / pitbook.BOOK_NAME, wall=lambda: tp.WALL)
        tp.learn(book, "2026_12_01_12_30_00-11R1.xml", 1000, tp.race("Spa", "LMGT3", tp.made_up(1, 60, tp.FIXED_A)))
        self.assertTrue(book.save())
        stand = (self.folder / pitbook.BOOK_NAME).read_bytes()
        row = mclaren(rows_of(self.folder))
        times = row["tyre_times"]
        self.assertEqual(times, pitbook.tyre_times(self.folder, "lmu", "LMGT3"))
        self.assertLess(times["tyres2_s"], times["tyres4_s"])
        self.assertEqual((self.folder / pitbook.BOOK_NAME).read_bytes(), stand)          # read only
        res = raceday.plan_race(row["entry"], RULES, None, times)
        two = raceday.two_tyre_s(times, 18.0)
        self.assertIn(f"one or two tyres {two:.0f} s, four 18 s.", " ".join(res["notes"]))
        a = next(p for p in res["plans"] if p["letter"] == "A")
        d = bw.Draft(row=row, rules=raceday.rules(RULES), sources=SOURCES, race=None, card=a, name="Learnt")
        self.assertEqual(d.recheck()["pit_time_s"], a["pit_time_s"])                    # step 4 the same
        self.assertEqual(d.fig["tyres2_s"], two)
        kept, words = savedplans.save(self.folder, d.saved_plan("Learnt"))
        self.assertIsNotNone(kept, words)
        self.assertEqual(kept["plan"]["fig"]["tyres2_s"], two)
        b = raceday.brief(kept)
        self.assertEqual([s["why"] for s in b["stops"]], [s["why"] for s in a["stops"]])
        # No stand book: no learnt time, the plans as ever.
        other = self.folder / "other"
        other.mkdir()
        write_book(other, [car()])
        self.assertIsNone(mclaren(rows_of(other))["tyre_times"])

    def test_a_no_stop_plan_rechecked_with_its_own_start_held_stays_green(self):
        # The bug from the plan engine stage: a 30 or 45 minute GT3 race at Spa has no stop, and the
        # plan re-checked with its own start load held (- then + on the start energy, or the plan saved
        # and opened again) read "No stop: the start load does not reach the flag with 2 laps room."
        for litres in (False, True):
            write_book(self.folder, [car(litres=litres)])
            row = rows_of(self.folder)[0]
            key = "fuel_l" if litres else "energy_pct"
            for minutes in (30, 45):
                for form in (0, 1, 3):
                    rules = dict(RULES, minutes=minutes, formation_laps=form)
                    a = raceday.plan_race(row["entry"], rules)["plans"][0]
                    where = (litres, minutes, form)
                    self.assertEqual(a["stop_laps"], [], where)
                    self.assertTrue(a["ok"], (where, a["reasons"]))
                    d = bw.Draft(row=row, rules=raceday.rules(rules), sources=SOURCES, race=None, card=a,
                                 name="Sprint - Plan A")
                    held = raceday.check(row["entry"], rules, stop_laps=[], tyres=a["tyres"],
                                         **{"start_" + key: a["start"][key]})
                    self.assertTrue(held["ok"], (where, held["reasons"]))
                    d.recheck()                                   # the plan's own start, held
                    self.assertTrue(d.ok, (where, d.reason()))
                    step = 2.87 if litres else 1
                    d.nudge_start(-step)
                    self.assertFalse(d.ok, where)                 # a lap's fuel (a percent) less does not do
                    self.assertEqual(d.reason(), "No stop: the start load does not reach the flag with 2 laps room.")
                    d.nudge_start(step)
                    self.assertTrue(d.ok, (where, d.reason()))
                    self.assertEqual(d.result["start"][key], a["start"][key])
                    kept, words = savedplans.save(self.folder, d.saved_plan(f"Sprint {minutes} {form} {litres}"))
                    self.assertIsNotNone(kept, words)
                    again, why = bw.draft_from_saved(kept, rows_of(self.folder))
                    self.assertEqual(why, "")
                    self.assertTrue(again.ok, (where, again.reason()))
                    self.assertEqual(again.start, a["start"][key])

    def test_a_plan_with_no_practice_data_here_cannot_be_opened(self):
        plan = savedplans.save(self.folder, self.draft().saved_plan("x"))[0]
        self.assertEqual(bw.draft_from_saved(plan, []), (None, bw.NO_ENTRY_WORDS))
        self.assertEqual(bw.draft_from_saved(dict(plan, car="Another car"), self.rows), (None, bw.NO_ENTRY_WORDS))

    def test_a_change_that_cannot_be_worked_still_draws_with_its_reason(self):
        d = self.draft()
        d.stop_laps = [1]
        d.recheck()
        view = d.view()
        self.assertFalse(view["ok"])
        self.assertEqual(view["stop_laps"], [1])
        self.assertTrue(view["reasons"])
        lay = bw.layout([view], total_laps=30, width=1100)
        self.assertEqual(lay["rows"][0]["reasons"], view["reasons"][:3])


# -- step 3: the strategy lines ----------------------------------------------------------------------

class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.entry = car()
        self.entry.update(game="lmu", track=SPA)

    def plans(self, rules=RULES):
        res = raceday.plan_race(self.entry, rules)
        self.assertTrue(res["ok"], res["why"])
        return res

    def test_one_line_a_plan_with_its_stops_in_the_game_order(self):
        res = self.plans()
        lay = bw.layout(res["plans"], total_laps=res["race_laps"], width=1160, title="T", sub="S")
        self.assertEqual([r["letter"] for r in lay["rows"]], [p["letter"] for p in res["plans"]])
        ys = [r["y"] for r in lay["rows"]]
        self.assertEqual(ys, sorted(ys))
        for p, r in zip(res["plans"], lay["rows"]):
            if p["same_as"]:
                self.assertTrue(r["same"].startswith(raceday.SAME_WORDS))
                continue
            texts = [t["text"] for t in r["texts"]]
            self.assertEqual(r["right"][0][0], f"PLAN {p['letter']}")
            self.assertEqual(r["right"][1][0], p["name"].upper())
            # The tyres at the flag, right of the line, as % left (raceday's own "left"): never % worn,
            # saying which are new since the last stop ("Flag: new fronts FL 64% FR 58%" over "rears ...").
            fl, new = p["flag"]["left"], p["flag"]["new"]
            kept = [c for c in raceday.WHEELS if c not in new]
            self.assertEqual([t for t, _f, _c in r["right"][3:]],
                             p["flag"]["text"].split(" · ") if new and kept else bw.flag_lines(None, p["flag"]["text"]))
            self.assertTrue(r["right"][3][0].startswith("Flag: "))
            self.assertIn(" ".join(f"{c} {fl[c]}%" for c in kept), r["right"][-1][0])
            self.assertEqual(len(r["right"]), len(bw.RIGHT_DY))
            self.assertEqual(len(r["stops"]), len(p["stops"]))
            # The line runs lap 1 to the flag; a stop sits at its lap, left to right.
            xs = [s["x"] for s in r["stops"]]
            self.assertEqual(xs, sorted(xs))
            self.assertTrue(all(lay["x0"] < x < lay["x1"] for x in xs))
            self.assertAlmostEqual(r["segments"][0][0], lay["x0"])
            self.assertAlmostEqual(r["segments"][-1][1], lay["x1"])
            for i, s in enumerate(p["stops"]):
                self.assertIn(f"BOX LAP {s['lap']}", texts)
                self.assertIn(s["tyres"].partition(". ")[0] + ("." if ". " in s["tyres"] else ""), texts)
                energy, ratio = bw.fuel_lines(s)
                self.assertTrue(energy.startswith("Energy ") and "laps" in energy)
                self.assertTrue(ratio.startswith("Ratio ") and ratio.endswith(" L"))
                # Below the line in the game's order: energy and laps, then ratio and litres, then
                # the wear when you box, then the tyres changed and why; last, in teal, the "if wet" fill.
                below = [t for t in r["texts"] if t["anchor"] == "n" and abs(t["x"] - next(
                    t2["x"] for t2 in r["texts"] if t2["text"] == f"BOX LAP {s['lap']}")) < 1]
                order = [t["text"] for t in sorted(below, key=lambda t: t["y"])]
                self.assertEqual(order[0], energy)
                self.assertLess(order.index(energy), order.index(ratio))
                wear = bw.wear_lines(s["wear"])                # % left, labelled: never a worn figure
                self.assertEqual(wear[0], "Tyres left")
                self.assertEqual(wear[1].split()[0], "FL")
                self.assertEqual(wear[1], f"FL {s['left']['FL']}%  FR {s['left']['FR']}%")
                self.assertLess(order.index(ratio), order.index(wear[0]))
                self.assertLess(order.index(wear[-1]), order.index(bw.tyre_lines(s["tyres"])[0]))
                wet = bw.wet_lines(s["wet"])
                self.assertEqual(wet, ["If wet: " + bw.fuel_lines(s["wet"])[0], bw.fuel_lines(s["wet"])[1] + " (estimate)"])
                why = raceday.why_lines(s["why"])
                self.assertTrue(why, s)
                # Then why the stop is on that lap, when the tyres placed it (Plan A: "Lap 15: ...").
                placed = raceday.why_lines(p["placed"][i])
                self.assertEqual(bool(placed), p["letter"] == "A", (p["letter"], placed))
                self.assertEqual(order[-len(wet) - len(placed) - len(why) - 1], bw.tyre_lines(s["tyres"])[-1])
                self.assertEqual(order[-len(wet) - len(placed) - len(why):-len(wet) - len(placed)], why)
                self.assertEqual(order[-len(wet) - len(placed):-len(wet)], placed)
                self.assertEqual({t["colour"] for t in below if t["text"] in why + placed}, {bw.WHY})
                self.assertEqual(order[-len(wet):], wet)
                self.assertEqual({t["colour"] for t in below if t["text"] in wet}, {bw.WET})
                if s["window"]:
                    a, b = s["window"]
                    self.assertTrue(f"window lap {a} to {b}" in texts or f"box lap {a} only" in texts)
            # The start, left of the line: its load in the game's order, then its tyres.
            start = [t for t in r["texts"] if t["anchor"] == "nw"]
            start_order = [t["text"] for t in sorted(start, key=lambda t: t["y"])]
            self.assertEqual(start_order, bw.fuel_lines(p["start"]) + [p["start"]["tyres"]])
            self.assertTrue(start_order[0].startswith("Energy "))
            for t in r["texts"]:
                self.assertGreaterEqual(t["x"], 0)
                self.assertLessEqual(t["x"], lay["width"])
        self.assertGreater(lay["height"], lay["rows"][-1]["y"])

    def test_the_wet_fill_is_its_own_colour_and_marked_unless_on_wet_figures(self):
        self.assertNotIn(bw.WET, set(bw.COLOURS.values()) | {bw.WHITE, bw.LIGHT, bw.MUTED, bw.RED, bw.LINE_AFTER})
        wet = {"energy_pct": 55, "energy_laps": 11.4, "fuel_ratio": 0.92, "fuel_l": 50.2, "fuel_laps": 17.0,
               "laps": 10, "tyres": "All New Wets", "estimate": True}
        self.assertEqual(bw.wet_lines(wet), ["If wet: Energy 55% · 11 laps", "Ratio 0.92 · 50 L (estimate)"])
        self.assertEqual(raceday.wet_text(wet), "If wet: Energy 55% · 11 laps · Ratio 0.92 · 50 L (estimate)")
        self.assertEqual(bw.wet_lines(dict(wet, estimate=False)), ["If wet: Energy 55% · 11 laps", "Ratio 0.92 · 50 L"])
        self.assertEqual(raceday.wet_text(dict(wet, estimate=False)), "If wet: Energy 55% · 11 laps · Ratio 0.92 · 50 L")
        litres = {"energy_pct": None, "energy_laps": None, "fuel_ratio": None, "fuel_l": 50.2, "fuel_laps": 14.3,
                  "estimate": True}
        self.assertEqual(bw.wet_lines(litres), ["If wet: 50 L · 14 laps (estimate)"])
        self.assertEqual(raceday.wet_text(litres), "If wet: 50 L · 14 laps (estimate)")
        for nothing in (None, {}, "x"):
            self.assertEqual(bw.wet_lines(nothing), [])
            self.assertEqual(raceday.wet_text(nothing), "")
        # Wet figures in the car book: no "(estimate)" on the lines.
        wet_entry = car(kind="wet", tyres=("Medium", "Wet"))
        wet_entry["fig"]["lap_s"] = f(152.0)
        res = raceday.plan_race(self.entry, RULES, wet_entry)
        lay = bw.layout(res["plans"], total_laps=res["race_laps"], width=1160)
        teal = [t["text"] for r in lay["rows"] for t in r["texts"] if t["colour"] == bw.WET]
        self.assertTrue(teal)
        self.assertFalse([t for t in teal if "estimate" in t])
        # No wets in the race: no teal at all.
        res = raceday.plan_race(self.entry, dict(RULES, wets=False))
        lay = bw.layout(res["plans"], total_laps=res["race_laps"], width=1160)
        self.assertFalse([t for r in lay["rows"] for t in r["texts"] if t["colour"] == bw.WET])

    def test_texts_of_stops_close_together_do_not_run_into_each_other(self):
        res = self.plans(dict(RULES, minutes=600))
        lay = bw.layout(res["plans"], total_laps=res["race_laps"], width=1100)
        for r in lay["rows"]:
            boxes = []
            for t in r["texts"]:
                if t["anchor"] not in ("n", "s"):
                    continue
                w = bw._measure(t["text"], t["font"])
                top = t["y"] if t["anchor"] == "n" else t["y"] - 16
                boxes.append((t["x"] - w / 2, t["x"] + w / 2, top, top + 16))
            for i, a in enumerate(boxes):
                for b in boxes[i + 1:]:
                    clash = a[0] < b[1] and b[0] < a[1] and a[2] < b[3] and b[2] < a[3]
                    self.assertFalse(clash, (a, b))

    def test_the_little_car_has_white_new_tyres(self):
        rects = bw.car_rects(100, 50, ["FL", "FR"])
        self.assertEqual(len(rects), 5)
        self.assertEqual([r[4] for r in rects[1:]], [bw.WHITE, bw.WHITE, bw.BG, bw.BG])
        self.assertEqual([r[4] for r in bw.car_rects(0, 0, raceday.WHEELS)[1:]], [bw.WHITE] * 4)
        self.assertEqual([r[4] for r in bw.car_rects(0, 0, [])[1:]], [bw.BG] * 4)
        # FL is front left: up and to the left of the middle (the car is seen from above, nose up).
        fl = rects[1]
        self.assertLess(fl[2], 100)
        self.assertLess(fl[3], 50)

    def test_a_red_plan_says_why_and_a_corner_past_the_limit_is_red(self):
        p = {"letter": "B", "name": "Short first", "ok": False, "reasons": ["Lap 21 is too far on 50% energy: "
                                                                          "latest lap is 19."],
             "stops": [{"lap": 10, "tyres": "Keep These Tyres", "wear": {"FL": 81.0, "FR": 40, "RL": 20, "RR": 20},
                        "corners": []}], "start": None, "flag": None, "stop_count": 1}
        lay = bw.layout([p], total_laps=30, width=1100)
        row = lay["rows"][0]
        self.assertEqual(row["reasons"], p["reasons"])
        self.assertIn("DOES NOT WORK", row["right"][2][0])
        # 81% worn is 19% left: said as left, red past the limit.
        wear = next(t for t in row["texts"] if t["text"].startswith("FL 19%"))
        self.assertEqual(wear["text"], "FL 19%  FR 60%")
        self.assertEqual(wear["colour"], bw.RED)
        self.assertIn("Tyres left", [t["text"] for t in row["texts"]])

    def test_the_words(self):
        self.assertEqual(bw.fuel_lines({"energy_pct": 50, "energy_laps": 10.6, "fuel_ratio": 0.92, "fuel_l": 46.0}),
                         ["Energy 50% · 10 laps", "Ratio 0.92 · 46 L"])
        # The tyres as % left (the wear given is % worn), labelled: never a figure that reads as worn.
        self.assertEqual(bw.wear_lines({"FL": 41.2, "FR": 43, "RL": 30, "RR": 31}),
                         ["Tyres left", "FL 59%  FR 57%", "RL 70%  RR 69%"])
        self.assertEqual(bw.wear_lines({"worst": 43}), ["Tyres 57% left (worst tyre)"])
        # The flag: three laps on new fronts, 8% and 9% worn, are 92% and 91% left.
        self.assertEqual(bw.flag_lines({"FL": 8.0, "FR": 9.0, "RL": 30.4, "RR": 31.0}),
                         ["Flag, tyres left:", "FL 92%  FR 91%  RL 70%  RR 69%"])
        self.assertEqual(bw.flag_lines({"worst": 43}), ["Flag: tyres 57% left (worst tyre)"])
        # With raceday's flag line: which tyres are new since the last stop, on two lines.
        self.assertEqual(bw.flag_lines(None, "Flag: new fronts FL 92% FR 91% · rears RL 61% RR 55%"),
                         ["Flag: new fronts FL 92% FR 91%", "rears RL 61% RR 55%"])
        self.assertEqual(bw.flag_lines(None, "Flag: all four new FL 92% FR 91% RL 61% RR 55%"),
                         ["Flag: all four new", "FL 92% FR 91% RL 61% RR 55%"])
        self.assertEqual(bw.flag_lines({"worst": 43}, "Flag: tyres 57% left (worst tyre)"),
                         ["Flag: tyres 57% left (worst tyre)"])
        self.assertEqual(bw.flag_lines(None), [])
        self.assertEqual(bw.flag_lines({"FL": None, "FR": None, "RL": None, "RR": None}), [])
        self.assertEqual(bw.wear_lines(None), [])
        self.assertEqual(bw.tyre_lines("Front Mediums. Keep Rears."), ["Front Mediums.", "Keep Rears."])
        self.assertEqual(bw.tyre_lines("All New Mediums"), ["All New Mediums"])
        self.assertEqual(bw.tag_words({"stop_count": 1, "recommended": True}), "1 STOP · RECOMMENDED")
        self.assertEqual(bw.tag_words({"stop_count": 2, "vs_best_s": 38.4}), "2 STOPS · +38 s")
        self.assertEqual(bw.tag_words({"stop_count": 0, "recommended": True}), "NO STOP · RECOMMENDED")
        self.assertEqual(bw.headline({"name": "ELMS Super 60"}, {"track": "Spa", "car": "McLaren"}),
                         ("ELMS SUPER 60 · SPA | POSSIBLE RACE STRATEGIES", "McLaren"))
        self.assertEqual(bw.headline({"name": "Spa 6 Hours"}, {"track": "Spa", "car": "X"})[0],
                         "SPA 6 HOURS | POSSIBLE RACE STRATEGIES")
        self.assertEqual(bw.blend("#ffffff", "#000000", 0.5), "#808080")
        self.assertEqual(bw._day("2026-12-20"), "20 Dec")
        self.assertEqual(bw._day("soon"), "")
        # The window: as big as SIZE on a 1080 screen, smaller on a small one, never under MIN_SIZE.
        self.assertEqual(bw.fit_size(1920, 1080), bw.SIZE)
        self.assertEqual(bw.fit_size(1536, 864), (bw.SIZE[0], 764))
        self.assertEqual(bw.fit_size(800, 600), bw.MIN_SIZE)


class ModuleTests(unittest.TestCase):
    def test_no_window_toolkit_until_the_window_opens(self):
        # The download's race engineer (RaceEngineer.exe --server) and the self-test import every
        # module: this one must load without tkinter.
        import ast
        tree = ast.parse((ROOT / "race_engineer" / "briefwindow.py").read_text(encoding="utf-8"))
        top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        names = {a.name for n in top for a in n.names} | {n.module for n in top if isinstance(n, ast.ImportFrom)}
        self.assertFalse({x for x in names if x and x.startswith("tkinter")})
        self.assertNotIn("urllib", names)


# -- the window ----------------------------------------------------------------------------------------

def pump(root, until, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and not until():
        root.update()
        time.sleep(0.02)
    return until()


class WindowTests(Folder):
    """The dialog opened and driven without a person, never shown (a window that appears takes the
    focus from a game). No network: Refresh is never pressed here."""

    def setUp(self):
        super().setUp()
        try:
            import tkinter
            self.root = tkinter.Tk()
        except Exception as exc:                             # no screen (a build server)
            self.skipTest(f"no Tk: {exc}")
        self.root.withdraw()
        self.addCleanup(self.close_root)
        write_book(self.folder, [car(), car(track="Paul Ricard", sessions=(None, None))])

    def close_root(self):
        for after_id in self.root.tk.splitlist(self.root.tk.call("after", "info")):
            self.root.after_cancel(after_id)
        self.root.destroy()

    def open(self, game=lambda: None):
        # (`game`: the game's session as lmu_source.live_session_rules gives it; None: no game. Never
        # the real reader: tests must not look at a game on this PC.)
        top = bw.open_dialog(self.root, folder=self.folder, tyre_sets=lambda: "3", gate=lambda: True,
                             opener=lambda url: True, modal=False, game=game)
        top.withdraw()                                       # before it is first drawn
        d = top.race_day_brief
        self.addCleanup(d.close)
        self.assertTrue(pump(self.root, lambda: bool(d.rows)))
        return top, d

    def test_the_four_steps_an_offline_race_saved_then_deleted(self):
        top, d = self.open()
        self.assertEqual(top.title(), "Race Day Brief")
        self.assertEqual(d.step_label.cget("text"), "Step 1 of 4: Practice")
        # A row with no 60 or 90 cannot be planned.
        need = next(i for i, r in enumerate(d.rows) if not r["can_plan"])
        d.p_tree.selection_set(str(need))
        self.root.update()
        d.next()
        self.assertEqual(d.step, 0)
        self.assertIn("Practice Track Data Required", d.msg.cget("text"))
        ok = next(i for i, r in enumerate(d.rows) if r["can_plan"])
        d.p_tree.selection_set(str(ok))
        self.root.update()
        d.next()
        self.assertEqual(d.step, 1)
        # Offline / private race: the rules must be ticked before Next.
        d.toggle_offline()
        # Prefilled as for a calendar race, each rule saying where it came from; a rule you change is yours.
        froms = {k: label.cget("text") for k, label in d.b_from.items()}
        self.assertEqual((froms["tyre_sets"], froms["dry_tyre"], froms["length"], froms["formation_laps"]),
                         ("start window", "your practice data", "you", "not in any feed: check it"))
        d.b_vars["formation_laps"].set("2")
        self.assertEqual(d.b_from["formation_laps"].cget("text"), "you")
        d.o_vars["name"].set("League round 3")
        d.b_vars["minutes"].set("60")
        d.next()
        self.assertEqual(d.step, 1)
        self.assertEqual(d.msg.cget("text"), bw.TICK_WORDS)
        d.b_tick.set(True)
        d.next()
        self.assertTrue(pump(self.root, lambda: d.step == 2))
        self.assertEqual(d.race["name"], "League round 3")
        self.assertEqual(d.sources["length"], "typed")
        self.assertEqual((d.sources["formation_laps"], d.sources["tyre_sets"], d.sources["dry_tyre"]),
                         ("typed", "setting", "practice"))
        self.assertEqual(d.rules["formation_laps"], 2)
        drawn = [d.l_canvas.itemcget(i, "text") for i in d.l_canvas.find_all() if d.l_canvas.type(i) == "text"]
        self.assertIn("PLAN A", drawn)
        # Each stop's "if wet" fill, in teal, marked an estimate (no wet practice here).
        teal = [d.l_canvas.itemcget(i, "text") for i in d.l_canvas.find_all()
                if d.l_canvas.type(i) == "text" and d.l_canvas.itemcget(i, "fill") == bw.WET]
        stops = sum(len(p["stops"]) for p in d.result["plans"] if not p.get("same_as"))
        self.assertEqual(len([t for t in teal if t.startswith("If wet: ")]), stops)
        self.assertEqual(len([t for t in teal if t.endswith(" (estimate)")]), stops)
        shown = [b.cget("text") for b in d.l_use.values() if b.winfo_manager()]
        self.assertTrue(shown and shown[0].startswith("Use Plan A"))
        d.use_plan("A")
        self.assertEqual(d.step, 3)
        # Step 4: under each stop's fuel line, its "if wet" fill in one line, in teal.
        wet_rows = [w.cget("text") for w in d.s_rows.winfo_children() if w.winfo_class() == "TLabel"
                    and str(w.cget("style")) == "BriefWet.TLabel"]
        self.assertEqual(wet_rows, [raceday.wet_text(s["wet"]) for s in d.draft.result["stops"]])
        self.assertTrue(all(w.startswith("If wet: Energy ") and w.endswith(" (estimate)") for w in wet_rows))
        self.assertEqual(d.s_name.get(), "League round 3 Circuit de Spa-Francorchamps - Plan A")
        self.assertTrue(d.s_save.instate(["!disabled"]))
        # A change that does not work: red, Save greyed.
        d.change(lambda: d.draft.move(0, 200) if d.draft.stop_laps else d.draft.set_start("1"))
        self.assertTrue(d.s_reason.cget("text"))
        self.assertTrue(d.s_save.instate(["disabled"]))
        d.change(lambda: d.draft.move(0, -200) if d.draft.stop_laps else d.draft.set_start(
            str(d.result["plans"][0]["start"]["energy_pct"])))
        self.assertEqual(d.s_reason.cget("text"), "")
        self.assertTrue(d.s_save.instate(["!disabled"]))
        d.s_name.set("League round 3 - Spa")
        d.save()
        self.assertTrue(pump(self.root, lambda: bool(d.saved)))
        plans, state = savedplans.read(self.folder)
        self.assertEqual((state, [p["name"] for p in plans]), ("ok", ["League round 3 - Spa"]))
        self.assertEqual(plans[0]["race"]["from"], "offline")
        self.assertTrue(d.s_save_new.winfo_manager())          # saved: Save as new from here on
        # The saved plans list, on step 1 and here; deleting asks first.
        tree = d.s_saved[0]
        self.assertEqual(tree.get_children(), (plans[0]["id"],))
        tree.selection_set(plans[0]["id"])
        with mock.patch("tkinter.messagebox.askyesno", return_value=False) as asked:
            d.delete_saved(tree)
        asked.assert_called_once()
        self.assertEqual(len(savedplans.read(self.folder)[0]), 1)
        with mock.patch("tkinter.messagebox.askyesno", return_value=True):
            d.delete_saved(tree)
        self.assertTrue(pump(self.root, lambda: not d.saved))
        self.assertEqual(savedplans.read(self.folder)[0], [])
        # Nothing but the saved plans file was written; the car book is as it was.
        self.assertEqual(sorted(p.name for p in self.folder.iterdir() if not p.name.endswith(".lock")),
                         sorted([datarun.BOOK_NAME, savedplans.FILE_NAME]))

    def test_a_saved_plan_opens_at_step_four(self):
        row = next(r for r in rows_of(self.folder) if r["can_plan"])
        res = raceday.plan_race(row["entry"], RULES)
        d0 = bw.Draft(row=row, rules=raceday.rules(RULES), sources=SOURCES, race={"name": "ELMS Super 60"},
                      card=res["plans"][0])
        kept, _ = savedplans.save(self.folder, d0.saved_plan("Kept plan"))
        top, d = self.open()
        self.assertTrue(pump(self.root, lambda: bool(d.saved)))
        tree = d.p_saved[0]
        tree.selection_set(kept["id"])
        d.open_saved(tree)
        self.assertEqual(d.step, 3)
        self.assertEqual(d.draft.plan_id, kept["id"])
        self.assertEqual(d.draft.stop_laps, kept["plan"]["stop_laps"])
        self.assertEqual(d.s_name.get(), "Kept plan")
        self.assertTrue(d.s_save_new.winfo_manager())
        d.back()                                               # (back to the race and its rules)
        self.assertEqual(d.step, 1)
        self.assertEqual(d.b_vars["minutes"].get(), "60")

    def test_closing_stops_its_timer(self):
        top, d = self.open()
        d.close()
        self.assertTrue(d.jobs.closed)
        self.assertFalse(top.winfo_exists())
        d.close()                                              # twice is fine


if __name__ == "__main__":
    unittest.main()
