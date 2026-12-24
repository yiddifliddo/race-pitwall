"""Updates wired into the app (race_engineer/updater.py is tested in test_updater.py): /api/update and
its rules (this PC only, JSON only, the app's own page only, hidden while a session is live or a game
runs), nothing about updates in /api/state, "update" in /api/health, exit code 3 for a busy port,
started.json only once the port is bound, App.start() has run and the poll loop has been round once,
run.py's --self-test, --apply-update, --no-update-check and the start-up hand-off, no "Press Enter"
on a trial start, and the voice program's --version.

Fakes only: a fake Updater, a temporary folder for everything written, servers on 127.0.0.1 on a port
from RACE_ENGINEER_TEST_PORTS. Nothing is fetched from the internet and nothing is installed."""
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import run  # noqa: E402
from race_engineer import server, updater, voice_helper  # noqa: E402
from race_engineer.model import SourceNotReady  # noqa: E402
from race_engineer.server import App, make_handler  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402


def test_ports() -> list[int]:
    first, _, last = os.environ.get("RACE_ENGINEER_TEST_PORTS", "8780-8789").partition("-")
    return list(range(int(first), int(last or first) + 1))


def free_port() -> int:
    for port in test_ports():
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise unittest.SkipTest("no free test port")


class FakeUpdater:
    """Stands in for updater.Updater: records what the server asked of it."""

    def __init__(self, game=False):
        self.game = game
        self.calls = []
        self.started = False

    def gate(self):
        return self.game

    def start(self):
        self.started = True

    def status(self):
        return {"version": "0.7.0", "kind": "packaged", "mode": "auto", "card": False, "state": "ready",
                "line": "0.7.1 is ready: used next time you start.", "latest": "0.7.1", "ready": "0.7.1",
                "notes_url": "https://github.com/yiddifliddo/race-pitwall/releases/tag/v0.7.1", "game": self.game,
                "can": {"download": False, "install": True, "skip": True, "check": True, "go_back": False}}

    def _act(self, name, *args):
        self.calls.append((name, *args))
        return True, f"{name} done"

    def check_now(self):
        return self._act("check_now")

    def download(self):
        return self._act("download")

    def install_now(self):
        return self._act("install_now")

    def go_back(self):
        return self._act("go_back")

    def skip(self, version=None):
        return self._act("skip", version)

    def set_mode(self, mode):
        return self._act("set_mode", mode)

    def card(self, choice):
        return self._act("card", choice)

    def dismiss(self, card):
        return self._act("dismiss", card)


def make_app(**kw):
    return App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None, use_claude=False, **kw)


def headers(port=8765, **extra):
    h = {"Content-Type": "application/json", "Origin": f"http://localhost:{port}"}
    h.update(extra)
    return h


def post(app, body, ip="127.0.0.1", port=8765, **hdr):
    raw = json.dumps(body).encode()
    h = headers(port, **hdr)
    h.setdefault("Content-Length", str(len(raw)))
    return app.update_post(ip, h, lambda n: raw[:n], port)


class UpdateRouteTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app()
        self.fake = FakeUpdater()
        self.app.updater = self.fake

    def test_status_with_who_may_press_the_buttons(self):
        info = self.app.update_info("127.0.0.1")
        self.assertFalse(info["hidden"])
        self.assertTrue(info["can_act"])
        self.assertEqual(info["ready"], "0.7.1")
        self.assertFalse(self.app.update_info("192.168.1.50")["can_act"])     # a tablet: status only
        self.assertTrue(self.app.update_info("::1")["can_act"])

    def test_no_updater_says_so(self):
        self.app.updater = None
        self.assertEqual(self.app.update_info("127.0.0.1"), {"hidden": True, "kind": "none", "can_act": True})
        self.assertIsNone(self.app.update_health())

    def test_hidden_while_a_session_is_live_or_a_game_runs(self):
        self.app._live = True                    # a session on the screens (the demo race too)
        self.assertEqual(self.app.update_info("127.0.0.1"), {"hidden": True, "can_act": True})
        self.assertIsNone(self.app.update_health())
        status, reply = post(self.app, {"action": "install"})
        self.assertEqual(status, 409)
        self.assertEqual(reply["message"], updater.CLOSE_GAME)
        self.assertEqual(self.fake.calls, [])
        self.app._live = False
        self.fake.game = True                    # a game running (the updater's gate)
        self.assertEqual(self.app.update_info("127.0.0.1"), {"hidden": True, "can_act": True})
        status, _reply = post(self.app, {"action": "check"})
        self.assertEqual(status, 409)
        self.assertEqual(self.fake.calls, [])

    def test_the_demo_race_is_a_session_but_not_a_game(self):
        self.app._live = True
        self.assertTrue(self.app.session_live())
        self.assertFalse(self.app.live_game())    # the demo race does not close the download gate
        self.app.waiting = "Waiting for Le Mans Ultimate or iRacing."
        self.assertFalse(self.app.session_live())

    def test_each_action_reaches_the_updater(self):
        for body, call in (({"action": "check"}, ("check_now",)), ({"action": "download"}, ("download",)),
                           ({"action": "install"}, ("install_now",)), ({"action": "go_back"}, ("go_back",)),
                           ({"action": "skip"}, ("skip", None)), ({"action": "skip", "version": "0.7.1"}, ("skip", "0.7.1")),
                           ({"action": "mode", "mode": "tell"}, ("set_mode", "tell")),
                           ({"action": "card", "choice": "keep"}, ("card", "keep")),
                           ({"action": "dismiss", "card": "updated"}, ("dismiss", "updated"))):
            self.fake.calls.clear()
            status, reply = post(self.app, body)
            self.assertEqual(status, 200, body)
            self.assertTrue(reply["ok"])
            self.assertEqual(self.fake.calls, [call])
            self.assertIn("update", reply)

    def test_buttons_only_from_this_pc_and_this_page(self):
        status, reply = post(self.app, {"action": "install"}, ip="192.168.1.50")
        self.assertEqual(status, 403)
        self.assertIn("race PC", reply["message"])
        self.assertFalse(reply["update"]["can_act"])
        status, _ = post(self.app, {"action": "install"}, Origin="http://evil.example")
        self.assertEqual(status, 403)
        status, _ = post(self.app, {"action": "install"}, **{"Content-Type": "text/plain"})
        self.assertEqual(status, 415)
        status, _ = post(self.app, {"action": "install"}, **{"Content-Length": "5000"})
        self.assertEqual(status, 413)
        status, _ = post(self.app, {"action": "install"}, **{"Content-Length": "x"})
        self.assertEqual(status, 411)
        self.assertEqual(self.fake.calls, [])

    def test_wrong_bodies(self):
        for body in ({"action": "format c:"}, {"action": "mode"}, {"action": "mode", "mode": 3},
                     {"action": "install", "extra": 1}, {"action": "skip", "version": 7}, ["install"]):
            status, _ = post(self.app, body)
            self.assertEqual(status, 400, body)
        self.assertEqual(self.fake.calls, [])

    def test_a_refused_action_is_409_with_the_updaters_words(self):
        self.fake.download = lambda: (False, "There is nothing new to download.")
        status, reply = post(self.app, {"action": "download"})
        self.assertEqual(status, 409)
        self.assertEqual(reply["message"], "There is nothing new to download.")
        self.assertFalse(reply["ok"])

    def test_health_has_the_short_status(self):
        h = self.app.update_health()
        self.assertEqual(set(h), set(server.UPDATE_HEALTH))
        self.assertEqual(h["ready"], "0.7.1")


