"""The chequered flag when the player finishes a race (state["chequered"], engineer.py; the video on the
Main and Pit screens, web/index.html and web/pit.html; the server's answers for its files, server.py).

It plays when the PLAYER crosses the line to finish, in a race only: never in practice, qualifying or
warm-up, never for the leader's finish while the player is still racing, once for each finish (an id),
and never for a finish the app did not see happen (started, or a page opened, with the race over).

The server tests run a real server on 127.0.0.1 on a port from RACE_ENGINEER_TEST_PORTS, with the demo
race, the voice off (nothing is played) and no Claude link (never the network)."""
import http.client
import re
import socket
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from race_engineer import engineer as engmod  # noqa: E402
from race_engineer import server  # noqa: E402
from race_engineer.engineer import CHEQUERED_SHOW_S, Engineer  # noqa: E402
from race_engineer.server import App, byte_range, make_handler  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402
from race_engineer.strategist import Strategist  # noqa: E402
from test_engineer import Stint, other_car  # noqa: E402
from test_touch_tabs import QuietSpeaker, free_port  # noqa: E402

WEB = ROOT / "race_engineer" / "web"
VIDEO, STILL = WEB / "chequered-flag.mp4", WEB / "chequered-flag.jpg"
SAFETY = {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
          "Content-Security-Policy": "frame-ancestors 'none'"}


class Clock:
    """The wall clock the engineer takes the flag's age from (Engineer._wall)."""

    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def engineer(clock=None):
    eng = Engineer(log_dir=None)
    eng._wall = clock or Clock()
    return eng


def race(kind=10, **kw):
    """A race (or another session) under way, three laps done, half way round the fourth."""
    clock = Clock()
    s = Stint(engineer(clock), extra={"player_finished": False, "session": kind}, **kw)
    for _ in range(3):
        s.lap()
    s.part(0.5)
    return s, clock


def take_flag(s):
    """The clock has run out and the player takes the flag (the game says the car is finished)."""
    s.finished, s.race_s, s.extra["player_finished"] = True, s.et, True


