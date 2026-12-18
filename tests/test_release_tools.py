"""The release files and the tools to try updates without publishing: packaging/release.py (files.txt,
the voice id, the three zips, latest.json, SHA256SUMS.txt and the driver notes from the CHANGELOG),
tools/fake_release.py (a release served on this PC), tools/check_release.py (a release checked asset by
asset) and tools/fake_game_map.py (a game's shared memory, so the updater's game gate closes).

A stand-in build in a temporary folder, servers on 127.0.0.1 on a port from RACE_ENGINEER_TEST_PORTS,
shared memory under names of the test's own (never the games' real names). Nothing is fetched from the
internet, no real build is made and nothing real is installed."""
import ctypes
import hashlib
import importlib.util
import io
import json
import os
import re
import socket
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import auto_source, updater  # noqa: E402


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


release = load(ROOT / "packaging" / "release.py", "release_under_test")
fake_release = load(ROOT / "tools" / "fake_release.py", "fake_release_under_test")
check_release = load(ROOT / "tools" / "check_release.py", "check_release_under_test")
fake_game_map = load(ROOT / "tools" / "fake_game_map.py", "fake_game_map_under_test")

CHANGELOG = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
VERSION = re.search(r'__version__ = "(.+)"', (ROOT / "race_engineer" / "__init__.py").read_text(encoding="utf-8")).group(1)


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


VOICE_ID = hashlib.sha256(b"the voice inputs").hexdigest()


def build(folder: Path, version: str, voice_id: str = VOICE_ID) -> Path:
    """A stand-in dist\\RaceEngineer: what build.ps1 leaves before release.py runs."""
    app = folder / "RaceEngineer"
    files = {
        "RaceEngineer.exe": f"bootloader {version}".encode(),
        "_internal/python313.dll": b"python " * 300,
        "_internal/race_engineer/web/index.html": f"<html>{version}</html>".encode(),
        "READ ME.txt": b"read me",
        "version.txt": f"Race engineer {version}".encode(),
        "licences/python-LICENSE.txt": b"licence",
        "tracks/shipped-track.json": b'{"outline": []}',
        "voice/RaceEngineerVoice.exe": b"voice program " * 50,      # the same voice id: the same files
        "voice/en_GB-vctk-medium/model.onnx": b"model " * 500,
        "voice/voice-id.txt": (voice_id + "\n").encode(),
    }
    for rel, data in files.items():
        p = app / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return app


def names(zip_path: Path) -> list[str]:
    with zipfile.ZipFile(zip_path) as z:
        return z.namelist()


