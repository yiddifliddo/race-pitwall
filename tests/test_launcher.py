"""The start window (race_engineer/launcher.py): its settings, the checks, the run.py command line
it builds (which run.py must accept), starting and stopping a real race engineer (the demo race,
voice off, on a test port), opening the window itself without a person, and its icon.

Settings are written to a temporary folder, never the real settings.json."""
import gc
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import launcher  # noqa: E402
from race_engineer.voice import save_voice  # noqa: E402

PORT = int(os.environ.get("RACE_ENGINEER_TEST_PORTS", "8780-8789").partition("-")[2] or 8789)


def real_logs() -> set:
    """Every file in the project's own logs folder (no test may add one)."""
    folder = ROOT / "logs"
    return {str(f) for f in folder.rglob("*") if f.is_file()} if folder.is_dir() else set()


def close_window(root):
    """Close a window the test opened: its timers first (else a later Tk call runs one whose
    command is gone), then the window."""
    for after_id in root.tk.splitlist(root.tk.call("after", "info")):
        root.after_cancel(after_id)
    root.destroy()


class TempSettings(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "settings.json"
        patcher = mock.patch.object(launcher, "SETTINGS", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        # The "Key loaded" tick: never the real registry or environment here.
        patcher = mock.patch.object(launcher, "key_loaded", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        # The results folder's words: never the real registry, processes or game folder here.
        patcher = mock.patch.object(launcher, "find_results", return_value=(None, None))
        patcher.start()
        self.addCleanup(patcher.stop)
        # API Costs: a record of the test's own, never the real logs folder's.
        self.costs_path = Path(d.name) / "logs" / "api-costs.json"
        patcher = mock.patch.object(launcher, "API_COSTS", self.costs_path)
        patcher.start()
        self.addCleanup(patcher.stop)


class SettingsTests(TempSettings):
    def test_defaults_with_no_file(self):
        self.assertEqual(launcher.load(), launcher.DEFAULTS)

    def test_save_and_load_keep_the_voice_entry(self):
        save_voice(self.path, engine="piper", speaker="p226", speed=0.9)
        s = dict(launcher.DEFAULTS, source="lmu", lan=False, port=8770, speak=False, drivers="A,B")
        launcher.save(s)
        self.assertEqual(launcher.load(), s)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["voice"], {"engine": "piper", "speaker": "p226", "speed": 0.9})
        save_voice(self.path, speed=1.0)             # the main page saving the voice keeps the launcher's
        self.assertEqual(launcher.load()["source"], "lmu")

    def test_wrong_kinds_are_ignored(self):
        self.path.write_text(json.dumps({"launcher": {"source": "nfs", "lan": "yes", "port": True,
                                                      "speak": 0, "tyre_sets": 2, "drivers": 5}}),
                             encoding="utf-8")
        s = launcher.load()
        self.assertEqual((s["source"], s["lan"], s["port"], s["speak"]), ("auto", True, 8765, True))
        self.assertEqual((s["tyre_sets"], s["drivers"]), (2, "5"))

    def test_a_broken_file_gives_the_defaults(self):
        self.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(launcher.load(), launcher.DEFAULTS)

    def test_the_mode_is_saved_and_only_a_known_one_is_loaded(self):
        # Race engineer unless Track guide was chosen: the two codes are run.py's --mode choices.
        self.assertEqual(launcher.RUN_MODES, {"engineer": "Race engineer", "track-guide": "Track guide"})
        self.assertEqual(launcher.DEFAULTS["mode"], "engineer")
        self.assertEqual(launcher.load()["mode"], "engineer")
        launcher.save(dict(launcher.DEFAULTS, mode="track-guide", port=8770))
        self.assertEqual(launcher.load()["mode"], "track-guide")
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["launcher"]["mode"], "track-guide")
        launcher.save(dict(launcher.DEFAULTS, mode="engineer"))
        self.assertEqual(launcher.load()["mode"], "engineer")
        # Anything else saved there (the words, another spelling, another kind) is Race engineer, and
        # the rest of what was saved is still read.
        for bad in ("Track guide", "track_guide", "TRACK-GUIDE", "race", "", " track-guide", 5, 1.0, True, None,
                    ["track-guide"], {"track-guide": 1}):
            self.path.write_text(json.dumps({"launcher": {"mode": bad, "port": 8770}}), encoding="utf-8")
            s = launcher.load()
            self.assertEqual((s["mode"], s["port"]), ("engineer", 8770), bad)
            self.assertEqual(launcher.arguments(s)[-2:], ["--mode", "engineer"], bad)

    def test_settings_saved_before_there_was_a_mode_still_load(self):
        # A settings.json written by an older version: every launcher setting but "mode". It loads as it
        # was saved, as Race engineer, and starts with --mode engineer; saving it then writes the mode.
        old = {k: val for k, val in dict(launcher.DEFAULTS, port=8770, source="lmu", speak=False, drivers="A,B",
                                         tyre_sets=2, autostart=True).items() if k != "mode"}
        self.path.write_text(json.dumps({"launcher": old, "voice": {"engine": "windows"}}), encoding="utf-8")
        s = launcher.load()
        self.assertEqual(s, dict(old, mode="engineer"))
        self.assertEqual(launcher.check(s), [])
        args = launcher.arguments(s)
        self.assertEqual((args.count("--mode"), args[args.index("--mode") + 1]), (1, "engineer"))
        launcher.save(s)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["launcher"]["mode"], "engineer")
        self.assertEqual(data["voice"], {"engine": "windows"})          # the rest of the file is kept


