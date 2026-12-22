"""Adding the Claude link's API key: the key store (a fake registry, never the real one), where the
credentials come from, using a new key at once, the request sent to claude-opus-5-5 (a fake
`anthropic` module, so the real package is not needed and nothing goes over the network),
refusals, every rule of POST /api/claude, the Setup page's panel and tools/setup_claude.py.

Every key here is an obvious fake. None of them may ever appear in a reply, an error or the console."""
import contextlib
import importlib.util
import io
import json
import os
import socket
import sys
import threading
import types
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import claude_key, server, strategist  # noqa: E402
from race_engineer.claude_key import ENV_NAME  # noqa: E402
from race_engineer.model import SourceNotReady  # noqa: E402
from race_engineer.server import App, make_handler  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402
from race_engineer.strategist import CRED_ENV, CRED_SAVED, CRED_SIGNIN, MODEL, Strategist  # noqa: E402

KEY = "sk-ant-test-0000-aaaaaaaaaaaaaaaaaaaa"
OTHER = "sk-ant-test-0000-bbbbbbbbbbbbbbbbbbbb"
ENV_KEY = "sk-ant-test-0000-cccccccccccccccccccc"
KEYS = (KEY, OTHER, ENV_KEY)


def _ports():
    """The only ports these tests may use: 8780-8789, or RACE_ENGINEER_TEST_PORTS ("8770-8779")
    when another program on this PC has those."""
    first, _, last = os.environ.get("RACE_ENGINEER_TEST_PORTS", "8780-8789").partition("-")
    return range(int(first), int(last or first) + 1)


PORTS = _ports()


# --- fakes -----------------------------------------------------------------------------------

class FakeWinreg:
    """Just enough of winreg for HKEY_CURRENT_USER\\Environment."""
    HKEY_CURRENT_USER = "HKCU"
    KEY_READ, KEY_SET_VALUE = 0x20019, 0x0002
    REG_SZ, REG_EXPAND_SZ, REG_DWORD = 1, 2, 4

    def __init__(self, values=None):
        self.values = dict(values or {})
        self.opened = []

    def OpenKey(self, root, sub, reserved=0, access=0):
        self.opened.append((root, sub, access))
        return contextlib.nullcontext("handle")

    def QueryValueEx(self, handle, name):
        if name not in self.values:
            raise FileNotFoundError(2, "The system cannot find the file specified")
        return self.values[name]

    def SetValueEx(self, handle, name, reserved, kind, value):
        self.values[name] = (value, kind)

    def DeleteValue(self, handle, name):
        if name not in self.values:
            raise FileNotFoundError(2, "The system cannot find the file specified")
        del self.values[name]


def fake_store(value=None, kind=FakeWinreg.REG_SZ):
    reg = FakeWinreg({ENV_NAME: (value, kind)} if value else {})
    broadcasts = []
    store = claude_key.RegistryStore(winreg=reg, broadcast=lambda: broadcasts.append(1))
    return store, reg, broadcasts


class BrokenStore:
    def read(self):
        raise PermissionError(5, "Access is denied")

    def save(self, key):
        raise PermissionError(5, "Access is denied")

    def remove(self):
        raise PermissionError(5, "Access is denied")


def make_sdk(*, retrieve_error=None, construct_error=None, reply=None):
    """A stand-in for the `anthropic` module: its error classes in the real hierarchy, a client
    that records what it was given, models.retrieve and beta.messages.create."""
    m = types.ModuleType("anthropic")
    m.__version__ = "0.0.0-fake"

    class AnthropicError(Exception):
        pass

    class APIError(AnthropicError):
        pass

    class APIStatusError(APIError):
        status_code = 500

        def __init__(self, message="error", status_code=None):
            super().__init__(message)
            if status_code is not None:
                self.status_code = status_code

    def status(name, code):
        return type(name, (APIStatusError,), {"status_code": code})

    class APIConnectionError(APIError):
        pass

    m.AnthropicError, m.APIError, m.APIStatusError, m.APIConnectionError = (
        AnthropicError, APIError, APIStatusError, APIConnectionError)
    m.APITimeoutError = type("APITimeoutError", (APIConnectionError,), {})
    m.BadRequestError = status("BadRequestError", 400)
    m.AuthenticationError = status("AuthenticationError", 401)
    m.PermissionDeniedError = status("PermissionDeniedError", 403)
    m.NotFoundError = status("NotFoundError", 404)
    m.RateLimitError = status("RateLimitError", 429)
    m.InternalServerError = status("InternalServerError", 500)
    m.clients, m.requests, m.retrieved = [], [], []
    m.retrieve_error, m.reply = retrieve_error, reply

    class Anthropic:
        def __init__(self, *, api_key=None, auth_token=None, timeout=None, max_retries=None):
            if construct_error is not None:
                raise construct_error
            self.api_key, self.auth_token = api_key, auth_token
            self.models = types.SimpleNamespace(retrieve=self._retrieve)
            self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(create=self._create))
            m.clients.append(self)

        def _retrieve(self, model):
            m.retrieved.append((self.api_key, model))
            if m.retrieve_error is not None:
                raise m.retrieve_error
            return types.SimpleNamespace(id=model)

        def _create(self, **kwargs):
            m.requests.append(kwargs)
            got = m.reply(kwargs) if callable(m.reply) else m.reply
            if isinstance(got, BaseException):
                raise got
            return got

    m.Anthropic = Anthropic
    return m


def old_sdk(**kwargs):
    """A fake `anthropic` too old for the app's request: its beta.messages.create takes named
    arguments only, and no `fallbacks`, so Python itself raises the TypeError a real one would."""
    sdk = make_sdk(**kwargs)
    original = sdk.Anthropic.__init__

    def init(self, **kw):
        original(self, **kw)

        def create(*, model, max_tokens, messages, system=None, betas=None, output_config=None):
            return self._create(model=model, max_tokens=max_tokens, messages=messages, system=system,
                                betas=betas, output_config=output_config)
        self.beta.messages.create = create
    sdk.Anthropic.__init__ = init
    return sdk


def billing_error(sdk):
    """A 402 billing_error: the Python package has no class of its own for it."""
    exc = sdk.APIStatusError("Your credit balance is too low", status_code=402)
    exc.type = "billing_error"
    return exc


def answer(recommended="B", stop_reason="end_turn"):
    data = {"recommended": recommended, "headline": f"Plan {recommended}.", "watch": "a yellow",
            "plans": [{"id": "A", "verdict": "viable", "reason": "Earlier."},
                      {"id": "B", "verdict": "recommended", "reason": "Later."}]}
    return types.SimpleNamespace(stop_reason=stop_reason, content=[
        types.SimpleNamespace(type="thinking", thinking=""),
        types.SimpleNamespace(type="text", text=json.dumps(data))])


PLANS = [{"id": "A", "key": "now", "name": "Pit now", "stops": [{"lap": 10}], "save_pct": 0, "est_time_cost_s": 30.0},
         {"id": "B", "key": "late", "name": "Pit late", "stops": [{"lap": 14}], "save_pct": 0, "est_time_cost_s": 35.0}]


class SyncThread:
    """threading.Thread that runs its target at once, so a call can be checked straight after."""

    def __init__(self, target, args=(), daemon=None):
        self.target, self.args = target, args

    def start(self):
        self.target(*self.args)


def ask(s: Strategist, trigger="lap"):
    with mock.patch.object(strategist.threading, "Thread", SyncThread):
        s.maybe_ask({"lap": 5}, PLANS, trigger)


class WithSdk(unittest.TestCase):
    """Each test gets a fake `anthropic` in sys.modules (or none at all with sdk=None)."""
    sdk_kwargs: dict = {}

    def use_sdk(self, sdk):
        patcher = mock.patch.dict(sys.modules, {"anthropic": sdk})
        patcher.start()
        self.addCleanup(patcher.stop)
        return sdk

    def setUp(self):
        self.sdk = self.use_sdk(make_sdk(reply=answer()))


