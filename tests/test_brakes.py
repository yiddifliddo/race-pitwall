"""Brake temperatures (race_engineer/brakes.py): Le Mans Ultimate's mBrakeTemp in kelvin read as C,
each lap judged whole against the class's lines (CrewChief's brake types), Bernie's warning at the
line when a brake is cooking or stone cold, and the figures Main shows beside the tyres."""
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import brakes, lmu_source  # noqa: E402
from race_engineer.model import CarSnap, Snapshot  # noqa: E402
from race_engineer.radio import HELD_ORDER, RELEASE_STATE, Radio  # noqa: E402
from race_engineer.radiolog import RadioLog  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402

WEB = ROOT / "race_engineer" / "web"
OK = [520.0, 540.0, 410.0, 420.0]


def car(frac, laps, cls="LMGT3", speed=200.0, in_pit=False):
    return CarSnap(id=1, number="1", driver="", cls=cls, place=1, laps=laps, lap_frac=frac % 1.0, x=0.0, y=0.0,
                   speed_kph=speed, in_pit=in_pit)


def snap(t, c, brake_temps=None, **extra):
    return Snapshot(elapsed_s=t, time_left_s=3600, flag="green", yellow_sectors=[False] * 3, cars=[c], player_id=1,
                    fuel_l=50, fuel_capacity_l=100, energy_pct=None, track_name="Test", track_length_m=5000.0,
                    tyre_tread_pct=[90] * 4, tyre_compound="Medium", weather=None,
                    extra=dict(extra, brake_temps_c=brake_temps))


def state(t, in_car=None):
    s = {"session": {"elapsed_s": t, "race": True, "finished": False},
         "player": {"id": 1, "lap": 6, "laps_done": 5, "place": 1, "class_place": 1, "in_pit": False, "finished": False},
         "tyres": {"tread_pct": [90] * 4}, "rivals": {}, "cars": []}
    if in_car is not None:
        s["session"]["in_car"] = in_car
    return s


def drive(laps, cls="LMGT3", pit_lap=None, speed=200.0, n=60, away_lap=None, radio=None):
    """Laps of `n` updates a second apart, each lap's brakes from `laps` (four temperatures, None, or a
    function of the update's place in the lap); `pit_lap` ends in the pit lane; `away_lap` is driven
    with the driver at the monitor. The radio and all it said, by lap ended."""
    r, log, heard, t, bt = radio or Radio(), [], {}, 100, None
    for lap, temps in enumerate(laps, start=1):
        for k in range(n):
            bt = temps(k) if callable(temps) else temps
            in_pit = lap == pit_lap and k >= n - 5
            r.update(snap(t, car(k / n, lap - 1, cls, speed, in_pit), bt), state(t, False if lap == away_lap else None), log)
            heard.setdefault(lap - 1, []).extend(str(c) for c in r.calls)
            t += 1
        log.append({"lap": lap, "lap_time_s": float(n), "clean": True, "pitted": lap == pit_lap})
    for k in range(40):                     # time for a call made at the last line to be said
        r.update(snap(t, car(k / n, len(laps), cls, speed, pit_lap == len(laps) and k == 0), bt), state(t), log)
        heard.setdefault(len(laps), []).extend(str(c) for c in r.calls)
        t += 1
    return r, heard


def brake_words(heard):
    return {lap: [w for w in said if "brake" in w.lower()] for lap, said in heard.items()}


