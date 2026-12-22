"""Who may reach the app (race_engineer/server.py): the Host header on every request (a web site whose
own name is pointed at this PC, DNS rebinding, is refused), the Origin header on every post (another
web site's page cannot lock, unlock, switch the voice or ask Bernie), and a post's body (an empty,
oversize or unreadable body is refused, never read as "unlock").

A real server on 127.0.0.1 on a port from RACE_ENGINEER_TEST_PORTS (8780-8789 by default), with the
demo race, the voice off (nothing is played) and no Claude link (never the network). Other names
and LAN addresses are sent in the Host and Origin headers only: nothing is looked up or reached."""
import contextlib
import http.client
import io
import json
import os
import socket
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import server  # noqa: E402
from race_engineer.server import App, make_handler  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402
from race_engineer.strategist import Strategist  # noqa: E402
from race_engineer.voice import PiperVoice, Speaker  # noqa: E402

LAN = "192.168.1.50"
REBIND = "rebind.example"


class FakeWindows:
    """Stands in for the Windows voice's player: never started, never heard."""
    available = True

    def set_speed(self, speed):
        self.speed = speed

    def close(self):
        pass


class QuietSpeaker(Speaker):
    """A Speaker whose voice is a list, so these tests never make a sound."""

    def __init__(self, on=False, **kw):
        super().__init__(on=on, windows=FakeWindows(), piper=PiperVoice(None), **kw)
        self.lines = []

    def _say_windows(self, line):
        self.lines.append(line)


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
    raise unittest.SkipTest("no free port in RACE_ENGINEER_TEST_PORTS")


class Headers(dict):
    """A request's headers as the App methods are given them (case as sent)."""


