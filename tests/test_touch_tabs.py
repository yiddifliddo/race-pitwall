"""The touch tabs on every screen (web/tabs.css, web/tabs.js; plan: docs/TOUCH-TABS-PLAN.md).

The bar of four tabs (Main, Pit, Stops, Review) on every page, the same block each time; sizes a
gloved finger can hit at speed (64 CSS px tall at least, 12 px between tabs, 16 px clear below); kept
clear of the Lock and Ask Bernie buttons; what tabs.js does that can be read from the file; and the
safety headers on every answer the server gives.

A real server on 127.0.0.1 on a port from RACE_ENGINEER_TEST_PORTS (8780-8789 by default), with the
demo race, the voice off (nothing is played) and no Claude link (never the network)."""
import http.client
import os
import re
import socket
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import server  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.server import App, make_handler  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402
from race_engineer.strategist import Strategist  # noqa: E402
from race_engineer.voice import PiperVoice, Speaker  # noqa: E402

WEB = ROOT / "race_engineer" / "web"
# Page file, its address, its tab's words.
PAGES = (("index.html", "/", "Main"), ("pit.html", "/pit", "Pit"), ("stops.html", "/stops", "Stops"),
         ("review.html", "/review", "Review"))
TABS = [(path, words) for _, path, words in PAGES]
NAV_OPEN = '<nav class="tabs" aria-label="Screens">'
SAFETY = {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
          "Content-Security-Policy": "frame-ancestors 'none'"}


