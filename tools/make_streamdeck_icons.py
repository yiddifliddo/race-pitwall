"""Make the Stream Deck key icons for the plan keys (keys.py ACTIONS), one per action, and two more:
START (a System > Open key that starts the race engineer) and BERNIE (Ask Bernie).

Writes streamdeck/svg/<name>.svg (the source) and streamdeck/png/<name>.png (144 x 144, what a
Stream Deck key takes; the Stream Deck app scales it for smaller keys). The PNGs are drawn by
Microsoft Edge in headless mode, which every Windows 10 and 11 PC has; with --svg-only, or without
Edge, only the SVGs are written.

    python tools/make_streamdeck_icons.py            # SVG and PNG, every icon
    python tools/make_streamdeck_icons.py start bernie   # only these
    python tools/make_streamdeck_icons.py --svg-only

Colours are the pit screen's: amber for the plans, blue for the strategy keys, green for the
radio's reports. START and BERNIE are the app icon's headset (tools/make_app_icon.py), white with
amber, on an amber bar: START with the icon's "((o))" signal, BERNIE with an amber question mark in
its place. BERNIE's PNG is copied to race_engineer/web/bernie.png too: the ASK BERNIE buttons on the
main and pit pages show it (server.py serves it as /bernie.png). Standard library only.
"""
from __future__ import annotations

import argparse
import importlib.util
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "streamdeck"
WEB_BERNIE = ROOT / "race_engineer" / "web" / "bernie.png"     # the pages' ASK BERNIE buttons
SIZE = 144

BG, TEXT, DIM = "#0d0f12", "#e9ecf0", "#2a2f38"
AMBER, BLUE, GREEN, RED = "#fbb315", "#3d9bff", "#0aac23", "#dc3c3d"
FONT = "Bahnschrift, 'Segoe UI', Arial, sans-serif"


def letter(ch: str, colour: str) -> str:
    """A big letter in a ring: the plan keys."""
    return (f'<circle cx="72" cy="56" r="38" fill="none" stroke="{colour}" stroke-width="7"/>'
            f'<text x="72" y="57" text-anchor="middle" dominant-baseline="central" font-family="{FONT}" '
            f'font-weight="700" font-size="52" fill="{colour}">{ch}</text>')


def arc(cx: float, cy: float, r: float, a0: float, a1: float) -> str:
    """An SVG path for the arc of a circle from angle a0 to a1 (degrees, clockwise from the top)."""
    def at(a):
        t = math.radians(a)
        return f"{cx + r * math.sin(t):.1f} {cy - r * math.cos(t):.1f}"
    return f"M{at(a0)} A {r} {r} 0 {1 if a1 - a0 > 180 else 0} 1 {at(a1)}"


