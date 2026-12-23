"""The Race Day Brief's race (schedule.py): lmuportal's calendar read from a saved copy, the races at
a practised track for the car's class, start times in local time, "expected" weeks, the Race info
link, the race rules prefilled with their sources, the offline / private race, and the fetch with a
fake opener (never the internet), kept in a temporary folder.

No live fetch: make_opener is replaced for every test, so a test that reached the real network
would fail. tests/fixtures/lmuportal-schedule.json is a trimmed copy of the public schedule as it
was on 22 Dec 2026 (each race's first 2 events and those from 22 Dec on).
"""
import gzip
import io
import json
import shutil
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import __version__, raceday, schedule  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "lmuportal-schedule.json"
NOW = datetime(2026, 12, 22, 9, 15, tzinfo=timezone.utc)
EST = timezone(timedelta(hours=-5))
CET = timezone(timedelta(hours=1))
SPA = "Circuit de Spa-Francorchamps"
REAL_OPENER = schedule.make_opener


def feed() -> dict:
    return json.loads(FIXTURE.read_text(encoding="ascii"))


def sched() -> dict:
    got = schedule.parse(feed())
    assert got is not None
    return got


def by_name(s: dict, name: str, week: str | None = None) -> dict:
    return next(r for r in s["races"] if r["name"] == name and (week is None or r["week"] == week))


class NoNetwork(unittest.TestCase):
    """Every test: the real opener is never made."""

    def setUp(self):
        p = mock.patch.object(schedule, "make_opener", side_effect=AssertionError("no live fetch in tests"))
        p.start()
        self.addCleanup(p.stop)


def mini_feed(races, week="2026-12-22", status="live", switch="2026-12-22T10:00:00.000Z") -> dict:
    return {"weeks": {week: {"week_key": week, "status": status, "all_races": races}},
            "metadata": {"switchover_started_at": switch}}


def race(name="Test Race", track="Spa", slug="circuit-de-spa-francorchamps", classes=("LMGT3",), **more) -> dict:
    r = {"id": "abc-123", "type": "daily", "tier": "beginner", "name": name, "track": track, "track_friendly": track,
         "track_slug": slug, "car_classes": list(classes), "car_restrictions": [], "duration_minutes": 30,
         "setup": "open", "is_driver_swap": False, "events": [], "todays_start_times_utc": [], "times_known": True}
    r.update(more)
    return r


# -- reading the calendar ---------------------------------------------------------------------------

