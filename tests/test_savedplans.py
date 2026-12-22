"""The Race Day Brief's saved plans (savedplans.py): many named plans in one file, each with its race,
its race rules and where each came from; written to a temporary file and moved into place, under a
lock held across programs; a damaged, too big or newer file never written over; a plan this version
cannot read kept as it is; and two programs saving at once both keeping their plans.

Every file is in a temporary folder. No game, no server, no sound, no network.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import raceday, raceplan, savedplans, schedule  # noqa: E402

DAY = "2026-12-21"
SPA = "Circuit de Spa-Francorchamps"
FIXTURE = ROOT / "tests" / "fixtures" / "lmuportal-schedule.json"


def f(v, src="measured"):
    return {"v": v, "n": 9, "from": src, "at": DAY}


def entry() -> dict:
    """A GT3 at Spa on 138 s laps, 2.87 L and 3.24% a lap, a 110 L tank, each corner's wear."""
    corners = (2.6, 3.0, 1.4, 1.6)
    fig = {"lap_s": f(138.0), "fuel_per_lap": f(2.87), "capacity_l": f(110.0, "game"),
           "energy_per_lap": f(3.24), "fuel_ratio_lap": f(0.89), "wear_per_lap": f(max(corners))}
    fig.update({n: f(v) for n, v in zip(raceplan.CORNER_FIGURES, corners)})
    return {"game": "lmu", "track": SPA, "car": "McLaren 720S GT3", "cls": "LMGT3", "kind": "dry", "at": DAY,
            "sessions": {"60": "2026-12-20", "90": DAY}, "fig": fig, "tyre_name": "Medium",
            "tyres": ["Medium", "Wet"]}


def plan(name="ELMS Super 60 Spa - Plan A", **more) -> dict:
    p = {"name": name, "game": "lmu", "track": SPA, "car": "McLaren 720S GT3", "cls": "LMGT3", "kind": "dry",
         "race": {"from": "calendar", "series": "ELMS Super 60", "type": "daily", "tier": "advanced",
                  "start": "2026-12-23T18:50:00Z", "layout": None, "driver_swap": False,
                  "info_url": "https://www.lmuschedule.com/daily-races/advanced", "calendar_id": "2026-12-22:abc-1"},
         "rules": {"minutes": 60, "tyre_sets": 3, "dry_tyre": "Medium", "wets": True, "wear_x": 1.0, "fuel_x": 1.0,
                   "formation_laps": 1},
         "sources": {"length": "calendar", "tyre_sets": "setting", "dry_tyre": "practice", "wets": "practice",
                     "wear_x": "default", "fuel_x": "typed", "formation_laps": "default"},
         "tyre_name": "Medium", "tyres": ["Medium", "Wet"],
         "plan": {"letter": "A", "shape": "long_first", "stop_laps": [17],
                  "tyres": [[]], "start": {"energy_pct": 100.0, "energy_laps": 19.0, "fuel_ratio": 0.92,
                                           "fuel_l": 92.0, "fuel_laps": 32.0, "tyres": "All New Mediums"},
                  "fig": {"lap_s": 138.0, "fuel_per_lap": 2.87, "corners": [2.6, 3.0, 1.4, 1.6]}}}
    p.update(more)
    return p