class HttpTests(unittest.TestCase):
    """Through a real server on 127.0.0.1: /api/update, /api/health, and /api/state with nothing about
    updates in it."""

    def setUp(self):
        self.app = make_app()
        self.app.updater = FakeUpdater()
        self.port = free_port()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), make_handler(self.app))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def get(self, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=10) as r:
            return json.loads(r.read())

    def test_get_and_post(self):
        u = self.get("/api/update")
        self.assertTrue(u["can_act"])
        self.assertEqual(u["ready"], "0.7.1")
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/update", method="POST",
                                     data=json.dumps({"action": "check"}).encode(),
                                     headers={"Content-Type": "application/json",
                                              "Origin": f"http://127.0.0.1:{self.port}"})
        with urllib.request.urlopen(req, timeout=10) as r:
            self.assertTrue(json.loads(r.read())["ok"])
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/update", method="POST",
                                     data=json.dumps({"action": "check"}).encode(),
                                     headers={"Content-Type": "application/json", "Origin": "http://evil.example"})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(cm.exception.code, 403)
        cm.exception.close()

    def test_health_says_live_only_with_a_session_on_the_screens(self):
        """/api/health "live" is the app's own check (App.session_live): false before the first round
        (when "waiting" is still empty), true with a session, false again while waiting for a game."""
        h = self.get("/api/health")
        self.assertIsNone(h["waiting"])
        self.assertIs(h["live"], False)
        self.app._live = True
        self.assertIs(self.get("/api/health")["live"], True)
        self.app._wait("Waiting for Le Mans Ultimate or iRacing.")
        self.assertIs(self.get("/api/health")["live"], False)

    def test_health_has_update_and_state_has_none(self):
        self.assertEqual(self.get("/api/health")["update"]["latest"], "0.7.1")
        # The waiting state, and the state of a live session (a few updates of the demo race).
        sim = Simulator(race_minutes=10, seed=1)
        self.app.source = sim
        self.app._new_engineer()
        for _ in range(40):
            sim.step(0.5)
            self.app.state_json = json.dumps(self.app.engineer.update(sim.snapshot())).encode()
        state = self.get("/api/state")
        self.assertIn("session", state)
        self.assertEqual({k for k in state if "update" in k.lower() or "version" in k.lower()}, set())
        text = json.dumps(state)
        for word in ("0.7.1", "notes_url", "Update ready", "can_act"):
            self.assertNotIn(word, text)
        self.app._wait("Waiting for Le Mans Ultimate or iRacing.")
        waiting = self.get("/api/state")
        self.assertEqual(set(waiting), {"waiting", "server_time", "voice", "claude", "bernie", "baseline", "data_run",
                                        "data_run_sessions", "race_brief", "rain_check", "saved_plans"})
        self.assertIsNone(waiting["baseline"])
        self.assertIsNone(waiting["data_run"])


class GatedSource:
    """The demo race, but each poll after the first waits for `go` (the App's first read is not held)."""

    def __init__(self):
        self.sim = Simulator(race_minutes=30, speed=20.0)
        self.go = threading.Event()
        self.polls = 0
        self.park = threading.Event()             # never set: the thread waits here when the test ends

    def poll(self):
        self.polls += 1
        if self.polls > 1:
            self.go.wait()
            if self.polls > 2:
                self.park.wait()
        self.sim.step(0.5)
        return self.sim.snapshot()

    def track_outline(self):
        return self.sim.track_outline()

    def __getattr__(self, name):
        return getattr(self.sim, name)


