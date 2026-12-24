"""What the Claude calls cost (race_engineer/apicost.py): each answer's usage counted and priced, the
record in the logs folder written and read, the Claude link counting every call it gets an answer to
(the plan picker's, Ask Bernie's and the plan checks', refusals too, failures not), and none of it on
a page the app serves or in the state those pages read.

A fake `anthropic` (tests/test_claude_key.py) and a fake key store: never the network, the registry
or a real key. Every record is in a temporary folder: never the real logs folder."""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from race_engineer import apicost, server, strategist  # noqa: E402
from race_engineer.strategist import MODEL, AskError, Strategist  # noqa: E402

from test_claude_key import KEY, PLANS, SyncThread, answer, fake_store, make_sdk  # noqa: E402

T0 = 1766500000.0      # a fixed clock for the stamps


def usage(inp=0, out=0, read=0, write=0, **extra):
    return SimpleNamespace(input_tokens=inp, output_tokens=out, cache_read_input_tokens=read,
                           cache_creation_input_tokens=write, **extra)


def reply(inp=3000, out=1000, model="claude-opus-5-5", stop="end_turn", text='{"ok": true}', **kw):
    return SimpleNamespace(model=model, stop_reason=stop, usage=usage(inp, out, **kw),
                           content=[SimpleNamespace(type="text", text=text)])


def clock():
    times = iter(T0 + i * 60.0 for i in range(1000))
    return lambda: next(times)