# --- the store ---------------------------------------------------------------------------------

class StoreTests(unittest.TestCase):
    def test_save_writes_the_user_environment_and_tells_windows(self):
        store, reg, broadcasts = fake_store()
        store.save(KEY)
        self.assertEqual(reg.values[ENV_NAME], (KEY, reg.REG_SZ))
        self.assertEqual(broadcasts, [1])
        root, sub, access = reg.opened[-1]
        self.assertEqual((root, sub), ("HKCU", "Environment"))
        self.assertTrue(access & reg.KEY_SET_VALUE)
        self.assertEqual(store.read(), KEY)

    def test_save_keeps_the_kind_a_value_made_by_hand_has(self):
        store, reg, _ = fake_store(OTHER, kind=FakeWinreg.REG_EXPAND_SZ)
        store.save(KEY)
        self.assertEqual(reg.values[ENV_NAME], (KEY, reg.REG_EXPAND_SZ))

    def test_an_odd_kind_becomes_a_string(self):
        store, reg, _ = fake_store(OTHER, kind=FakeWinreg.REG_DWORD)
        store.save(KEY)
        self.assertEqual(reg.values[ENV_NAME][1], reg.REG_SZ)

    def test_read_with_nothing_saved(self):
        self.assertIsNone(fake_store()[0].read())
        self.assertIsNone(fake_store("   ")[0].read())

    def test_remove(self):
        store, reg, broadcasts = fake_store(KEY)
        self.assertTrue(store.remove())
        self.assertNotIn(ENV_NAME, reg.values)
        self.assertEqual(broadcasts, [1])
        self.assertFalse(store.remove())                 # nothing left: no second message to Windows
        self.assertEqual(broadcasts, [1])

    def test_a_bad_key_is_never_written(self):
        store, reg, broadcasts = fake_store()
        for bad in ("short", KEY + " x", KEY + "\n", "x" * 301, None):
            with self.assertRaises(ValueError):
                store.save(bad)
        self.assertEqual(reg.values, {})
        self.assertEqual(broadcasts, [])

    def test_not_windows_says_so(self):
        store = claude_key.default_store("linux")
        self.assertIsNone(store.read())
        for act in (lambda: store.save(KEY), store.remove):
            with self.assertRaises(claude_key.NotSupported) as cm:
                act()
            self.assertIn("only supported on Windows", str(cm.exception))

    def test_the_broadcast_never_raises(self):
        with mock.patch("ctypes.WinDLL", side_effect=OSError("no user32"), create=True):
            claude_key.broadcast_environment_change()

    def test_key_format(self):
        self.assertTrue(claude_key.valid_format("a" * 20))
        self.assertTrue(claude_key.valid_format("a" * 300))
        self.assertTrue(claude_key.valid_format(KEY))
        for bad in ("a" * 19, "a" * 301, "a" * 19 + " ", "a" * 20 + "\n", "a\tbbbbbbbbbbbbbbbbbbbbb", "é" * 25,
                    None, 12345678901234567890123, ["a" * 25]):
            self.assertFalse(claude_key.valid_format(bad), repr(bad))


class CheckKeyTests(unittest.TestCase):
    def check(self, error=None):
        sdk = make_sdk(retrieve_error=error)
        outcome, message = claude_key.check_key(KEY, sdk, MODEL)
        self.assertNotIn(KEY, message)
        return outcome, message, sdk

    def test_accepted(self):
        outcome, _, sdk = self.check()
        self.assertEqual(outcome, "ok")
        self.assertEqual(sdk.retrieved, [(KEY, MODEL)])  # the free model look-up, with the key given
        self.assertEqual(sdk.requests, [])               # no message: no tokens spent

    def test_not_accepted(self):
        sdk = make_sdk()
        for error in (sdk.AuthenticationError("invalid x-api-key"), sdk.PermissionDeniedError("no")):
            sdk.retrieve_error = error
            self.assertEqual(claude_key.check_key(KEY, sdk, MODEL), ("rejected", "Anthropic did not accept that key"))

    def test_no_internet(self):
        sdk = make_sdk()
        for error in (sdk.APIConnectionError("down"), sdk.APITimeoutError("slow")):
            sdk.retrieve_error = error
            outcome, message = claude_key.check_key(KEY, sdk, MODEL)
            self.assertEqual(outcome, "unreachable")
            self.assertEqual(message, "Could not reach Anthropic to check the key - try again")

    def test_package_missing(self):
        outcome, message = claude_key.check_key(KEY, None, MODEL)
        self.assertEqual(outcome, "not_installed")
        self.assertIn('double-click "Set up Claude link.bat"', message)

    def test_no_credit_says_so(self):
        # A 402 is not "try again": trying again will not help until credit is added.
        sdk = make_sdk()
        for error in (billing_error(sdk), sdk.APIStatusError("x", status_code=402)):
            sdk.retrieve_error = error
            outcome, message = claude_key.check_key(KEY, sdk, MODEL)
            self.assertEqual((outcome, message), ("error", claude_key.NO_CREDIT))
            self.assertNotIn("try again", message)
        tagged = sdk.APIStatusError("x", status_code=400)
        tagged.type = "billing_error"
        self.assertTrue(claude_key.is_billing_error(tagged))
        self.assertFalse(claude_key.is_billing_error(sdk.InternalServerError("x")))

    def test_a_package_too_old_for_the_request(self):
        request = strategist.request_params("{}", "low")
        self.assertFalse(claude_key.package_too_old(make_sdk(), request))      # takes **kwargs
        old = old_sdk()
        self.assertTrue(claude_key.package_too_old(old, request))              # no `fallbacks`
        self.assertFalse(claude_key.package_too_old(old, {k: v for k, v in request.items()
                                                          if k != "fallbacks"}))
        self.assertEqual((old.requests, old.retrieved), ([], []))              # nothing is sent
        for k in KEYS:
            self.assertNotIn(k, [c.api_key for c in old.clients])               # never a real key
        broken = make_sdk(construct_error=RuntimeError("cannot tell"))
        self.assertFalse(claude_key.package_too_old(broken, request))

    def test_anything_else_is_not_saved_and_hides_the_message(self):
        sdk = make_sdk()
        for error in (sdk.InternalServerError("oops"), sdk.RateLimitError("busy"), sdk.NotFoundError("model"),
                      RuntimeError(f"something about {KEY}")):
            sdk.retrieve_error = error
            outcome, message = claude_key.check_key(KEY, sdk, MODEL)
            self.assertEqual(outcome, "error")
            self.assertNotIn(KEY, message)


# --- where the credentials come from ---------------------------------------------------------------

class ResolveTests(unittest.TestCase):
    def test_order(self):
        saved = fake_store(KEY)[0]
        self.assertEqual(strategist.resolve_credentials({ENV_NAME: ENV_KEY}, saved), (CRED_ENV, None))
        self.assertEqual(strategist.resolve_credentials({ENV_NAME: KEY}, saved), (CRED_SAVED, None))
        self.assertEqual(strategist.resolve_credentials({}, saved), (CRED_SAVED, KEY))
        self.assertEqual(strategist.resolve_credentials({ENV_NAME: ""}, fake_store()[0]), (None, None))
        self.assertEqual(strategist.resolve_credentials({}, BrokenStore()), (None, None))