def _app_icon():
    """tools/make_app_icon.py, for its headset (loaded by path: the tools folder is not a package)."""
    spec = importlib.util.spec_from_file_location("make_app_icon", Path(__file__).resolve().parent / "make_app_icon.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def headset(question: bool = False) -> str:
    """The app icon's headset (its 256 master, without the tile) scaled into the key above the label.
    question: an amber "?" between the ear cups instead of the "((o))" signal."""
    icon = _app_icon()
    p = dict(icon.MASTER, rim=0)
    if question:
        p.update(dot=(128, 148, 0), arcs=())
    lines = icon.headset(256, p).splitlines()
    body = "".join(line for line in lines[2:] if line != "</svg>")     # no <svg> and no tile
    if question:
        body += (f'<text x="128" y="154" text-anchor="middle" dominant-baseline="central" font-family="{FONT}" '
                 f'font-weight="700" font-size="104" fill="{AMBER}">?</text>')
    return f'<g transform="translate(13 -12) scale(0.46)">{body}</g>'


SYMBOLS = {
    # The plans: lock plan A, B or C.
    "plan_a": (AMBER, "PLAN A", letter("A", AMBER)),
    "plan_b": (AMBER, "PLAN B", letter("B", AMBER)),
    "plan_c": (AMBER, "PLAN C", letter("C", AMBER)),
    # Undercut: an arrow that dives under a car (the bar) and comes up in front of it.
    "undercut": (BLUE, "UNDERCUT",
                 f'<rect x="66" y="24" width="44" height="18" rx="5" fill="{DIM}" stroke="{TEXT}" stroke-width="3"/>'
                 f'<path d="M26 34 C 34 82, 94 86, 104 62" fill="none" stroke="{BLUE}" stroke-width="9" '
                 f'stroke-linecap="round"/>'
                 f'<path d="M92 64 L 108 52 L 114 72 Z" fill="{BLUE}"/>'),
    # Cover: a shield.
    "cover": (BLUE, "COVER",
              f'<path d="M72 18 L 108 30 L 108 56 C 108 78, 92 92, 72 100 C 52 92, 36 78, 36 56 L 36 30 Z" '
              f'fill="none" stroke="{BLUE}" stroke-width="8" stroke-linejoin="round"/>'
              f'<path d="M56 58 L 68 70 L 90 46" fill="none" stroke="{BLUE}" stroke-width="8" '
              f'stroke-linecap="round" stroke-linejoin="round"/>'),
    # Unlock: an open padlock.
    "unlock": (BLUE, "UNLOCK",
               f'<path d="M50 52 L 50 38 C 50 18, 84 16, 88 32" fill="none" stroke="{TEXT}" stroke-width="8" '
               f'stroke-linecap="round"/>'
               f'<rect x="38" y="52" width="68" height="46" rx="8" fill="{BLUE}"/>'
               f'<circle cx="72" cy="72" r="6" fill="{BG}"/><rect x="69" y="74" width="6" height="12" rx="2" fill="{BG}"/>'),
    # Read the plans out: A, B, C as a list.
    "plans": (GREEN, "READ PLANS",
              "".join(f'<text x="34" y="{y}" text-anchor="middle" dominant-baseline="central" font-family="{FONT}" '
                      f'font-weight="700" font-size="24" fill="{AMBER}">{c}</text>'
                      f'<rect x="52" y="{y - 4}" width="{w}" height="8" rx="4" fill="{TEXT}"/>'
                      for c, y, w in (("A", 30, 62), ("B", 58, 50), ("C", 86, 56)))),
    # Say the last call again: two arrows round in a circle.
    "repeat": (GREEN, "REPEAT",
               f'<path d="M40 60 A 32 32 0 0 1 96 38" fill="none" stroke="{GREEN}" stroke-width="9" stroke-linecap="round"/>'
               f'<path d="M86 24 L 108 36 L 88 52 Z" fill="{GREEN}"/>'
               f'<path d="M104 60 A 32 32 0 0 1 48 82" fill="none" stroke="{GREEN}" stroke-width="9" stroke-linecap="round"/>'
               f'<path d="M58 96 L 36 84 L 56 68 Z" fill="{GREEN}"/>'),
    # Voice on or off: a speaker with sound waves.
    "voice": (GREEN, "VOICE",
              f'<path d="M30 46 L 48 46 L 70 26 L 70 94 L 48 74 L 30 74 Z" fill="{TEXT}" stroke="{TEXT}" '
              f'stroke-width="4" stroke-linejoin="round"/>'
              f'<path d="M84 44 C 92 52, 92 68, 84 76" fill="none" stroke="{GREEN}" stroke-width="7" stroke-linecap="round"/>'
              f'<path d="M96 32 C 112 46, 112 74, 96 88" fill="none" stroke="{GREEN}" stroke-width="7" stroke-linecap="round"/>'),
    # Tyre report: a tyre with tread blocks.
    "tyres": (GREEN, "TYRES",
              f'<circle cx="72" cy="60" r="38" fill="{DIM}" stroke="{TEXT}" stroke-width="8"/>'
              f'<circle cx="72" cy="60" r="16" fill="none" stroke="{GREEN}" stroke-width="7"/>'
              + "".join(f'<rect x="69" y="16" width="6" height="12" rx="2" fill="{BG}" transform="rotate({a} 72 60)"/>'
                        for a in range(0, 360, 30))),
    # Track and air temperatures: a thermometer.
    "temps": (GREEN, "TEMPS",
              f'<rect x="60" y="16" width="24" height="64" rx="12" fill="none" stroke="{TEXT}" stroke-width="6"/>'
              f'<circle cx="72" cy="86" r="18" fill="{RED}" stroke="{TEXT}" stroke-width="6"/>'
              f'<rect x="67" y="40" width="10" height="44" rx="5" fill="{RED}"/>'
              + "".join(f'<rect x="90" y="{y}" width="14" height="5" rx="2" fill="{TEXT}"/>' for y in (26, 40, 54))),
    # Gaps now: the car in the middle, driving right; the gap behind (left) and ahead (right).
    "gaps": (GREEN, "GAPS",
             f'<path d="M90 52 L 56 38 L 64 52 L 56 66 Z" fill="{TEXT}"/>'
             f'<rect x="16" y="28" width="7" height="48" rx="3" fill="{GREEN}"/>'
             f'<rect x="121" y="28" width="7" height="48" rx="3" fill="{GREEN}"/>'
             f'<path d="M48 52 L 26 52" stroke="{GREEN}" stroke-width="7" stroke-linecap="round"/>'
             f'<path d="M32 42 L 24 52 L 32 62" fill="none" stroke="{GREEN}" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/>'
             f'<path d="M96 52 L 118 52" stroke="{GREEN}" stroke-width="7" stroke-linecap="round"/>'
             f'<path d="M112 42 L 120 52 L 112 62" fill="none" stroke="{GREEN}" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/>'),
    # Pace: a stopwatch, its hand in green.
    "pace": (GREEN, "PACE",
             f'<rect x="64" y="12" width="16" height="9" rx="3" fill="{TEXT}"/>'
             f'<rect x="69" y="19" width="6" height="8" fill="{TEXT}"/>'
             f'<rect x="100" y="26" width="9" height="12" rx="3" fill="{TEXT}" transform="rotate(45 104 32)"/>'
             f'<circle cx="72" cy="62" r="35" fill="{DIM}" stroke="{TEXT}" stroke-width="7"/>'
             + "".join(f'<rect x="70" y="32" width="4" height="8" rx="2" fill="{TEXT}" transform="rotate({a} 72 62)"/>'
                       for a in range(0, 360, 90))
             + f'<path d="M72 62 L 92 44" stroke="{GREEN}" stroke-width="7" stroke-linecap="round"/>'
             f'<circle cx="72" cy="62" r="6" fill="{GREEN}"/>'),
    # Sector times: a lap in three parts, split at the sector lines, numbered 1 to 3.
    "sectors": (GREEN, "SECTORS",
                "".join(f'<path d="{arc(72, 58, 36, a + 9, a + 111)}" fill="none" stroke="{c}" stroke-width="10" '
                        f'stroke-linecap="round"/>' for a, c in ((0, GREEN), (120, TEXT), (240, GREEN)))
                + "".join(f'<rect x="70" y="10" width="4" height="22" rx="2" fill="{AMBER}" '
                          f'transform="rotate({a} 72 58)"/>' for a in (0, 120, 240))
                + "".join(f'<text x="{72 + 19 * math.sin(math.radians(a + 60)):.1f}" '
                          f'y="{58 - 19 * math.cos(math.radians(a + 60)):.1f}" text-anchor="middle" '
                          f'dominant-baseline="central" font-family="{FONT}" font-weight="700" font-size="18" '
                          f'fill="{TEXT}">{n}</text>' for n, a in ((1, 0), (2, 120), (3, 240)))),
    # Consistency: lap after lap inside a narrow band.
    "consistency": (GREEN, "CONSISTENCY",
                    f'<rect x="14" y="42" width="116" height="30" rx="15" fill="{DIM}"/>'
                    f'<path d="M24 42 L 120 42 M 24 72 L 120 72" stroke="{TEXT}" stroke-width="4" stroke-linecap="round"/>'
                    + "".join(f'<circle cx="{x}" cy="{y}" r="7" fill="{GREEN}"/>'
                              for x, y in ((30, 58), (51, 55), (72, 59), (93, 56), (114, 57)))),
    # Track limits now: the black-and-white diagonal flag (split corner to corner) on a short pole,
    # edged in white so its black half shows on the dark key. Green: a report the radio says, as the
    # gaps, pace and the rest are.
    "limits": (GREEN, "LIMITS",
               f'<rect x="30" y="14" width="8" height="88" rx="3" fill="{TEXT}"/>'
               f'<rect x="22" y="98" width="24" height="7" rx="3" fill="{TEXT}"/>'
               f'<path d="M40 20 L 116 20 L 116 70 Z" fill="#ffffff"/>'
               f'<path d="M40 20 L 40 70 L 116 70 Z" fill="#000000"/>'
               f'<rect x="40" y="20" width="76" height="50" fill="none" stroke="{TEXT}" stroke-width="4" '
               f'stroke-linejoin="round"/>'),
}
# START: a System > Open key that starts the race engineer (the app icon's headset).
SYMBOLS["start"] = (AMBER, "START", headset())
# BERNIE: Ask Bernie, the headset with a question.
SYMBOLS["bernie"] = (AMBER, "BERNIE", headset(question=True))
# Voice off, for a Stream Deck key with two states (on and off).
SYMBOLS["voice_off"] = (RED, "VOICE OFF",
                        f'<path d="M30 46 L 48 46 L 70 26 L 70 94 L 48 74 L 30 74 Z" fill="{TEXT}" stroke="{TEXT}" '
                        f'stroke-width="4" stroke-linejoin="round"/>'
                        f'<path d="M86 44 L 112 76 M 112 44 L 86 76" stroke="{RED}" stroke-width="8" stroke-linecap="round"/>')


def svg(name: str) -> str:
    colour, label, body = SYMBOLS[name]
    size = 22 if len(label) <= 8 else 19 if len(label) <= 10 else 16
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{SIZE}" height="{SIZE}" viewBox="0 0 144 144">'
            f'<rect width="144" height="144" fill="{BG}"/>'
            f'<rect x="0" y="136" width="144" height="8" fill="{colour}"/>'
            f'{body}'
            f'<text x="72" y="121" text-anchor="middle" dominant-baseline="central" font-family="{FONT}" '
            f'font-weight="700" font-size="{size}" letter-spacing="1" fill="{TEXT}">{label}</text></svg>\n')


