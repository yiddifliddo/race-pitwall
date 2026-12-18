"""The start window (race_engineer/launcher.py): its settings, the checks, the run.py command line
it builds (which run.py must accept), starting and stopping a real race engineer (the demo race,
voice off, on a test port), opening the window itself without a person, and its icon.

Settings are written to a temporary folder, never the real settings.json."""
import gc
import json
import os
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
                                "--duck-game", "on", "--duck-percent", "30", "--lap-calls", "on", "--tyre-calls", "on", "--temp-calls", "on", "--out-calls", "on", "--pace-calls", "on", "--close-calls", "on", "--limits-calls", "on", "--tyre-sets", "4"])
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

    def test_web_api_off_for_le_mans_ultimate(self):
        self.assertIn("--no-web-api", launcher.arguments(dict(launcher.DEFAULTS, web_api=False, source="lmu")))

    def test_command_runs_run_py_with_console_python(self):
        cmd = launcher.command(dict(launcher.DEFAULTS))
        self.assertTrue(cmd[0].lower().endswith("python.exe") or "python" in Path(cmd[0]).name.lower())
        self.assertEqual(cmd[1:3], ["-u", str(ROOT / "run.py")])
        with mock.patch.object(launcher.sys, "executable", r"C:\Python\pythonw.exe"), \
                mock.patch.object(launcher.Path, "exists", return_value=True):
            self.assertEqual(launcher.python_for_child(), str(Path(r"C:\Python") / "python.exe"))


class StatusTests(unittest.TestCase):
    def test_words(self):
        self.assertEqual(launcher.status_words(None), "Starting...")
        self.assertEqual(launcher.status_words({"waiting": "Waiting for Le Mans Ultimate."}),
                         "Waiting for Le Mans Ultimate.")
        self.assertEqual(launcher.status_words({"ok": True}), "Connected: reading the game")
        self.assertEqual(launcher.status_words({"error": "boom"}), "Problem: boom")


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
        self.assertNotIn("Tick", words)                                 # no start window in the download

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


class FilesTests(unittest.TestCase):
    def test_double_click_files(self):
        pyw = (ROOT / "Race Engineer.pyw").read_text(encoding="utf-8")
        self.assertIn("from race_engineer.launcher import main", pyw)
        bat = (ROOT / "Start race engineer.bat").read_bytes()
        self.assertIn(b"\r\n", bat)
        self.assertIn(b'Race Engineer.pyw', bat)


if __name__ == "__main__":
    unittest.main()