class CredentialTests(WithSdk):
    def make(self, environ=None, saved=None):
        store, reg, _ = fake_store(saved)
        return Strategist(store=store, environ={} if environ is None else environ), reg

    def test_key_in_the_environment_is_left_to_the_package(self):
        s, _ = self.make({ENV_NAME: ENV_KEY})
        self.assertEqual((s.state, s.credential), ("ready", CRED_ENV))
        self.assertIsNone(self.sdk.clients[-1].api_key)
        self.assertEqual(s.startup_text(), "ready (key in this app's environment)")

    def test_saved_key_is_read_from_the_registry(self):
        s, _ = self.make(saved=KEY)
        self.assertEqual((s.state, s.credential), ("ready", CRED_SAVED))
        self.assertEqual(self.sdk.clients[-1].api_key, KEY)
        self.assertEqual(s.text(), "Ready (saved key)")
        self.assertEqual(s.startup_text(), "ready (saved key)")

    def test_nothing_found_tries_a_sign_in_at_the_first_call(self):
        s, _ = self.make()
        self.assertEqual((s.state, s.credential), ("no_key", None))
        self.assertTrue(s.available)
        self.assertEqual(s.text(), "No key yet")
        self.assertEqual(s.startup_text(), 'no key - add one on the Setup page or double-click "Set up Claude link.bat"')
        ask(s)
        self.assertEqual((s.state, s.credential), ("ready", CRED_SIGNIN))
        self.assertEqual(s.current(PLANS)["source"], "claude")

    def test_nothing_found_and_no_sign_in_stops_asking(self):
        self.sdk.reply = TypeError("Could not resolve authentication method. Expected either api_key or auth_token")
        s, _ = self.make()
        ask(s)
        self.assertEqual((s.state, s.credential, s.available), ("no_key", None, False))
        self.assertEqual(s.current(PLANS)["source"], "calculated")

    def test_package_that_finds_no_credentials_at_start(self):
        self.use_sdk(make_sdk(construct_error=make_sdk().AnthropicError("no credentials")))
        s, _ = self.make()
        self.assertEqual((s.state, s.available), ("no_key", False))

    def test_auth_token_counts_as_a_sign_in(self):
        sdk = make_sdk()
        original = sdk.Anthropic.__init__

        def with_token(self, **kw):
            original(self, **kw)
            self.auth_token = "token-from-a-sign-in"
        sdk.Anthropic.__init__ = with_token
        self.use_sdk(sdk)
        s, _ = self.make()
        self.assertEqual((s.state, s.credential), ("ready", CRED_SIGNIN))

    def test_package_not_installed(self):
        self.use_sdk(None)
        s, _ = self.make(saved=KEY)
        self.assertEqual(s.state, "not_installed")
        self.assertFalse(s.info()["installed"])
        self.assertEqual(s.text(), 'Claude\'s package not installed: double-click "Set up Claude link.bat"')
        self.assertEqual(s.startup_text(), 'package not installed - double-click "Set up Claude link.bat"')
        self.assertIn('double-click "Set up Claude link.bat"', s.status)

    def test_switched_off(self):
        store, reg, _ = fake_store(KEY)
        s = Strategist(enabled=False, store=store, environ={})
        self.assertEqual((s.state, s.text(), s.status), ("off", "Off (--no-claude)", "Claude link switched off"))
        self.assertEqual(s.startup_text(), "Claude link switched off")
        self.assertEqual(s.save_key(KEY)[0], 409)
        self.assertEqual(reg.values[ENV_NAME][0], KEY)

    def test_info_never_holds_the_key(self):
        for env, saved in (({ENV_NAME: ENV_KEY}, None), ({}, KEY), ({}, None)):
            s, _ = self.make(env, saved)
            info = s.info()
            self.assertEqual(set(info), {"installed", "sdk_version", "credential", "status", "model",
                                         "last_error", "text"})
            self.assertEqual(info["model"], "claude-opus-5-5")
            self.assertEqual(info["sdk_version"], "0.0.0-fake")
            dumped = json.dumps(info) + s.status + s.startup_text()
            for k in KEYS:
                self.assertNotIn(k, dumped)


# --- a key added while the app runs ----------------------------------------------------------------

class RuntimeKeyTests(WithSdk):
    def test_save_key_checks_saves_and_uses_it_at_once(self):
        store, reg, broadcasts = fake_store()
        s = Strategist(store=store, environ={})
        self.sdk.reply = TypeError("Could not resolve authentication method")
        ask(s)
        self.assertFalse(s.available)                    # "stop trying": no credentials at all
        self.sdk.reply = answer()
        status, message = s.save_key(KEY)
        self.assertEqual(status, 200, message)
        self.assertEqual(reg.values[ENV_NAME], (KEY, reg.REG_SZ))
        self.assertEqual(broadcasts, [1])
        self.assertEqual(self.sdk.retrieved, [(KEY, MODEL)])
        self.assertEqual((s.state, s.credential, s.available), ("ready", CRED_SAVED, True))
        self.assertEqual(self.sdk.clients[-1].api_key, KEY)
        ask(s)                                           # asks straight away, not after 20 s
        self.assertEqual(s.current(PLANS)["source"], "claude")

    def test_a_key_anthropic_refuses_is_not_saved(self):
        store, reg, _ = fake_store(OTHER)
        s = Strategist(store=store, environ={})
        self.sdk.retrieve_error = self.sdk.AuthenticationError("invalid x-api-key")
        self.assertEqual(s.save_key(KEY), (400, "Anthropic did not accept that key"))
        self.assertEqual(reg.values[ENV_NAME][0], OTHER)
        self.assertEqual(self.sdk.clients[-1].api_key, KEY)  # only the check's client had it
        self.assertEqual(s.credential, CRED_SAVED)

    def test_no_internet_means_not_saved(self):
        store, reg, _ = fake_store()
        s = Strategist(store=store, environ={})
        self.sdk.retrieve_error = self.sdk.APIConnectionError("no route")
        status, message = s.save_key(KEY)
        self.assertEqual(status, 503)
        self.assertIn("try again", message)
        self.assertEqual(reg.values, {})

    def test_package_missing_means_not_saved(self):
        store, reg, _ = fake_store()
        s = Strategist(store=store, environ={})
        self.use_sdk(None)
        status, message = s.save_key(KEY)
        self.assertEqual(status, 409)
        self.assertIn('double-click "Set up Claude link.bat"', message)
        self.assertEqual(reg.values, {})

    def test_windows_refusing_to_save(self):
        s = Strategist(store=BrokenStore(), environ={})
        status, message = s.save_key(KEY)
        self.assertEqual(status, 500)
        self.assertNotIn(KEY, message)
        unsupported = Strategist(store=claude_key.UnsupportedStore(), environ={})
        self.assertEqual(unsupported.save_key(KEY)[0], 501)

    def test_a_late_answer_for_the_old_key_is_dropped(self):
        store, _, _ = fake_store(OTHER)
        s = Strategist(store=store, environ={})
        old = (s._gen, s._client, s._anthropic)
        self.assertEqual(s.save_key(KEY)[0], 200)
        self.sdk.reply = self.sdk.AuthenticationError("old key")
        s._ask({}, PLANS, strategist._signature(PLANS), "lap", *old)
        self.assertEqual((s.state, s.available), ("ready", True))

    def test_remove_key(self):
        store, reg, _ = fake_store(KEY)
        env = {ENV_NAME: KEY}                            # the app inherited the saved key at start-up
        s = Strategist(store=store, environ=env)
        self.assertEqual(s.credential, CRED_SAVED)
        self.assertEqual(s.remove_key(), (200, "Saved key removed"))
        self.assertNotIn(ENV_NAME, reg.values)
        self.assertNotIn(ENV_NAME, env)
        self.assertEqual((s.state, s.credential), ("no_key", None))
        self.assertEqual(s.remove_key(), (200, "There was no saved key"))

    def test_replacing_then_removing_the_key_does_not_bring_back_the_old_one(self):
        # The app inherited the saved key at start-up. A new key replaces it on the page, then is
        # removed: the old (maybe revoked) key must not come back from the environment.
        store, reg, _ = fake_store(ENV_KEY)
        env = {ENV_NAME: ENV_KEY}
        s = Strategist(store=store, environ=env)
        self.assertEqual(s.credential, CRED_SAVED)
        self.assertEqual(s.save_key(KEY), (200, "Key accepted and saved"))
        self.assertNotIn(ENV_NAME, env)                  # the inherited copy of the old key is gone
        self.assertEqual((s.credential, self.sdk.clients[-1].api_key), (CRED_SAVED, KEY))
        self.assertEqual(s.remove_key(), (200, "Saved key removed"))
        self.assertEqual((s.state, s.credential), ("no_key", None))
        self.assertNotIn(ENV_NAME, reg.values)
        self.assertIsNone(self.sdk.clients[-1].api_key)

    def test_replacing_the_saved_key_keeps_a_different_key_set_by_hand(self):
        store, _, _ = fake_store(OTHER)
        env = {ENV_NAME: ENV_KEY}                        # set in this window, not the saved one
        s = Strategist(store=store, environ=env)
        self.assertEqual(s.save_key(KEY)[0], 200)
        self.assertEqual(env[ENV_NAME], ENV_KEY)
        s.remove_key()
        self.assertEqual(s.credential, CRED_ENV)

    def test_the_save_reply_does_not_promise_the_link_works(self):
        # The free check cannot see the account's credit, so the reply only says what it knows.
        status, message = Strategist(store=fake_store()[0], environ={}).save_key(KEY)
        self.assertEqual((status, message), (200, "Key accepted and saved"))
        self.assertNotIn("ready", message.lower())

    def test_a_key_saved_by_the_script_while_the_app_runs_is_used_without_a_restart(self):
        # Even after "no key" stopped the calls: the watcher's refresh() picks the saved key up.
        store, _, _ = fake_store()
        s = Strategist(store=store, environ={})
        self.sdk.reply = TypeError("Could not resolve authentication method")
        ask(s)
        self.assertEqual((s.state, s.available), ("no_key", False))
        store.save(KEY)                                  # as tools/setup_claude.py does
        self.sdk.reply = answer()
        self.assertTrue(s.refresh())
        self.assertEqual((s.state, s.credential), ("ready", CRED_SAVED))
        self.assertEqual(self.sdk.clients[-1].api_key, KEY)
        ask(s, "pit")
        self.assertEqual(s.current(PLANS)["source"], "claude")

    def test_the_docs_say_a_running_app_picks_up_a_saved_key_by_itself(self):
        for text in (strategist.__doc__, claude_key.__doc__):
            self.assertNotIn("used after a restart", text)
            self.assertNotIn("until it restarts", text)

    def test_remove_key_leaves_a_different_key_in_the_environment(self):
        store, _, _ = fake_store(KEY)
        env = {ENV_NAME: ENV_KEY}
        s = Strategist(store=store, environ=env)
        s.remove_key()
        self.assertEqual(env[ENV_NAME], ENV_KEY)
        self.assertEqual(s.credential, CRED_ENV)


