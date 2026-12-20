"""The radio after an incident (radio.py) and Claude's re-check said by the pit calls (pitcalls.py):
a spin, a crash or a lock-up that took tread off the tyres or damaged the car (state["incident"],
hits.py)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer.model import CarSnap, Snapshot  # noqa: E402
from race_engineer.pitcalls import PitCalls, recheck_words  # noqa: E402
from race_engineer.radio import (HELD_ORDER, Radio, damage_head, incident_noun, incident_words,  # noqa: E402
                                 repair_words)
from race_engineer.voice import INFO  # noqa: E402

LENGTH = 5000.0
SPIN = {"n": 1, "open": False, "kind": "spin", "lap": 12, "at_s": 100.0, "ago_s": 10.0,
        "before_pct": [69.3, 69.4, 69.3, 70.2], "after_pct": [61.2, 69.1, 64.1, 70.0],
        "lost_pct": [8.0, 0.2, 5.1, 0.1], "damage_before": 0, "damage_after": 3, "points": None,
        "uneven_pct": 8.8, "stops_before": {}, "current": True}
TREAD = [61.2, 69.1, 64.1, 70.0]
HIT14 = dict(SPIN, lap=14)                  # (lap 12 is a tyre report lap)


def car(frac, laps=11, in_pit=False, speed=200.0):
    return CarSnap(id=1, number="1", driver="", cls="GT3", place=1, laps=laps, lap_frac=frac % 1.0,
                   x=0.0, y=0.0, speed_kph=speed, in_pit=in_pit, last_lap_s=None, best_lap_s=None,
                   last_sectors=None, out=None)


def snap(t, frac=0.3, laps=11, in_pit=False, tread=TREAD):
    return Snapshot(elapsed_s=t, time_left_s=3600, flag="green", yellow_sectors=[False] * 3,
                    cars=[car(frac, laps, in_pit)], player_id=1, fuel_l=50, fuel_capacity_l=100, energy_pct=None,
                    track_name="Test", track_length_m=LENGTH, tyre_tread_pct=list(tread), tyre_compound="Medium",
                    weather=None, extra={})


def state(t, incident=None, tread=TREAD, damage=None, claude="ready", plans=True, call=None, laps=11):
    return {"session": {"elapsed_s": t, "race": True, "finished": False},
            "player": {"id": 1, "lap": laps + 1, "laps_done": laps, "place": 1, "class_place": 1,
                       "in_pit": False, "finished": False},
            "tyres": {"tread_pct": list(tread)}, "rivals": {}, "cars": [],
            "incident": incident, "damage": damage, "claude_status": claude,
            "plans": [{"id": "A", "key": "long"}, {"id": "B", "key": "now"}] if plans else [],
            "call": call or {}}


def run(r, t0, t1, st=None, frac=lambda t: 0.3 + (t % 100) / 400, log=None, laps=11, in_pit=False,
        tread=TREAD):
    """Updates from t0 to t1 (whole seconds); the calls said, as (time, words, tag)."""
    heard = []
    for t in range(t0, t1):
        s = st(t) if callable(st) else state(t, laps=laps)
        r.update(snap(t, frac(t), laps, in_pit, tread), s, log if log is not None else [])
        heard += [(t, str(c), c.tag) for c in r.calls]
    return heard


class FakeStraights:
    """Straights known, with `room` seconds of straight left wherever the car is."""
    runs, known, longest_s = [(0, 10)], True, 20.0

    def __init__(self, room):
        self.room = room

    def note(self, *args):
        pass

    def useful(self):
        return True

    def room_s(self, frac, speed_kph):
        return self.room


DAMAGE_EST = {"level": 5, "repair_s": 25.0, "repair_from": "estimate", "repair_set": None, "optional_s": None}
DAMAGE_GAME = {"level": 3, "repair_s": 23.6, "repair_from": "game", "repair_set": True, "optional_s": None}


class WordsTests(unittest.TestCase):
    def test_spin_with_an_estimated_repair_and_claude(self):
        self.assertEqual(incident_words(SPIN, TREAD, DAMAGE_EST, True, "checking"),
                         "Spin. Front left lost 8 percent, now 61. Rear left lost 5, now 64. Front right 69, "
                         "rear right 70. Repair adds about 25 seconds. Plans re-estimated, Claude is checking them.")

    def test_kinds_repair_and_claude_parts(self):
        contact = dict(SPIN, kind="contact")
        self.assertEqual(incident_words(contact, TREAD, DAMAGE_GAME, True, None),
                         "Contact. Front left lost 8 percent, now 61. Rear left lost 5, now 64. Front right 69, "
                         "rear right 70. Repair adds 24 seconds. Plans re-estimated.")
        tyres = dict(SPIN, kind="tyres", lost_pct=[0.0, 0.0, 6.6, 0.4], damage_after=0)
        self.assertEqual(incident_words(tyres, TREAD, None, True, "checked"),
                         "Tyres took a hit. Rear left lost 7 percent, now 64. Front left 61, front right 69, "
                         "rear right 70. Plans re-estimated, Claude has re-checked them.")
        # No plans: nothing to re-estimate. No tread now: the tread when it settled.
        self.assertEqual(incident_words(SPIN, None, None, False, "checking"),
                         "Spin. Front left lost 8 percent, now 61. Rear left lost 5, now 64. Front right 69, "
                         "rear right 70.")
        # Set not to repair (or nothing to repair): no repair part.
        self.assertEqual(repair_words(dict(DAMAGE_EST, repair_s=0.0, repair_set=False)), "")
        self.assertEqual(repair_words(None), "")
        self.assertEqual(repair_words(dict(DAMAGE_GAME, repair_s=1.2)), "Repair adds 1 second.")

    def test_iracing_measures_the_tread_at_the_stop(self):
        ir = dict(SPIN, kind="tyres", lost_pct=None, before_pct=None, after_pct=None, points=4, damage_before=None,
                  damage_after=None)
        dmg = {"level": None, "repair_s": 31.0, "repair_from": "game", "repair_set": None, "optional_s": 12.0}
        self.assertEqual(incident_words(ir, TREAD, dmg, True, "checking"),
                         "Incident. Tyre wear is measured at the stop. Repair adds 31 seconds. "
                         "Plans re-estimated, Claude is checking them.")
        self.assertEqual(incident_words(dict(ir, kind="spin"), None, None, True, None),
                         "Spin. Tyre wear is measured at the stop. Plans re-estimated.")
        self.assertEqual(incident_noun(ir), "the incident")
        self.assertEqual([incident_noun(dict(SPIN, kind=k)) for k in ("spin", "contact", "tyres")],
                         ["the spin", "the contact", "the hit"])

    def test_damage_with_nothing_hit_is_not_called_contact(self):
        # Barcelona, 18 December 2026: the dent reading went 0 to 1 after a stop, no tread lost,
        # nothing touched, and the call was "Contact. Repair adds about 12 seconds." hits.py now
        # calls that kind "damage" (no impact recorded by the game).
        dent = dict(SPIN, kind="damage", lost_pct=[0.0, 0.0, 0.0, 0.0], damage_before=0, damage_after=1,
                    impact=False, minor=True)
        dmg = {"level": 1, "repair_s": 12.0, "repair_from": "estimate", "repair_set": True, "optional_s": None}
        self.assertEqual(incident_words(dent, TREAD, dmg, False, None),
                         "Body damage, 1 point. Repair adds about 12 seconds.")
        self.assertEqual(incident_words(dent, TREAD, dmg, True, "checked"),
                         "Body damage, 1 point. Repair adds about 12 seconds. "
                         "Plans re-estimated, Claude has re-checked them.")
        self.assertEqual(incident_words(dict(dent, damage_before=2, damage_after=4, minor=False), TREAD, None, False),
                         "Body damage, 2 points.")
        self.assertEqual(damage_head({"kind": "damage"}), "Body damage.")          # the rise not known
        self.assertEqual(incident_noun(dent), "the damage")
        self.assertNotIn("ontact", incident_words(dent, TREAD, dmg, True, "checking"))
        st = state(200, dent, damage=dmg, call={"recommended": "B"})
        self.assertEqual(recheck_words(st, 1), "Plans re-checked after the damage. Plan B recommended.")

    def test_the_incident_goes_first(self):
        self.assertLess(HELD_ORDER["incident"], min(v for k, v in HELD_ORDER.items() if k != "incident"))


class RadioTests(unittest.TestCase):
    def test_said_once_when_it_settles(self):
        r = Radio(lap_calls=False)
        open_ = dict(SPIN, open=True)
        heard = run(r, 100, 105, lambda t: state(t, open_, damage=DAMAGE_EST))
        self.assertEqual(heard, [])                              # still open: nothing yet
        heard = run(r, 105, 200, lambda t: state(t, SPIN, damage=DAMAGE_EST, call={"rechecking": 1}))
        self.assertEqual([h[1:] for h in heard], [
            ("Spin. Front left lost 8 percent, now 61. Rear left lost 5, now 64. Front right 69, rear right 70. "
             "Repair adds about 25 seconds. Plans re-estimated, Claude is checking them.", "incident")])
        self.assertEqual(r.state["incident_said"], 1)
        self.assertIsNone(r.state["incident_pending"])
        # A second incident: said too.
        heard = run(r, 200, 260, lambda t: state(t, dict(SPIN, n=2, kind="contact")))
        self.assertEqual([h[1].split(".")[0] for h in heard], ["Contact"])

    def test_claude_part_says_what_claude_is_doing(self):
        # "checking" only while this incident's re-check waits or runs; "checked" once Claude has
        # answered it (also when that answer has gone stale since: checked_incident); a link that is
        # merely working, with nothing asked, says nothing about Claude.
        for status, call, words in (("Claude link has no key yet", {}, "Plans re-estimated."),
                                    ("Claude link switched off", {}, "Plans re-estimated."),
                                    ("ready", {}, "Plans re-estimated."),
                                    ("ready", {"rechecking": None, "checked_incident": None,
                                               "source": "calculated"}, "Plans re-estimated."),
                                    ("Claude rate limited, retrying later", {"rechecking": 1},
                                     "Plans re-estimated, Claude is checking them."),
                                    ("ready", {"incident": 1, "source": "claude"},
                                     "Plans re-estimated, Claude has re-checked them."),
                                    ("ready", {"incident": None, "source": "calculated", "checked_incident": 1},
                                     "Plans re-estimated, Claude has re-checked them."),
                                    ("ready", {"source": "claude", "checked_incident": 2},
                                     "Plans re-estimated, Claude has re-checked them."),
                                    # Answered, but the plans moved while it ran: asked again.
                                    ("ready", {"incident": 1, "source": "claude", "rechecking": 1},
                                     "Plans re-estimated, Claude is checking them."),
                                    # Another incident's re-check, or Claude's answer to an older one.
                                    ("ready", {"rechecking": 2}, "Plans re-estimated."),
                                    ("ready", {"incident": 0, "source": "claude", "checked_incident": 0},
                                     "Plans re-estimated.")):
            r = Radio(lap_calls=False)
            heard = run(r, 100, 120, lambda t: state(t, SPIN, claude=status, call=call))
            self.assertEqual(len(heard), 1, status)
            self.assertTrue(heard[0][1].endswith(" " + words), (status, call, heard[0][1]))
        # The server's "claude" status ready, with nothing asked: still nothing about Claude.
        r = Radio(lap_calls=False)
        heard = run(r, 100, 120, lambda t: dict(state(t, SPIN, claude=None), claude={"status": "ready"}))
        self.assertTrue(heard[0][1].endswith(" Plans re-estimated."), heard[0][1])

    def test_before_a_waiting_lap_call(self):
        r = Radio()
        r.update(snap(99), state(99), [])
        r._hold("Lap 1:49.3, 4 tenths quicker than last lap.", 99, 60, "lap")
        r._hold("Track temperature down 6 degrees, now 24.", 99, 120, "temps")
        r._busy_until = 104                                        # a car close for a moment
        heard, levels = [], []
        for t in range(100, 160):
            r.update(snap(t, 0.3 + (t % 100) / 400), state(t, SPIN), [])
            heard += [c.tag for c in r.calls]
            levels += [c.priority for c in r.calls]
        self.assertEqual(heard, ["incident", "lap", "temps"])
        self.assertEqual(set(levels), {INFO})

    def test_no_repeat_at_the_next_line(self):
        # The incident said before the line: the wear step it covers (front left under 70) and the
        # lump are not said again over the line.
        r = Radio(lap_calls=False, pace_calls=False)
        log = [{"lap": n, "lap_time_s": 110.0, "clean": True, "pitted": False,
                "tread_pct": [69.3 + 14 - n, 69.4 + 14 - n, 69.3 + 14 - n, 70.2 + 14 - n]} for n in range(9, 14)]
        r.update(snap(99, laps=13), state(99, laps=13), log)
        for e in log:                                              # the laps before: as if heard
            r._wear(e["tread_pct"], 99, e["lap"])
        r._held, r._wear_said = [], r._wear_said | r._wear_pending
        heard = run(r, 100, 105, lambda t: state(t, dict(SPIN, open=True, lap=14), laps=13), log=log, laps=13)
        heard += run(r, 105, 160, lambda t: state(t, HIT14, laps=13), log=log, laps=13)
        self.assertEqual([h[2] for h in heard], ["incident"])
        log.append({"lap": 14, "lap_time_s": 125.0, "clean": False, "pitted": False,
                    "tread_pct": [60.8, 68.4, 63.6, 70.1], "incident": {"n": 1, "kind": "spin"}})
        heard = run(r, 160, 260, lambda t: state(t, HIT14, laps=14), log=log, laps=14)
        self.assertEqual(heard, [])
        # The next lap's wear is judged as usual (the front left under 60 and the rear right under 70
        # are steps of their own).
        log.append({"lap": 15, "lap_time_s": 110.0, "clean": True, "pitted": False,
                    "tread_pct": [59.9, 67.9, 62.9, 68.7]})
        heard = run(r, 260, 300, lambda t: state(t, HIT14, laps=15), log=log, laps=15)
        self.assertEqual([h[1] for h in heard],
                         ["Front left tread down to 59 percent. Rear right down to 69. Front right 68, rear left 63."])

    def test_the_line_while_the_incident_is_open(self):
        # Over the line with the hit still settling: no "lost 8 that lap", the wear call waits, and
        # the incident's call, said first, takes its place.
        r = Radio(lap_calls=False, pace_calls=False)
        log = [{"lap": n, "lap_time_s": 110.0, "clean": True, "pitted": False,
                "tread_pct": [70.3 + 14 - n, 70.4 + 14 - n, 70.3 + 14 - n, 71.2 + 14 - n]} for n in range(9, 14)]
        r.update(snap(99, laps=13), state(99, laps=13), log)
        for e in log:
            r._wear(e["tread_pct"], 99, e["lap"])
        r._held, r._wear_said = [], r._wear_said | r._wear_pending
        opened = dict(HIT14, open=True)
        heard = run(r, 100, 103, lambda t: state(t, opened, laps=13), log=log, laps=13)
        log.append({"lap": 14, "lap_time_s": 125.0, "clean": False, "pitted": False,
                    "tread_pct": [61.2, 69.6, 64.6, 70.4]})
        heard += run(r, 103, 112, lambda t: state(t, opened, laps=14), log=log, laps=14)
        self.assertEqual(heard, [])
        self.assertNotIn("that lap", " ".join(h[0] for h in r._held))
        heard = run(r, 112, 200, lambda t: state(t, HIT14, laps=14), log=log, laps=14)
        self.assertEqual([h[2] for h in heard], ["incident"])

    def test_dropped_at_the_pit_exit(self):
        r = Radio(lap_calls=False)
        r.update(snap(99), state(99), [])
        r._busy_until = 1e9                                        # a close fight up to the stop
        run(r, 100, 110, lambda t: state(t, SPIN))
        self.assertEqual(r.state["incident_pending"], 1)
        run(r, 110, 140, lambda t: state(t, SPIN), in_pit=True)
        r._busy_until = -1
        heard = run(r, 140, 240, lambda t: state(t, SPIN), frac=lambda t: 0.02 + (t - 140) / 400)
        self.assertEqual(heard, [])
        self.assertIsNone(r.state["incident_pending"])

    def test_dropped_with_new_tyres(self):
        r = Radio(lap_calls=False)
        r.update(snap(99), state(99), [])
        r._busy_until = 1e9
        run(r, 100, 110, lambda t: state(t, SPIN))
        r._wear(TREAD, 110, 12)
        r._wear([99, 99, 99, 99], 111, 13)                         # new tyres
        r._busy_until = -1
        self.assertEqual(run(r, 112, 200, lambda t: state(t, SPIN)), [])

    def test_old_news_and_off(self):
        r = Radio(lap_calls=False)
        self.assertEqual(run(r, 100, 160, lambda t: state(t, dict(SPIN, ago_s=400.0))), [])
        r = Radio(lap_calls=False, tyre_calls=False)
        self.assertEqual(run(r, 100, 160, lambda t: state(t, SPIN)), [])

    def test_iracing(self):
        r = Radio(lap_calls=False)
        ir = dict(SPIN, kind="tyres", lost_pct=None, before_pct=None, after_pct=None, points=4)
        dmg = {"level": None, "repair_s": 31.0, "repair_from": "game", "repair_set": None, "optional_s": None}
        heard = run(r, 100, 160, lambda t: state(t, ir, damage=dmg, call={"rechecking": 1}))
        self.assertEqual([h[1] for h in heard], ["Incident. Tyre wear is measured at the stop. Repair adds 31 "
                                                 "seconds. Plans re-estimated, Claude is checking them."])

    def test_shorter_calls_do_not_jump_ahead_of_a_waiting_incident(self):
        # The incident's call is long and waits for a straight with room for it; a wear call, a tyre
        # report and the rest of the lap call would fit the room there is, but wait behind it.
        r = Radio(lap_calls=False, pace_calls=False)
        r.update(snap(99), state(99), [])
        r._straights = FakeStraights(4.0)
        r._hold("Front left tread down to 69 percent.", 99, 300, "wear")
        r._hold("Tyre report. Tread 61, 69, 64, 70.", 99, 300, "tyre_report")
        r._hold("4 tenths quicker than last lap.", 99, 45, "lap")
        self.assertEqual(run(r, 100, 130, lambda t: state(t, SPIN)), [])
        self.assertEqual(r.state["incident_pending"], 1)
        r._straights.room = 30.0                                  # a long straight: the incident first
        heard = run(r, 130, 220, lambda t: state(t, SPIN))
        self.assertEqual([h[2] for h in heard][:1], ["incident"])
        self.assertEqual(sorted(h[2] for h in heard[1:]), ["tyre_report", "wear"])   # (the lap's has gone stale)
        self.assertIsNone(r.state["incident_pending"])

    def test_the_lap_time_is_not_held_by_a_waiting_incident(self):
        r = Radio(pace_calls=False)
        log = [{"lap": n, "lap_time_s": 110.0, "clean": True, "pitted": False} for n in range(9, 12)]
        r.update(snap(99), state(99), log)
        r._straights = FakeStraights(4.0)
        run(r, 100, 105, lambda t: state(t, SPIN), log=log)
        self.assertEqual(r.state["incident_pending"], 1)
        log.append({"lap": 12, "lap_time_s": 109.6, "clean": True, "pitted": False})
        heard = run(r, 105, 125, lambda t: state(t, SPIN, laps=12), log=log, laps=12)
        self.assertEqual([h[2] for h in heard], ["lap_time"])     # at once; the rest of it waits
        self.assertTrue(any(h[3] == "lap" for h in r._held))


class RecheckTests(unittest.TestCase):
    def st(self, t, call, guide=None, radio=None, incident=SPIN, in_pit=False, sets=None):
        return {"session": {"elapsed_s": t, "race": True, "finished": False},
                "player": {"id": 1, "lap": 13, "laps_done": 12, "in_pit": in_pit},
                "cars": [{"id": 1, "frac": 0.4, "pit_stops": 0}], "next_stop": {},
                "tyres": {} if sets is None else {"sets_used": sets},
                "plans": [{"id": "A", "key": "long"}, {"id": "B", "key": "now"}], "guide": guide,
                "call": call, "incident": incident, "radio": radio or {"busy": False}}

    def said(self, pc, make, t0=100, t1=110):
        out = []
        for t in range(t0, t1):
            out += [(str(c), c.urgent) for c in pc.update(make(t))]
        return out

    def test_once_with_the_plan_never_the_headline(self):
        # Claude's headline is free text ("Pit ..." where a spoken stop call says "box"): never read out.
        claude = {"recommended": "B", "source": "claude", "incident": 1, "headline": "Pit for tyres now, rejoin P5."}
        pc = PitCalls(gap_calls=False, sector_calls=False)
        self.assertEqual(self.said(pc, lambda t: self.st(t, claude), 100, 200),
                         [("Plans re-checked after the spin. Plan B recommended.", False)])
        pc = PitCalls(gap_calls=False, sector_calls=False)
        self.assertEqual(self.said(pc, lambda t: self.st(t, claude, incident=dict(SPIN, kind="contact"))),
                         [("Plans re-checked after the contact. Plan B recommended.", False)])
        for headline in ("Stay out.", "BOX NOW", "Pit now", None):
            self.assertEqual(recheck_words(self.st(0, dict(claude, headline=headline)), 1),
                             "Plans re-checked after the spin. Plan B recommended.")
        # No plan recommended: just that they were re-checked. Another incident in the state: "the incident".
        self.assertEqual(recheck_words(self.st(0, dict(claude, recommended=None)), 1),
                         "Plans re-checked after the spin.")
        self.assertEqual(recheck_words(self.st(0, claude, incident=dict(SPIN, n=2)), 1),
                         "Plans re-checked after the incident. Plan B recommended.")

    def test_with_a_locked_plan(self):
        claude = {"recommended": "A", "source": "claude", "incident": 1, "headline": "Stay out."}
        guide = {"key": "long", "name": "Run long"}
        self.assertEqual(recheck_words(self.st(0, claude, guide), 1),
                         "Plans re-checked after the spin. Locked plan still recommended.")
        self.assertEqual(recheck_words(self.st(0, dict(claude, recommended="B"), guide), 1),
                         "Plans re-checked after the spin. Claude now suggests plan B.")
        pc = PitCalls(gap_calls=False, sector_calls=False)
        self.assertEqual(self.said(pc, lambda t: self.st(t, dict(claude, recommended="B"), guide)),
                         [("Plans re-checked after the spin. Claude now suggests plan B.", False)])

    def test_not_before_claude_answers_nor_before_the_radio_says_the_incident(self):
        pc = PitCalls(gap_calls=False, sector_calls=False)
        calc = {"recommended": "A", "source": "calculated", "rechecking": 1}
        self.assertEqual(self.said(pc, lambda t: self.st(t, calc)), [])
        claude = {"recommended": "A", "source": "claude", "incident": 1, "headline": "Stay out."}
        waiting = {"busy": False, "incident_pending": 1}
        self.assertEqual(self.said(pc, lambda t: self.st(t, claude, radio=waiting), 110, 130), [])
        self.assertEqual(self.said(pc, lambda t: self.st(t, claude), 130, 140),
                         [("Plans re-checked after the spin. Plan A recommended.", False)])
        # Kept over the pit stop: not said again.
        self.assertEqual(pc.update(dict(self.st(140, claude), player={"id": 1, "lap": 13, "in_pit": True})), [])
        self.assertEqual(self.said(pc, lambda t: self.st(t, claude), 150, 170), [])

    def test_waits_while_the_radio_is_busy(self):
        pc = PitCalls(gap_calls=False, sector_calls=False)
        claude = {"recommended": "A", "source": "claude", "incident": 1, "headline": "Stay out."}
        self.assertEqual(self.said(pc, lambda t: self.st(t, claude, radio={"busy": True})), [])
        self.assertEqual(len(self.said(pc, lambda t: self.st(t, claude), 110, 120)), 1)

    def test_latched_when_the_answer_shows_said_after_it_goes_stale(self):
        # Claude's answer is current for one update only (the "Pit now" plan's lap moves): the call
        # is made then, with the plan Claude recommended, and said once the radio has said the incident.
        pc = PitCalls(gap_calls=False, sector_calls=False)
        waiting = {"busy": False, "incident_pending": 1}
        claude = {"recommended": "B", "source": "claude", "incident": 1, "rechecking": None, "checked_incident": 1}
        stale = {"recommended": "A", "source": "calculated", "incident": None, "rechecking": None,
                 "checked_incident": 1}
        self.assertEqual(self.said(pc, lambda t: self.st(t, claude if t == 100 else stale, radio=waiting),
                                   100, 120), [])
        self.assertEqual(self.said(pc, lambda t: self.st(t, stale), 120, 140),
                         [("Plans re-checked after the spin. Plan B recommended.", False)])
        self.assertEqual(self.said(pc, lambda t: self.st(t, stale), 140, 200), [])
        # A later ordinary answer from Claude (checked_incident still 1): not said again.
        later = dict(claude, incident=None, recommended="A")
        self.assertEqual(self.said(pc, lambda t: self.st(t, later), 200, 220), [])

    def test_latched_from_checked_incident_with_a_later_claude_answer(self):
        # The re-check's own answer was never seen current; a later ordinary answer from Claude
        # (incident None, checked_incident 1) covers it.
        pc = PitCalls(gap_calls=False, sector_calls=False)
        later = {"recommended": "A", "source": "claude", "incident": None, "rechecking": None, "checked_incident": 1}
        self.assertEqual(self.said(pc, lambda t: self.st(t, later)),
                         [("Plans re-checked after the spin. Plan A recommended.", False)])
        # The calculated call with checked_incident alone: nothing (Claude's answer is not the call).
        pc = PitCalls(gap_calls=False, sector_calls=False)
        calc = dict(later, source="calculated")
        self.assertEqual(self.said(pc, lambda t: self.st(t, calc)), [])

    def test_not_while_it_is_asked_again(self):
        # The plans moved while the re-check ran: it is asked again (rechecking), so its first answer
        # is not said; the second one is.
        pc = PitCalls(gap_calls=False, sector_calls=False)
        first = {"recommended": "A", "source": "claude", "incident": 1, "rechecking": 1, "checked_incident": None}
        self.assertEqual(self.said(pc, lambda t: self.st(t, first)), [])
        second = dict(first, recommended="B", rechecking=None, checked_incident=1)
        self.assertEqual(self.said(pc, lambda t: self.st(t, second), 110, 120),
                         [("Plans re-checked after the spin. Plan B recommended.", False)])
        # Nor for an older incident while a newer one is being re-checked.
        pc = PitCalls(gap_calls=False, sector_calls=False)
        old = {"recommended": "A", "source": "claude", "incident": 1, "rechecking": 2, "checked_incident": 1}
        self.assertEqual(self.said(pc, lambda t: self.st(t, old, incident=dict(SPIN, n=2))), [])

    def test_latch_let_go_after_a_while(self):
        from race_engineer.radio import TYRE_KEEP_S
        pc = PitCalls(gap_calls=False, sector_calls=False)
        claude = {"recommended": "B", "source": "claude", "incident": 1, "rechecking": None, "checked_incident": 1}
        waiting = {"busy": False, "incident_pending": 1}
        end = 100 + int(TYRE_KEEP_S) + 2
        self.assertEqual(self.said(pc, lambda t: self.st(t, claude, radio=waiting), 100, end), [])
        self.assertEqual(self.said(pc, lambda t: self.st(t, claude), end, end + 20), [])

    def test_latch_let_go_with_new_tyres(self):
        pc = PitCalls(gap_calls=False, sector_calls=False)
        claude = {"recommended": "B", "source": "claude", "incident": 1, "rechecking": None, "checked_incident": 1}
        waiting = {"busy": False, "incident_pending": 1}
        self.assertEqual(self.said(pc, lambda t: self.st(t, claude, radio=waiting, sets=1), 100, 110), [])
        self.assertEqual(self.said(pc, lambda t: self.st(t, claude, sets=2), 110, 130), [])

    def test_latch_let_go_at_the_pit_exit(self):
        pc = PitCalls(gap_calls=False, sector_calls=False)
        claude = {"recommended": "B", "source": "claude", "incident": 1, "rechecking": None, "checked_incident": 1}
        waiting = {"busy": False, "incident_pending": 1}
        self.assertEqual(self.said(pc, lambda t: self.st(t, claude, radio=waiting), 100, 110), [])
        self.assertEqual(self.said(pc, lambda t: self.st(t, claude, in_pit=True), 110, 130), [])
        self.assertEqual(self.said(pc, lambda t: self.st(t, claude), 130, 160), [])
        # An answer that came during the stop is not said after it either.
        pc = PitCalls(gap_calls=False, sector_calls=False)
        running = {"recommended": "A", "source": "calculated", "incident": None, "rechecking": 1,
                   "checked_incident": None}
        self.assertEqual(self.said(pc, lambda t: self.st(t, running), 100, 110), [])
        self.assertEqual(self.said(pc, lambda t: self.st(t, claude, in_pit=True), 110, 130), [])
        self.assertEqual(self.said(pc, lambda t: self.st(t, claude), 130, 160), [])
        # A later incident's answer after the stop: said.
        two = dict(claude, incident=2, checked_incident=2)
        self.assertEqual(self.said(pc, lambda t: self.st(t, two, incident=dict(SPIN, n=2)), 160, 180),
                         [("Plans re-checked after the spin. Plan B recommended.", False)])


if __name__ == "__main__":
    unittest.main()
