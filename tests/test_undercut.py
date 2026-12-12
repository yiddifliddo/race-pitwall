"""Tyre fade, the rivals' next stops, the undercut and the cover (undercut.py, and their use in
the Engineer, the pages, the voice and the server).

The undercut and the cover are plans the driver can lock ("U" and "D"); they are never the
recommendation, so they never move the countdown of a driver who has locked nothing."""
from __future__ import annotations

import json
import re
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from race_engineer import undercut as uc
from race_engineer.engineer import Engineer
from race_engineer.model import CarSnap
from race_engineer.pitcalls import PitCalls
from race_engineer.server import App, make_handler
from race_engineer.simulator import Simulator

WEB = Path(__file__).resolve().parents[1] / "race_engineer" / "web"
OFFER = re.compile(r"^Undercut #\d+: box lap \d+, [123] laps? before they're due\. Gain about \d+\.\d s\. "
                   r"Out P\d+( in class)?, ahead of #\d+ after their stop\.$")
RISK = re.compile(r"^Undercut risk: #\d+ could get ahead by boxing lap (\d+)\. Cover it: box lap \1\.$")


def stint_laps(fade, n=10, fuel0=80.0, burn=3.0, base=100.0, c=0.02, noise=(0.2, -0.1, 0.15, -0.2, 0.05)):
    """Clean laps of one set: (age, lap time, fuel mid-lap), ages 2..n+1, with a little made-up
    scatter so the line has something to fit."""
    out = []
    for i in range(n):
        age, fuel = i + 2, fuel0 - burn * i
        out.append((age, base + fade * age + c * fuel + noise[i % len(noise)], fuel))
    return out


