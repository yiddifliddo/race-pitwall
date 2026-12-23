"""Ask Bernie: Claude's words checked against the app's own figures (race_engineer/claudewords.py,
bernie.validate). Claude makes the call and writes the headline and a short reason; a sentence of the
reason that gives a place, a lap, a car, litres, percent, seconds or tyres the plan as shown does not
have, or says the opposite of it, is dropped and the rest kept; a headline that does gives way to the
app's own ("Box next lap. All New Mediums."); what was dropped goes in the radio log. Fake clocks, a
fake Claude link (nothing is sent anywhere), the voice off, logs in temporary folders only."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tools"))

from race_engineer import bernie, claudewords  # noqa: E402
from race_engineer.server import App  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402
from race_engineer.strategist import Strategist  # noqa: E402
from test_ask_bernie import GOOD, Clock, FakeEngineer, SyncThread, calc, calc_ratio, check  # noqa: E402
import radio_log  # noqa: E402

# The plan GOOD gives on calc() (test_ask_bernie: the app's own sums for Claude's choices): box lap 11,
# 50 L, the two lefts, a 54 s stop (30 s lane, 24 s stand), rejoin P7 (P6 to P8) with #77 1.5 s ahead
# and #33 0.5 s behind, one more stop on lap 32, 14 s slower than plan A.
# The race picture Claude was sent (Engineer.ask_payload's shape, cut down): P5 now, the tread left per
# corner, #12 2.4 s ahead now; and the app's own first plan, which is not the plan shown.
PAYLOAD = {"box_lap": 11,
           "race": {"player": {"lap": 10, "place": 5, "class_place": 5, "fuel_l": 20.0},
                    "tyres": {"wheels": ["FL", "FR", "RL", "RR"], "tread_pct": [31.0, 24.0, 38.5, 52.0]}},
           "cars_around": [{"number": 12, "place": 4, "gap_s": -2.4}],
           "calculated": {"ask": {"stop_s": 52.0, "fuel_l": 42.0, "rejoin": {"place": 3}}},
           "current_plan": {"name": "plan A", "delta_s": 12.0}}


class Link(Strategist):
    """A Claude link that is up with a key, and answers from the test (`answer(payload)`). Nothing is
    sent anywhere."""

    def __init__(self, answer):
        super().__init__(enabled=False)
        self.enabled, self._client, self.state, self.credential = True, object(), "ready", "saved key"
        self.answer = answer

    def maybe_ask(self, summary, plans, trigger):
        pass

    def ask_once(self, system, schema, payload, timeout_s):
        return self.answer(payload)


def checked(data, c=None, context=PAYLOAD):
    """bernie.validate with the app's own sums (test_ask_bernie.check) and the race picture: (the plan,
    what was dropped)."""
    dropped = []
    plan = check(data, c or calc(), context=context, dropped=dropped)
    return plan, dropped


def mediums(c):
    """The calculated plan as Engineer.ask_plan gives it, with the car's tyres named: Mediums on."""
    c["ask"].update(tyre_name="Medium", tyre_kinds=["dry", "wet"], tyre_list=["Medium", "Wet"])
    return c


class SpokenTests(unittest.TestCase):
    def test_numbers_said_in_words(self):
        m = claudewords.SPOKEN
        for said, digits in (("nought point eight one", f"0.81{m}"), ("zero point eight two", f"0.82{m}"),
                             ("out in third", f"out in 3th{m}"), ("twenty-two laps", f"22{m} laps"),
                             ("twenty two laps", f"22{m} laps"), ("half a second", f"0.5{m} seconds"),
                             ("under a second", f"under 1{m} second"), ("a second ahead", f"1{m} second ahead"),
                             ("in second", f"in 2nd{m}"), ("the second stop", f"the 2nd{m} stop"),
                             ("a hundred percent", f"100{m} percent"), ("fifty-four seconds", f"54{m} seconds")):
            with self.subTest(said=said):
                self.assertEqual(claudewords.spoken(said), digits)

    def test_sentences(self):
        self.assertEqual(claudewords.sentences("Ratio 0.81 is right. #12 pits. Rejoin P7!"),
                         ["Ratio 0.81 is right.", "#12 pits.", "Rejoin P7!"])
        self.assertEqual(claudewords.sentences(""), [])
        self.assertEqual(claudewords.sentences(None), [])