# --- the request and the answers -----------------------------------------------------------------

class RequestTests(WithSdk):
    def setUp(self):
        super().setUp()
        self.s = Strategist(store=fake_store(KEY)[0], environ={})

    def test_request_suits_claude_opus_5_5(self):
        ask(self.s)
        req = self.sdk.requests[-1]
        self.assertEqual(req["model"], "claude-opus-5-5")
        for refused in ("thinking", "temperature", "top_p", "top_k", "tool_choice", "tools", "budget_tokens"):
            self.assertNotIn(refused, req)
        self.assertEqual(req["output_config"]["effort"], "low")          # set: the model's default is medium
        self.assertEqual(req["output_config"]["format"]["type"], "json_schema")
        self.assertEqual(req["betas"], ["server-side-fallback-2026-07-01"])
        self.assertEqual(req["fallbacks"], "default")
        self.assertEqual([m["role"] for m in req["messages"]], ["user"])   # no prefilled answer
        self.assertGreaterEqual(req["max_tokens"], 2000)                   # room for the thinking too
        self.assertNotIn(KEY, json.dumps(req))

    def test_effort_is_checked(self):
        self.assertEqual(Strategist(enabled=False, effort="medium").effort, "medium")
        with self.assertRaises(ValueError):
            Strategist(enabled=False, effort="none")

    def test_the_answer_is_read_by_block_type(self):
        ask(self.s)
        call = self.s.current(PLANS)
        self.assertEqual((call["source"], call["recommended"]), ("claude", "B"))

    def test_refusal_falls_back_to_the_calculated_plan(self):
        ask(self.s, "lap")
        self.assertEqual(self.s.current(PLANS)["source"], "claude")
        self.sdk.reply = types.SimpleNamespace(stop_reason="refusal", content=[], stop_details=None)
        self.s._last_call = 0.0
        ask(self.s, "flag")
        call = self.s.current(PLANS)
        self.assertEqual(call["source"], "calculated")
        self.assertEqual(self.s.state, "failed")
        self.assertIn("declined", self.s.last_error)
        self.assertTrue(self.s.text().startswith("Last call failed: "))
        self.assertTrue(self.s.available)                # the next change is asked about again ...
        asked = len(self.sdk.requests)
        self.s._last_call = 0.0
        ask(self.s, "flag")                              # ... but not the same situation over and over
        self.assertEqual(len(self.sdk.requests), asked)
        self.sdk.reply = answer()
        ask(self.s, "pit")
        self.assertEqual(self.s.current(PLANS)["source"], "claude")
        self.assertEqual(self.s.state, "ready")

    def test_failures_keep_the_calculated_plan_and_say_why(self):
        cases = ((self.sdk.RateLimitError("busy"), "rate limited"),
                 (self.sdk.InternalServerError("oops"), "Claude error 500"),
                 (self.sdk.APIConnectionError("down"), "unreachable"),
                 (types.SimpleNamespace(stop_reason="max_tokens", content=[]), "cut off"),
                 (ValueError(f"bad answer mentioning {KEY}"), "unusable"))
        for reply, words in cases:
            self.sdk.reply = reply
            self.s._last_call = 0.0
            ask(self.s, words)
            self.assertEqual(self.s.state, "failed")
            self.assertIn(words, self.s.last_error)
            self.assertNotIn(KEY, self.s.last_error + self.s.status + self.s.text())
            self.assertEqual(self.s.current(PLANS)["source"], "calculated")

    def test_no_credit_says_so_and_keeps_asking(self):
        self.sdk.reply = billing_error(self.sdk)
        ask(self.s)
        self.assertEqual(self.s.state, "failed")
        self.assertEqual(self.s.text(), "Last call failed: " + claude_key.NO_CREDIT)
        self.assertTrue(self.s.available)                # once credit is added, the next call works
        self.assertEqual(self.s.current(PLANS)["source"], "calculated")
        self.sdk.reply = answer()
        self.s._last_call = 0.0
        ask(self.s, "pit")
        self.assertEqual((self.s.state, self.s.current(PLANS)["source"]), ("ready", "claude"))

    def test_a_package_too_old_for_the_request_says_so_and_stops(self):
        sdk = self.use_sdk(old_sdk(reply=answer()))
        s = Strategist(store=fake_store(KEY)[0], environ={})
        out = io.StringIO()
        with contextlib.redirect_stderr(out):
            ask(s)                                       # no TypeError escapes the thread
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(sdk.requests, [])               # refused before anything was sent
        self.assertEqual((s.state, s.available), ("failed", False))
        self.assertEqual(s.last_error, claude_key.TOO_OLD)
        self.assertIn("pip install -U anthropic", s.text())
        self.assertEqual(s.current(PLANS)["source"], "calculated")

    def test_a_type_error_reading_the_answer_is_not_a_crash(self):
        self.sdk.reply = types.SimpleNamespace(stop_reason="end_turn", content=[
            types.SimpleNamespace(type="text", text=json.dumps({"recommended": "B", "plans": [1, 2]}))])
        ask(self.s)
        self.assertEqual(self.s.state, "failed")
        self.assertIn("unusable", self.s.last_error)
        self.assertTrue(self.s.available)

    def test_a_key_anthropic_stops_accepting(self):
        self.sdk.reply = self.sdk.AuthenticationError("invalid x-api-key")
        ask(self.s)
        self.assertEqual((self.s.state, self.s.available), ("failed", False))
        self.assertEqual(self.s.last_error, "Anthropic did not accept the key")


