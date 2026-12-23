"""The pace, sector time and consistency keys (keys.py "pace", "sectors", "consistency"; radio.py
pace_report, sectors_report, consistency_report; server.py App.key_action, POST /api/key), and the
lap log's "invalid" mark (engineer.py) they leave out. Each answer is worked out at the press from
the latest update, never from old figures. No real keyboard is watched and nothing is played (the
voice is off, its say() replaced)."""
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from dataclasses import replace
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer import keys, voice  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.radio import (Radio, _off_words, consistency_report, key_clean, pace_report,  # noqa: E402
                                 sectors_report)
from race_engineer.server import App, make_handler  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402
from race_engineer.strategist import Strategist  # noqa: E402


def lap(n, t, s=None, **kw):
    """A lap log row: lap n in t seconds, clean unless said, sectors s."""
    row = {"lap": n, "lap_time_s": t, "clean": True, "pitted": False, "sectors_s": s}
    row.update(kw)
    return row


# Lap 1 is the opening lap (not clean); laps 2 to 6 are clean.
LOG = [lap(1, 115.0, [33.0, 40.0, 42.0], clean=False),
       lap(2, 109.6, [31.5, 38.2, 39.9]), lap(3, 109.9, [31.6, 38.5, 39.8]),
       lap(4, 108.9, [31.2, 38.0, 39.7]), lap(5, 109.5, [31.4, 38.3, 39.8]),
       lap(6, 109.3, [31.4, 38.1, 39.8])]
QUICKER = [{"lap_time_s": 109.0, "sectors_s": [31.3, 37.8, 39.9]}] * 5     # the car ahead's laps


class PaceWordsTests(unittest.TestCase):
    def test_normal(self):
        words, figs = pace_report(LOG)
        self.assertEqual(words, "Last lap 1:49.3. Last five average 1:49.4. Best 1:48.9.")
        self.assertEqual((figs["lap"], figs["lap_time_s"], figs["average_laps"], figs["best_s"]), (6, 109.3, 5, 108.9))
        self.assertAlmostEqual(figs["average_s"], 109.44)

    def test_against_the_car_ahead(self):
        ahead = {"number": "12", "id": 3}
        words, figs = pace_report(LOG, ahead=ahead, ahead_laps=QUICKER, race=True)
        self.assertEqual(words, "Last lap 1:49.3. Last five average 1:49.4. Best 1:48.9. "
                                "Car #12 ahead is 5 tenths a lap quicker this stint, most in sector 2, 4 tenths.")
        self.assertEqual(figs["ahead"], {"number": "12", "diff_s": 0.5})
        slower = [dict(x, lap_time_s=110.0) for x in QUICKER]
        self.assertTrue(pace_report(LOG, ahead=ahead, ahead_laps=slower, race=True)[0].endswith(
            "You are 5 tenths a lap quicker than car #12 ahead this stint."))
        same = [dict(x, lap_time_s=109.4) for x in QUICKER]
        self.assertTrue(pace_report(LOG, ahead=ahead, ahead_laps=same, race=True)[0].endswith(
            "Car #12 ahead, same pace this stint."))
        # Only this stint's laps count (from 3), only in a race, never in the pit lane.
        self.assertNotIn("Car #12", pace_report(LOG, stint_from=5, ahead=ahead, ahead_laps=QUICKER, race=True)[0])
        self.assertNotIn("Car #12", pace_report(LOG, ahead=ahead, ahead_laps=QUICKER, race=False)[0])
        self.assertNotIn("Car #12", pace_report(LOG, ahead=ahead, ahead_laps=QUICKER[:2], race=True)[0])
        words = pace_report(LOG, ahead=ahead, ahead_laps=QUICKER, race=True, in_pit=True)[0]
        self.assertEqual(words, "Last lap 1:49.3. Last five average 1:49.4. Best 1:48.9.")

    def test_best_lap(self):
        words, figs = pace_report(LOG + [lap(7, 108.5)])
        self.assertEqual(words, "Last lap 1:48.5, best lap. Last five average 1:49.2.")
        self.assertEqual(figs["best_s"], 108.5)
        # From the second clean lap: quicker than the only other one is the best this session.
        words, figs = pace_report(LOG[:2] + [lap(3, 109.0)])
        self.assertEqual(words, "Last lap 1:49.0, best lap.")
        self.assertEqual(figs["best_s"], 109.0)
        # The first clean lap is the only one: nothing to beat, nothing more to say.
        self.assertEqual(pace_report(LOG[:2])[0], "Last lap 1:49.6.")

    def test_no_laps_and_under_three(self):
        self.assertEqual(pace_report([])[0], "No lap time yet.")
        self.assertEqual(pace_report(LOG[:1])[0], "Last lap 1:55.0, not counted.")
        self.assertEqual(pace_report(LOG[:3])[0], "Last lap 1:49.9. Best 1:49.6.")     # 2 clean laps: no average
        self.assertEqual(pace_report(LOG[:4])[0], "Last lap 1:48.9, best lap. Last three average 1:49.5.")
        self.assertEqual(pace_report([lap(1, None, clean=False)])[0], "Last lap time not known.")

    def test_laps_that_do_not_count(self):
        pit = pace_report(LOG + [lap(7, 135.0, pitted=True, clean=False)])[0]
        self.assertEqual(pit, "Last lap 2:15.0, through the pits. Last five average 1:49.4. Best 1:48.9.")
        bad = pace_report(LOG + [lap(7, 108.0, invalid=True)])[0]
        self.assertEqual(bad, "Last lap 1:48.0, invalid. Last five average 1:49.4. Best 1:48.9.")
        yellow = pace_report(LOG + [lap(7, 140.0, clean=False)])[0]
        self.assertEqual(yellow, "Last lap 2:20.0, not counted. Last five average 1:49.4. Best 1:48.9.")

    def test_clean_laps(self):
        self.assertTrue(key_clean(lap(2, 109.0)))
        for row in (lap(2, 109.0, clean=False), lap(2, 109.0, pitted=True), lap(2, 109.0, invalid=True),
                    lap(2, None)):
            self.assertFalse(key_clean(row), row)