class ServeTests(unittest.TestCase):
    def test_a_busy_port_exits_with_code_3(self):
        port = free_port()
        with socket.socket() as taken:
            if sys.platform == "win32":
                taken.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            taken.bind(("127.0.0.1", port))
            taken.listen()
            app = make_app()
            out = io.StringIO()
            with redirect_stdout(out), self.assertRaises(SystemExit) as cm:
                server.serve(app, "127.0.0.1", port, updater=FakeUpdater())
        self.assertEqual(cm.exception.code, updater.EXIT_PORT_BUSY)
        self.assertEqual(cm.exception.code, 3)
        self.assertIn(f"Cannot open port {port}", out.getvalue())

    def test_started_only_after_the_port_app_start_and_one_pass(self):
        src = GatedSource()
        app = App(lambda: src, log_dir=None, use_claude=False, hz=50.0)
        fake = FakeUpdater()
        seen = []
        finish = threading.Event()
        bound = {}

        def serve_forever(httpd, *a, **k):        # the real port is bound; stand here until the test ends
            bound["port"] = httpd.server_address[1]
            finish.wait(30)

        def started():
            seen.append((time.monotonic(), app.first_pass.is_set(), fake.started))

        port = free_port()
        out = io.StringIO()
        with mock.patch.object(server._Server, "serve_forever", serve_forever), redirect_stdout(out):
            t = threading.Thread(target=server.serve, args=(app, "127.0.0.1", port),
                                 kwargs={"updater": fake, "started": started}, daemon=True)
            t.start()
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and not (bound and fake.started):
                time.sleep(0.02)
            self.assertEqual(bound.get("port"), port)
            self.assertTrue(fake.started)             # the updater's thread starts with the app
            self.assertIs(app.updater, fake)
            time.sleep(0.3)
            self.assertEqual(seen, [])                # the poll loop has not been round once yet
            self.assertFalse(app.first_pass.is_set())
            src.go.set()                              # one pass
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and not seen:
                time.sleep(0.02)
            finish.set()
            t.join(10)
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0][1])

    def test_when_ready_calls_once_and_only_after_the_first_pass(self):
        app = make_app()
        calls = []
        t = server.when_ready(app, lambda: calls.append(1))
        time.sleep(0.1)
        self.assertEqual(calls, [])
        app.first_pass.set()
        t.join(5)
        self.assertEqual(calls, [1])

    def test_mark_started_writes_only_on_a_trial_start(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(updater.mark_started(d, "0.7.0", env={}))
            self.assertFalse((Path(d) / "update" / "started.json").exists())
            self.assertTrue(updater.mark_started(d, "0.7.0", env={updater.TRIAL_ENV: "1"}))
            data = json.loads((Path(d) / "update" / "started.json").read_text(encoding="utf-8"))
            self.assertEqual((data["version"], data["pid"]), ("0.7.0", os.getpid()))


class RunTests(unittest.TestCase):
    """run.py's update flags, with every part that would start something replaced."""

    def main(self, *args, env=None):
        with mock.patch.object(sys, "argv", ["run.py", *args]), \
                mock.patch.object(run, "serve", side_effect=SystemExit(0)) as serve, \
                mock.patch.object(run, "App") as app, \
                mock.patch.dict(os.environ, env or {}):
            self.out = io.StringIO()
            with self.assertRaises(SystemExit) as cm, redirect_stdout(self.out):
                run.main()
        return cm.exception.code, app, serve

    def test_the_updater_goes_to_serve_with_the_started_marker(self):
        code, app, serve = self.main("--no-lan", "--no-update-check")
        self.assertEqual(code, 0)
        kw = serve.call_args.kwargs
        upd = kw["updater"]
        self.assertIsInstance(upd, updater.Updater)
        self.assertTrue(upd.no_check)
        self.assertEqual(upd.mode(), "off")
        self.assertEqual(upd.kind, "source")      # from source: tell only, never changed
        self.assertEqual(Path(upd.home), ROOT)
        self.assertTrue(callable(kw["started"]))
        self.assertIs(upd.exit_app, app.return_value.exit_app)
        code, _app, serve = self.main("--no-lan")
        self.assertFalse(serve.call_args.kwargs["updater"].no_check)

    def test_a_test_build_can_be_made_to_fail_at_start(self):
        with mock.patch.object(run, "__version__", "0.7.0-test1"):
            code, app, serve = self.main("--no-lan", env={updater.FAIL_START_ENV: "1"})
        self.assertEqual(code, 1)
        app.assert_not_called()
        self.assertIn("on purpose", self.out.getvalue())
        code, app, _serve = self.main("--no-lan", env={updater.FAIL_START_ENV: "1"})   # a release ignores it
        self.assertEqual(code, 0)
        app.assert_called_once()

    def test_apply_update_from_source_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            code, app, _serve = self.main(updater.APPLY_FLAG, "--home", d, "--", "--source", "sim")
        self.assertEqual(code, 2)
        app.assert_not_called()
        self.assertIn("update folder", self.out.getvalue())

    def test_self_test_from_source_passes(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(run.self_test(ROOT, packaged=False), 0)
        self.assertIn("Self-test passed", out.getvalue())
        code, app, _serve = self.main(updater.SELF_TEST_FLAG)
        self.assertEqual(code, 0)
        self.assertIn("Self-test passed", self.out.getvalue())
        app.assert_not_called()

    def test_every_module_is_on_the_self_test_list(self):
        names = {p.stem for p in (ROOT / "race_engineer").glob("*.py") if p.stem != "__init__"}
        self.assertEqual(set(run.MODULES), names)

    def test_self_test_finds_a_missing_page_and_a_silent_voice(self):
        with tempfile.TemporaryDirectory() as d, redirect_stdout(io.StringIO()) as out:
            with mock.patch.object(server, "WEB", Path(d)):
                self.assertEqual(run.self_test(ROOT, packaged=False), 1)
            self.assertIn("cannot be read", out.getvalue())
            home = Path(d)
            (home / "voice").mkdir()
            (home / "voice" / "RaceEngineerVoice.exe").write_bytes(b"stand-in")
            answers = []

            def fake_run(cmd, **kw):
                answers.append(cmd)
                return types.SimpleNamespace(returncode=rc, stdout=said)
            with mock.patch.dict(sys.modules, {"anthropic": types.ModuleType("anthropic")}), \
                    mock.patch("tkinter.Tk") as tk:              # the start window's toolkit: made, never drawn
                rc, said = 0, '{"helper": "RaceEngineerVoice", "engine": "sherpa-onnx 1.13.8"}'
                self.assertEqual(run.self_test(home, packaged=True, run=fake_run), 0)
                rc, said = 2, '{"error": "ImportError"}'
                self.assertEqual(run.self_test(home, packaged=True, run=fake_run), 1)
            self.assertEqual(answers[0], [str(home / "voice" / "RaceEngineerVoice.exe"), "--version"])
            tk.return_value.destroy.assert_called()

    def test_no_press_enter_on_a_trial_start(self):
        with mock.patch("builtins.input", side_effect=AssertionError("waited for Enter")), \
                mock.patch.dict(os.environ, {updater.TRIAL_ENV: "1"}):
            run._pause("Press Enter")
        with mock.patch("builtins.input", return_value="") as typed, \
                mock.patch.dict(os.environ, {updater.TRIAL_ENV: ""}):
            run._pause("Press Enter")
        typed.assert_called_once()

    def test_run_packaged_asks_the_updater_first(self):
        order = []
        plan = updater.StartPlan("exit", [updater.INSTALLING.format(v="0.7.1")], 0)
        with mock.patch.object(sys, "argv", ["RaceEngineer.exe"]), \
                mock.patch.object(run.updater, "at_start", side_effect=lambda *a, **k: order.append("at_start") or plan), \
                mock.patch.object(run, "main", side_effect=lambda: order.append("main")), \
                mock.patch("builtins.input", side_effect=AssertionError("waited for Enter")), \
                redirect_stdout(io.StringIO()) as out:
            with self.assertRaises(SystemExit) as cm:
                run.run_packaged()
        self.assertEqual(cm.exception.code, 0)
        self.assertEqual(order, ["at_start"])         # handed over: this copy does not start
        self.assertIn("Installing 0.7.1", out.getvalue())
        plan = updater.StartPlan()                    # nothing to do: the race engineer starts
        order.clear()
        with mock.patch.object(sys, "argv", ["RaceEngineer.exe", run.SERVER_FLAG]), \
                mock.patch.object(run.updater, "at_start", side_effect=lambda *a, **k: order.append("at_start") or plan), \
                mock.patch.object(run, "main", side_effect=lambda: order.append("main")):
            run.run_packaged()
        self.assertEqual(order, ["at_start", "main"])

    def test_run_packaged_carries_on_if_the_updater_goes_wrong_at_start(self):
        # An in-place repair that hit a file in use raised out of at_start: the window closed with a
        # traceback on every start. Now it says so, waits for Enter, then the race engineer starts.
        order = []
        with mock.patch.object(sys, "argv", ["RaceEngineer.exe", run.SERVER_FLAG]), \
                mock.patch.object(run.updater, "at_start", side_effect=updater.Locked(updater.LOCKED)), \
                mock.patch.object(run.updater, "hold_folder", return_value=True) as hold, \
                mock.patch.object(run, "main", side_effect=lambda: order.append("main")), \
                mock.patch.dict(os.environ, {updater.TRIAL_ENV: ""}), \
                mock.patch("builtins.input", return_value="") as typed, \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
            run.run_packaged()
        self.assertEqual(order, ["main"])
        typed.assert_called_once()
        self.assertIn("Locked", err.getvalue())
        hold.assert_called_once()

    def test_the_apply_program_can_wait_for_enter(self):
        with mock.patch.object(sys, "argv", ["RaceEngineer.exe", updater.APPLY_FLAG, "--home", "H"]), \
                mock.patch.object(run.updater, "apply_main", return_value=1) as apply_main:
            with self.assertRaises(SystemExit):
                run.main()
        pause = apply_main.call_args.kwargs["pause"]
        with mock.patch("builtins.input", return_value="") as typed, \
                mock.patch.dict(os.environ, {updater.TRIAL_ENV: ""}):
            pause()
        typed.assert_called_once()

    def test_run_packaged_never_hands_over_for_its_own_runs(self):
        for flag in (updater.APPLY_FLAG, updater.SELF_TEST_FLAG, run.SETUP_FLAG):
            with mock.patch.object(sys, "argv", ["RaceEngineer.exe", flag]), \
                    mock.patch.object(run.updater, "at_start", side_effect=AssertionError("at_start")), \
                    mock.patch.object(run, "main") as main:
                run.run_packaged()
            main.assert_called_once()

    def test_a_copy_folder_pauses_so_the_words_can_be_read(self):
        plan = updater.StartPlan("exit", [updater.COPY_FOLDER], 1)
        with mock.patch.object(sys, "argv", ["RaceEngineer.exe"]), \
                mock.patch.object(run.updater, "at_start", return_value=plan), \
                mock.patch.dict(os.environ, {updater.TRIAL_ENV: ""}), \
                mock.patch("builtins.input", return_value="") as typed, redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                run.run_packaged()
        self.assertEqual(cm.exception.code, 1)
        typed.assert_called_once()

    def test_the_console_line_from_source_has_whats_new(self):
        with tempfile.TemporaryDirectory() as d:
            u = updater.Updater(d, "0.7.0", frozen=False, env={}, say=lambda line: None)
            with mock.patch.object(u, "latest", return_value="0.7.1"):
                line = run.console_update_line(u, updater.OUT_SOURCE.format(v="0.7.1"))
                self.assertEqual(line.splitlines(), [
                    updater.OUT_SOURCE.format(v="0.7.1"),
                    "What's new: https://github.com/yiddifliddo/race-pitwall/releases/tag/v0.7.1"])
                self.assertEqual(run.console_update_line(u, "Up to date"), "Up to date")

    def test_help_lists_the_update_options(self):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["run.py", "--help"]), redirect_stdout(out), self.assertRaises(SystemExit):
            run.main()
        text = out.getvalue()
        self.assertIn("--no-update-check", text)
        self.assertIn("--self-test", text)
        self.assertNotIn(updater.APPLY_FLAG, text)     # the updater's own: not for drivers


class StartWindowTests(unittest.TestCase):
    """The download's start window: RaceEngineer.exe with no options opens it (after the updater's
    start-up check), any option starts the console race engineer as before, the console Windows opened
    goes, the start-up check's lines show in the window, a trial start is marked once it is built, and a
    window that cannot open says so. No window is drawn here: the window itself is a stand-in."""

    def test_no_options_opens_the_window_any_option_the_console(self):
        self.assertTrue(run.opens_window([]))
        for argv in ([run.SERVER_FLAG], ["--source", "sim", "--lan"], ["--version"], ["--no-update-check"],
                     ["--port", "8770"]):
            self.assertFalse(run.opens_window(argv), argv)

    def test_the_server_switch_is_an_option_of_its_own(self):
        with mock.patch.object(sys, "argv", ["run.py", run.SERVER_FLAG, "--no-lan", "--no-update-check"]), \
                mock.patch.object(run, "serve", side_effect=SystemExit(0)), \
                mock.patch.object(run, "App") as app, redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                run.main()
        self.assertEqual(cm.exception.code, 0)
        app.assert_called_once()
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["run.py", "--help"]), redirect_stdout(out), self.assertRaises(SystemExit):
            run.main()
        self.assertIn(run.SERVER_FLAG, out.getvalue())

    def test_run_packaged_with_no_options_opens_the_window_after_the_updater(self):
        order = []
        plan = updater.StartPlan(lines=[updater.GAME_LATER.format(v="0.7.5")])
        with mock.patch.object(sys, "argv", ["RaceEngineer.exe"]), \
                mock.patch.object(run.updater, "at_start", side_effect=lambda *a, **k: order.append("at_start") or plan), \
                mock.patch.object(run, "main", side_effect=lambda: order.append("main")), \
                mock.patch.object(run, "run_window", side_effect=lambda lines: order.append(("window", lines)) or 0), \
                redirect_stdout(io.StringIO()) as out:
            with self.assertRaises(SystemExit) as cm:
                run.run_packaged()
        self.assertEqual(cm.exception.code, 0)
        self.assertEqual(order, ["at_start", ("window", plan.lines)])      # never the console race engineer
        self.assertIn("0.7.5", out.getvalue())                             # printed before the console goes
        # A ready update is handed over first: no window from this copy.
        order.clear()
        plan = updater.StartPlan("exit", [updater.INSTALLING.format(v="0.7.5")], 0)
        with mock.patch.object(sys, "argv", ["RaceEngineer.exe"]), \
                mock.patch.object(run.updater, "at_start", side_effect=lambda *a, **k: order.append("at_start") or plan), \
                mock.patch.object(run, "run_window", side_effect=AssertionError("window")), \
                redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                run.run_packaged()
        self.assertEqual(order, ["at_start"])

    def test_the_window_gets_the_lines_and_marks_a_trial_start(self):
        seen = {}
        hidden = []

        def window(first_lines, started):
            seen["lines"] = first_lines
            seen["marked"] = started()
        with tempfile.TemporaryDirectory() as d, mock.patch.object(run, "UPDATE_HOME", Path(d)), \
                mock.patch.dict(os.environ, {updater.TRIAL_ENV: "1"}):
            self.assertEqual(run.run_window(["A line"], hide=lambda: hidden.append(1), open_window=window), 0)
            started = json.loads((Path(d) / "update" / "started.json").read_text(encoding="utf-8"))
            self.assertNotIn(updater.TRIAL_ENV, os.environ)          # the race engineer it starts is no trial
        self.assertEqual(seen["lines"], ["A line"])
        self.assertTrue(seen["marked"])
        self.assertEqual(started["version"], run.__version__)
        self.assertEqual(hidden, [1])
        # An ordinary start writes nothing.
        with tempfile.TemporaryDirectory() as d, mock.patch.object(run, "UPDATE_HOME", Path(d)), \
                mock.patch.dict(os.environ, {updater.TRIAL_ENV: ""}):
            run.run_window([], hide=lambda: None, open_window=window)
            self.assertFalse((Path(d) / "update" / "started.json").exists())
        self.assertFalse(seen["marked"])

    def test_a_window_that_cannot_open_says_so(self):
        def broken(**_kw):
            raise RuntimeError("no Tcl")
        with mock.patch.object(run, "window_problem") as problem:
            self.assertEqual(run.run_window([], hide=lambda: None, open_window=broken), 1)
        self.assertIn("no Tcl", problem.call_args.args[0])

    def test_a_test_build_can_fail_at_start_before_the_window(self):
        with mock.patch.object(run, "__version__", "0.7.0-test1"), \
                mock.patch.dict(os.environ, {updater.FAIL_START_ENV: "1", updater.TRIAL_ENV: "1"}), \
                redirect_stdout(io.StringIO()) as out:
            self.assertEqual(run.run_window([], hide=AssertionError, open_window=AssertionError), 1)
        self.assertIn("on purpose", out.getvalue())

    def test_the_console_goes_only_when_it_is_this_programs_own(self):
        class Kernel:
            def __init__(self, count):
                self.count, self.freed = count, 0

            def GetConsoleProcessList(self, _pids, _size):     # noqa: N802 - Windows' own name
                return self.count

            def FreeConsole(self):                             # noqa: N802
                self.freed += 1
                return 1
        own = Kernel(1)
        with mock.patch.object(sys, "stdout", sys.stdout), mock.patch.object(sys, "stderr", sys.stderr):
            self.assertTrue(run.hide_console(own))
            self.assertEqual(sys.stdout.name, os.devnull)     # printing goes nowhere, never an error
            sys.stdout.close()
        self.assertEqual(own.freed, 1)
        shared = Kernel(2)                                    # started from a command prompt: it stays
        self.assertFalse(run.hide_console(shared))
        self.assertEqual(shared.freed, 0)

    def test_the_self_test_checks_the_windows_toolkit_in_the_download(self):
        with tempfile.TemporaryDirectory() as d, redirect_stdout(io.StringIO()) as out, \
                mock.patch.dict(sys.modules, {"anthropic": types.ModuleType("anthropic")}), \
                mock.patch("tkinter.Tk", side_effect=RuntimeError("no Tcl")):
            self.assertEqual(run.self_test(Path(d), packaged=True), 1)
        self.assertIn("start window's toolkit (Tcl/Tk) does not load", out.getvalue())