class FadeTests(unittest.TestCase):
    def test_the_fade_with_the_fuel_taken_out(self):
        # 0.1 s a lap per lap of age; the car also gets 3 L x 0.02 s = 0.06 s a lap lighter, so
        # the lap times alone only climb 0.04 s a lap.
        f = uc.fit_fade(stint_laps(0.1), 0.02)
        self.assertAlmostEqual(f["s_per_lap"], 0.1, delta=0.03)
        self.assertLess(f["se"], 0.05)
        self.assertTrue(f["fuel_corrected"])
        self.assertEqual(f["laps"], 10)

    def test_another_car_without_its_fuel(self):
        # Only lap times: the fuel is taken to fall by the burn given (the player's, same class).
        laps = [(a, t) for a, t, _ in stint_laps(0.1)]
        f = uc.fit_fade(laps, 0.02, burn_l=3.0)
        self.assertAlmostEqual(f["s_per_lap"], 0.1, delta=0.03)
        self.assertAlmostEqual(f["slope"], 0.04, delta=0.03)            # what the lap times show
        self.assertFalse(f["fuel_corrected"])

    def test_five_clean_laps_are_needed(self):
        self.assertIsNone(uc.fit_fade(stint_laps(0.1, n=4), 0.02))
        self.assertIsNotNone(uc.fit_fade(stint_laps(0.1, n=5), 0.02))

    def test_one_lap_in_traffic_does_not_tilt_it(self):
        laps = stint_laps(0.1)
        laps[-1] = (laps[-1][0], laps[-1][1] + 3.0, laps[-1][2])        # 3 s lost behind a slower car
        laps[-2] = (laps[-2][0], laps[-2][1] + 6.0, laps[-2][2])        # and 6 s (left out: over 4% slow)
        f = uc.fit_fade(laps, 0.02)
        self.assertAlmostEqual(f["s_per_lap"], 0.1, delta=0.05)
        self.assertEqual(f["laps"], 9)

    def test_the_uncertainty_grows_with_the_scatter(self):
        calm = uc.fit_fade(stint_laps(0.1), 0.02)
        rough = uc.fit_fade(stint_laps(0.1, noise=(0.8, -0.6, 0.7, -0.9, 0.3)), 0.02)
        self.assertGreater(rough["se"], 2 * calm["se"])

    def test_the_fuel_effect_is_measured_only_when_the_data_can_show_it(self):
        one_set = stint_laps(0.1, c=0.03)
        self.assertIsNone(uc.fuel_effect([one_set]))                      # fuel and age in lockstep
        # A stop that kept the tyres: on the same set, 60 L go in after the fifth lap.
        refuelled = [(a, t + (0.03 * 60 if i >= 5 else 0.0), f + (60 if i >= 5 else 0.0))
                     for i, (a, t, f) in enumerate(one_set)]
        c, n = uc.fuel_effect([refuelled])
        self.assertAlmostEqual(c, 0.03, delta=0.01)
        self.assertEqual(n, 10)

    def test_the_players_fade_in_a_simulated_race(self):
        # Every car's lap gets slower by its own fade for each lap on its tyres (the player's here
        # about 0.33 s), and 0.02 s for each litre on board, which the app takes off.
        sim = Simulator(race_minutes=40, seed=2, tyre_fade_s=0.35, fuel_s_per_l=0.02, tyre_wear=2.0)
        eng = Engineer(log_dir=None)
        while sim.player.laps < 12:
            sim.step(1.0)
            state = eng.update(sim.snapshot())
        f = state["undercut"]["fade"]
        self.assertLess(abs(f["s_per_lap"] - sim.player.fade), 3 * f["se"] + 0.05, (f, sim.player.fade))
        self.assertLess(f["se"], 0.15)
        self.assertEqual((f["fuel_s_per_l"], f["fuel_from"]), (uc.FUEL_S_PER_L, "assumed"))
        # The rivals' too, from their own lap times (or the class's middle one, short of five).
        for r in state["undercut"]["rivals"]:
            self.assertIn(r["fade_from"], ("laps", "class"))
            self.assertIsNotNone(r["fade_s_per_lap"])

    def test_the_cost_of_cold_tyres_when_it_can_be_seen(self):
        # The pit lane ends in sector 1, so sectors 2 and 3 of the out-lap are on track.
        found = {}
        for cold in (0.0, 3.0):
            sim = Simulator(race_minutes=40, seed=3, tyre_wear=2.0, cold_tyre_s=cold)
            eng = Engineer(log_dir=None)
            while sim.player.laps < 18:
                sim.step(1.0)
                state = eng.update(sim.snapshot())
            found[cold] = state["undercut"]["fade"]
        self.assertEqual(found[3.0]["cold_from"], "laps")
        self.assertAlmostEqual(found[3.0]["cold_tyre_s"], 3.0, delta=1.0)
        self.assertLess(found[0.0]["cold_tyre_s"], 1.0)
        # Before any stop it is the assumption.
        eng = Engineer(log_dir=None)
        sim = Simulator(race_minutes=40, seed=3)
        for _ in range(400):
            sim.step(1.0)
            state = eng.update(sim.snapshot())
        self.assertEqual((state["undercut"]["fade"]["cold_tyre_s"], state["undercut"]["fade"]["cold_from"]),
                         (uc.COLD_TYRE_S, "assumed"))


def car(laps, frac, in_pit=False, last=None, speed=200.0, cid=5):
    return CarSnap(id=cid, number="44", driver="Driver", cls="LMGT3", place=2, laps=laps, lap_frac=frac,
                   x=0.0, y=0.0, speed_kph=speed, in_pit=in_pit, last_lap_s=last)