class LinesTests(unittest.TestCase):
    def test_the_class_lines_are_crewchiefs_brake_types(self):
        # CrewChief's Iron_Race for GT3 (and a class it does not know), Ceramic for GTE, LMP2, LMP3 and
        # Le Mans Ultimate's Hypercar ("Hyper"); iRacing's GTP is the Hypercar.
        for cls in ("LMGT3", "GT3", "GT4", "", None, "Unknown"):
            self.assertEqual((brakes.brake_kind(cls), brakes.brake_lines(cls)), ("iron", (150.0, 1000.0)), cls)
        for cls in ("GTE", "LMGTE", "LMP2", "LMP2 (ELMS)", "LMP2_ELMS", "LMP3", "Hypercar", "Hyper", "GTP"):
            self.assertEqual((brakes.brake_kind(cls), brakes.brake_lines(cls)), ("ceramic", (150.0, 1200.0)), cls)

    def test_four_believable_figures_or_none(self):
        self.assertEqual(brakes.four([500, 510.5, 400, 410]), [500.0, 510.5, 400.0, 410.0])
        for bad in (None, [], [500] * 3, [500, None, 400, 400], [500, float("nan"), 400, 400],
                    [500, 2500, 400, 400], [500, True, 400, 400], "1234"):
            self.assertIsNone(brakes.four(bad), bad)

    def test_the_words(self):
        w = brakes.warning_words
        self.assertEqual(w([1050, 1080, 600, 600], ["cooking", "cooking", "ok", "ok"]),
                         "Front brakes very hot, peak 1050, 1080.")
        self.assertEqual(w([600, 1012.4, 600, 600], ["ok", "cooking", "ok", "ok"]), "Front right brake very hot, peak 1012.")
        self.assertEqual(w([120, 135, 128, 120], ["cold"] * 4), "All four brakes cold, peak 120 to 135.")
        self.assertEqual(w([120] * 4, ["cold"] * 4), "All four brakes cold, peak 120.")
        self.assertEqual(w([600, 600, 110, 112], ["ok", "ok", "cold", "cold"]), "Rear brakes cold, peak 110, 112.")
        self.assertEqual(w([1050, 600, 1030, 600], ["cooking", "ok", "cooking", "ok"]),
                         "Left side brakes very hot, peak 1050, 1030.")
        self.assertEqual(w([1050, 600, 600, 140], ["cooking", "ok", "ok", "cold"]),
                         "Front left brake very hot, peak 1050. Rear right brake cold, peak 140.")
        self.assertEqual(w([1050, 1060, 1070, 600], ["cooking", "cooking", "cooking", "ok"]),
                         "Front left, front right and rear left brakes very hot, peak 1050, 1060, 1070.")
        self.assertEqual(w(OK, ["ok"] * 4), "")


class LmuReadingTests(unittest.TestCase):
    def test_kelvin_read_as_celsius(self):
        # mBrakeTemp is in kelvin (CrewChief's LMU mapper takes 273.15 off it).
        wheels = [SimpleNamespace(mBrakeTemp=k) for k in (773.15, 823.15, 573.15, 293.15)]
        self.assertEqual(lmu_source.brake_temps(wheels), [500.0, 550.0, 300.0, 20.0])

    def test_none_unless_all_four_are_given(self):
        for raw in ((773.15, 0.0, 573.15, 573.15), (773.15, float("nan"), 573.15, 573.15),
                    (773.15, float("inf"), 573.15, 573.15), (773.15, 9999.0, 573.15, 573.15), (773.15,) * 3):
            self.assertIsNone(lmu_source.brake_temps([SimpleNamespace(mBrakeTemp=k) for k in raw]), raw)