class SectorWordsTests(unittest.TestCase):
    def test_normal(self):
        words, figs = sectors_report(LOG)
        self.assertEqual(words, "Last lap sector 1 31.4, 2 tenths off best. Sector 2 38.1, 1 tenth off. "
                                "Sector 3 39.8, 1 tenth off. Ideal lap 1:48.9.")
        self.assertEqual(figs, {"lap": 6, "sectors_s": [31.4, 38.1, 39.8], "best_s": [31.2, 38.0, 39.7],
                                "ideal_s": 108.9})

    def test_bests_of_clean_laps_only(self):
        # Quicker sectors on the opening lap, a pit lap and an invalid lap are not the bests.
        log = ([lap(1, 115.0, [30.0, 40.0, 42.0], clean=False)] + LOG[1:4]
               + [lap(5, 135.0, [31.0, 37.5, 66.0], pitted=True, clean=False),
                  lap(6, 108.0, [31.0, 37.6, 39.4], invalid=True),
                  lap(7, 109.3, [31.4, 38.1, 39.8])])
        words, figs = sectors_report(log)
        self.assertEqual(words, "Last lap sector 1 31.4, 2 tenths off best. Sector 2 38.1, 1 tenth off. "
                                "Sector 3 39.8, 1 tenth off. Ideal lap 1:48.9.")
        self.assertEqual(figs["best_s"], [31.2, 38.0, 39.7])

    def test_best_and_hundredths(self):
        log = LOG + [lap(7, 108.86, [31.2, 38.04, 39.62])]
        self.assertEqual(sectors_report(log)[0],
                         "Last lap sector 1 31.2, best. Sector 2 38.0, 4 hundredths off best. "
                         "Sector 3 39.6, best. Ideal lap 1:48.8.")
        # 7 hundredths is said in hundredths; from 0.095 it is a tenth.
        log = LOG + [lap(7, 109.07, [31.27, 38.096, 39.7])]
        self.assertEqual(sectors_report(log)[0],
                         "Last lap sector 1 31.3, 7 hundredths off best. Sector 2 38.1, 1 tenth off. "
                         "Sector 3 39.7, best. Ideal lap 1:48.9.")
        self.assertEqual([_off_words(x) for x in (0.004, 0.02, 0.07, 0.094, 0.096, 0.14, 1.06)],
                         ["1 hundredth", "2 hundredths", "7 hundredths", "9 hundredths", "1 tenth", "1 tenth",
                          "1.1 seconds"])

    def test_the_lap_before_after_a_stop(self):
        # The last lap through the pits: the lap before, by its number.
        log = LOG + [lap(7, 135.0, [31.1, 37.9, 66.0], pitted=True, clean=False)]
        words, figs = sectors_report(log)
        self.assertTrue(words.startswith("Lap 6 sector 1 31.4, 2 tenths off best."), words)
        self.assertNotIn("1:06", words)
        self.assertEqual(figs["lap"], 6)

    def test_never_an_older_lap(self):
        # In-lap and out-lap: the last clean lap is two back, and its sectors are not said.
        log = LOG + [lap(7, 135.0, [31.1, 37.9, 66.0], pitted=True, clean=False),
                     lap(8, 128.0, [40.0, 38.0, 39.9], pitted=True, clean=False)]
        self.assertEqual(sectors_report(log), ("No clean lap since lap 6.", {"sectors": None, "lap": 6}))

    def test_last_lap_without_sectors(self):
        # The lap log has no sectors for a lap whose sectors did not add up: never an older lap's.
        self.assertEqual(sectors_report(LOG + [lap(7, 109.0)])[0], "Sector times not known for the last lap.")
        long_run = LOG[:2] + [lap(n, 109.6) for n in range(3, 40)]
        self.assertEqual(sectors_report(long_run)[0], "Sector times not known for the last lap.")
        log = LOG + [lap(7, 109.0), lap(8, 135.0, [31.1, 37.9, 66.0], pitted=True, clean=False)]
        self.assertEqual(sectors_report(log)[0], "Sector times not known for lap 7.")

    def test_long_sectors(self):
        log = [lap(1, 230.0, clean=False), lap(2, 228.0, [62.4, 95.0, 70.6])]
        self.assertEqual(sectors_report(log)[0], "Last lap sector 1 1:02.4, best. Sector 2 1:35.0, best. "
                                                 "Sector 3 1:10.6, best. Ideal lap 3:48.0.")

    def test_no_laps_no_sectors_no_clean_lap(self):
        self.assertEqual(sectors_report([])[0], "No sector times yet.")
        self.assertEqual(sectors_report([lap(1, 110.0), lap(2, 109.0)])[0], "Sector times not known.")
        self.assertEqual(sectors_report([lap(1, 110.0, [1.0, 2.0])])[0], "Sector times not known.")
        self.assertEqual(sectors_report(LOG[:1])[0], "No clean lap yet.")
        self.assertEqual(sectors_report([lap(1, 110.0, [31.0, 38.0, 41.0], invalid=True)])[0], "No clean lap yet.")