class ResultsFolderTests(unittest.TestCase):
    """The start window's LMU results folder row (results_xml.py): the words, and a folder that is not there."""

    def test_words(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(launcher.results_words(None, finder=lambda s: (None, None)),
                             "Not found: start the game once, or set the folder here")
            self.assertEqual(launcher.results_words(None, finder=lambda s: (Path(d), "steam")), "Found (from Steam)")
            self.assertEqual(launcher.results_words(d, finder=lambda s: (Path(d), "setting")), "Found (set here)")
            self.assertIn("not there", launcher.results_words(str(Path(d) / "nope"), finder=lambda s: (None, None)))
            self.assertNotIn(d, launcher.results_words(d, finder=lambda s: (Path(d), "setting")))

    def test_the_hint_in_the_empty_box_only_when_the_folder_was_found(self):
        self.assertEqual(launcher.RESULTS_HINT, "Found automatically, nothing to set")
        self.assertEqual(launcher.results_hint("", "Found (from Steam)"), launcher.RESULTS_HINT)
        self.assertEqual(launcher.results_hint(None, "Found (from the running game)"), launcher.RESULTS_HINT)
        self.assertEqual(launcher.results_hint("   ", "Found (from Steam)"), launcher.RESULTS_HINT)
        # A folder typed in the box: the box shows that, never the hint over it.
        self.assertEqual(launcher.results_hint("D:\\Games\\LMU", "Found (set here)"), "")
        # Not found: there is something to set.
        self.assertEqual(launcher.results_hint("", launcher.results_words(None, finder=lambda s: (None, None))), "")
        self.assertEqual(launcher.results_hint("", ""), "")
        self.assertEqual(launcher.results_hint("", None), "")
        # The box emptied, but the words are still about the folder that was set by hand: they say
        # nothing of whether the game's folder is found without it, so no hint yet.
        self.assertEqual(launcher.results_hint("", "Found (set here)", "D:\\Games\\LMU"), "")
        self.assertEqual(launcher.results_hint("", "Found (from Steam)", ""), launcher.RESULTS_HINT)
        # It is no folder: saved as one it would be refused, so it must never reach the box itself.
        self.assertIsNotNone(launcher.results_problem(launcher.RESULTS_HINT))

    def test_a_folder_that_is_not_there_is_a_problem_and_empty_is_fine(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(launcher.results_problem(""))
            self.assertIsNone(launcher.results_problem(d))
            self.assertIn("not found", launcher.results_problem(str(Path(d) / "nope")))


class CheckTests(unittest.TestCase):
    def test_defaults_are_fine(self):
        self.assertEqual(launcher.check(dict(launcher.DEFAULTS)), [])

    def test_problems_in_plain_words(self):
        s = dict(launcher.DEFAULTS, port="80", tyre_sets="x", max_stint_min="-5", min_drive_min="ten",
                 source="sim", sim_speed="0", sim_minutes="abc")
        problems = launcher.check(s)
        self.assertEqual(len(problems), 6, problems)
        self.assertIn("Port must be from 1024 to 65535.", problems)

    def test_demo_numbers_only_checked_for_the_demo(self):
        self.assertEqual(launcher.check(dict(launcher.DEFAULTS, source="lmu", sim_speed="x")), [])


class ArgumentTests(unittest.TestCase):
    def parse(self, args):
        """run.py's own parser must accept what the window builds."""
        import run
        with mock.patch.object(sys, "argv", ["run.py", *args]), \
                mock.patch.object(run, "serve", side_effect=SystemExit(0)) as serve, \
                mock.patch.object(run, "App") as app:
            with self.assertRaises(SystemExit) as cm:
                run.main()
        self.assertEqual(cm.exception.code, 0)
        return app.call_args, serve.call_args

    def test_defaults(self):
        args = launcher.arguments(dict(launcher.DEFAULTS))
        self.assertEqual(args, ["--source", "auto", "--port", "8765", "--lan", "--voice", "on", "--gap-calls", "on",
                                "--sector-calls", "on", "--plan-calls", "on", "--traffic-calls", "on", "--ask-bernie", "on",
                                "--duck-game", "on", "--duck-percent", "30", "--lap-calls", "on", "--tyre-calls", "on", "--temp-calls", "on", "--out-calls", "on", "--pace-calls", "on", "--close-calls", "on", "--limits-calls", "on", "--tyre-sets", "4",
                                "--mode", "engineer"])
        app, serve = self.parse(args)
        self.assertEqual(serve.args[1:], ("0.0.0.0", 8765))
        self.assertTrue(app.kwargs["voice"])
        self.assertTrue(app.kwargs["ask_bernie"])

    def test_ask_bernie_off(self):
        args = launcher.arguments(dict(launcher.DEFAULTS, ask_bernie=False))
        self.assertEqual(args[args.index("--ask-bernie") + 1], "off")
        app, _ = self.parse(args)
        self.assertFalse(app.kwargs["ask_bernie"])

    def test_everything_switched(self):
        s = dict(launcher.DEFAULTS, source="sim", lan=False, port="8770", speak=False, gap_calls=False,
                 sector_calls=False, claude=False, web_api=False, tyre_sets="0", drivers="A, B",
                 max_stint_min="60", min_drive_min="30.5", share="2,1", sim_speed="5", sim_minutes="45",
                 sim_weather="rain-at:10,dry-at:30")
        args = launcher.arguments(s)
        for part in (["--no-lan"], ["--voice", "off"], ["--no-claude"], ["--drivers", "A, B"],
                     ["--max-stint-min", "60"], ["--min-drive-min", "30.5"], ["--share", "2,1"],
                     ["--speed", "5"], ["--race-minutes", "45"], ["--weather", "rain-at:10,dry-at:30"]):
            self.assertTrue(any(args[i:i + len(part)] == part for i in range(len(args))), part)
        self.assertNotIn("--no-web-api", args)         # Le Mans Ultimate only
        app, serve = self.parse(args)
        self.assertEqual(serve.args[1:], ("127.0.0.1", 8770))
        kw = app.kwargs
        self.assertFalse(kw["use_claude"] or kw["voice"] or kw["gap_calls"] or kw["sector_calls"])
        self.assertIsNone(kw["tyre_sets"])
        self.assertEqual(list(kw["team"].drivers), ["A", "B"])

    def test_the_mode_is_sent_at_every_start(self):
        def mode(s):
            args = launcher.arguments(s)
            self.assertEqual(args.count("--mode"), 1, args)
            return args[args.index("--mode") + 1]
        self.assertEqual(mode(dict(launcher.DEFAULTS)), "engineer")
        self.assertEqual(mode(dict(launcher.DEFAULTS, mode="track-guide")), "track-guide")
        self.assertEqual(mode(dict(launcher.DEFAULTS, mode="track-guide", source="sim", claude=False)), "track-guide")
        # Never anything run.py would refuse: settings from before there was a mode, or a wrong word.
        old = {k: val for k, val in launcher.DEFAULTS.items() if k != "mode"}
        self.assertEqual(mode(old), "engineer")
        self.assertEqual(mode(dict(launcher.DEFAULTS, mode="Track guide")), "engineer")
        # The mode is no problem to start with, and the download sends it too.
        self.assertEqual(launcher.check(dict(launcher.DEFAULTS, mode="track-guide")), [])
        with mock.patch.object(launcher, "PACKAGED", True):
            cmd = launcher.command(dict(launcher.DEFAULTS, mode="track-guide"))
        self.assertEqual(cmd[1], "--server")
        self.assertEqual(cmd[cmd.index("--mode") + 1], "track-guide")

    def test_run_py_takes_both_modes(self):
        for code in launcher.RUN_MODES:
            self.parse(launcher.arguments(dict(launcher.DEFAULTS, mode=code)))
        self.parse(launcher.arguments(dict(launcher.DEFAULTS, mode="track-guide", source="lmu", speak=False)))

    def test_web_api_off_for_le_mans_ultimate(self):
        self.assertIn("--no-web-api", launcher.arguments(dict(launcher.DEFAULTS, web_api=False, source="lmu")))

    def test_command_runs_run_py_with_console_python(self):
        cmd = launcher.command(dict(launcher.DEFAULTS))
        self.assertTrue(cmd[0].lower().endswith("python.exe") or "python" in Path(cmd[0]).name.lower())
        self.assertEqual(cmd[1:3], ["-u", str(ROOT / "run.py")])
        with mock.patch.object(launcher.sys, "executable", r"C:\Python\pythonw.exe"), \
                mock.patch.object(launcher.Path, "exists", return_value=True):
            self.assertEqual(launcher.python_for_child(), str(Path(r"C:\Python") / "python.exe"))

    def test_in_the_download_start_runs_the_exe_with_the_server_switch(self):
        # RaceEngineer.exe with no options opens the start window, so Start gives --server first.
        exe = str(Path(tempfile.gettempdir()) / "RaceEngineer" / "RaceEngineer.exe")
        s = dict(launcher.DEFAULTS)
        with mock.patch.object(launcher, "PACKAGED", True), mock.patch.object(launcher.sys, "executable", exe):
            cmd = launcher.command(s)
        self.assertEqual(cmd[:2], [exe, "--server"])
        self.assertEqual(cmd[2:], launcher.arguments(s))


class StatusTests(unittest.TestCase):
    def test_words(self):
        self.assertEqual(launcher.status_words(None), "Starting...")
        self.assertEqual(launcher.status_words({"waiting": "Waiting for Le Mans Ultimate."}),
                         "Waiting for Le Mans Ultimate.")
        self.assertEqual(launcher.status_words({"ok": True}), "Connected: reading the game")
        self.assertEqual(launcher.status_words({"error": "boom"}), "Problem: boom")

    def test_track_guide_mode_is_said_first(self):
        """/api/health's "mode": the line says Track Guide Mode only when it reports "track-guide" (run.py's
        own word; the same word with an underscore is read as it too)."""
        self.assertEqual(launcher.TRACK_GUIDE_STATUS, "Track Guide Mode")
        guide = {"ok": True, "waiting": None, "error": None, "live": False, "mode": "track-guide"}
        self.assertEqual(launcher.status_words(guide), "Track Guide Mode   Connected: reading the game")
        self.assertEqual(launcher.status_words(dict(guide, waiting="Waiting for Le Mans Ultimate.")),
                         "Track Guide Mode   Waiting for Le Mans Ultimate.")
        self.assertEqual(launcher.status_words(dict(guide, ok=False, error="boom")), "Track Guide Mode   Problem: boom")
        self.assertEqual(launcher.status_words(dict(guide, mode="track_guide")),
                         "Track Guide Mode   Connected: reading the game")
        # The race engineer as always, a race engineer that reports no mode, or anything else there.
        for other in ("engineer", "race", None, "", "Track guide", "TRACK-GUIDE", "trackguide", "guide", 1, True, 0,
                      ["track-guide"], {"on": True}, {"track-guide": True}):
            self.assertEqual(launcher.status_words(dict(guide, mode=other)), "Connected: reading the game", other)
        self.assertEqual(launcher.status_words({"ok": True}), "Connected: reading the game")
        self.assertEqual(launcher.status_words(None), "Starting...")          # nothing heard from it yet
        self.assertTrue(launcher.session_live(dict(guide, live=True)))        # (the mode changes nothing there)

    def test_session_live_goes_by_the_apps_own_flag(self):
        """The first answer after Start (nothing waiting yet, no session either) is not a live session:
        only /api/health's "live" says so."""
        self.assertFalse(launcher.session_live(None))
        self.assertFalse(launcher.session_live({"ok": True, "waiting": None, "error": None, "live": False}))
        self.assertFalse(launcher.session_live({"ok": True, "waiting": None, "error": None}))
        self.assertFalse(launcher.session_live({"ok": False, "error": "boom", "live": False}))
        # A round that failed mid-session: the app still hides its updates, so the window agrees.
        self.assertTrue(launcher.session_live({"ok": False, "error": "boom", "waiting": None, "live": True}))
        self.assertTrue(launcher.session_live({"ok": True, "waiting": None, "error": None, "live": True}))


class KeyTickTests(unittest.TestCase):
    """The start window's "Key loaded" tick: whether a key is there, never the key itself."""
    class Store:
        def __init__(self, value=None, boom=False):
            self.value, self.boom = value, boom

        def read(self):
            if self.boom:
                raise OSError("no registry")
            return self.value

    def test_key_loaded(self):
        fake = "sk-ant-test-0000-bbbbbbbbbbbbbbbbbbbb"
        self.assertTrue(launcher.key_loaded({"ANTHROPIC_API_KEY": fake}, self.Store()))
        self.assertTrue(launcher.key_loaded({}, self.Store(fake)))
        self.assertFalse(launcher.key_loaded({"ANTHROPIC_API_KEY": "  "}, self.Store()))
        self.assertFalse(launcher.key_loaded({}, self.Store(boom=True)))

    def test_words_and_colours(self):
        self.assertEqual(launcher.key_tick_words(None, True), ("\u2713 Key loaded", "ok"))
        self.assertEqual(launcher.key_tick_words(None, False), ("No key", "none"))
        # A running race engineer knows better: a key whose link is failing is red.
        h = {"claude_key": {"state": "failing", "text": "Key loaded, link failing"}}
        self.assertEqual(launcher.key_tick_words(h, True), ("Key loaded, link failing", "failing"))
        self.assertEqual(launcher.KEY_TICK_COLOURS["ok"], "#1a7f37")       # green
        self.assertEqual(launcher.KEY_TICK_COLOURS["none"], "#777777")     # grey
        self.assertEqual(launcher.KEY_TICK_COLOURS["failing"], "#c62828")  # red
        self.assertEqual(launcher.key_tick_words({"ok": True}, False), ("No key", "none"))   # an older app


class EngineTests(unittest.TestCase):
    """A real race engineer: the demo race, voice off, Claude off, this PC only, on a test port."""

    def test_start_reads_output_and_stop_ends_it(self):
        self.assertFalse(launcher.port_busy(PORT), f"port {PORT} is in use")
        # The game's volume left alone (--duck-game off): never the real mixer, even in a run
        # without RACE_ENGINEER_VOICE_DRYRUN.
        s = dict(launcher.DEFAULTS, source="sim", lan=False, port=PORT, speak=False, claude=False,
                 duck_game=False)
        # Its logs (the radio log starts at the first call) go to a temporary folder, never the real
        # logs folder.
        logs = tempfile.TemporaryDirectory()
        self.addCleanup(logs.cleanup)
        before = real_logs()
        eng = launcher.Engine(state_path=Path(logs.name) / "game-volume.json")
        # No update check (never the network, and no update\ folder in the checkout).
        with mock.patch.dict(os.environ, {launcher.updater.NO_CHECK_ENV: "1"}):
            eng.start(launcher.command(s) + ["--logs", logs.name] + ["--no-update-check"])
        self.addCleanup(eng.stop)
        h, lines, deadline = None, [], time.monotonic() + 30
        while time.monotonic() < deadline and h is None:
            time.sleep(0.3)
            h = launcher.health(PORT)
        self.assertIsNotNone(h, "the race engineer did not answer")
        self.assertTrue(eng.running)
        while not eng.lines.empty():
            lines.append(eng.lines.get())
        self.assertTrue(any("Race engineer" in line for line in lines), lines)
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/pit", timeout=3) as r:
            self.assertEqual(r.status, 200)
        pid = eng.proc.pid
        eng.stop()
        self.assertFalse(eng.running)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and launcher.port_busy(PORT):
            time.sleep(0.2)
        self.assertFalse(launcher.port_busy(PORT))
        if sys.platform == "win32":
            import subprocess
            out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True).stdout
            self.assertNotIn(str(pid), out)
        self.assertEqual(real_logs(), before, "the test wrote into the real logs folder")

    def test_stop_when_not_started_is_harmless(self):
        launcher.Engine().stop()

    def test_the_race_engineer_is_told_the_window_runs_it(self):
        # RACE_ENGINEER_START_WINDOW=1 (in the download its /setup then leaves fetching and installing
        # to this window), and never the updater's one-run markers (a trial start, a held update).
        seen = {}

        class Proc:
            stdout = io.StringIO("")

            def wait(self, *_a):
                return 0

            def poll(self):
                return 0

        def popen(cmd, **kw):
            seen.update(kw, cmd=cmd)
            return Proc()
        up = launcher.updater
        with tempfile.TemporaryDirectory() as d, mock.patch.object(launcher.subprocess, "Popen", popen), \
                mock.patch.dict(os.environ, {up.TRIAL_ENV: "1", up.HELD_ENV: "x"}):
            launcher.Engine(state_path=Path(d) / "game-volume.json").start(["race-engineer"])
        env = seen["env"]
        self.assertEqual(env[up.WINDOW_ENV], "1")
        self.assertNotIn(up.TRIAL_ENV, env)
        self.assertNotIn(up.HELD_ENV, env)
        self.assertEqual((env["PYTHONIOENCODING"], env["PYTHONUNBUFFERED"]), ("utf-8", "1"))


def all_widgets(w):
    for c in w.winfo_children():
        yield c
        yield from all_widgets(c)


class KeySettingsTests(TempSettings):
    def test_keys_round_trip_and_keep_the_rest(self):
        launcher.save(dict(launcher.DEFAULTS, source="lmu"))
        launcher.save_keys({"on": True, "game_only": False, "bind": {"plan_a": "ctrl+1", "unlock": "Shift+U"}})
        ks = launcher.load_keys()
        self.assertFalse(ks["game_only"])
        self.assertEqual(ks["bind"]["plan_a"], "Ctrl+1")
        self.assertEqual(ks["bind"]["unlock"], "Shift+U")
        self.assertEqual(ks["bind"]["plan_b"], "")                 # saved as none
        self.assertEqual(launcher.load()["source"], "lmu")

    def test_a_fresh_start_window_has_the_suggested_keys(self):
        self.assertEqual(launcher.load_keys()["bind"], launcher.keys.SUGGESTED)

    def test_the_suggested_keys_button_fills_every_box(self):
        class Box:                                   # a key box's StringVar, without a window
            def __init__(self, text):
                self.text = text

            def set(self, text):
                self.text = text

        boxes = {a: Box("") for a in launcher.keys.ACTIONS}
        boxes["plan_a"].text, boxes["repeat"].text = "Ctrl+1", "Shift+["
        launcher.fill_suggested(boxes)
        self.assertEqual({a: b.text for a, b in boxes.items()}, launcher.keys.SUGGESTED)
        self.assertFalse(self.path.exists())          # nothing saved by the button
        self.assertIn("Le Mans Ultimate", launcher.SUGGESTED_NOTE)
        self.assertTrue(launcher.KEYS_HINT.startswith(launcher.SUGGESTED_NOTE))
        self.assertIn("Shift+B", launcher.KEYS_HINT)

    def test_keys_words(self):
        self.assertEqual(launcher.keys_words({"on": True, "keys": {"plan_a": "Shift+A"}}), "Keys working: Plan A Shift+A")
        self.assertEqual(launcher.keys_words({"on": False, "problem": "no keys set"}), "Keys not working: no keys set")
        self.assertEqual(launcher.keys_words(None), "")


class ScreenButtonTests(unittest.TestCase):
    """The start window's screen buttons match the touch tabs on every page (web/tabs.css)."""

    def test_the_four_buttons_match_the_tabs(self):
        import re
        self.assertEqual(launcher.PAGE_BUTTONS, (("Main screen", "/"), ("Pit screen", "/pit"),
                                                 ("Stops", "/stops"), ("Review", "/review")))
        page = (ROOT / "race_engineer" / "web" / "index.html").read_text(encoding="utf-8")
        nav = page[page.index('<nav class="tabs"'):page.index("</nav>")]
        tabs = re.findall(r'<a class="tab" href="([^"]+)"[^>]*>([^<]+)</a>', nav)
        self.assertEqual([path for _, path in launcher.PAGE_BUTTONS], [href for href, _ in tabs])
        # The same words as the tabs ("Main screen" for the Main tab, "Pit screen" for Pit).
        for (words, _), (_, tab) in zip(launcher.PAGE_BUTTONS, tabs):
            self.assertTrue(words.startswith(tab), (words, tab))
        self.assertNotIn("Past laps", [words for words, _ in launcher.PAGE_BUTTONS])

    def test_the_race_plan_button_is_gone_and_the_race_day_brief_has_its_own(self):
        # The Race Day Brief takes the old Race plan button's place: a button of the start window
        # itself (beside Start and Restart), not a page of the running race engineer.
        self.assertFalse(hasattr(launcher, "PLAN_BUTTON"))
        self.assertEqual(launcher.BRIEF_BUTTON, "Race Day Brief")
        self.assertEqual(len(launcher.PAGE_BUTTONS), 4)
        self.assertNotIn("/plan", [path for _, path in launcher.PAGE_BUTTONS])
        self.assertNotIn("Race plan", (ROOT / "race_engineer" / "launcher.py").read_text(encoding="utf-8"))
        self.assertEqual(launcher.LOGS, launcher.ROOT / "logs")


class WindowTests(TempSettings):
    def test_the_window_opens_and_closes(self):
        try:
            import tkinter
            tkinter.Tk().destroy()
        except Exception as exc:                     # no screen (a build server): nothing to show
            self.skipTest(f"no Tk: {exc}")
        # The window's update check: a temporary folder, and off (never the network).
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        for p in (mock.patch.object(launcher, "UPDATE_HOME", Path(home.name)),
                  mock.patch.dict(os.environ, {launcher.updater.NO_CHECK_ENV: "1"})):
            p.start()
            self.addCleanup(p.stop)
        before = {t for t in threading.enumerate() if t.name == "updater"}

        def new_updaters():
            return [t for t in threading.enumerate() if t.name == "updater" and t.is_alive() and t not in before]
        seen = {}

        def mainloop(root):
            # Never shown: a window that appears, even for a moment, takes the focus from the game
            # (a test run once froze a race this way). Withdrawn before it is first drawn.
            root.withdraw()
            root.update()
            seen["title"] = root.title()
            seen["widgets"] = len(root.winfo_children())
            entries = [w for w in all_widgets(root) if w.winfo_class() == "TEntry"]
            seen["keys"] = [w.get() for w in entries]
            # The "Suggested keys" button fills the key boxes again after they are emptied.
            boxes = [w for w in entries if w.get() in launcher.keys.SUGGESTED.values()]
            for w in boxes:
                w.delete(0, "end")
            button = next(w for w in all_widgets(root) if w.winfo_class() == "TButton"
                          and w.cget("text") == "Suggested keys")
            button.invoke()
            seen["filled"] = sorted(w.get() for w in boxes)
            # The hint sits beside the button, in its row, not in a row of its own below it.
            hint = next(w for w in all_widgets(root) if w.winfo_class() == "TLabel"
                        and w.cget("text") == launcher.KEYS_HINT)
            seen["hint_beside_button"] = hint.master is button.master
            # The update choice (tell only from source) and no "What's new" until a version is out.
            combos = [w for w in all_widgets(root) if w.winfo_class() == "TCombobox"]
            seen["update_choice"] = any(tuple(w.cget("values")) == tuple(launcher.UPDATE_MODES.values())
                                        for w in combos)
            seen["whats_new_shown"] = any(w.winfo_class() == "TButton" and w.cget("text") == "What's new"
                                          and w.winfo_manager() for w in all_widgets(root))
            seen["updater_running"] = bool(new_updaters())
            labels = [w.cget("text") for w in all_widgets(root) if w.winfo_class() in ("TLabel", "TCheckbutton")]
            seen["no_key"] = "No key" in labels                            # key_loaded is False here
            seen["ask_tick"] = any(str(t).startswith("Ask Bernie") for t in labels)
            buttons = [w.cget("text") for w in all_widgets(root) if w.winfo_class() == "TButton"]
            seen["screens"] = [t for t in buttons if t in dict(launcher.PAGE_BUTTONS)]
            close_window(root)

        with mock.patch("tkinter.Tk.mainloop", mainloop):
            launcher.main()
        gc.collect()                                 # the window's variables go here, on this thread
        self.assertTrue(seen["title"].startswith("Race engineer"))
        self.assertTrue(seen["no_key"])
        self.assertTrue(seen["ask_tick"])
        # The four screen buttons, in the touch tabs' order.
        self.assertEqual(seen["screens"], ["Main screen", "Pit screen", "Stops", "Review"])
        for combo in launcher.keys.SUGGESTED.values():
            self.assertIn(combo, seen["keys"])
        self.assertEqual(seen["filled"], sorted(launcher.keys.SUGGESTED.values()))
        self.assertTrue(seen["hint_beside_button"])
        self.assertGreater(seen["widgets"], 1)
        self.assertFalse(self.path.exists())          # nothing saved just by opening it
        self.assertTrue(seen["update_choice"])
        self.assertFalse(seen["whats_new_shown"])
        self.assertTrue(seen["updater_running"])
        # Its check thread ends with the window: nothing is checked once it is closed.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and new_updaters():
            time.sleep(0.05)
        self.assertFalse(new_updaters())
        self.assertFalse((Path(launcher.UPDATE_HOME) / "update").exists())

    def test_the_stream_deck_box(self):
        """The box shows the path to run, and its buttons copy it and open the icons folder: the
        clipboard and Explorer are stand-ins here, never the real ones."""
        try:
            import tkinter
            tkinter.Tk().destroy()
        except Exception as exc:
            self.skipTest(f"no Tk: {exc}")
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        opened = []
        for p in (mock.patch.object(launcher, "UPDATE_HOME", Path(home.name)),
                  mock.patch.dict(os.environ, {launcher.updater.NO_CHECK_ENV: "1"}),
                  mock.patch.object(launcher.streamdeck.os, "startfile", opened.append, create=True)):
            p.start()
            self.addCleanup(p.stop)
        seen = {}

        def mainloop(root):
            root.withdraw()                          # never shown (see above)
            root.update()
            clip = []
            root.clipboard_clear = lambda: clip.append("cleared")
            root.clipboard_append = clip.append
            box = next(w for w in all_widgets(root) if w.winfo_class() == "TLabelframe"
                       and w.cget("text").startswith("Stream Deck"))
            seen["path"] = [w.get() for w in all_widgets(box) if w.winfo_class() == "TEntry"]
            seen["steps"] = [w.cget("text") for w in all_widgets(box) if w.winfo_class() == "TLabel"]
            buttons = {w.cget("text"): w for w in all_widgets(box) if w.winfo_class() == "TButton"}
            buttons["Copy path"].invoke()
            seen["clip"] = clip
            seen["copied"] = buttons["Copy path"].cget("text")
            buttons["Open icons folder"].invoke()
            # The box is in the right-hand column, under the keys box.
            seen["under_keys"] = box.master.pack_slaves().index(box) == 1 + next(
                i for i, w in enumerate(box.master.pack_slaves()) if w.winfo_class() == "TLabelframe"
                and w.cget("text") == "Keys and Stream Deck")
            close_window(root)

        with mock.patch("tkinter.Tk.mainloop", mainloop):
            launcher.main()
        gc.collect()
        bat = str(ROOT / "Start race engineer.bat")
        self.assertEqual(seen["path"], [bat])
        self.assertEqual(seen["clip"], ["cleared", bat])
        self.assertEqual(seen["copied"], "Copied")
        self.assertEqual(opened, [str(ROOT / "streamdeck" / "png")])
        self.assertIn(launcher.start_key_words(), seen["steps"])
        self.assertTrue(seen["under_keys"])
        self.assertFalse(self.path.exists())          # nothing saved by the buttons

    def test_the_window_opens_without_its_icon(self):
        """No icon file (or a broken one): the window opens all the same, with Tk's own icon."""
        try:
            import tkinter
            tkinter.Tk().destroy()
        except Exception as exc:
            self.skipTest(f"no Tk: {exc}")
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        for p in (mock.patch.object(launcher, "UPDATE_HOME", Path(home.name)),
                  mock.patch.object(launcher, "ICON_DIR", Path(home.name) / "no-icons"),
                  mock.patch.dict(os.environ, {launcher.updater.NO_CHECK_ENV: "1"})):
            p.start()
            self.addCleanup(p.stop)
        seen = {}
        real_set_icon = launcher.set_icon

        def set_icon(root, folder=None):
            seen["icon"] = real_set_icon(root, folder)
            return seen["icon"]

        def mainloop(root):
            root.withdraw()                          # never shown (see above)
            root.update()
            seen["title"] = root.title()
            close_window(root)

        with mock.patch("tkinter.Tk.mainloop", mainloop), mock.patch.object(launcher, "set_icon", set_icon):
            launcher.main()
        gc.collect()
        self.assertIs(seen["icon"], False)
        self.assertTrue(seen["title"].startswith("Race engineer"))


class IconTests(unittest.TestCase):
    """launcher.set_icon: the race engineer's own icon when it is there, never a failure when not."""

    def setUp(self):
        try:
            import tkinter
            self.root = tkinter.Tk()
        except Exception as exc:
            self.skipTest(f"no Tk: {exc}")
        self.root.withdraw()                         # never shown: it would take the focus from a game
        self.addCleanup(self.root.destroy)
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.folder = Path(d.name)

    def test_the_icon_is_set_from_the_web_folder(self):
        self.assertEqual(launcher.ICON_DIR, ROOT / "race_engineer" / "web")
        self.assertTrue((launcher.ICON_DIR / "favicon.ico").is_file())
        self.assertTrue((launcher.ICON_DIR / "favicon.png").is_file())
        self.assertIs(launcher.set_icon(self.root), True)

    def test_the_png_is_used_without_the_ico(self):
        (self.folder / "favicon.png").write_bytes((launcher.ICON_DIR / "favicon.png").read_bytes())
        self.assertIs(launcher.set_icon(self.root, self.folder), True)

    def test_a_missing_folder_is_no_failure(self):
        self.assertIs(launcher.set_icon(self.root, self.folder / "gone"), False)

    def test_broken_files_are_no_failure(self):
        (self.folder / "favicon.ico").write_bytes(b"not an icon")
        (self.folder / "favicon.png").write_bytes(b"not a picture")
        self.assertIs(launcher.set_icon(self.root, self.folder), False)
        (self.folder / "favicon.ico").unlink()
        self.assertIs(launcher.set_icon(self.root, self.folder), False)
        # A broken .ico with a good PNG: the PNG.
        (self.folder / "favicon.ico").write_bytes(b"not an icon")
        (self.folder / "favicon.png").write_bytes((launcher.ICON_DIR / "favicon.png").read_bytes())
        self.assertIs(launcher.set_icon(self.root, self.folder), True)

    @unittest.skipUnless(sys.platform == "win32", "the .ico is used on Windows only")
    def test_a_cut_short_ico_falls_back_to_the_png(self):
        """An .ico with a good header but cut short, or garbage after it, is passed over for the PNG
        (Tk would take it without a word and show a blank icon)."""
        import tkinter
        whole = (launcher.ICON_DIR / "favicon.ico").read_bytes()
        (self.folder / "favicon.png").write_bytes((launcher.ICON_DIR / "favicon.png").read_bytes())
        for broken in (whole[:40], whole[:-1], b"\0\0\1\0" + b"\xff" * 200):
            root = tkinter.Tk()
            root.withdraw()
            try:
                (self.folder / "favicon.ico").write_bytes(broken)
                self.assertIs(launcher.set_icon(root, self.folder), True)
                self.assertTrue(hasattr(root, "race_engineer_icon"), "the PNG was not used")
            finally:
                root.destroy()
        # The whole file: the .ico itself, not the PNG.
        (self.folder / "favicon.ico").write_bytes(whole)
        self.assertIs(launcher.set_icon(self.root, self.folder), True)
        self.assertFalse(hasattr(self.root, "race_engineer_icon"))


class IcoCheckTests(unittest.TestCase):
    """launcher.ico_ok: the whole .ico is looked at, not only its first 4 bytes."""

    def test_the_shipped_favicon_is_whole(self):
        self.assertTrue(launcher.ico_ok((launcher.ICON_DIR / "favicon.ico").read_bytes()))

    def test_broken_files(self):
        whole = (launcher.ICON_DIR / "favicon.ico").read_bytes()
        count = int.from_bytes(whole[4:6], "little")
        for data in (b"", b"\0\0\1\0", b"\0\0\1\0\0\0", whole[:40], whole[:6 + 16 * count], whole[:-1],
                     b"\0\0\1\0" + b"\xff" * 200, b"\0\0\2\0" + whole[4:], b"not an icon"):
            self.assertFalse(launcher.ico_ok(data), data[:24])

    def test_a_bitmap_entry_is_accepted(self):
        import struct
        bmp = struct.pack("<IiiHHIIiiII", 40, 16, 32, 1, 32, 0, 0, 0, 0, 0, 0) + b"\0" * (16 * 16 * 4 + 16 * 4)
        ico = struct.pack("<HHH", 0, 1, 1) + struct.pack("<BBBBHHII", 16, 16, 0, 0, 1, 32, len(bmp), 22) + bmp
        self.assertTrue(launcher.ico_ok(ico))
        self.assertFalse(launcher.ico_ok(ico[:22] + b"\xff" + ico[23:]))   # no BITMAPINFOHEADER there
        self.assertFalse(launcher.ico_ok(ico[:-1]))                         # cut short


class WindowWordsTests(unittest.TestCase):
    def test_the_updaters_lines_point_at_this_window(self):
        got = []
        say = launcher.window_words(got.append)
        say(launcher.updater.OUT_TELL.format(v="0.7.5"))
        say(launcher.updater.READY_LINE.format(v="0.7.5"))
        say("Up to date")
        self.assertEqual(got, ["Race engineer 0.7.5 is out. Press Download here to fetch it.",
                               "Race engineer 0.7.5 is ready. It goes in the next time this window opens, "
                               "or press Install and restart now here.",
                               "Up to date"])

    def test_an_update_goes_in_when_this_window_next_opens(self):
        # In the download the window holds the folder while it is open, so pressing Start never puts an
        # update in: only opening RaceEngineer.exe (this window) again, or Install and restart now.
        up = launcher.updater
        self.assertEqual(launcher.here_words(up.READY_LINE.format(v="0.7.5")),
                         "Race engineer 0.7.5 is ready. It goes in the next time this window opens, or press "
                         "Install and restart now here.")
        self.assertEqual(launcher.here_words(up.GAME_LATER.format(v="0.7.5")),
                         "A game is running, so 0.7.5 goes in next time this window opens.")
        self.assertEqual(launcher.here_words(up.CARD_TEXT), "Updates are on: new versions download while the "
                         "game is closed and go in next time this window opens.")
        st = {"kind": "packaged", "state": "ready", "ready": "0.7.5", "line": "0.7.5 is ready: used next time you start.",
              "can": {"install": True}}
        self.assertEqual(launcher.update_view(st)["line"], "0.7.5 is ready: used next time this window opens.")
        view = launcher.update_view({"kind": "packaged", "card": True, "card_text": up.CARD_TEXT, "can": {}})
        self.assertIn("go in next time this window opens.", view["line"])
        # From source the lines are tell only and none of them changes.
        line = up.OUT_SOURCE.format(v="0.7.5")
        self.assertEqual(launcher.here_words(line), line)


class UpdateLineTests(unittest.TestCase):
    def test_the_source_line_is_tell_only(self):
        from race_engineer import updater
        line = updater.OUT_SOURCE.format(v="0.7.1")
        self.assertEqual(line, "Race engineer 0.7.1 is out. Stop the race engineer, then git pull, or download "
                               "the new source zip. Your settings.json and logs stay in this folder.")
        with tempfile.TemporaryDirectory() as d:
            u = updater.Updater(d, "0.7.0", frozen=False, env={})
            self.assertEqual(u.kind, "source")
            self.assertEqual(u.mode(), "tell")          # "fetch for me" is told only from source


class StartKeyTests(unittest.TestCase):
    """The Stream Deck box's parts without a window: the path, the steps, Copy and the icons folder."""

    def test_from_source_the_key_opens_the_start_window(self):
        self.assertFalse(launcher.PACKAGED)
        bat = ROOT / "Start race engineer.bat"
        self.assertTrue(bat.is_file())
        self.assertEqual(launcher.start_key_path(), str(bat))
        with tempfile.TemporaryDirectory() as d, mock.patch.object(launcher, "ROOT", Path(d)):
            self.assertEqual(launcher.start_key_path(), "")            # no .bat there: nothing to copy

    def test_the_download_runs_race_engineer_exe(self):
        exe = str(Path(tempfile.gettempdir()) / "RaceEngineer" / "RaceEngineer.exe")
        with mock.patch.object(launcher, "PACKAGED", True), mock.patch.object(launcher.sys, "executable", exe):
            self.assertEqual(launcher.start_key_path(), str(Path(exe).resolve()))
            words = launcher.start_key_words()
        # RaceEngineer.exe opens the start window too: its tick makes one press start everything.
        self.assertIn("4 Tick 'Start the race engineer when this window opens'", words)

    def test_the_steps(self):
        words = launcher.start_key_words()
        for part in ("1 In Stream Deck drag System > Open onto a key.", "2 Paste the path into App/File.",
                     "3 Set the icon from file: " + str(Path("streamdeck") / "png" / "start.png") + ".",
                     "4 Tick 'Start the race engineer when this window opens'",
                     "so one press starts everything."):
            self.assertIn(part, words)
        self.assertTrue((ROOT / "streamdeck" / "png" / "start.png").is_file())

    def test_copy_uses_tks_own_clipboard(self):
        widget = mock.Mock()
        self.assertEqual(launcher.copy_path(widget, r"D:\RE\Start race engineer.bat"), "Copied: paste it into App/File.")
        widget.clipboard_clear.assert_called_once_with()
        widget.clipboard_append.assert_called_once_with(r"D:\RE\Start race engineer.bat")
        widget = mock.Mock()
        self.assertIn("is not in this folder", launcher.copy_path(widget, ""))
        widget.clipboard_append.assert_not_called()

    def test_open_icons_folder(self):
        opened = []
        self.assertEqual(launcher.open_icons(opened.append), "")
        self.assertEqual(opened, [str(ROOT / "streamdeck" / "png")])
        with tempfile.TemporaryDirectory() as d, mock.patch.object(launcher, "ROOT", Path(d)):
            opened.clear()
            self.assertIn("No icons folder", launcher.open_icons(opened.append))
            self.assertEqual(opened, [])                                # a missing folder is never opened

        def fails(_path):
            raise OSError(5, "Access is denied")
        self.assertIn("Could not open", launcher.open_icons(fails))


# -- the set-up moved off the Main screen: updates, Test voice, the live voice, the key ------------

def status(**over) -> dict:
    """An Updater.status() as the race engineer gives it, for a downloaded copy with nothing new."""
    st = {"version": "0.7.1", "kind": "packaged", "mode": "auto", "card": False, "card_text": None,
          "state": "up_to_date", "line": "Up to date", "latest": "0.7.1", "ready": None, "progress": None,
          "notes": [], "notes_url": None, "previous": None, "checked_at": 1.0, "updated": None,
          "rolled_back": None, "went_back": None, "game": False, "test_source": False, "source_note": None,
          "can": {"download": False, "install": False, "skip": False, "check": True, "go_back": False}}
    st.update(over)
    return st


NOTES = "https://github.com/yiddifliddo/race-pitwall/releases/tag/v{}".format


class UpdateViewTests(unittest.TestCase):
    """What the window's update row shows (update_view): the same choices as /setup's Updates panel."""

    def test_the_choices_for_each_install(self):
        self.assertEqual(list(launcher.update_modes("source").values()), ["Just tell me", "Never check"])
        self.assertEqual(list(launcher.update_modes("packaged").values()),
                         ["Fetch new versions for me", "Just tell me", "Never check"])
        self.assertEqual(launcher.update_modes("source"), launcher.UPDATE_MODES)

    def test_nothing_for_no_status_or_an_updater_copy(self):
        for st in (None, status(kind="copy")):
            view = launcher.update_view(st)
            self.assertEqual((view["line"], view["buttons"], view["card"]), ("", [], None))

    def test_from_source_a_new_version_is_told_about(self):
        st = status(kind="source", mode="tell", state="available", latest="0.7.2",
                    line="Race engineer 0.7.2 is out. Stop the race engineer, then git pull ...",
                    notes=[{"version": "0.7.2", "notes": ["Touch tabs"]}], notes_url=NOTES("0.7.2"),
                    can={"download": False, "install": False, "skip": True, "check": True, "go_back": False})
        view = launcher.update_view(st, NOTES)
        self.assertEqual(view["buttons"], ["check", "skip"])          # never Download or Install from source
        self.assertEqual(view["notes_url"], NOTES("0.7.2"))
        self.assertTrue(view["line"].startswith("Race engineer 0.7.2 is out."))

    def test_a_downloaded_copy_has_every_button_it_can_use(self):
        st = status(state="ready", ready="0.7.2", previous="0.7.0", line="0.7.2 is ready: used next time you start.",
                    can={"download": False, "install": True, "skip": True, "check": True, "go_back": True})
        view = launcher.update_view(st, NOTES)
        self.assertEqual(view["buttons"], ["check", "skip", "install", "go_back"])
        self.assertEqual(view["go_back"], "Go back to 0.7.0")
        st = status(state="available", latest="0.7.2", can={"download": True, "skip": True, "check": True})
        self.assertEqual(launcher.update_view(st)["buttons"], ["check", "skip", "download"])
        self.assertEqual(dict(launcher.UPDATE_BUTTONS)["install"], "Install and restart now")

    def test_no_button_while_a_game_runs(self):
        st = status(game=True, state="ready", ready="0.7.2",
                    can={"download": True, "install": True, "skip": True, "check": True, "go_back": True})
        view = launcher.update_view(st)
        self.assertEqual(view["buttons"], [])
        self.assertEqual(view["line"], launcher.UPDATE_GAME_LINE)

    def test_the_one_time_cards(self):
        view = launcher.update_view(status(card=True, card_text=launcher.updater.CARD_TEXT))
        self.assertEqual(view["card"], "first_run")
        self.assertTrue(view["line"].startswith(launcher.here_words(launcher.updater.CARD_TEXT)))
        view = launcher.update_view(status(updated={"version": "0.7.2", "notes": ["Touch tabs"]}), NOTES)
        self.assertEqual((view["card"], view["notes_url"]), ("updated", NOTES("0.7.2")))
        self.assertEqual(view["line"], "Updated to 0.7.2. What's new: Touch tabs")
        self.assertEqual(launcher.update_view(status(went_back={"version": "0.7.0"}))["line"], "You are back on 0.7.0.")
        issue = launcher.updater.issue_url("0.7.2", "0.7.1", "did not start")
        view = launcher.update_view(status(rolled_back={"version": "0.7.2", "from": "0.7.1", "issue_url": issue}))
        self.assertEqual(view["card"], "rolled_back")
        self.assertEqual(view["tell_url"], issue)
        self.assertIn("so you are back on 0.7.1", view["line"])
        # A Tell us address that is not the project's own new-issue page is never offered.
        view = launcher.update_view(status(rolled_back={"version": "0.7.2", "from": "0.7.1",
                                                        "issue_url": "https://example.com/x"}))
        self.assertIsNone(view["tell_url"])
        # A card says so while a game runs, with no buttons.
        view = launcher.update_view(status(game=True, went_back={"version": "0.7.0"}))
        self.assertEqual(view["line"], "You are back on 0.7.0. " + launcher.UPDATE_GAME_LINE)


class StubUpdater:
    """Stands in for updater.Updater in the window: records every call, never the network."""
    kind, state, calls, made, refuse = "packaged", status(), [], [], set()

    def __init__(self, home, version, *, frozen, settings_path=None, say=print, argv=(), exit_app=None, **_kw):
        StubUpdater.made.append({"argv": list(argv), "exit_app": exit_app})
        self.source = mock.Mock(notes_url=NOTES)

    def mode(self):
        return "auto"

    def status(self):
        return StubUpdater.state

    def gate(self):
        return bool(StubUpdater.state.get("game"))

    def start(self):
        pass

    def stop(self):
        pass

    def latest(self):
        return None

    def __getattr__(self, name):                       # check_now, skip, download, install_now, go_back, ...
        if name in ("check_now", "skip", "download", "install_now", "go_back", "set_mode", "dismiss"):
            ok = name not in StubUpdater.refuse
            return lambda *a: (StubUpdater.calls.append((name, *a)), (ok, f"{name} {'done' if ok else 'refused'}"))[1]
        raise AttributeError(name)


class UpdateActionTests(unittest.TestCase):
    def setUp(self):
        StubUpdater.calls = []

    def test_each_button_calls_the_updater(self):
        upd = StubUpdater(None, "0.7.1", frozen=True)
        for action, method in (("check", "check_now"), ("skip", "skip"), ("download", "download"),
                               ("install", "install_now"), ("go_back", "go_back")):
            self.assertEqual(launcher.update_action(upd, action), f"{method} done")
        self.assertEqual([c[0] for c in StubUpdater.calls], ["check_now", "skip", "download", "install_now", "go_back"])
        self.assertEqual(launcher.update_action(upd, "nonsense"), "")

    def test_ok_closes_the_card(self):
        upd = StubUpdater(None, "0.7.1", frozen=True)
        launcher.update_action(upd, "ok", card="first_run", mode="tell")    # the choice in the box, kept
        launcher.update_action(upd, "ok", card="updated")
        self.assertEqual(StubUpdater.calls, [("set_mode", "tell"), ("dismiss", "updated")])
        self.assertEqual(launcher.update_action(upd, "ok"), "")

    def test_a_real_source_updater_refuses_check_while_a_game_runs(self):
        """Only Check now is tried against the game gate here: a source Updater refuses Install because it
        is not the download, before it gets to the gate. The window's own gate for Install and Go back
        (status() asked again at the press) is in SetupWindowTests."""
        with tempfile.TemporaryDirectory() as d:
            upd = launcher.updater.Updater(d, "0.7.1", frozen=False, env={}, gate=lambda: True,
                                           settings_path=Path(d) / "settings.json")
            self.assertEqual(upd.kind, "source")
            self.assertEqual(launcher.update_do(upd, "check"), (False, launcher.updater.CLOSE_GAME))
            self.assertEqual(launcher.update_action(upd, "install"),
                             "Updates go in only in the downloaded race engineer.")
            self.assertFalse((Path(d) / "update").exists())               # a source folder is never written

    def test_update_do_says_whether_it_did(self):
        upd = StubUpdater(None, "0.7.1", frozen=True)
        self.assertEqual(launcher.update_do(upd, "install"), (True, "install_now done"))
        StubUpdater.refuse = {"install_now"}
        try:
            self.assertEqual(launcher.update_do(upd, "install"), (False, "install_now refused"))
        finally:
            StubUpdater.refuse = set()
        self.assertEqual(launcher.update_do(upd, "nonsense"), (False, ""))
        self.assertEqual(launcher.update_do(upd, "ok"), (False, ""))

    def test_check_and_skip_are_passed_on_to_a_running_race_engineer(self):
        self.assertEqual(launcher.update_relay("check", None), {"action": "check"})
        self.assertEqual(launcher.update_relay("skip", status(latest="0.7.2")), {"action": "skip", "version": "0.7.2"})
        self.assertEqual(launcher.update_relay("skip", status(latest=None, ready="0.7.3")),
                         {"action": "skip", "version": "0.7.3"})
        self.assertEqual(launcher.update_relay("skip", status(latest="<b>x</b>")), {"action": "skip"})
        self.assertEqual(launcher.update_relay("skip", None), {"action": "skip"})
        for action in ("download", "install", "go_back", "ok"):
            self.assertIsNone(launcher.update_relay(action, status()))

    def test_a_failing_updater_never_stops_the_window(self):
        upd = mock.Mock()
        upd.check_now.side_effect = RuntimeError("boom")
        self.assertEqual(launcher.update_action(upd, "check"), "Update problem: RuntimeError")


class ApiPostTests(unittest.TestCase):
    """The window's posts to the running race engineer: this PC, JSON, no Origin header."""

    def test_the_request(self):
        seen = {}

        class Answer:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b'{"ok": true, "engine": "piper"}'

        def urlopen(req, timeout):
            seen.update(url=req.full_url, method=req.get_method(), body=req.data, headers=dict(req.header_items()),
                        timeout=timeout)
            return Answer()
        answer = launcher.api_post(8765, "/api/voice", {"speed": 1.0}, urlopen=urlopen)
        self.assertEqual(answer, {"ok": True, "engine": "piper"})
        self.assertEqual(seen["url"], "http://127.0.0.1:8765/api/voice")
        self.assertEqual(seen["method"], "POST")
        self.assertEqual(json.loads(seen["body"]), {"speed": 1.0})
        self.assertEqual(seen["headers"].get("Content-type"), "application/json")
        self.assertNotIn("Origin", seen["headers"])

    def test_an_error_answer_and_no_answer(self):
        import io
        import urllib.error

        def refused(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 400, "Bad", {}, io.BytesIO(b'{"error": "speed must be"}'))
        self.assertEqual(launcher.api_post(8765, "/api/voice", {}, urlopen=refused), {"error": "speed must be"})

        def down(req, timeout):
            raise ConnectionRefusedError(10061, "refused")
        self.assertIsNone(launcher.api_post(8765, "/api/voice", {}, urlopen=down))

        import http.client

        def broken(req, timeout):                       # not an OSError: it must not escape either
            raise http.client.IncompleteRead(b"{")
        self.assertIsNone(launcher.api_post(8765, "/api/voice", {}, urlopen=broken))

        def bad_line(req, timeout):
            raise http.client.BadStatusLine("nonsense")
        self.assertIsNone(launcher.api_post(8765, "/api/voice", {}, urlopen=bad_line))

    def test_over_http_to_a_real_race_engineer_server(self):
        """POST /api/voice from the window reaches a real server on a test port: no Origin header is taken
        from a program on this PC (a stand-in App, never the voice)."""
        from race_engineer import server
        got = []

        class App:
            port, allow_hosts, error, waiting = PORT - 1, (), None, None

            def set_voice(self, body):
                got.append(body)
                return 200, {"ok": True, "speed": body.get("speed")}
        httpd = server.ThreadingHTTPServer(("127.0.0.1", PORT - 1), server.make_handler(App()))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            self.assertEqual(launcher.api_post(PORT - 1, "/api/voice", {"speed": 1.0}), {"ok": True, "speed": 1.0})
        finally:
            httpd.shutdown()
            httpd.server_close()
        self.assertEqual(got, [{"speed": 1.0}])


class LiveVoiceTests(unittest.TestCase):
    def test_only_what_changed_and_auto_as_it_starts(self):
        before = {"engine": "auto", "speaker": "p254", "speed": 0.85, "traffic": True}
        self.assertEqual(launcher.live_voice_body(before, before, piper=True), {})
        self.assertEqual(launcher.live_voice_body({**before, "speed": 1.0}, before, piper=True), {"speed": 1.0})
        self.assertEqual(launcher.live_voice_body({**before, "speaker": "p228", "traffic": False}, before, piper=True),
                         {"speaker": "p228", "traffic": False})
        windows = {**before, "engine": "windows"}
        self.assertEqual(launcher.live_voice_body(windows, before, piper=True), {"engine": "windows"})
        self.assertEqual(launcher.live_voice_body(before, windows, piper=True), {"engine": "piper"})
        self.assertEqual(launcher.live_voice_body(before, windows, piper=False), {"engine": "windows"})

    def test_no_traffic_in_the_body_when_the_window_leaves_it_out(self):
        # Track Guide Mode: the window gives no "traffic" (voice_now), so none is ever posted, whatever
        # the tick was at Start; the voice itself still goes.
        before = {"engine": "auto", "speaker": "p254", "speed": 0.85, "traffic": True}
        now = {"engine": "auto", "speaker": "p254", "speed": 0.85}
        self.assertEqual(launcher.live_voice_body(now, before, piper=True), {})
        self.assertEqual(launcher.live_voice_body(now, {**before, "traffic": False}, piper=True), {})
        self.assertEqual(launcher.live_voice_body({**now, "speed": 1.0}, before, piper=True), {"speed": 1.0})


class FakeSpeaker:
    """Stands in for voice.Speaker in the window's Test voice: never a sound, never a process."""
    made = []

    def __init__(self, on=True, *, engine="windows", speaker="p254", speed=0.85, piper_command=None, piper_reason=""):
        self.args = {"on": on, "engine": engine, "speaker": speaker, "speed": speed, "piper": piper_command}
        self.engine = "piper" if engine == "auto" and piper_command else ("windows" if engine == "auto" else engine)
        self.available, self.said, self.closed, self.warmed = True, [], False, False
        self.piper = mock.Mock(state="off")
        FakeSpeaker.made.append(self)

    def warm(self):
        self.warmed = True
        self.piper.state = "ready"

    def say(self, text, urgent=True, even_if_off=False):
        self.said.append(text)
        return True

    def free(self):
        return True

    def close(self):
        self.closed = True


class TestVoiceTests(unittest.TestCase):
    def setUp(self):
        FakeSpeaker.made = []

    def test_the_chosen_voice_says_the_test_line(self):
        cmd = ["helper.exe", "--voice-dir", "x"]
        with mock.patch.object(launcher, "find_piper", return_value=(cmd, "")):
            words = launcher.say_test({"engine": "piper", "speaker": "p228", "speed": 1.0}, make_speaker=FakeSpeaker,
                                      sleep=lambda s: None)
        self.assertEqual(words, "Voice tested.")
        sp = FakeSpeaker.made[0]
        self.assertEqual(sp.args, {"on": True, "engine": "piper", "speaker": "p228", "speed": 1.0, "piper": cmd})
        self.assertTrue(sp.warmed)                         # Piper loaded first, so Piper says it
        self.assertEqual(sp.said, [launcher.TEST_LINE])
        self.assertEqual(launcher.TEST_LINE, "Race engineer voice check. Box this lap.")
        self.assertTrue(sp.closed)

    def test_piper_missing_is_said_in_words_never_by_windows(self):
        with mock.patch.object(launcher, "find_piper", return_value=(None, "not set up")):
            words = launcher.say_test({"engine": "piper"}, make_speaker=FakeSpeaker, sleep=lambda s: None)
        self.assertEqual(words, "The Piper voice is not here (not set up).")
        self.assertEqual(FakeSpeaker.made, [])

    def test_piper_not_loading_is_said_in_words_never_by_windows(self):
        def stuck(**kw):
            sp = FakeSpeaker(**kw)
            sp.warm = lambda: None
            sp.piper.state = "failed"
            return sp
        with mock.patch.object(launcher, "find_piper", return_value=(["helper.exe"], "")):
            words = launcher.say_test({"engine": "piper"}, make_speaker=stuck, sleep=lambda s: None)
        self.assertEqual(words, "The Piper voice did not load in time.")
        self.assertEqual((FakeSpeaker.made[0].said, FakeSpeaker.made[0].closed), ([], True))

    def test_a_line_not_said_is_not_called_tested(self):
        def loses(**kw):
            sp = FakeSpeaker(**kw)
            sp.say = lambda text, urgent=True: sp.on_event(None, "dropped", {}) or True
            return sp
        with mock.patch.object(launcher, "find_piper", return_value=(["helper.exe"], "")):
            words = launcher.say_test({"engine": "piper"}, make_speaker=loses, sleep=lambda s: None)
        self.assertEqual(words, "The voice did not say the line.")

    def test_a_voice_picked_on_the_setup_page_is_news_to_the_window(self):
        seen = {"engine": "piper", "speaker": "p254", "speed": 0.85}
        self.assertEqual(launcher.voice_news({**seen, "speaker": "p228"}, seen), {"speaker": "p228"})
        self.assertEqual(launcher.voice_news(seen, seen), {})
        self.assertEqual(launcher.voice_news({}, seen), {})

    def test_no_voice_at_all(self):
        def none(**kw):
            sp = FakeSpeaker(**kw)
            sp.available = False
            return sp
        with mock.patch.object(launcher, "find_piper", return_value=(None, "")):
            self.assertEqual(launcher.say_test({}, make_speaker=none), "No voice on this PC to test.")
        self.assertEqual(FakeSpeaker.made[0].said, [])
        self.assertTrue(FakeSpeaker.made[0].closed)

    def test_a_voice_that_cannot_be_made_is_said_in_words(self):
        def cannot(**kw):
            raise ValueError("speed must be from 0.6 to 1.3")
        with mock.patch.object(launcher, "find_piper", return_value=(None, "")):
            self.assertEqual(launcher.say_test({"speed": 9}, make_speaker=cannot), "Test voice failed: ValueError")

        def say_breaks(**kw):
            sp = FakeSpeaker(**kw)
            sp.say = mock.Mock(side_effect=OSError("no audio"))
            return sp
        with mock.patch.object(launcher, "find_piper", return_value=(None, "")):
            self.assertEqual(launcher.say_test({}, make_speaker=say_breaks), "Test voice failed: OSError")
        self.assertTrue(FakeSpeaker.made[-1].closed)       # closed all the same

    def test_the_real_voice_code_in_a_dry_run(self):
        """voice.Speaker itself with the Windows voice: in a dry run (RACE_ENGINEER_VOICE_DRYRUN) nothing is
        played; the line goes to a WAV file in that folder. Skipped without a dry-run folder: never a sound."""
        dry = os.environ.get("RACE_ENGINEER_VOICE_DRYRUN")
        if not dry or sys.platform != "win32":
            self.skipTest("no RACE_ENGINEER_VOICE_DRYRUN folder: never a real sound")
        out = Path(tempfile.mkdtemp(prefix="launcher-test-voice-"))    # its own folder, never the shared one
        try:
            with mock.patch.object(launcher, "find_piper", return_value=(None, "not here")), \
                    mock.patch.dict(os.environ, {"RACE_ENGINEER_VOICE_DRYRUN": str(out)}):
                words = launcher.say_test({"engine": "windows", "speaker": "p254", "speed": 0.85})
            self.assertTrue(words.startswith("Voice tested"), words)
            self.assertTrue(list(out.glob("windows-*.wav")))                # written to the folder, not played
        finally:
            for _ in range(20):                                         # the voice helper may still hold the file
                shutil.rmtree(out, ignore_errors=True)
                if not out.exists():
                    break
                time.sleep(0.25)


class RemoveKeyTests(unittest.TestCase):
    KEY = "sk-ant-test-0000-cccccccccccccccccccc"

    class Store:
        def __init__(self, value):
            self.value, self.removed = value, 0

        def read(self):
            return self.value

        def remove(self):
            self.removed += 1
            had, self.value = self.value, None
            return bool(had)

    def test_stopped_it_goes_from_the_store_and_this_windows_copy(self):
        store, env = self.Store(self.KEY), {"ANTHROPIC_API_KEY": self.KEY}
        self.assertEqual(launcher.remove_key(None, environ=env, store=store), "Saved key removed.")
        self.assertEqual((store.removed, env), (1, {}))
        self.assertEqual(launcher.remove_key(None, environ=env, store=store), "There was no saved key.")

    def test_a_key_set_by_hand_in_the_environment_is_left(self):
        store, env = self.Store(self.KEY), {"ANTHROPIC_API_KEY": "sk-ant-test-0000-dddddddddddddddddddd"}
        launcher.remove_key(None, environ=env, store=store)
        self.assertIn("ANTHROPIC_API_KEY", env)

    def test_running_it_goes_through_the_race_engineer(self):
        store, env, posts = self.Store(self.KEY), {"ANTHROPIC_API_KEY": self.KEY}, []

        def post(port, path, body):
            posts.append((port, path, body))
            return {"ok": True, "message": "Saved key removed"}
        self.assertEqual(launcher.remove_key(8765, environ=env, store=store, post=post), "Saved key removed.")
        self.assertEqual(posts, [(8765, "/api/claude", {"remove": True})])
        self.assertEqual(store.removed, 0)                 # the race engineer removed it
        self.assertEqual(env, {})
        # No answer from it: straight from the store.
        store = self.Store(self.KEY)
        self.assertEqual(launcher.remove_key(8765, environ={}, store=store, post=lambda *a: None), "Saved key removed.")
        self.assertEqual(store.removed, 1)


class FakeEngine:
    """A race engineer that is 'running' without a process."""

    starts: list = []

    def __init__(self, *a, **kw):
        self.lines, self.cmd, self._running = __import__("queue").Queue(), None, False

    @property
    def running(self):
        return self._running

    def start(self, cmd, cwd=None):
        self.cmd, self._running = cmd, True
        FakeEngine.starts.append(list(cmd))

    def stop(self, wait_s=5.0):
        self._running = False


def pump(root, until, seconds=5.0):
    """Let the window run its timers and threads until `until()` (or the time is up)."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and not until():
        root.update()
        time.sleep(0.02)
    return until()


class SetupWindowTests(TempSettings):
    """The start window does what Main's set-up panels did: Test voice, the voice live in a running race
    engineer, Remove key, and the update row. Never a sound, the network, the registry or a real game check."""

    def setUp(self):
        super().setUp()
        try:
            import tkinter
            tkinter.Tk().destroy()
        except Exception as exc:
            self.skipTest(f"no Tk: {exc}")
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        StubUpdater.calls, StubUpdater.made, StubUpdater.state, StubUpdater.refuse = [], [], status(), set()
        FakeEngine.starts = []
        self.posts, self.tests, self.answer = [], [], {"ok": True}
        for p in (mock.patch.object(launcher, "UPDATE_HOME", Path(home.name)),
                  mock.patch.object(launcher.updater, "Updater", StubUpdater),
                  mock.patch.object(launcher, "Engine", FakeEngine),
                  mock.patch.object(launcher, "port_busy", return_value=False),
                  mock.patch.object(launcher, "health", return_value=None),
                  mock.patch.object(launcher, "piper_ready", return_value=False),
                  mock.patch.object(launcher, "UPDATE_POLL_S", 0.3),     # every 15 s in use; quicker here
                  mock.patch.object(launcher, "api_post", side_effect=self.post),
                  mock.patch.object(launcher, "say_test", side_effect=lambda c: (self.tests.append(c), "Voice tested.")[1])):
            p.start()
            self.addCleanup(p.stop)
        launcher.save({**launcher.DEFAULTS, "port": PORT, "source": "sim"}, self.path)

    def post(self, port, path, body):
        self.posts.append((port, path, body))
        return self.answer

    def run_window(self, drive):
        seen = {}

        def mainloop(root):
            root.withdraw()                          # never shown (see WindowTests)
            root.update()
            try:
                drive(root, seen)
            finally:
                close_window(root)
        with mock.patch("tkinter.Tk.mainloop", mainloop):
            launcher.main()
        gc.collect()
        return seen

    @staticmethod
    def button(root, words):
        return next(w for w in all_widgets(root) if w.winfo_class() == "TButton" and w.cget("text") == words)

    @staticmethod
    def shown(root):
        return [w.cget("text") for w in all_widgets(root) if w.winfo_class() == "TButton" and w.winfo_manager()]

    def test_the_race_day_brief_button_sits_by_start_and_works_stopped_and_running(self):
        logs = tempfile.TemporaryDirectory()
        self.addCleanup(logs.cleanup)
        opened = []

        def fake_open(root, *, folder, tyre_sets, claude):
            import tkinter
            top = tkinter.Toplevel(root)
            top.withdraw()                               # never shown
            # (The Claude link for "Ask Bernie to check these plans" is only made when that button is
            # pressed: never here, so no key is read.)
            opened.append((folder, tyre_sets(), callable(claude)))
            return top

        def drive(root, seen):
            brief = self.button(root, "Race Day Brief")
            start, restart = self.button(root, "Start"), self.button(root, "Restart")
            seen["row"] = brief.master is start.master is restart.master
            seen["big"] = brief.cget("style") == start.cget("style") == "Big.TButton"
            seen["on_stopped"] = brief.instate(["!disabled"])
            brief.invoke()
            seen["opened"] = len(opened)
            brief.invoke()                               # open already: brought to the front, not opened again
            seen["once"] = len(opened)
            start.invoke()
            seen["on_running"] = pump(root, lambda: start.cget("text") == "Stop") and brief.instate(["!disabled"])
            start.invoke()                               # (Stop)
            seen["on_again"] = pump(root, lambda: start.cget("text") == "Start") and brief.instate(["!disabled"])
        with mock.patch.object(launcher, "LOGS", Path(logs.name)), \
                mock.patch("race_engineer.briefwindow.open_dialog", side_effect=fake_open):
            seen = self.run_window(drive)
        self.assertTrue(seen["row"])
        self.assertTrue(seen["big"])
        self.assertTrue(seen["on_stopped"])
        self.assertEqual(seen["opened"], 1)
        self.assertEqual(seen["once"], 1)
        self.assertEqual(opened[0], (Path(logs.name), "4", True))  # the Tyre sets box as it is now; the Claude tick on
        self.assertTrue(seen["on_running"])
        self.assertTrue(seen["on_again"])
        self.assertEqual(self.posts, [])                 # it sends nothing to the race engineer

    def test_api_costs_sit_under_the_claude_key_and_follow_the_record(self):
        from types import SimpleNamespace
        from race_engineer import apicost
        clock = iter([1766500000.0 + i * 60 for i in range(50)]).__next__
        book = apicost.Book(self.costs_path, clock=clock)
        reply = SimpleNamespace(model="claude-opus-5-5", usage=SimpleNamespace(
            input_tokens=3000, output_tokens=1000, cache_read_input_tokens=0, cache_creation_input_tokens=0))
        book.record(reply)                               # $0.032

        def texts(root):
            return [w.cget("text") for w in all_widgets(root) if w.winfo_class() == "TLabel"]

        def drive(root, seen):
            label = next(w for w in all_widgets(root) if w.winfo_class() == "TLabel"
                         and w.cget("text") == "API Costs")
            key_btn = self.button(root, "Add or change the key...")
            seen["beside_key"] = label.master.master is key_btn.master.master     # the Claude link box
            seen["first"] = texts(root)
            # One line: the settings column, with it, no taller than the status and output column.
            left, right = (w for w in root.winfo_children() if w.winfo_class() == "TFrame")
            seen["no_taller"] = (left.winfo_reqheight(), right.winfo_reqheight())
            for _ in range(2):
                book.record(reply)                       # two more calls while the window is open
            seen["followed"] = pump(root, lambda: any("3 calls" in t for t in texts(root)), seconds=6)
        seen = self.run_window(drive)
        self.assertTrue(seen["beside_key"])
        last, total = apicost.words(apicost.read(self.costs_path))
        self.assertTrue(any(t.startswith("Last session: 1 call, $0.03 \u00b7 Total since ")
                            and t.endswith(": 1 call, $0.03") for t in seen["first"]), seen["first"])
        self.assertTrue(seen["followed"])
        self.assertEqual(last, "Last session: 3 calls, $0.10")
        self.assertRegex(total, r"^Total since \d+ \w{3} \d{4}: 3 calls, \$0\.10$")
        self.assertLessEqual(*seen["no_taller"])

    def test_api_costs_with_no_record_yet(self):
        def drive(root, seen):
            seen["texts"] = [w.cget("text") for w in all_widgets(root) if w.winfo_class() == "TLabel"]
        seen = self.run_window(drive)
        self.assertIn("API Costs", seen["texts"])
        self.assertIn("No Claude calls counted yet", seen["texts"])
        self.assertFalse(self.costs_path.exists())       # the window only reads it

    # -- the Mode choice (Race engineer or Track guide) and its warning ---------------------------
    GUIDE_HEALTH = {"ok": True, "waiting": None, "error": None, "live": False, "mode": "track-guide"}

    @staticmethod
    def mode_parts(root):
        """The two mode choices by their words, the row they sit in, and the warning's label under it."""
        radios = {w.cget("text"): w for w in all_widgets(root) if w.winfo_class() == "TRadiobutton"}
        row = radios["Track guide"].master
        below = row.master.pack_slaves()
        return radios, row, below[below.index(row) + 1]

    @staticmethod
    def note_words(root):
        return next(w.cget("text") for w in all_widgets(root) if w.winfo_class() == "TLabel"
                    and str(w.cget("foreground")) == "#b35c00")

    @staticmethod
    def labels(root):
        return [w.cget("text") for w in all_widgets(root) if w.winfo_class() == "TLabel"]

    @staticmethod
    def sent_mode(cmd):
        """The --mode of a started command (and it is given exactly once)."""
        return [cmd[i + 1] for i, a in enumerate(cmd) if a == "--mode"]

    def saved_mode(self):
        return json.loads(self.path.read_text(encoding="utf-8"))["launcher"].get("mode")

    def test_the_mode_choice_and_its_warning(self):
        warning = "Track Guide Mode works only in practice or a test day with no other cars on track."
        self.assertEqual(launcher.TRACK_GUIDE_WARNING, warning)          # the words as decided, exactly

        def sizes(root):
            left, right = (w for w in root.winfo_children() if w.winfo_class() == "TFrame")
            root.update()
            return (left.winfo_reqheight(), right.winfo_reqheight(), root.winfo_reqheight(), root.winfo_reqwidth())

        def drive(root, seen):
            radios, row, warn = self.mode_parts(root)
            seen["choices"] = list(radios)
            seen["label"] = [w.cget("text") for w in row.winfo_children() if w.winfo_class() == "TLabel"]
            # Near the top: the first thing in the status column, with its warning's label right under it.
            left, right = (w for w in root.winfo_children() if w.winfo_class() == "TFrame")
            seen["first"] = row.master is right and right.pack_slaves().index(row) == 0
            seen["warn_class"] = warn.winfo_class()
            seen["warn_colour"] = str(warn.cget("foreground"))
            seen["chosen"] = [root.getvar(str(radios["Race engineer"].cget("variable")))]
            seen["warn"] = [warn.cget("text")]
            seen["anywhere"] = [warning in self.labels(root)]
            seen["size"] = [sizes(root)]
            saved = self.path.read_bytes()
            for words in ("Track guide", "Race engineer", "Track guide"):
                radios[words].invoke()
                seen["chosen"].append(root.getvar(str(radios[words].cget("variable"))))
                seen["warn"].append(warn.cget("text"))
                seen["anywhere"].append(self.labels(root).count(warning))
                seen["size"].append(sizes(root))
            seen["note"] = self.note_words(root)
            seen["saved_by_choosing"] = self.path.read_bytes() != saved
            seen["running"] = FakeEngine.starts[:]
        seen = self.run_window(drive)
        self.assertEqual(seen["choices"], ["Race engineer", "Track guide"])
        self.assertEqual(seen["label"], ["Mode"])
        self.assertTrue(seen["first"])
        self.assertEqual(seen["chosen"], ["engineer", "track-guide", "engineer", "track-guide"])
        # Its own label, shown only for Track guide: never the note, nor in the note's colour.
        self.assertEqual(seen["warn"], ["", warning, "", warning])
        self.assertEqual(seen["anywhere"], [False, 1, 0, 1])
        self.assertEqual(seen["warn_class"], "TLabel")
        self.assertNotEqual(seen["warn_colour"], "#b35c00")
        self.assertEqual(seen["note"], "")
        # The settings column no taller than the status column either way, and the window the same
        # size with the warning showing as without it (nothing moves when the mode is chosen).
        for left, right, _high, _wide in seen["size"]:
            self.assertLessEqual(left, right, seen["size"])
        self.assertEqual(len(set(seen["size"])), 1, seen["size"])
        self.assertFalse(seen["saved_by_choosing"])      # used and saved at Start, as the other settings are
        self.assertEqual(seen["running"], [])
        self.assertEqual(self.posts, [])

    def test_the_window_is_no_taller_for_the_mode_rows(self):
        """The mode's two rows took their room from the output box: the status column is as tall as it
        was with ten lines of output and no mode (so the window is no taller than before)."""
        def drive(root, seen):
            _radios, row, warn = self.mode_parts(root)
            out = next(w for w in all_widgets(root) if w.winfo_class() == "Text")
            root.update()
            seen["rows"] = row.winfo_reqheight() + warn.winfo_reqheight()
            seen["lines"] = int(out.cget("height"))
            high = out.winfo_reqheight()
            out.config(height=10)
            root.update()
            seen["given_up"] = out.winfo_reqheight() - high
        seen = self.run_window(drive)
        self.assertLess(seen["lines"], 10)
        self.assertLessEqual(seen["rows"], seen["given_up"] + 4, seen)   # (and 2 px from under the note)

    def test_track_guide_is_started_saved_and_said_on_the_status_line(self):
        errors = []

        def drive(root, seen):
            root.report_callback_exception = lambda *a: errors.append(a)
            radios, _row, warn = self.mode_parts(root)
            status = next(w for w in all_widgets(root) if w.winfo_class() == "TLabel"
                          and str(w.cget("style")) == "Status.TLabel")
            seen["stopped"] = status.cget("text")
            radios["Track guide"].invoke()
            with mock.patch.object(launcher, "health", return_value=dict(self.GUIDE_HEALTH)):
                self.button(root, "Start").invoke()
                seen["cmd"] = [list(c) for c in FakeEngine.starts]
                seen["saved"] = self.saved_mode()
                seen["said"] = pump(root, lambda: status.cget("text").startswith("Track Guide Mode"), 6.0)
                seen["status"] = status.cget("text")
                seen["warn"] = warn.cget("text")
                seen["note"] = self.note_words(root)
                # The faster-cars tick is not sent to it (its traffic calls are off for the whole run):
                # it waits for the next Start, as the note says.
                traffic = next(w for w in all_widgets(root) if w.winfo_class() == "TCheckbutton"
                               and w.cget("text").startswith("Faster cars behind"))
                traffic.invoke()
                pump(root, lambda: False, 1.2)
                seen["posts_after_tick"] = list(self.posts)
                seen["note_after_tick"] = self.note_words(root)
                # The voice itself still goes live, and Test voice still asks the race engineer.
                speed = next(w for w in all_widgets(root) if w.winfo_class() == "TScale")
                speed.set(1.0)
                seen["speed_sent"] = pump(root, lambda: bool(self.posts))
                pump(root, lambda: False, 0.8)             # its answer back on the window's thread
                self.button(root, "Test voice").invoke()
                pump(root, lambda: any(body == {"test": True} for _, _, body in self.posts))
                pump(root, lambda: False, 0.5)
                seen["status_after"] = status.cget("text")   # the window is still following it
            self.button(root, "Stop").invoke()
            seen["stopped_again"] = status.cget("text")
        seen = self.run_window(drive)
        self.assertEqual(errors, [])
        self.assertEqual(seen["stopped"], "Stopped")
        self.assertEqual(len(seen["cmd"]), 1)
        self.assertEqual(self.sent_mode(seen["cmd"][0]), ["track-guide"])
        self.assertEqual(seen["saved"], "track-guide")
        self.assertTrue(seen["said"], seen["status"])
        self.assertEqual(seen["status"], "Track Guide Mode   Connected: reading the game")
        self.assertEqual(seen["warn"], launcher.TRACK_GUIDE_WARNING)
        self.assertEqual(seen["note"], "")                 # Start cleared the note; the warning is not in it
        self.assertEqual(seen["posts_after_tick"], [])
        self.assertEqual(seen["note_after_tick"], "Settings changed: press Restart to use them.")
        self.assertTrue(seen["speed_sent"])
        bodies = [body for _port, _path, body in self.posts]
        self.assertIn({"speed": 1.0}, bodies)
        self.assertEqual(bodies[-1], {"test": True})
        self.assertFalse(any("traffic" in body for body in bodies), bodies)
        self.assertTrue(seen["status_after"].startswith("Track Guide Mode"))
        self.assertEqual(seen["stopped_again"], "Stopped")

    def test_a_mode_changed_while_running_is_used_at_restart(self):
        changed = "Settings changed: press Restart to use them."

        def drive(root, seen):
            radios, _row, warn = self.mode_parts(root)
            status = next(w for w in all_widgets(root) if w.winfo_class() == "TLabel"
                          and str(w.cget("style")) == "Status.TLabel")
            traffic = next(w for w in all_widgets(root) if w.winfo_class() == "TCheckbutton"
                           and w.cget("text").startswith("Faster cars behind"))
            self.button(root, "Start").invoke()
            pump(root, lambda: False, 0.5)
            seen["status"] = status.cget("text")           # no mode reported: the line as always
            radios["Track guide"].invoke()                 # chosen while it runs: nothing is restarted or sent
            seen["asked"] = pump(root, lambda: self.note_words(root) == changed)
            seen["warn"] = warn.cget("text")
            seen["starts"] = len(FakeEngine.starts)
            seen["saved"] = self.saved_mode()              # as it was started, until Restart
            radios["Race engineer"].invoke()               # back as it runs: nothing to restart for
            seen["cleared"] = pump(root, lambda: self.note_words(root) == "")
            radios["Track guide"].invoke()
            pump(root, lambda: self.note_words(root) == changed)
            self.button(root, "Restart").invoke()
            seen["restarted"] = pump(root, lambda: len(FakeEngine.starts) == 2 and self.note_words(root) == "")
            seen["saved_after"] = self.saved_mode()
            traffic.invoke()                               # Track Guide Mode now: the tick is not sent
            pump(root, lambda: False, 1.2)
            seen["posts_in_guide"] = list(self.posts)
            radios["Race engineer"].invoke()
            self.button(root, "Restart").invoke()
            seen["back"] = pump(root, lambda: len(FakeEngine.starts) == 3 and self.note_words(root) == "")
            traffic.invoke()                               # the race engineer as always: sent at once
            seen["tick_sent"] = pump(root, lambda: bool(self.posts))
            pump(root, lambda: False, 0.5)
        seen = self.run_window(drive)
        self.assertEqual(seen["status"], "Starting...")
        self.assertTrue(seen["asked"])
        self.assertEqual(seen["warn"], launcher.TRACK_GUIDE_WARNING)
        self.assertEqual(seen["starts"], 1)
        self.assertEqual(seen["saved"], "engineer")
        self.assertTrue(seen["cleared"])
        self.assertTrue(seen["restarted"])
        self.assertEqual(seen["saved_after"], "track-guide")
        self.assertEqual([self.sent_mode(cmd) for cmd in FakeEngine.starts],
                         [["engineer"], ["track-guide"], ["engineer"]])
        self.assertEqual(seen["posts_in_guide"], [])
        self.assertTrue(seen["back"])
        self.assertTrue(seen["tick_sent"])
        self.assertEqual([body for _port, _path, body in self.posts], [{"traffic": True}])

    def test_a_saved_track_guide_opens_chosen_and_a_wrong_word_opens_as_race_engineer(self):
        def opened(root, seen):
            radios, _row, warn = self.mode_parts(root)
            seen["chosen"] = root.getvar(str(radios["Track guide"].cget("variable")))
            seen["warn"] = warn.cget("text")

        def starts_itself(root, seen):
            opened(root, seen)
            seen["started"] = pump(root, lambda: bool(FakeEngine.starts), 3.0)

        def started_by_hand(root, seen):
            opened(root, seen)
            self.button(root, "Start").invoke()
        # Saved with "Start the race engineer when this window opens": it starts in the saved mode.
        launcher.save({**launcher.DEFAULTS, "port": PORT, "source": "sim", "mode": "track-guide", "autostart": True},
                      self.path)
        seen = self.run_window(starts_itself)
        self.assertEqual((seen["chosen"], seen["warn"]), ("track-guide", launcher.TRACK_GUIDE_WARNING))
        self.assertTrue(seen["started"])
        self.assertEqual(self.sent_mode(FakeEngine.starts[0]), ["track-guide"])
        # A word that is no mode (a file changed by hand): Race engineer, no warning, and that is what starts.
        FakeEngine.starts = []
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["launcher"].update(mode="track guide", autostart=False)
        self.path.write_text(json.dumps(data), encoding="utf-8")
        seen = self.run_window(started_by_hand)
        self.assertEqual((seen["chosen"], seen["warn"]), ("engineer", ""))
        self.assertEqual(self.sent_mode(FakeEngine.starts[0]), ["engineer"])
        self.assertEqual(self.saved_mode(), "engineer")

    def results_box(self, root):
        """The results folder row's hint label and its box."""
        hint = next(w for w in all_widgets(root) if w.winfo_class() == "TLabel"
                    and w.cget("text") == launcher.RESULTS_HINT)
        box = next(w for w in hint.master.winfo_children() if w.winfo_class() == "TEntry")
        return hint, box

    def test_the_results_folder_box_says_found_automatically_and_saves_nothing_of_it(self):
        found = tempfile.TemporaryDirectory()
        self.addCleanup(found.cleanup)
        before = self.path.read_bytes()

        def drive(root, seen):
            hint, box = self.results_box(root)
            seen["shown"] = hint.winfo_manager()
            seen["box"] = box.get()
            seen["words"] = [w.cget("text") for w in hint.master.winfo_children() if w.winfo_class() == "TLabel"]
            seen["untouched"] = self.path.read_bytes() == before         # opening the window wrote nothing
            # Typing in the box takes the hint away; emptying it brings it back.
            box.insert(0, "D")
            root.update()
            seen["typing"] = hint.winfo_manager()
            box.delete(0, "end")
            root.update()
            seen["emptied"] = hint.winfo_manager()
            # Start saves the settings: the hint is not among them.
            self.button(root, "Start").invoke()
            pump(root, lambda: bool(FakeEngine.starts))
            seen["box_after"] = box.get()
        with mock.patch.object(launcher, "find_results", return_value=(Path(found.name), "steam")):
            seen = self.run_window(drive)
        self.assertEqual(seen["shown"], "place")
        self.assertEqual(seen["box"], "")                   # the hint is over the box, not in it
        self.assertIn("Found (from Steam)", seen["words"])
        self.assertTrue(seen["untouched"])
        self.assertEqual(seen["typing"], "")
        self.assertEqual(seen["emptied"], "place")
        self.assertEqual(seen["box_after"], "")
        self.assertTrue(FakeEngine.starts)
        self.assertIsNone(launcher.results_xml.saved_dir(self.path))
        self.assertNotIn("Found automatically", self.path.read_text(encoding="utf-8"))
        self.assertNotIn("Found automatically", " ".join(FakeEngine.starts[0]))

    def test_no_hint_when_the_folder_was_not_found_or_is_set_by_hand(self):
        def drive(root, seen):
            hint, box = self.results_box(root)
            seen["shown"] = hint.winfo_manager()
            seen["box"] = box.get()
        seen = self.run_window(drive)                       # not found (TempSettings)
        self.assertEqual(seen["shown"], "")
        self.assertEqual(seen["box"], "")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        launcher.results_xml.save_dir(self.path, folder.name)
        with mock.patch.object(launcher, "find_results", return_value=(Path(folder.name), "setting")):
            seen = self.run_window(drive)
        self.assertEqual(seen["shown"], "")                 # the folder set by hand is what the box shows
        self.assertEqual(Path(seen["box"]), Path(folder.name))

    def emptied_after_a_folder_set_by_hand(self, found_without):
        """The folder set by hand, the box emptied, then the box left (focus out): what the hint and
        the words were at each step. `found_without`: the game's folder is found with none set."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        launcher.results_xml.save_dir(self.path, folder.name)

        def finder(setting):
            if setting:
                return Path(folder.name), "setting"
            return (Path(folder.name), "steam") if found_without else (None, None)

        def drive(root, seen):
            hint, box = self.results_box(root)
            words = next(w for w in hint.master.winfo_children()
                         if w.winfo_class() == "TLabel" and w is not hint)
            seen["at_start"] = (hint.winfo_manager(), words.cget("text"))
            box.delete(0, "end")
            root.update()
            seen["emptied"] = (hint.winfo_manager(), words.cget("text"))
            box.event_generate("<FocusOut>")
            root.update()
            seen["left"] = (hint.winfo_manager(), words.cget("text"))
        with mock.patch.object(launcher, "find_results", side_effect=finder):
            return self.run_window(drive)

    def test_emptying_a_folder_set_by_hand_never_says_found_automatically_before_it_is_looked_for(self):
        seen = self.emptied_after_a_folder_set_by_hand(found_without=False)
        self.assertEqual(seen["at_start"], ("", "Found (set here)"))
        # Emptied: the words are still the hand-set folder's, so the hint does not claim the game's
        # folder is found without it.
        self.assertEqual(seen["emptied"][0], "")
        # Left: looked for with nothing set, and not found: the words say so, and still no hint.
        self.assertEqual(seen["left"], ("", "Not found: start the game once, or set the folder here"))

    def test_emptying_a_folder_set_by_hand_shows_the_hint_once_it_is_found_without_one(self):
        seen = self.emptied_after_a_folder_set_by_hand(found_without=True)
        self.assertEqual(seen["emptied"][0], "")
        self.assertEqual(seen["left"], ("place", "Found (from Steam)"))

    def test_test_voice_with_the_race_engineer_stopped(self):
        def drive(root, seen):
            test = self.button(root, "Test voice")
            test.invoke()
            seen["testing"] = test.cget("text")
            seen["said"] = pump(root, lambda: bool(self.tests))
            seen["back"] = pump(root, lambda: test.instate(["!disabled"]) and test.cget("text") == "Test voice")
        seen = self.run_window(drive)
        self.assertEqual(seen["testing"], "Testing...")
        self.assertTrue(seen["said"])
        self.assertTrue(seen["back"])
        self.assertEqual(self.tests, [{"engine": "auto", "speaker": "p254", "speed": 0.85}])
        self.assertEqual(self.posts, [])                    # nothing running: nothing posted

    def test_the_voice_goes_live_to_a_running_race_engineer(self):
        def drive(root, seen):
            self.button(root, "Start").invoke()
            speed = next(w for w in all_widgets(root) if w.winfo_class() == "TScale")
            speed.set(1.0)
            seen["sent"] = pump(root, lambda: bool(self.posts))
            pump(root, lambda: False, 0.6)                 # its answer back on the window's thread
            traffic = next(w for w in all_widgets(root) if w.winfo_class() == "TCheckbutton"
                           and w.cget("text").startswith("Faster cars behind"))
            traffic.invoke()
            pump(root, lambda: len(self.posts) >= 2)
            pump(root, lambda: False, 0.5)                 # the answers back on the window's thread
            seen["note"] = next(w.cget("text") for w in all_widgets(root) if w.winfo_class() == "TLabel"
                                and str(w.cget("foreground")) == "#b35c00")
            self.button(root, "Test voice").invoke()
            pump(root, lambda: any(body == {"test": True} for _, _, body in self.posts))
        seen = self.run_window(drive)
        self.assertTrue(seen["sent"])
        # Each change is sent on its own worker thread, so only their order of sending is fixed: the speed
        # (possibly more than once while the slider settles), then the tick, then the test line last.
        bodies = [body for port, path, body in self.posts]
        self.assertTrue(all(port == PORT and path == "/api/voice" for port, path, _ in self.posts), self.posts)
        self.assertIn({"speed": 1.0}, bodies)
        self.assertIn({"traffic": False}, bodies)
        self.assertEqual(bodies[-1], {"test": True})
        self.assertLess(bodies.index({"speed": 1.0}), bodies.index({"traffic": False}))
        self.assertEqual(self.tests, [])                    # the running race engineer said it, not the window
        self.assertNotIn("Restart", seen["note"])           # used at once: no Restart asked for

    def test_the_downloads_start_lines_show_and_started_is_called_once_built(self):
        # In the download the console goes as the window opens: what the start-up check said shows in
        # the window, and a new version's trial start is marked once the window is built.
        line = "A game is running, so 0.7.5 goes in next time you start the race engineer."
        calls, seen = [], {}

        def mainloop(root):
            root.withdraw()                          # never shown (see WindowTests)
            root.update()
            try:
                seen["out"] = next(w for w in all_widgets(root) if w.winfo_class() == "Text").get("1.0", "end")
                seen["calls"] = list(calls)
            finally:
                close_window(root)
        with mock.patch("tkinter.Tk.mainloop", mainloop):
            launcher.main(first_lines=[line], started=lambda: calls.append("started"))
        gc.collect()
        self.assertIn("A game is running, so 0.7.5 goes in next time this window opens.", seen["out"])
        self.assertEqual(seen["calls"], ["started"])

        def broken():
            raise OSError("disk full")
        with mock.patch("tkinter.Tk.mainloop", mainloop):
            launcher.main(started=broken)            # the window opens all the same
        gc.collect()
        self.assertIn("Choose the settings", seen["out"])

    def test_remove_key(self):
        removed = []

        def drive(root, seen):
            with mock.patch("tkinter.messagebox.askyesno", return_value=True), \
                    mock.patch.object(launcher, "remove_key", side_effect=lambda port: (removed.append(port),
                                                                                        "Saved key removed.")[1]):
                self.button(root, "Remove key").invoke()
                pump(root, lambda: bool(removed))
                pump(root, lambda: False, 0.3)
        self.run_window(drive)
        self.assertEqual(removed, [None])                   # stopped: straight from the store

    def test_the_update_row_follows_the_updater(self):
        StubUpdater.state = status(state="ready", ready="0.7.2", previous="0.7.0",
                                   line="0.7.2 is ready: used next time you start.",
                                   can={"download": False, "install": True, "skip": True, "check": True,
                                        "go_back": True})

        def drive(root, seen):
            pump(root, lambda: "Install and restart now" in self.shown(root))
            seen["buttons"] = [t for t in self.shown(root) if t in dict(launcher.UPDATE_BUTTONS).values()
                               or t.startswith("Go back")]
            combos = [w for w in all_widgets(root) if w.winfo_class() == "TCombobox"]
            seen["modes"] = any(tuple(w.cget("values")) == tuple(launcher.UPDATE_MODES_PACKAGED.values())
                                for w in combos)
            self.button(root, "Check now").invoke()
            with mock.patch("tkinter.messagebox.askokcancel", return_value=True):
                self.button(root, "Install and restart now").invoke()
            # A game starts: every button goes.
            StubUpdater.state = status(game=True, state="ready", ready="0.7.2",
                                       can={"install": True, "check": True, "skip": True})
            pump(root, lambda: "Check now" not in self.shown(root), 4.0)
            seen["game"] = [t for t in self.shown(root) if t in dict(launcher.UPDATE_BUTTONS).values()]
        seen = self.run_window(drive)
        self.assertEqual(seen["buttons"], ["Check now", "Not this one", "Install and restart now", "Go back to 0.7.0"])
        self.assertTrue(seen["modes"])
        self.assertEqual([c[0] for c in StubUpdater.calls], ["check_now", "install_now"])
        self.assertEqual(seen["game"], [])
        # Install and Go back hand over to the updater's program, which closes this window (exit_app).
        self.assertTrue(callable(StubUpdater.made[0]["exit_app"]))

    def test_install_refused_while_a_game_runs_stops_nothing(self):
        StubUpdater.state = status(state="ready", ready="0.7.2", can={"install": True, "check": True})

        def drive(root, seen):
            self.button(root, "Start").invoke()
            pump(root, lambda: "Install and restart now" in self.shown(root))
            StubUpdater.state = {**StubUpdater.state, "game": True}   # the game starts before the press
            with mock.patch("tkinter.messagebox.askokcancel", return_value=True) as ask:
                self.button(root, "Install and restart now").invoke()
            seen["asked"] = ask.called
            seen["running"] = next(w for w in all_widgets(root) if w.winfo_class() == "TButton"
                                   and w.cget("text") in ("Stop", "Start")).cget("text")
        seen = self.run_window(drive)
        self.assertFalse(seen["asked"])
        self.assertEqual(seen["running"], "Stop")            # the race engineer was left running
        self.assertEqual(StubUpdater.calls, [])


    def start_and_wait_for_install(self, root):
        self.button(root, "Start").invoke()
        pump(root, lambda: "Install and restart now" in self.shown(root))

    def start_button(self, root):
        return next(w for w in all_widgets(root) if w.winfo_class() == "TButton"
                    and w.cget("text") in ("Stop", "Start")).cget("text")

    def test_install_refused_by_the_updater_starts_the_race_engineer_again(self):
        StubUpdater.state = status(state="ready", ready="0.7.2", can={"install": True, "check": True})
        StubUpdater.refuse = {"install_now"}            # e.g. "The updater is busy", or the launch failed

        def drive(root, seen):
            self.start_and_wait_for_install(root)
            with mock.patch("tkinter.messagebox.askokcancel", return_value=True) as ask:
                self.button(root, "Install and restart now").invoke()
            seen["asked"] = ask.called
            seen["running"] = self.start_button(root)
        seen = self.run_window(drive)
        self.assertTrue(seen["asked"])
        self.assertEqual(StubUpdater.calls, [("install_now",)])
        self.assertEqual(len(FakeEngine.starts), 2)          # stopped for the hand-over, then started again
        self.assertEqual(FakeEngine.starts[0], FakeEngine.starts[1])
        self.assertEqual(seen["running"], "Stop")

    def test_install_no_longer_possible_stops_nothing(self):
        StubUpdater.state = status(state="ready", ready="0.7.2", can={"install": True, "check": True})

        def drive(root, seen):
            self.start_and_wait_for_install(root)
            # Since the last poll, the updater went busy (or the ready version went): asked again at the press.
            StubUpdater.state = status(state="checking", line="Checking for a new version.", ready="0.7.2",
                                       can={"install": False, "check": False})
            with mock.patch("tkinter.messagebox.askokcancel", return_value=True) as ask:
                self.button(root, "Install and restart now").invoke()
            seen["asked"] = ask.called
            seen["running"] = self.start_button(root)
        seen = self.run_window(drive)
        self.assertFalse(seen["asked"])
        self.assertEqual(StubUpdater.calls, [])
        self.assertEqual(len(FakeEngine.starts), 1)
        self.assertEqual(seen["running"], "Stop")

    def test_check_and_skip_reach_the_running_race_engineer(self):
        StubUpdater.state = status(state="available", latest="0.7.2",
                                   can={"skip": True, "check": True})

        def drive(root, seen):
            self.button(root, "Start").invoke()
            pump(root, lambda: "Not this one" in self.shown(root))
            self.button(root, "Check now").invoke()
            self.button(root, "Not this one").invoke()
            pump(root, lambda: len([p for p in self.posts if p[1] == "/api/update"]) >= 2)
        self.run_window(drive)
        self.assertEqual([p for p in self.posts if p[1] == "/api/update"],
                         [(PORT, "/api/update", {"action": "check"}),
                          (PORT, "/api/update", {"action": "skip", "version": "0.7.2"})])
        self.assertEqual([c[0] for c in StubUpdater.calls], ["check_now", "skip"])

    def test_no_update_buttons_while_a_session_is_live(self):
        StubUpdater.state = status(state="available", latest="0.7.2", can={"skip": True, "check": True})

        def drive(root, seen):
            pump(root, lambda: "Check now" in self.shown(root))
            with mock.patch.object(launcher, "health",
                                   return_value={"ok": True, "waiting": None, "error": None, "live": True}):
                self.button(root, "Start").invoke()
                pump(root, lambda: "Check now" not in self.shown(root), 6.0)
                seen["shown"] = [t for t in self.shown(root) if t in dict(launcher.UPDATE_BUTTONS).values()]
                seen["line"] = any(w.winfo_class() == "TLabel" and w.cget("text") == launcher.UPDATE_LIVE_LINE
                                   for w in all_widgets(root))
        seen = self.run_window(drive)
        self.assertEqual(seen["shown"], [])
        self.assertTrue(seen["line"])

    def test_the_first_answer_after_start_is_not_a_live_session(self):
        """Straight after Start the race engineer has not polled yet: "waiting" is empty but "live" is
        false, so the update buttons stay and the live line never shows."""
        StubUpdater.state = status(state="available", latest="0.7.2", can={"skip": True, "check": True})

        def drive(root, seen):
            pump(root, lambda: "Check now" in self.shown(root))
            with mock.patch.object(launcher, "health",
                                   return_value={"ok": True, "waiting": None, "error": None, "live": False}) as h:
                self.button(root, "Start").invoke()
                pump(root, lambda: h.call_count >= 2, 6.0)
                pump(root, lambda: False, 0.5)
                seen["asked"] = h.call_count
                seen["shown"] = "Check now" in self.shown(root)
                seen["line"] = any(w.winfo_class() == "TLabel" and w.cget("text") == launcher.UPDATE_LIVE_LINE
                                   for w in all_widgets(root))
        seen = self.run_window(drive)
        self.assertGreaterEqual(seen["asked"], 2)
        self.assertTrue(seen["shown"])
        self.assertFalse(seen["line"])

    def test_a_voice_picked_on_the_setup_page_is_shown_and_never_put_back(self):
        from race_engineer.voice import save_voice, saved_voice
        save_voice(self.path, engine="piper", speaker="p254", speed=0.85)

        def drive(root, seen):
            self.button(root, "Start").invoke()
            pump(root, lambda: bool(FakeEngine.starts))
            save_voice(self.path, speaker="p228")              # the Setup page, in the race engineer
            seen["shown"] = pump(root, lambda: any(
                w.winfo_class() == "TCombobox" and w.get().startswith("p228") for w in all_widgets(root)), 6.0)
            pump(root, lambda: False, 0.7)
            seen["note"] = " ".join(w.cget("text") for w in all_widgets(root) if w.winfo_class() == "TLabel")
            save_voice(self.path, speaker="p260")              # and once more, just before a Restart
            self.button(root, "Restart").invoke()
            pump(root, lambda: len(FakeEngine.starts) >= 2)
            seen["after_restart"] = saved_voice(self.path)["speaker"]
        seen = self.run_window(drive)
        self.assertTrue(seen["shown"])
        self.assertNotIn("Settings changed", seen["note"])
        self.assertEqual(seen["after_restart"], "p260")
        self.assertEqual(saved_voice(self.path)["speaker"], "p260")

    def test_a_setup_page_voice_is_followed_after_a_choice_here_that_changed_nothing_saved(self):
        # "auto" goes to the race engineer as "piper", which is what is saved already.
        from race_engineer.voice import save_voice
        save_voice(self.path, engine="piper", speaker="p254", speed=0.85)

        def engine_box(root):
            return next(w for w in all_widgets(root) if w.winfo_class() == "TCombobox"
                        and w.get() in launcher.ENGINES.values())

        def drive(root, seen):
            box = engine_box(root)
            self.button(root, "Start").invoke()
            box.set(launcher.ENGINES["auto"])
            seen["sent"] = pump(root, lambda: bool(self.posts))
            pump(root, lambda: False, 0.6)                 # its answer back on the window's thread
            box.set(launcher.ENGINES["windows"])
            self.button(root, "Restart").invoke()          # before that choice is sent: saved by the Restart
            pump(root, lambda: False, 1.2)
            save_voice(self.path, engine="piper")          # the Setup page
            seen["followed"] = pump(root, lambda: box.get() == launcher.ENGINES["piper"], 6.0)
        with mock.patch.object(launcher, "piper_ready", return_value=True):
            seen = self.run_window(drive)
        self.assertTrue(seen["sent"])
        self.assertTrue(seen["followed"])

    def test_a_refused_voice_stays_in_the_note(self):
        self.answer = {"error": "Piper voice not available"}

        def drive(root, seen):
            self.button(root, "Start").invoke()
            speed = next(w for w in all_widgets(root) if w.winfo_class() == "TScale")
            speed.set(1.0)
            pump(root, lambda: bool(self.posts))
            pump(root, lambda: False, 1.0)                  # several refreshes after the answer
            seen["note"] = next(w.cget("text") for w in all_widgets(root) if w.winfo_class() == "TLabel"
                                and str(w.cget("foreground")) == "#b35c00")
        seen = self.run_window(drive)
        self.assertTrue(seen["note"].startswith(launcher.VOICE_REFUSED + ": Piper voice not available"), seen["note"])

    def test_test_voice_comes_back_when_its_thread_fails(self):
        def drive(root, seen):
            with mock.patch.object(launcher, "say_test", side_effect=RuntimeError("boom")):
                test = self.button(root, "Test voice")
                test.invoke()
                seen["back"] = pump(root, lambda: test.instate(["!disabled"]) and test.cget("text") == "Test voice")
            seen["note"] = next(w.cget("text") for w in all_widgets(root) if w.winfo_class() == "TLabel"
                                and str(w.cget("foreground")) == "#b35c00")
        seen = self.run_window(drive)
        self.assertTrue(seen["back"])
        self.assertEqual(seen["note"], "Test voice failed: RuntimeError")


class FilesTests(unittest.TestCase):
    def test_double_click_files(self):
        pyw = (ROOT / "Race Engineer.pyw").read_text(encoding="utf-8")
        self.assertIn("from race_engineer.launcher import main", pyw)
        bat = (ROOT / "Start race engineer.bat").read_bytes()
        self.assertIn(b"\r\n", bat)
        self.assertIn(b'Race Engineer.pyw', bat)


if __name__ == "__main__":
    unittest.main()