# --- the HTTP API ----------------------------------------------------------------------------------

def free_port():
    for port in PORTS:
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
        return port
    raise unittest.SkipTest(f"no free port in {PORTS.start}-{PORTS.stop - 1}")


class HttpRuleTests(WithSdk):
    PORT = 8781

    def setUp(self):
        super().setUp()
        self.store, self.reg, _ = fake_store()
        self.s = Strategist(store=self.store, environ={})
        self.app = App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None, strategist=self.s)
        self.out = io.StringIO()
        self.replies = []

    def post(self, body, ip="127.0.0.1", ctype="application/json", origin=None, length=None):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        headers = {"Content-Type": ctype, "Content-Length": str(len(raw) if length is None else length)}
        if ctype is None:
            del headers["Content-Type"]
        if origin is not None:
            headers["Origin"] = origin
        reads = []

        def read(n):
            reads.append(n)
            return raw[:n]
        with contextlib.redirect_stdout(self.out), contextlib.redirect_stderr(self.out):
            status, reply = self.app.claude_post(ip, headers, read, self.PORT)
        self.replies.append(reply)
        return status, reply, reads

    def tearDown(self):
        text = self.out.getvalue() + json.dumps(self.replies)
        for k in KEYS:
            self.assertNotIn(k, text)                    # never in a reply, an error or the console

    def test_other_pcs_are_refused(self):
        for ip in ("192.0.2.10", "10.0.0.5", "fe80::1", "::ffff:192.0.2.10", "nonsense"):
            status, reply, reads = self.post({"key": KEY}, ip=ip)
            self.assertEqual(status, 403)
            self.assertEqual(reply["message"], "Add the key on the PC running the app")
            self.assertFalse(reply["can_set_key"])
            self.assertEqual(reads, [])                  # the body is not even read
        status, _, _ = self.post({"remove": True}, ip="192.0.2.10")
        self.assertEqual(status, 403)
        self.assertEqual(self.reg.values, {})
        self.assertEqual(self.sdk.retrieved, [])

    def test_this_pc_by_any_loopback_address(self):
        for ip in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            self.assertTrue(server.is_loopback(ip))
            status, reply, _ = self.post({"key": KEY}, ip=ip)
            self.assertEqual(status, 200, reply)
            self.assertTrue(reply["ok"])
            self.assertEqual(reply["credential"], "saved key")
        self.assertEqual(self.reg.values[ENV_NAME][0], KEY)

    def test_json_only(self):
        for ctype in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data", None):
            status, _, reads = self.post({"key": KEY}, ctype=ctype)
            self.assertEqual(status, 415)
            self.assertEqual(reads, [])
        self.assertEqual(self.post({"key": KEY}, ctype="application/json; charset=utf-8")[0], 200)

    def test_other_web_sites_are_refused(self):
        for origin in ("http://evil.example", "null", "http://localhost:8782", "https://localhost:8781",
                       "http://192.0.2.10:8781", "http://localhost.evil.example:8781"):
            status, reply, reads = self.post({"key": KEY}, origin=origin)
            self.assertEqual(status, 403, origin)
            self.assertEqual(reads, [])
        self.assertEqual(self.reg.values, {})
        for origin in ("http://localhost:8781", "http://127.0.0.1:8781", "http://[::1]:8781"):
            self.assertEqual(self.post({"key": KEY}, origin=origin)[0], 200, origin)

    def test_size_cap(self):
        status, _, reads = self.post({"key": KEY}, length=4097)
        self.assertEqual((status, reads), (413, []))
        status, _, reads = self.post(b'{"key": "' + b"a" * 5000 + b'"}')
        self.assertEqual((status, reads), (413, []))
        self.assertEqual(self.post({"key": KEY}, length="")[0], 411)
        self.assertEqual(self.post({"key": KEY}, length=-1)[0], 413)

    def test_bad_bodies(self):
        for body in (b"not json", b"\xff\xfe", b"[]", b'"key"', {}, {"key": KEY, "remove": True},
                     {"key": KEY, "extra": 1}, {"remove": "yes"}, {"remove": False}):
            status, reply, _ = self.post(body)
            self.assertEqual(status, 400, body)
            self.assertFalse(reply["ok"])
        self.assertEqual(self.reg.values, {})

    def test_bad_key_formats(self):
        for bad in ("short", KEY + " " + KEY, KEY + "\n", " " + KEY, "x" * 301, "é" * 30, 12345, None, [KEY]):
            status, reply, _ = self.post({"key": bad})
            self.assertEqual(status, 400, repr(bad))
            self.assertIn("does not look like an API key", reply["message"])
        self.assertEqual(self.sdk.retrieved, [])         # never sent to Anthropic
        self.assertEqual(self.reg.values, {})

    def test_refused_and_unreachable_keys(self):
        self.sdk.retrieve_error = self.sdk.AuthenticationError("invalid x-api-key")
        status, reply, _ = self.post({"key": KEY})
        self.assertEqual((status, reply["message"]), (400, "Anthropic did not accept that key"))
        self.sdk.retrieve_error = self.sdk.APIConnectionError("down")
        status, reply, _ = self.post({"key": KEY})
        self.assertEqual(status, 503)
        self.assertIn("could not reach anthropic", reply["message"].lower())
        self.assertEqual(self.reg.values, {})

    def test_remove(self):
        self.post({"key": KEY})
        status, reply, _ = self.post({"remove": True})
        self.assertEqual(status, 200)
        self.assertEqual(reply["message"], "Saved key removed")
        self.assertEqual(reply["status"], "no_key")
        self.assertNotIn(ENV_NAME, self.reg.values)

    def test_an_unexpected_error_shows_nothing_of_the_key(self):
        with mock.patch.object(self.s, "save_key", side_effect=RuntimeError(f"boom {KEY}")):
            status, reply, _ = self.post({"key": KEY})
        self.assertEqual(status, 500)
        self.assertEqual(reply["message"], "Something went wrong (RuntimeError)")

    def test_get_shape(self):
        info = self.app.claude_info("127.0.0.1")
        self.assertEqual(set(info), {"installed", "sdk_version", "credential", "status", "model", "can_set_key",
                                     "last_error", "text"})
        self.assertTrue(info["can_set_key"])
        self.assertFalse(self.app.claude_info("192.0.2.10")["can_set_key"])