class LapTests(unittest.TestCase):
    def lap(self, temps, cls="LMGT3", speed=200.0, n=60, first=True, in_pit_at=None, live=True):
        """One whole lap (lap 2, after a part of lap 1) of `n` updates a second apart; its judgement."""
        b = brakes.BrakeLap()
        t = 0.0
        if first:
            b.note(OK, 1, False, speed, t, cls)          # lap 1, joined part-way through
            t += 1
        for k in range(n):
            tp = temps(k) if callable(temps) else temps
            b.note(tp, 2, k == in_pit_at, speed, t, cls, live=live)
            t += 1
        b.note(OK, 3, False, speed, t, cls)
        return brakes.lap_states(b.done(2), cls), b.done(2)

    def test_cooking_needs_a_second_over_the_line(self):
        one = lambda k: [1100, 600, 500, 500] if k == 30 else OK            # noqa: E731  a single reading
        self.assertEqual(self.lap(one)[0], ["ok"] * 4)
        three = lambda k: [1100, 600, 500, 500] if 30 <= k < 33 else OK     # noqa: E731
        st, done = self.lap(three)
        self.assertEqual(st, ["cooking", "ok", "ok", "ok"])
        self.assertEqual(done["peak"][0], 1100.0)
        # 1100 is cooking for iron (GT3) but not for ceramic (LMP2, Hypercar: from 1200).
        self.assertEqual(self.lap(three, cls="LMP2")[0], ["ok"] * 4)
        self.assertEqual(self.lap(lambda k: [1250, 600, 500, 500] if k < 5 else OK, cls="Hypercar")[0],
                         ["cooking", "ok", "ok", "ok"])
        # Hot (CrewChief's 800 to 1000 for iron) is not cooking: nothing.
        self.assertEqual(self.lap([950, 980, 900, 900])[0], ["ok"] * 4)

    def test_cooking_is_a_whole_second_over_the_line_not_less(self):
        # Readings half a second apart: over the line for 0.5 s is not cooking, for 1 s it is.
        for over_n, want in ((2, "ok"), (3, "cooking")):
            b, t = brakes.BrakeLap(), 0.0
            b.note(OK, 1, False, 200.0, t)
            for k in range(120):
                t += 0.5
                b.note([1100, 600, 500, 500] if 40 <= k < 40 + over_n else OK, 2, False, 200.0, t, "LMGT3")
            b.note(OK, 3, False, 200.0, t + 0.5)
            self.assertEqual(b.done(2)["cook_s"][0], (over_n - 1) * 0.5)
            self.assertEqual(brakes.lap_states(b.done(2), "LMGT3")[0], want, over_n)

    def test_cold_only_all_lap_and_long_at_speed(self):
        self.assertEqual(self.lap([120, 125, 100, 140])[0], ["cold"] * 4)
        # A brake that warmed over the line once in the lap is not cold.
        self.assertEqual(self.lap(lambda k: [160, 125, 100, 140] if k == 10 else [120, 125, 100, 140])[0],
                         ["ok", "cold", "cold", "cold"])
        # Slow all lap (a crawl behind a crash, under 75 mph): not judged cold.
        self.assertEqual(self.lap([120] * 4, speed=100.0)[0], ["ok"] * 4)
        # At speed for less than 30 s of the lap: not cold.
        self.assertEqual(self.lap([120] * 4, n=25)[0], ["ok"] * 4)
        self.assertEqual(self.lap([149.9, 150, 150, 150])[0], ["cold", "ok", "ok", "ok"])

    def test_only_a_lap_seen_whole_out_of_the_pits_and_driven(self):
        hot = [1100, 1100, 600, 600]
        self.assertEqual(self.lap(hot)[0], ["cooking", "cooking", "ok", "ok"])
        self.assertIsNone(self.lap(hot, in_pit_at=50)[0])            # through the pit lane
        self.assertIsNone(self.lap(hot, live=False)[0])              # at the monitor, or the AI's
        b = brakes.BrakeLap()                                        # the first lap seen: joined part-way
        for t in range(60):
            b.note(hot, 1, False, 200.0, float(t))
        b.note(OK, 2, False, 200.0, 60.0)
        self.assertIsNone(b.done(1))
        self.assertIsNone(self.lap(None)[0])                         # no brake temperatures