class ParseTests(NoNetwork):
    def test_the_saved_copy(self):
        s = sched()
        self.assertEqual([w["week"] for w in s["weeks"]], ["2026-12-15", "2026-12-22", "2026-12-29"])
        self.assertEqual([w["status"] for w in s["weeks"]], ["live", "upcoming", "upcoming"])
        self.assertEqual(len(s["races"]), 38)
        self.assertEqual(s["updated"], "2026-12-21T10:10:04Z")
        live = by_name(s, "LMGT3 Fixed", "2026-12-15")
        self.assertTrue(live["live"])
        self.assertTrue(live["times_known"])
        self.assertEqual(live["track"], "Spa")
        self.assertEqual(live["minutes"], 20)
        self.assertEqual(live["setup"], "fixed")
        self.assertEqual(live["week_start"], "2026-12-15T10:00:00Z")    # the calendar's change-over time
        self.assertIn("2026-12-22T09:24:00Z", live["starts"])
        self.assertTrue(all(t.endswith("Z") for t in live["starts"]))
        self.assertEqual(live["starts"], sorted(live["starts"]))

    def test_a_week_to_come_has_daily_times_only(self):
        r = by_name(sched(), "LMGT3 Sprint Cup", "2026-12-22")
        self.assertFalse(r["live"])
        self.assertFalse(r["times_known"])
        self.assertEqual(r["starts"], [])
        self.assertEqual(r["daily_times"][:3], ["00:30", "02:30", "04:30"])
        self.assertEqual(r["layout"], "endurance")

    def test_names_classes_and_cars(self):
        s = sched()
        port = by_name(s, "LMGT3 Fixed", "2026-12-22")
        self.assertEqual(port["track"], "Portim\u00e3o")                  # shown as the calendar has it
        glen = by_name(s, "6 Hours at The Glen")
        self.assertEqual(glen["type"], "special")
        self.assertTrue(glen["driver_swap"])
        self.assertEqual(glen["cars"], ["Oreca 07"])
        self.assertEqual(glen["starts"][:2], ["2026-12-18T03:00:00Z", "2026-12-18T09:00:00Z"])
        g56 = by_name(s, "Garage 56 Sprint", "2026-12-15")
        self.assertEqual(g56["classes"], [])                              # "?" is no class
        elms = by_name(s, "ELMS Super 60", "2026-12-22")
        self.assertEqual(elms["classes"], ["LMP2 (ELMS)", "LMGT3"])

    def test_class_keys(self):
        for name, key in (("LMP2 (ELMS)", "lmp2"), ("LMP2_ELMS", "lmp2"), ("LMP2", "lmp2"), ("LMGT3", "lmgt3"),
                          ("GT3", "lmgt3"), ("Hypercar", "hypercar"), ("Hyper", "hypercar"), ("GTE", "gte"),
                          ("?", ""), ("", ""), (None, ""), (3, "")):
            self.assertEqual(schedule.class_key(name), key, name)

    def test_not_a_calendar(self):
        for bad in (None, [], "x", {}, {"weeks": []}, {"weeks": {"nope": {}}}, {"weeks": {"2026-12-22": []}},
                    {"weeks": {"2026-12-22": {"all_races": "x"}}, "metadata": []}):
            got = schedule.parse(bad)
            self.assertTrue(got is None or got["races"] == [], bad)
        self.assertIsNone(schedule.parse({"weeks": {}}))

    def test_bad_races_are_dropped_and_odd_fields_checked(self):
        races = [race(name=""), race(track=None, track_friendly=None), "x", 5,
                 race(name="Ok\u0000 Race\n", car_classes="LMGT3", duration_minutes=-4, setup="weird",
                      track_slug="../../etc", id="<script>", tier="pro", type="league",
                      events=[{"race_starts_at": "not a time"}, {"race_starts_at": "2026-12-22T12:00:00"},
                              {"race_starts_at": "2026-12-22T13:00:00Z"}, "x"],
                      todays_start_times_utc=["25:00", "10:5", "10:50", 7])]
        s = schedule.parse(mini_feed(races))
        self.assertEqual(len(s["races"]), 1)
        r = s["races"][0]
        self.assertEqual(r["name"], "Ok Race")
        self.assertEqual((r["classes"], r["minutes"], r["setup"], r["slug"], r["tier"], r["type"]),
                         ([], None, None, None, None, "other"))
        self.assertNotIn("<", r["id"])
        self.assertEqual(r["starts"], ["2026-12-22T13:00:00Z"])         # a time with no zone is not one
        self.assertEqual(r["daily_times"], ["10:50"])

    def test_times_and_dates_without_events(self):
        r = race(events=[], times_utc=["03:00", "09:00"], dates=["2026-12-26", "2026-12-27"], times_known=True)
        got = schedule.parse(mini_feed([r]))["races"][0]
        self.assertEqual(got["starts"], ["2026-12-26T03:00:00Z", "2026-12-26T09:00:00Z",
                                         "2026-12-27T03:00:00Z", "2026-12-27T09:00:00Z"])


class TrackTests(NoNetwork):
    def test_the_game_names_match_the_calendar(self):
        s = sched()
        spa = by_name(s, "LMGT3 Fixed", "2026-12-15")
        port = by_name(s, "LMGT3 Fixed", "2026-12-22")
        lemans = by_name(s, "LMGT3 Fixed", "2026-12-29")
        seb = by_name(s, "One Stint Sprint", "2026-12-15")
        for r, track in ((spa, SPA), (spa, "Spa"), (spa, "spa-francorchamps"), (port, "Portimao"),
                         (port, "Portim\u00e3o"), (port, "Algarve International Circuit"), (lemans, "Circuit de la Sarthe"),
                         (lemans, "Le Mans"), (seb, "Sebring"), (seb, "Sebring International Raceway")):
            self.assertTrue(schedule.same_track(r, track), (r["track"], track))
        for r, track in ((spa, "Monza"), (spa, ""), (spa, None), (port, "Sebring"), (lemans, SPA),
                         (seb, "Silverstone"), (spa, "Sp")):
            self.assertFalse(schedule.same_track(r, track), (r["track"], track))