class HttpServerTests(WithSdk):
    """The same through a real server on 127.0.0.1 (a port from PORTS: 8780-8789 by default)."""

    def setUp(self):
        super().setUp()
        self.store, self.reg, _ = fake_store()
        self.app = App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None,
                       strategist=Strategist(store=self.store, environ={}))
        self.port = free_port()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), make_handler(self.app))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def request(self, method, body=None, headers=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/claude", method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, resp.read().decode()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode()

    def test_get(self):
        status, text = self.request("GET")
        self.assertEqual(status, 200)
        info = json.loads(text)
        self.assertTrue(info["can_set_key"])
        self.assertEqual(info["status"], "no_key")

    def test_post_and_origin(self):
        own = {"Content-Type": "application/json", "Origin": f"http://localhost:{self.port}"}
        status, text = self.request("POST", {"key": KEY}, own)
        self.assertEqual(status, 200, text)
        self.assertNotIn(KEY, text)
        status, text = self.request("POST", {"key": OTHER}, dict(own, Origin="http://evil.example"))
        self.assertEqual(status, 403)
        self.assertNotIn(OTHER, text)
        self.assertEqual(self.reg.values[ENV_NAME][0], KEY)
        status, _ = self.request("POST", {"key": OTHER}, {"Content-Type": "text/plain"})
        self.assertEqual(status, 415)


class StateTests(WithSdk):
    def test_waiting_state_has_the_claude_link(self):
        class NotYet:
            def poll(self):
                raise SourceNotReady("Waiting for the game")
        app = App(NotYet, log_dir=None, strategist=Strategist(store=fake_store()[0], environ={}))
        state = json.loads(app.state_json)
        self.assertEqual(state["claude"]["status"], "no_key")
        self.assertNotIn("can_set_key", state["claude"])

    def test_live_state_has_the_claude_link(self):
        app = App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None, hz=1000.0,
                  strategist=Strategist(enabled=False))
        # Closed at the end (close() stops the update loop): left running at 1000 passes a second it
        # takes the CPU from every test after it in the same run.
        self.addCleanup(app.close)
        app.start()
        for _ in range(500):
            state = json.loads(app.state_json)
            if "claude" in state:
                break
            threading.Event().wait(0.01)
        self.assertEqual(state["claude"]["status"], "off")
        self.assertEqual(state["claude"]["text"], "Off (--no-claude)")

    def test_start_up_line(self):
        source = (ROOT / "race_engineer" / "server.py").read_text(encoding="utf-8")
        self.assertIn('print(f"Claude link: {app.strategist.startup_text()}")', source)
        self.assertIn("tools/setup_claude.py", (ROOT / "run.py").read_text(encoding="utf-8"))


# --- the Setup page (/setup; the start window has the same, and Main has none of it) ----------------

class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = (ROOT / "race_engineer" / "web" / "setup.html").read_text(encoding="utf-8")
        start = cls.page.index("function drawClaude")
        cls.script = cls.page[start:cls.page.index("fetch('/api/claude')", start) + 200]

    def test_panel_and_its_parts(self):
        for part in ('id="claude-panel"', ">Claude link ", 'id="c-add"', "Add key", "Remove saved key",
                     'type="password" id="c-key" autocomplete="off"', ">Save<", ">Cancel<"):
            self.assertIn(part, self.page)
        link = self.page[self.page.index('href="https://platform.claude.com/settings/keys"'):][:120]
        self.assertIn('target="_blank"', link)
        self.assertIn('rel="noopener noreferrer"', link)

    def test_it_sits_after_the_voice_panel_and_not_on_main(self):
        self.assertLess(self.page.index('id="voice-panel"'), self.page.index('id="claude-panel"'))
        self.assertLess(self.page.index('id="claude-panel"'), self.page.index('id="upd-panel"'))
        main = (ROOT / "race_engineer" / "web" / "index.html").read_text(encoding="utf-8")
        for gone in ('id="claude-panel"', 'id="c-key"', "/api/claude", "drawClaude"):
            self.assertNotIn(gone, main)

    def test_server_text_goes_in_as_text(self):
        self.assertNotIn("innerHTML", self.page)
        self.assertIn("$('c-text').textContent", self.script)
        self.assertIn("$('c-msg').textContent = j.message", self.script)

    def test_only_this_pc_gets_the_box(self):
        self.assertIn("claudeCanSet = !!c.can_set_key", self.script)
        self.assertIn("const canAdd = claudeCanSet &&", self.script)
        self.assertIn("claudeCanSet && c.credential === 'saved key'", self.script)

    def test_the_box_is_emptied_before_the_key_is_sent(self):
        submit = self.script[self.script.index("$('c-form').addEventListener('submit'"):]
        self.assertLess(submit.index("$('c-key').value = '';"), submit.index("postClaude({ key })"))

    def test_the_state_feeds_it(self):
        self.assertIn("drawClaude(s.claude);", self.page)

    def test_hidden_when_nothing_can_be_set_up(self):
        # --no-claude (off) and a build made without the package (not_included): the panel would
        # only take room on the page. The download has the package built
        # in, so there the status is no_key, ready or failed and the panel shows.
        self.assertIn("const CLAUDE_HIDDEN = ['off', 'not_included'];", self.page)
        draw = self.script[:self.script.index("function postClaude")]
        self.assertIn("const show = !!c && !CLAUDE_HIDDEN.includes(c.status);", draw)
        self.assertIn("$('claude-panel').style.display = show ? '' : 'none';", draw)
        self.assertLess(draw.index("if (!show) return;"), draw.index("$('c-text').textContent"))
        for shown in ("ready", "failed", "no_key", "not_installed"):
            self.assertIn(shown + ":", self.page[self.page.index("const CLAUDE_CHIP"):])
        self.assertNotIn("the download (not included)", self.page)


# --- tools/setup_claude.py -------------------------------------------------------------------------