class ConsistencyWordsTests(unittest.TestCase):
    def test_normal(self):
        words, figs = consistency_report(LOG)
        self.assertEqual(words, "Last five laps within 1 second. Sector 2 varies most, 5 tenths.")
        self.assertEqual((figs["laps"], figs["spread_s"], figs["sector"]), ([2, 3, 4, 5, 6], 1.0, 2))
        tight = [lap(n, 109.0 + n / 100, [31.4, 38.0 + n / 100, 39.6]) for n in range(2, 6)]
        self.assertEqual(consistency_report(tight)[0], "Last four laps within a tenth. Sectors all within a tenth.")
        # Rounded to the tenth: a sector spread of 7 hundredths is a tenth, not "all within a tenth".
        near = [lap(n, 109.0 + d, [31.4, 38.0 + d, 39.6]) for n, d in ((2, 0.0), (3, 0.07), (4, 0.03))]
        self.assertEqual(consistency_report(near)[0], "Last three laps within 1 tenth. Sector 2 varies most, 1 tenth.")

    def test_a_sector_spread_beyond_the_lap_spread(self):
        # One sector made up in another: the sector spreads more than the lap, said without "between laps".
        log = [lap(2, 109.0, [31.0, 38.4, 39.6]), lap(3, 109.2, [31.4, 38.2, 39.6]),
               lap(4, 109.1, [31.0, 38.5, 39.6])]
        words, figs = consistency_report(log)
        self.assertEqual(words, "Last three laps within 2 tenths. Sector 1 varies most, 4 tenths.")
        self.assertEqual(figs["sector"], 1)

    def test_three_laps_and_fewer(self):
        self.assertEqual(consistency_report(LOG[:4])[0],
                         "Last three laps within 1 second. Sector 2 varies most, 5 tenths.")
        self.assertEqual(consistency_report(LOG[:3]), ("Not enough clean laps yet.", {"laps": 2}))
        self.assertEqual(consistency_report([])[0], "Not enough clean laps yet.")

    def test_only_clean_laps(self):
        log = LOG + [lap(7, 135.0, [31.0, 38.0, 66.0], pitted=True, clean=False),
                     lap(8, 100.0, [28.0, 35.0, 37.0], invalid=True)]
        self.assertEqual(consistency_report(log)[1]["laps"], [2, 3, 4, 5, 6])
        # Clean laps more than 12 laps back are not "the last five".
        old = LOG + [lap(n, 140.0, clean=False) for n in range(7, 17)]
        self.assertEqual(consistency_report(old)[0], "Not enough clean laps yet.")

    def test_no_sectors(self):
        log = [lap(n, 109.0 + n / 10) for n in range(2, 7)]
        self.assertEqual(consistency_report(log)[0], "Last five laps within 4 tenths.")