def read(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


def nav_of(page: str) -> str:
    start = page.index(NAV_OPEN)
    return page[start:page.index("</nav>", start) + len("</nav>")]


def no_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def rule(css: str, selector: str) -> str:
    """The declarations of the first rule whose selector is exactly `selector` (outside or inside a
    media query); '' with none."""
    m = re.search(r"(?:^|[}\s])" + re.escape(selector) + r"\{([^{}]*)\}", css)
    return m.group(1) if m else ""


def media(css: str, query_part: str) -> str:
    """The body of the first @media block whose query contains `query_part`."""
    start = css.rindex("@media", 0, css.index(query_part))
    depth, i = 0, css.index("{", start)
    if query_part not in css[start:i]:
        raise AssertionError(f"no @media query with {query_part}")
    for j in range(i, len(css)):
        depth += {"{": 1, "}": -1}.get(css[j], 0)
        if depth == 0:
            return css[i + 1:j]
    raise AssertionError("unclosed @media")


def clamp_floor(value: str) -> float:
    m = re.match(r"\s*clamp\(\s*(\d+(?:\.\d+)?)px", value)
    if not m:
        m = re.match(r"\s*(\d+(?:\.\d+)?)px", value)
    return float(m.group(1))


def decl(body: str, prop: str) -> list[str]:
    """Every value given to `prop` in a rule body, in order."""
    return [v.strip() for v in re.findall(r"(?:^|;|\s)" + re.escape(prop) + r":([^;]+)", body)]


class PageTests(unittest.TestCase):
    """The bar's markup in index, pit, stops and review."""

    @classmethod
    def setUpClass(cls):
        cls.pages = {name: read(name) for name, _, _ in PAGES}

    def test_one_bar_of_four_tabs_in_order(self):
        for name, _, _ in PAGES:
            with self.subTest(page=name):
                page = self.pages[name]
                self.assertEqual(page.count("<nav"), 1)
                self.assertEqual(page.count(NAV_OPEN), 1)
                nav = nav_of(page)
                tabs = re.findall(r'<a class="tab" href="([^"]+)"(?: aria-current="page")?>([^<]+)</a>', nav)
                self.assertEqual(tabs, TABS)
                self.assertEqual(nav.count("<a "), 4)                      # nothing else in the bar

    def test_the_current_tab_is_marked_once_on_its_own_link(self):
        for name, path, words in PAGES:
            with self.subTest(page=name):
                page = self.pages[name]
                self.assertEqual(page.count('aria-current="page"'), 1)
                self.assertIn(f'<a class="tab" href="{path}" aria-current="page">{words}</a>', nav_of(page))

    def test_the_bar_is_the_same_block_on_every_page(self):
        blocks = {nav_of(self.pages[name]).replace(' aria-current="page"', "") for name, _, _ in PAGES}
        self.assertEqual(len(blocks), 1, blocks)

    def test_the_bar_is_the_first_thing_in_the_body(self):
        for name, _, _ in PAGES:
            with self.subTest(page=name):
                page = self.pages[name]
                after = page[page.index("<body>") + len("<body>"):].lstrip()
                self.assertTrue(after.startswith(NAV_OPEN), after[:80])

    def test_the_style_and_script_are_linked_after_the_pages_own_style(self):
        for name, _, _ in PAGES:
            with self.subTest(page=name):
                page = self.pages[name]
                head = page[:page.index("</head>")]
                link = '<link rel="stylesheet" href="/tabs.css">'
                self.assertEqual(head.count(link), 1)
                self.assertGreater(head.index(link), head.rindex("</style>"))    # wins over body padding
                self.assertIn('<script src="/tabs.js" defer></script>', head)
                self.assertEqual(page.count("/tabs.js"), 1)

    def test_viewport_theme_colour_and_no_viewport_fit(self):
        for name, _, _ in PAGES:
            with self.subTest(page=name):
                page = self.pages[name]
                self.assertIn('<meta name="viewport" content="width=device-width, initial-scale=1">', page)
                self.assertNotIn("viewport-fit", page)                     # nothing under a notch
                self.assertIn('<meta name="theme-color" content="#0d0f12">', page)

    def test_the_old_links_are_gone(self):
        main, pit, review = self.pages["index.html"], self.pages["pit.html"], self.pages["review.html"]
        self.assertNotIn(">Pit screen</a>", main)
        self.assertNotIn("Review laps and tyre wear", main)
        self.assertNotIn("header a{", main)
        self.assertNotIn("Full screen", pit)
        self.assertNotIn(".top a{", pit)
        self.assertNotIn("Back to live screen", review)
        self.assertNotIn("header a{", review)
        # The only links on the three pages to another screen are the tabs.
        for name, _, _ in PAGES:
            page = self.pages[name]
            outside = page.replace(nav_of(page), "")
            for path in ("/", "/pit", "/stops", "/review"):
                self.assertNotIn(f'href="{path}"', outside, (name, path))

    def test_main_keeps_the_remote_chip_at_the_end_of_its_header(self):
        main = self.pages["index.html"]
        header = main[main.index("<header>"):main.index("</header>")]
        self.assertTrue(header.rstrip().endswith('<span id="remote" class="lbl" style="margin-left:auto"></span>'))


class RacePlanPageBarTests(unittest.TestCase):
    """The Race plan page (web/plan.html) is not a tab, like Setup: it carries the same bar with no tab
    marked as the current one, and shows the pit call on the Pit tab."""

    @classmethod
    def setUpClass(cls):
        cls.page = read("plan.html")

    def test_the_same_bar_as_the_tabs_with_none_of_them_current(self):
        self.assertEqual(self.page.count("<nav"), 1)
        nav = nav_of(self.page)
        self.assertEqual(nav, nav_of(read("setup.html")))
        self.assertEqual(nav, nav_of(read("index.html")).replace(' aria-current="page"', ""))
        self.assertNotIn("aria-current", self.page)
        self.assertEqual(re.findall(r'<a class="tab" href="([^"]+)">([^<]+)</a>', nav), TABS)
        after = self.page[self.page.index("<body>") + len("<body>"):].lstrip()
        self.assertTrue(after.startswith(NAV_OPEN), after[:80])

    def test_the_style_and_script_are_linked_after_the_pages_own_style(self):
        head = self.page[:self.page.index("</head>")]
        link = '<link rel="stylesheet" href="/tabs.css">'
        self.assertEqual(head.count(link), 1)
        self.assertGreater(head.index(link), head.rindex("</style>"))
        self.assertIn('<script src="/tabs.js" defer></script>', head)
        self.assertEqual(self.page.count("/tabs.js"), 1)
        self.assertIn('<meta name="viewport" content="width=device-width, initial-scale=1">', self.page)
        self.assertNotIn("viewport-fit", self.page)
        self.assertIn('<meta name="theme-color" content="#0d0f12">', self.page)

    def test_it_is_no_tab_of_its_own(self):
        # tabs.js knows four homes: /plan is not one, so no tab is lit on it and a tap on any tab leaves it.
        js = read("tabs.js")
        self.assertNotIn("/plan", js)
        self.assertNotIn("/plan", read("tabs.css"))
        for name, _, _ in PAGES:
            self.assertNotIn('href="/plan"', nav_of(read(name)), name)

    def test_a_box_call_shows_on_its_pit_tab(self):
        tick = self.page[self.page.index("async function tick"):self.page.index("setInterval(tick, 1000)")]
        self.assertIn("if (window.tabsCall) window.tabsCall(s);", tick)
        self.assertEqual(tick.count("window.tabsCall(s)"), 1)
        # Straight after the state arrives, before any draw that could throw.
        self.assertLess(tick.index("await fetch('/api/state'"), tick.index("window.tabsCall(s)"))
        self.assertLess(tick.index("window.tabsCall(s)"), tick.index("drawRun("))
        self.assertLess(tick.index("window.tabsCall(s)"), tick.index("drawUse("))


class ClearOfTheButtonsTests(unittest.TestCase):
    """The bar never sits beside Lock, Unlock or Ask Bernie: it is above everything else on the page,
    with a header row and at least 16 px between it and those buttons. Main's two arrows (a window
    at a time, on a smaller screen) keep to the same rules: 16 real px under Unlock plan, 40 real px
    to the side of Ask Bernie and Lock this plan."""

    def test_pit_order(self):
        pit = read("pit.html")
        # Ask Bernie and the plan buttons share the last row (#actions), still under everything else;
        # the plan on offer and Lock this plan are in the row above it (#offer).
        order = [pit.index(NAV_OPEN), pit.index('<div class="top">'), pit.index('id="call"'),
                 pit.index('<div class="gauges">'), pit.index('<div id="offer">'), pit.index('id="bn-lock"'),
                 pit.index('<div id="actions">'), pit.index('<div id="bernie">'), pit.index('id="buttons"')]
        self.assertEqual(order, sorted(order))

    def test_main_order(self):
        main = read("index.html")
        # Ask Bernie is in the first column now (above the map), still under the top bar and the
        # pit countdown, which are above the columns.
        order = [main.index(NAV_OPEN), main.index("<header>"), main.index('<section id="guide"'),
                 main.index('<div id="deck">'), main.index("<main>"), main.index('<section id="bernie"')]
        self.assertEqual(order, sorted(order))
        for button in ('id="g-unlock"', 'id="bn-ask"', 'id="bn-lock"'):
            self.assertGreater(main.index(button), main.index("</header>"))

    def test_mains_arrows_keep_clear_of_the_buttons(self):
        """On a smaller screen Main shows a window at a time, with an arrow down each edge to turn to
        the next. An arrow is one more big thing to press near the buttons that change the plan, so
        it keeps the tabs' own distances, in real px whatever the page is scaled to (every length
        is divided by the scale, --fit-z, which the script sets with the scale itself)."""
        main, tabs = read("index.html"), no_comments(read("tabs.css"))
        css = no_comments(main[main.index("<style>"):main.index("</style>")])
        pg = rule(css, ".pg")
        scaled = r"calc\((\d+)px / var\(--fit-z,1\)\)"
        # As wide as a tab is tall, at least: 64 real px, and never squeezed by the panels beside it.
        width = int(re.fullmatch(scaled, decl(pg, "width")[0]).group(1))
        self.assertGreaterEqual(width, clamp_floor(decl(rule(tabs, ".tab"), "height")[0]))
        self.assertGreaterEqual(width, 64)
        self.assertIn("flex:none", pg)
        # Never beside Unlock plan or Switch plan: those are in the pit countdown, which is above the
        # arrows, with the bar's own 16 px between (the arrows' top margin).
        order = [main.index('<section id="guide"'), main.index('id="g-switch"'), main.index('id="g-unlock"'),
                 main.index('<div id="deck">'), main.index('id="pg-prev"'), main.index("<main>"),
                 main.index("</main>"), main.index('id="pg-next"')]
        self.assertEqual(order, sorted(order))
        top = re.match(scaled + r" 0 10px$", decl(pg, "margin")[0])
        self.assertGreaterEqual(int(top.group(1)), 16)
        self.assertTrue(decl(rule(tabs, ".tabs"), "margin")[0].endswith(f" {top.group(1)}px"))   # the bar's own figure
        # Ask Bernie and Lock this plan are at the top left of the first window, level with the left
        # arrow: they start as far in from it as the content does from the phone rail (40 px).
        gutter = int(re.fullmatch(scaled, decl(rule(css, "main.paged #bernie"), "padding-left")[0]).group(1))
        rail = re.search(r"html body\{padding-left:calc\(var\(--rail-w\) \+ (\d+)px\)\}", media(tabs, "pointer:coarse"))
        self.assertGreaterEqual(gutter, int(rail.group(1)))
        self.assertGreaterEqual(gutter, 40)
        # The plan cards lock a plan when tapped, and in window 2 the Strategy panel was hard against
        # the left arrow: 15 real px from the arrow to a card on a 960 x 540 screen. The same 40 px.
        cards = decl(rule(css, 'main.paged[data-page="2"] > .col-c'), "padding-left")
        self.assertEqual(int(re.fullmatch(scaled, cards[0]).group(1)), gutter)
        self.assertIn("if (card && !card.classList.contains('locked')) selectPlan(card.dataset.id, card);", main)
        col_c = main[main.index('<div class="col col-c">'):main.index("</main>")]
        self.assertLess(col_c.index("<h2>Strategy"), col_c.index('id="plans"'))
        self.assertLess(col_c.index('id="plans"'), col_c.index('id="timing-panel"'))   # the cards are in the left half
        # Window 3 has nothing that changes the plan beside the arrow: the weather and the drivers.
        self.assertNotIn('main.paged[data-page="3"] > .col-b{padding', css)
        bernie = main[main.index('<section id="bernie"'):main.index("</section>", main.index('<section id="bernie"'))]
        self.assertLess(bernie.index('id="bn-ask"'), bernie.index('id="bn-on"'))     # the button first: at the left
        # The scale those lengths are divided by is the one the page is drawn at, and never above 1.
        apply = main[main.index("function fitApply"):main.index("function fitOver")]
        self.assertIn("wrap.style.setProperty('--fit-z', z);", apply)
        self.assertIn("wrap.style.transform = z === 1 ? '' : 'scale(' + z + ')';", apply)
        self.assertIn("const base = Math.min(1, ", main)
        # While Ask Bernie is checking or has a plan on offer the arrows do nothing at all: a press
        # meant for Lock this plan that lands on one must not turn the plan off the screen.
        self.assertIn("if (!paged || bernieUp) return;", main)
        self.assertIn("#deck.held .pg{opacity:.35;cursor:default}", css)
        # An arrow only ever turns the window: it never posts anything to the app.
        for arrow, by in (("pg-prev", "-1"), ("pg-next", "1")):
            self.assertEqual(re.findall(r"\$\('" + arrow + r"'\)\.addEventListener\('click', ([^\n]+)", main),
                             [f"() => turnPage({by}));"])
        turn = main[main.index("function turnPage"):main.index("function bernieWindow")]
        self.assertNotIn("fetch(", turn)
        # Touch only, as the tabs: no hover, and a dashed white outline for the keyboard.
        self.assertNotIn(".pg:hover", css)
        self.assertIn("touch-action:manipulation", pg)
        self.assertIn("dashed #fff", rule(css, ".pg:focus-visible"))

    def test_mains_buttons_keep_their_size_when_the_page_is_scaled_down(self):
        """Only the arrows were sized in real px. Every other thing to press on Main was drawn on the
        scaled canvas and shrank with it: measured on a 960 x 540 screen, Lock this plan was 35 px
        tall, Unlock plan 21, the Ask Bernie tick box 9 and the Screen chip 14 (8 on a phone on its
        side at "All on one screen", where it is the only way back). Now each is divided by the scale
        it is drawn at, as the arrows are."""
        main, tabs = read("index.html"), no_comments(read("tabs.css"))
        css = no_comments(main[main.index("<style>"):main.index("</style>")])
        tab = clamp_floor(decl(rule(tabs, ".tab"), "height")[0])
        real = r"calc\((\d+)px / var\(--fit-z,1\)\)"

        def px(selector, prop):
            values = decl(rule(css, selector), prop)
            self.assertEqual(len(values), 1, (selector, prop))
            return [int(n) for n in re.findall(real, values[0])], values[0]

        # Ask Bernie and Lock this plan: as tall as a tab, at least, and never under their old size.
        for selector, old in (("html:not(.stack) #bn-ask", 74), ("html:not(.stack) #bn-lock", 56)):
            sizes, value = px(selector, "min-height")
            self.assertEqual(value, f"max({old}px, calc({sizes[0]}px / var(--fit-z,1)))")
            self.assertGreaterEqual(sizes[0], tab)
            self.assertGreaterEqual(sizes[0], 64)
        # Side by side on the first row (the button, Lock, then the tick box at the right), with the
        # plan's words under them: two rows of 64 px did not fit a 960 x 540 screen with a plan locked.
        order = {s: int(decl(rule(css, s), "order")[0]) for s in
                 ("html:not(.stack) #bn-lock", "html:not(.stack) #bernie .bn-side", "#bernie .bn-mid")}
        self.assertEqual(sorted(order, key=order.get), list(order))
        self.assertEqual(len(set(order.values())), 3)
        self.assertIn("flex:1 1 100%", rule(css, "#bernie .bn-mid"))
        self.assertIn("flex-wrap:wrap", re.search(r"\n#bernie\{([^{}]*)\}", css).group(1))
        # Unlock plan and Switch to Plan, in the pit countdown: 48 px tall and twice as wide.
        both = "html:not(.stack) #g-unlock,html:not(.stack) #g-switch"
        (high,), _ = px(both, "min-height")
        (wide,), _ = px(both, "min-width")
        self.assertGreaterEqual(high, 48)
        self.assertGreaterEqual(wide, 2 * high)
        # The tick box that switches Ask Bernie on and off, and its label (pressing the label ticks it).
        (box,), _ = px("html:not(.stack) #bn-on", "width")
        self.assertEqual(px("html:not(.stack) #bn-on", "height")[0], [box])
        self.assertGreaterEqual(box, 22)
        (label,), _ = px("html:not(.stack) #bernie .bn-side label", "min-height")
        self.assertGreaterEqual(label, 44)
        self.assertIn('<label class="small"><input type="checkbox" id="bn-on"> Ask Bernie</label>', main)
        # The Screen chip: its words at 13 real px and room round them, so about 32 px tall on any screen.
        sizes, value = px("html:not(.stack) #h-view", "font-size")
        self.assertEqual(value, f"max(12px, calc({sizes[0]}px / var(--fit-z,1)))")
        self.assertGreaterEqual(sizes[0], 13)
        pad, _ = px("html:not(.stack) #h-view", "padding")
        self.assertGreaterEqual(pad[0], 7)
        self.assertGreaterEqual(2 * pad[0] + 1.3 * sizes[0], 30)
        # Stacked, nothing is scaled and these rules are not applied: the sizes there are as before.
        sized = [s.strip() for s, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css) if "--fit-z" in body]
        self.assertGreaterEqual(len(sized), 9)
        for selector in sized:
            self.assertTrue(selector.startswith(("html:not(.stack) ", ".pg", "main.paged")), selector)
        self.assertIn("wrap.style.removeProperty('--fit-z'); fitZ = 1; return; }", main)

    def test_review_and_stops_order(self):
        for name in ("review.html", "stops.html"):
            page = read(name)
            self.assertLess(page.index("</nav>"), page.index("<header>"), name)
            self.assertLess(page.index("<header>"), page.index("<main>"), name)

    def test_pit_reaches_the_edges_past_its_padding(self):
        pit = read("pit.html")
        self.assertIn("--page-pad-x:1.4vw; --page-pad-top:1.4vh;", pit)
        self.assertIn("padding:var(--page-pad-top) var(--page-pad-x);", pit)
        bar = rule(no_comments(read("tabs.css")), ".tabs")
        self.assertIn("margin:calc(-1 * var(--page-pad-top, 0px)) calc(-1 * var(--page-pad-x, 0px)) 16px;", bar)