def load_setup():
    spec = importlib.util.spec_from_file_location("setup_claude", ROOT / "tools" / "setup_claude.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SetupScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.setup = load_setup()

    def run_setup(self, argv, *, sdk=..., key=KEY, pip_code=0, store=None, environ=None):
        sdk = make_sdk() if sdk is ... else sdk
        self.store, self.reg, _ = (store, None, None) if store is not None else fake_store()
        installed = [sdk] if sdk is not None else [None, make_sdk()]
        self.pip, self.asked, lines = [], [], []

        def importer():
            return installed.pop(0) if len(installed) > 1 else installed[0]

        def run(cmd):
            self.pip.append(cmd)
            return types.SimpleNamespace(returncode=pip_code)

        def ask(prompt):
            self.asked.append(prompt)
            if isinstance(key, BaseException):
                raise key
            return key
        self.sdk = sdk
        code = self.setup.main(argv, run=run, ask=ask, store=self.store, importer=importer,
                               environ={} if environ is None else environ, out=lines.append)
        self.text = "\n".join(lines)
        for k in KEYS:
            self.assertNotIn(k, self.text)
        return code

    def test_adds_a_key(self):
        self.assertEqual(self.run_setup([]), 0)
        self.assertEqual(self.reg.values[ENV_NAME][0], KEY)
        self.assertEqual(self.pip, [])
        self.assertEqual(self.sdk.retrieved, [(KEY, MODEL)])
        for words in ("platform.claude.com", "separate from claude.ai", "credit", "ant auth login", "saved"):
            self.assertIn(words, self.text)
        self.assertIn("will not show", self.asked[0])

    def test_installs_the_package_first(self):
        self.assertEqual(self.run_setup([], sdk=None), 0)
        self.assertEqual(self.pip, [[sys.executable, "-m", "pip", "install", "anthropic"]])
        self.assertIn("-m pip install anthropic", self.text)
        self.assertEqual(self.reg.values[ENV_NAME][0], KEY)

    def test_updates_a_package_too_old_for_the_request(self):
        self.assertEqual(self.run_setup([], sdk=old_sdk()), 0)
        self.assertEqual(self.pip, [[sys.executable, "-m", "pip", "install", "-U", "anthropic"]])
        self.assertIn("too old", self.text)
        self.assertEqual(self.reg.values[ENV_NAME][0], KEY)
        self.assertEqual(self.run_setup([], sdk=old_sdk(), pip_code=1), 1)
        self.assertIn("could not update", self.text)
        self.assertEqual(self.asked, [])
        self.assertEqual(self.reg.values, {})
        self.assertEqual(self.run_setup([]), 0)
        self.assertEqual(self.pip, [])                   # a package new enough is left alone

    def test_check_says_when_the_package_is_too_old(self):
        store = fake_store(KEY)[0]
        self.assertEqual(self.run_setup(["--check"], sdk=old_sdk(), store=store), 1)
        self.assertIn("too old for the Claude link: run python -m pip install -U anthropic", self.text)
        self.assertEqual(self.pip, [])                   # --check changes nothing

    def test_no_credit_is_not_saved(self):
        sdk = make_sdk()
        sdk.retrieve_error = billing_error(sdk)
        self.assertEqual(self.run_setup([], sdk=sdk), 1)
        self.assertIn("No credit on the Claude Console account", self.text)
        self.assertEqual(self.reg.values, {})

    def test_says_a_running_app_picks_it_up_by_itself(self):
        self.assertEqual(self.run_setup([]), 0)
        self.assertIn("picks it up by itself", self.text)
        self.assertNotIn("restart", self.text.replace("Nothing to restart", ""))

    def test_pip_failing_stops_before_asking(self):
        self.assertEqual(self.run_setup([], sdk=None, pip_code=1), 1)
        self.assertEqual(self.asked, [])
        self.assertEqual(self.reg.values, {})

    def test_refused_unreachable_and_badly_formed_keys_are_not_saved(self):
        for error, words in ((make_sdk().AuthenticationError("no"), "did not accept"),
                             (make_sdk().APIConnectionError("down"), "could not reach")):
            sdk = make_sdk(retrieve_error=error)
            sdk.retrieve_error = getattr(sdk, type(error).__name__)("x")
            self.assertEqual(self.run_setup([], sdk=sdk), 1)
            self.assertIn(words, self.text.lower())
            self.assertIn("Nothing was saved", self.text)
            self.assertEqual(self.reg.values, {})
        self.assertEqual(self.run_setup([], key="has a space in it and more"), 1)
        self.assertEqual(self.reg.values, {})

    def test_no_key_entered(self):
        self.assertEqual(self.run_setup([], key=""), 1)
        self.assertEqual(self.run_setup([], key=EOFError()), 1)
        self.assertEqual(self.run_setup([], key=KeyboardInterrupt()), 1)
        self.assertEqual(self.reg.values, {})

    def test_windows_refusing(self):
        self.assertEqual(self.run_setup([], store=BrokenStore()), 1)
        self.assertEqual(self.run_setup([], store=claude_key.UnsupportedStore()), 1)
        self.assertIn("only supported on Windows", self.text)

    def test_check(self):
        store = fake_store(KEY)[0]
        self.assertEqual(self.run_setup(["--check"], store=store), 0)
        self.assertIn("a saved key", self.text)
        self.assertEqual(self.asked, [])
        self.assertEqual(self.run_setup(["--check"]), 1)
        self.assertIn("none found", self.text)
        self.assertEqual(self.run_setup(["--check"], sdk=None, store=store), 1)
        self.assertEqual(self.pip, [])                   # --check installs nothing
        self.assertEqual(self.run_setup(["--check"], environ={ENV_NAME: ENV_KEY}), 0)

    def test_remove(self):
        store, reg, _ = fake_store(KEY)
        self.assertEqual(self.run_setup(["--remove"], store=store), 0)
        self.assertNotIn(ENV_NAME, reg.values)
        self.assertIn("removed", self.text)
        # the running app drops a removed saved key by itself (Strategist.refresh every WATCH_S)
        self.assertIn("stops using it by itself within about 10 seconds", self.text)
        self.assertEqual(strategist.WATCH_S, 10.0)
        self.assertNotIn("keeps using it", self.text)
        self.assertNotIn("restart", self.text)
        self.assertEqual(self.run_setup(["--remove"], store=store), 0)
        self.assertIn("There was no saved key", self.text)
        self.assertNotIn("stops using it", self.text)             # nothing was removed, so nothing to say
        self.assertEqual(self.run_setup(["--remove"], store=BrokenStore()), 1)
        self.assertEqual(self.asked, [])

    def test_the_script_and_the_exe_share_one_implementation(self):
        from race_engineer import claude_setup
        self.assertIs(self.setup.main, claude_setup.main)
        script = (ROOT / "tools" / "setup_claude.py").read_text(encoding="utf-8")
        self.assertIn("from race_engineer.claude_setup import", script)
        self.assertNotIn("def main", script)


# --- the download: Claude's package built into RaceEngineer.exe --------------------------------------

class FrozenStrategistTests(WithSdk):
    """RaceEngineer.exe (strategist.FROZEN) with the package built in, and a build without it."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(strategist, "FROZEN", True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_link_works_in_the_download(self):
        store, reg, _ = fake_store()
        s = Strategist(store=store, environ={})
        self.assertEqual(s.state, "no_key")                 # not "not_included": the panel shows
        self.assertTrue(s.info()["installed"])
        self.assertEqual(s.startup_text(), 'no key - add one on the Setup page or double-click "Set up Claude link.bat"')
        self.assertNotIn("python", s.startup_text())
        self.assertEqual(s.save_key(KEY), (200, "Key accepted and saved"))
        self.assertEqual(reg.values[ENV_NAME][0], KEY)
        self.assertEqual((s.state, s.credential), ("ready", CRED_SAVED))
        ask(s)
        self.assertEqual(s.current(PLANS)["source"], "claude")

    def test_a_key_in_the_environment(self):
        s = Strategist(store=fake_store()[0], environ={ENV_NAME: ENV_KEY})
        self.assertEqual(s.startup_text(), "ready (key in this app's environment)")
        self.assertEqual(s.info()["sdk_version"], "0.0.0-fake")

    def test_not_included_only_when_the_package_really_is_missing(self):
        self.use_sdk(None)
        store, reg, _ = fake_store()
        s = Strategist(store=store, environ={})
        self.assertEqual(s.state, "not_included")
        self.assertEqual(s.text(), "Not included in this build (calculated plans only)")
        self.assertEqual(s.save_key(KEY), (409, "The Claude link is not included in this build"))
        self.assertEqual(reg.values, {})

    def test_from_source_the_hint_is_the_same_double_click_file(self):
        # What a source user sees is what a downloaded user sees: both folders have
        # "Set up Claude link.bat" (the project's runs tools/setup_claude.py with this PC's Python).
        for frozen in (False, True):
            with mock.patch.object(strategist, "FROZEN", frozen):
                s = Strategist(store=fake_store()[0], environ={})
                self.assertEqual(s.startup_text(),
                                 'no key - add one on the Setup page or double-click "Set up Claude link.bat"')
            self.assertEqual(claude_key.setup_hint(frozen), 'double-click "Set up Claude link.bat"')
        self.assertTrue((ROOT / claude_key.SETUP_BAT).is_file())
        self.assertTrue((ROOT / "packaging" / claude_key.SETUP_BAT).is_file())


class FrozenSetupTests(unittest.TestCase):
    """RaceEngineer.exe --setup-claude: the same set-up, but the package is built in, so never pip."""

    def run_setup(self, argv, *, sdk=..., key=KEY, store=None, environ=None):
        from race_engineer import claude_setup
        sdk = make_sdk() if sdk is ... else sdk
        self.store, self.reg, _ = (store, None, None) if store is not None else fake_store()
        self.pip, self.asked, lines = [], [], []

        def run(cmd):
            self.pip.append(cmd)
            return types.SimpleNamespace(returncode=0)

        def ask(prompt):
            self.asked.append(prompt)
            return key
        self.sdk = sdk
        code = claude_setup.main(argv, frozen=True, run=run, ask=ask, store=self.store, importer=lambda: sdk,
                                 environ={} if environ is None else environ, out=lines.append)
        self.text = "\n".join(lines)
        for k in KEYS:
            self.assertNotIn(k, self.text)
        self.assertEqual(self.pip, [])                       # never pip in the download
        self.assertNotIn("pip install", self.text)
        return code

    def test_adds_a_key_with_the_built_in_package(self):
        self.assertEqual(self.run_setup([]), 0)
        self.assertIn("built into this program (version 0.0.0-fake)", self.text)
        self.assertEqual(self.reg.values[ENV_NAME][0], KEY)
        self.assertEqual(self.sdk.retrieved, [(KEY, MODEL)])
        for words in ("platform.claude.com", "credit", "costs", "saved for your Windows user", "picks it up by itself"):
            self.assertIn(words, self.text)

    def test_a_build_without_the_package_says_so(self):
        self.assertEqual(self.run_setup([], sdk=None), 1)
        self.assertIn("not included in this build", self.text)
        self.assertIn("https://github.com/yiddifliddo/race-pitwall/releases", self.text)
        self.assertEqual((self.asked, self.reg.values), ([], {}))

    def test_a_built_in_package_too_old_says_so(self):
        self.assertEqual(self.run_setup([], sdk=old_sdk()), 1)
        self.assertIn("too old", self.text)
        self.assertEqual((self.asked, self.reg.values), ([], {}))

    def test_check(self):
        self.assertEqual(self.run_setup(["--check"], environ={ENV_NAME: ENV_KEY}), 0)
        self.assertIn("Claude's package: built in, version 0.0.0-fake", self.text)
        self.assertIn("ANTHROPIC_API_KEY is set in this window", self.text)
        self.assertEqual(self.run_setup(["--check"]), 1)
        self.assertIn("none found", self.text)
        self.assertEqual(self.run_setup(["--check"], sdk=None, store=fake_store(KEY)[0]), 1)
        self.assertIn("not included in this build", self.text)

    def test_remove(self):
        store, reg, _ = fake_store(KEY)
        self.assertEqual(self.run_setup(["--remove"], store=store), 0)
        self.assertNotIn(ENV_NAME, reg.values)


class Console(io.StringIO):
    def reconfigure(self, **kw):                  # run.main() line-buffers the real console
        pass


class ExeSetupModeTests(unittest.TestCase):
    """run.py / RaceEngineer.exe --setup-claude hands over to claude_setup.main, and the download's
    "Set up Claude link.bat" runs it."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("race_engineer_run", ROOT / "run.py")
        cls.entry = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.entry)

    def dispatch(self, argv, packaged):
        calls = []

        def fake_main(args, **kw):
            calls.append((args, kw))
            return 0
        out = Console()
        with mock.patch.object(self.entry, "PACKAGED", packaged), \
                mock.patch("race_engineer.claude_setup.main", side_effect=fake_main), \
                mock.patch.object(sys, "argv", ["RaceEngineer.exe", *argv]), \
                mock.patch("builtins.input", side_effect=AssertionError("no pause here: the .bat pauses")), \
                contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as cm:
                (self.entry.run_packaged if packaged else self.entry.main)()
        return cm.exception.code, calls, out.getvalue()

    def test_the_exe_runs_the_set_up_with_the_package_built_in(self):
        code, calls, out = self.dispatch(["--setup-claude", "--check"], packaged=True)
        self.assertEqual(code, 0)
        self.assertEqual(calls, [(["--check"], {"frozen": True, "prog": "RaceEngineer.exe --setup-claude"})])
        self.assertIn("Claude link set-up", out)

    def test_from_source_it_is_the_script(self):
        code, calls, _ = self.dispatch(["--setup-claude"], packaged=False)
        self.assertEqual(calls, [([], {"frozen": False, "prog": "python run.py --setup-claude"})])

    def test_a_failed_set_up_does_not_pause_twice(self):
        with mock.patch.object(self.entry, "PACKAGED", True), \
                mock.patch("race_engineer.claude_setup.main", return_value=1), \
                mock.patch.object(sys, "argv", ["RaceEngineer.exe", "--setup-claude"]), \
                mock.patch("builtins.input", side_effect=AssertionError("paused")), \
                contextlib.redirect_stdout(Console()):
            with self.assertRaises(SystemExit) as cm:
                self.entry.run_packaged()
        self.assertEqual(cm.exception.code, 1)

    def test_the_download_ships_the_double_click_file(self):
        bat = (ROOT / "packaging" / "Set up Claude link.bat").read_text(encoding="utf-8")
        self.assertIn('"%~dp0RaceEngineer.exe" --setup-claude', bat)
        self.assertIn("pause", bat)
        self.assertNotIn("python", bat.lower().replace("no python is needed", ""))
        build = (ROOT / "packaging" / "build.ps1").read_text(encoding="utf-8")
        self.assertIn('Copy-Item (Join-Path $PSScriptRoot "Set up Claude link.bat") $app', build)
        # The source tree's own double-click file still runs the script with this PC's Python.
        self.assertIn(r"tools\setup_claude.py", (ROOT / "Set up Claude link.bat").read_text(encoding="utf-8"))

    def test_the_option_is_in_the_help(self):
        source = (ROOT / "run.py").read_text(encoding="utf-8")
        self.assertIn('"--setup-claude"', source)
        self.assertIn("claude_key.setup_hint(PACKAGED)", source)