class LapReportTests(unittest.TestCase):
    """Radio.lap_report: the race and the pit lane from the state of the update, the car ahead from
    the state's cars and the radio's own record of their laps."""

    def state(self, race=True, in_pit=False):
        cars = [{"id": 1, "number": "5", "cls": "GT3", "class_place": 3},
                {"id": 3, "number": "12", "cls": "GT3", "class_place": 2},
                {"id": 4, "number": "40", "cls": "LMP2", "class_place": 2}]
        return {"session": {"race": race}, "player": {"id": 1, "in_pit": in_pit}, "cars": cars}

    def radio(self):
        r = Radio()
        for n, x in enumerate(QUICKER, start=2):
            r.rival_laps.put(3, x["lap_time_s"], lap=n, sectors_s=x.get("sectors_s"))
            r.rival_laps.put(4, 100.0, lap=n, sectors_s=x.get("sectors_s"))
        return r

    def test_the_car_ahead_in_a_race(self):
        words, figs = self.radio().lap_report("pace", self.state(), LOG)
        self.assertEqual(words, "Last lap 1:49.3. Last five average 1:49.4. Best 1:48.9. "
                                "Car #12 ahead is 5 tenths a lap quicker this stint, most in sector 2, 4 tenths.")
        self.assertEqual(figs["ahead"], {"number": "12", "diff_s": 0.5})

    def test_not_in_the_pit_lane_nor_out_of_a_race(self):
        for st in (self.state(in_pit=True), self.state(race=False)):
            words, figs = self.radio().lap_report("pace", st, LOG)
            self.assertEqual(words, "Last lap 1:49.3. Last five average 1:49.4. Best 1:48.9.")
            self.assertNotIn("ahead", figs)

    def test_this_stint_only(self):
        r = self.radio()
        r._stint_start_lap = 5                       # two clean laps this stint: too few
        self.assertNotIn("Car #", r.lap_report("pace", self.state(), LOG)[0])

    def test_leading_the_class(self):
        st = self.state()
        st["cars"][0]["class_place"] = 1
        self.assertNotIn("Car #", self.radio().lap_report("pace", st, LOG)[0])

    def test_sectors_and_consistency(self):
        r = self.radio()
        self.assertEqual(r.lap_report("sectors", self.state(), LOG), sectors_report(LOG))
        self.assertEqual(r.lap_report("consistency", self.state(), LOG), consistency_report(LOG))