def find_edge() -> str | None:
    for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        if Path(p).exists():
            return p
    return shutil.which("msedge")


def render(edge: str, svg_path: Path, png_path: Path) -> None:
    """Draw one SVG to a 144 x 144 PNG with headless Edge (its own throwaway profile)."""
    page = (f'<!DOCTYPE html><html><head><style>html,body{{margin:0;padding:0;background:{BG};overflow:hidden}}'
            f'img{{display:block}}</style></head><body><img src="{svg_path.as_uri()}" width="{SIZE}" height="{SIZE}">'
            f'</body></html>')
    with tempfile.TemporaryDirectory() as tmp:
        html = Path(tmp) / "key.html"
        html.write_text(page, encoding="utf-8")
        subprocess.run([edge, "--headless", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={tmp}",
                        f"--window-size={SIZE},{SIZE}", "--force-device-scale-factor=1",
                        f"--screenshot={png_path}", html.as_uri()],
                       check=True, capture_output=True, timeout=60)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("names", nargs="*", help="only these icons (start bernie); default every one")
    ap.add_argument("--svg-only", action="store_true", help="write the SVGs only")
    args = ap.parse_args(argv)
    unknown = [n for n in args.names if n not in SYMBOLS]
    if unknown:
        ap.error(f"no such icon: {', '.join(unknown)} (there are {', '.join(SYMBOLS)})")
    names = args.names or list(SYMBOLS)
    (OUT / "svg").mkdir(parents=True, exist_ok=True)
    edge = None if args.svg_only else find_edge()
    if not args.svg_only and edge is None:
        print("Microsoft Edge was not found: writing the SVGs only.")
    if edge:
        (OUT / "png").mkdir(parents=True, exist_ok=True)
    for name in names:
        s = OUT / "svg" / f"{name}.svg"
        s.write_text(svg(name), encoding="utf-8")
        if edge:
            render(edge, s, OUT / "png" / f"{name}.png")
            if name == "bernie":
                shutil.copyfile(OUT / "png" / "bernie.png", WEB_BERNIE)
    print(f"{len(names)} icons in {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