class VoiceVersionTests(unittest.TestCase):
    def test_version_loads_the_engine_only(self):
        fake = types.ModuleType("sherpa_onnx")
        fake.__version__ = "1.13.8"
        out = io.StringIO()
        with mock.patch.dict(sys.modules, {"sherpa_onnx": fake}), redirect_stdout(out):
            self.assertEqual(voice_helper.main(["--version"]), 0)
        self.assertEqual(json.loads(out.getvalue()), {"helper": "RaceEngineerVoice", "engine": "sherpa-onnx 1.13.8"})

    def test_version_says_when_the_engine_does_not_load(self):
        out = io.StringIO()
        with mock.patch.dict(sys.modules, {"sherpa_onnx": None}), redirect_stdout(out):
            self.assertEqual(voice_helper.main(["--version"]), 2)
        self.assertIn("error", json.loads(out.getvalue()))


class NotLiveTests(unittest.TestCase):
    def test_waiting_is_not_live_and_a_good_update_is(self):
        class NotYet:
            def poll(self):
                raise SourceNotReady("Waiting for Le Mans Ultimate or iRacing.")
        app = App(NotYet, log_dir=None, use_claude=False)
        self.assertFalse(app.session_live())
        self.assertFalse(app.live_game())


if __name__ == "__main__":
    unittest.main()