class TempLogs(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.logs = Path(d.name) / "logs"
        self.path = self.logs / apicost.FILE_NAME


class PricingTests(unittest.TestCase):
    def test_a_call_is_costed_from_its_usage(self):
        # Claude Opus 5.5: $4 a million input tokens, $20 output, cache reads $0.20, 5-minute writes $5.
        self.assertEqual(apicost.PRICES[MODEL], (4.00, 20.00, 0.20, 5.00))
        got = apicost.usage_of(reply(3000, 1000))
        self.assertEqual(got, [{"model": "claude-opus-5-5", "input": 3000, "output": 1000, "cache_read": 0,
                                "write_5m": 0, "write_1h": 0, "billed": True}])
        usd, priced = apicost.cost_of(got)
        self.assertAlmostEqual(usd, 0.012 + 0.020)
        self.assertTrue(priced)

    def test_cache_reads_and_writes_at_their_own_rates(self):
        r = reply(1000, 500, read=10_000, write=2_000,
                  cache_creation=SimpleNamespace(ephemeral_5m_input_tokens=1_500, ephemeral_1h_input_tokens=500))
        usd, _ = apicost.cost_of(apicost.usage_of(r))
        # 1000*4 + 500*20 + 10000*0.20 + 1500*5 + 500*8 (an hour's write: twice the input price)
        self.assertAlmostEqual(usd, (4000 + 10_000 + 2_000 + 7_500 + 4_000) / 1e6)

    def test_every_model_the_app_can_meet_has_a_price(self):
        for model in ("claude-opus-5-5", "claude-opus-5-6", "claude-opus-5", "claude-opus-4-8", "claude-sonnet-5-6",
                      "claude-haiku-5-5", "claude-fable-5-2"):
            self.assertIn(model, apicost.PRICES)
        for rates in apicost.PRICES.values():
            self.assertEqual(len(rates), 4)
            self.assertTrue(all(r > 0 for r in rates))

    def test_model_names_as_answers_give_them(self):
        self.assertEqual(apicost.model_key("claude-opus-4-5-20251101"), "claude-opus-4-5")
        self.assertEqual(apicost.model_key("anthropic.claude-opus-5-5"), "claude-opus-5-5")
        self.assertEqual(apicost.model_key("global.anthropic.claude-sonnet-4-6"), "claude-sonnet-4-6")
        self.assertEqual(apicost.model_key(" Claude-Opus-5-5 "), "claude-opus-5-5")
        self.assertIsNone(apicost.model_key(None))
        self.assertIsNone(apicost.model_key(""))

    def test_a_fallback_attempt_is_priced_at_its_own_models_rates(self):
        # The refusal fallback: the asked model declined after some output, the fallback answered. The
        # top-level usage is only the last attempt; usage.iterations has both.
        iterations = [SimpleNamespace(type="message", input_tokens=2000, output_tokens=100),
                      SimpleNamespace(type="fallback_message", input_tokens=2000, output_tokens=800)]
        r = reply(2000, 800, model="claude-opus-4-8", iterations=iterations)
        got = apicost.usage_of(r, MODEL)
        self.assertEqual([a["model"] for a in got], ["claude-opus-5-5", "claude-opus-4-8"])
        usd, priced = apicost.cost_of(got)
        self.assertAlmostEqual(usd, (2000 * 4 + 100 * 20 + 2000 * 5 + 800 * 25) / 1e6)
        self.assertTrue(priced)

    def test_a_refusal_before_any_output_is_free_only_where_anthropic_does_not_bill_it(self):
        # Anthropic's refusal pricing: declined before any output in cyber, cryptanalysis, general_harms
        # or with no category, not billed; in bio, frontier_llm or reasoning_extraction, billed; partway
        # through the output, billed; a category the answer does not give, taken as billed.
        def refusal(category, out=0, details=True):
            r = reply(2000, out, stop="refusal", text="")
            if details:
                r.stop_details = SimpleNamespace(type="refusal", category=category, explanation=None)
            return r
        for category in (None, "cyber", "cryptanalysis", "general_harms"):
            got = apicost.usage_of(refusal(category), MODEL)
            self.assertEqual((got[0]["input"], got[0]["billed"]), (2000, False), category)
            self.assertEqual(apicost.cost_of(got), (0.0, True), category)
        for category in ("bio", "frontier_llm", "reasoning_extraction", "something_new"):
            usd, _ = apicost.cost_of(apicost.usage_of(refusal(category), MODEL))
            self.assertAlmostEqual(usd, 2000 * 4 / 1e6, msg=category)
        usd, _ = apicost.cost_of(apicost.usage_of(refusal("cyber", out=50), MODEL))   # partway: billed
        self.assertAlmostEqual(usd, (2000 * 4 + 50 * 20) / 1e6)
        usd, _ = apicost.cost_of(apicost.usage_of(refusal(None, details=False), MODEL))  # not said: billed
        self.assertAlmostEqual(usd, 2000 * 4 / 1e6)

    def test_a_fallback_after_an_unbilled_refusal_bills_only_the_fallback(self):
        # As Anthropic's own example: the asked model declined before any output (cyber), the fallback
        # answered. The fallback block after the declined attempt names its category.
        iterations = [SimpleNamespace(type="message", model="claude-opus-5-5", input_tokens=20_000, output_tokens=0),
                      SimpleNamespace(type="fallback_message", model="claude-opus-4-8", input_tokens=20_000,
                                      output_tokens=1000)]
        r = reply(20_000, 1000, model="claude-opus-4-8", iterations=iterations)
        r.content.insert(0, SimpleNamespace(type="fallback", trigger=SimpleNamespace(type="refusal", category="cyber")))
        usd, _ = apicost.cost_of(apicost.usage_of(r, MODEL))
        self.assertAlmostEqual(usd, 0.125)                                     # $0 + $0.10 + $0.025
        r.content[0].trigger.category = "bio"                                  # a billed category
        usd, _ = apicost.cost_of(apicost.usage_of(r, MODEL))
        self.assertAlmostEqual(usd, 0.205)                                     # $0.08 + $0.10 + $0.025
        # Two models declined before any output, the third answered: each declined one by its own block.
        iterations.insert(1, SimpleNamespace(type="message", model="claude-opus-5", input_tokens=20_000,
                                             output_tokens=0))
        r.content[0].trigger.category = "cyber"
        r.content.insert(1, SimpleNamespace(type="fallback", trigger=SimpleNamespace(type="refusal", category="bio")))
        got = apicost.usage_of(r, MODEL)
        self.assertEqual([a["billed"] for a in got], [False, True, True])
        usd, _ = apicost.cost_of(got)
        self.assertAlmostEqual(usd, 0.10 + 0.10 + 0.025)                       # Opus 5's $5 input, billed

    def test_a_model_with_no_price_is_counted_and_marked(self):
        usd, priced = apicost.cost_of(apicost.usage_of(reply(model="claude-new-9")))
        self.assertEqual((usd, priced), (0.0, False))

    def test_haikus_long_prompt_rate(self):
        short, _ = apicost.cost_of(apicost.usage_of(reply(100_000, 0, model="claude-haiku-5-5")))
        long, _ = apicost.cost_of(apicost.usage_of(reply(100_001, 0, model="claude-haiku-5-5")))
        self.assertAlmostEqual(short, 0.01)
        self.assertAlmostEqual(long, 100_001 * 0.50 / 1e6)

    def test_no_usage_no_count(self):
        self.assertIsNone(apicost.usage_of(SimpleNamespace(stop_reason="end_turn", content=[])))
        self.assertEqual(apicost.usage_of(SimpleNamespace(usage=usage(), model=MODEL))[0]["input"], 0)

    def test_money(self):
        self.assertEqual(apicost.money(0.0), "$0.00")
        self.assertEqual(apicost.money(0.004), "under $0.01")
        self.assertEqual(apicost.money(0.032), "$0.03")
        self.assertEqual(apicost.money(1234.5), "$1,234.50")


class RecordTests(TempLogs):
    def test_written_and_read(self):
        book = apicost.Book(self.path, clock=clock())
        self.assertFalse(self.path.exists())             # nothing written before a call
        call = book.record(reply(3000, 1000))
        self.assertAlmostEqual(call["usd"], 0.032)
        book.record(reply(1000, 0))
        data = apicost.read(self.path)
        self.assertEqual(data["version"], apicost.VERSION)
        self.assertEqual(data["total"]["calls"], 2)
        self.assertAlmostEqual(data["total"]["usd"], 0.036)
        self.assertEqual(len(data["sessions"]), 1)
        s = data["sessions"][0]
        self.assertEqual((s["calls"], s["input_tokens"], s["output_tokens"]), (2, 4000, 1000))
        self.assertEqual(data["since"], s["started"][:10])

    def test_sessions_kept_apart_and_the_total_counts_them_all(self):
        tick = clock()
        first = apicost.Book(self.path, clock=tick)
        first.record(reply(3000, 1000))
        second = apicost.Book(self.path, clock=tick)
        for _ in range(3):
            second.record(reply(1000, 1000))
        data = apicost.read(self.path)
        self.assertEqual([s["calls"] for s in data["sessions"]], [1, 3])
        self.assertEqual(data["total"]["calls"], 4)
        self.assertAlmostEqual(data["total"]["usd"], 0.032 + 3 * 0.024)
        last, total = apicost.words(data)
        self.assertEqual(last, "Last session: 3 calls, $0.07")
        self.assertRegex(total, r"^Total since \d+ \w{3} \d{4}: 4 calls, \$0\.10$")

    def test_only_the_last_sessions_are_kept_but_the_total_has_every_one(self):
        tick = clock()
        with mock.patch.object(apicost, "KEEP_SESSIONS", 3):
            for _ in range(5):
                apicost.Book(self.path, clock=tick).record(reply(1000, 0))
        data = apicost.read(self.path)
        self.assertEqual(len(data["sessions"]), 3)
        self.assertEqual(data["total"]["calls"], 5)

    def test_numbers_only_never_the_prompt_the_answer_or_the_key(self):
        book = apicost.Book(self.path, clock=clock())
        book.record(reply(text=f'{{"headline": "Box now, {KEY}"}}'))
        text = self.path.read_text(encoding="utf-8")
        self.assertNotIn(KEY, text)
        self.assertNotIn("headline", text)
        self.assertNotIn("Box", text)
        self.assertEqual(set(json.loads(text)), {"version", "since", "total", "sessions"})
        self.assertEqual(set(json.loads(text)["sessions"][0]),
                         {"id", "started", "last", "calls", "usd", "unpriced", *apicost.TOKENS})

    def test_a_broken_record_starts_again_and_a_failed_write_is_kept_for_the_next(self):
        self.logs.mkdir(parents=True)
        self.path.write_text("not json", encoding="utf-8")
        book = apicost.Book(self.path, clock=clock())
        book.record(reply())
        self.assertEqual(apicost.read(self.path)["total"]["calls"], 1)
        with mock.patch.object(apicost, "_write", side_effect=OSError("disk full")):
            self.assertIsNotNone(book.record(reply()))   # counted all the same, never raised
        self.assertEqual(apicost.read(self.path)["total"]["calls"], 1)
        book.record(reply())
        self.assertEqual(apicost.read(self.path)["total"]["calls"], 3)

    def test_a_record_that_cannot_be_read_just_now_is_never_started_again(self):
        book = apicost.Book(self.path, clock=clock())
        for _ in range(3):
            book.record(reply())
        real = Path.read_text

        def held(path, *a, **kw):
            if Path(path) == self.path:
                raise PermissionError("held open by another program")
            return real(path, *a, **kw)
        with mock.patch.object(Path, "read_text", held):
            self.assertIsNotNone(book.record(reply()))   # counted, never raised
            self.assertIsNone(apicost.read(self.path))   # (a reader just sees none)
        data = apicost.read(self.path)
        self.assertEqual(data["total"]["calls"], 3)      # left as it was, not started again with 1
        book.record(reply())
        self.assertEqual(apicost.read(self.path)["total"]["calls"], 5)

    def test_two_books_at_once(self):
        a, b = apicost.Book(self.path), apicost.Book(self.path)
        threads = [threading.Thread(target=lambda bk=bk: [bk.record(reply()) for _ in range(10)]) for bk in (a, b)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        data = apicost.read(self.path)
        self.assertEqual(sorted(s["calls"] for s in data["sessions"]), [10, 10])
        self.assertEqual(data["total"]["calls"], 20)
        self.assertEqual(sorted(p.name for p in self.logs.iterdir()), [apicost.FILE_NAME])   # no lock or temp file left

    def test_a_lock_left_behind_never_stops_the_count(self):
        self.logs.mkdir(parents=True)
        lock = self.logs / (apicost.FILE_NAME + ".lock")
        lock.write_text("", encoding="utf-8")
        old = lock.stat().st_mtime - apicost.LOCK_STALE_S - 5
        os.utime(lock, (old, old))                       # a program that stopped while writing
        apicost.Book(self.path).record(reply())
        self.assertEqual(apicost.read(self.path)["total"]["calls"], 1)
        self.assertFalse(lock.exists())
        lock.write_text("", encoding="utf-8")            # another one writing now, and slow about it
        with mock.patch.object(apicost, "LOCK_WAIT_S", 0.1):
            apicost.Book(self.path).record(reply())
        self.assertEqual(apicost.read(self.path)["total"]["calls"], 2)
        self.assertTrue(lock.exists())                   # (not ours to remove)

    def test_the_words_with_nothing_yet(self):
        self.assertEqual(apicost.words(None), ("No Claude calls counted yet", ""))
        self.assertIsNone(apicost.read(self.path))

    def test_the_words_for_one_call_and_a_model_with_no_price(self):
        book = apicost.Book(self.path, clock=clock())
        book.record(reply(model="claude-new-9"))
        last, total = apicost.words(apicost.read(self.path))
        self.assertEqual(last, "Last session: 1 call, $0.00")
        self.assertTrue(total.endswith(": 1 call, $0.00 (1 call not priced)"), total)


class LinkTests(TempLogs):
    """The Claude link counts every call it gets an answer to."""

    def setUp(self):
        super().setUp()
        self.sdk = make_sdk(reply=reply())
        patcher = mock.patch.dict(sys.modules, {"anthropic": self.sdk})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.link = Strategist(store=fake_store(KEY)[0], environ={}, costs=apicost.Book(self.path, clock=clock()))
        self.assertEqual(self.link.state, "ready")

    def calls(self):
        data = apicost.read(self.path)
        return data["total"]["calls"] if data else 0

    def test_ask_once_is_counted(self):
        self.assertEqual(self.link.ask_once("system", {"type": "object"}, {"lap": 3}, timeout_s=5), {"ok": True})
        self.assertEqual(self.calls(), 1)
        self.assertAlmostEqual(apicost.read(self.path)["total"]["usd"], 0.032)

    def test_the_plan_pickers_call_is_counted(self):
        got = answer()
        got.usage, got.model = usage(2000, 500), MODEL
        self.sdk.reply = got
        with mock.patch.object(strategist.threading, "Thread", SyncThread):
            self.link.maybe_ask({"lap": 5}, PLANS, "lap")
        self.assertEqual(self.link.state, "ready")
        self.assertEqual(self.calls(), 1)

    def test_a_refusal_is_counted_a_failure_is_not(self):
        self.sdk.reply = reply(stop="refusal")
        with self.assertRaises(AskError):
            self.link.ask_once("system", {"type": "object"}, {}, timeout_s=5)
        self.assertEqual(self.calls(), 1)
        self.assertAlmostEqual(apicost.read(self.path)["total"]["usd"], 0.032)   # partway through: billed
        for err in (self.sdk.RateLimitError("slow down"), self.sdk.APIConnectionError("offline"),
                    self.sdk.APITimeoutError("too slow")):
            self.sdk.reply = err
            with self.assertRaises(AskError):
                self.link.ask_once("system", {"type": "object"}, {}, timeout_s=5)
        self.assertEqual(self.calls(), 1)

    def test_a_broken_book_never_breaks_the_call(self):
        self.link.costs = mock.Mock(record=mock.Mock(side_effect=RuntimeError("boom")))
        self.assertEqual(self.link.ask_once("system", {"type": "object"}, {}, timeout_s=5), {"ok": True})
        self.assertEqual(self.link.state, "ready")
        self.link.costs = apicost.Book(self.path)
        with mock.patch.object(apicost, "usage_of", side_effect=RuntimeError("boom")):
            self.assertEqual(self.link.ask_once("system", {"type": "object"}, {}, timeout_s=5), {"ok": True})
        self.assertFalse(self.path.exists())

    def test_a_link_with_no_book_counts_nothing(self):
        self.link.costs = None
        self.link.ask_once("system", {"type": "object"}, {}, timeout_s=5)
        self.assertFalse(self.path.exists())

    def test_the_start_windows_link_keeps_its_own_session_in_the_same_record(self):
        from race_engineer import launcher
        with mock.patch.object(launcher, "API_COSTS", self.path):
            link = launcher.brief_link(True, store=fake_store(KEY)[0])
            self.assertEqual(link.costs.path, self.path)
            link.ask_once("system", {"type": "object"}, {}, timeout_s=5)
        self.assertEqual(self.calls(), 1)


def free_port():
    import socket
    low, _, high = os.environ.get("RACE_ENGINEER_TEST_PORTS", "8780-8789").partition("-")
    for port in range(int(low), int(high or low) + 1):
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise unittest.SkipTest("no free port in RACE_ENGINEER_TEST_PORTS")


class NotOnThePagesTests(TempLogs):
    """The costs are the start window's only: never a page the app serves, never the state they read."""

    def setUp(self):
        super().setUp()
        self.sdk = make_sdk(reply=reply())
        patcher = mock.patch.dict(sys.modules, {"anthropic": self.sdk})
        patcher.start()
        self.addCleanup(patcher.stop)
        from race_engineer.simulator import Simulator
        # The app's own link (a test store and environment: never the real key), as App makes it.
        made = lambda enabled=True: Strategist(enabled=enabled, store=fake_store(KEY)[0], environ={})  # noqa: E731
        with mock.patch.object(server, "Strategist", made):
            self.app = server.App(lambda: Simulator(race_minutes=10, speed=20.0), log_dir=str(self.logs),
                                  voice=False)
        self.addCleanup(self.app.close)

    def test_the_app_counts_its_calls_into_its_logs_folder(self):
        self.assertIsInstance(self.app.strategist.costs, apicost.Book)
        self.assertEqual(self.app.strategist.costs.path, self.path)
        self.app.strategist.ask_once("system", {"type": "object"}, {}, timeout_s=5)
        self.assertEqual(apicost.read(self.path)["total"]["calls"], 1)

    def test_a_link_handed_in_or_switched_off_is_left_alone(self):
        from race_engineer.simulator import Simulator
        handed = Strategist(enabled=False)
        app = server.App(lambda: Simulator(race_minutes=10), log_dir=str(self.logs), strategist=handed, voice=False)
        self.addCleanup(app.close)
        self.assertIsNone(app.strategist.costs)
        off = server.App(lambda: Simulator(race_minutes=10), log_dir=str(self.logs), use_claude=False, voice=False)
        self.addCleanup(off.close)
        self.assertIsNone(off.strategist.costs)

    def test_nothing_about_it_on_any_page_or_in_what_they_read(self):
        for _ in range(3):
            self.app.strategist.ask_once("system", {"type": "object"}, {}, timeout_s=5)
        data = apicost.read(self.path)
        self.assertEqual(data["total"]["calls"], 3)
        session = data["sessions"][0]["id"]
        port = free_port()
        httpd = server.ThreadingHTTPServer(("127.0.0.1", port), server.make_handler(self.app))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        paths = sorted(server.PAGES) + ["/tabs.js", "/tabs.css", "/api/state", "/api/summary", "/api/health",
                                        "/api/claude", "/api/info", "/api/bernie"]
        for path in paths:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=10) as resp:
                    body = resp.read().decode("utf-8", "replace")
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", "replace")
            for word in ("API Costs", "API costs", "api-costs", "apicost", "api_cost", '"usd"', "$0.10", session):
                self.assertNotIn(word, body, f"{word!r} on {path}")
        for blob in (self.app.state_json, self.app.summary_json):
            text = blob.decode("utf-8", "replace")
            self.assertNotIn("usd", text)
            self.assertNotIn("api-costs", text)
        status = json.dumps({"status": self.app.strategist.status, "text": self.app.strategist.text()})
        self.assertNotIn("$", status)

    def test_never_spoken_or_served(self):
        # Only the start window reads the record or words it: what speaks never touches it, and the app
        # (server.py) only hands its Claude link a Book to count into.
        from race_engineer import bernie, claudecheck, engineer, pitcalls, radio, voice
        for module in (bernie, claudecheck, engineer, pitcalls, radio, voice):
            self.assertNotIn("apicost", Path(module.__file__).read_text(encoding="utf-8"), module.__name__)
        source = Path(server.__file__).read_text(encoding="utf-8")
        self.assertNotIn("apicost.words", source)
        self.assertNotIn("apicost.read", source)
        for page in (ROOT / "race_engineer" / "web").glob("*.*"):
            if page.suffix in (".html", ".js", ".css"):
                text = page.read_text(encoding="utf-8")
                self.assertNotIn("API Costs", text, page.name)
                self.assertNotIn("api-costs", text, page.name)


class NoCapTests(unittest.TestCase):
    def test_nothing_limits_the_calls(self):
        source = (ROOT / "race_engineer" / "apicost.py").read_text(encoding="utf-8")
        for word in ("limit_usd", "max_calls", "budget", "cap_usd"):
            self.assertNotIn(word, source)
        self.assertEqual(strategist.MODEL, "claude-opus-5-5")     # the model unchanged


if __name__ == "__main__":
    unittest.main()
