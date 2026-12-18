"""The Claude link after the driver's own incident (strategist.request): the re-check is sent within a
few seconds even when the plans have not changed, is never lost while another call runs, is never
replaced by a lap trigger, is dropped when there are fewer than two plans, at the end of a session
(drop_pending) and at a new session (new_session), is sent once more if the plans move while it runs,
and the answer says which trigger and incident it answered (`checked_incident` stays after it). The
ordinary 20 s rule is unchanged.

A fake `anthropic` module (tests/test_claude_key.py), so nothing goes over the network. Every key
here is an obvious fake."""
import json
import sys
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from race_engineer import strategist  # noqa: E402
from race_engineer.strategist import SYSTEM, URGENT_GAP_S, Strategist  # noqa: E402
from test_claude_key import KEY, PLANS, SyncThread, WithSdk, answer, fake_store  # noqa: E402

REASON = "incident 1: spin on lap 12; tread lost FL 8.0 RL 5.1; damage 0 -> 3; repair 24 s"


class IncidentRecheckTests(WithSdk):
    def setUp(self):
        super().setUp()
        self.s = Strategist(store=fake_store(KEY)[0], environ={})
        patcher = mock.patch.object(strategist.threading, "Thread", SyncThread)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tick(self, trigger="player completed lap 12", plans=PLANS):
        """One pass of the Engineer: maybe_ask, then current()."""
        self.s.maybe_ask({"lap": 12}, plans, trigger)
        return self.s.current(plans)

    def ago(self, seconds):
        """Make the last call have started this many seconds ago."""
        self.s._last_call = time.monotonic() - seconds

    def sent_triggers(self):
        return [json.loads(r["messages"][0]["content"])["trigger"] for r in self.sdk.requests]

    def test_the_gap_is_five_seconds(self):
        self.assertEqual(URGENT_GAP_S, 5.0)
        self.assertEqual(Strategist(enabled=False).min_interval_s, 20.0)

    def test_sent_within_five_seconds_even_with_the_plans_unchanged(self):
        self.tick()
        self.assertEqual(len(self.sdk.requests), 1)
        self.s.request(REASON, 1)
        self.ago(3.0)
        call = self.tick()                               # too soon: kept, and the pages say so
        self.assertEqual(len(self.sdk.requests), 1)
        self.assertEqual(call["rechecking"], 1)
        self.ago(URGENT_GAP_S + 0.1)
        call = self.tick()                               # same plans, same lap trigger: sent all the same
        self.assertEqual(self.sent_triggers(), ["player completed lap 12", REASON])
        self.assertEqual((call["source"], call["trigger"], call["incident"]), ("claude", REASON, 1))
        self.assertIsNone(call["rechecking"])

    def test_not_lost_while_a_call_is_running(self):
        seen = {}

        def reply(kwargs):
            if len(self.sdk.requests) == 1:              # the incident happens while the first call runs
                self.s.request(REASON, 1)
                self.s.maybe_ask({"lap": 12}, PLANS, "player completed lap 12")
                seen["during"] = self.s.current(PLANS)["rechecking"]
            elif len(self.sdk.requests) == 2:            # the re-check itself is running
                seen["running"] = self.s.current(PLANS)["rechecking"]
                seen["thinking"] = self.s.current(PLANS)["thinking"]
            return answer()

        self.sdk.reply = reply
        self.tick("player completed lap 11")
        self.assertEqual(len(self.sdk.requests), 1)      # not sent while busy ...
        self.assertEqual(seen["during"], 1)
        self.assertEqual(self.tick()["rechecking"], 1)   # ... nor straight after, within the gap
        self.ago(URGENT_GAP_S)
        call = self.tick()                               # ... but as soon as the gap is up
        self.assertEqual(self.sent_triggers()[-1], REASON)
        self.assertEqual((seen["running"], seen["thinking"]), (1, True))
        self.assertEqual((call["incident"], call["rechecking"], call["thinking"]), (1, None, False))

    def test_not_overwritten_by_a_lap_trigger(self):
        self.tick("player completed lap 12")
        self.s.request(REASON, 1)
        self.ago(1.0)
        self.tick("player completed lap 13")             # a new lap trigger while it waits
        self.tick("flag changed to YELLOW at 900s")
        self.ago(URGENT_GAP_S + 1)
        self.tick("flag changed to YELLOW at 900s")
        self.assertEqual(self.sent_triggers(), ["player completed lap 12", REASON])
        # The lap trigger of the moment counts as answered by the re-check: not asked again for it.
        self.ago(strategist.Strategist(enabled=False).min_interval_s + 1)
        self.tick("flag changed to YELLOW at 900s")
        self.assertEqual(len(self.sdk.requests), 2)

    def test_dropped_when_there_are_fewer_than_two_plans(self):
        self.s.request(REASON, 1)
        call = self.tick(plans=PLANS[:1])
        self.assertEqual(self.sdk.requests, [])
        self.assertIsNone(call["rechecking"])            # nothing to re-check: not shown as waiting
        self.assertEqual(call["source"], "calculated")
        self.assertIsNone(self.s._pending)
        call = self.tick()                               # two plans again: the old re-check does not turn up
        self.assertEqual(self.sent_triggers(), ["player completed lap 12"])
        self.assertEqual((call["incident"], call["rechecking"], call["checked_incident"]), (None, None, None))

    def test_drop_pending_forgets_a_recheck_not_yet_sent(self):
        self.tick()
        self.s.request(REASON, 1)
        self.assertEqual(self.s.current(PLANS)["rechecking"], 1)
        self.s.drop_pending()
        self.assertIsNone(self.s.current(PLANS)["rechecking"])
        self.ago(60)
        self.tick("player completed lap 13")
        self.assertEqual(self.sent_triggers(), ["player completed lap 12", "player completed lap 13"])

    def test_drop_pending_lets_a_running_recheck_finish_but_not_go_again(self):
        moved = [dict(PLANS[0], stops=[{"lap": 11}]), PLANS[1]]

        def reply(kwargs):
            self.s.maybe_ask({"lap": 12}, moved, "player completed lap 12")   # the plans move meanwhile
            self.s.drop_pending()                                              # and the session ends
            return answer()

        self.sdk.reply = reply
        self.s.request(REASON, 1)
        call = self.tick()
        self.assertEqual(self.sent_triggers(), [REASON])
        self.assertEqual((call["incident"], call["rechecking"]), (1, None))
        self.assertIsNone(self.s._pending)
        self.assertEqual(call["checked_incident"], 1)

    def test_new_session_forgets_the_last_sessions_recheck_and_answer(self):
        self.s.request(REASON, 1)
        self.assertEqual(self.tick()["checked_incident"], 1)
        self.s.request("incident 2: contact on lap 14", 2)
        self.s.new_session()
        call = self.s.current(PLANS)
        self.assertEqual((call["source"], call["rechecking"], call["checked_incident"]), ("calculated", None, None))
        self.assertNotIn("incident", call)
        self.ago(60)
        call = self.tick("player completed lap 1")       # an ordinary call: the old incident 2 is not sent
        self.assertEqual(self.sent_triggers(), [REASON, "player completed lap 1"])
        self.assertEqual((call["incident"], call["checked_incident"]), (None, None))

    def test_new_session_drops_an_answer_still_on_its_way(self):
        def reply(kwargs):
            self.s.new_session()                         # the session changes while the re-check runs
            return answer()

        self.sdk.reply = reply
        self.s.request(REASON, 1)
        call = self.tick()
        self.assertEqual(self.sent_triggers(), [REASON])
        self.assertEqual((call["source"], call["rechecking"], call["checked_incident"], call["thinking"]),
                         ("calculated", None, None, False))
        self.assertIsNone(self.s._pending)

    def test_checked_incident_is_sticky(self):
        call = self.tick("player completed lap 11")
        self.assertIsNone(call["checked_incident"])      # always there, None before any re-check
        self.s.request(REASON, 1)
        self.ago(URGENT_GAP_S)
        self.assertEqual(self.tick()["checked_incident"], 1)
        self.ago(60)
        call = self.tick("player completed lap 13")      # an ordinary answer replaces the re-check's
        self.assertEqual((call["incident"], call["checked_incident"]), (None, 1))
        stale = self.s.current([dict(PLANS[0], stops=[{"lap": 9}]), PLANS[1]])
        self.assertEqual((stale["source"], stale["checked_incident"]), ("calculated", 1))
        self.s.request("incident 2: contact on lap 14", 2)
        self.ago(URGENT_GAP_S)
        self.assertEqual(self.tick()["checked_incident"], 2)

    def test_requeued_once_when_the_plans_move_while_it_runs(self):
        moved = [dict(PLANS[0], stops=[{"lap": 11}]), PLANS[1]]
        again = [dict(PLANS[0], stops=[{"lap": 12}]), PLANS[1]]
        seen = {}

        def reply(kwargs):
            n = len(self.sdk.requests)
            if n == 1:
                self.s.maybe_ask({"lap": 12}, moved, "player completed lap 12")
            elif n == 2:
                self.s.maybe_ask({"lap": 12}, again, "player completed lap 12")
                seen["running"] = self.s.current(again)["rechecking"]
            return answer()

        self.sdk.reply = reply
        self.s.request(REASON, 1)
        call = self.tick()
        self.assertEqual(self.sent_triggers(), [REASON])
        call = self.s.current(moved)
        # The answer was for the old plans: still re-checking incident 1, not yet reported checked.
        self.assertEqual((call["source"], call["rechecking"], call["checked_incident"]), ("calculated", 1, None))
        self.ago(URGENT_GAP_S)
        self.tick(plans=moved)
        self.assertEqual(self.sent_triggers(), [REASON, REASON])
        self.assertEqual(seen["running"], 1)
        # The plans moved again, but it was already sent twice: now it counts as answered.
        call = self.s.current(again)
        self.assertEqual((call["rechecking"], call["checked_incident"]), (None, 1))
        self.assertIsNone(self.s._pending)
        self.ago(60)
        call = self.tick(plans=again)                    # an ordinary call for the new plans, not a third re-check
        self.assertEqual(self.sent_triggers(), [REASON, REASON, "player completed lap 12"])
        self.assertEqual((call["incident"], call["checked_incident"]), (None, 1))

    def test_requeue_attaches_the_incident_to_an_ordinary_request_waiting(self):
        moved = [dict(PLANS[0], stops=[{"lap": 11}]), PLANS[1]]

        def reply(kwargs):
            if len(self.sdk.requests) == 1:
                self.s.maybe_ask({"lap": 12}, moved, "player completed lap 12")
                self.s.request("tyre change seen")       # no incident number of its own
            return answer()

        self.sdk.reply = reply
        self.s.request(REASON, 1)
        self.tick()
        self.assertEqual(self.s._pending, ("tyre change seen", 1))
        self.ago(URGENT_GAP_S)
        call = self.tick(plans=moved)
        self.assertEqual(self.sent_triggers(), [REASON, "tyre change seen"])
        self.assertEqual((call["incident"], call["checked_incident"], call["rechecking"]), (1, 1, None))

    def test_unmoved_plans_are_not_requeued(self):
        self.s.request(REASON, 1)
        call = self.tick()
        self.assertEqual((call["incident"], call["checked_incident"], call["rechecking"]), (1, 1, None))
        self.assertIsNone(self.s._pending)

    def test_sent_after_a_refusal_of_the_same_plans(self):
        self.sdk.reply = types.SimpleNamespace(stop_reason="refusal", content=[], stop_details=None)
        self.tick()
        self.ago(30)
        self.tick()                                      # the same situation: not asked again
        self.assertEqual(len(self.sdk.requests), 1)
        self.sdk.reply = answer()
        self.s.request(REASON, 1)
        call = self.tick()
        self.assertEqual(self.sent_triggers()[-1], REASON)
        self.assertEqual((call["source"], call["incident"]), ("claude", 1))

    def test_a_newer_request_replaces_one_not_yet_sent(self):
        self.tick()
        self.s.request(REASON, 1)
        self.s.request("incident 2: contact on lap 12; damage 3 -> 6", 2)
        self.assertEqual(self.s.current(PLANS)["rechecking"], 2)
        self.s.request("tyre change seen")               # no number: the incident's is kept
        self.ago(URGENT_GAP_S)
        call = self.tick()
        self.assertEqual(self.sent_triggers()[-1], "tyre change seen")
        self.assertEqual(call["incident"], 2)
        self.assertEqual(len(self.sdk.requests), 2)

    def test_a_failed_recheck_is_not_shown_as_running(self):
        self.sdk.reply = self.sdk.RateLimitError("busy")
        self.s.request(REASON, 1)
        call = self.tick()
        self.assertEqual(self.sent_triggers(), [REASON])
        self.assertEqual((call["source"], call["rechecking"], call["thinking"]), ("calculated", None, False))
        self.assertNotIn("incident", call)

    def test_ignored_without_a_claude_link(self):
        off = Strategist(enabled=False)
        off.request(REASON, 1)
        call = off.current(PLANS)
        self.assertEqual((call["source"], call["rechecking"]), ("calculated", None))
        self.assertIsNone(off._pending)

    def test_ordinary_answers_say_their_trigger_and_no_incident(self):
        call = self.tick("flag changed to YELLOW at 900s")
        self.assertEqual((call["trigger"], call["incident"], call["rechecking"]),
                         ("flag changed to YELLOW at 900s", None, None))

    def test_the_twenty_second_rule_still_holds_for_ordinary_triggers(self):
        self.tick("player completed lap 12")
        self.ago(10)
        self.tick("player completed lap 13")
        self.ago(19)
        self.tick("player completed lap 13")
        self.assertEqual(len(self.sdk.requests), 1)
        self.ago(20.5)
        self.tick("player completed lap 13")
        self.assertEqual(self.sent_triggers(), ["player completed lap 12", "player completed lap 13"])
        self.ago(60)
        self.tick("player completed lap 13")             # nothing changed: nothing asked
        self.assertEqual(len(self.sdk.requests), 2)


