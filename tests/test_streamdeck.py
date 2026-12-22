"""One Stream Deck key that starts the race engineer (race_engineer/streamdeck.py): the path a
"System > Open" key runs, the steps, the icons folder, GET /api/streamdeck (the path to this PC only,
never to a tablet), the main page's panel and the START and BERNIE key icons.

Explorer is a stand-in here; the HTTP test uses a port from RACE_ENGINEER_TEST_PORTS (8780-8789 by
default) on 127.0.0.1, with the demo race and no Claude link (never the network)."""
import json
import os
import socket
import struct
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import server, streamdeck  # noqa: E402
from race_engineer.server import App, make_handler  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402

OTHER_PCS = ("192.168.1.50", "10.0.0.5", "fe80::1", "::ffff:192.168.1.50", "2001:db8::5", "nonsense", "")
THIS_PC = ("127.0.0.1", "::1", "::ffff:127.0.0.1")


def _ports():
    first, _, last = os.environ.get("RACE_ENGINEER_TEST_PORTS", "8780-8789").partition("-")
    return range(int(first), int(last or first) + 1)


def free_port():
    for port in _ports():
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
        return port
    raise unittest.SkipTest("no free test port")


def make_app():
    return App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None, use_claude=False)


class PathTests(unittest.TestCase):
    def test_from_source_the_start_window_bat(self):
        bat = ROOT / streamdeck.START_BAT
        self.assertTrue(bat.is_file())
        self.assertEqual(streamdeck.home(False), ROOT)
        self.assertEqual(streamdeck.start_path(False), bat)
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(streamdeck.start_path(False, root=Path(d)))     # not there: no path

    def test_in_the_download_race_engineer_exe(self):
        exe = Path(tempfile.gettempdir()) / "RaceEngineer" / "RaceEngineer.exe"
        self.assertEqual(streamdeck.start_path(True, str(exe)), exe.resolve())
        self.assertEqual(streamdeck.home(True, str(exe)), exe.resolve().parent)
        self.assertEqual(streamdeck.icons_folder(True, str(exe)), exe.resolve().parent / "streamdeck" / "png")
        with mock.patch.object(streamdeck.sys, "frozen", True, create=True), \
                mock.patch.object(streamdeck.sys, "executable", str(exe)):
            info = streamdeck.info()
        self.assertEqual((info["path"], info["kind"]), (str(exe.resolve()), "exe"))
        self.assertEqual(len(info["steps"]), 4)                        # it opens the start window too
        self.assertIn("Tick 'Start the race engineer when this window opens' in the start window", info["steps"][3])

    def test_the_steps(self):
        self.assertEqual(streamdeck.steps(False), [
            "In Stream Deck drag System > Open onto a key. If it lists both Open and Open Application, use Open.",
            "Paste the path into App/File.",
            f"Set the icon from file: {Path('streamdeck') / 'png' / 'start.png'}.",
            "Tick 'Start the race engineer when this window opens' (bottom left) so one press starts everything."])
        self.assertTrue(streamdeck.steps_line(False).startswith(
            "1 In Stream Deck drag System > Open onto a key. If it lists both Open and Open Application, use Open. 2 "))
        # Newer Stream Deck software has "Open Application" beside "Open": its Long Press and Bring to
        # front options do nothing for a .bat file, so the first step names the one to use, in the
        # download's steps too.
        for packaged in (False, True):
            self.assertIn("use Open.", streamdeck.steps(packaged)[0])
        self.assertEqual(streamdeck.steps(True), streamdeck.steps(False))   # both open the start window
        info = streamdeck.info(False)
        self.assertEqual(info["path"], str(ROOT / streamdeck.START_BAT))
        self.assertTrue(info["icons_found"])
        self.assertIn(str(ROOT / "streamdeck" / "png" / "start.png"), info["steps"][2])
        self.assertIn("in the start window", info["steps"][3])

    def test_open_folder(self):
        opened = []
        self.assertEqual(streamdeck.open_folder(ROOT / "streamdeck" / "png", opened.append), "")
        self.assertEqual(opened, [str(ROOT / "streamdeck" / "png")])
        with tempfile.TemporaryDirectory() as d:
            self.assertIn("No icons folder", streamdeck.open_folder(Path(d) / "gone", opened.append))
        self.assertEqual(len(opened), 1)