class UpcomingTests(NoNetwork):
    def test_spa_in_a_gt3(self):
        rows = schedule.upcoming(sched(), track=SPA, cls="LMGT3", now=NOW)
        self.assertEqual([r["name"] for r in rows], ["LMGT3 Fixed", "LMGT3 Sprint Cup", "Garage 56 Sprint"])
        fixed, sprint, g56 = rows
        self.assertEqual(fixed["next"], ["2026-12-22T09:24:00Z"])        # the starts after now, from events[]
        self.assertFalse(fixed["expected"])
        self.assertTrue(fixed["class_ok"])
        # A week to come: its daily times, from the change-over (10:00) on, after the last start out.
        self.assertTrue(sprint["expected"])
        self.assertEqual(sprint["next"][:3], ["2026-12-22T10:30:00Z", "2026-12-22T12:30:00Z",
                                              "2026-12-22T14:30:00Z"])
        self.assertLessEqual(len(sprint["next"]), schedule.SHOWN_STARTS)
        self.assertTrue(all(t < "2026-12-29T10:00:00Z" for t in sprint["next"]))
        # Classes not listed yet: kept, marked so.
        self.assertIsNone(g56["class_ok"])
        self.assertEqual(g56["next"][0], "2026-12-29T10:00:00Z")

    def test_other_classes_are_left_out(self):
        rows = schedule.upcoming(sched(), track=SPA, cls="Hypercar", now=NOW)
        self.assertEqual([r["name"] for r in rows], ["Garage 56 Sprint"])
        rows = schedule.upcoming(sched(), track="Portimao", cls="LMP3", now=NOW)
        self.assertEqual([(r["name"], r["week"]) for r in rows], [("LMP3 Fixed", "2026-12-29")])
        rows = schedule.upcoming(sched(), track="Circuit Paul Ricard", cls="LMP2", now=NOW)
        self.assertEqual([r["name"] for r in rows], ["ELMS Super 60"])     # "LMP2 (ELMS)" is LMP2

    def test_no_race_at_the_track(self):
        self.assertEqual(schedule.upcoming(sched(), track="Nordschleife", cls="LMGT3", now=NOW), [])
        self.assertTrue(schedule.NO_RACES_WORDS.endswith("Use Offline / private race."))

    def test_everything_and_nothing(self):
        rows = schedule.upcoming(sched(), now=NOW)
        self.assertGreater(len(rows), 25)
        firsts = [r["next"][0] for r in rows if r["next"]]
        self.assertEqual(firsts, sorted(firsts))
        self.assertTrue(all(r["next"] for r in rows[:len(firsts)]))   # the ones with no start last
        self.assertEqual(schedule.upcoming(sched(), now=datetime(2027, 1, 20, tzinfo=timezone.utc)), [])
        for bad in (None, {}, {"races": "x"}):
            self.assertEqual(schedule.upcoming(bad, now=NOW), [])

    def test_no_starts_left_this_week(self):
        r = race(events=[{"race_starts_at": "2026-12-22T08:00:00Z"}])
        rows = schedule.upcoming(schedule.parse(mini_feed([r])), now=NOW)
        self.assertEqual(rows[0]["next"], [])
        self.assertEqual(schedule.when_text(rows[0], EST), schedule.NO_STARTS_WORDS)

    def test_a_weekly_race_to_come_with_no_times(self):
        rows = schedule.upcoming(sched(), track="Monza", cls="Hypercar", now=NOW)
        weekly = next(r for r in rows if r["type"] == "weekly")
        self.assertTrue(weekly["expected"])
        self.assertEqual(weekly["next"], [])
        self.assertEqual(schedule.when_text(weekly, EST), schedule.NOT_OUT_WORDS)


class WordsTests(NoNetwork):
    def test_local_time(self):
        self.assertEqual(schedule.local_text("2026-12-22T09:24:00Z", EST), "Tue 22 Dec 04:24")
        self.assertEqual(schedule.local_text("2026-12-22T23:24:00Z", CET), "Wed 23 Dec 00:24")
        self.assertEqual(schedule.local_text("nonsense", EST), "")
        self.assertTrue(schedule.local_text("2026-12-22T09:24:00Z"))      # this PC's own zone

    def test_when(self):
        r = race(events=[{"race_starts_at": f"2026-12-22T{h}:00:00Z"} for h in (12, 14, 16)]
                 + [{"race_starts_at": "2026-12-23T12:00:00Z"}])
        row = schedule.upcoming(schedule.parse(mini_feed([r])), now=NOW)[0]
        self.assertEqual(schedule.when_text(row, EST), "Tue 22 Dec 07:00 (+2 more today)")
        self.assertEqual(schedule.when_text(row, timezone(timedelta(hours=10))), "Tue 22 Dec 22:00")   # (14:00 UTC is the next day there)
        sprint = next(x for x in schedule.upcoming(sched(), track=SPA, cls="LMGT3", now=NOW) if x["expected"])
        self.assertEqual(schedule.when_text(sprint, EST), "expected: Tue 22 Dec 05:30, daily, every 2 hours")

    def test_how_often(self):
        self.assertEqual(schedule._every(["00:00", "00:48", "01:36"]), "every 48 min")
        self.assertEqual(schedule._every(["00:00", "01:00"]), "every hour")
        self.assertEqual(schedule._every(["01:00", "03:00", "05:00"]), "every 2 hours")
        self.assertEqual(schedule._every(["00:00", "00:40", "02:00"]), "3 starts a day")
        self.assertEqual(schedule._every(["00:00"]), "1 start a day")

    def test_row(self):
        rows = schedule.upcoming(sched(), track=SPA, cls="LMGT3", now=NOW)
        t = schedule.row_text(rows[1], EST)
        self.assertEqual(t["name"], "LMGT3 Sprint Cup")
        self.assertEqual(t["type"], "DAILY")
        self.assertEqual(t["detail"], "30 min \u00b7 LMGT3 \u00b7 Open setup \u00b7 layout: endurance")
        self.assertEqual(t["info"], "Race info: Daily \u00b7 Advanced")
        self.assertIn(schedule.UNLISTED_WORDS, schedule.row_text(rows[2], EST)["notes"])
        glen = dict(by_name(sched(), "6 Hours at The Glen"), class_ok=True, next=[], expected=False)
        notes = schedule.row_text(glen, EST)["notes"]
        self.assertIn("Cars: Oreca 07", notes)
        self.assertIn(schedule.SWAP_WORDS, notes)
        self.assertEqual(schedule.row_text(glen, EST)["type"], "SPECIAL")

    def test_no_yellow_or_safety_car_words(self):
        text = (ROOT / "race_engineer" / "schedule.py").read_text(encoding="utf-8").lower()
        for word in ("safety car", "full course yellow", "full-course yellow", "km/h"):
            self.assertNotIn(word, text)