class EngineerTests(unittest.TestCase):
    def test_nothing_while_racing_then_once_at_the_players_finish(self):
        s, clock = race()
        self.assertIsNone(s.state["chequered"])
        take_flag(s)        # the player takes the flag
        s.lap(start=0.5)
        first = s.line()["chequered"]
        self.assertIsInstance(first["id"], int)
        self.assertEqual(first["age_s"], 0.0)
        clock.t += 5.0
        again = s.frame(0.1)["chequered"]
        self.assertEqual(again["id"], first["id"])              # the same finish: the same id, every update
        self.assertEqual(again["age_s"], 5.0)
        clock.t += CHEQUERED_SHOW_S - 5.0 + 0.5
        self.assertIsNone(s.frame(0.2)["chequered"])            # then gone: a page opened now plays nothing
        clock.t += 600.0
        self.assertIsNone(s.frame(0.3)["chequered"])

    def test_never_before_the_finish(self):
        s, _ = race()
        seen = []
        for _ in range(3):
            s.lap()
            seen.append(s.line()["chequered"])
        self.assertEqual(seen, [None] * 3)

    def test_not_for_the_leaders_finish_while_the_player_is_still_racing(self):
        leader = other_car(1, 4, 0.5)
        s, _ = race(place=2, others=[leader], race_s=350.0)
        s.finished, leader.laps, leader.lap_frac = True, 5, 0.02   # the leader is home, the flag is out
        flagged = s.part(0.75, start=0.5)
        self.assertTrue(flagged["session"]["finished"])
        self.assertFalse(flagged["player"]["finished"])
        self.assertIsNone(flagged["chequered"])
        s.extra["player_finished"] = True
        s.lap(start=0.75)                                       # now the player crosses the line
        home = s.line()
        self.assertTrue(home["player"]["finished"])
        self.assertIsNotNone(home["chequered"])

    def test_not_for_a_car_that_stops_early(self):
        # Retired or put out with most of the race to run (Le Mans Ultimate's DNF mid-race: the game
        # says "finished" at once): the car did not take the flag (_stopped_early).
        s, _ = race()
        s.finished, s.extra["player_finished"] = True, True    # the clock still has 3250 s on it
        out = s.frame(0.55)
        self.assertTrue(out["player"]["finished"])
        self.assertTrue(s.eng._final["early"])
        self.assertIsNone(out["chequered"])
        for frac in (0.6, 0.7):
            self.assertIsNone(s.frame(frac)["chequered"])

    def test_not_when_the_source_says_the_car_never_took_the_flag(self):
        # iRacing's cool-down: every car "finished", the player parked short of the line all along.
        leader = other_car(1, 4, 0.5)
        s, _ = race(place=2, others=[leader], race_s=350.0)
        s.finished, leader.laps, leader.lap_frac = True, 5, 0.02
        s.extra["player_took_flag"] = False
        self.assertIsNone(s.part(0.6, start=0.5)["chequered"])
        s.extra["player_finished"] = True                       # the cool-down, the same lap
        done = s.frame(0.6)
        self.assertTrue(done["player"]["finished"])
        self.assertFalse(s.eng._final["early"])
        self.assertIsNone(done["chequered"])

    def test_a_race_only(self):
        for kind, word in ((1, "Practice"), (5, "Qualifying"), (9, "Warm-up"), (0, "Test day")):
            with self.subTest(word):
                s, _ = race(kind)
                self.assertEqual(s.state["session"]["kind"], word)
                take_flag(s)
                s.lap(start=0.5)
                done = s.line()
                self.assertTrue(done["player"]["finished"])
                self.assertIsNone(done["chequered"])

    def test_not_when_the_app_arrives_after_the_line(self):
        # Le Mans Ultimate already saying "finished" on the first look: an old finish, never played.
        s = Stint(engineer(), first_lap=12, race_s=0.0, extra={"player_finished": True, "session": 10})
        s.finished = True
        self.assertTrue(s.frame(0.2)["player"]["finished"])
        self.assertIsNone(s.state["chequered"])
        self.assertIsNone(s.frame(0.3)["chequered"])

    def test_not_when_the_app_arrives_after_the_line_and_the_game_says_so_later(self):
        # iRacing: a car over the line before the app started is only called finished at the cool-down.
        s = Stint(engineer(), first_lap=12, race_s=0.0, extra={"player_finished": False, "session": 10})
        s.finished = True
        for frac in (0.1, 0.2, 0.3):
            self.assertIsNone(s.frame(frac)["chequered"])
        s.extra["player_finished"] = True                       # the cool-down, the same lap count
        done = s.frame(0.4)
        self.assertTrue(done["player"]["finished"])
        self.assertIsNone(done["chequered"])

    def test_arriving_under_the_flag_and_seeing_the_player_cross_does_count(self):
        leader = other_car(1, 13, 0.1)
        s = Stint(engineer(), first_lap=12, race_s=0.0, place=2, others=[leader], extra={"player_finished": False, "session": 10})
        s.finished = True
        s.part(0.9, start=0.5)
        self.assertIsNone(s.state["chequered"])
        s.lap(start=0.9)
        s.extra["player_finished"] = True                       # the game says so as the car crosses
        self.assertIsNotNone(s.line()["chequered"])

    def test_between_sessions_the_finish_is_still_offered_then_lapses(self):
        s, clock = race()
        take_flag(s)
        s.lap(start=0.5)
        cid = s.line()["chequered"]["id"]
        from race_engineer.model import Snapshot
        empty = Snapshot(elapsed_s=s.et + 1, time_left_s=0.0, flag="finish", yellow_sectors=[False] * 3, cars=[],
                         player_id=1, fuel_l=50.0, fuel_capacity_l=100.0, energy_pct=None, track_name="Test Ring",
                         track_length_m=5000.0, finished=True, tyre_tread_pct=[90.0] * 4, extra={"session": 10})
        waiting = s.eng.update(empty)
        self.assertIn("waiting", waiting)
        self.assertEqual(waiting["chequered"]["id"], cid)
        clock.t += CHEQUERED_SHOW_S + 1.0
        self.assertIsNone(s.eng.update(empty)["chequered"])

    def test_each_finish_has_its_own_id_and_a_new_session_starts_with_none(self):
        ids = []
        for start in (1_800_000_000.0, 1_800_000_900.0):
            clock = Clock(start)
            s = Stint(engineer(clock), extra={"player_finished": False, "session": 10})
            s.lap()
            s.part(0.5)
            self.assertIsNone(s.state["chequered"])             # a new session's engineer: nothing
            take_flag(s)
            s.lap(start=0.5)
            ids.append(s.line()["chequered"]["id"])
        self.assertNotEqual(ids[0], ids[1])

    def test_the_demo_race_ends_with_the_flag(self):
        clock = Clock()
        sim, eng = Simulator(race_minutes=4, seed=3), engineer(clock)
        states = []
        while not sim.finished:
            sim.step(0.5)
            states.append(eng.update(sim.snapshot()))
        self.assertTrue(all(st["chequered"] is None for st in states[:-1]))
        end = states[-1]
        self.assertTrue(end["player"]["finished"])
        self.assertEqual(end["session"]["kind"], "Race")
        cid = end["chequered"]["id"]
        clock.t += 2.0
        self.assertEqual(eng.update(sim.snapshot())["chequered"]["id"], cid)
        # The demo starts again (App.restart): a new session, a new engineer, no flag until its own finish.
        sim2, eng2 = Simulator(race_minutes=4, seed=3), engineer(clock)
        sim2.step(0.5)
        self.assertIsNone(eng2.update(sim2.snapshot())["chequered"])

    def test_a_practice_in_the_simulator_has_none(self):
        sim, eng = Simulator(race_minutes=3, seed=3, session=1), engineer()
        while not sim.finished:
            sim.step(0.5)
            state = eng.update(sim.snapshot())
        self.assertTrue(state["player"]["finished"])
        self.assertIsNone(state["chequered"])

    def test_the_wall_clock_is_the_real_one_by_default(self):
        self.assertIs(Engineer(log_dir=None)._wall, engmod.time.time)