class RivalStopTests(unittest.TestCase):
    def drive(self, sightings):
        stints = uc.Stints()
        for s in sightings:
            stints.update([s], False, 25.0)
        return stints.cars[5]

    def test_from_its_own_stints(self):
        # Seen from the start; into the pits before the line on laps 12 and 25: stints of 12 and 13.
        seq = [car(0, 0.5)]
        for lap in range(1, 27):
            seq += [car(lap, 0.5, last=100.0)]
            if lap in (11, 24):
                seq += [car(lap, 0.97, in_pit=True), car(lap + 1, 0.01, in_pit=True), car(lap + 1, 0.05)]
        st = self.drive(seq)
        self.assertEqual(st.stops, [12, 25])
        self.assertEqual(st.lengths(), [12, 13])
        self.assertEqual(uc.due_lap(st, None), (38, "its stints"))      # 25 + the longer of the two
        self.assertEqual(st.start, 25)                                  # tyre age counts from the last stop
        self.assertEqual(st.age(), 26 - 25 + 1)

    def test_from_the_players_stint_with_none_of_its_own(self):
        st = self.drive([car(0, 0.5), car(3, 0.5)])
        self.assertEqual(uc.due_lap(st, 14), (14, "your stints"))
        self.assertEqual(uc.due_lap(st, None), (None, None))           # else not known

    def test_a_first_stint_not_seen_from_the_start_is_not_counted(self):
        seq = [car(5, 0.5), car(8, 0.97, in_pit=True), car(9, 0.05)]
        st = self.drive(seq)
        self.assertEqual((st.stops, st.lengths()), ([9], []))
        self.assertEqual(uc.due_lap(st, 12), (21, "your stints"))

    def test_a_car_past_its_lap_is_due_now(self):
        st = self.drive([car(0, 0.5), car(16, 0.5)])
        self.assertEqual(uc.due_lap(st, 12), (17, "your stints"))

    def test_in_a_simulated_race(self):
        # Before a car has stopped, its next stop is the player's own stint; after, its own.
        sim = Simulator(race_minutes=40, seed=1, tyre_fade_s=0.3, tyre_wear=2.0)
        eng = Engineer(log_dir=None)
        seen = set()
        while sim.player.laps < 16:
            sim.step(1.0)
            state = eng.update(sim.snapshot())
            for r in (state["undercut"] or {}).get("rivals", []):
                if r["due_lap"] is not None:
                    seen.add((r["due_from"], r["stops"] > 0))
        self.assertIn(("your stints", False), seen)
        self.assertIn(("its stints", True), seen)


class OfferRuleTests(unittest.TestCase):
    def test_the_gap_at_their_stop_worked_by_hand(self):
        # 2.0 s behind now, half-way round lap 10; they are due at the end of lap 13. The player
        # laps in 100.0 s, 0.3 s slower each lap; they lap in 99.8 s, 0.4 s slower each lap.
        # Rest of this lap: 0.5 x 0.2 = 0.1. Laps 11, 12, 13: 0.2 - 0.1 x i for i = 1, 2, 3:
        # 0.1 + 0.0 - 0.1. So 2.0 + 0.1 + 0.0 = 2.1 s.
        self.assertAlmostEqual(uc.project_gap(2.0, (100.0, 0.3), (99.8, 0.4), 0.5, 10, 13), 2.1)

    def test_the_gain_worked_by_hand(self):
        # Two laps early on tyres 12 laps old fading 0.3 s a lap: 2 x 3.6 s. The 10 L put in two
        # laps sooner weigh 2 x 0.2 s; the out-lap on cold tyres 1.5 s; the earlier stop costs
        # 0.5 s more over the race. 7.2 - 0.4 - 1.5 - 0.5 = 4.8 s.
        self.assertAlmostEqual(uc.undercut_gain(laps_early=2, fade=0.3, age_at_stop=12, fuel_s_per_l=0.02,
                                                add_l=10.0, cold_s=1.5, extra_cost_s=0.5), 4.8)

    def test_out_p6_words(self):
        r = {"place": 9, "class_place": 6}
        self.assertEqual(uc.place_words(r, True), "Out P6 in class")
        self.assertEqual(uc.place_words(r, False), "Out P9")
        self.assertEqual(uc.place_words(None, True), "")