class RadioTests(unittest.TestCase):
    def test_cooking_from_the_third_lap_once_and_again_only_when_it_changes(self):
        cook = lambda k: [1050, 1080, 600, 600] if 20 <= k < 25 else OK     # noqa: E731
        events = []

        class Log(RadioLog):
            def event(self, kind, cid, **fields):
                events.append(dict(fields, kind=kind))
        r, heard = drive([cook, cook, cook, cook, OK, cook], radio=Radio(log=Log()))
        warn = brake_words(heard)
        self.assertEqual(warn[1] + warn[2], [])           # not before a lap begun with two laps done
        self.assertEqual(warn[3], ["Front brakes very hot, peak 1050, 1080."])
        self.assertEqual(warn[4] + warn[5], [])           # the same again: not said; then all in the window
        self.assertEqual(warn[6], ["Front brakes very hot, peak 1050, 1080."])   # out of it again: said
        made = [e for e in events if e.get("tag") == "brakes" and e["kind"] == "made"]
        self.assertEqual(len(made), 2)
        self.assertEqual(made[0]["figures"], {"lap": 3, "peak_c": [1050, 1080, 600, 600],
                                              "states": ["cooking", "cooking", "ok", "ok"], "cook_s": [4.0, 4.0, 0.0, 0.0],
                                              "at_speed_s": 59.0, "lines_c": [150.0, 1000.0]})

    def test_a_new_state_is_news_and_cold_brakes_are_called(self):
        cook = lambda k: [1050, 600, 600, 600] if k < 5 else OK              # noqa: E731
        cook2 = lambda k: [1050, 1050, 600, 600] if k < 5 else OK            # noqa: E731
        r, heard = drive([OK, OK, cook, cook2, [120, 125, 100, 140]])
        warn = brake_words(heard)
        self.assertEqual(warn[3], ["Front left brake very hot, peak 1050."])
        self.assertEqual(warn[4], ["Front brakes very hot, peak 1050, 1050."])
        self.assertEqual(warn[5], ["All four brakes cold, peak 100 to 140."])

    def test_never_for_a_lap_through_the_pits_nor_at_the_monitor_nor_without_figures(self):
        cook = [1050, 1080, 600, 600]
        self.assertFalse([w for said in brake_words(drive([OK, OK, cook], pit_lap=3)[1]).values() for w in said])
        self.assertFalse([w for said in brake_words(drive([OK, OK, cook], away_lap=3)[1]).values() for w in said])
        r, heard = drive([None] * 4)
        self.assertFalse([w for said in brake_words(heard).values() for w in said])
        self.assertIsNone(r.state["brakes"])               # no brake temperatures (iRacing): nothing shown

    def test_never_for_a_lap_the_ai_drove_nor_after_the_flag(self):
        # The AI driving the player's car (extra["player_control"] "ai", model.not_driven) for some of
        # lap 3: that lap is not judged; nor is anything said once the race is over.
        cook = [1050, 1080, 600, 600]
        for how in ("ai", "flag"):
            r, log, heard, t = Radio(), [], [], 100
            for lap in range(1, 5):
                for k in range(60):
                    c = car(k / 60, lap - 1)
                    s = snap(t, c, cook, **({"player_control": "ai"} if how == "ai" and lap == 3 and k == 30 else {}))
                    s.finished = how == "flag" and lap >= 3
                    r.update(s, state(t), log)
                    heard += [str(x) for x in r.calls]
                    t += 1
                log.append({"lap": lap, "lap_time_s": 60.0, "clean": True, "pitted": False})
                if how == "ai" and lap == 3:
                    break
            for k in range(40):
                s = snap(t, car(k / 60, 3), cook)
                s.finished = how == "flag"
                r.update(s, state(t), log)
                heard += [str(x) for x in r.calls]
                t += 1
            self.assertFalse([w for w in heard if "brake" in w.lower()], (how, heard))
            self.assertIsNone(r._brakes.done(3) if how == "ai" else None)

    def test_the_pit_exit_drops_a_waiting_call_and_after_a_stop_the_same_is_news_again(self):
        # Lap 3 cooking: the call waits (the voice busy) and the car goes into the pits; out of them, it
        # is dropped unsaid, and the same brakes cooking on a whole lap after the stop are said.
        cook = [1050, 1080, 600, 600]
        r, log, heard, t = Radio(), [], [], 100

        def lap(n, temps, pit=lambda k: False, free=True):
            nonlocal t
            for k in range(60):
                r.update(snap(t, car(k / 60, n - 1, in_pit=pit(k)), temps), state(t), log, voice_free=free)
                heard.extend(str(c) for c in r.calls)
                t += 1
        lap(1, OK)
        lap(2, OK)
        lap(3, cook)
        log.append({"lap": 3, "lap_time_s": 60.0, "clean": True, "pitted": False})
        lap(4, OK, pit=lambda k: 10 <= k < 40, free=False)     # the voice busy, then the pit lane
        self.assertEqual([w for w in heard if "brake" in w.lower()], [])
        self.assertFalse([h for h in r._held if h.tag == "brakes"])
        self.assertIsNone(r._brake_warned)
        log.append({"lap": 4, "lap_time_s": 60.0, "clean": False, "pitted": True})
        lap(5, cook)                                            # a whole lap after the stop
        log.append({"lap": 5, "lap_time_s": 60.0, "clean": True, "pitted": False})
        lap(6, OK)
        self.assertEqual([w for w in heard if "brake" in w.lower()], ["Front brakes very hot, peak 1050, 1080."])
        # Said on lap 3, then a stop: the same brakes cooking after it are news again (the stop resets it).
        r, log, heard, t = Radio(), [], [], 100
        for n, temps, pit in ((1, OK, None), (2, OK, None), (3, cook, None), (4, OK, (40, 55)), (5, cook, None), (6, OK, None)):
            lap(n, temps, pit=(lambda k, p=pit: p is not None and p[0] <= k < p[1]))
            log.append({"lap": n, "lap_time_s": 60.0, "clean": pit is None, "pitted": pit is not None})
        self.assertEqual([w for w in heard if "brake" in w.lower()], ["Front brakes very hot, peak 1050, 1080."] * 2)

    def test_the_tyre_calls_setting_covers_it(self):
        cook = [1050, 1080, 600, 600]
        r, log, heard = Radio(tyre_calls=False), [], []
        for lap in range(1, 5):
            for k in range(60):
                t = lap * 100 + k
                r.update(snap(t, car(k / 60, lap - 1), cook), state(t), log)
                heard += [str(c) for c in r.calls]
            log.append({"lap": lap, "lap_time_s": 60.0, "clean": True, "pitted": False})
        self.assertFalse([w for w in heard if "brake" in w.lower()], heard)

    def test_main_is_given_the_brakes_now_and_the_last_lap_judged(self):
        cook = lambda k: [1050, 1080, 600, 600] if 20 <= k < 25 else OK     # noqa: E731
        r, heard = drive([OK, OK, cook])
        b = r.state["brakes"]
        self.assertEqual(b["temps_c"], [520, 540, 410, 420])               # now
        self.assertEqual((b["lap"], b["states"], b["peak_c"]), (3, ["cooking", "cooking", "ok", "ok"], [1050, 1080, 600, 600]))
        self.assertEqual((b["kind"], b["cold_c"], b["cooking_c"]), ("iron", 150.0, 1000.0))
        # The tag waits in line after the tyre temperatures, and saying it can be taken back.
        self.assertLess(HELD_ORDER["tyre_temps"], HELD_ORDER["brakes"])
        self.assertIn("_brake_warned", RELEASE_STATE)


class ScreenAndSimulatorTests(unittest.TestCase):
    def test_main_shows_the_brakes_beside_the_tyre_temperatures(self):
        main = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('<div class="small" id="t-temps"></div>\n      <div class="small" id="t-brakes"></div>',
                      main.replace("\r\n", "\n"))
        tyres = main[main.index("function drawTyres"):main.index("function drawStrategy")]
        r, _ = drive([OK, OK, OK])
        for key in set(re.findall(r"\brb\.([a-z_]+)\b", tyres)):
            self.assertIn(key, r.state["brakes"], key)
        self.assertIn("very hot from", tyres)
        self.assertNotIn("km/h", tyres)

    def test_the_demo_brakes_are_always_in_the_window(self):
        sim = Simulator(race_minutes=10, seed=1)
        seen = []
        for _ in range(600):
            sim.step(0.5)
            s = sim.snapshot()
            bt = s.extra.get("brake_temps_c")
            self.assertIsNotNone(brakes.four(bt))
            seen.append(bt)
        cls = sim.player.cls
        cold, cooking = brakes.brake_lines(cls)
        self.assertTrue(all(cold < t < cooking for bt in seen for t in bt))


if __name__ == "__main__":
    unittest.main()