class ByteRangeTests(unittest.TestCase):
    def test_ranges(self):
        cases = {None: None, "bytes=0-1": (0, 1), "bytes=0-": (0, 99), "bytes=10-19": (10, 19),
                 "bytes=90-500": (90, 99), "bytes=-10": (90, 99), "bytes=-500": (0, 99), "bytes=99-99": (99, 99),
                 " bytes=5-6 ": (5, 6),
                 # The unit in any case (HTTP says it is not case-sensitive), spaces round "=" and "-".
                 "BYTES=0-1": (0, 1), "Bytes=10-19": (10, 19), "bytes= 0-1": (0, 1), "bytes =0-1": (0, 1),
                 "bytes=0 - 1": (0, 1), "bytes=\t-10": (90, 99), "ByTeS = 5 -": (5, 99),
                 # Not answered (416): past the end, backwards, empty, several, another unit, words.
                 "bytes=100-": False, "bytes=100-200": False, "bytes=5-4": False, "bytes=-0": False,
                 "bytes=-": False, "bytes=0-1,5-6": False, "items=0-1": False, "bytes=a-b": False, "": False,
                 "bytes=1e3-": False, "bytes=+1-2": False, "BYTES=100-": False, "bytes:0-1": False,
                 "bytes=\u0661-\u0662": False}                 # digits of another script: not 0-9
        for header, want in cases.items():
            with self.subTest(header=header):
                self.assertEqual(byte_range(header, 100), want)
        self.assertIs(byte_range("bytes=0-", 0), False)        # an empty file has no bytes to give


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.app = App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None, use_claude=False,
                       strategist=Strategist(enabled=False), voice=False)
        self.app.speaker = QuietSpeaker()
        self.port = free_port()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), make_handler(self.app))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def request(self, method, path, host=None, headers=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        conn.request(method, path, body=body, headers={"Host": host or f"127.0.0.1:{self.port}", **(headers or {})})
        resp = conn.getresponse()
        return resp.status, resp.read(), resp.headers

    def assert_safe(self, headers, what):
        for name, value in SAFETY.items():
            self.assertEqual(headers.get_all(name), [value], (what, name))

    def test_the_whole_file(self):
        for path, file, ctype in (("/chequered-flag.mp4", VIDEO, "video/mp4"),
                                  ("/chequered-flag.jpg", STILL, "image/jpeg")):
            with self.subTest(path=path):
                status, body, h = self.request("GET", path)
                self.assertEqual(status, 200)
                self.assertEqual(body, file.read_bytes())
                self.assertEqual(h["Content-Type"], ctype)
                self.assertEqual(h["Content-Length"], str(file.stat().st_size))
                self.assertEqual(h["Accept-Ranges"], "bytes")
                self.assertEqual(h["Cache-Control"], "no-store")       # never an old file after an update
                self.assertIsNone(h["Content-Range"])
                self.assert_safe(h, path)
        self.assertEqual(server.MEDIA, {"/chequered-flag.mp4": ("chequered-flag.mp4", "video/mp4"),
                                        "/chequered-flag.jpg": ("chequered-flag.jpg", "image/jpeg")})

    def raw(self, request):
        """Everything the server sends back for `request`, read off the socket until it closes
        (http.client never reads a body for HEAD, so it cannot see one sent by mistake)."""
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sock:
            sock.sendall(request.encode("ascii"))
            got = b""
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    return got
                got += chunk

    def test_head(self):
        status, body, h = self.request("HEAD", "/chequered-flag.mp4")
        self.assertEqual((status, body), (200, b""))
        self.assertEqual(h["Content-Length"], str(VIDEO.stat().st_size))
        self.assertEqual((h["Content-Type"], h["Accept-Ranges"]), ("video/mp4", "bytes"))
        self.assert_safe(h, "HEAD")
        status, body, h = self.request("HEAD", "/chequered-flag.mp4", headers={"Range": "bytes=0-99"})
        self.assertEqual((status, body, h["Content-Length"]), (206, b"", "100"))
        # Headers only on the wire: nothing at all after the blank line that ends them.
        for path in ("/chequered-flag.mp4", "/chequered-flag.jpg"):
            for extra in ("", "Range: bytes=0-99\r\n"):
                with self.subTest(path=path, extra=extra):
                    got = self.raw(f"HEAD {path} HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n{extra}Connection: close\r\n\r\n")
                    head, sep, rest = got.partition(b"\r\n\r\n")
                    self.assertEqual(sep, b"\r\n\r\n")
                    self.assertRegex(head.split(b"\r\n")[0], rb"^HTTP/1\.[01] 20[06] ")
                    self.assertEqual(rest, b"")
        # The same request as a GET does send the bytes (the check above can see a body).
        got = self.raw(f"GET /chequered-flag.mp4 HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nRange: bytes=0-99\r\n"
                       "Connection: close\r\n\r\n")
        self.assertEqual(got.partition(b"\r\n\r\n")[2], VIDEO.read_bytes()[:100])
        # Anything else as before: HEAD is not taken there.
        for path in ("/", "/api/state", "/tabs.js", "/nothing"):
            with self.subTest(path=path):
                status, _, h = self.request("HEAD", path)
                self.assertEqual(status, 501)
                self.assert_safe(h, path)

    def test_byte_ranges(self):
        data, size = VIDEO.read_bytes(), VIDEO.stat().st_size
        for rng, first, last in (("bytes=0-1", 0, 1), ("bytes=0-", 0, size - 1), ("bytes=1000-1999", 1000, 1999),
                                 ("bytes=-500", size - 500, size - 1), (f"bytes={size - 10}-{size + 99}", size - 10, size - 1),
                                 ("BYTES=0-1", 0, 1), ("Bytes= 2 - 5", 2, 5)):
            with self.subTest(rng=rng):
                status, body, h = self.request("GET", "/chequered-flag.mp4", headers={"Range": rng})
                self.assertEqual(status, 206)
                self.assertEqual(body, data[first:last + 1])
                self.assertEqual(h["Content-Range"], f"bytes {first}-{last}/{size}")
                self.assertEqual(h["Content-Length"], str(last - first + 1))
                self.assertEqual((h["Content-Type"], h["Cache-Control"]), ("video/mp4", "no-store"))
                self.assert_safe(h, rng)

    def test_a_bad_range_is_416(self):
        size = VIDEO.stat().st_size
        for rng in (f"bytes={size}-", "bytes=10-5", "bytes=0-1,4-5", "items=0-1", "bytes=x-"):
            with self.subTest(rng=rng):
                status, body, h = self.request("GET", "/chequered-flag.mp4", headers={"Range": rng})
                self.assertEqual((status, body), (416, b""))
                self.assertEqual(h["Content-Range"], f"bytes */{size}")
                self.assert_safe(h, rng)

    def test_get_and_head_only(self):
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            with self.subTest(method=method):
                status, _, h = self.request(method, "/chequered-flag.mp4", body=b"{}",
                                            headers={"Content-Type": "application/json"})
                self.assertEqual(status, 405)
                self.assertEqual(h["Allow"], "GET, HEAD")
                self.assert_safe(h, method)

    def test_the_host_rules_hold(self):
        for method in ("GET", "HEAD"):
            with self.subTest(method=method):
                status, _, h = self.request(method, "/chequered-flag.mp4", host=f"rebind.example:{self.port}")
                self.assertEqual(status, 403)
                self.assert_safe(h, method)

    def test_nothing_else_from_the_folder(self):
        for path in ("/chequered-flag.MP4", "/web/chequered-flag.mp4", "/chequered-flag.mp4/", "/../chequered-flag.mp4",
                     "/chequered-flag.webm", "/chequered-flag.png"):
            with self.subTest(path=path):
                self.assertEqual(self.request("GET", path)[0], 404)


class PageTests(unittest.TestCase):
    PAGES = ("index.html", "pit.html")

    def page(self, name):
        return (WEB / name).read_text(encoding="utf-8")

    def test_the_overlay_and_its_video(self):
        for name in self.PAGES:
            with self.subTest(name):
                page = self.page(name)
                tag = re.search(r'<div id="chequered" hidden><video id="chequered-video"([^>]*)></video></div>', page)
                self.assertIsNotNone(tag)
                attrs = tag.group(1)
                for word in ("muted", "playsinline", 'preload="none"'):
                    self.assertIn(word, attrs)
                for word in ("loop", "controls", "autoplay", "src="):    # played from the script, once
                    self.assertNotIn(word, attrs)
                # No poster in the tag: the still would be fetched on every page load and tab change,
                # long before any finish. The script sets it at a finish (test_the_script).
                self.assertNotIn("poster", attrs)
                self.assertEqual(page.count("/chequered-flag.jpg"), 1)
                # Outside everything that is scaled or scrolls: a direct child of the body, just after the
                # tabs (the tabs stay the first thing in the body, the rest of the page as it was).
                self.assertIn('</nav>\n<div id="chequered" hidden>', page)
                after = page[page.index('<div id="chequered"'):]
                after = after[after.index("</video></div>\n") + len("</video></div>\n"):]
                self.assertTrue(after.startswith('<div id="fit-slot"><div id="fit">' if name == "index.html"
                                                 else '<div class="top">'), name)
                self.assertEqual(page.count('id="chequered"'), 1)

    def test_full_screen_over_everything(self):
        tabs = (WEB / "tabs.css").read_text(encoding="utf-8")
        tab_z = max(int(z) for z in re.findall(r"z-index:(\d+)", tabs))
        for name in self.PAGES:
            with self.subTest(name):
                page = self.page(name)
                rule = re.search(r"#chequered\{([^}]*)\}", page).group(1)
                self.assertIn("position:fixed", rule)
                self.assertIn("inset:0", rule)
                z = int(re.search(r"z-index:(\d+)", rule).group(1))
                self.assertGreater(z, tab_z)
                for other in re.findall(r"z-index:(\d+)", page.replace(rule, "")):
                    self.assertGreater(z, int(other))
                self.assertIn("#chequered[hidden]{display:none}", page)
                self.assertIn("#chequered video{display:block;width:100%;height:100%;object-fit:cover}", page)

    def test_the_script(self):
        for name in self.PAGES:
            with self.subTest(name):
                page = self.page(name)
                fn = page[page.index("function drawChequered(s)"):]
                fn = fn[:fn.index("\n}\n")]
                # Keyed on the finish's id; not while the data has stopped or between sessions.
                self.assertIn("if (!c || c.id == null || s.error || s.waiting || String(c.id) === flagSeen) return;", fn)
                self.assertIn("sessionStorage.setItem('chequered-seen', flagSeen)", fn)
                # Muted, once, from the start (a new src each time), shown only once it really plays.
                self.assertIn("v.muted = true; v.loop = false;", fn)
                self.assertIn("v.src = '/chequered-flag.mp4';", fn)
                self.assertIn("v.poster = '/chequered-flag.jpg';", fn)
                self.assertLess(fn.index("v.poster = "), fn.index("v.play()"))
                self.assertIn(".catch(flagClose)", fn)
                self.assertLess(fn.index("v.play()"), fn.index("$('chequered').hidden = false"))
                self.assertEqual(page.count("hidden = false"), 1)
                # Gone at its end, on an error, and at once on a tap or click anywhere on it.
                self.assertIn("$('chequered-video').addEventListener('ended', flagClose);", page)
                self.assertIn("$('chequered-video').addEventListener('error', flagClose);", page)
                self.assertIn("$('chequered').addEventListener('click', e => { e.preventDefault(); e.stopPropagation(); flagClose(); });", page)
                close = page[page.index("function flagClose()"):]
                self.assertIn("box.hidden = true;", close[:close.index("}")])
                # Every poll, and never in the way of the rest of the screen.
                self.assertIn("try { drawChequered(s); } catch (e) {}", page)
                self.assertLess(page.index("const s = await (await fetch('/api/state')).json();"),
                                page.index("try { drawChequered(s); } catch (e) {}"))

    def test_the_state_carries_it(self):
        sim, eng = Simulator(race_minutes=3, seed=1), Engineer(log_dir=None)
        sim.step(0.5)
        self.assertIn("chequered", eng.update(sim.snapshot()))


if __name__ == "__main__":
    unittest.main()
