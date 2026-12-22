"""Start-up address message, /api/info and the busy-port message. Binds only to free ports on 127.0.0.1."""
import contextlib
import io
import json
import socket
import sys
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from race_engineer import netinfo, server  # noqa: E402
from race_engineer.server import App, make_handler  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402


class AddressTests(unittest.TestCase):
    def test_unreachable_addresses_are_dropped(self):
        self.assertEqual(netinfo.usable(["127.0.0.1", "169.254.3.4", "0.0.0.0", None, "nonsense", "224.0.0.1"]), [])

    def test_route_address_first_then_private_before_public_without_duplicates(self):
        got = netinfo.usable(["192.168.1.50", "8.8.4.4", "10.0.0.5", "192.168.1.50", "172.20.0.1"])
        self.assertEqual(got, ["192.168.1.50", "10.0.0.5", "172.20.0.1", "8.8.4.4"])

    def test_this_pc_answers_without_error(self):
        for a in netinfo.lan_addresses():               # whatever this machine has; each must be usable
            self.assertEqual(netinfo.usable([a]), [a])


class StartupTextTests(unittest.TestCase):
    def test_lan_shows_the_address_to_type_and_the_pit_screen(self):
        text = "\n".join(netinfo.startup_lines("0.0.0.0", 8765, ["192.168.1.50", "10.0.0.5"]))
        self.assertIn("http://localhost:8765", text)
        self.assertIn("From another PC:  http://192.168.1.50:8765", text)
        self.assertIn("http://192.168.1.50:8765/pit", text)
        self.assertIn("http://10.0.0.5:8765", text)
        self.assertIn("allow Python through Windows Firewall", text)

    def test_packaged_build_names_the_program_not_python(self):
        text = "\n".join(netinfo.startup_lines("0.0.0.0", 8765, ["192.168.1.50"], frozen=True))
        self.assertIn("allow this program through Windows Firewall", text)

    def test_this_pc_only_says_how_to_allow_other_pcs(self):
        text = "\n".join(netinfo.startup_lines("127.0.0.1", 8765, []))
        self.assertIn("--lan", text)
        self.assertNotIn("From another PC", text)

    def test_the_setup_page_is_named(self):
        # The console race engineer (RaceEngineer.exe --server) has no start window: the console line is
        # one way to find the voice, key and updates.
        for host in ("127.0.0.1", "0.0.0.0"):
            text = "\n".join(netinfo.startup_lines(host, 8765, ["192.168.1.50"]))
            self.assertIn("Setup page:       http://localhost:8765/setup", text)

    def test_no_address_found_says_what_to_do(self):
        text = "\n".join(netinfo.startup_lines("0.0.0.0", 8765, []))
        self.assertIn("ipconfig", text)


class InfoEndpointTests(unittest.TestCase):
    def _serve(self, app):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        with urllib.request.urlopen(f"http://127.0.0.1:{httpd.server_address[1]}/api/info", timeout=5) as resp:
            return json.loads(resp.read()), httpd.server_address[1]

    def _app(self):
        return App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None, use_claude=False)

    def test_lan_lists_the_addresses_with_the_port(self):
        app = self._app()
        app.lan, app.port, app.addresses = True, 8765, ["192.168.1.50"]
        info, _ = self._serve(app)
        self.assertEqual(info, {"lan": True, "port": 8765, "urls": ["http://192.168.1.50:8765"]})

    def test_this_pc_only_lists_nothing(self):
        info, port = self._serve(self._app())
        self.assertEqual(info, {"lan": False, "port": port, "urls": []})

    def test_main_page_shows_it(self):
        page = (Path(server.WEB) / "index.html").read_text(encoding="utf-8")
        self.assertIn("/api/info", page)
        self.assertIn('id="remote"', page)


class BusyPortTests(unittest.TestCase):
    def _second_copy_on(self, port):
        app = App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None, use_claude=False)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            server.serve(app, "127.0.0.1", port)
        self.assertIn(f"Cannot open port {port}", out.getvalue())
        self.assertIn("already running", out.getvalue())

    def test_port_in_use_gives_a_plain_message_not_a_crash(self):
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen(1)
            self._second_copy_on(taken.getsockname()[1])

    def test_a_running_copy_cannot_be_joined_by_a_second(self):
        # The first copy binds with the standard server (address reuse on, as older builds did). On Windows
        # a second standard server could then bind the same port too; ours must refuse instead.
        first = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(
            lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None, use_claude=False)))
        self.addCleanup(first.server_close)
        self._second_copy_on(first.server_address[1])


if __name__ == "__main__":
    unittest.main()