class InfoTests(NoNetwork):
    def test_the_pages(self):
        self.assertEqual(schedule.info_url({"type": "daily", "tier": "beginner"}),
                         "https://www.lmuschedule.com/daily-races/beginner")
        self.assertEqual(schedule.info_url({"type": "weekly", "tier": "intermediate"}),
                         "https://www.lmuschedule.com/weekly-races/intermediate")
        self.assertEqual(schedule.info_url({"type": "special", "tier": "advanced"}),
                         "https://www.lmuschedule.com/special-event/advanced")
        self.assertEqual(schedule.info_url({"type": "championship", "tier": "beginner"}),
                         "https://www.lmuschedule.com/championship-races/beginner")
        for bad in ({"type": "other", "tier": "beginner"}, {"type": "daily"}, {"type": "daily", "tier": "../x"},
                    {"from": "offline"}, None, "daily"):
            self.assertIsNone(schedule.info_url(bad), bad)
            self.assertIsNone(schedule.info_label(bad))
        self.assertEqual(schedule.info_label({"type": "special", "tier": "advanced"}), "Race info: Special \u00b7 Advanced")
        self.assertIn("\u25b6", schedule.INFO_WORDS)
        self.assertIn("tyre details", schedule.INFO_WORDS)

    def test_every_calendar_race_has_its_page(self):
        for r in sched()["races"]:
            if r["type"] in schedule.INFO_PATHS and r["tier"]:
                self.assertTrue(schedule.info_url_ok(schedule.info_url(r)), r["name"])

    def test_only_those_pages_open(self):
        self.assertFalse(schedule.info_url_ok("https://www.lmuschedule.com/daily-races/beginner?x=1"))
        self.assertFalse(schedule.info_url_ok("https://evil.example/daily-races/beginner"))
        self.assertFalse(schedule.info_url_ok(None))
        opened = []
        self.assertTrue(schedule.open_info({"type": "daily", "tier": "beginner"}, opener=lambda u: opened.append(u) or True))
        self.assertEqual(opened, ["https://www.lmuschedule.com/daily-races/beginner"])
        self.assertFalse(schedule.open_info({"from": "offline"}, opener=lambda u: opened.append(u) or True))
        self.assertEqual(len(opened), 1)

        def broken(url):
            raise OSError("no browser")
        self.assertFalse(schedule.open_info({"type": "daily", "tier": "beginner"}, opener=broken))


# -- the race rules and the offline race -------------------------------------------------------------

def book_entry(track=SPA, car="McLaren 720S GT3", cls="LMGT3", kind="dry", sessions=("2026-12-20", "2026-12-21"),
               tyres=("Medium", "Wet"), tyre_name="Medium", game="lmu") -> dict:
    return {"game": game, "track": track, "car": car, "cls": cls, "kind": kind, "at": "2026-12-21",
            "sessions": {"60": sessions[0], "90": sessions[1]}, "tyres": list(tyres), "tyre_name": tyre_name,
            "fig": {"lap_s": {"v": 138.0, "n": 9, "from": "measured", "at": "2026-12-21"}}}