def undercut_race(seed=1, lock=False, *, target_pace=-0.15, voice=False, until_lap=None, wear=2.0):
    """A 40-minute simulated race with tyres that fade 0.4 s a lap per lap of age (and wear out
    twice as fast as usual, so the first stop takes new tyres), the other Hypercars set well
    clear, and car 1 (it starts just ahead of the player) lapping `target_pace` s quicker than
    the player. Every stop stands exactly what the app's sums say. With `lock`, the driver locks
    the undercut on car 1 as soon as it is offered. Runs until car 1 is back out after its stop
    (or `until_lap`)."""
    sim = Simulator(race_minutes=40, seed=seed, exact_pits=True, exact_rival_pits=True, tyre_fade_s=0.4,
                    cold_tyre_s=1.0, fuel_s_per_l=0.02, tyre_wear=wear)
    p, t = sim.player, sim.cars[1]
    for c in sim.cars:
        c.fade = 0.4
        if c.cls == "Hypercar" and c is not p and c is not t:
            c.pace = p.pace + (3.0 if c.id > 2 else -3.0)
    t.pace = p.pace + target_pace
    eng, calls = Engineer(log_dir=None), PitCalls()
    out = {"offers": [], "texts": [], "said": [], "locked": None, "recommended": set(), "plan_keys": set(),
           "next_stop_sources": set()}
    was_in = me_in = False
    while not sim.finished:
        sim.step(0.5)
        snap = sim.snapshot()
        state = eng.update(snap)
        sim.follow(eng.orders)
        if state["player"]["in_pit"] and not me_in:
            out["player_stop_lap"] = state["player"]["lap"]           # into the pits on this lap
        me_in = state["player"]["in_pit"]
        if voice:
            out["said"] += calls.update(state)
        out["recommended"].add(state["call"]["recommended"])
        out["plan_keys"] |= {pl["key"] for pl in state["plans"]}
        out["next_stop_sources"].add((state["next_stop"]["source"], state["next_stop"]["plan_id"]))
        u = state["undercut"]
        a = (u or {}).get("attack") or {}
        if a.get("text") and (not out["texts"] or out["texts"][-1] != a["text"]):
            out["texts"].append(a["text"])
        if a.get("offered"):
            out["offers"].append((state["player"]["lap"], a, u["plans"]))
            if lock and out["locked"] is None and a["target"]["id"] == 1:
                eng.select_plan("U")
                out["locked"] = a["box_lap"]
        out["state"] = state
        if until_lap and state["player"]["lap"] >= until_lap:
            return out
        tc = next(c for c in snap.cars if c.id == 1)
        if was_in and not tc.in_pit:
            me = next(c for c in snap.cars if c.id == snap.player_id)
            out["ahead"] = me.place < tc.place
            return out
        was_in = tc.in_pit
    raise AssertionError("car 1 never stopped")


class UndercutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plain = undercut_race(lock=False)
        cls.locked = undercut_race(lock=True, voice=True)

    def test_it_is_offered_in_the_drivers_words(self):
        lap, attack, offers = self.plain["offers"][0]
        self.assertRegex(attack["text"], OFFER)
        self.assertEqual(attack["target"]["id"], 1)
        # Offered only when the gain beats the gap plus 1 s even at the low end of the fade.
        self.assertGreater(attack["gain_s"] - attack["gain_se_s"], attack["gap_s"] + uc.UNDERCUT_MARGIN_S - 0.15)
        self.assertGreater(attack["gain_se_s"], 0.0)
        self.assertEqual(attack["box_lap"], attack["due_lap"] - attack["laps_early"])
        u = next(o for o in offers if o["id"] == "U")
        self.assertEqual((u["key"], u["name"]), ("undercut", f"Undercut #{attack['target']['number']}"))
        self.assertEqual(u["stops"][0]["lap"], attack["box_lap"])
        self.assertTrue(u["stops"][0]["new_tyres"])
        self.assertIn("rejoin", u["stops"][0])

    def test_locking_it_passes_the_car_ahead_at_the_stops(self):
        self.assertFalse(self.plain["ahead"])                   # stopping when the plan says: still behind
        self.assertIsNotNone(self.locked["locked"])
        self.assertTrue(self.locked["ahead"])                   # boxing early: ahead after their stop

    def test_never_the_recommendation(self):
        # V2: with nothing locked the countdown follows the recommended plan, which is only ever
        # one of A, B, C; the offers are not even in `plans`.
        for race in (self.plain, self.locked):
            self.assertTrue(race["recommended"] <= {"A", "B", "C", None}, race["recommended"])
            self.assertFalse(race["plan_keys"] & {"undercut", "cover"})
        self.assertTrue({pid for src, pid in self.plain["next_stop_sources"] if src == "recommended"} <= {"A", "B", "C"})

    def test_locked_its_countdown_is_the_normal_box_countdown(self):
        lap = self.locked["locked"]
        # The once-a-lap gaps and the new best sectors are said too; they are not about the stop.
        allowed = re.compile(r"^(Box in 3 laps\.|Box next lap\.|Box, box\. Box this lap\.|"
                             r"Box this lap\. .*Rejoin P\d+ in class\.|Tyre warning\. .*|"
                             r"Gap (ahead|behind) .*|Fastest sector \d, .*)$")
        for line in self.locked["said"]:
            self.assertRegex(line, allowed)
            self.assertNotIn("ndercut", line)
        self.assertTrue(any(line.startswith("Box this lap. ") and "New tyres." in line for line in self.locked["said"]))
        self.assertEqual(self.locked["player_stop_lap"], lap)  # into the pits on the undercut's lap

    def test_no_undercut_when_the_gain_does_not_beat_the_gap(self):
        far = undercut_race(target_pace=-2.0, until_lap=11)
        texts = [t for t in far["texts"] if " will be " in t]
        self.assertTrue(texts, far["texts"])
        self.assertRegex(texts[-1], r"^No undercut: #\d+ will be \d+\.\d s ahead at their stop on lap \d+\. "
                                    r"Boxing [123] laps? early (gains|loses) about \d+\.\d s(, give or take \d+\.\d s)?\.$")
        self.assertFalse(far["offers"])

    def test_no_offer_against_a_much_quicker_car_ahead(self):
        # Car 1 laps 1.4 s quicker. The gap at its stop was once worked out from each car's own
        # 5-lap fade line, stretched over 6 laps: 2.0 s against a real 18.5 s, and an undercut
        # was offered that left the player still behind. Now both cars' lap times come from
        # their last laps, carried on at the class fade, and the gap's uncertainty counts too.
        race = undercut_race(seed=9, target_pace=-1.4)
        self.assertFalse([a for _, a, _ in race["offers"] if a["target"]["id"] == 1], race["texts"])
        self.assertFalse(race["ahead"])

    def test_the_gap_at_their_stop_from_recent_laps(self):
        # Five laps each already moved to the lap in progress: their middle, and 1.25 x the
        # spread / root 5 (the standard error of a middle value).
        now, se = uc.pace_now([100.0, 100.2, 99.8, 100.4, 99.6])
        self.assertEqual(now, 100.0)
        self.assertAlmostEqual(se, 1.25 * 0.31623 / 5 ** 0.5, places=4)
        self.assertIsNone(uc.pace_now([100.0, 100.1]))


class ReasonTests(unittest.TestCase):
    def test_tyres_not_changed(self):
        # At the usual wear the Hypercars' first stop keeps the tyres: nothing to undercut with.
        race = undercut_race(wear=1.0, until_lap=11)
        self.assertIn("No undercut: tyres not changed.", race["texts"])
        self.assertFalse(race["offers"])
        self.assertFalse(race["state"]["next_stop"]["take"]["new_tyres"])

    def test_before_the_wear_rate_and_the_laps_are_there(self):
        texts = undercut_race(until_lap=8)["texts"]
        self.assertIn("No undercut: tyre wear not measured yet.", texts)
        self.assertTrue(any(re.match(r"^Need 5 clean laps on this set \([0-4] so far\)\.$", t) for t in texts), texts)
        self.assertLess(texts.index("No undercut: tyre wear not measured yet."),
                        next(i for i, t in enumerate(texts) if t.startswith("Need 5")))

    def test_nothing_in_the_pits_or_after_the_finish(self):
        sim = Simulator(race_minutes=10, seed=1)
        eng = Engineer(log_dir=None)
        while not sim.finished:
            sim.step(1.0)
            state = eng.update(sim.snapshot())
            if state["player"]["in_pit"] and state["undercut"]:
                self.assertIsNone(state["undercut"]["attack"])
                self.assertEqual(state["undercut"]["plans"], [])
        self.assertIsNone(state["undercut"])