class ApiTests(unittest.TestCase):
    def test_this_pc_gets_the_path(self):
        app = make_app()
        for ip in THIS_PC:
            info = app.streamdeck_info(ip)
            self.assertTrue(info["local"], ip)
            self.assertEqual(info["path"], str(ROOT / streamdeck.START_BAT))

    def test_other_pcs_and_tablets_get_nothing(self):
        app = make_app()
        for ip in OTHER_PCS:
            self.assertEqual(app.streamdeck_info(ip), {"local": False}, ip)

    def test_over_http(self):
        app = make_app()
        port = free_port()
        httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)

        def get():
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/streamdeck", timeout=10) as r:
                return r.status, json.loads(r.read().decode())
        peers = []
        real = app.streamdeck_info
        with mock.patch.object(app, "streamdeck_info", side_effect=lambda ip: peers.append(ip) or real(ip)):
            status, info = get()
        self.assertEqual(status, 200)
        self.assertEqual(peers, ["127.0.0.1"])                         # the peer's own address is what counts
        self.assertTrue(info["local"])
        self.assertEqual(info["path"], str(ROOT / streamdeck.START_BAT))
        # The same request from a peer that is not this PC (a tablet on the network): no path at all.
        with mock.patch.object(server, "is_loopback", return_value=False):
            status, info = get()
        self.assertEqual((status, info), (200, {"local": False}))


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main = (ROOT / "race_engineer" / "web" / "index.html").read_text(encoding="utf-8")
        cls.pit = (ROOT / "race_engineer" / "web" / "pit.html").read_text(encoding="utf-8")
        cls.setup = (ROOT / "race_engineer" / "web" / "setup.html").read_text(encoding="utf-8")

    def test_the_setup_page_panel(self):
        for part in ('id="sd-panel"', 'id="sd-path"', 'id="sd-copy"', 'id="sd-steps"', "fetch('/api/streamdeck')",
                     "sdInfo.local === true", "!liveSession", "navigator.clipboard.writeText(text)"):
            self.assertIn(part, self.setup)
        # Hidden until the server says this is the race PC, and again while a session is live.
        opening = self.setup[self.setup.index('id="sd-panel"'):]
        self.assertIn("display:none", opening[:opening.index(">")])
        self.assertIn("drawUpdate(); drawStreamDeck();", self.setup)
        # Not on the Main screen (the start window has its own Stream Deck box), nor on the pit screen.
        for page in (self.main, self.pit):
            self.assertNotIn("/api/streamdeck", page)
            self.assertNotIn('id="sd-panel"', page)


class ReadmeTests(unittest.TestCase):
    def test_every_icon_is_in_the_readme_with_its_key(self):
        from race_engineer import keys
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        section = readme[readme.index("## Icons and what they do"):readme.index("## Options")]
        self.assertIn('<img src="packaging/icon/app-256.png" width="72"', section)
        for png in sorted((ROOT / "streamdeck" / "png").glob("*.png")):
            self.assertIn(f'<img src="streamdeck/png/{png.name}" width="72"', section, png.name)
        rows = {line for line in section.splitlines() if line.startswith("| <img")}
        icon = {"ask": "bernie"}                                     # Ask Bernie's key has the BERNIE icon
        for action, combo in keys.SUGGESTED.items():
            row = next(r for r in rows if f'streamdeck/png/{icon.get(action, action)}.png"' in r)
            written = "`` ` `` (backtick) pressed alone" if combo == "`" else f"`{combo}`"
            self.assertTrue(row.rstrip().endswith(f"| {written} |"), row)
        bernie = next(r for r in rows if "bernie.png" in r)
        self.assertNotIn("Coming in", bernie)
        self.assertIn("box next lap", bernie)


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR", path
    return struct.unpack(">II", data[16:24])


class IconTests(unittest.TestCase):
    def test_start_and_bernie(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("make_streamdeck_icons", ROOT / "tools" / "make_streamdeck_icons.py")
        icons = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(icons)
        for name, label in (("start", "START"), ("bernie", "BERNIE")):
            self.assertEqual(icons.SYMBOLS[name][1], label)
            svg = (ROOT / "streamdeck" / "svg" / f"{name}.svg").read_text(encoding="utf-8")
            self.assertEqual(svg, icons.svg(name))                       # the SVG is the script's own
            for colour in ("#0d0f12", "#e9ecf0", "#fbb315"):
                self.assertIn(colour, svg)
            self.assertEqual(png_size(ROOT / "streamdeck" / "png" / f"{name}.png"), (144, 144))


if __name__ == "__main__":
    unittest.main()