class Folder(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="re-plans-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.file = self.dir / savedplans.FILE_NAME

    def raw(self) -> dict:
        return json.loads(self.file.read_text(encoding="ascii"))


class CleanTests(unittest.TestCase):
    def test_a_plan_as_kept(self):
        got = savedplans.clean(plan())
        self.assertIsNone(got["id"])                                   # (save gives it one)
        self.assertEqual(got["name"], "ELMS Super 60 Spa - Plan A")
        self.assertEqual((got["game"], got["track"], got["cls"], got["kind"]), ("lmu", SPA, "LMGT3", "dry"))
        self.assertEqual(got["race"]["info_url"], "https://www.lmuschedule.com/daily-races/advanced")
        self.assertEqual(got["rules"]["minutes"], 60)
        self.assertEqual(got["sources"]["fuel_x"], "typed")
        self.assertEqual(got["plan"]["stop_laps"], [17])
        self.assertEqual(got["plan"]["tyres"], [[]])
        self.assertEqual(got["plan"]["start"]["fuel_ratio"], 0.92)
        self.assertNotIn("tyres", got["plan"]["start"])                # numbers only
        self.assertEqual(got["plan"]["fig"]["corners"], [2.6, 3.0, 1.4, 1.6])

    def test_not_a_plan(self):
        bad_plans = [None, [], "x", plan(name=""), plan(name="!!!"), plan(rules={"tyre_sets": 3}),
                     plan(rules={"minutes": 0}), plan(plan={"stop_laps": [17, 12]}), plan(plan={"stop_laps": [0]}),
                     plan(plan={"stop_laps": [True]}), plan(plan={"stop_laps": "17"}),
                     plan(plan={"stop_laps": [17], "tyres": [["FL", "FR", "RL"]]}),       # three tyres
                     plan(plan={"stop_laps": [17], "tyres": [["FL", "RR"]]}),             # a diagonal
                     plan(plan={"stop_laps": [17], "tyres": [["XX"]]})]
        for p in bad_plans:
            self.assertIsNone(savedplans.clean(p), p if not isinstance(p, dict) else p.get("plan"))

    def test_odd_fields_are_checked(self):
        got = savedplans.clean(plan(game="pc2", kind="snow", id="NOT-AN-ID", saved="yesterday",
                                    race={"from": "x", "type": "league", "tier": "pro", "start": "Saturday",
                                          "info_url": "https://evil.example/", "calendar_id": "<x>"},
                                    sources={"length": "a website"}, tyres=["Medium", 5, "<b>Soft</b>"]))
        self.assertEqual((got["game"], got["kind"], got["id"], got["saved"]), (None, "dry", None, None))
        self.assertEqual(got["race"], {"from": "offline", "series": None, "type": None, "tier": None, "start": None,
                                       "layout": None, "driver_swap": False, "info_url": None, "calendar_id": None})
        self.assertEqual(set(got["sources"].values()), {"typed"})
        self.assertEqual(got["tyres"], ["Medium", "bSoftb"])
        whole = savedplans.clean(plan(plan={"stop_laps": [10, 20], "tyres": [True, ["FR", "FL"]]}))
        self.assertEqual(whole["plan"]["tyres"], [["FL", "FR", "RL", "RR"], ["FL", "FR"]])
        short = savedplans.clean(plan(plan={"stop_laps": [10, 20], "tyres": [["RL"]]}))
        self.assertEqual(short["plan"]["tyres"], [["RL"], []])

    def test_the_wet_figures_kept_checked_or_none(self):
        self.assertIsNone(savedplans.clean(plan())["plan"]["wet_fig"])         # a plan from before: none
        wet = {"lap_s": 152.0, "fuel_per_lap": 2.6, "energy_per_lap": 2.9, "capacity_l": 110.0}
        got = savedplans.clean(plan(plan=dict(plan()["plan"], wet_fig=dict(wet, junk=5, wear_per_lap="x"))))
        self.assertEqual(got["plan"]["wet_fig"], wet)                       # the known figures only, numbers
        for bad in ("x", [], {}, {"lap_s": -1}, {"junk": 1}):
            self.assertIsNone(savedplans.clean(plan(plan=dict(plan()["plan"], wet_fig=bad)))["plan"]["wet_fig"], bad)
        made = savedplans.make("x", card={"stop_laps": [17], "tyres": [[]]}, rules={"minutes": 60}, wet_fig=wet)
        self.assertEqual(made["plan"]["wet_fig"], wet)
        self.assertIsNone(savedplans.make("x", card={"stop_laps": [17]}, rules={"minutes": 60})["plan"]["wet_fig"])

    def test_whether_the_fade_was_measured_and_the_two_tyre_time_kept_checked(self):
        # (raceday.plan_fig: so a saved plan's brief chooses and says its tyres as the dialog did.)
        got = savedplans.clean(plan())["plan"]["fig"]
        self.assertEqual((got["fade_measured"], got["tyres2_s"]), (False, None))    # a plan from before
        fig = dict(plan()["plan"]["fig"], fade_measured=True, tyres2_s=9.0)
        got = savedplans.clean(plan(plan=dict(plan()["plan"], fig=fig)))["plan"]["fig"]
        self.assertEqual((got["fade_measured"], got["tyres2_s"]), (True, 9.0))
        for bad in ({"fade_measured": "yes", "tyres2_s": "9"}, {"fade_measured": 1, "tyres2_s": 99.0},
                    {"tyres2_s": True}, {"tyres2_s": -3}):
            fig = dict(plan()["plan"]["fig"], **bad)
            got = savedplans.clean(plan(plan=dict(plan()["plan"], fig=fig)))["plan"]["fig"]
            self.assertEqual((got["fade_measured"], got["tyres2_s"]), (False, None), bad)

    def test_names_and_lines(self):
        self.assertEqual(savedplans.default_name("ELMS Super 60", "Spa", "A"), "ELMS Super 60 Spa - Plan A")
        self.assertEqual(savedplans.default_name("Spa 6 Hours", "Spa", "C"), "Spa 6 Hours - Plan C")
        self.assertEqual(savedplans.default_name("League round 3", None, None), "League round 3")
        self.assertEqual(savedplans.default_name(None, None, None), "Race plan")
        self.assertLessEqual(len(savedplans.default_name("x" * 200, "Spa", "B")), raceplan.NAME_MAX)
        self.assertTrue(savedplans.default_name("x" * 200, "Spa", "B").endswith(" - Plan B"))
        p = savedplans.clean(plan())
        self.assertEqual(savedplans.summary(p), "1 stop: box lap 17. Start 100%, ratio 0.92")
        two = savedplans.clean(plan(plan={"stop_laps": [9, 18], "start": {"fuel_l": 60.0}}))
        self.assertEqual(savedplans.summary(two), "2 stops: box laps 9, 18. Start 60 L")
        self.assertEqual(savedplans.summary(savedplans.clean(plan(plan={"stop_laps": []}))), "No stop.")


class MakeTests(unittest.TestCase):
    """A plan of the Race Day Brief's sums, for a calendar race and for an offline one."""

    def test_from_a_calendar_race(self):
        sched = schedule.parse(json.loads(FIXTURE.read_text(encoding="ascii")))
        now = datetime(2026, 12, 22, 9, 15, tzinfo=timezone.utc)
        race = schedule.upcoming(sched, track=SPA, cls="LMGT3", now=now)[1]           # LMGT3 Sprint Cup
        rr = schedule.race_rules(race, entry(), tyre_sets=2)
        plans = raceday.plan_race(entry(), rr["rules"])
        self.assertTrue(plans["ok"], plans["why"])
        card = plans["plans"][0]
        name = savedplans.default_name(race["name"], race["track"], card["letter"])
        got = savedplans.make(name, card=card, race=race, rules=rr["rules"], sources=rr["sources"],
                              entry=entry(), fig=plans["fig"])
        self.assertEqual(got["name"], "LMGT3 Sprint Cup Spa - Plan A")
        self.assertEqual(got["race"], {"from": "calendar", "series": "LMGT3 Sprint Cup", "type": "daily",
                                       "tier": "advanced", "start": race["next"][0], "layout": "endurance",
                                       "driver_swap": False,
                                       "info_url": "https://www.lmuschedule.com/daily-races/advanced",
                                       "calendar_id": race["id"]})
        self.assertEqual(got["rules"], rr["rules"])
        self.assertEqual(got["sources"], rr["sources"])
        self.assertEqual((got["track"], got["car"], got["cls"], got["kind"], got["tyre_name"], got["tyres"]),
                         (SPA, "McLaren 720S GT3", "LMGT3", "dry", "Medium", ["Medium", "Wet"]))
        self.assertEqual(got["plan"]["stop_laps"], card["stop_laps"])
        self.assertEqual(got["plan"]["tyres"], [list(c) for c in card["tyres"]])
        self.assertEqual(got["plan"]["start"]["energy_pct"], card["start"]["energy_pct"])
        self.assertEqual(got["plan"]["letter"], "A")
        # What is kept is enough to work the plan out again, as checked.
        again = raceday.check(entry(), got["rules"], stop_laps=got["plan"]["stop_laps"], tyres=got["plan"]["tyres"])
        self.assertEqual(again["ok"], card["ok"])
        self.assertEqual(again["start"]["energy_pct"], got["plan"]["start"]["energy_pct"])
        self.assertEqual([s["fuel_l"] for s in again["stops"]], [s["fuel_l"] for s in card["stops"]])
        held = raceday.check(entry(), got["rules"], stop_laps=got["plan"]["stop_laps"], tyres=got["plan"]["tyres"],
                             start_energy_pct=got["plan"]["start"]["energy_pct"])
        self.assertEqual(held["ok"], card["ok"], held["reasons"])

    def test_a_plan_with_no_stop_works_again_with_its_start_held(self):
        rules = raceday.rules({"minutes": 30, "tyre_sets": 2})
        card = raceday.plan_race(entry(), rules)["plans"][0]
        self.assertEqual(card["stop_laps"], [])
        got = savedplans.make("Sprint - Plan A", card=card, rules=rules, entry=entry())
        held = raceday.check(entry(), got["rules"], stop_laps=got["plan"]["stop_laps"], tyres=got["plan"]["tyres"],
                             start_energy_pct=got["plan"]["start"]["energy_pct"])
        self.assertTrue(held["ok"], held["reasons"])
        self.assertEqual(held["start"]["energy_pct"], got["plan"]["start"]["energy_pct"])

    def test_from_an_offline_race(self):
        rows = raceday.practice_rows([entry()])
        race, errors = schedule.offline_race({"name": "League round 3", "track": SPA, "car": "McLaren 720S GT3",
                                              "laps": "26", "tyre_sets": "", "dry_tyre": "Medium", "wets": True},
                                             rows)
        self.assertEqual(errors, [])
        plans = raceday.plan_race(entry(), race["rules"])
        got = savedplans.make("League round 3 - Plan B", card=plans["plans"][1], race=race, entry=rows[0],
                              fig=plans["fig"])
        self.assertEqual(got["race"]["from"], "offline")
        self.assertEqual(got["race"]["series"], "League round 3")
        self.assertIsNone(got["race"]["info_url"])
        self.assertEqual(got["rules"]["laps"], 26)
        self.assertEqual(set(got["sources"].values()), {"typed"})
        self.assertEqual(got["plan"]["letter"], "B")
        self.assertIsNone(savedplans.make("", card=plans["plans"][0], race=race))


class SaveTests(Folder):
    def test_many_named_plans(self):
        a, words = savedplans.save(self.dir, plan(), saved="2026-12-22 09:00")
        self.assertEqual(words, "Saved: ELMS Super 60 Spa - Plan A.")
        self.assertRegex(a["id"], r"^[0-9a-f]{12}$")
        b, _ = savedplans.save(self.dir, plan(name="Spa sprint - Plan C"), saved="2026-12-22 10:00")
        c, _ = savedplans.save(self.dir, plan(name="League round 3", track="Sebring"), saved="2026-12-21 10:00")
        got, was = savedplans.read(self.dir)
        self.assertEqual(was, "ok")
        self.assertEqual([p["name"] for p in got], ["Spa sprint - Plan C", "ELMS Super 60 Spa - Plan A",
                                                     "League round 3"])            # newest saved first
        self.assertEqual(len({a["id"], b["id"], c["id"]}), 3)
        self.assertEqual(savedplans.get(self.dir, b["id"])["name"], "Spa sprint - Plan C")
        self.assertIsNone(savedplans.get(self.dir, "000000000000"))
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), [savedplans.FILE_NAME])   # no tmp, no lock left
        self.assertEqual(self.raw()["v"], savedplans.FILE_VERSION)
        self.assertNotIn(b"\n", self.file.read_bytes())

    def test_save_again_and_under_a_new_name(self):
        a, _ = savedplans.save(self.dir, plan(), saved="2026-12-22 09:00")
        changed = dict(a, plan=dict(a["plan"], stop_laps=[16]))
        again, _ = savedplans.save(self.dir, changed, saved="2026-12-22 09:30")
        self.assertEqual(again["id"], a["id"])
        got = savedplans.read(self.dir)[0]
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["plan"]["stop_laps"], [16])
        copy = dict(changed, id=None, name="ELMS Super 60 Spa - my copy")
        new, _ = savedplans.save(self.dir, copy)
        self.assertNotEqual(new["id"], a["id"])
        self.assertEqual(len(savedplans.read(self.dir)[0]), 2)

    def test_a_name_taken(self):
        savedplans.save(self.dir, plan())
        got, words = savedplans.save(self.dir, plan(plan={"stop_laps": [12]}, name="elms super 60 spa - plan a"))
        self.assertIsNone(got)
        self.assertEqual(words, "There is a saved plan called elms super 60 spa - plan a already: "
                                "give this one another name.")
        got, _ = savedplans.save(self.dir, plan(plan={"stop_laps": [12]}), overwrite=True)
        self.assertEqual([p["plan"]["stop_laps"] for p in savedplans.read(self.dir)[0]], [[12]])

    def test_delete(self):
        a, _ = savedplans.save(self.dir, plan())
        b, _ = savedplans.save(self.dir, plan(name="Other"))
        self.assertEqual(savedplans.delete(self.dir, a["id"]), (True, "Deleted."))
        self.assertEqual([p["id"] for p in savedplans.read(self.dir)[0]], [b["id"]])
        self.assertEqual(savedplans.delete(self.dir, a["id"]), (True, "That plan was not there."))
        self.assertEqual(savedplans.delete(self.dir, "../x"), (False, "No such saved plan."))

    def test_not_a_plan_is_not_saved(self):
        got, words = savedplans.save(self.dir, plan(rules={}))
        self.assertIsNone(got)
        self.assertIn("cannot be saved", words)
        self.assertFalse(self.file.exists())

    def test_no_file(self):
        self.assertEqual(savedplans.read(self.dir), ([], "none"))
        self.assertEqual(savedplans.read(None), ([], "none"))
        self.assertEqual(savedplans.STATUS_WORDS["none"], "No saved plans yet.")

    def test_too_many(self):
        with mock.patch.object(savedplans, "MAX_PLANS", 2):
            savedplans.save(self.dir, plan(name="One"))
            savedplans.save(self.dir, plan(name="Two"))
            got, words = savedplans.save(self.dir, plan(name="Three"))
        self.assertIsNone(got)
        self.assertEqual(words, "There are 2 saved plans: delete some first.")