def defence_race(seed=1, lock=False):
    """A 60-minute simulated race: car 3 starts just behind the player at much the same pace, but
    uses more energy, so its stints are shorter and it is due in two laps before the player at
    the second stops. Runs to lap 28; returns what was shown and who is ahead then."""
    sim = Simulator(race_minutes=60, seed=seed, exact_pits=True, exact_rival_pits=True, tyre_fade_s=0.4,
                    cold_tyre_s=1.0, fuel_s_per_l=0.02, tyre_wear=2.0)
    p, b = sim.player, sim.cars[3]
    for c in sim.cars:
        c.fade = 0.4
        if c.cls == "Hypercar" and c is not p and c is not b:
            c.pace = p.pace + (3.0 if c.id > 3 else -3.0)
    b.pace, b.eburn = p.pace + 0.1, 8.6
    eng = Engineer(log_dir=None)
    out = {"risks": [], "locked": None, "recommended": set()}
    while not sim.finished:
        sim.step(0.5)
        snap = sim.snapshot()
        state = eng.update(snap)
        sim.follow(eng.orders)
        out["recommended"].add(state["call"]["recommended"])
        d = (state["undercut"] or {}).get("defence") or {}
        if d.get("risk"):
            out["risks"].append((state["player"]["lap"], d, state["undercut"]["plans"], state["next_stop"]["lap"]))
            if lock and out["locked"] is None and d["plan_id"] == "D":
                eng.select_plan("D")
                out["locked"] = d["box_lap"]
        me = next(c for c in snap.cars if c.id == snap.player_id)
        if me.laps >= 27 and me.lap_frac > 0.2:
            bc = next(c for c in snap.cars if c.id == 3)
            out["ahead"] = me.place < bc.place
            out["stops"] = me.pit_stops
            return out
    raise AssertionError("race too short")


class DefenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plain = defence_race(lock=False)
        cls.covered = defence_race(lock=True)

    def test_the_risk_is_shown_with_the_cover(self):
        lap, d, offers, planned = self.plain["risks"][0]
        self.assertRegex(d["text"], RISK)
        self.assertEqual(d["rival"]["id"], 3)
        self.assertLess(d["box_lap"], planned)                  # due before the player's own stop
        self.assertGreater(d["gain_s"] + uc.UNDERCUT_MARGIN_S, d["gap_s"])
        cover = next(o for o in offers if o["id"] == "D")
        self.assertEqual((cover["key"], cover["stops"][0]["lap"]), ("cover", d["box_lap"]))

    def test_covering_keeps_the_place(self):
        self.assertFalse(self.plain["ahead"])                   # not covered: it gets ahead
        self.assertIsNotNone(self.covered["locked"])
        self.assertTrue(self.covered["ahead"])                  # boxed on the same lap: still ahead
        for race in (self.plain, self.covered):
            self.assertTrue(race["recommended"] <= {"A", "B", "C", None})


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pit = (WEB / "pit.html").read_text(encoding="utf-8")
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")

    def test_the_offers_are_cards_and_buttons_to_lock(self):
        self.assertIn("s.plans.concat(offers)", self.main)
        self.assertIn("s.plans.concat((s.undercut || {}).plans || [])", self.pit)
        self.assertIn("$('uc-why').textContent = a && !a.offered && a.text ? a.text : ''", self.main)
        self.assertIn("d.risk && lockedKey !== 'cover' ? d.text : a.offered && lockedKey !== 'undercut' ? a.text", self.pit)

    def test_every_undercut_field_the_pages_read_is_sent(self):
        state = undercut_race(until_lap=12)["state"]
        u = state["undercut"]
        for page in (self.main, self.pit):
            for key in set(re.findall(r"\bf\.([a-z_]+)\b", page)) & {"s_per_lap", "se", "laps", "needed",
                                                                     "fuel_s_per_l", "fuel_from", "cold_tyre_s",
                                                                     "cold_from"}:
                self.assertIn(key, u["fade"])
            for key in set(re.findall(r"\ba\.([a-z_]+)\b", page)) & {"offered", "text"}:
                self.assertIn(key, u["attack"])
            for key in set(re.findall(r"\br\.([a-z_]+)\b", page)) & {"due_lap", "number", "fade_s_per_lap", "fade_from"}:
                self.assertIn(key, u["rivals"][0])
        self.assertIn("plans", u)