class RulesTests(NoNetwork):
    def test_a_calendar_race(self):
        r = next(x for x in schedule.upcoming(sched(), track=SPA, cls="LMGT3", now=NOW))
        got = schedule.race_rules(r, book_entry(), tyre_sets=3)
        self.assertEqual(got["rules"]["minutes"], 20)
        self.assertEqual(got["rules"]["tyre_sets"], 3)
        self.assertEqual(got["rules"]["dry_tyre"], "Medium")
        self.assertTrue(got["rules"]["wets"])
        self.assertEqual((got["rules"]["wear_x"], got["rules"]["fuel_x"], got["rules"]["formation_laps"]), (1.0, 1.0, 1))
        self.assertEqual(got["sources"], {"length": "calendar", "tyre_sets": "setting", "dry_tyre": "practice",
                                          "wets": "practice", "wear_x": "default", "fuel_x": "default",
                                          "formation_laps": "default"})
        self.assertIn(schedule.NO_TYRE_RULES_WORDS, got["notes"])
        self.assertIn(raceday.MULT_WORDS, got["notes"])
        self.assertNotIn(schedule.SWAP_WORDS, got["notes"])
        self.assertEqual(set(got["sources"]), set(schedule.RULES))
        self.assertTrue(set(got["sources"].values()) <= set(schedule.SOURCES))

    def test_no_tyre_sets_setting_and_a_swap_race(self):
        glen = by_name(sched(), "6 Hours at The Glen")
        for sets in (0, None, "x", 3.5, 500):
            got = schedule.race_rules(glen, book_entry(), tyre_sets=sets)
            self.assertIsNone(got["rules"]["tyre_sets"], sets)
            self.assertEqual(got["sources"]["tyre_sets"], "default")
        self.assertIn(schedule.SWAP_WORDS, got["notes"])
        self.assertEqual(got["rules"]["minutes"], 360)

    def test_an_older_gt3_row_is_medium(self):
        got = schedule.race_rules({"minutes": 30}, {"cls": "LMGT3"})
        self.assertEqual(got["rules"]["dry_tyre"], "Medium")
        got = schedule.race_rules({"minutes": 30}, None)
        self.assertIsNone(got["rules"]["dry_tyre"])
        self.assertEqual(got["sources"]["dry_tyre"], "default")


class OfflineTests(NoNetwork):
    def setUp(self):
        super().setUp()
        self.rows = raceday.practice_rows([
            book_entry(),
            book_entry(car="Ferrari 296 GT3", sessions=(None, None)),
            book_entry(track="Watkins Glen International", car="McLaren 720S GT3", sessions=(None, None)),
            book_entry(track="Sebring", car="Oreca 07", cls="LMP2", tyres=("Soft", "Medium", "Hard", "Wet"),
                       tyre_name="Soft"),
            book_entry(track="Monza", car="Toyota GR010", cls="Hypercar", tyres=("Medium",), tyre_name="Medium",
                       sessions=("2026-12-20", None)),
        ])

    def fields(self, **more):
        f = {"name": "League round 3 - Spa", "track": SPA, "car": "McLaren 720S GT3", "minutes": "60",
             "tyre_sets": "3", "dry_tyre": "Medium", "wets": True, "wear_x": "1", "fuel_x": "1",
             "formation_laps": "1", "start": ""}
        f.update(more)
        return f

    def test_the_choices(self):
        got = schedule.offline_choices(self.rows)
        self.assertEqual([t["track"] for t in got], [SPA, "Watkins Glen International", "Sebring", "Monza"])
        spa = got[0]
        self.assertTrue(spa["can_plan"])
        self.assertEqual([c["car"] for c in spa["cars"]], ["McLaren 720S GT3", "Ferrari 296 GT3"])
        self.assertEqual([c["can_plan"] for c in spa["cars"]], [True, False])
        glen = got[1]
        self.assertFalse(glen["can_plan"])
        self.assertEqual(glen["words"], "Practice Track Data Required: do the 60 and 90-minute practice sessions "
                                        "at Watkins Glen International in the McLaren 720S GT3 first.")

    def test_a_good_race(self):
        got, errors = schedule.offline_race(self.fields(start="2026-12-26 14:00"), self.rows, tz=EST)
        self.assertEqual(errors, [])
        self.assertEqual(got["from"], "offline")
        self.assertEqual((got["name"], got["game"], got["track"], got["car"], got["cls"], got["kind"]),
                         ("League round 3 - Spa", "lmu", SPA, "McLaren 720S GT3", "LMGT3", "dry"))
        self.assertEqual(got["start"], "2026-12-26T19:00:00Z")
        r = got["rules"]
        self.assertEqual((r["minutes"], r["tyre_sets"], r["dry_tyre"], r["wets"], r["wear_x"], r["fuel_x"],
                          r["formation_laps"]), (60.0, 3, "Medium", True, 1.0, 1.0, 1))
        self.assertEqual(set(got["sources"].values()), {"typed"})
        self.assertEqual(set(got["sources"]), set(schedule.RULES))

    def test_laps_blank_boxes_and_a_decimal_comma(self):
        got, errors = schedule.offline_race(self.fields(minutes="", laps="26", tyre_sets="", wear_x="1,5",
                                                        fuel_x="", formation_laps="", dry_tyre=""), self.rows)
        self.assertEqual(errors, [])
        r = got["rules"]
        self.assertEqual((r["laps"], r["tyre_sets"], r["wear_x"], r["fuel_x"], r["formation_laps"], r["dry_tyre"]),
                         (26, None, 1.5, 1.0, 1, "Medium"))
        self.assertNotIn("minutes", r)
        self.assertIsNone(got["start"])

    def test_wrong_boxes_each_say_why(self):
        cases = [
            ({"name": "  "}, "Give the race a name."),
            ({"track": "Nordschleife"}, "Pick a track you have practised."),
            ({"track": "Watkins Glen International"}, "Practice Track Data Required: do the 60 and 90-minute "
                                                      "practice sessions at Watkins Glen International in the "
                                                      "McLaren 720S GT3 first."),
            ({"car": "Porsche 911 GT3 R"}, f"Pick a car you have practised at {SPA}."),
            ({"car": "Ferrari 296 GT3"}, "Practice Track Data Required: do the 60 and 90-minute practice sessions "
                                         f"at {SPA} in the Ferrari 296 GT3 first."),
            ({"minutes": "", "laps": ""}, "Give the race length in minutes or in laps (one of them)."),
            ({"minutes": "60", "laps": "26"}, "Give the race length in minutes or in laps (one of them)."),
            ({"minutes": "0"}, "Minutes: a number from 1 to 6000."),
            ({"minutes": "", "laps": "26.5"}, "Laps: a whole number from 1 to 5000."),
            ({"tyre_sets": "0"}, "Tyre sets: a whole number from 1 to 99, or blank for no limit."),
            ({"tyre_sets": "two"}, "Tyre sets: a whole number from 1 to 99, or blank for no limit."),
            ({"wear_x": "20"}, "Wear x: a number from 0.1 to 10 (the race's own: 1 is normal)."),
            ({"fuel_x": "x"}, "Fuel x: a number from 0.1 to 10 (the race's own: 1 is normal)."),
            ({"formation_laps": "6"}, "Formation laps: a whole number from 0 to 5."),
            ({"start": "Saturday"}, "Start time: like 2026-12-26 14:00, or blank."),
            ({"start": "2026-13-40 25:00"}, "Start time: like 2026-12-26 14:00, or blank."),
            ({"dry_tyre": "Soft"}, "The McLaren 720S GT3 has no Soft tyre: pick Medium."),
            ({"dry_tyre": "Wet"}, "The McLaren 720S GT3 has no Wet tyre: pick Medium."),
        ]
        for more, words in cases:
            got, errors = schedule.offline_race(self.fields(**more), self.rows)
            self.assertIsNone(got, more)
            self.assertIn(words, errors, more)

    def test_other_cars_tyres(self):
        got, errors = schedule.offline_race(self.fields(track="Sebring", car="Oreca 07", dry_tyre="Hard"), self.rows)
        self.assertEqual(errors, [])
        self.assertEqual(got["rules"]["dry_tyre"], "Hard")
        got, errors = schedule.offline_race(self.fields(track="Sebring", car="Oreca 07", dry_tyre="Inter"), self.rows)
        self.assertEqual(errors, ["The Oreca 07 has no Inter tyre: pick Soft or Medium or Hard."])
        # A car with no wets: wets are not allowed whatever the tick says. 60 only can still be planned.
        got, errors = schedule.offline_race(self.fields(track="Monza", car="Toyota GR010", dry_tyre=""), self.rows)
        self.assertEqual(errors, [])
        self.assertFalse(got["rules"]["wets"])

    def test_never_raises(self):
        for f in (None, [], {"minutes": object(), "track": [], "name": 5}, {"laps": float("nan")}):
            got, errors = schedule.offline_race(f, self.rows)
            self.assertIsNone(got)
            self.assertTrue(errors)
        self.assertEqual(schedule.offline_choices(None), [])
        self.assertEqual(schedule.offline_choices([None, {"track": SPA}]), [])