class InvalidLapTests(unittest.TestCase):
    """The game's lap-invalid flag set during a lap marks that lap in the lap log; a flag carried over
    the line belongs to the lap before."""

    def test_the_flag_marks_its_own_lap(self):
        sim = Simulator(race_minutes=20, seed=3)
        eng = Engineer(log_dir=None)
        while not sim.finished and len(eng.lap_log) < 7:
            sim.step(0.25)
            snap = sim.snapshot()
            me = next(c for c in snap.cars if c.id == snap.player_id)
            # In the middle of lap 3, and from 0.95 of lap 5 to 0.05 of lap 6 (over the line).
            flag = (me.laps == 2 and 0.4 < me.lap_frac < 0.6) or (me.laps == 4 and me.lap_frac > 0.95) \
                or (me.laps == 5 and me.lap_frac < 0.05)
            eng.update(replace(snap, extra={**snap.extra, "lap_invalid": flag}))
        marked = {e["lap"] for e in eng.lap_log if e.get("invalid")}
        self.assertEqual(marked, {3, 5}, [(e["lap"], e.get("invalid")) for e in eng.lap_log])


def step(app):
    """One update as App.run_forever makes it (the engineer, then the radio): its state."""
    snap = app.source.poll()
    st = app.engineer.update(snap)
    app.radio.note_laps(snap)
    app.radio.update(snap, st, app.engineer.lap_log)
    return st