# --- the running app picks up a key saved outside it (no restart) -------------------------------

class AutoPickupTests(WithSdk):
    def make(self, environ=None, saved=None):
        store, _, _ = fake_store(saved)
        return Strategist(store=store, environ={} if environ is None else environ), store

    def test_a_key_saved_by_the_setup_script_is_used_without_a_restart(self):
        s, store = self.make()
        self.assertEqual(s.state, "no_key")
        store.save(KEY)                                   # what setup_claude.py does
        self.assertTrue(s.refresh())
        self.assertEqual((s.state, s.credential), ("ready", CRED_SAVED))
        self.assertEqual(self.sdk.clients[-1].api_key, KEY)
        self.assertFalse(s.refresh())                     # nothing new: no reconnect every 10 s

    def test_a_changed_saved_key_replaces_the_old_one(self):
        s, store = self.make(saved=KEY)
        store.save(OTHER)
        self.assertTrue(s.refresh())
        self.assertEqual(self.sdk.clients[-1].api_key, OTHER)
        self.assertFalse(s.refresh())

    def test_a_key_removed_outside_the_app_stops_being_used(self):
        s, store = self.make(saved=KEY)
        store.remove()
        self.assertTrue(s.refresh())
        self.assertEqual((s.state, s.credential), ("no_key", None))
        self.assertFalse(s.refresh())

    def test_a_key_in_the_apps_environment_still_wins(self):
        s, store = self.make(environ={ENV_NAME: ENV_KEY})
        store.save(KEY)
        self.assertFalse(s.refresh())
        self.assertEqual(s.credential, CRED_ENV)

    def test_the_package_installed_while_the_app_runs_is_picked_up(self):
        self.use_sdk(None)                                # not installed at start-up
        s, store = self.make(saved=KEY)
        self.assertEqual(s.state, "not_installed")
        self.assertFalse(s.refresh())                     # still not there
        self.use_sdk(self.sdk)                            # pip has installed it
        with mock.patch.object(importlib.util, "find_spec", return_value=object()):
            self.assertTrue(s.refresh())
        self.assertEqual((s.state, s.credential), ("ready", CRED_SAVED))

    def test_switched_off_never_looks(self):
        store, _, _ = fake_store()
        s = Strategist(enabled=False, store=store, environ={})
        store.save(KEY)
        self.assertFalse(s.refresh())
        self.assertEqual(s.state, "off")

    def test_the_real_app_watches_and_tests_do_not(self):
        started = []
        with mock.patch.object(strategist.threading, "Thread",
                               side_effect=lambda **kw: started.append(kw.get("name")) or mock.Mock()):
            Strategist(store=fake_store()[0], environ={})
            self.assertNotIn("claude-key-watch", started)
            with mock.patch.object(claude_key, "default_store", return_value=fake_store()[0]), \
                    mock.patch.dict(strategist.os.environ, {}, clear=False):
                Strategist()
            self.assertIn("claude-key-watch", started)

if __name__ == "__main__":
    unittest.main()