class StyleTests(unittest.TestCase):
    """tabs.css: the floors, the states, and the left rail for phones on their side."""

    @classmethod
    def setUpClass(cls):
        cls.css = no_comments(read("tabs.css"))
        cls.bar = rule(cls.css, ".tabs")
        cls.tab = rule(cls.css, ".tab")
        cls.rail = media(cls.css, "pointer:coarse")

    def test_the_tabs_are_at_least_64_px_tall(self):
        heights = decl(self.tab, "height")
        self.assertEqual(heights, ["clamp(64px,8vh,80px)"])
        self.assertGreaterEqual(clamp_floor(heights[0]), 64)
        self.assertGreaterEqual(clamp_floor(decl(self.tab, "min-height")[0]), 64)
        for value in decl(rule(self.rail, ".tab"), "height"):                      # the rail too
            self.assertGreaterEqual(clamp_floor(value), 64, value)
        # Nothing anywhere makes a tab shorter than 64 px.
        for value in re.findall(r"(?<![-\w])(?:min-)?height:\s*(\d+)px", self.css):
            self.assertGreaterEqual(int(value), 64)

    def test_gaps_and_the_clear_space_under_the_bar(self):
        gap = re.search(r"--tab-gap:([^;]+);", self.bar).group(1)
        self.assertEqual(gap, "clamp(12px,1.6vw,24px)")
        self.assertGreaterEqual(clamp_floor(gap), 12)
        self.assertIn("gap:var(--tab-gap)", self.bar)
        self.assertIn("padding:8px var(--tab-gap)", self.bar)
        margin = decl(self.bar, "margin")[0]
        self.assertTrue(margin.endswith(" 16px"), margin)                          # 16 px clear below
        self.assertIn("border-bottom:1px solid", self.bar)

    def test_the_label_size(self):
        self.assertIn("font-size:clamp(20px,calc(2.2vw + 6px),30px)", self.tab)
        self.assertGreaterEqual(clamp_floor(decl(self.tab, "font-size")[0]), 20)
        self.assertIn("font-weight:750", self.tab)
        self.assertIn("white-space:nowrap", self.tab)
        narrow = media(self.css, "max-width:359px")
        self.assertGreaterEqual(clamp_floor(decl(rule(narrow, ".tab"), "font-size")[0]), 17)
        self.assertGreaterEqual(clamp_floor(decl(rule(self.rail, ".tab"), "font-size")[0]), 17)

    def test_review_fits_its_tab_on_an_upright_phone(self):
        """Centred overflow cuts both ends of a label, so "Review" must fit. It measured 64.3 px at 20 px
        (Segoe UI, weight 750, -.02em), about 3.33 em with no letter spacing; 3.4 em is allowed here,
        less the letter spacing where it is set. Four tabs, three gaps, the bar's side padding and 2 px
        borders, at the common upright widths and up to the rail's 999 px."""
        step = media(self.css, "max-width:419px")
        self.assertIn("padding:0 2px", rule(step, ".tab"))
        self.assertIn("letter-spacing:-.02em", rule(step, ".tab"))
        self.assertIn("justify-content:safe center", self.tab)               # a miss cuts the end only
        for width in (360, 375, 390, 393, 412, 419, 420, 480, 600, 768, 999):
            with self.subTest(width=width):
                gap = min(24, max(12, 0.016 * width))
                font = min(30, max(20, 0.022 * width + 6))
                side, em = (2, 3.4 - 6 * 0.02) if width <= 419 else (8, 3.4)
                inner = (width - 2 * gap - 3 * gap) / 4 - 2 * 2 - 2 * side
                self.assertGreaterEqual(inner, em * font, (inner, em * font))

    def test_stuck_to_the_top(self):
        self.assertIn("position:sticky;top:0;z-index:50", self.bar)
        self.assertIn("background:var(--bg,#0d0f12)", self.bar)

    def test_touch_only_states(self):
        self.assertNotIn(":hover", self.css)
        self.assertNotIn("transition", self.css)
        self.assertIn("touch-action:manipulation", self.tab)
        self.assertIn("-webkit-tap-highlight-color:transparent", self.tab)
        self.assertIn("user-select:none", self.tab)
        self.assertIn("-webkit-touch-callout:none", self.tab)
        self.assertIn("transform:scale(.98)", rule(self.css, ".tab:active"))

    def test_keyboard_focus_is_dashed_white_never_the_wet_blue(self):
        focus = rule(self.css, ".tab:focus-visible")
        self.assertIn("dashed", focus)
        self.assertIn("#fff", focus)
        self.assertIn("outline-offset:3px", focus)
        self.assertNotIn("3b9eff", self.css.lower())

    def test_the_current_tab(self):
        cur = rule(self.css, '.tab[aria-current="page"]')
        self.assertIn("border-color:#fff", cur)
        self.assertIn("color:#fff", cur)
        self.assertIn("font-weight:800", cur)
        self.assertIn("inset 0 -6px 0 #fff", cur)
        for colour in ("--good", "--warn", "--crit", "background:#fff", "background:var(--text)"):
            self.assertNotIn(colour, cur)
        self.assertIn("color:#9aa4b1", self.tab)                                   # about 7 to 1 on the panel

    def test_the_box_cue_colours(self):
        self.assertIn("border-color:var(--warn,#fbb315)", rule(self.css, ".tab.box"))
        now = rule(self.css, ".tab.now")
        self.assertIn("background:var(--crit,#dc3c3d)", now)
        self.assertIn("color:#fff", now)

    def test_the_dark_colour_scheme(self):
        self.assertIn("color-scheme:dark", rule(self.css, ":root"))

    def test_the_rail_is_for_phones_on_their_side_only(self):
        q = self.css[self.css.index("@media (orientation:landscape)"):]
        q = q[:q.index("{")]
        for part in ("orientation:landscape", "max-height:560px", "max-width:999px", "pointer:coarse"):
            self.assertIn(part, q)
        self.assertIn("html body{padding-left:calc(var(--rail-w) + 40px)}", self.rail)
        self.assertIn("--rail-w:clamp(96px,12vw,128px)", self.rail)

    def test_the_rail_keeps_a_finger_width_from_the_content(self):
        """On a phone 360 to 412 px tall the lower tabs sit level with Pit's Ask Bernie and Lock rows,
        so the content starts at least 40 px right of the rail: a tap that misses Review to the right
        lands on nothing. Measured at 740 x 360: tabs end at x 87, Pit's content starts at x 136."""
        body = re.search(r"html body\{padding-left:calc\(var\(--rail-w\) \+ (\d+)px\)\}", self.rail)
        gutter = int(body.group(1))
        self.assertGreaterEqual(gutter, 40)
        pad = int(re.search(r"padding:(\d+)px", rule(self.rail, ".tabs")).group(1))
        self.assertGreaterEqual(gutter + pad, 48)                                  # from the tabs' own edge
        self.assertIn(f"left:calc(var(--rail-w) + {gutter}px)", rule(self.rail, ".tabs-note"))

    def test_the_rail_heights_have_a_vh_fallback_first(self):
        tab = rule(self.rail, ".tab")
        self.assertLess(tab.index("100vh"), tab.index("100dvh"))
        self.assertIn("flex:none", tab)
        self.assertIn("justify-content:flex-start", rule(self.rail, ".tabs"))

    def test_the_rail_leaves_its_foot_empty(self):
        """The four tabs and their gaps take at most 80% of a 390 px tall phone on its side, leaving a
        strip at the foot. On most phones the Lock row still reaches up level with Review, which is
        why the content is kept 40 px to the side (test_the_rail_keeps_a_finger_width_from_the_content)."""
        tab, bar = rule(self.rail, ".tab"), rule(self.rail, ".tabs")
        m = re.search(r"height:clamp\((\d+)px,calc\(\(100vh - (\d+)px\) / (\d+)\),(\d+)px\)", tab)
        lo, minus, parts, hi = (int(g) for g in m.groups())
        gap = int(re.search(r"(?:^|;)gap:(\d+)px", bar).group(1))
        pad = int(re.search(r"padding:(\d+)px", bar).group(1))
        for height in (360, 375, 390, 414, 430):
            with self.subTest(height=height):
                each = min(hi, max(lo, (height - minus) / parts))
                used = pad + 4 * each + 3 * gap
                self.assertGreaterEqual(each, 64)
                if height == 390:
                    self.assertLessEqual(4 * each + 3 * gap, 0.8 * 390)
                self.assertGreaterEqual(height - used, 60)                     # an empty strip at the foot