class CheckTests(unittest.TestCase):
    def test_a_correct_answer_passes_untouched(self):
        reason = ("The lefts are the worn side. We rejoin about P7 with #77 1.5 seconds ahead. The stop is 54 "
                  "seconds, 14 seconds slower than plan A. One more stop, lap 32.")
        head = "Box next lap, two lefts, out P7."
        plan, dropped = checked(dict(GOOD, headline=head, reason=reason))
        a = plan["ask"]
        self.assertEqual((a["headline"], a["headline_by"], a["reason"]), (head, "claude", reason))
        self.assertEqual(dropped, [])
        self.assertEqual(bernie.head_words(a), "Box next lap · Two lefts, out P7")
        # GOOD itself, as before: Claude's words as written.
        plan, dropped = checked(GOOD)
        self.assertEqual((plan["ask"]["headline"], plan["ask"]["reason"], dropped),
                         (GOOD["headline"], GOOD["reason"], []))

    def test_a_reason_with_a_wrong_place_is_cut_to_the_sentences_that_are_right(self):
        reason = "The lefts are the worn side. We rejoin in P3, clear of the traffic. 50 litres reaches lap 32."
        plan, dropped = checked(dict(GOOD, reason=reason))
        a = plan["ask"]
        self.assertEqual(a["reason"], "The lefts are the worn side. 50 litres reaches lap 32.")
        self.assertEqual(a["headline"], GOOD["headline"])                 # the headline is right: kept
        self.assertEqual(len(dropped), 1)
        self.assertEqual((dropped[0]["part"], dropped[0]["words"]),
                         ("reason", "We rejoin in P3, clear of the traffic."))
        self.assertIn("P3", dropped[0]["why"])
        # Every sentence wrong: no reason at all.
        plan, dropped = checked(dict(GOOD, reason="Out in fifth. 60 litres."))
        self.assertIsNone(plan["ask"]["reason"])
        self.assertEqual([d["words"] for d in dropped], ["Out in fifth.", "60 litres."])
        # Claude's choices and the app's own figures for them stand whatever the words.
        self.assertEqual((plan["ask"]["fuel_l"], plan["ask"]["corners"], plan["ask"]["stop_s"]),
                         (50.0, ["FL", "RL"], 54.0))

    def test_a_wrong_headline_falls_back_to_the_apps(self):
        for head in ("Box next lap, rejoin P3.", "Box now, 48 s stop.", "Box next lap, 8 seconds quicker.",
                     "Box next lap, out in 3rd place.", "Box next lap, position 4.", "Box lap 12, two lefts.",
                     "Box next lap, 62 litres.", "Box next lap, cover #99.", "Box next lap, two fronts.",
                     "Stay out, two lefts.", "Pit next lap, two lefts.",
                     "Box next lap, gain two places on the rejoin."):
            with self.subTest(head=head):
                plan, dropped = checked(dict(GOOD, headline=head))
                a = plan["ask"]
                self.assertEqual((a["headline"], a["headline_by"]), ("Box next lap. Left Tyres. Keep Rights.", "app"))
                self.assertEqual(bernie.head_words(a), "Box next lap")      # the Pit screen: the box words lead
                self.assertEqual([(d["part"], d["words"]) for d in dropped], [("headline", head)])
                self.assertEqual((a["source"], a["fuel_l"], a["corners"]), ("claude", 50.0, ["FL", "RL"]))
                self.assertNotIn("Pit", a["headline"])
        # The app's own headline names the tyres as the box calls do: all four new on Mediums.
        c = mediums(calc())
        own = dict(GOOD, fuel_l=42, corners=list(bernie.WHEELS), next_stop_lap=32, headline="Box next lap, P2.")
        plan, _ = checked(own, c)
        self.assertEqual(plan["ask"]["headline"], "Box next lap. All New Mediums.")
        # Past the line it is worked out on the lap in progress, as the box words are.
        later = bernie._on_lap(plan, 11)
        self.assertEqual(later["ask"]["headline"], "Box this lap. All New Mediums.")
        self.assertEqual(bernie.head_words(later["ask"]), "Box this lap")
        # Claude's own headline is never rewritten on the lap.
        mine, _ = checked(GOOD)
        self.assertEqual(bernie._on_lap(mine, 11)["ask"]["headline"], GOOD["headline"])

    def test_spoken_forms_and_rounding_pass(self):
        for words in ("We rejoin in seventh.", "Out between P6 and P8.",
                      "#77 is about two seconds ahead at the rejoin.",
                      "We come out under a second ahead of #33.", "The stop is fifty-four seconds.",
                      "The stop is about 55 seconds.", "Fourteen seconds slower than plan A, but safer.",
                      "About 50 litres to lap thirty-two.", "#77 a second and a half ahead after the stop.",
                      "Car 77 ahead and car 33 behind at the rejoin.", "Front right 24% left, the worst of the four.",
                      "#12 is 2.4 seconds ahead now.", "Twenty-one laps to the next stop, then nine to the flag."):
            with self.subTest(words=words):
                plan, dropped = checked(dict(GOOD, reason=words))
                self.assertEqual((plan["ask"]["reason"], dropped), (words, []))
        # A fuel-ratio car: the ratio said in words, and the fuel in the game's order.
        c = calc_ratio()
        own = {"fuel_l": None, "energy_to_pct": 100, "corners": list(bernie.WHEELS), "compound": None,
               "repair": False, "next_stop_lap": 40, "headline": "Box next lap, energy to 100 percent.",
               "reason": "Energy to 100 percent, 30 laps. Fuel ratio nought point eight two, 82 litres."}
        plan, dropped = checked(own, c)
        self.assertEqual((plan["ask"]["headline"], plan["ask"]["reason"], dropped),
                         (own["headline"], own["reason"], []))
        # ... and figures past sensible rounding do not.
        for words in ("Fuel ratio nought point nine.", "#77 three seconds ahead after the stop.", "60 litres in."):
            with self.subTest(words=words):
                got = checked(dict(own, reason=words) if "ratio" in words else dict(GOOD, reason=words),
                              c if "ratio" in words else None)
                self.assertIsNone(got[0]["ask"]["reason"])

    def test_a_contradiction_is_dropped(self):
        for words in ("We come out ahead of #77.", "We rejoin with #33 ahead of us.", "This is quicker than plan A.",
                      "We rejoin and gain two places.", "Two more stops after this.", "This is the last stop.",
                      "Stay out for another lap.", "Fit new fronts, the rears last.", "Keep the lefts on.",
                      "All four go on.", "Fresh Mediums for the run to the flag.", "The lefts stay on."):
            with self.subTest(words=words):
                plan, dropped = checked(dict(GOOD, reason="The lefts are the worn side. " + words))
                self.assertEqual(plan["ask"]["reason"], "The lefts are the worn side.")
                self.assertEqual([d["words"] for d in dropped], [words])
        # ... and what agrees with the plan stays: the rights kept on, the lefts changed.
        words = "The rights stay on. Changing the lefts costs less than four."
        self.assertEqual(checked(dict(GOOD, reason=words))[0]["ask"]["reason"], words)
        # The kind of tyre: Mediums kept on with two corners changed is no change to wets.
        c = mediums(calc())
        plan, dropped = checked(dict(GOOD, headline="Box next lap, all new wets."), c)
        self.assertEqual(plan["ask"]["headline"], "Box next lap. Left Mediums. Keep Rights.")   # as the calls say
        plan, dropped = checked(dict(GOOD, headline="Box next lap, left Mediums.",
                                     reason="Wets may be needed later."), c)
        self.assertEqual((plan["ask"]["headline"], plan["ask"]["reason"], dropped),
                         ("Box next lap, left Mediums.", "Wets may be needed later.", []))

    def test_the_wordings_the_check_found(self):
        """Wordings found when the check was checked: each wrong one dropped, each right one kept."""
        c = mediums(calc())
        # Wrong: a lap at the end of a sentence, a place after "come out", "under" far above the
        # figure (the stop is 54 s: nothing of the plan is near 10 s), the last stop with one more.
        for words in ("We stop again on lap 30.", "Next stop lap 35.", "We'll come out third.",
                      "The stop is under 10 seconds.", "We don't need new tyres."):
            with self.subTest(words=words):
                plan, dropped = checked(dict(GOOD, reason=words), c)
                self.assertIsNone(plan["ask"]["reason"])
                self.assertEqual([d["words"] for d in dropped], [words])
        for head in ("Box next lap, last stop.", "Extend, box lap 14."):
            with self.subTest(head=head):
                self.assertEqual(checked(dict(GOOD, headline=head), c)[0]["ask"]["headline_by"], "app")
        # Right: two corners said as a count or a side beside "new tyres", all four said as not needed,
        # a last stop already made, a gap a little under the figure said.
        for words in ("Two fresh tyres on the left.", "New tyres on the left side only.", "Changing all four is not needed.",
                      "No need for all four.", "Not all four, just the lefts.", "Change the lefts rather than the rights.",
                      "The lefts are not as good as the rights.", "Since the last stop the lefts have faded.",
                      "We stop on lap 11 and again on lap 32."):
            with self.subTest(words=words):
                plan, dropped = checked(dict(GOOD, reason=words), c)
                self.assertEqual((plan["ask"]["reason"], dropped), (words, []))
        for head in ("Box next lap, two new Mediums.", "Box next lap, fresh Mediums on the left."):
            with self.subTest(head=head):
                self.assertEqual(checked(dict(GOOD, headline=head), c)[0]["ask"]["headline"], head)
        # All four changed: "not all four" says the opposite.
        own = dict(GOOD, fuel_l=42, corners=list(bernie.WHEELS), next_stop_lap=32,
                   reason="Not all four, just the lefts.")
        self.assertIsNone(checked(own, mediums(calc()))[0]["ask"]["reason"])

    def test_only_the_plan_shown_and_the_race_picture_count(self):
        # The app's own first plan (52 s, 42 L, P3) and the plan in force are not the plan shown.
        for words in ("A 52 second stop.", "42 litres is enough.", "We rejoin P3."):
            with self.subTest(words=words):
                self.assertIsNone(checked(dict(GOOD, reason=words))[0]["ask"]["reason"])
        # Without the race picture its figures are not there to agree with.
        plan, dropped = checked(dict(GOOD, reason="Front right 24% left."), context=None)
        self.assertIsNone(plan["ask"]["reason"])
        # A place from the race picture, outside the rejoin, is the race's own; at the rejoin it is the plan's.
        self.assertEqual(checked(dict(GOOD, reason="#12 is P4 now."))[0]["ask"]["reason"], "#12 is P4 now.")
        self.assertIsNone(checked(dict(GOOD, reason="We rejoin behind #12 in P4."))[0]["ask"]["reason"])

    def test_rival_names_are_words_not_figures(self):
        # (A made-up name.) A name stays as written; a sentence with a wrong figure goes whole.
        reason = "Alex Example in #77 rejoins just ahead of us. Alex Example is 9 seconds clear after the stop."
        plan, dropped = checked(dict(GOOD, reason=reason))
        self.assertEqual(plan["ask"]["reason"], "Alex Example in #77 rejoins just ahead of us.")
        self.assertEqual(dropped[0]["words"], "Alex Example is 9 seconds clear after the stop.")
        # A number in a car's name is no figure.
        words = "The Porsche 963 behind is slow on old tyres."
        self.assertEqual(checked(dict(GOOD, reason=words))[0]["ask"]["reason"], words)