class ServerTests(unittest.TestCase):
    def test_the_undercut_and_cover_can_be_locked_over_http(self):
        app = App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None, use_claude=False)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        base = f"http://127.0.0.1:{httpd.server_address[1]}"

        def post(body):
            req = urllib.request.Request(base + "/api/select", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=5) as resp:
                    return resp.status, json.loads(resp.read())
            except urllib.error.HTTPError as err:
                return err.code, json.loads(err.read())

        self.assertEqual(post({"id": "U"}), (200, {"ok": True, "locked": "U"}))
        self.assertEqual(post({"id": "D"}), (200, {"ok": True, "locked": "D"}))
        self.assertEqual(post({"id": "Z"})[0], 400)

    def test_an_offer_no_longer_shown_is_not_locked(self):
        eng = Engineer(log_dir=None)
        eng.select_plan("U")                                    # nothing on offer
        self.assertIsNone(eng._select)


class SimulatorTests(unittest.TestCase):
    def test_the_new_options_are_off_by_default_and_the_race_is_the_same(self):
        plain = Simulator(race_minutes=20, seed=4)
        same = Simulator(race_minutes=20, seed=4, exact_rival_pits=False, tyre_fade_s=0.0, cold_tyre_s=0.0,
                         fuel_s_per_l=0.0, tyre_wear=1.0)
        faded = Simulator(race_minutes=20, seed=4, tyre_fade_s=0.3)
        for _ in range(800):
            for s in (plain, same, faded):
                s.step(0.5)
        snap = lambda s: [(c.laps, round(c.lap_frac, 9), c.pit_stops) for c in s.snapshot().cars]
        self.assertEqual(snap(plain), snap(same))
        self.assertNotEqual(snap(plain), snap(faded))           # the fade does slow them
        self.assertTrue(all(0.85 * 0.3 <= c.fade <= 1.15 * 0.3 for c in faded.cars))

    def test_fade_cold_tyres_and_fuel_weight_on_the_lap_time(self):
        def lap_time(**kw):
            sim = Simulator(race_minutes=20, seed=5, **kw)
            p = sim.player
            while p.laps < 3:
                sim.step(0.05)
            # One lap with no random part: tyres 5 laps old, 50 L on board.
            p.lap_target, p.tyre_age, p.fuel = p.pace, 5.0, 50.0
            p.fade = kw.get("tyre_fade_s", 0.0)
            while p.laps == 3:
                sim.step(0.05)
            return p.last_lap, (50.0 + p.fuel) / 2
        base, _ = lap_time()
        # Tyres 5 to 6 laps old: 5.5 x 0.4 s. And 0.02 s for each litre on board mid-lap.
        self.assertAlmostEqual(lap_time(tyre_fade_s=0.4)[0] - base, 0.4 * 5.5, delta=0.15)
        heavy, mid = lap_time(fuel_s_per_l=0.02)
        self.assertAlmostEqual(heavy - base, 0.02 * mid, delta=0.15)

    def test_rivals_stand_for_what_they_take(self):
        # Car 9 (an LMP2, no virtual energy) on fresh tyres with 30 L in a 75 L tank: the hose and
        # 45 L at 2.2 L/s. Without exact_rival_pits it is the 30 s the rejoin sums assume.
        sim = Simulator(race_minutes=20, seed=4, exact_pits=True, exact_rival_pits=True)
        rival = sim.cars[9]
        self.assertEqual((rival.cls, rival.energy), ("LMP2", None))
        rival.fuel = 30.0
        self.assertAlmostEqual(sim._stop_time(rival), 8.0 + 45.0 / 2.2)
        self.assertEqual(Simulator(race_minutes=20, seed=4, exact_pits=True)._stop_time(rival), 30.0)

    def test_tyre_wear_scales(self):
        sim = Simulator(race_minutes=20, seed=4, tyre_wear=2.0)
        plain = Simulator(race_minutes=20, seed=4)
        self.assertEqual([round(w, 9) for w in sim.player.wear], [round(2 * w, 9) for w in plain.player.wear])


if __name__ == "__main__":
    unittest.main()