class NeverWrittenOverTests(Folder):
    def check_left(self, raw: bytes, was: str):
        self.file.write_bytes(raw)
        self.assertEqual(savedplans.read(self.dir), ([], was))
        got, words = savedplans.save(self.dir, plan())
        self.assertIsNone(got)
        self.assertEqual(words, savedplans.STATUS_WORDS[was])
        self.assertEqual(savedplans.delete(self.dir, "0123456789ab")[0], False)
        self.assertEqual(self.file.read_bytes(), raw)                    # never written over
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), [savedplans.FILE_NAME])

    def test_damaged(self):
        for raw in (b"", b"{", b"[]", b'{"v": "1", "plans": []}', b'{"v": 1, "plans": {}}', b'{"v": 0, "plans": []}',
                    b"\xff\xfe\x00", b"[" * 100000 + b"]" * 100000):
            with self.subTest(raw=raw[:20]):
                self.check_left(raw, "damaged")

    def test_newer(self):
        raw = json.dumps({"v": savedplans.FILE_VERSION + 1, "plans": [plan()], "more": 1}).encode()
        self.check_left(raw, "newer")
        self.assertEqual(savedplans.put_aside(self.dir), (False, savedplans.STATUS_WORDS["newer"]))
        self.assertEqual(self.file.read_bytes(), raw)

    def test_too_big(self):
        with mock.patch.object(savedplans, "MAX_BYTES", 200):
            self.check_left(json.dumps({"v": 1, "plans": [plan()]}).encode(), "toobig")

    def test_a_save_that_would_be_too_big(self):
        savedplans.save(self.dir, plan())
        before = self.file.read_bytes()
        with mock.patch.object(savedplans, "MAX_BYTES", len(before) + 50):
            got, words = savedplans.save(self.dir, plan(name="Another"))
        self.assertIsNone(got)
        self.assertEqual(words, "The saved plans could not be written to the disk.")
        self.assertEqual(self.file.read_bytes(), before)

    def test_put_aside_when_asked(self):
        self.file.write_bytes(b"{damaged")
        self.assertEqual(savedplans.put_aside(self.dir),
                         (True, "The damaged file was put aside as race-plans.bad.json. New plans can be saved now."))
        self.assertEqual((self.dir / savedplans.BAD_NAME).read_bytes(), b"{damaged")
        self.file.write_bytes(b"{damaged again")
        ok, words = savedplans.put_aside(self.dir)
        self.assertTrue(ok)
        self.assertIn("race-plans.bad-2.json", words)
        self.assertEqual((self.dir / savedplans.BAD_NAME).read_bytes(), b"{damaged")   # the first never written over
        self.assertEqual((self.dir / "race-plans.bad-2.json").read_bytes(), b"{damaged again")
        self.assertTrue(savedplans.save(self.dir, plan())[0])
        self.assertEqual(savedplans.put_aside(self.dir), (False, "Only a damaged saved plans file is put aside."))
        self.assertEqual(len(savedplans.read(self.dir)[0]), 1)

    def test_a_plan_this_version_cannot_read_is_kept(self):
        future = {"id": "abcdefabcdef", "name": "From a newer app", "plan": {"stop_laps": "a new form"}, "x": [1]}
        self.file.write_text(json.dumps({"v": 1, "plans": [future, "junk", 7]}), encoding="ascii")
        self.assertEqual(savedplans.read(self.dir), ([], "ok"))         # not listed
        a, _ = savedplans.save(self.dir, plan())
        kept = self.raw()["plans"]
        self.assertEqual(kept[:3], [future, "junk", 7])                  # kept as it was
        self.assertEqual(kept[3]["id"], a["id"])
        self.assertEqual(savedplans.delete(self.dir, a["id"])[0], True)
        self.assertEqual(self.raw()["plans"], [future, "junk", 7])
        # A name only the unreadable plan has is still taken: it is never dropped for a clash.
        got, words = savedplans.save(self.dir, plan(name="From a newer app"))
        self.assertIsNone(got)
        self.assertIn("already", words)
        # Not even when the driver says to save over it.
        got, words = savedplans.save(self.dir, plan(name="from a newer app"), overwrite=True)
        self.assertIsNone(got)
        self.assertEqual(words, "There is a saved plan called from a newer app from a newer version of the app: "
                                "give this one another name.")
        self.assertEqual(self.raw()["plans"], [future, "junk", 7])