class LogTests(unittest.TestCase):
    def answer(self, payload):
        return dict(GOOD, headline="Box next lap, rejoin P2.",
                    reason="The lefts are the worn side. We rejoin in P2. 50 litres reaches lap 32.")

    def test_what_was_dropped_is_a_reworded_event(self):
        b = bernie.AskBernie(on=True, strategist=Link(self.answer), clock=Clock(), thread=SyncThread)
        self.assertEqual(b.press(), "ask")
        got = b.tick(FakeEngineer(calc()))
        self.assertEqual(got["source"], "claude")
        a = got["plan"]["ask"]
        self.assertEqual(a["headline"], "Box next lap. Left Tyres. Keep Rights.")
        self.assertEqual(a["reason"], "The lefts are the worn side. 50 litres reaches lap 32.")
        self.assertNotIn("P2", got["words"])
        self.assertEqual(b.state(10)["plan"]["head"], "Box next lap")
        events = b.take_events()
        self.assertEqual([e["what"] for e in events], ["reworded"])
        ev = events[0]
        self.assertEqual((ev["source"], ev["box_lap"], ev["headline"]), ("claude", 11, "app"))
        self.assertEqual([(d["part"], d["words"]) for d in ev["dropped"]],
                         [("headline", "Box next lap, rejoin P2."), ("reason", "We rejoin in P2.")])
        report = radio_log.bernie_report([dict(ev, event="bernie", lap=10)])
        self.assertEqual(len(report), 2)
        self.assertIn("headline replaced by the app's", report[0])
        self.assertIn('"We rejoin in P2."', report[1])
        # Words that all agree: no event.
        b = bernie.AskBernie(on=True, strategist=Link(lambda p: GOOD), clock=Clock(), thread=SyncThread)
        b.press()
        b.tick(FakeEngineer(calc()))
        self.assertEqual(b.take_events(), [])

    def test_in_the_radio_log_of_a_race(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        folder = Path(d.name)
        app = App(lambda: Simulator(race_minutes=30, speed=1000), log_dir=str(folder / "logs"),
                  use_claude=False, strategist=Strategist(enabled=False), voice=False,
                  settings_path=folder / "settings.json")
        self.addCleanup(app.close)
        said = []
        app.speaker.say = lambda text, urgent=True, even_if_off=False, **kw: said.append(str(text)) or True
        log = folder / "radio.jsonl"
        app.radio_log.live(lambda: (log, {"type": "session", "track": "test"}))
        self.addCleanup(lambda: app.radio_log.close())                   # before the folder goes

        def answer(payload):
            a = payload["calculated"]["ask"]
            far = (payload["race"]["player"]["place"] or 1) + 20         # never where the car rejoins
            return {"fuel_l": a["fuel_l"], "energy_to_pct": a["energy_to_pct"], "corners": a["corners"],
                    "compound": None, "repair": a["repair"], "next_stop_lap": a["next_stop_lap"],
                    "headline": "Box next lap.", "reason": f"Same fill as planned. We rejoin in P{far}."}
        app.bernie.strategist, app.bernie.thread = Link(answer), SyncThread
        for _ in range(20000):
            state = app.engineer.update(app.source.poll())
            if state["plans"] and state["player"].get("laps_done", 0) >= 2 and not state["player"].get("in_pit"):
                break
        self.assertEqual(app.key_action("ask"), (True, "We are checking."))
        app._bernie_tick()
        rows = radio_log.read_bernie(log)
        self.assertEqual([r["what"] for r in rows], ["ask", "reworded", "answer"])
        self.assertEqual(rows[2]["source"], "claude")
        self.assertEqual(rows[2]["reason"], "Same fill as planned.")       # the reason as shown
        self.assertEqual(rows[1]["dropped"][0]["part"], "reason")
        self.assertTrue(rows[1]["dropped"][0]["words"].startswith("We rejoin in P"))
        self.assertIn("reason: sentence dropped", radio_log.bernie_report(rows)[1])


if __name__ == "__main__":
    unittest.main()
