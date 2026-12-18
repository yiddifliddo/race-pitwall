"""Make the race engineer's own icon: a radio headset with a boom mic and an amber "((o))" signal,
white on the pit screen's dark tile.

Writes the SVG sources to packaging/icon/ (app.svg, the 256 master, and one drawn for each small
size on its own pixel grid), then, with Microsoft Edge in headless mode (every Windows 10 and 11 PC
has it), draws each size to a PNG and packs them:

    packaging/icon/app.ico        16, 20, 24, 32, 40, 48, 64 and 256: RaceEngineer.exe's icon
    packaging/icon/app-256.png    the 256 master as a picture
    race_engineer/web/favicon.ico 16, 20, 24, 32, 48 and 64: the start window and the pages' tab
    race_engineer/web/favicon.png 64: the pages' tab icon

    python tools/make_app_icon.py                 # SVG, PNG and ICO
    python tools/make_app_icon.py --svg-only
    python tools/make_app_icon.py --sheet x.png   # and a preview sheet: every size, dark and light
    python tools/make_app_icon.py --out DIR       # a trial run: everything (and every PNG) into DIR

Each small size is drawn for its own grid so its lines land on whole pixels (Windows uses 16, 20
and 24 for the title bar at 100, 125 and 150% scaling, 24 to 48 for the taskbar, 32 to 48 for
bigger icons): the 256 master scaled down would be blurred. 16, 20 and 24 are drawn pixel by pixel. The chequered flag in the ear cups (48
and up) and the two-tone headband, a stint gauge (128 and 256), are only where they can be seen.
The ICO entries are PNG-compressed (Windows Vista and later). Colours are the pit screen's.
Standard library only.
"""
from __future__ import annotations

import argparse
import base64
import math
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ICON_DIR = ROOT / "packaging" / "icon"
WEB_DIR = ROOT / "race_engineer" / "web"

BG, TEXT, AMBER = "#0d0f12", "#e9ecf0", "#fbb315"
RIM = "#3a414c"        # the tile's edge: light enough to show on a dark taskbar (#202020)
CHEQUER = "#3a414c"    # the flag's dark squares
GAUGE = "#4b5462"      # the headband's last third, as a stint gauge running down

SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)     # every PNG drawn
ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 256)       # packaging/icon/app.ico
FAVICON_SIZES = (16, 20, 24, 32, 48, 64)            # race_engineer/web/favicon.ico
FAVICON_PNG = 64                                     # race_engineer/web/favicon.png


# -- the drawn sizes (32 and up): one function, each size with its own numbers ---------------------

