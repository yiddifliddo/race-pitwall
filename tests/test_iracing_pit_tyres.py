"""iRacing's tyres as measured in the pit stall (an idea from CrewChief V4, our own code).

  - iRacing measures the tread and the tyre temperatures only with the car in its pit stall. The
    temperatures are never sent as live (no cold or hot call on track, no lap peak, none in the lap
    log): the stall reading goes with its age, shown for 2 minutes once out, said once after the stop
    as a short summary ("Tyres at the stop: front right 70, rear left 78 percent left. ..."), the
    hottest of each tyre's three carcass strips; never a cold tyre on an oval.
  - A tyre change is inferred as CrewChief does: a tyre's PitSvFlags bit clearing in the stall while
    the car may be serviced and no required repair is left. That tyre is new (100% left) at once and
    the set counted then; a garage visit (IsInGarage) resets all four to new.
  - Le Mans Ultimate and the simulator have none of it: their tyre temperatures are as they were.
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from race_engineer import iracing_source as ir  # noqa: E402
from race_engineer.iracing_source import STALL_KEEP_S, StallTyres  # noqa: E402
from race_engineer.pitlog import PitStopTracker  # noqa: E402
from race_engineer.radio import (Radio, stop_tyre_state, stop_tyre_states, stop_tyre_words,  # noqa: E402
                                 STOP_TYRES_KEEP_S)
from race_engineer.tyres import TyreTracker  # noqa: E402
from test_radio import car, said, snap, state  # noqa: E402

OLD = [62.0, 60.0, 70.0, 68.0]
HOT = [88.0, 97.0, 80.0, 81.0]
ALL = 0x0F


class StallTyresTests(unittest.TestCase):
    def stop(self, st, t, bits_seq, tread=OLD, temps=HOT, repair=0.0, servicible=True):
        """In the stall, one update per tyre bits value."""
        for i, bits in enumerate(bits_seq):
            st.update(t + i, tread, temps, True, sv_flags=bits, repair_left=repair, servicible=servicible)

    def test_a_reading_only_in_the_stall_and_its_age(self):
        st = StallTyres()
        st.update(10.0, [95.0] * 4, [70.0] * 4, False)          # on track: an old figure, never a reading
        self.assertIsNone(st.stall(10.0, False))
        st.update(20.0, OLD, HOT, True)                         # in the stall: measured
        got = st.stall(20.0, True)
        self.assertEqual((got["seq"], got["tread_pct"], got["temps_c"], got["in_stall"]), (1, OLD, HOT, True))
        st.update(30.0, OLD, [86.0, 95.0, 79.0, 80.0], True)    # later figures, the same visit: one reading
        self.assertEqual((st.stall(30.0, True)["seq"], st.stall(30.0, True)["temps_c"][1]), (1, 95.0))
        st.update(40.0, OLD, [86.0, 95.0, 79.0, 80.0], False)
        self.assertEqual(st.stall(40.0, False)["age_s"], 20.0)
        self.assertIsNotNone(st.stall(20.0 + STALL_KEEP_S, False))
        self.assertIsNone(st.stall(20.1 + STALL_KEEP_S, False))  # 2 minutes on: no more (CrewChief)

    def test_hottest_strip(self):
        class V:
            def get(self, name):
                return {"L": 70.0, "M": 84.0, "R": 79.0}[name[-1]] + {"LF": 0, "RF": 2, "LR": -10, "RR": -8}[name[:2]]
        self.assertEqual(ir.tyre_temps(V()), [84.0, 86.0, 74.0, 76.0])

    def test_a_change_from_the_tyre_bits(self):
        st = StallTyres()
        st.update(1.0, [95.0] * 4, None, False)
        self.stop(st, 10.0, [ALL, ALL, 0x0C])                  # the fronts done first
        self.assertEqual(st.tread(OLD), [100.0, 100.0, 70.0, 68.0])
        self.assertEqual(st.change, {"n": 1, "wheels": [True, True, False, False]})
        self.stop(st, 13.0, [0x00])                            # then the rears: the same stop
        self.assertEqual(st.tread(OLD), [100.0] * 4)
        self.assertEqual(st.change, {"n": 1, "wheels": [True] * 4})
        self.assertEqual(st.stall(14.0, True)["new"], [True] * 4)
        self.assertEqual(st.stall(14.0, True)["tread_pct"], OLD)   # the reading: the tyres it was taken on
        # Out of the stall the new tyres stay new: the telemetry still says the old figures.
        st.update(20.0, OLD, HOT, False)
        st.update(200.0, OLD, HOT, False)
        self.assertEqual(st.tread(OLD), [100.0] * 4)
        # The next stop's reading measures them: as read from then.
        st.update(300.0, [80.0, 78.0, 85.0, 84.0], HOT, True, sv_flags=0)
        self.assertEqual(st.tread([80.0, 78.0, 85.0, 84.0]), [80.0, 78.0, 85.0, 84.0])
        self.assertEqual(st.change["n"], 1)
        self.assertEqual(st.stall(300.0, True)["seq"], 2)

    def test_figures_late_on_the_same_visit_are_still_the_old_tyre(self):
        st = StallTyres()
        st.update(1.0, [95.0] * 4, None, False)
        self.stop(st, 10.0, [ALL, 0x00], tread=[95.0] * 4)     # changed before the figures came
        st.update(12.0, OLD, HOT, True, sv_flags=0)            # the old tyres' figures, same visit
        self.assertEqual(st.tread(OLD), [100.0] * 4)

    def test_no_change_without_the_guards(self):
        for kw in ({"repair": 12.0}, {"servicible": False}):
            st = StallTyres()
            self.stop(st, 10.0, [ALL, 0x00], **kw)
            self.assertEqual((st.tread(OLD), st.change["n"]), (OLD, 0), kw)
        st = StallTyres()                                      # the bits clearing on track: no change
        st.update(1.0, OLD, HOT, False, sv_flags=ALL)
        st.update(2.0, OLD, HOT, False, sv_flags=0)
        self.assertEqual(st.change["n"], 0)
        st = StallTyres()                                      # not published: nothing inferred
        self.stop(st, 10.0, [None, None])
        self.assertEqual(st.change["n"], 0)

    def test_the_garage_resets_the_tyres(self):
        st = StallTyres()
        st.update(10.0, OLD, HOT, True, sv_flags=0)
        self.assertIsNotNone(st.stall(10.0, True))
        for t in (20.0, 21.0, 22.0):
            st.update(t, OLD, HOT, False, in_garage=True)
        self.assertEqual(st.tread(OLD), [100.0] * 4)
        self.assertEqual(st.change, {"n": 1, "wheels": [True] * 4})    # one fitting, however long in there
        self.assertIsNone(st.stall(22.0, False))                       # the reading goes (CrewChief)
        st.update(30.0, OLD, HOT, False)
        self.assertEqual(st.tread(OLD), [100.0] * 4)
        # All four already new: the garage counts no set.
        st = StallTyres()
        st.update(10.0, [100.0] * 4, None, False)
        st.update(11.0, [100.0] * 4, None, False, in_garage=True)
        self.assertEqual(st.change["n"], 0)


class TyreTrackerTests(unittest.TestCase):
    def test_counted_at_once_whatever_the_jump(self):
        tyres = TyreTracker(allocation_sets=4)
        tyres.update(5, 0.5, [97.0] * 4, False, change={"n": 0, "wheels": [False] * 4})
        tyres.update(5, 0.99, [100.0] * 4, True, change={"n": 1, "wheels": [True, True, False, False]})
        self.assertEqual((tyres.sets_used, tyres.tyres_fitted, tyres.set_laps), (2, 2, 0))
        # The rears in the same stop: one more tyre each, not another set.
        tyres.update(5, 0.99, [100.0] * 4, True, change={"n": 1, "wheels": [True] * 4})
        self.assertEqual((tyres.sets_used, tyres.tyres_fitted), (2, 4))
        tyres.update(6, 0.1, [100.0] * 4, False, change={"n": 1, "wheels": [True] * 4})
        self.assertEqual((tyres.sets_used, tyres.tyres_fitted), (2, 4))

    def test_never_counted_twice_with_the_jump(self):
        tyres = TyreTracker()
        tyres.update(5, 0.5, OLD, True, change={"n": 0, "wheels": [False] * 4})
        tyres.update(5, 0.5, [100.0] * 4, True, change={"n": 1, "wheels": [True] * 4})
        self.assertEqual((tyres.sets_used, tyres.tyres_fitted), (2, 4))

    def test_first_seen_is_not_a_fitting_and_no_game_count_as_before(self):
        tyres = TyreTracker()
        tyres.update(5, 0.5, OLD, False, change={"n": 3, "wheels": [True] * 4})
        self.assertEqual(tyres.sets_used, 1)
        plain = TyreTracker()
        plain.update(5, 0.5, OLD, False)
        plain.update(5, 0.9, [100.0] * 4, True)
        self.assertEqual((plain.sets_used, plain.tyres_fitted), (2, 4))


class WordsTests(unittest.TestCase):
    def test_road(self):
        self.assertEqual(stop_tyre_words(OLD, [88.0, 90.0, 80.0, 81.0], None, "GT3", "dry"),
                         "Tyres at the stop: front right 60, rear right 68 percent left. Temperatures all in the window.")
        self.assertEqual(stop_tyre_words(OLD, [88.0, 97.0, 50.0, 81.0], None, "GT3", "dry"),
                         "Tyres at the stop: front right 60, rear right 68 percent left. Front right hot, 97. "
                         "Rear left cold, 50.")

    def test_new_tyres_are_cold(self):
        # The fronts changed: their old temperatures are not said, the new ones are cold.
        self.assertEqual(stop_tyre_words(OLD, [88.0, 97.0, 80.0, 81.0], [True, True, False, False], "GT3", "dry"),
                         "Tyres at the stop: front right 60, rear right 68 percent left. Temperatures all in the "
                         "window. New tyres are cold. Take care.")
        self.assertEqual(stop_tyre_words(OLD, HOT, [True] * 4, "GT3", "dry"),
                         "Tyres at the stop: front right 60, rear right 68 percent left. New tyres are cold. Take care.")

    def test_oval(self):
        # The two fronts, front right first; never cold, never "New tyres are cold".
        self.assertEqual(stop_tyre_words(OLD, [50.0, 52.0, 48.0, 49.0], [True] * 4, "GT3", "dry", oval=True),
                         "Tyres at the stop: front right 60, front left 62 percent left.")
        # Both fronts barely worn: their temperatures instead.
        self.assertEqual(stop_tyre_words([98.0, 97.0, 99.0, 99.0], [80.0, 85.0, 70.0, 72.0], None, "GT3", "dry",
                                         oval=True), "Tyres at the stop: front right 85, front left 80 degrees.")
        self.assertEqual(stop_tyre_words(OLD, [100.0, 50.0, 48.0, 49.0], None, "GT3", "dry", oval=True),
                         "Tyres at the stop: front right 60, front left 62 percent left. Front left hot, 100.")
        self.assertEqual(stop_tyre_states([50.0, 52.0, 100.0, 49.0], [False, True, False, False], "GT3", "dry", True),
                         ["ok", "new", "hot", "ok"])

    def test_tyre_wording_rules(self):
        for words in (stop_tyre_words(OLD, HOT, [True] * 4, "GT3", "dry"), stop_tyre_words(OLD, HOT, None, "GT3", "dry")):
            self.assertIn("percent left", words)
            for bad in ("worn", "slick", "Soft", "Hard", "box"):
                self.assertNotIn(bad, words)
        self.assertEqual(stop_tyre_words(None, None, None, "GT3", "dry"), "")


def iracing_snap(t, in_pit, stall=None, laps=5, temps=None, tread=(90, 90, 90, 90), oval=False):
    return snap(t, [car(1, 0.95 if in_pit else 0.1, laps=laps, in_pit=in_pit)], temps=temps, tread=tread,
                game="iracing", tread_live=False, tyre_stall=stall, oval=oval)


def reading(seq=1, at=100.0, t=100.0, new=None, in_stall=True, temps=HOT, tread=OLD):
    return {"seq": seq, "at_s": at, "age_s": t - at, "temps_c": list(temps), "tread_pct": list(tread),
            "new": list(new or [False] * 4), "lap": 5, "in_stall": in_stall}


class RadioTests(unittest.TestCase):
    def run_stop(self, r, new_after=None, oval=False, out_at=130.0, until=140.0, laps=5):
        """Into the stall (no reading yet), the reading, the tyres changed, out of the pits."""
        heard = []
        r.update(iracing_snap(90.0, False, laps=laps, oval=oval), state(90.0), [])
        r.update(iracing_snap(95.0, True, laps=laps, oval=oval), state(95.0), [])
        t = 100.0
        while t < until:
            pit = t < out_at
            new = new_after if new_after is not None and t >= 110.0 else None
            st = reading(t=t, new=new, in_stall=pit)
            r.update(iracing_snap(t, pit, st, laps=laps, oval=oval), state(t), [])
            heard += [(t, w) for w in said(r)]
            t += 1.0
        return heard

    def test_said_once_after_the_stop_never_in_the_pits(self):
        r = Radio()
        heard = self.run_stop(r)
        self.assertEqual([w for _t, w in heard],
                         ["Tyres at the stop: front right 60, rear right 68 percent left. Front right hot, 97."])
        self.assertGreaterEqual(heard[0][0], 130.0)              # out of the pit lane
        self.assertEqual(r.state["tyres_stop"]["age_s"], 39.0)
        self.assertEqual(r.state["tyres_stop"]["states"], ["ok", "hot", "ok", "ok"])

    def test_new_tyres_after_the_change(self):
        r = Radio()
        heard = self.run_stop(r, new_after=[True] * 4)
        self.assertEqual([w for _t, w in heard],
                         ["Tyres at the stop: front right 60, rear right 68 percent left. New tyres are cold. Take care."])
        self.assertEqual(r.state["tyres_stop"]["states"], ["new"] * 4)

    def test_oval_no_cold_call(self):
        r = Radio()
        heard = self.run_stop(r, new_after=[True] * 4, oval=True)
        self.assertEqual([w for _t, w in heard], ["Tyres at the stop: front right 60, front left 62 percent left."])

    def test_too_old_dropped(self):
        r = Radio()
        heard = self.run_stop(r, out_at=100.0 + STOP_TYRES_KEEP_S + 1, until=100.0 + STOP_TYRES_KEEP_S + 10)
        self.assertEqual(heard, [])                              # a long stop: 2 minutes on, nothing sensible to say

    def test_not_before_a_lap_nor_with_the_tyre_calls_off(self):
        self.assertEqual(self.run_stop(Radio(), laps=0), [])
        self.assertEqual(self.run_stop(Radio(tyre_calls=False)), [])

    def test_a_reading_there_as_the_radio_starts_is_not_news(self):
        r, heard = Radio(), []
        for t in range(100, 140):
            r.update(iracing_snap(float(t), t < 120, reading(t=float(t), in_stall=t < 120)), state(float(t)), [])
            heard += said(r)
        self.assertEqual(heard, [])

    def test_no_live_cold_call_or_temperatures_on_track(self):
        # The reader sends no live temperatures: no out-lap cold call, no peak, no temperature warning,
        # even with the stall reading cold.
        r, heard = Radio(), []
        cold = reading(temps=[40.0] * 4)
        r.update(iracing_snap(95.0, True, cold), state(95.0), [])
        for t in range(100, 160):
            r.update(iracing_snap(float(t), False, dict(cold, age_s=t - 100.0, in_stall=False)), state(float(t)), [])
            heard += said(r)
        self.assertFalse([h for h in heard if "cold" in h.lower()], heard)
        self.assertIsNone(r.state["tyres"])
        self.assertEqual(r.state["tyres_stop"]["states"], ["cold"] * 4)    # the screen: the reading, with its age

    def test_the_key_report_gives_the_reading_with_its_age(self):
        r = Radio()
        r.update(iracing_snap(150.0, False, reading(t=150.0, in_stall=False, new=[True, False, False, False])),
                 state(150.0), [])
        self.assertEqual(r.report("tyres"),
                         "Tyre report. Tread: fronts 90 and 90, rears 90 and 90 percent. Temperatures at the stop, "
                         "50 seconds ago: Front left new. Front right 97 hot. Rear left 80. Rear right 81.")

    def test_garage_drops_it(self):
        r, heard = Radio(), []
        r.update(iracing_snap(90.0, False), state(90.0), [])
        r.update(iracing_snap(100.0, True, reading()), state(100.0), [])
        r.update(iracing_snap(110.0, True, None), state(110.0), [])     # the garage: no reading now
        for t in range(111, 130):
            r.update(iracing_snap(float(t), False, None), state(float(t)), [])
            heard += said(r)
        self.assertEqual(heard, [])

    def test_lmu_and_the_simulator_as_they_were(self):
        self.assertIsNone(stop_tyre_state(None, "LMGT3", "dry"))
        r = Radio()
        r.update(snap(100, [car(1, 0.9, in_pit=True)], temps=[35] * 4, optimal=[85] * 4), state(100), [])
        r.update(snap(101, [car(1, 0.95)], temps=[40, 41, 38, 39], optimal=[85] * 4), state(101), [])
        self.assertEqual(said(r), ["Tyres are cold. Rear left 38 degrees. Take care."])
        self.assertIsNone(r.state["tyres_stop"])


class EngineerTests(unittest.TestCase):
    def test_the_engineer_counts_the_fitting_at_once(self):
        """The engineer hands the reader's fittings to the tyre tracker: a set changed after a short
        stint (97% left, so no tread jump of more than 5) is still counted at the stop, once."""
        from dataclasses import replace
        from race_engineer.engineer import Engineer
        from race_engineer.simulator import Simulator
        from race_engineer.strategist import Strategist
        sim = Simulator(race_minutes=30, speed=1000, seed=2)
        eng = Engineer(strategist=Strategist(enabled=False), log_dir=None)
        st = None
        for i in range(400):
            s = sim.poll()
            changed = i >= 300
            s = replace(s, tyre_tread_pct=[100.0] * 4 if changed else [97.0] * 4,
                        extra=dict(s.extra, tyre_change={"n": 1 if changed else 0,
                                                         "wheels": [changed] * 4}))
            st = eng.update(s)
        self.assertEqual((eng.tyres.sets_used, eng.tyres.tyres_fitted), (2, 4))
        self.assertEqual((st["tyres"]["sets_used"], st["tyres"]["tyres_fitted"]), (2, 4))


class PitLogTests(unittest.TestCase):
    def test_the_game_fittings_name_the_tyres(self):
        from race_engineer.model import CarSnap, Snapshot
        tracker = PitStopTracker()

        def feed(t, in_pit, tread, change, speed=0.0):
            me = CarSnap(id=1, number="1", driver="", cls="GT3", place=1, laps=5, lap_frac=0.99 if in_pit else 0.1,
                         x=0.0, y=0.0, speed_kph=speed, in_pit=in_pit)
            s = Snapshot(elapsed_s=t, time_left_s=3000, flag="green", yellow_sectors=[False] * 3, cars=[me],
                         player_id=1, fuel_l=50, fuel_capacity_l=100, energy_pct=None, track_name="T",
                         track_length_m=5000, tyre_tread_pct=list(tread), extra={"tyre_change": change})
            tracker.update(s, me, 5)
        for t in range(10):
            feed(float(t), False, [100.0] * 4, {"n": 1, "wheels": [True] * 4}, speed=200.0)
        # The last stop's tyres never measured (still 100), the fronts changed now: no tread jump, the
        # game's fitting names them.
        feed(10.0, True, [100.0] * 4, {"n": 1, "wheels": [True] * 4}, speed=60.0)
        feed(20.0, True, [100.0] * 4, {"n": 2, "wheels": [True, True, False, False]})
        feed(40.0, False, [100.0] * 4, {"n": 2, "wheels": [True, True, False, False]}, speed=100.0)
        self.assertEqual(tracker.stops[-1]["tyres"], ["FL", "FR"])


@unittest.skipUnless(sys.platform == "win32", "iRacing and its shared memory are Windows only")
class ReaderTests(unittest.TestCase):
    def setUp(self):
        import test_iracing_source as t
        self.t = t
        extra = [("PitSvFlags", 3, 1), ("PitRepairLeft", 4, 1), ("PlayerCarInPitStall", 1, 1), ("IsInGarage", 1, 1),
                 *[(f"{w}tempC{s}", 4, 1) for w in ("LF", "RF", "LR", "RR") for s in "LMR"]]
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.game = t.FakeIracing(f"RaceEngineerTest_iRacingStall_{os.getpid()}_{id(self)}", variables=t.VARS + extra)
        self.addCleanup(self.game.close)
        self.drivers = [t.driver(7, "Test Driver", 42), t.driver(3, "A Rival", 8)]
        self.game.set_info(t.to_yaml(t.session_doc(self.drivers)))
        self.game.values.update(
            SessionTime=500.0, SessionNum=2, SessionState=4, SessionFlags=0x4 | ir.FLAG_SERVICIBLE,
            SessionUniqueID=1, SessionTimeRemain=3100.0, SessionLapsTotal=32767, SessionLapsRemainEx=32767,
            PlayerCarIdx=7, IsOnTrack=True, FuelLevel=60.0, Speed=70.0, PlayerTrackSurface=3, PlayerTireCompound=0,
            TireSetsAvailable=255, LFTiresAvailable=255, RFTiresAvailable=255, LRTiresAvailable=255,
            RRTiresAvailable=255, WeekendName="Test weekend", PitSvFlags=0, PitRepairLeft=0.0)
        self.wear(0.95)
        self.temps(70.0)
        self.game.set_car(3, laps=3, pct=0.15, surface=3)
        self.src = ir.IracingSource(cache_dir=self.tmp.name, map_name=self.game.name)

    def wear(self, x):
        for w in ("LF", "RF", "LR", "RR"):
            for s in "LMR":
                self.game.values[f"{w}wear{s}"] = x

    def temps(self, base):
        for i, w in enumerate(("LF", "RF", "LR", "RR")):
            for j, s in enumerate("LMR"):
                self.game.values[f"{w}tempC{s}"] = base + i + (10.0 if s == "M" else 0.0)

    def poll(self, t, stall=False, **values):
        self.game.set_car(7, laps=5, pct=0.99 if stall else 0.1, surface=1 if stall else 3, pit=stall)
        self.game.values.update(OnPitRoad=stall, PlayerCarInPitStall=stall)
        self.game.publish(SessionTime=t, **values)
        return self.src.poll()

    def test_live_temperatures_never_sent_and_a_change_counted_at_once(self):
        s = self.poll(500.0)
        self.assertIsNone(s.extra["tyre_temps_c"])               # on track: never live
        self.assertIsNone(s.extra["tyre_stall"])
        self.assertEqual(s.extra["oval"], False)
        self.wear(0.62)
        self.temps(85.0)
        s = self.poll(510.0, stall=True, PitSvFlags=ALL)
        self.assertIsNone(s.extra["tyre_temps_c"])               # the reading goes apart, not as live
        st = s.extra["tyre_stall"]
        self.assertEqual((st["seq"], st["temps_c"], st["in_stall"]), (1, [95.0, 96.0, 97.0, 98.0], True))
        self.assertEqual([round(x) for x in s.tyre_tread_pct], [62] * 4)
        s = self.poll(520.0, stall=True, PitSvFlags=0)           # the crew done: all four new
        self.assertEqual(s.tyre_tread_pct, [100.0] * 4)
        self.assertEqual(s.extra["tyre_change"], {"n": 1, "wheels": [True] * 4})
        s = self.poll(560.0)
        self.assertEqual(s.tyre_tread_pct, [100.0] * 4)          # still the old figures in the telemetry
        self.assertEqual((s.extra["tyre_stall"]["age_s"], s.extra["tyre_stall"]["new"]), (50.0, [True] * 4))
        self.assertIsNone(self.poll(510.0 + STALL_KEEP_S + 5).extra["tyre_stall"])

    def test_garage(self):
        self.wear(0.6)
        self.poll(500.0)
        s = self.poll(501.0, IsInGarage=True)
        self.assertEqual(s.tyre_tread_pct, [100.0] * 4)
        self.assertEqual(s.extra["tyre_change"]["n"], 1)

    def test_oval(self):
        doc = self.t.session_doc(self.drivers)
        doc["WeekendInfo"]["TrackType"] = "mile oval"
        self.game.set_info(self.t.to_yaml(doc))
        s = self.poll(500.0)
        self.assertTrue(s.extra["oval"], s.extra)


if __name__ == "__main__":
    unittest.main()
