"""The race engineer's own icon (tools/make_app_icon.py): the .ico files and pictures it made, their
SVG sources, RaceEngineer.exe's build using it, the pages linking it and the server sending it.

Nothing is drawn here (that needs Edge): the files the tool wrote are read back. The server runs on
127.0.0.1, on a port from RACE_ENGINEER_TEST_PORTS."""
import importlib.util
import json
import os
import re
import socket
import struct
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import server  # noqa: E402
from race_engineer.server import App, make_handler  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402

spec = importlib.util.spec_from_file_location("make_app_icon", ROOT / "tools" / "make_app_icon.py")
icon = importlib.util.module_from_spec(spec)
spec.loader.exec_module(icon)

ICON_DIR = ROOT / "packaging" / "icon"
WEB = ROOT / "race_engineer" / "web"


def tiny_png(side: int) -> bytes:
    """A real PNG of side x side transparent pixels."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    raw = b"".join(b"\0" + b"\0\0\0\0" * side for _ in range(side))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


class IconFileTests(unittest.TestCase):
    def test_the_app_icon_has_every_size_windows_uses(self):
        entries = icon.read_ico(ICON_DIR / "app.ico")
        self.assertEqual(sorted(entries), [16, 20, 24, 32, 40, 48, 64, 256])
        self.assertEqual(tuple(sorted(entries)), icon.ICO_SIZES)
        for side, png in entries.items():
            self.assertEqual(icon.png_size(png), (side, side))
            self.assertEqual(png[25], 6, f"{side} px is not RGBA")          # transparent round the tile

    def test_the_directory_is_a_proper_ico(self):
        data = (ICON_DIR / "app.ico").read_bytes()
        self.assertEqual(struct.unpack("<HHH", data[:6]), (0, 1, len(icon.ICO_SIZES)))
        widths = []
        for i in range(len(icon.ICO_SIZES)):
            w, h, colours, reserved, planes, bits, size, offset = struct.unpack(
                "<BBBBHHII", data[6 + 16 * i:22 + 16 * i])
            widths.append(w)
            self.assertEqual((w, colours, reserved, planes, bits), (h, 0, 0, 1, 32))
            self.assertEqual(data[offset:offset + 8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(widths[-1], 0)              # 256 is stored as 0
        self.assertEqual(widths[:-1], list(icon.ICO_SIZES[:-1]))

    def test_the_web_icons_and_the_big_picture(self):
        self.assertEqual(tuple(sorted(icon.read_ico(WEB / "favicon.ico"))), icon.FAVICON_SIZES)
        self.assertEqual(icon.png_size((WEB / "favicon.png").read_bytes()), (64, 64))
        self.assertEqual(icon.png_size((ICON_DIR / "app-256.png").read_bytes()), (256, 256))
        # The same pictures as in the app's icon.
        app = icon.read_ico(ICON_DIR / "app.ico")
        self.assertEqual((WEB / "favicon.png").read_bytes(), app[64])
        self.assertEqual((ICON_DIR / "app-256.png").read_bytes(), app[256])
        for side, png in icon.read_ico(WEB / "favicon.ico").items():
            self.assertEqual(png, app[side])

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_windows_loads_it(self):
        import ctypes
        user32 = ctypes.windll.user32
        user32.LoadImageW.restype = ctypes.c_void_p
        user32.LoadImageW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_int,
                                      ctypes.c_int, ctypes.c_uint]
        user32.DestroyIcon.argtypes = [ctypes.c_void_p]
        IMAGE_ICON, LR_LOADFROMFILE = 1, 0x10
        for path in (ICON_DIR / "app.ico", WEB / "favicon.ico"):
            for side in (16, 32):
                handle = user32.LoadImageW(None, str(path), IMAGE_ICON, side, side, LR_LOADFROMFILE)
                self.assertTrue(handle, f"Windows could not load {path.name} at {side} px")
                user32.DestroyIcon(handle)

    def test_write_and_read_back(self):
        pngs = {s: tiny_png(s) for s in (16, 32, 256)}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "t.ico"
            icon.write_ico(path, pngs)
            self.assertEqual(icon.read_ico(path), pngs)
            with self.assertRaises(ValueError):          # a picture of the wrong size is refused
                icon.write_ico(path, {32: tiny_png(16)})
            path.write_bytes(b"\0\0\2\0\1\0" + b"\0" * 16)
            with self.assertRaises(ValueError):          # a cursor, not an icon
                icon.read_ico(path)


class SourceTests(unittest.TestCase):
    def test_the_svg_sources_are_the_tools_own(self):
        """The SVGs in packaging/icon are what the tool writes: change the tool, then run it."""
        files = icon.sources()
        self.assertIn("app.svg", files)
        for name, text in files.items():
            on_disk = (ICON_DIR / name).read_text(encoding="utf-8")
            self.assertEqual(on_disk.replace("\r\n", "\n"), text, f"{name}: run python tools/make_app_icon.py")
        for size in icon.SIZES:
            self.assertIn(icon.source_for(size), files)

    def test_no_text_and_only_the_pit_screens_colours(self):
        allowed = {icon.BG, icon.TEXT, icon.AMBER, icon.RIM, icon.CHEQUER, icon.GAUGE, "none"}
        for name, text in icon.sources().items():
            root = ET.fromstring(text)
            self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")
            self.assertFalse([e for e in root.iter() if e.tag.endswith("text")], name)
            colours = set(re.findall(r'(?:fill|stroke)="([^"]+)"', text))
            self.assertLessEqual(colours, allowed, name)

    def test_the_boom_never_chips_the_chequered_flag(self):
        """The boom starts inside the left cup and is drawn before it, so the cup and its flag cover
        its round cap: at 64 to 256 the cap once bit a white notch out of the flag's last square."""
        flagged = []
        for name, text in icon.sources().items():
            if f'fill="{icon.CHEQUER}"' not in text:     # only the sizes with the flag (48 and up)
                continue
            lines = text.splitlines()
            boom = next(i for i, l in enumerate(lines) if " Q" in l and f'stroke="{icon.TEXT}"' in l)
            cups = [i for i, l in enumerate(lines) if l.startswith("<rect") and f'fill="{icon.TEXT}"' in l]
            flag = [i for i, l in enumerate(lines) if f'fill="{icon.CHEQUER}"' in l]
            self.assertTrue(cups and flag, name)
            self.assertLess(boom, min(cups + flag), f"{name}: the boom is drawn over the cup")
            flagged.append(name)
        self.assertEqual(sorted(flagged), ["app-48.svg", "app-64.svg", "app.svg"])
        for grid, p in [(256, icon.MASTER)] + list(icon.DRAWN.values()):
            cx_, cy_, cw, ch, _ = p["cup"]
            (bx0, by0), _q, _end, boom_w = p["boom"]
            r = boom_w / 2                               # the round cap, all of it inside the left cup
            self.assertTrue(cx_ <= bx0 - r and bx0 + r <= cx_ + cw and cy_ <= by0 - r and by0 + r <= cy_ + ch,
                            f"the {grid} grid's boom starts outside the cup")

    def test_the_pixel_sizes_are_square_grids(self):
        self.assertEqual(sorted(icon.PIXELS), [16, 20, 24])
        for side, grid in icon.PIXELS.items():
            self.assertEqual(len(grid), side)
            for row in grid:
                self.assertEqual(len(row), side)
                self.assertLessEqual(set(row), set(".#a"))
            # A dark edge all round: nothing white or amber touches the tile's edge.
            self.assertEqual(set(grid[0] + grid[-1] + "".join(r[0] + r[-1] for r in grid)), {"."})