def headset(n: int, p: dict) -> str:
    """The icon on an n x n grid. p: the tile (inset, rx, rim), the cups, the band, the mic, the signal."""
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{n}" height="{n}" viewBox="0 0 {n} {n}">']
    t, rx = p["tile"], p["rx"]
    out.append(f'<rect x="{t}" y="{t}" width="{n - 2 * t}" height="{n - 2 * t}" rx="{rx}" fill="{BG}"/>')
    if p.get("rim"):
        w = p["rim"]
        out.append(f'<rect x="{t + w / 2:g}" y="{t + w / 2:g}" width="{n - 2 * t - w:g}" height="{n - 2 * t - w:g}" '
                   f'rx="{rx - w / 2:g}" fill="none" stroke="{RIM}" stroke-width="{w}"/>')
    cx_, cy_, cw, ch, cr = p["cup"]                  # the left cup; the right one is its mirror
    bw, top = p["band"]
    xl = cx_ + cw / 2
    xr = n - xl
    r = (xr - xl) / 2
    cy = top + bw / 2 + r                            # the band's centre: its outer edge touches `top`
    leg = max(cy, cy_ + ch * 0.35)                   # the band runs down into the cup
    # the headband: left leg, the arc over the top, right leg; with the gauge, its last third dim
    if p.get("gauge"):
        a = math.radians(30)                         # 30 degrees right of the top: two thirds along
        gx, gy = n / 2 + r * math.sin(a), cy - r * math.cos(a)
        out.append(f'<path d="M{xl:g} {leg:g} L{xl:g} {cy:g} A{r:g} {r:g} 0 0 1 {gx:.2f} {gy:.2f}" fill="none" '
                   f'stroke="{TEXT}" stroke-width="{bw}"/>')
        out.append(f'<path d="M{gx:.2f} {gy:.2f} A{r:g} {r:g} 0 0 1 {xr:g} {cy:g} L{xr:g} {leg:g}" fill="none" '
                   f'stroke="{GAUGE}" stroke-width="{bw}"/>')
    else:
        out.append(f'<path d="M{xl:g} {leg:g} L{xl:g} {cy:g} A{r:g} {r:g} 0 0 1 {xr:g} {cy:g} L{xr:g} {leg:g}" '
                   f'fill="none" stroke="{TEXT}" stroke-width="{bw}"/>')
    # the boom mic: from inside the left cup round to the amber tip. Drawn before the cups, so the cup
    # and its chequered flag cover where it starts (its round cap would chip the flag's last square).
    (bx0, by0), (qx, qy), (bx1, by1), boom_w = p["boom"]
    out.append(f'<path d="M{bx0:g} {by0:g} Q{qx:g} {qy:g} {bx1:g} {by1:g}" fill="none" stroke="{TEXT}" '
               f'stroke-width="{boom_w:g}" stroke-linecap="round"/>')
    # the ear cups, in the big sizes each with a chequered flag
    for x in (cx_, n - cx_ - cw):
        out.append(f'<rect x="{x:g}" y="{cy_:g}" width="{cw:g}" height="{ch:g}" rx="{cr:g}" fill="{TEXT}"/>')
        if p.get("chequer"):
            ix, iy, cols, rows, cell_w, cell_h = p["chequer"]
            fx = x + ix
            for row in range(rows):
                for col in range(cols):
                    if (row + col) % 2 == 0:
                        out.append(f'<rect x="{fx + col * cell_w:g}" y="{cy_ + iy + row * cell_h:g}" '
                                   f'width="{cell_w:g}" height="{cell_h:g}" fill="{CHEQUER}"/>')
    # the boom's amber tip
    tx, ty, tw, th = p["tip"]
    out.append(f'<rect x="{tx:g}" y="{ty:g}" width="{tw:g}" height="{th:g}" rx="{th / 2:g}" fill="{AMBER}"/>')
    # the signal: a dot and one or two pairs of arcs
    dx, dy, dr = p["dot"]
    out.append(f'<circle cx="{dx:g}" cy="{dy:g}" r="{dr:g}" fill="{AMBER}"/>')
    span = math.radians(p.get("span", 45))
    for ar, aw in p["arcs"]:
        sx, sy = ar * math.cos(span), ar * math.sin(span)
        out.append(f'<path d="M{dx - sx:.2f} {dy - sy:.2f} A{ar:g} {ar:g} 0 0 0 {dx - sx:.2f} {dy + sy:.2f} '
                   f'M{dx + sx:.2f} {dy - sy:.2f} A{ar:g} {ar:g} 0 0 1 {dx + sx:.2f} {dy + sy:.2f}" fill="none" '
                   f'stroke="{AMBER}" stroke-width="{aw:g}" stroke-linecap="round"/>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


# The 256 master (drawn at 256 and 128): two pairs of arcs, a chequered flag in each ear cup, and
# the headband's last third dim, as a stint gauge running down.
MASTER = {"tile": 8, "rx": 52, "rim": 4,
          "cup": (22, 120, 46, 88, 17), "band": (20, 50),
          "chequer": (7, 8, 2, 4, 16, 18),
          "gauge": True,
          "boom": ((45, 200), (50, 226), (96, 226), 12), "tip": (94, 212, 48, 28),
          "dot": (128, 148, 13), "arcs": ((29, 11), (48, 11)), "span": 45}
# Each drawn size on its own grid: whole-pixel cups, band and rim, one pair of arcs. 64 is the
# master without the gauge (a quarter of 256, so its lines still land on whole pixels).
DRAWN = {
    64: (256, dict(MASTER, gauge=False)),
    48: (48, {"tile": 0, "rx": 10, "rim": 1,
              "cup": (3, 21, 10, 19, 3), "band": (4, 3),
              "chequer": (2, 3, 2, 4, 3, 3),
              "boom": ((8, 38), (9, 43), (16, 43), 2.5), "tip": (15, 40, 10, 5),
              "dot": (24, 25.5, 3.2), "arcs": ((8, 3),), "span": 48}),
    40: (40, {"tile": 0, "rx": 8, "rim": 1,
              "cup": (2, 18, 9, 16, 3), "band": (3, 2.5),
              "boom": ((6.5, 32), (7.5, 36), (13, 36), 2), "tip": (12, 33, 9, 5),
              "dot": (20, 21.5, 2.7), "arcs": ((6.6, 2.6),), "span": 48}),
    32: (32, {"tile": 0, "rx": 7, "rim": 1,
              "cup": (2, 14, 7, 13, 2), "band": (3, 2),
              "boom": ((5.5, 25.5), (6, 29), (11, 29), 2), "tip": (10, 26, 7, 4),
              "dot": (16, 17, 2.2), "arcs": ((5.1, 2.1),), "span": 48}),
}


# -- the pixel sizes (16, 20 and 24): drawn pixel by pixel -----------------------------------------
# '#' white, 'a' amber, '.' the dark tile. The band is a rounded arc with a dark gap above each cup,
# the cups have rounded corners, the signal is a dot and one pair of arcs clear of everything, and
# the boom runs out of the left cup to an amber tip below it.

PIXELS = {
    16: [
        "................",  # 0
        "......####......",  # 1
        "....##....##....",  # 2
        "...#........#...",  # 3
        "..#..........#..",  # 4
        "..#..a....a..#..",  # 5
        "..#.a..aa..a.#..",  # 6
        "....a..aa..a....",  # 7
        "..##.a....a.##..",  # 8
        ".###........###.",  # 9
        ".###........###.",  # 10
        ".###........###.",  # 11
        "..##........##..",  # 12
        "..#...aaa.......",  # 13
        "...###aaa.......",  # 14
        "................",  # 15
    ],
    20: [
        "....................",  # 0
        "....................",  # 1
        ".......######.......",  # 2
        ".....##......##.....",  # 3
        "....#..........#....",  # 4
        "...#............#...",  # 5
        "...#...a....a...#...",  # 6
        "..#...a......a...#..",  # 7
        "..#..a...aa...a..#..",  # 8
        "..#..a...aa...a..#..",  # 9
        "......a......a......",  # 10
        "..###..a....a..###..",  # 11
        ".####..........####.",  # 12
        ".####..........####.",  # 13
        ".####..........####.",  # 14
        ".####..........####.",  # 15
        "..###..........###..",  # 16
        "...#...aaaa.........",  # 17
        "....###aaaa.........",  # 18
        "....................",  # 19
    ],
    24: [
        "........................",  # 0
        "........................",  # 1
        "........########........",  # 2
        "......############......",  # 3
        ".....###........###.....",  # 4
        "....##............##....",  # 5
        "...##..............##...",  # 6
        "...##..............##...",  # 7
        "..##....a......a....##..",  # 8
        "..##...a...aa...a...##..",  # 9
        "..##..a...aaaa...a..##..",  # 10
        "......a...aaaa...a......",  # 11
        "..####.a...aa...a.####..",  # 12
        ".#####..a......a..#####.",  # 13
        ".#####............#####.",  # 14
        ".#####............#####.",  # 15
        ".#####............#####.",  # 16
        ".#####............#####.",  # 17
        ".#####............#####.",  # 18
        "..####............####..",  # 19
        "...#....aaaa............",  # 20
        "...#####aaaaa...........",  # 21
        ".........aaa............",  # 22
        "........................",  # 23
    ],
}


def pixels(n: int, grid: list[str]) -> str:
    rx = {16: 3, 20: 4, 24: 5}.get(n, max(2, n // 6))
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{n}" height="{n}" viewBox="0 0 {n} {n}">',
           f'<rect width="{n}" height="{n}" rx="{rx}" fill="{BG}"/>', '<g shape-rendering="crispEdges">']
    for y, row in enumerate(grid):
        x = 0
        while x < len(row):
            ch = row[x]
            if ch in "#a":
                x0 = x
                while x < len(row) and row[x] == ch:
                    x += 1
                out.append(f'<rect x="{x0}" y="{y}" width="{x - x0}" height="1" fill="{TEXT if ch == "#" else AMBER}"/>')
            else:
                x += 1
    out += ["</g>", "</svg>"]
    return "\n".join(out) + "\n"


def sources() -> dict[str, str]:
    """Every SVG source by file name: app.svg (the master) and app-<n>.svg for each drawn size."""
    files = {"app.svg": headset(256, MASTER)}
    for n, (grid, p) in DRAWN.items():
        files[f"app-{n}.svg"] = headset(grid, p)
    for n, grid in PIXELS.items():
        files[f"app-{n}.svg"] = pixels(n, grid)
    return files


def source_for(size: int) -> str:
    """Which SVG draws a size: its own when it has one, else the master (128, 256)."""
    return f"app-{size}.svg" if size in DRAWN or size in PIXELS else "app.svg"


# -- ICO files: written and read by hand -----------------------------------------------------------

def png_size(data: bytes) -> tuple[int, int]:
    """A PNG's width and height, from its IHDR chunk."""
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ValueError("not a PNG")
    return struct.unpack(">II", data[16:24])


def write_ico(path: Path, pngs: dict[int, bytes]) -> None:
    """A multi-size .ico with PNG-compressed entries: ICONDIR, one ICONDIRENTRY per size (256 is
    stored as 0), then the PNGs, smallest first."""
    sizes = sorted(pngs)
    offset = 6 + 16 * len(sizes)
    head = struct.pack("<HHH", 0, 1, len(sizes))
    entries, blobs = b"", b""
    for s in sizes:
        data = pngs[s]
        if png_size(data) != (s, s):
            raise ValueError(f"the {s} px picture is {png_size(data)}")
        b = 0 if s >= 256 else s
        entries += struct.pack("<BBBBHHII", b, b, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
        blobs += data
    Path(path).write_bytes(head + entries + blobs)


def read_ico(path: Path) -> dict[int, bytes]:
    """{size: PNG bytes} from an .ico written by write_ico (PNG entries only)."""
    data = Path(path).read_bytes()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    if reserved != 0 or kind != 1 or count == 0:
        raise ValueError("not an icon file")
    out = {}
    for i in range(count):
        w, h, _colours, _res, planes, bits, size, offset = struct.unpack("<BBBBHHII", data[6 + 16 * i:22 + 16 * i])
        blob = data[offset:offset + size]
        if len(blob) != size:
            raise ValueError("an entry runs past the end of the file")
        side = w or 256
        if (w or 256) != (h or 256) or png_size(blob) != (side, side):
            raise ValueError(f"entry {i} is not a {side} px square PNG")
        out[side] = blob
    return out


# -- drawing with Edge -----------------------------------------------------------------------------

def find_edge() -> str | None:
    for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        if Path(p).exists():
            return p
    return shutil.which("msedge")


def shoot(edge: str, html: str, png: Path, w: int, h: int) -> None:
    """One headless Edge screenshot of a page, transparent where the page is, with a throwaway profile."""
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "page.html"
        page.write_text(html, encoding="utf-8")
        subprocess.run([edge, "--headless", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={tmp}",
                        "--no-first-run", "--disable-extensions", "--disable-background-networking",
                        "--disable-component-update", "--mute-audio", "--default-background-color=00000000",
                        f"--window-size={w},{h}", "--force-device-scale-factor=1",
                        f"--screenshot={png}", page.as_uri()],
                       check=True, capture_output=True, timeout=60)


def data_uri(svg: str) -> str:
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")


def render(edge: str, svg: str, size: int, png: Path) -> bytes:
    shoot(edge, '<!DOCTYPE html><html><head><style>html,body{margin:0;padding:0;background:transparent;'
                'overflow:hidden}img{display:block}</style></head><body>'
                f'<img src="{data_uri(svg)}" width="{size}" height="{size}"></body></html>', png, size, size)
    data = png.read_bytes()
    if png_size(data) != (size, size):
        raise RuntimeError(f"Edge drew the {size} px icon at {png_size(data)}")
    return data


def sheet(edge: str, pngs: dict[int, bytes], dest: Path) -> None:
    """Every size at 1x, and the small ones enlarged (pixelated), on a dark and a light taskbar colour."""
    def img(s: int, scale: int = 1) -> str:
        uri = "data:image/png;base64," + base64.b64encode(pngs[s]).decode("ascii")
        return (f'<div class="c"><img src="{uri}" width="{s * scale}" height="{s * scale}">'
                f'<span>{s}{f" x{scale}" if scale > 1 else ""}</span></div>')

    def panel(bg: str, fg: str) -> str:
        return (f'<div class="p" style="background:{bg};color:{fg}"><div class="r">'
                + "".join(img(s) for s in sorted(pngs, reverse=True)) + '</div><div class="r">'
                + "".join(img(s, 6 if s <= 24 else 4 if s <= 40 else 3) for s in (48, 40, 32, 24, 20, 16))
                + "</div></div>")
    html = ('<!DOCTYPE html><html><head><style>html,body{margin:0;font-family:Bahnschrift,Segoe UI,sans-serif}'
            '.p{padding:12px 16px}.r{display:flex;align-items:flex-end;gap:18px;margin-bottom:10px}'
            '.c{display:flex;flex-direction:column;align-items:center;gap:4px}.c span{font-size:11px;opacity:.7}'
            'img{display:block;image-rendering:pixelated}</style></head><body>'
            + panel("#202020", "#e0e0e0") + panel("#f3f3f3", "#303030") + "</body></html>")
    shoot(edge, html, dest, 1100, 860)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--svg-only", action="store_true", help="write the SVG sources only")
    ap.add_argument("--out", type=Path, help="write everything into this folder instead (a trial run)")
    ap.add_argument("--sheet", type=Path, help="also draw a preview sheet of every size to this PNG")
    args = ap.parse_args(argv)
    icon_dir = args.out or ICON_DIR
    web_dir = args.out or WEB_DIR
    icon_dir.mkdir(parents=True, exist_ok=True)
    files = sources()
    for name, text in files.items():
        (icon_dir / name).write_text(text, encoding="utf-8")
    if args.svg_only:
        print(f"{len(files)} SVG sources in {icon_dir}")
        return 0
    edge = find_edge()
    if edge is None:
        print("Microsoft Edge was not found: wrote the SVG sources only.")
        return 1
    pngs = {}
    with tempfile.TemporaryDirectory() as tmp:
        for s in SIZES:
            pngs[s] = render(edge, files[source_for(s)], s, Path(tmp) / f"app-{s}.png")
        if args.out:
            for s in SIZES:
                (args.out / f"app-{s}.png").write_bytes(pngs[s])
        if args.sheet:
            sheet(edge, pngs, args.sheet)
    write_ico(icon_dir / "app.ico", {s: pngs[s] for s in ICO_SIZES})
    (icon_dir / "app-256.png").write_bytes(pngs[256])
    write_ico(web_dir / "favicon.ico", {s: pngs[s] for s in FAVICON_SIZES})
    (web_dir / "favicon.png").write_bytes(pngs[FAVICON_PNG])
    print(f"Icon: {icon_dir / 'app.ico'} ({', '.join(str(s) for s in ICO_SIZES)}), "
          f"{web_dir / 'favicon.ico'}, {web_dir / 'favicon.png'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