class HostRuleTests(unittest.TestCase):
    """The rules on their own: which names are let in, how a Host header is read."""

    def test_names_let_in(self):
        for name in ("localhost", "LOCALHOST", "localhost.", "127.0.0.1", LAN, "10.0.0.5", "::1", "fe80::1%12",
                     "2001:db8::5", "::ffff:192.168.1.50"):
            with self.subTest(name=name):
                self.assertTrue(server.name_allowed(name))
        for name in (REBIND, "localhost.rebind.example", "127.0.0.1.nip.io", "", None, "2130706433",
                     "1.2.3.4%evil.com", "1.2.3.4%25evil.com", "127.0.0.1%25x", "fe80::1%25evil.com", "fe80::1%"):
            with self.subTest(name=name):
                self.assertFalse(server.name_allowed(name))
        self.assertTrue(server.name_allowed("fe80::1%eth0"))           # an IPv6 scope by interface name

    def test_this_pcs_own_name(self):
        with mock.patch.object(server, "_own_names", None), \
                mock.patch.object(server.socket, "gethostname", return_value="Race-PC"), \
                mock.patch.object(server.socket, "getfqdn", return_value="race-pc.corp.example"):
            for name in ("race-pc", "RACE-PC", "race-pc.local", "race-pc.lan", "race-pc.home", "race-pc.localdomain",
                         "race-pc.corp.example", "Race-PC.Local."):
                with self.subTest(name=name):
                    self.assertTrue(server.name_allowed(name))
            for name in ("race-pc.rebind.example", "other-pc", "race-pc.example", "pc.corp.example"):
                with self.subTest(name=name):
                    self.assertFalse(server.name_allowed(name))

    def test_a_host_header_read(self):
        self.assertEqual(server.split_host("127.0.0.1:8765"), ("127.0.0.1", 8765))
        self.assertEqual(server.split_host("[::1]:8765"), ("::1", 8765))
        self.assertEqual(server.split_host("[::1]"), ("::1", None))
        self.assertEqual(server.split_host("Race-PC"), ("race-pc", None))
        self.assertEqual(server.split_host("fe80::1"), ("fe80::1", None))
        for bad in ("", ":8765", "[::1", "[::1]x", "host:port", "host:0", "host:70000"):
            with self.subTest(bad=bad):
                self.assertEqual(server.split_host(bad), (None, None))

    def test_allow_host_names(self):
        self.assertEqual(server.allow_host_names(["Race-PC.home.arpa.", "rig"]), {"race-pc.home.arpa", "rig"})
        self.assertEqual(server.allow_host_names(["xn--caf-dma.lan"]), {"xn--caf-dma.lan"})
        for bad in ("*", "evil.example/", "a b", "-x", "x..y", "http://x", "", "x" * 64, "caf\u00e9.lan",
                    "r\u00f8de", "x_y"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                server.allow_host_names([bad])

    def test_origin_rules(self):
        def ok(origin, host="127.0.0.1:8765", extra=()):
            h = Headers(Host=host)
            if origin is not None:
                h["Origin"] = origin
            return server.origin_allowed(h, extra)
        self.assertTrue(ok(None))                                       # a script: no Origin
        self.assertTrue(ok("http://127.0.0.1:8765"))
        self.assertTrue(ok("http://localhost:8765"))                    # this PC's names count as one
        self.assertTrue(ok("http://[::1]:8765", host="localhost:8765"))
        self.assertTrue(ok(f"http://{LAN}:8765", host=f"{LAN}:8765"))   # a tablet's own page
        self.assertFalse(ok("http://10.0.0.66:8765", host=f"{LAN}:8765"))   # another PC's page
        self.assertFalse(ok("http://127.0.0.1:8766"))                   # another program on this PC
        self.assertFalse(ok(f"http://{REBIND}:8765", host=f"{REBIND}:8765"))   # rebinding: both its name
        self.assertFalse(ok("http://evil.example"))
        self.assertFalse(ok("null"))
        self.assertFalse(ok("file://"))
        self.assertFalse(ok("ftp://127.0.0.1:8765"))
        self.assertFalse(ok("http://127.0.0.1:99999"))
        self.assertTrue(ok("http://rig:8765", host="rig:8765", extra={"rig"}))
        self.assertFalse(ok("http://rig:8765", host="rig:8765"))


class ServerSecurityTests(unittest.TestCase):
    """Through a real server: GET and POST with the Host and Origin a browser would send."""

    def setUp(self):
        self.app = App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None, use_claude=False,
                       strategist=Strategist(enabled=False), voice=False, allow_hosts=["race-pc.home.arpa"])
        self.app.speaker = QuietSpeaker()                            # never a sound
        self.port = free_port()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), make_handler(self.app))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.offer = {"id": "A", "key": "plan_a", "name": "Plan A", "stops": [{"lap": 11}], "save_pct": 0}
        self.app.engineer._shown_plans, self.app.engineer._shown_offers = [self.offer], []

    def request(self, method, path, body=None, host=None, origin=None, raw=None, ctype="application/json"):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        headers = {"Host": host or f"127.0.0.1:{self.port}"}
        if origin:
            headers["Origin"] = origin
        data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
        if data is not None:
            headers["Content-Type"] = ctype
        conn.request(method, path, body=data, headers=headers)
        resp = conn.getresponse()
        return resp.status, resp.read(), resp.getheader("Content-Type")

    def lock(self):
        self.app.engineer.select_plan("A", self.offer)
        self.assertTrue(self.app.engineer._select)

    # -- the Host header -----------------------------------------------------------------------------
    def test_a_rebinding_name_is_refused_on_every_get(self):
        for path in ("/", "/pit", "/review", "/stops", "/plan", "/tabs.css", "/tabs.js", "/api/state", "/api/history",
                     "/api/health", "/favicon.png", "/api/plan", "/api/plan/figures", "/api/plans"):
            with self.subTest(path=path):
                status, raw, ctype = self.request("GET", path, host=f"{REBIND}:{self.port}")
                self.assertEqual(status, 403)
                self.assertTrue(ctype.startswith("text/plain"))
                text = raw.decode()
                self.assertIn(REBIND, text)
                self.assertIn(f"http://localhost:{self.port}", text)
                self.assertIn("--allow-host", text)
                self.assertNotIn(b"{", raw[:1])

    def test_a_rebinding_name_is_refused_on_every_post(self):
        self.lock()
        for path, body in (("/api/select", {"id": None}), ("/api/voice", {"on": True}),
                           ("/api/bernie", {"action": "ask"}), ("/api/bernie", {"on": False}),
                           ("/api/key", {"action": "unlock"}), ("/api/claude", {"remove": True}),
                           ("/api/update", {"action": "check"}), ("/api/plan", {"clear": True}),
                           ("/api/plan/spreads", {"race": {"laps": 94}}), ("/api/datarun", {"on": True})):
            with self.subTest(path=path):
                # As a rebinding page sends it: its own name in Host, and in Origin too.
                status, _, _ = self.request("POST", path, body, host=f"{REBIND}:{self.port}",
                                            origin=f"http://{REBIND}:{self.port}")
                self.assertEqual(status, 403)
        self.assertTrue(self.app.engineer._select)                       # still locked
        self.assertFalse(self.app.speaker.on)
        self.assertTrue(self.app.bernie.on)

    def test_addresses_and_this_pcs_names_are_let_in(self):
        hosts = [f"127.0.0.1:{self.port}", f"localhost:{self.port}", f"[::1]:{self.port}", f"{LAN}:{self.port}",
                 f"[fe80::1]:{self.port}", f"{socket.gethostname()}:{self.port}",
                 f"{socket.gethostname().upper()}.local:{self.port}", f"race-pc.home.arpa:{self.port}",
                 f"RACE-PC.HOME.ARPA.:{self.port}", "127.0.0.1"]
        for host in hosts:
            with self.subTest(host=host):
                status, raw, _ = self.request("GET", "/api/health", host=host)
                self.assertEqual(status, 200, raw)
                status, _, _ = self.request("GET", "/pit", host=host)
                self.assertEqual(status, 200)

    def test_allow_host_is_needed_for_another_name(self):
        app = App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None, use_claude=False,
                  strategist=Strategist(enabled=False), voice=False)
        self.httpd.RequestHandlerClass = make_handler(app)
        self.assertEqual(self.request("GET", "/api/state", host=f"race-pc.home.arpa:{self.port}")[0], 403)
        self.assertEqual(self.request("GET", "/api/state", host=f"localhost:{self.port}")[0], 200)
        with self.assertRaises(ValueError):
            App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None, use_claude=False,
                strategist=Strategist(enabled=False), voice=False, allow_hosts=["evil.example/"])

    # -- the Origin header on posts -----------------------------------------------------------------
    def test_another_web_sites_page_cannot_post(self):
        self.lock()
        for origin in ("http://evil.example", f"http://evil.example:{self.port}", "null",
                       f"http://10.0.0.66:{self.port}", f"http://127.0.0.1:{self.port + 1}"):
            for path, body in (("/api/select", {"id": None}), ("/api/voice", {"on": True}),
                               ("/api/voice", {"test": True}), ("/api/bernie", {"action": "ask"}),
                               ("/api/bernie", {"on": False}), ("/api/plan", {"clear": True}),
                               ("/api/plan/spreads", {"race": {"laps": 94}}), ("/api/datarun", {"on": True})):
                with self.subTest(origin=origin, path=path, body=body):
                    status, raw, _ = self.request("POST", path, body, origin=origin)
                    self.assertEqual(status, 403, raw)
                    self.assertEqual(json.loads(raw), {"ok": False, "error": "not from another web site"})
        self.assertTrue(self.app.engineer._select)
        self.assertFalse(self.app.speaker.on)
        self.assertTrue(self.app.bernie.on)

    def test_a_tablets_own_page_can_post(self):
        host, origin = f"{LAN}:{self.port}", f"http://{LAN}:{self.port}"
        status, raw, _ = self.request("POST", "/api/select", {"id": "A"}, host=host, origin=origin)
        self.assertEqual((status, json.loads(raw)), (200, {"ok": True, "locked": "A"}))
        status, raw, _ = self.request("POST", "/api/select", {"id": None}, host=host, origin=origin)
        self.assertEqual((status, json.loads(raw)), (200, {"ok": True, "locked": None}))
        status, raw, _ = self.request("POST", "/api/voice", {"on": True}, host=host, origin=origin)
        self.assertEqual(status, 200, raw)
        self.assertTrue(self.app.speaker.on)
        status, raw, _ = self.request("POST", "/api/bernie", {"on": True}, host=host, origin=origin)
        self.assertEqual(status, 200, raw)
        # This PC's own page, by name or by address.
        for name in ("localhost", "127.0.0.1"):
            status, raw, _ = self.request("POST", "/api/voice", {"on": False}, host=f"{name}:{self.port}",
                                          origin=f"http://{name}:{self.port}")
            self.assertEqual(status, 200, raw)

    def test_a_script_with_no_origin_can_post(self):
        status, raw, _ = self.request("POST", "/api/select", {"id": "A"})
        self.assertEqual((status, json.loads(raw)), (200, {"ok": True, "locked": "A"}))
        status, raw, _ = self.request("POST", "/api/voice", {"on": True}, ctype="application/x-www-form-urlencoded")
        self.assertEqual(status, 200, raw)                                 # as Invoke-RestMethod sends it
        status, raw, _ = self.request("POST", "/api/key", {"action": "unlock"})
        self.assertEqual(status, 200, raw)
        self.assertFalse(self.app.engineer._select)

    # -- the body ------------------------------------------------------------------------------------
    def test_a_bad_body_never_unlocks(self):
        self.lock()
        for raw in (b"", b"x" * 201, b'{"id": null' + b" " * 200 + b"}", b"not json", b"[]", b"null", b'"A"',
                    b"{}", b'{"target": 4}', b'{"id": null, "extra": 1}', b'{"id": "A", "box_lap": "11"}',
                    b'{"id": "A", "target": true}', b'{"id": ["A"]}', b"\xff\xfe"):
            with self.subTest(raw=raw[:30]):
                status, reply, _ = self.request("POST", "/api/select", raw=raw)
                self.assertEqual(status, 400, reply)
                self.assertTrue(self.app.engineer._select)               # the lock stays
        # No Content-Length at all.
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        conn.putrequest("POST", "/api/select")
        conn.endheaders()
        self.assertEqual(conn.getresponse().status, 400)
        self.assertTrue(self.app.engineer._select)

    def test_an_explicit_unlock_still_unlocks(self):
        self.lock()
        status, raw, _ = self.request("POST", "/api/select", {"id": None}, origin=f"http://127.0.0.1:{self.port}")
        self.assertEqual((status, json.loads(raw)), (200, {"ok": True, "locked": None}))
        self.assertFalse(self.app.engineer._select)

    def test_a_scoped_ipv4_name_is_refused(self):
        for host in (f"1.2.3.4%evil.com:{self.port}", f"127.0.0.1%25x:{self.port}",
                     f"[fe80::1%25evil.com]:{self.port}"):
            with self.subTest(host=host):
                self.assertEqual(self.request("GET", "/api/state", host=host)[0], 403)

    def test_a_short_body_does_not_hold_a_thread(self):
        """A Content-Length longer than the body sent: the connection is closed after Handler.timeout,
        not held for ever, and nothing is done."""
        self.lock()
        handler = make_handler(self.app)
        self.assertEqual(handler.timeout, 10)
        handler.timeout = 0.5
        self.httpd.RequestHandlerClass = handler
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as conn:
            conn.sendall(b"POST /api/select HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n"
                         b"Content-Length: 100\r\n\r\n" + b'{"id": null}')
            self.assertEqual(conn.recv(1024), b"")                       # closed, with no answer
        self.assertTrue(self.app.engineer._select)                       # the lock stays

    def test_a_bad_voice_body_changes_nothing(self):
        for raw in (b"", b"x" * 201, b"not json", b"[]", b"{}"):
            with self.subTest(raw=raw[:30]):
                status, _, _ = self.request("POST", "/api/voice", raw=raw)
                self.assertEqual(status, 400)
        self.assertFalse(self.app.speaker.on)

    def test_the_pages_still_send_what_the_server_takes(self):
        web = ROOT / "race_engineer" / "web"
        main, pit = (web / "index.html").read_text(encoding="utf-8"), (web / "pit.html").read_text(encoding="utf-8")
        self.assertIn("$('g-unlock').addEventListener('click', () => selectPlan(null));", main)
        self.assertIn("const body = { id };", main)                      # {"id": null}: the key is there
        self.assertIn("const body = { id: isLocked ? null : q.id };", pit)