class SystemPromptTests(unittest.TestCase):
    def test_system_explains_incident_damage_repair_and_uneven_wear(self):
        for words in ("race.incident", "race.damage", "lost_pct", "stops_before", "repair_s", "repair_set",
                      "est_stop_s", "rate_since_hit", "uneven_pct", "tyres.tread_pct", "min_tread_pct",
                      "tyre_risk", "NOT a wear rate", "track position", "headline says what changed"):
            self.assertIn(words, " ".join(SYSTEM.split()))
        self.assertIn("Uneven wear", SYSTEM)
        self.assertNotIn("km/h", SYSTEM)

    def test_no_new_required_answer_fields(self):
        self.assertEqual(strategist.SCHEMA["required"], ["recommended", "headline", "plans", "watch"])

    def test_stop_headlines_say_box_never_pit(self):
        text = " ".join(SYSTEM.split())
        self.assertIn('the headline says "Box", as in "Box for tyres now", never "Pit ..."', text)


class NewEngineerTests(unittest.TestCase):
    """server.App._new_engineer starts the Claude link's new session before the new Engineer."""

    def test_new_engineer_starts_a_new_claude_session(self):
        from race_engineer import server
        order = []
        claude = mock.Mock()
        claude.new_session.side_effect = lambda: order.append("new_session")
        app = types.SimpleNamespace(
            strategist=claude, log_dir=None, tyre_sets=None, team=None, gap_calls=True, sector_calls=True,
            plan_calls=True, traffic_calls=True, radio_calls={k: True for k in server.RADIO_CALLS},
            choose_keys=lambda: {}, speaker=types.SimpleNamespace(last="Box this lap"),
            source=types.SimpleNamespace(session_id=7),
            _queue_results=lambda left=False: order.append(("queued", left)))   # the last race's results file
        with mock.patch.object(server, "Engineer", side_effect=lambda **kw: order.append("engineer") or "E"), \
                mock.patch.object(server, "Radio"), mock.patch.object(server, "PitCalls"), \
                mock.patch.object(server, "Traffic"):
            server.App._new_engineer(app)
        self.assertEqual(order, [("queued", True), "new_session", "engineer"])
        self.assertEqual((app.engineer, app.speaker.last, app._session_id), ("E", None, 7))

    def test_a_strategist_without_new_session_still_works(self):
        from race_engineer import server
        app = types.SimpleNamespace(
            strategist=object(), log_dir=None, tyre_sets=None, team=None, gap_calls=True, sector_calls=True,
            plan_calls=True, traffic_calls=True, radio_calls={k: True for k in server.RADIO_CALLS},
            choose_keys=lambda: {}, speaker=types.SimpleNamespace(last=None), source=None,
            _queue_results=lambda left=False: None)
        with mock.patch.object(server, "Engineer", return_value="E"), mock.patch.object(server, "Radio"), \
                mock.patch.object(server, "PitCalls"), mock.patch.object(server, "Traffic"):
            server.App._new_engineer(app)
        self.assertEqual(app.engineer, "E")


if __name__ == "__main__":
    unittest.main()
