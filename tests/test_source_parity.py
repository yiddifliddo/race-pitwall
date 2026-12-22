"""What a driver sees running from source is what a downloaded driver sees (the same start window,
the same screens, the same buttons, the same flow). The few differences that cannot go are kept to
a known list (docs/PACKAGING.md, "From source and the download"): which file the Stream Deck key
opens, the Claude package and the Piper voice installed from source, updates (a source folder is
only told about a new version), and the program a firewall rule or a console command names.

No window, no server, no sound, no network: the files and the words only.
"""
import os
import re
import runpy
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import run  # noqa: E402
from race_engineer import claude_key, streamdeck  # noqa: E402

PACKAGING = ROOT / "packaging"
# The files that ask whether they run as RaceEngineer.exe, each for a difference on the list.
FROZEN_FILES = {"claude_setup.py", "launcher.py", "server.py", "strategist.py", "streamdeck.py", "run.py"}
FROZEN = re.compile(r'getattr\(sys, "frozen"|sys\.frozen')


class DoubleClickFilesTests(unittest.TestCase):
    def test_the_same_double_click_files_in_both_folders(self):
        # The download's folder (packaging\ copies them next to RaceEngineer.exe) and the project folder.
        for name in ("Set up Claude link.bat", "Demo race (no game needed).bat"):
            self.assertTrue((PACKAGING / name).is_file(), name)
            self.assertTrue((ROOT / name).is_file(), name)
            self.assertIn(b"\r\n", (ROOT / name).read_bytes(), name)
            self.assertNotIn(b"\n", (ROOT / name).read_bytes().replace(b"\r\n", b""), name)
        # Start: RaceEngineer.exe itself in the download, "Start race engineer.bat" from source (the one
        # difference the Stream Deck box shows: the path it gives).
        self.assertTrue((ROOT / streamdeck.START_BAT).is_file())

    def test_the_demo_race_has_the_same_options(self):
        download = (PACKAGING / "Demo race (no game needed).bat").read_text(encoding="utf-8")
        source = (ROOT / "Demo race (no game needed).bat").read_text(encoding="utf-8")
        opts = re.search(r'RaceEngineer\.exe" (.+)', download).group(1).strip()
        self.assertEqual(opts, "--source sim --lan")
        self.assertRegex(source, r"%PY% run\.py " + re.escape(opts) + r"\r?\n")
        self.assertIn('cd /d "%~dp0"', source)

    def test_no_personal_paths(self):
        for name in ("Demo race (no game needed).bat", "Race Engineer.pyw"):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertNotRegex(text, r"[A-Za-z]:\\Users\\", name)
            self.assertNotRegex(text, r"192\.168\.2\.", name)


class SameWordsTests(unittest.TestCase):
    def test_adding_a_claude_key_is_said_the_same_way(self):
        self.assertEqual(claude_key.setup_hint(False), claude_key.setup_hint(True))
        self.assertEqual(claude_key.setup_hint(False), 'double-click "Set up Claude link.bat"')
        # A source folder with no Claude package is sent to the same file (it installs the package first).
        self.assertEqual(claude_key.INSTALL_HINT, claude_key.setup_hint(True))
        self.assertEqual(claude_key.NOT_INSTALLED,
                         'Claude\'s package is not installed: double-click "Set up Claude link.bat"')
        bat = (ROOT / claude_key.SETUP_BAT).read_text(encoding="utf-8")
        self.assertIn("tools\\setup_claude.py", bat)

    def test_a_start_window_that_cannot_open_says_so_the_same_way(self):
        source = run.window_problem_words("Trace: no Tcl", packaged=False)
        download = run.window_problem_words("Trace: no Tcl", packaged=True)
        self.assertEqual(download, "The start window could not open. RaceEngineer.exe --server starts the race "
                                   "engineer without it.\n\nTrace: no Tcl")
        self.assertEqual(source, download.replace("RaceEngineer.exe --server", "python run.py --source auto --lan"))
        self.assertTrue(run.window_problem_words("x" * 3000, packaged=True).endswith("x" * 1500))
        self.assertNotIn("x" * 1501, run.window_problem_words("x" * 3000, packaged=True))


class SourceWindowProblemTests(unittest.TestCase):
    """"Race Engineer.pyw" (pythonw: no console at all) shows the download's box when the window
    cannot open, never a silent nothing."""

    def load(self) -> dict:
        here = os.getcwd()
        self.addCleanup(os.chdir, here)                     # the .pyw moves into its own folder
        return runpy.run_path(str(ROOT / "Race Engineer.pyw"), run_name="race_engineer_pyw")

    def test_a_window_that_cannot_open_shows_the_box(self):
        pyw = self.load()
        with mock.patch("race_engineer.launcher.main", side_effect=RuntimeError("no Tcl")), \
                mock.patch.object(run, "window_problem") as problem:
            self.assertEqual(pyw["open_window"](), 1)
        self.assertIn("no Tcl", problem.call_args.args[0])
        self.assertIn("RuntimeError", problem.call_args.args[0])

    def test_a_window_that_opens_and_closes_is_quiet(self):
        pyw = self.load()
        with mock.patch("race_engineer.launcher.main") as main, mock.patch.object(run, "window_problem") as problem:
            self.assertEqual(pyw["open_window"](), 0)
        main.assert_called_once_with()
        problem.assert_not_called()


class KnownDifferencesTests(unittest.TestCase):
    def test_only_the_known_files_ask_whether_they_are_the_download(self):
        # A new "only in the download" (or "only from source") branch must be one that cannot go, and
        # be on docs/PACKAGING.md's list: add the file here only then.
        found = {p.name for p in [*(ROOT / "race_engineer").glob("*.py"), ROOT / "run.py"]
                 if FROZEN.search(p.read_text(encoding="utf-8"))}
        self.assertEqual(found, FROZEN_FILES)

    def test_the_list_is_in_the_packaging_doc(self):
        text = " ".join((ROOT / "docs" / "PACKAGING.md").read_text(encoding="utf-8").split())
        self.assertIn("From source and the download", text)
        for words in ("Start race engineer.bat", "Set up Claude link.bat", "tools/setup_voice.py",
                      "Fetch new versions for me", "Demo race (no game needed).bat"):
            self.assertIn(words, text)


if __name__ == "__main__":
    unittest.main()