class SharedTests(Folder):
    """The start window and the race engineer are two programs: the lock is held across them."""

    def test_a_held_lock_waits_then_says_busy(self):
        lock = self.dir / savedplans.LOCK_NAME
        lock.write_text("123", encoding="ascii")
        with mock.patch.object(savedplans, "LOCK_WAIT_S", 0.1):
            got, words = savedplans.save(self.dir, plan())
        self.assertIsNone(got)
        self.assertEqual(words, savedplans.BUSY_WORDS)
        self.assertFalse(self.file.exists())
        self.assertTrue(lock.exists())                                 # another program's: left alone
        old = time.time() - savedplans.LOCK_STALE_S - 5
        os.utime(lock, (old, old))                                     # left by a program that stopped
        got, words = savedplans.save(self.dir, plan())
        self.assertTrue(got)
        self.assertFalse(lock.exists())

    def test_reading_takes_no_lock(self):
        savedplans.save(self.dir, plan())
        (self.dir / savedplans.LOCK_NAME).write_text("1", encoding="ascii")
        self.assertEqual(len(savedplans.read(self.dir)[0]), 1)

    def test_two_programs_saving_at_once(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); from race_engineer import savedplans; "
                "from tests.test_savedplans import plan\n"
                "for i in range(12):\n"
                "    got, words = savedplans.save(sys.argv[2], plan(name=f'{sys.argv[3]} {i}'))\n"
                "    assert got, words\n")
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        procs = [subprocess.Popen([sys.executable, "-I", "-c", code, str(ROOT), str(self.dir), who], env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) for who in ("Window", "Server")]
        for i in range(12):                                            # and this one, from threads of its own
            self.assertTrue(savedplans.save(self.dir, plan(name=f"Here {i}"))[0])
        for p in procs:
            out, err = p.communicate(timeout=120)
            self.assertEqual(p.returncode, 0, err.decode(errors="replace"))
        names = sorted(p["name"] for p in savedplans.read(self.dir)[0])
        self.assertEqual(len(names), 36)
        self.assertEqual(names, sorted([f"{w} {i}" for w in ("Window", "Server", "Here") for i in range(12)]))
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), [savedplans.FILE_NAME])


class MatchingTests(unittest.TestCase):
    def test_this_game_track_and_class(self):
        plans = [savedplans.clean(plan(name="A")), savedplans.clean(plan(name="B", cls="Hypercar")),
                 savedplans.clean(plan(name="C", track="Sebring")), savedplans.clean(plan(name="D", game="iracing"))]
        got = savedplans.matching(plans, game="lmu", track="Circuit de Spa Francorchamps", cls="GT3")
        self.assertEqual([p["name"] for p in got], ["A"])
        self.assertEqual([p["name"] for p in savedplans.matching(plans)], ["A", "B", "C", "D"])
        self.assertEqual(savedplans.matching(None), [])


if __name__ == "__main__":
    unittest.main()