class WiringTests(unittest.TestCase):
    def test_the_exe_is_built_with_the_icon(self):
        build = (ROOT / "packaging" / "build.ps1").read_text(encoding="utf-8")
        self.assertIn('$icon = Join-Path $root "packaging\\icon\\app.ico"', build)
        start = build.index(" run.py --name RaceEngineer ")
        call = build[start:build.index("if ($LASTEXITCODE", start)]
        self.assertIn("--icon $icon", call)

    def test_every_page_links_the_icon(self):
        for page in ("index.html", "pit.html", "review.html", "stops.html"):
            text = (WEB / page).read_text(encoding="utf-8")
            head = text[:text.index("</head>")]
            self.assertIn('<link rel="icon" href="/favicon.ico">', head, page)

    def test_the_build_packs_the_web_folder_with_the_icons(self):
        build = (ROOT / "packaging" / "build.ps1").read_text(encoding="utf-8")
        self.assertIn(r'--add-data "$src\race_engineer\web;race_engineer\web"', build)
        self.assertTrue((WEB / "favicon.ico").is_file())


def free_test_port() -> int | None:
    first, _, last = os.environ.get("RACE_ENGINEER_TEST_PORTS", "8780-8789").partition("-")
    for p in range(int(first), int(last or first) + 1):
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", p))
            except OSError:
                continue
        return p
    return None


class ServerTests(unittest.TestCase):
    def setUp(self):
        port = free_test_port()
        if port is None:
            self.skipTest("no free test port")
        app = App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None, use_claude=False)
        httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.base = f"http://127.0.0.1:{port}"

    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=10) as r:
            return r.status, r.headers.get("Content-Type"), r.read()

    def test_the_favicons_are_sent(self):
        status, ctype, body = self.get("/favicon.ico")
        self.assertEqual((status, ctype), (200, "image/x-icon"))
        self.assertEqual(body, (WEB / "favicon.ico").read_bytes())
        status, ctype, body = self.get("/favicon.png")
        self.assertEqual((status, ctype), (200, "image/png"))
        self.assertEqual(body, (WEB / "favicon.png").read_bytes())
        self.assertEqual(server.ICONS["/favicon.ico"], ("favicon.ico", "image/x-icon"))

    def test_nothing_else_from_the_folder(self):
        for path in ("/favicon.gif", "/web/favicon.ico", "/../packaging/icon/app.ico", "/app.ico"):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.get(path)
            self.assertEqual(caught.exception.code, 404, path)
            self.assertEqual(json.loads(caught.exception.read()), {"error": "not found"})


if __name__ == "__main__":
    unittest.main()