# -- the fetch ---------------------------------------------------------------------------------------

class FakeResp:
    def __init__(self, body: bytes, headers=None, url=schedule.URL, status=200):
        self.body = io.BytesIO(body)
        self.headers = {"Content-Type": "application/json; charset=utf-8"}
        self.headers.update(headers or {})
        self.url, self.status, self.closed = url, status, False

    def geturl(self):
        return self.url

    def read(self, n=-1):
        return self.body.read(n)

    def close(self):
        self.closed = True


class FakeOpener:
    """Answers each open with the next of `answers`: a FakeResp, or an exception to raise."""

    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def open(self, req, timeout=None):
        self.requests.append((req, timeout))
        got = self.answers.pop(0)
        if isinstance(got, BaseException):
            raise got
        return got


def body() -> bytes:
    return FIXTURE.read_bytes()


class FetchTests(NoNetwork):
    def test_the_request(self):
        op = FakeOpener(FakeResp(body(), {"ETag": 'W/"7c45a-abc"'}))
        raw, tag = schedule.fetch(op)
        self.assertEqual(raw, body())
        self.assertEqual(tag, 'W/"7c45a-abc"')
        req, timeout = op.requests[0]
        self.assertEqual(req.full_url, "https://lmuportal.com/api/public-schedule/schedule")
        self.assertEqual(req.get_method(), "GET")
        self.assertEqual(timeout, schedule.TIMEOUT_S)
        heads = {k.lower(): v for k, v in req.header_items()}
        self.assertEqual(heads["accept-encoding"], "gzip")
        self.assertEqual(heads["accept"], "application/json")
        self.assertEqual(heads["user-agent"], f"RaceEngineer/{__version__}")
        self.assertNotIn("if-none-match", heads)
        for private in ("cookie", "authorization", "referer"):
            self.assertNotIn(private, heads)
        self.assertIsNone(req.data)
        op = FakeOpener(FakeResp(body()))
        schedule.fetch(op, etag='W/"7c45a-abc"')
        self.assertEqual(dict((k.lower(), v) for k, v in op.requests[0][0].header_items())["if-none-match"],
                         'W/"7c45a-abc"')

    def test_gzip(self):
        op = FakeOpener(FakeResp(gzip.compress(body()), {"Content-Encoding": "gzip"}))
        self.assertEqual(schedule.fetch(op)[0], body())

    def test_refused_answers(self):
        cases = [
            (FakeResp(b"{}", {"Content-Encoding": "br"}), "packed in a way"),
            (FakeResp(b"<html>", {"Content-Type": "text/html"}), "not a calendar"),
            (FakeResp(b"{}", {"Content-Length": str(schedule.MAX_BYTES + 1)}), "too big"),
            (FakeResp(b"{}", url="https://evil.example/x"), "another site"),
            (FakeResp(b"\x1f\x8bnot gzip", {"Content-Encoding": "gzip"}), "damaged"),
            (FakeResp(gzip.compress(body())[:-200], {"Content-Encoding": "gzip"}), "damaged"),    # cut off
            (urllib.error.HTTPError(schedule.URL, 500, "no", {}, io.BytesIO(b"")), "lmuportal.com answered 500"),
            (urllib.error.HTTPError(schedule.URL, 429, "slow down", {}, io.BytesIO(b"")), "answered 429"),
            (urllib.error.URLError("no route"), "no answer from lmuportal.com"),
            (TimeoutError(), "no answer from lmuportal.com"),
            (schedule.ScheduleError("the calendar was sent to another site, so it was not fetched"), "another site"),
        ]
        for answer, words in cases:
            with self.assertRaises(schedule.ScheduleError, msg=words) as caught:
                schedule.fetch(FakeOpener(answer))
            self.assertIn(words, str(caught.exception))

    def test_too_big_as_sent_or_unpacked(self):
        with mock.patch.object(schedule, "MAX_BYTES", 1000):
            with self.assertRaises(schedule.ScheduleError):
                schedule.fetch(FakeOpener(FakeResp(b"[" + b"1," * 600 + b"1]")))
            bomb = gzip.compress(b" " * 50000)
            self.assertLess(len(bomb), 1000)
            with self.assertRaises(schedule.ScheduleError) as caught:
                schedule.fetch(FakeOpener(FakeResp(bomb, {"Content-Encoding": "gzip"})))
            self.assertIn("too big", str(caught.exception))

    def test_not_changed(self):
        op = FakeOpener(urllib.error.HTTPError(schedule.URL, 304, "not modified", {}, io.BytesIO(b"")))
        self.assertEqual(schedule.fetch(op, etag='"x"'), (None, '"x"'))

    def test_the_allowed_addresses(self):
        for ok in (schedule.URL, "https://www.lmuportal.com/api/public-schedule/schedule",
                   "https://lmuportal.com:443/x"):
            self.assertTrue(schedule.url_allowed(ok), ok)
        for bad in ("http://lmuportal.com/api/public-schedule/schedule", "https://lmuportal.com.evil.example/x",
                    "https://evil.example/lmuportal.com", "https://user:pw@lmuportal.com/x", "https://lmuportal.com:8443/x",
                    "file:///c:/x", "https://www.lmuschedule.com/api/racingschedules", "https://lmuportal.com/a b",
                    None, 5, "https://[::1/x"):
            self.assertFalse(schedule.url_allowed(bad), bad)

    def test_a_redirect_elsewhere_is_stopped(self):
        h = schedule._Redirects()
        fp = io.BytesIO(b"")
        with self.assertRaises(schedule.ScheduleError):
            h.redirect_request(None, fp, 302, "Found", {}, "https://evil.example/x")
        self.assertTrue(fp.closed)

    def test_the_opener_is_https_only(self):
        op = REAL_OPENER()                       # made, never used
        kinds = [type(h) for h in op.handlers]
        self.assertIn(schedule._Redirects, kinds)
        self.assertNotIn(__import__("urllib.request").request.HTTPHandler, kinds)
        self.assertNotIn(__import__("urllib.request").request.FileHandler, kinds)
        self.assertNotIn(__import__("urllib.request").request.FTPHandler, kinds)
        self.assertNotIn(__import__("urllib.request").request.DataHandler, kinds)

    def test_one_address_only(self):
        text = (ROOT / "race_engineer" / "schedule.py").read_text(encoding="utf-8")
        self.assertEqual(text.count("https://lmuportal.com"), 1)
        self.assertNotIn("racingschedules", text)                 # lmuschedule's own data link: never
        self.assertNotIn("amazonaws", text)