class ScriptTests(unittest.TestCase):
    """tabs.js, as far as it can be read from the file."""

    @classmethod
    def setUpClass(cls):
        cls.js = read("tabs.js")

    def test_nothing_unsafe(self):
        for words in ("innerHTML", "insertAdjacentHTML", "document.write", "outerHTML", "eval("):
            self.assertNotIn(words, self.js)
        for words in ("keydown", "keyup", "keypress"):                            # no key handlers
            self.assertNotIn(words, self.js)
        self.assertNotIn("location.search", self.js)                             # no query strings carried
        self.assertNotIn("location.reload", self.js)

    def test_one_navigation_per_tap(self):
        self.assertIn("if (a === here || going || HOME.indexOf(to) < 0) return;", self.js)   # own tab: nothing
        self.assertIn("ev.preventDefault();", self.js)
        self.assertIn("going = true;", self.js)
        self.assertIn("nav.classList.add('going');", self.js)
        self.assertIn("safety = setTimeout(stop, 3000);", self.js)              # cleared after 3 s at most
        self.assertIn("window.addEventListener('pageshow', stop);", self.js)    # and after Back or Forward

    def test_only_the_four_fixed_addresses(self):
        home = re.search(r"const HOME = \[([^\]]+)\];", self.js).group(1)
        self.assertEqual(re.findall(r"'([^']+)'", home), [path for path, _ in TABS])
        self.assertIn("location.assign(to);", self.js)
        self.assertEqual(self.js.count("location."), 1)

    def test_stays_put_when_the_app_is_not_answering(self):
        self.assertIn("new AbortController()", self.js)
        self.assertIn("setTimeout(() => ctl.abort(), 800)", self.js)
        self.assertIn("fetch('/api/info', { signal: ctl.signal, cache: 'no-store' })", self.js)
        self.assertIn("if (!r.ok) throw", self.js)
        self.assertIn(".catch(() => { clearTimeout(wait); stop(); notice(); });", self.js)
        self.assertIn("'App not answering: staying on this screen'", self.js)
        self.assertIn("noteTimer = setTimeout(() => { note.hidden = true; }, 3000);", self.js)
        self.assertIn("note.textContent =", self.js)

    def test_a_new_window_is_left_to_the_browser(self):
        self.assertIn("ev.button !== 0 || ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey) return;", self.js)

    def test_the_box_cue(self):
        self.assertIn("window.tabsCall = function (s)", self.js)
        self.assertIn("if (!pitTab || herePath === '/pit') return;", self.js)  # never on Pit itself
        self.assertIn("pitTab.textContent = 'Pit';", self.js)
        self.assertIn("pre.textContent = 'Pit ·\\u00a0';", self.js)
        self.assertIn("cue === 'now' ? 'BOX NOW' : 'BOX'", self.js)
        self.assertIn("pitTab.className = 'tab' + (cue ? ' ' + cue : '');", self.js)

    def test_the_cue_never_sticks(self):
        """With no state for 3 s (the app stopped, a poll failing or hanging) the cue goes back to
        plain "Pit", on every page that shows it; a state with "error" (the data stopped, the last
        state frozen) shows no cue either."""
        self.assertIn("if (s && typeof s === 'object') lastState = Date.now();", self.js)
        self.assertIn("const STALE_MS = 3000;", self.js)
        self.assertIn("if (shown && now - lastState > STALE_MS) window.tabsCall('');", self.js)
        self.assertIn("if (pitTab && herePath !== '/pit') setInterval(() => window.tabsStale(Date.now()), 1000);",
                      self.js)
        self.assertIn("if (!s || !s.session || !s.player || s.error) return '';", self.js)
        # tabsCall('') is what clears it: plain class, plain words.
        call = self.js[self.js.index("window.tabsCall = function"):self.js.index("const STALE_MS")]
        self.assertIn("pitTab.className = 'tab' + (cue ? ' ' + cue : '');", call)
        self.assertIn("if (!cue) { pitTab.textContent = 'Pit'; return; }", call)

    def test_the_cue_follows_the_pit_screen(self):
        """The same states as pit.html drawCall: BOX NOW for its red states, BOX for box this lap or next."""
        pit = read("pit.html")
        call = pit[pit.index("function drawCall"):pit.index("function hitText")]
        for pit_words, tab_words in (
                ("n.phase === 'box' && n.laps_until == null", "n.phase === 'box' && n.laps_until == null"),
                ("xo.call === 'box'", "xo.call === 'box'"),
                ("s.penalty.outstanding > 0", "s.penalty.outstanding > 0"),
                ("s.tyres.failed", "s.tyres.failed"),
                ("n.laps_until <= 0", "n.laps_until <= 1")):
            self.assertIn(pit_words, call)
            self.assertIn(tab_words, self.js)

    def test_every_field_the_cue_reads_is_sent(self):
        sim, eng = Simulator(race_minutes=20, seed=3), Engineer(log_dir=None)
        while sim.t < 4 * 60:
            sim.step(0.5)
            state = eng.update(sim.snapshot())
        cue = self.js[self.js.index("function cueOf"):self.js.index("let shown")]
        for key in ("session", "player", "next_stop", "crossover", "tyres", "penalty"):
            self.assertIn("s." + key, cue)
            self.assertIn(key, state)
        for key in set(re.findall(r"\bn\.([a-z_]+)", cue)):
            self.assertIn(key, state["next_stop"])
        for key in set(re.findall(r"\bp\.([a-z_]+)", cue)):
            self.assertIn(key, state["player"])
        self.assertIn("finished", state["session"])
        self.assertIn("failed", state["tyres"])

    def test_who_calls_it(self):
        main, stops, review = read("index.html"), read("stops.html"), read("review.html")
        # Main after each /api/state poll; Stops once a second; Review has no poll, so tabs.js polls there.
        tick = main[main.index("async function tick"):main.index("setInterval(tick, 250)")]
        self.assertIn("if (window.tabsCall) window.tabsCall(s);", tick)
        self.assertEqual(tick.count("window.tabsCall(s)"), 1)
        # Straight after the state arrives, before any draw that could throw.
        self.assertLess(tick.index("window.tabsCall(s)"), tick.index("drawHeader(s)"))
        self.assertLess(tick.index("await fetch('/api/state')"), tick.index("window.tabsCall(s)"))
        self.assertIn("window.tabsCall(s)", stops)
        self.assertIn("fetch('/api/state'", stops)
        # The Setup page polls the state once a second too: the same call, straight after it arrives.
        setup = read("setup.html")
        tick = setup[setup.index("async function tick"):setup.index("setInterval(tick, 1000)")]
        self.assertIn("if (window.tabsCall) window.tabsCall(s);", tick)
        self.assertLess(tick.index("await fetch('/api/state')"), tick.index("window.tabsCall(s)"))
        self.assertLess(tick.index("window.tabsCall(s)"), tick.index("drawVoice(s.voice)"))
        self.assertNotIn("/api/state", review)
        self.assertIn("if (herePath === '/review') {", self.js)
        self.assertIn("}, 1000);", self.js)
        self.assertNotIn("tabsCall", read("pit.html"))