class TempDir(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = Path(d.name)


class DriverNotesTests(unittest.TestCase):
    def test_reads_the_lines_before_the_first_heading(self):
        text = ("## [Unreleased]\r\n\r\n## [0.9.0] - 2027-02-01\r\n\r\n- One line\r\n  carried on.\r\n- Two.\r\n"
                "- Three.\r\n\r\n### Added\r\n\r\n- **Not a driver note.**\r\n\r\n## [0.8.0] - 2027-01-01\r\n")
        self.assertEqual(release.driver_notes(text, "0.9.0"), ["One line carried on.", "Two.", "Three."])
        self.assertEqual(release.driver_notes(text, "0.8.0"), [])
        self.assertEqual(release.driver_notes(text, "1.0.0"), [])

    def test_this_versions_notes_are_3_to_6_plain_lines(self):
        notes = release.driver_notes(CHANGELOG, VERSION)
        release.check_notes(notes, VERSION)          # SystemExit if not
        self.assertTrue(3 <= len(notes) <= 6, notes)
        self.assertTrue(any("update" in n.lower() or "new version" in n.lower() for n in notes))

    def test_wrong_notes_stop_the_build(self):
        for notes in (["a", "b"], ["a"] * 7, ["Edit settings.json", "b", "c"], ["`code`", "b", "c"], ["x" * 301, "b", "c"]):
            with self.assertRaises(SystemExit):
                release.check_notes(notes, "0.9.0")

    def test_a_test_build_borrows_its_releases_notes(self):
        self.assertEqual(release.notes_for(CHANGELOG, f"{VERSION}-test2"), release.driver_notes(CHANGELOG, VERSION))
        self.assertEqual(release.notes_for("", "0.9.0-rc1"), ["Test build 0.9.0-rc1."])
        with self.assertRaises(SystemExit):
            release.notes_for("", "0.9.0")              # a real release needs its notes


class VoiceIdTests(TempDir):
    def test_same_inputs_same_id_and_each_input_counts(self):
        helper, voice, model = self.tmp / "voice_helper.py", self.tmp / "voice.py", self.tmp / "model"
        helper.write_text("helper", encoding="utf-8")
        voice.write_text("voice", encoding="utf-8")
        (model / "espeak-ng-data").mkdir(parents=True)
        (model / "m.onnx").write_bytes(b"weights")
        (model / "espeak-ng-data" / "en_dict").write_bytes(b"dict")
        args = (helper, voice, model, "1.13.8", "3.13.1 (main)", "6.11.1")
        first = release.voice_id(*args)
        self.assertRegex(first, r"^[0-9a-f]{64}$")
        self.assertEqual(release.voice_id(*args), first)
        for change in (lambda: helper.write_text("helper 2", encoding="utf-8"),
                       lambda: (model / "espeak-ng-data" / "en_dict").write_bytes(b"dict 2")):
            change()
            self.assertNotEqual(release.voice_id(*args), first)
        base = release.voice_id(*args)
        self.assertNotEqual(release.voice_id(helper, voice, model, "1.13.9", "3.13.1 (main)", "6.11.1"), base)
        self.assertNotEqual(release.voice_id(helper, voice, model, "1.13.8", "3.13.2", "6.11.1"), base)
        self.assertNotEqual(release.voice_id(helper, voice, model, "1.13.8", "3.13.1 (main)", "6.12.0"), base)


class PublishTests(TempDir):
    def publish(self, version=VERSION, **kw):
        app = build(self.tmp / "dist", version)
        return app, release.publish(app, self.tmp / "dist", version, CHANGELOG, date="2026-12-17", **kw)

    def test_the_release_files(self):
        app, m = self.publish(blocked=["0.6.5"], test_root=self.tmp / "update-test")
        dist = self.tmp / "dist"
        # files.txt: every program file, the shipped map and the voice id included; never itself.
        listed = updater.read_files(app)
        self.assertIsNotNone(listed)
        entries, version = listed
        self.assertEqual(version, VERSION)
        paths = {e.path for e in entries}
        self.assertIn("tracks/shipped-track.json", paths)
        self.assertIn("voice/voice-id.txt", paths)
        self.assertIn("RaceEngineer.exe", paths)
        self.assertNotIn("files.txt", paths)
        for e in entries:
            self.assertEqual(updater.hash_file(app / e.path), (e.size, e.sha256))
        # The zips: everything under RaceEngineer/, the app zip with no voice, the voice zip voice only.
        full = names(dist / f"RaceEngineer-{VERSION}.zip")
        app_zip = names(dist / f"RaceEngineer-{VERSION}-app.zip")
        voice_zip = names(dist / f"RaceEngineer-voice-{VOICE_ID[:8]}.zip")
        for listing in (full, app_zip, voice_zip):
            self.assertTrue(all(n.startswith("RaceEngineer/") for n in listing))
        self.assertIn("RaceEngineer/files.txt", full)
        self.assertIn("RaceEngineer/files.txt", app_zip)
        self.assertIn("RaceEngineer/tracks/", full)
        self.assertFalse([n for n in app_zip if n.startswith("RaceEngineer/voice")])
        self.assertTrue(all(n.startswith("RaceEngineer/voice") for n in voice_zip))
        # latest.json: what the updater reads, and the updater accepts it.
        raw = (dist / "latest.json").read_bytes()
        parsed = updater.parse_manifest(raw)
        self.assertEqual(parsed.version, VERSION)
        self.assertEqual(list(parsed.notes), release.driver_notes(CHANGELOG, VERSION))
        self.assertEqual(parsed.blocked, ("0.6.5",))
        self.assertFalse(parsed.manual_only)
        self.assertEqual(parsed.voice.id, VOICE_ID)
        self.assertEqual(parsed.app.size, (dist / parsed.app.name).stat().st_size)
        self.assertEqual(m["notes_url"], f"https://github.com/yiddifliddo/race-pitwall/releases/tag/v{VERSION}")
        self.assertEqual(m["date"], "2026-12-17")
        # SHA256SUMS.txt: every zip and latest.json.
        sums = dict(reversed(line.split("  ")) for line in (dist / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines())
        for name in (f"RaceEngineer-{VERSION}.zip", parsed.app.name, parsed.voice.name, "latest.json"):
            self.assertEqual(sums[name], updater.hash_file(dist / name)[1], name)
        # The fake release folder: ready to serve.
        served = sorted(p.name for p in (self.tmp / "update-test").iterdir())
        self.assertEqual(served, sorted(["latest.json", f"RaceEngineer-{VERSION}.zip", parsed.app.name,
                                         parsed.voice.name, "SHA256SUMS.txt"]))

    def test_no_voice_build(self):
        app = build(self.tmp / "dist", "0.9.0-test1")
        import shutil
        shutil.rmtree(app / "voice")
        m = release.publish(app, self.tmp / "dist", "0.9.0-test1", "", date="2027-01-01")
        self.assertIsNone(m["voice"])
        self.assertEqual(m["notes"], ["Test build 0.9.0-test1."])
        updater.parse_manifest(json.dumps(m).encode(), test=True)

    def test_manual_only_and_bad_inputs(self):
        _app, m = self.publish(manual_only=True)
        self.assertTrue(m["manual_only"])
        app = build(self.tmp / "dist2", VERSION)
        (app / "settings.json").write_text("{}", encoding="utf-8")   # a driver's file in the build: refused
        with self.assertRaises(SystemExit):
            release.publish(app, self.tmp / "dist2", VERSION, CHANGELOG)
        app = build(self.tmp / "dist3", VERSION, voice_id="not hex")
        with self.assertRaises(SystemExit):
            release.publish(app, self.tmp / "dist3", VERSION, CHANGELOG)
        for bad in ("v0.7.0", "0.7", "0.7.0-beta1"):
            with self.assertRaises(SystemExit):
                release.publish(build(self.tmp / f"d-{bad}", VERSION), self.tmp / f"d-{bad}", bad, CHANGELOG)
        with self.assertRaises(SystemExit):
            release.publish(build(self.tmp / "d4", VERSION), self.tmp / "d4", VERSION, CHANGELOG, blocked=["next"])

    def test_the_command_line(self):
        app = build(self.tmp / "dist", "0.9.0-rc1")
        cl = self.tmp / "CHANGELOG.md"
        cl.write_text("", encoding="utf-8")
        with redirect_stdout(io.StringIO()) as out:
            code = release.main(["publish", "--app", str(app), "--dist", str(self.tmp / "dist"), "--version",
                                 "0.9.0-rc1", "--changelog", str(cl), "--blocked", "0.8.1, 0.8.2", "--manual-only"])
        self.assertEqual(code, 0)
        self.assertIn("latest.json: 0.9.0-rc1", out.getvalue())
        m = json.loads((self.tmp / "dist" / "latest.json").read_text(encoding="utf-8"))
        self.assertEqual((m["blocked"], m["manual_only"]), (["0.8.1", "0.8.2"], True))


class FakeReleaseTests(TempDir):
    """A release served on this PC, checked with check_release.py, fetched and readied by the updater."""

    def setUp(self):
        super().setUp()
        self.version = "0.9.0-test2"
        app = build(self.tmp / "dist", self.version)
        self.manifest = release.publish(app, self.tmp / "dist", self.version, "", date="2027-01-01",
                                        test_root=self.tmp / "serve")
        self.server = fake_release.FakeRelease(self.tmp / "serve", free_port(),
                                               fake_release.Settings(quiet=True)).start()
        self.addCleanup(self.server.stop)
        self.source = updater.update_source({updater.URL_ENV: self.server.url})
        self.assertTrue(self.source.test)

    def test_serves_files_with_ranges_and_nothing_else(self):
        name = self.manifest["app"]["name"]
        data = (self.tmp / "serve" / name).read_bytes()
        req = urllib.request.Request(f"http://127.0.0.1:{self.server.port}/{name}", headers={"Range": "bytes=100-"})
        with urllib.request.urlopen(req, timeout=10) as r:
            self.assertEqual(r.status, 206)
            self.assertEqual(r.read(), data[100:])
            self.assertEqual(r.headers["Content-Range"], f"bytes 100-{len(data) - 1}/{len(data)}")
        for path in ("/..%2Fdist%2Flatest.json", "/nothing.zip", "/serve/latest.json"):
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(f"http://127.0.0.1:{self.server.port}{path}", timeout=10)
            self.assertEqual(cm.exception.code, 404)
            cm.exception.close()

    def test_check_release_passes_a_good_release(self):
        said = []
        self.assertEqual(check_release.check(self.source, self.version, say=said.append), [])
        self.assertTrue(any("files.txt" in s for s in said))

    def test_check_release_finds_a_bad_hash_and_a_wrong_version(self):
        self.server.settings.bad_hash = True
        problems = check_release.check(self.source, "0.9.1", say=lambda s: None)
        self.assertTrue(any("not 0.9.1" in p for p in problems), problems)
        self.assertTrue(any("SHA-256 does not match latest.json" in p for p in problems), problems)

    def test_check_release_when_nothing_answers(self):
        self.server.settings.off = True
        problems = check_release.check(self.source, say=lambda s: None)
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith("latest.json"))

    def test_check_release_refuses_an_address_off_this_pc(self):
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(check_release.main(["--url", "http://example.com/latest.json"]), 2)
        self.assertIn("127.0.0.1", out.getvalue())

    def install_older(self, where: str = "home") -> Path:
        """The version before, installed: unzipped from a release of its own, as a tester would."""
        old = build(self.tmp / f"old-{where}", "0.9.0-test1")
        release.publish(old, self.tmp / f"old-{where}", "0.9.0-test1", "", date="2026-12-31")
        home = self.tmp / where / "RaceEngineer"
        with zipfile.ZipFile(self.tmp / f"old-{where}" / "RaceEngineer-0.9.0-test1.zip") as z:
            z.extractall(self.tmp / where)
        (home / "settings.json").write_text('{"update": {"mode": "auto"}}', encoding="utf-8")
        return home

    def updater_for(self, home: Path) -> updater.Updater:
        class PassingSelfTest(updater.Launch):
            def exists(self, folder):
                return (Path(folder) / updater.EXE).is_file()

            def run(self, folder, args, *, timeout, idle=True):
                return 0, "Self-test passed"          # no program is started
        return updater.Updater(home, "0.9.0-test1", frozen=True, env={updater.URL_ENV: self.server.url},
                               gate=lambda: False, launch=PassingSelfTest(), rate=None, background=False,
                               say=lambda line: None)

    def test_the_updater_fetches_and_readies_it_reusing_the_voice(self):
        home = self.install_older()
        u = self.updater_for(home)
        self.assertEqual(u.kind, "packaged")
        self.assertEqual(u.check(force=True), "available")
        self.assertTrue(u.fetch())
        pending = updater.ready_update(home, "0.9.0-test1", {updater.URL_ENV: self.server.url})
        self.assertEqual(pending["version"], self.version)
        self.assertTrue(pending["voice_reused"])          # the same voice id: only the app zip
        fetched = [p for p, _r in self.server.settings.requests if p.endswith(".zip")]
        self.assertEqual(fetched, [self.manifest["app"]["name"]])
        self.assertEqual(u.status()["ready"], self.version)

    def test_the_updater_carries_on_after_a_drop_and_refuses_a_bad_hash(self):
        home = self.install_older()
        (home / "voice" / "voice-id.txt").write_text("0" * 64, encoding="utf-8")   # a new voice: both zips
        self.server.settings.drop_at, self.server.settings.drop_once = 600, True
        u = self.updater_for(home)
        u.check(force=True)
        self.assertFalse(u.fetch())                        # cut off part way: kept, carries on next time
        self.assertIn("carries on", u.status()["line"])
        # Each try after a cut-off waits a few minutes by itself; Download (by_driver) tries at once.
        self.assertFalse(u.fetch())                        # held: no retry loop
        self.assertFalse(u.fetch(by_driver=True))          # the app zip carries on; the voice zip is cut off
        self.assertTrue(u.fetch(by_driver=True))           # and carries on in turn
        self.assertEqual(len(self.server.settings.dropped), 2)
        ranges = [r for p, r in self.server.settings.requests if p.endswith(".zip") and r]
        self.assertTrue(ranges)                            # resumed with a Range request
        home2 = self.install_older("home2")
        self.server.settings.drop_at, self.server.settings.bad_hash = None, True
        u2 = self.updater_for(home2)
        u2.check(force=True)
        self.assertFalse(u2.fetch())
        self.assertEqual(u2.status()["line"], updater.DAMAGED)
        self.assertIsNone(updater.ready_update(home2, "0.9.0-test1", {updater.URL_ENV: self.server.url}))


@unittest.skipUnless(sys.platform == "win32", "Windows shared memory")
class FakeGameMapTests(unittest.TestCase):
    """The stand-in maps are made under names of the test's own, never the games' real ones."""

    def name(self, game):
        return f"Local\\RaceEngineerTest-{os.getpid()}-{game}"

    def test_the_offset_is_lmu_sources(self):
        from race_engineer import lmu_source
        self.assertEqual(auto_source.LMU_WINDOW_AT, lmu_source._Layout.generic.offset
                         + lmu_source._Generic.appInfo.offset + lmu_source._AppState.mAppWindow.offset)

    def test_lmu_counts_only_with_a_live_window(self):
        name = self.name("lmu")
        self.assertFalse(auto_source.lmu_window_alive(name))
        with fake_game_map.FakeGameMap("lmu", name=name):
            self.assertTrue(auto_source.lmu_running(name))
            self.assertTrue(auto_source.lmu_window_alive(name))
            with self.assertRaises(RuntimeError):          # never two, never over a real one
                fake_game_map.FakeGameMap("lmu", name=name)
        self.assertFalse(auto_source.lmu_window_alive(name))
        with fake_game_map.FakeGameMap("lmu", name=name, window=0x7FFFFFF0):   # a closed game's window
            self.assertTrue(auto_source.lmu_running(name))
            self.assertFalse(auto_source.lmu_window_alive(name))

    def test_iracing_connected(self):
        name = self.name("iracing")
        with fake_game_map.FakeGameMap("iracing", name=name):
            self.assertTrue(auto_source.iracing_running(name))
        self.assertFalse(auto_source.iracing_running(name))

    def held_open(self, name):
        """Another program's handle on the map (a race engineer with --source auto, the start window)."""
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenFileMappingW.restype = ctypes.c_void_p
        k.OpenFileMappingW.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_wchar_p]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        h = k.OpenFileMappingW(0x0004, 0, name)                # FILE_MAP_READ
        self.assertTrue(h)
        self.addCleanup(k.CloseHandle, h)

    def test_closed_while_another_program_holds_the_map(self):
        # The packaged test found it: the start window kept the fake iRacing map open, so after the
        # tool closed it the map stayed "connected" and the update gate stayed shut for good.
        ir, lmu = self.name("held-ir"), self.name("held-lmu")
        with fake_game_map.FakeGameMap("iracing", name=ir):
            self.held_open(ir)
        self.assertIsNotNone(auto_source.peek(ir, 8))             # still there: the other handle
        self.assertFalse(auto_source.iracing_running(ir))         # but the game is closed
        with fake_game_map.FakeGameMap("lmu", name=lmu):
            self.held_open(lmu)
            self.assertTrue(auto_source.lmu_window_alive(lmu))
        self.assertTrue(auto_source.lmu_running(lmu))
        self.assertFalse(auto_source.lmu_window_alive(lmu))       # it names no window now

    def test_the_gate_sees_the_fake_game(self):
        lmu, ir = self.name("gate-lmu"), self.name("gate-ir")
        with mock.patch.object(auto_source, "LMU_MAP", lmu), mock.patch.object(auto_source, "IRACING_MAP", ir), \
                mock.patch.object(updater, "running_programs", return_value={"explorer.exe"}):
            self.assertFalse(updater.game_running())
            with fake_game_map.FakeGameMap("lmu", name=lmu):
                self.assertTrue(updater.game_running())
            self.assertFalse(updater.game_running())
            with fake_game_map.FakeGameMap("iracing", name=ir):
                self.assertTrue(updater.game_running())
            self.assertFalse(updater.game_running())


if __name__ == "__main__":
    unittest.main()