class RefreshTests(NoNetwork):
    def setUp(self):
        super().setUp()
        self.dir = Path(tempfile.mkdtemp(prefix="re-schedule-"))
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_not_while_a_game_runs(self):
        op = FakeOpener(FakeResp(body()))
        got, words = schedule.refresh(self.dir, gate=lambda: True, opener=op, now=NOW)
        self.assertIsNone(got)
        self.assertEqual(words, schedule.GAME_WORDS)
        self.assertEqual(op.requests, [])

        def cannot_tell():
            raise OSError("no process list")
        got, words = schedule.refresh(self.dir, gate=cannot_tell, opener=op, now=NOW)
        self.assertEqual((got, words, op.requests), (None, schedule.GAME_WORDS, []))
        self.assertFalse((self.dir / schedule.CACHE_NAME).exists())

    def test_fetched_kept_and_its_age(self):
        op = FakeOpener(FakeResp(body(), {"ETag": '"one"'}))
        got, words = schedule.refresh(self.dir, gate=lambda: False, opener=op, now=NOW)
        self.assertTrue(words.startswith("Calendar fetched. Schedule: lmuportal.com - fetched "), words)
        self.assertEqual(len(got["schedule"]["races"]), 38)
        self.assertEqual(got["fetched"], "2026-12-22T09:15:00Z")
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), [schedule.CACHE_NAME])   # no temporary file left
        kept = schedule.load(self.dir)
        self.assertEqual(kept["schedule"], got["schedule"])
        self.assertEqual(kept["etag"], '"one"')
        self.assertEqual(schedule.age_text(kept, NOW, EST),
                         "Schedule: lmuportal.com - fetched Tue 22 Dec 04:15 (your time)")
        self.assertEqual(schedule.age_text(kept, NOW + timedelta(days=3, hours=1), EST),
                         "Schedule: lmuportal.com - fetched Tue 22 Dec 04:15 (your time) - 3 days old")
        self.assertTrue(schedule.age_text(kept, NOW + timedelta(days=1, hours=1), EST).endswith(" - 1 day old"))
        # The kept copy is used offline: a later failure shows it, and leaves it as it is.
        before = (self.dir / schedule.CACHE_NAME).read_bytes()
        got, words = schedule.refresh(self.dir, gate=lambda: False, opener=FakeOpener(urllib.error.URLError("x")),
                                      now=NOW + timedelta(hours=2))
        self.assertEqual(got["schedule"], kept["schedule"])
        self.assertTrue(words.startswith("Could not fetch the calendar: no answer from lmuportal.com. "
                                         "Showing the copy kept. Schedule: lmuportal.com - fetched "), words)
        self.assertEqual((self.dir / schedule.CACHE_NAME).read_bytes(), before)

    def test_not_changed_since_the_copy(self):
        schedule.refresh(self.dir, gate=lambda: False, opener=FakeOpener(FakeResp(body(), {"ETag": '"one"'})), now=NOW)
        op = FakeOpener(urllib.error.HTTPError(schedule.URL, 304, "not modified", {}, io.BytesIO(b"")))
        later = NOW + timedelta(days=2)
        got, words = schedule.refresh(self.dir, gate=lambda: False, opener=op, now=later)
        self.assertEqual(dict(op.requests[0][0].header_items())["If-none-match"], '"one"')
        self.assertTrue(words.startswith("The calendar has not changed."), words)
        self.assertEqual(got["fetched"], "2026-12-22T09:15:00Z")
        self.assertEqual(got["checked"], "2026-12-24T09:15:00Z")
        self.assertNotIn("old", schedule.age_text(got, later, EST))

    def test_a_bad_answer_keeps_nothing(self):
        for answer in (FakeResp(b"[1, 2]"), FakeResp(b"not json"), FakeResp(b"\xff\xfe")):
            got, words = schedule.refresh(self.dir, gate=lambda: False, opener=FakeOpener(answer), now=NOW)
            self.assertIsNone(got)
            self.assertEqual(words, "Could not fetch the calendar: the answer was not a calendar. " + schedule.NO_COPY_WORDS)
            self.assertFalse((self.dir / schedule.CACHE_NAME).exists())

    def test_a_damaged_copy_is_no_copy(self):
        for raw in (b"", b"{", b'{"v": 2, "feed": {}}', b'{"v": 1, "feed": {"weeks": {}}, "fetched": "x"}', b"\x00" * 10):
            (self.dir / schedule.CACHE_NAME).write_bytes(raw)
            self.assertIsNone(schedule.load(self.dir), raw)
        self.assertEqual(schedule.age_text(None), schedule.NO_COPY_WORDS)
        self.assertIsNone(schedule.load(self.dir / "missing"))
        self.assertIsNone(schedule.load(None))


if __name__ == "__main__":
    unittest.main()