class RunOptionTests(unittest.TestCase):
    def test_allow_host_reaches_the_app(self):
        import run
        seen = {}

        class FakeApp:
            def __init__(self, make_source, **kw):
                seen.update(kw)

        class Out(io.StringIO):
            def reconfigure(self, **kw):
                pass

        with mock.patch.object(run, "App", FakeApp), mock.patch.object(run, "serve", lambda *a, **k: None), \
                contextlib.redirect_stdout(Out()), contextlib.redirect_stderr(io.StringIO()):
            with mock.patch.object(sys, "argv", ["run.py", "--source", "sim", "--no-claude", "--voice", "off",
                                                 "--no-update-check", "--allow-host", "Race-PC.home.arpa",
                                                 "--allow-host", "rig"]):
                run.main()
            self.assertEqual(seen["allow_hosts"], {"race-pc.home.arpa", "rig"})
            with mock.patch.object(sys, "argv", ["run.py", "--source", "sim", "--no-claude", "--voice", "off",
                                                 "--no-update-check"]):
                run.main()
            self.assertEqual(seen["allow_hosts"], frozenset())
            with mock.patch.object(sys, "argv", ["run.py", "--allow-host", "*"]), \
                    self.assertRaises(SystemExit) as cm:
                run.main()
            self.assertEqual(cm.exception.code, 2)                        # refused at start-up


if __name__ == "__main__":
    unittest.main()