class AppLapKeyTests(unittest.TestCase):
    ACTIONS = ("pace", "sectors", "consistency")

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.app = App(lambda: Simulator(race_minutes=30, speed=1000, seed=1), log_dir=d.name, use_claude=False,
                       strategist=Strategist(enabled=False), voice=False,
                       key_settings={"on": True, "game_only": True, "bind": dict(keys.DEFAULT_BIND)})
        self.addCleanup(self.app.radio_log.close)
        self.said = []
        self.app.speaker.say = lambda text, **kw: self.said.append((text, kw)) or True

    def run_laps(self, n):
        for _ in range(20000):
            st = step(self.app)
            if len(self.app.engineer.lap_log) >= n:
                return st
        self.fail("not enough laps")

    def expected(self, action, st):
        eng = self.app.engineer
        return self.app.radio.lap_report(action, st, list(eng.lap_log))

    def test_no_data_before_the_first_update(self):
        for action in self.ACTIONS:
            self.assertEqual(self.app.key_action(action), (False, "No data yet."))
        self.assertTrue(all(kw["tag"] == f"{a}_key" for (_, kw), a in zip(self.said, self.ACTIONS)))

    def test_no_lap_yet(self):
        step(self.app)
        self.assertEqual(self.app.key_action("pace"), (True, "No lap time yet."))
        self.assertEqual(self.app.key_action("sectors"), (True, "No sector times yet."))
        self.assertEqual(self.app.key_action("consistency"), (True, "Not enough clean laps yet."))

    def test_the_words_of_the_moment(self):
        st = self.run_laps(4)
        for action in self.ACTIONS:
            done, words = self.app.key_action(action)
            self.assertTrue(done)
            self.assertEqual(words, self.expected(action, st)[0])
        self.assertTrue(self.app.key_action("pace")[1].startswith("Last lap "))
        self.assertIn("Ideal lap", self.app.key_action("sectors")[1])
        self.assertTrue(self.app.key_action("consistency")[1].startswith("Last three laps within"))
        # A lap later the answer is that lap's: nothing is kept from the last press.
        before = self.app.key_action("pace")[1]
        st = self.run_laps(len(self.app.engineer.lap_log) + 1)
        words = self.app.key_action("pace")[1]
        self.assertEqual(words, self.expected("pace", st)[0])
        self.assertNotEqual(words, before)

    def test_the_level_and_the_figures_in_the_radio_log(self):
        st = self.run_laps(6)
        made = []
        real = self.app.radio_log.event
        self.app.radio_log.event = lambda kind, cid, **f: (made.append((kind, f)), real(kind, cid, **f))
        for action in self.ACTIONS:
            self.said.clear()
            before = time.time()
            self.app.key_action(action)
            text, kw = self.said[-1]
            self.assertEqual((kw["priority"], kw["urgent"], kw["stale_s"], kw["tag"]),
                             (voice.TRAFFIC, False, voice.LIVE_STALE_S, f"{action}_key"))
            self.assertGreaterEqual(kw["worded_at"], before)                # worded at the press
            words, figs = self.expected(action, st)
            self.assertEqual(text, words)
            self.assertEqual(made[-1][0], "made")
            self.assertEqual(made[-1][1]["figures"], figs)                  # the figures of that moment
            self.assertEqual(made[-1][1]["src"], "key")
        self.assertEqual(made[-3][1]["figures"]["lap"], self.app.engineer.lap_log[-1]["lap"])

    def test_old_figures_are_never_said(self):
        self.run_laps(5)
        self.app.engineer.car_seen_at -= 5.0                     # no update with the car for 5 s
        for action in self.ACTIONS:
            self.said.clear()
            self.assertEqual(self.app.key_action(action), (False, "No data yet."))
            self.assertIsNone(getattr(self.said[-1][0], "figures", "x"))
        step(self.app)
        self.app.waiting = "Waiting for the game"                # between sessions
        self.assertEqual(self.app.key_action("pace"), (False, "No data yet."))

    def test_in_the_pit_lane(self):
        st = self.run_laps(6)
        st["player"]["in_pit"] = True
        words = self.app.key_action("pace")[1]
        self.assertTrue(words.startswith("Last lap"), words)
        self.assertNotIn("Car #", words)                         # no stint pace in the pit lane
        self.assertIn("Ideal lap", self.app.key_action("sectors")[1])
        self.assertIn("laps within", self.app.key_action("consistency")[1])

    def test_sector_bests_from_the_clean_laps(self):
        # The session's fastest-sector bests (which also take sectors of laps that do not count) are
        # not the key's: its bests and ideal lap are the clean laps'.
        st = self.run_laps(5)
        eng = self.app.engineer
        eng.sectors.best = [1.0, 1.0, 1.0]
        words = self.app.key_action("sectors")[1]
        self.assertEqual(words, sectors_report(list(eng.lap_log))[0])
        self.assertEqual(words, self.expected("sectors", st)[0])
        self.assertNotIn("Ideal lap 3.0", words)
        clean = [e["sectors_s"] for e in eng.lap_log if key_clean(e) and e.get("sectors_s")]
        ideal = sum(min(s[k] for s in clean) for k in range(3))
        self.assertAlmostEqual(self.said[-1][0].figures["ideal_s"], round(ideal, 3))

    def test_no_sectors_from_the_game(self):
        self.run_laps(4)
        for e in self.app.engineer.lap_log:
            e["sectors_s"] = None
        self.app.engineer.sectors.best = [None, None, None]
        self.assertEqual(self.app.key_action("sectors"), (True, "Sector times not known."))
        self.assertNotIn("Sector", self.app.key_action("consistency")[1])

    def post(self, body, ip="127.0.0.1", origin=None):
        data = json.dumps(body).encode()
        headers = {"Content-Length": str(len(data)), "Content-Type": "application/json"}
        if origin:
            headers["Origin"] = origin
        return self.app.key_post(ip, headers, io.BytesIO(data).read, 8765)

    def test_api_key(self):
        self.run_laps(4)
        for action in self.ACTIONS:
            status, reply = self.post({"action": action})
            self.assertEqual(status, 200)
            self.assertEqual((reply["ok"], reply["done"]), (True, True))
            self.assertTrue(reply["said"])
            self.assertEqual(self.post({"action": action}, ip="192.168.1.50")[0], 403)
            self.assertEqual(self.post({"action": action}, origin="http://evil.example")[0], 403)
        status, reply = self.post({"action": "nope"})
        self.assertEqual(status, 400)
        for action in self.ACTIONS:
            self.assertIn(action, reply["error"])

    def test_api_key_over_http(self):
        self.run_laps(4)
        first, _, last = os.environ.get("RACE_ENGINEER_TEST_PORTS", "8780-8789").partition("-")
        port = None
        for p in range(int(first), int(last or first) + 1):
            with socket.socket() as probe:
                try:
                    probe.bind(("127.0.0.1", p))
                except OSError:
                    continue
            port = p
            break
        if port is None:
            self.skipTest("no free test port")
        httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(self.app))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        for action in self.ACTIONS:
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/key", data=json.dumps({"action": action}).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=10) as r:
                reply = json.loads(r.read())
            self.assertEqual((reply["ok"], reply["done"]), (True, True), reply)
            self.assertEqual(reply["said"], self.said[-1][0])


if __name__ == "__main__":
    unittest.main()