class StopsPlaceholderTests(unittest.TestCase):
    def test_the_placeholder(self):
        page = read("stops.html")
        self.assertIn("The Stops screen is coming in this version", page)
        self.assertIn("Rivals' stops appear here once the app has recorded some.", page)
        self.assertIn('<link rel="icon" href="/favicon.ico">', page)
        self.assertNotIn("innerHTML", page)
        self.assertNotIn("km/h", page)


class QuietSpeaker(Speaker):
    """A Speaker whose voice is never started, so these tests never make a sound."""

    def __init__(self):
        class FakeWindows:
            available = True

            def set_speed(self, speed):
                pass

            def close(self):
                pass
        super().__init__(on=False, windows=FakeWindows(), piper=PiperVoice(None))

    def _say_windows(self, line):
        pass


def free_port():
    first, _, last = os.environ.get("RACE_ENGINEER_TEST_PORTS", "8780-8789").partition("-")
    for port in range(int(first), int(last or first) + 1):
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise unittest.SkipTest("no free port in RACE_ENGINEER_TEST_PORTS")


class ServerTests(unittest.TestCase):
    """The new routes, and the safety headers on every answer."""

    def setUp(self):
        self.app = App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None, use_claude=False,
                       strategist=Strategist(enabled=False), voice=False)
        self.app.speaker = QuietSpeaker()
        self.port = free_port()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), make_handler(self.app))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def request(self, method, path, host=None, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        h = {"Host": host or f"127.0.0.1:{self.port}", **(headers or {})}
        conn.request(method, path, body=body, headers=h)
        resp = conn.getresponse()
        return resp.status, resp.read(), resp.headers

    def assert_safe(self, headers, what):
        for name, value in SAFETY.items():
            self.assertEqual(headers.get_all(name), [value], (what, name))

    def test_the_new_routes(self):
        for path, name, ctype in (("/stops", "stops.html", "text/html; charset=utf-8"),
                                  ("/tabs.css", "tabs.css", "text/css; charset=utf-8"),
                                  ("/tabs.js", "tabs.js", "text/javascript; charset=utf-8")):
            with self.subTest(path=path):
                status, raw, headers = self.request("GET", path)
                self.assertEqual(status, 200)
                self.assertEqual(headers["Content-Type"], ctype)
                self.assertEqual(headers["Cache-Control"], "no-store")         # never an old file after an update
                self.assertEqual(raw, (WEB / name).read_bytes())
                self.assert_safe(headers, path)
        self.assertEqual(server.PAGES["/stops"], "stops.html")
        self.assertEqual(set(server.STATIC), {"/tabs.css", "/tabs.js"})

    def test_a_query_string_still_opens_the_page(self):
        for path in ("/pit?x=1", "/stops?x=1", "/review?x=1", "/?x=1"):
            with self.subTest(path=path):
                self.assertEqual(self.request("GET", path)[0], 200)

    def test_nothing_else_from_the_folder(self):
        for path in ("/tabs.css.map", "/web/tabs.js", "/stops.html", "/TABS.JS", "/tabs.js/", "/../tabs.js"):
            with self.subTest(path=path):
                status, _, headers = self.request("GET", path)
                self.assertEqual(status, 404)
                self.assert_safe(headers, path)

    def test_the_safety_headers_on_every_answer(self):
        cases = [("GET", "/", None), ("GET", "/pit", None), ("GET", "/review", None), ("GET", "/favicon.ico", None),
                 ("GET", "/bernie.png", None), ("GET", "/api/state", None), ("GET", "/api/info", None),
                 ("GET", "/api/health", None), ("GET", "/api/laps", None), ("GET", "/nothing", None),
                 ("POST", "/api/select", b"not json"), ("POST", "/nothing", b"{}"),
                 ("POST", "/api/select", b'{"id": null}')]
        for method, path, body in cases:
            with self.subTest(method=method, path=path):
                headers = {"Content-Type": "application/json"} if body is not None else None
                _, _, got = self.request(method, path, body=body, headers=headers)
                self.assert_safe(got, path)

    def test_the_safety_headers_on_a_refusal_and_an_error(self):
        status, _, headers = self.request("GET", "/stops", host=f"rebind.example:{self.port}")
        self.assertEqual(status, 403)
        self.assert_safe(headers, "host refusal")
        status, _, headers = self.request("PUT", "/api/select", body=b"{}")        # the standard error page
        self.assertEqual(status, 501)
        self.assert_safe(headers, "501")
        status, _, headers = self.request("POST", "/api/select", body=b"{}",
                                          headers={"Origin": "http://evil.example"})
        self.assertEqual(status, 403)
        self.assert_safe(headers, "origin refusal")


if __name__ == "__main__":
    unittest.main()
