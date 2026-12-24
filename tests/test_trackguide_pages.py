"""Track Guide Mode on the screens, and Main's Execute Race Plan button.

While state["track_guide"] is on, Main and Pit show only the track guide (one view over everything,
the tabs hidden); the tabs to the other screens are gone and Stops, Review and Setup, if opened, are
covered (tabs.js, tabs.css). And in race engineer mode Main's Execute Race Plan button is there only
when there is a saved plan to pick: state["saved_plans"] is how many GET /api/plans would list now.

The pages are read as text (there is no browser here), with the rules the other page tests keep. The
server tests run the real app on 127.0.0.1 on a port from RACE_ENGINEER_TEST_PORTS (8780-8789), its
saved plans in a temporary folder. No game, no sound, no network.
"""
from __future__ import annotations

import inspect
import json
import re
import sys
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_trackguide_wiring as wiring  # noqa: E402
from test_pages import code_only, css_rule, func  # noqa: E402
from test_plan_page import CLS, TRACK, folder_now  # noqa: E402
from test_race_brief import SPA, PracticeSource, sim_plan  # noqa: E402

from race_engineer import savedplans, server, trackguide  # noqa: E402
from race_engineer.server import make_handler  # noqa: E402

WEB = ROOT / "race_engineer" / "web"
PAGES = ("index.html", "pit.html")
OTHERS = ("stops.html", "review.html", "setup.html")
# Every status the track guide publishes (trackguide.TrackGuide._status) and what the view calls it.
WORDS = {"waiting": "WAITING", "warmup": "WARM-UP", "learning": "LEARNING THE TRACK", "guiding": "GUIDING",
         "disabled": "DISABLED", "no_data": "NO GUIDE FOR THIS LAYOUT"}
VIEW_IDS = ["tgm", "tg-mode", "tg-status", "tg-sub", "tg-corner", "tg-tip", "tg-line", "tg-where", "tg-note"]
CHEQUERED_Z = 2147483000


def read(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


def view_of(page: str) -> str:
    start = page.index('<section id="tgm"')
    return page[start:page.index("</section>", start) + len("</section>")]


def view_script(page: str) -> str:
    """The view's own script: from its comment to the tick."""
    return page[page.index("// Track Guide Mode (state.track_guide"):page.index("let busy = false, fails = 0;")]


def view_css(page: str) -> str:
    css = page[page.index("<style>"):page.index("</style>")]
    return css[css.index("/* Track Guide Mode"):css.index("/* The chequered flag")]


class ViewTests(unittest.TestCase):
    """Main and Pit: one view over everything while the mode is on, hidden while it is off."""

    @classmethod
    def setUpClass(cls):
        cls.pages = {name: read(name) for name in PAGES}

    def each(self):
        for name in PAGES:
            with self.subTest(page=name):
                yield name, self.pages[name]

    def test_both_pages_have_the_same_view_hidden_until_the_mode_is_on(self):
        views = {view_of(page) for page in self.pages.values()}
        self.assertEqual(len(views), 1)
        view = views.pop()
        self.assertTrue(view.startswith('<section id="tgm" hidden aria-live="polite"'), view[:80])
        self.assertEqual(re.findall(r'id="([\w-]+)"', view), VIEW_IDS)
        self.assertIn('<div id="tg-mode">TRACK GUIDE MODE</div>', view)
        for _, page in self.each():
            for part in VIEW_IDS:
                self.assertEqual(page.count(f'id="{part}"'), 1, part)
            self.assertNotIn("<a ", view)                              # nothing to press on it
            self.assertNotIn("<button", view)

    def test_where_the_view_is_on_each_page(self):
        main, pit = self.pages["index.html"], self.pages["pit.html"]
        # Main: outside the scaled canvas (after it), between the two dialogs, which stay where the
        # other page tests want them; the canvas is never hidden (the layout is worked out from it).
        self.assertIn('</div>\n</div></div>\n<dialog id="ps-dlg"', main)
        self.assertIn('</div></dialog>\n<section id="tgm" hidden', main)
        self.assertIn('</section>\n<dialog id="rp-dlg" aria-labelledby="rp-title">', main)
        self.assertLess(main.index("</div>\n</div></div>\n"), main.index('<section id="tgm"'))
        self.assertIn("</div></dialog>\n<script>", main)
        inside = main[main.index('<div id="fit-slot">'):main.index("</div>\n</div></div>\n")]
        self.assertNotIn('id="tgm"', inside)
        self.assertNotIn("#fit-slot{display:none", main)
        self.assertNotRegex(code_only(main), r"\$\('fit-slot'\)\.(hidden|style\.display)")
        # Pit: after everything else, before the script.
        self.assertIn('<div class="bottom" id="buttons"></div>\n</div>\n<div id="said"></div>\n<section id="tgm" hidden', pit)
        self.assertLess(pit.index('<section id="tgm"'), pit.index("<script>"))
        for _, page in self.each():
            # The tabs are still the first thing in the body, the chequered flag straight after them.
            self.assertIn('</nav>\n<div id="chequered" hidden>', page)
            self.assertLess(page.index("</nav>"), page.index('<section id="tgm"'))

    def test_it_covers_everything_and_the_tabs_are_hidden(self):
        tab_z = max(int(z) for z in re.findall(r"z-index:(\d+)", read("tabs.css")))
        for _, page in self.each():
            box = css_rule(page, "#tgm")
            for part in ("position:fixed", "inset:0", "background:var(--bg)", "display:flex", "overflow:hidden"):
                self.assertIn(part, box)
            z = int(re.search(r"z-index:(\d+)", box).group(1))
            self.assertGreater(z, tab_z)                               # over the tabs
            self.assertLess(z, CHEQUERED_Z)                            # under the chequered flag
            self.assertEqual(css_rule(page, "#tgm[hidden]"), "display:none")
            self.assertEqual(css_rule(page, "html.tgm nav.tabs"), "display:none")
            self.assertEqual(css_rule(page, "#tgm>div:empty"), "display:none")   # a line with nothing to say takes no room

    def test_the_view_comes_and_goes_with_the_state(self):
        for name, page in self.each():
            draw = func(page, "drawTgm")
            self.assertIn("const on = !!(tg && tg.on);", draw)
            self.assertIn("$('tgm').hidden = !on;", draw)
            self.assertIn("document.documentElement.classList.toggle('tgm', on);", draw)   # the tabs (html.tgm)
            self.assertIn("if (!on) return;", draw)
            self.assertLess(draw.index("$('tgm').hidden = !on;"), draw.index("if (!on) return;"))
            self.assertIn("inert = on;", draw)                         # nothing under it takes a press or a key
            if name == "index.html":
                self.assertIn("$('fit-slot').inert = on;", draw)
                # A dialog is over everything (the browser's top layer): closed as the view comes.
                self.assertIn("if (on) { if ($('ps-dlg').open) $('ps-dlg').close(); if ($('rp-dlg').open) $('rp-dlg').close(); }", draw)
            else:
                self.assertIn("for (const part of document.body.children) {", draw)
                self.assertIn("if (part.id !== 'tgm' && part.id !== 'chequered') part.inert = on;", draw)

    def test_every_poll_draws_it_and_a_fault_in_it_stops_nothing(self):
        call = "try { drawTgm(s.track_guide, s.waiting); } catch (e) {}"
        for name, page in self.each():
            tick = page[page.index("async function tick"):page.index("setInterval(tick, 250)")]
            self.assertEqual(page.count("drawTgm(s.track_guide"), 1)
            self.assertIn(call, tick)
            self.assertLess(tick.index("await fetch('/api/state')"), tick.index(call))
            self.assertLess(tick.index("try { drawChequered(s); } catch (e) {}"), tick.index(call))
            self.assertLess(tick.index(call), tick.index("if (s.session)"))     # with no session too (waiting)

    def test_the_words_for_every_status(self):
        # Every status the track guide can publish has its words (and there are no words for another).
        source = inspect.getsource(trackguide.TrackGuide._status)
        self.assertEqual(set(re.findall(r'"(\w+)"', source)), set(WORDS))
        self.assertIn(server.guide_waiting()["status"], WORDS)
        for _, page in self.each():
            js = view_script(page)
            table = js[js.index("const TG_WORDS = {"):]
            table = table[:table.index("};")]
            self.assertEqual(dict(re.findall(r"(\w+): '([^']+)'", table)), WORDS)
            draw = func(page, "drawTgm")
            # A status this page does not know is shown as waiting, never as an empty screen.
            self.assertIn("const status = TG_WORDS[tg.status] ? tg.status : 'waiting'", draw)
            self.assertIn("tgPut('tg-status', TG_WORDS[status]);", draw)
            self.assertIn("$('tg-status').className = $('tg-sub').className = status;", draw)
            # Green while guiding, amber in the warm-up and while learning, red when disabled or no guide.
            self.assertEqual(css_rule(page, "#tg-status.guiding"), "color:var(--good)")
            self.assertEqual(css_rule(page, "#tg-status.warmup,#tg-status.learning"), "color:var(--warn)")
            self.assertEqual(css_rule(page, "#tg-status.disabled,#tg-status.no_data"), "color:var(--crit)")

    def test_what_each_status_shows(self):
        for _, page in self.each():
            js = view_script(page)
            draw = func(page, "drawTgm")
            # The warm-up with its lap, disabled with the reason, learning and waiting in plain words.
            self.assertIn("tgPut('tg-sub', status === 'warmup' ? warm.label : status === 'disabled' ? tg.reason", draw)
            self.assertIn(": status === 'learning' ? TG_LEARN : status === 'waiting' ? waiting || TG_LEAVE : '');", draw)
            self.assertIn("TG_LEAVE = 'Leave the pits to start the warm-up.'", js)
            self.assertIn("TG_LEARN = 'No tips yet. Trying again after each lap.'", js)
            # Guiding: the next corner ("Turn 1 · TGR Corner · right") and its tip; never in another status.
            self.assertIn("const nxt = status === 'guiding' && tg.next ? tg.next : null;", draw)
            self.assertIn("const turn = nxt && nxt.n != null && nxt.n !== '' ? 'Turn ' + nxt.n : '';", draw)
            # Its short name, as Bernie says it (the full name can be a whole line long); a corner with
            # only a number is "Turn 6" once, not twice.
            self.assertIn("const called = nxt ? nxt.say || nxt.name : '';", draw)
            self.assertIn("const parts = nxt ? [turn, called === turn ? '' : called, nxt.dir].filter(Boolean) : [];", draw)
            self.assertIn("tgPut('tg-corner', parts.join(' \\u00b7 '));", draw)
            self.assertIn("tgPut('tg-tip', nxt ? nxt.tip : '');", draw)
            # The last line said and the circuit, whatever the status.
            self.assertIn("tgPut('tg-line', tg.last ? 'Last call: ' + tg.last : '');", draw)
            self.assertIn("tgPut('tg-where', tg.layout);", draw)

    def test_data_stopped_and_no_data_are_said_on_the_view(self):
        main, pit = self.pages["index.html"], self.pages["pit.html"]
        self.assertIn("tgPut('tg-note', stopped || (fails > 8 ? 'No data from the app' : ''));", main)
        self.assertIn("tgPut('tg-note', msg.className === 'bad' ? msg.textContent : '');", pit)
        for _, page in self.each():
            self.assertIn("s.error ? 'Data stopped: ' + s.error", page)
            self.assertIn("background:var(--crit)", css_rule(page, "#tg-note"))

    def test_the_chequered_flag_never_plays_over_it(self):
        # A race finished with the mode on (it is disabled there): the flag's video is over everything
        # on the page, the view too, and in a browser it covered the whole track guide. Each poll
        # starts the flag and then draws the view, which stops it in the same poll, before the video
        # has begun to play: the flag's box is never shown.
        stop = "if ($('chequered-video').getAttribute('src')) flagClose();"
        for _, page in self.each():
            draw = func(page, "drawTgm")
            self.assertEqual(page.count(stop), 1)
            self.assertIn(stop, draw)
            self.assertLess(draw.index("if (!on) return;"), draw.index(stop))      # only while the mode is on
            tick = page[page.index("async function tick"):page.index("setInterval(tick, 250)")]
            self.assertLess(tick.index("try { drawChequered(s); } catch (e) {}"), tick.index("drawTgm(s.track_guide"))
            # The flag shows its box only while its video still has its address: flagClose takes it away
            # (and hides the box), so the video that was asked to play never comes up.
            self.assertIn("&& v.getAttribute('src')) $('chequered').hidden = false;", func(page, "drawChequered"))
            close = func(page, "flagClose")
            self.assertIn("box.hidden = true;", close)
            self.assertIn("v.removeAttribute('src');", close)
            # With the mode off the flag is as it was, and no rule of the view's is the flag's.
            self.assertNotIn("#chequered", view_css(page))

    def test_a_short_screen_keeps_the_last_line_to_one_line(self):
        # A phone on its side (640 by 320 points, in a browser): the longest corner line and the longest
        # tip, two lines each, with a last call of two lines, pushed the title off the top and the
        # circuit off the bottom. On a short screen the last line said keeps to one line.
        rule = "@media (max-height:420px){#tg-line{max-width:100%;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}"
        for _, page in self.each():
            css = view_css(page)
            self.assertEqual(css.count(rule), 1)
            self.assertEqual(css.count("@media"), 1)
            self.assertNotIn("@media (max-width", css)
            self.assertLess(css.index("\n#tg-line{"), css.index(rule))    # after the line's own rule: it wins
            # The big lines are never cut short, on any screen: they wrap.
            for part in ("tg-status", "tg-sub", "tg-corner", "tg-tip", "tg-note"):
                self.assertNotIn("nowrap", css_rule(page, "#" + part), part)
                self.assertNotIn("ellipsis", css_rule(page, "#" + part), part)

    def test_every_word_from_the_app_goes_in_as_text(self):
        for _, page in self.each():
            for bad in ("innerHTML", "insertAdjacentHTML", "outerHTML", "document.write"):
                self.assertNotIn(bad, page)
            put = func(page, "tgPut")
            self.assertIn("if (box.textContent !== text) box.textContent = text;", put)
            self.assertIn("words == null ? '' : String(words)", put)
            draw = func(page, "drawTgm")
            self.assertNotIn("textContent", draw)                      # everything through tgPut
            self.assertEqual(sorted(set(re.findall(r"tgPut\('([\w-]+)'", page))), sorted(VIEW_IDS[2:]))

    def test_big_type_sized_by_the_width_and_the_height(self):
        for _, page in self.each():
            sizes = {}
            for part in VIEW_IDS[1:]:
                size = re.search(r"font-size:clamp\((\d+)px,min\(([\d.]+)vw,([\d.]+)vh\),(\d+)px\)", css_rule(page, "#" + part))
                self.assertIsNotNone(size, part)
                sizes[part] = [float(g) for g in size.groups()]
                self.assertGreaterEqual(sizes[part][0], 16, part)          # never unreadably small
            # What it is doing is the biggest thing on the screen; then the corner, then its tip.
            self.assertGreater(sizes["tg-status"][2], sizes["tg-corner"][2])
            self.assertGreater(sizes["tg-corner"][2], sizes["tg-tip"][2])
            self.assertGreaterEqual(sizes["tg-status"][0], 44)
            self.assertGreaterEqual(sizes["tg-corner"][0], 34)
            self.assertGreaterEqual(sizes["tg-tip"][0], 28)
            for small in ("tg-mode", "tg-line", "tg-where", "tg-note"):
                self.assertLess(sizes[small][2], sizes["tg-tip"][2], small)

    def test_the_same_view_on_both_pages(self):
        main, pit = self.pages["index.html"], self.pages["pit.html"]
        self.assertEqual(view_css(main), view_css(pit))

        def but_what_is_under_it(page):
            """The view's script without the lines that say what is under it on this page."""
            js = view_script(page)
            start = js.index("document.documentElement.classList.toggle('tgm', on);\n")
            return js[:start] + js[js.index("\n  }\n  if (!on) return;", start):]

        self.assertEqual(but_what_is_under_it(main), but_what_is_under_it(pit))

    def test_the_rules_the_other_page_tests_keep(self):
        main, pit = self.pages["index.html"], self.pages["pit.html"]
        for _, page in self.each():
            self.assertEqual(page.count("hidden = false"), 1)          # the chequered flag's own, nothing else
            code = view_script(page) + view_css(page) + view_of(page)
            for bad in ("km/h", "kph", "version"):
                self.assertNotIn(bad, code)
            # No name the page-wide scans read as the player, the weather, a car, a rival and so on.
            self.assertEqual(re.findall(r"\b(?:p|w|c|r|a|f|n|t|b|h|xo|cp|ch|pt|rb|inc|dmg)\.[a-z_]", view_script(page)), [])
        self.assertNotIn("tabsCall", pit)
        self.assertNotIn("@media (max-width", main)
        self.assertEqual(code_only(main).count("addEventListener('keydown'"), 1)
        self.assertIn("if (!by || !paged || ev.altKey || ev.ctrlKey || ev.metaKey || typingIn(ev.target) || $('ps-dlg').open "
                      "|| $('rp-dlg').open) return;", main)
        tick = main[main.index("async function tick"):main.index("setInterval(tick, 250)")]
        self.assertEqual(tick.count("window.tabsCall(s)"), 1)
        self.assertEqual(tick.count("fitScreen(refit)"), 1)
        ids = set(re.findall(r'\bid="([^"]+)"', main))
        self.assertEqual(sorted(set(re.findall(r"\$\('([^']+)'\)", main)) - ids), [])


class SentFieldsTests(unittest.TestCase):
    """Every field the view reads is in the state the app really publishes: a made-up practice run
    through the app's own loop, from the garage through the warm-up to the first tip."""

    @classmethod
    def setUpClass(cls):
        app, patch = wiring.practice_app()
        cls.addClassCleanup(patch.stop)
        car = wiring.Driven()
        car.leave_garage()
        car.laps_on_track(4)
        car.to(640.0)
        cls.first = {}

        def watch(n, state):
            tg = state.get("track_guide") or {}
            cls.first.setdefault(tg.get("status"), state)
            cls.last = state

        wiring.run_snaps(app, car.snaps, watch)

    def test_the_run_went_through_the_statuses(self):
        self.assertLessEqual({"waiting", "warmup", "guiding"}, set(self.first))
        self.assertEqual(self.last["track_guide"]["status"], "guiding")
        self.assertIsInstance(self.last["track_guide"]["next"], dict)

    def test_every_field_the_view_reads_is_sent(self):
        guiding = self.last["track_guide"]
        for name in PAGES:
            with self.subTest(page=name):
                draw = func(read(name), "drawTgm")
                read_tg = set(re.findall(r"\btg\.([a-z_]+)\b", draw))
                self.assertEqual(read_tg, {"on", "status", "warmup", "next", "reason", "last", "layout"})
                for state in list(self.first.values()) + [json.loads(json.dumps(server.guide_waiting()))]:
                    tg = state.get("track_guide", state)
                    self.assertLessEqual(read_tg, set(tg))
                    self.assertLessEqual(set(re.findall(r"\bwarm\.([a-z_]+)\b", draw)), set(tg["warmup"]))
                read_next = set(re.findall(r"\bnxt\.([a-z_]+)\b", draw))
                self.assertEqual(read_next, {"n", "name", "dir", "say", "tip"})
                self.assertLessEqual(read_next, set(guiding["next"]))

    def test_what_the_view_would_say(self):
        warm = self.first["warmup"]["track_guide"]
        self.assertEqual((warm["warmup"]["label"], warm["layout"]), ("Out lap", "Test Circuit"))
        nxt = self.last["track_guide"]["next"]
        self.assertTrue(nxt["say"])
        self.assertTrue(nxt["dir"] is None or isinstance(nxt["dir"], str))
        self.assertEqual(self.last["track_guide"]["last"], "First Corner. Trail the brake in.")
        # Race engineer mode's state has the count for Execute Race Plan beside it, in this mode too.
        self.assertEqual(self.last["saved_plans"], 0)                  # (logs off in this run: no saved plans)


class TabsTests(unittest.TestCase):
    """tabs.css and tabs.js: the tabs to the other screens are gone while the mode is on, and Stops,
    Review and Setup are covered."""

    @classmethod
    def setUpClass(cls):
        cls.css = re.sub(r"/\*.*?\*/", "", read("tabs.css"), flags=re.S)
        cls.js = read("tabs.js")

    def test_the_other_tabs_are_removed(self):
        self.assertIn('html.tgm .tab[href="/stops"],html.tgm .tab[href="/review"]{display:none}', self.css)
        # Main and Pit stay on the bar (they are the track guide's screens): no rule takes them off.
        hidden = [sel for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", self.css) if "display:none" in body]
        for sel in hidden:
            self.assertNotIn('href="/"', sel)
            self.assertNotIn('href="/pit"', sel)
        # On Main and Pit themselves the whole bar is hidden under their own view.
        for name in PAGES:
            self.assertEqual(css_rule(read(name), "html.tgm nav.tabs"), "display:none", name)

    def test_the_bars_own_rules_are_as_they_were(self):
        import test_touch_tabs as tabs
        self.assertIn("position:sticky;top:0;z-index:50", tabs.rule(self.css, ".tabs"))
        self.assertIn("height:clamp(64px,8vh,80px)", tabs.rule(self.css, ".tab"))
        # The mode's rules are at the end of the file, after every rule of the bar.
        first = self.css.index("html.tgm")
        for selector in (".tabs{", ".tab{", ".tab.box{", ".tab.now{", ".tabs-note{", "html body{"):
            self.assertLess(self.css.rindex(selector), first, selector)
        self.assertNotIn(":hover", self.css)
        self.assertNotIn("transition", self.css)

    def test_the_cover_fills_the_screen_under_the_bar(self):
        import test_touch_tabs as tabs
        cover = tabs.rule(self.css, ".tgm-cover")
        for part in ("position:fixed", "inset:0", "display:flex", "background:var(--bg,#0d0f12)", "text-align:center"):
            self.assertIn(part, cover)
        bar_z = int(re.search(r"z-index:(\d+)", tabs.rule(self.css, ".tabs")).group(1))
        self.assertLess(int(re.search(r"z-index:(\d+)", cover).group(1)), bar_z)   # the bar stays in reach
        self.assertEqual(tabs.rule(self.css, ".tgm-cover[hidden]"), "display:none")
        self.assertRegex(tabs.rule(self.css, ".tgm-cover-head"), r"font-size:clamp\((\d+)px,min\(")
        # Room for the bar above the words, and for the rail on a phone on its side.
        self.assertIn("padding:120px 5vw 5vh calc(var(--rail-w, 0px) + 5vw)", cover)
        # Nothing on the three pages is drawn over it.
        for name in OTHERS:
            page = read(name)
            for z in re.findall(r"z-index:\s*(\d+)", page):
                self.assertLess(int(z), 40, name)
            self.assertNotIn("showModal", page, name)

    def test_nothing_scrolls_under_the_view_or_the_cover(self):
        # Review is several screens long: in a browser its scroll bar stayed beside the cover.
        self.assertIn("html.tgm{overflow:hidden}", self.css)
        # On the page itself, never on its body. A body that clips becomes the bar's own scroller,
        # and the bar (stuck to the top by the window's scrolling) then goes up with a page that was
        # opened part of the way down: in a browser the tabs back to Main and Pit were off the top.
        for selector, rules in re.findall(r"([^{}]+)\{([^{}]*)\}", self.css):
            if "tgm" in selector and "overflow" in rules:
                self.assertEqual(selector.strip(), "html.tgm")
        import test_touch_tabs as tabs
        self.assertIn("position:sticky;top:0", tabs.rule(self.css, ".tabs"))
        for name in PAGES + OTHERS:                                     # one rule, for all five pages
            self.assertIn('<link rel="stylesheet" href="/tabs.css">', read(name), name)

    def test_the_mode_is_read_from_every_state(self):
        js = self.js
        call = js[js.index("window.tabsCall = function (s)"):js.index("const STALE_MS")]
        mode = "if (s && typeof s === 'object') guideMode(!!(s.track_guide && s.track_guide.on));"
        self.assertIn(mode, call)
        # Before the line that leaves on Pit; a stale poll's tabsCall('') is a string and changes nothing.
        self.assertLess(call.index(mode), call.index("if (!pitTab || herePath === '/pit') return;"))
        guide = js[js.index("function guideMode(on)"):js.index("let shown = ''")]
        self.assertIn("if (on === tgm) return;", guide)
        self.assertIn("document.documentElement.classList.toggle('tgm', on);", guide)
        # No pit call on the Pit tab while the mode is on.
        self.assertIn("const cue = typeof s === 'string' ? s : tgm ? '' : cueOf(s);", call)

    def test_stops_review_and_setup_are_covered_and_main_and_pit_are_not(self):
        js = self.js
        self.assertIn("const COVERED = herePath !== '/' && herePath !== '/pit';", js)
        guide = js[js.index("function guideMode(on)"):js.index("let shown = ''")]
        self.assertLess(guide.index("if (!COVERED) return;"), guide.index("document.createElement('div')"))
        self.assertIn("const COVER_HEAD = 'Track Guide Mode is on';", js)
        self.assertIn("const COVER_MORE = 'This screen is off while Track Guide Mode is on. The track guide is on Main and Pit.';", js)
        for line in ("cover.className = 'tgm-cover';", "head.textContent = COVER_HEAD;", "more.textContent = COVER_MORE;",
                     "cover.append(head, more);", "document.body.appendChild(cover);", "if (cover) cover.hidden = !on;",
                     "for (const part of document.body.children) if (part !== nav && part !== cover) part.inert = on;"):
            self.assertIn(line, guide)
        # Built from plain text; no link on it, no key handler, no move to another page.
        for bad in ("innerHTML", "insertAdjacentHTML", "outerHTML", "document.write", "eval(", "keydown", "keyup",
                    "keypress", "location.reload", "location.search"):
            self.assertNotIn(bad, js)
        self.assertEqual(js.count("location."), 1)
        for bad in ("href", "createElement('a')", "location"):
            self.assertNotIn(bad, guide)
        # Asked for once as the page opens, so the cover is there at once.
        self.assertIn("if (COVERED) {\n    fetch('/api/state', { cache: 'no-store' }).then(r => r.json())"
                      ".then(s => window.tabsCall(s)).catch(() => {});\n  }", js)

    def test_the_three_pages_tell_the_tabs_the_state(self):
        for name in OTHERS:
            page = read(name)
            with self.subTest(page=name):
                self.assertIn('<nav class="tabs" aria-label="Screens">', page)
                self.assertIn('<script src="/tabs.js" defer></script>', page)
                self.assertIn('<link rel="stylesheet" href="/tabs.css">', page)
                self.assertNotIn("tgm", page)                          # the cover is the tabs' own, one place
        stops, review, setup = (read(name) for name in OTHERS)
        self.assertIn("fetch('/api/state', { cache: 'no-store' }).then(r => r.json()).then(s => window.tabsCall(s))", stops)
        self.assertIn("if (window.tabsCall) window.tabsCall(s);", setup)
        self.assertNotIn("/api/state", review)                         # tabs.js asks for it there
        self.assertIn("if (herePath === '/review') {", self.js)
        # Setup marks no tab as its own, so it is neither Main nor Pit to tabs.js: covered.
        self.assertNotIn('aria-current="page"', setup)
        for name, path in (("stops.html", "/stops"), ("review.html", "/review")):
            self.assertIn(f'<a class="tab" href="{path}" aria-current="page">', read(name))


class ButtonPageTests(unittest.TestCase):
    """Main's Execute Race Plan button: there only when the app says there is a plan to pick."""

    @classmethod
    def setUpClass(cls):
        cls.main = read("index.html")

    def test_the_button_is_as_it_was(self):
        self.assertIn('      <button id="ps-go" type="button" aria-haspopup="dialog">Practice Session</button>\n'
                      '      <button id="rp-go" type="button" aria-haspopup="dialog">Execute Race Plan</button>\n', self.main)
        self.assertIn("$('rp-go').addEventListener('click', rpOpen);", self.main)
        self.assertIn("fetch('/api/plans')", self.main)

    def test_hidden_at_zero_and_shown_from_one(self):
        self.assertIn("function rpShow(n) { $('rp-go').hidden = !(n >= 1); }", self.main)
        self.assertEqual(css_rule(self.main, "#rp-go[hidden]"), "display:none")
        # Its own rule gives it no display that would beat the hidden attribute.
        self.assertNotIn("display:", css_rule(self.main, "#rp-go"))
        self.assertNotIn("display:", css_rule(self.main, "#practice>button"))

    def test_hidden_until_the_app_has_said(self):
        start = self.main.index("function rpShow(n)")
        self.assertIn("rpShow(0);\n", self.main[start:start + 120])
        self.assertLess(start, self.main.index("async function tick"))

    def test_every_poll_sets_it_from_the_state(self):
        tick = self.main[self.main.index("async function tick"):self.main.index("setInterval(tick, 250)")]
        self.assertEqual(tick.count("rpShow(s.saved_plans);"), 1)
        self.assertLess(tick.index("await fetch('/api/state')"), tick.index("rpShow(s.saved_plans);"))
        # With a session or without one (before a session every saved plan counts).
        self.assertLess(tick.index("else refit = drawStopBox({});"), tick.index("rpShow(s.saved_plans);"))
        self.assertEqual(self.main.count("saved_plans"), 2)            # the comment and the one use
        self.assertNotIn("saved_plans", read("pit.html"))


class PlansCountTests(PracticeSource):
    """state["saved_plans"]: how many plans GET /api/plans would list now."""

    def setUp(self):
        super().setUp()
        look = mock.patch.object(server, "PLANS_LOOK_S", 0.0)          # every count looks at the file
        look.start()
        self.addCleanup(look.stop)

    def listed(self):
        status, got, _ = self.request("GET", "/api/plans")
        self.assertEqual(status, 200, got)
        return got

    def count(self):
        return self.state().get("saved_plans")

    def test_before_a_session_every_saved_plan_counts(self):
        self.app._wait("Waiting for the game")
        self.assertEqual(self.count(), 0)
        self.assertEqual(self.listed()["plans"], [])
        for name, track, cls in (("Here", TRACK, CLS), ("Other class", TRACK, "LMP2"), ("Spa", SPA, CLS)):
            self.keep(sim_plan(name, track=track, cls=cls))
        self.app._wait("Waiting for the game")
        got = self.listed()
        self.assertIsNone(got["now"])
        self.assertEqual(self.count(), 3)
        self.assertEqual(self.count(), len(got["plans"]))

    def test_in_a_session_only_the_plans_the_picker_lists(self):
        self.keep(sim_plan("Here"))
        self.keep(sim_plan("Other class", cls="LMP2"))
        self.keep(sim_plan("Spa", track=SPA))
        self.live()
        got = self.until(lambda: (lambda j: j if j["now"] else None)(self.listed()), "the session to be known")
        self.assertEqual([p["name"] for p in got["plans"]], ["Here"])
        self.until(lambda: self.count() == 1, "the count for this session")
        self.assertIn("session", self.state())

    def test_no_plan_for_this_session_is_zero(self):
        self.keep(sim_plan("Other class", cls="LMP2"))
        self.keep(sim_plan("Spa", track=SPA))
        self.app._wait("Waiting for the game")
        self.assertEqual(self.count(), 2)                              # before the session: both
        self.live()
        self.until(lambda: self.listed()["now"], "the session to be known")
        self.until(lambda: self.count() == 0, "no plan for this session")
        self.assertEqual(self.listed()["plans"], [])

    def test_a_plan_saved_or_deleted_while_the_app_runs_is_seen(self):
        self.live()
        self.until(lambda: self.count() == 0 and "session" in self.state(), "a session with no plan")
        plan = self.keep(sim_plan("Here"))
        self.until(lambda: self.count() == 1, "the new plan counted")
        self.assertEqual(len(self.listed()["plans"]), 1)
        done, words = savedplans.delete(self.logs_dir, plan["id"])
        self.assertTrue(done, words)
        self.until(lambda: self.count() == 0, "the deleted plan gone")

    def test_the_count_is_the_pickers_filter(self):
        plans = [self.keep(sim_plan(name, track=track, cls=cls)) for name, track, cls in (
            ("Here", TRACK, CLS), ("Here too", TRACK, CLS), ("Other class", TRACK, "LMP2"), ("Spa", SPA, CLS))]
        for now in (None, {"game": "sim", "track": TRACK, "cls": CLS}, {"game": "sim", "track": TRACK, "cls": None},
                    {"game": "sim", "track": TRACK, "cls": "LMP2"}, {"game": "sim", "track": SPA, "cls": CLS},
                    {"game": "lmu", "track": TRACK, "cls": CLS}, {"game": "sim", "track": "Nowhere", "cls": CLS}):
            with self.subTest(now=now):
                want = len(plans) if now is None else len(savedplans.matching(savedplans.read(self.logs_dir)[0], **now))
                self.assertEqual(self.app.saved_plans_count(now), want)
        self.assertEqual(self.app.saved_plans_count({"game": "sim", "track": TRACK, "cls": CLS}), 2)
        self.assertEqual(self.app.saved_plans_count({"game": "sim", "track": TRACK, "cls": None}), 3)

    def test_logs_off_and_a_file_that_cannot_be_read(self):
        self.keep(sim_plan("Here"))
        self.assertEqual(self.app.saved_plans_count(None), 1)
        (self.logs_dir / savedplans.FILE_NAME).write_text("not the saved plans", encoding="ascii")
        self.assertEqual(self.app.saved_plans_count(None), 0)
        self.assertEqual(self.listed()["plans"], [])
        self.assertIsNotNone(self.listed()["problem"])
        self.app.log_dir = None
        self.assertEqual(self.app.saved_plans_count(None), 0)
        self.app._wait("Waiting for the game")
        self.assertEqual(self.count(), 0)

    def test_the_file_is_not_read_at_every_update(self):
        self.keep(sim_plan("Here"))
        reads = []
        real = savedplans.read

        def read_counted(folder, **how):
            reads.append(folder)
            return real(folder, **how)

        with mock.patch.object(server.savedplans, "read", read_counted):
            # Looked at every time here (PLANS_LOOK_S 0), but read only when its time or size changed.
            for _ in range(50):
                self.assertEqual(self.app.saved_plans_count(None), 1)
            self.assertEqual(len(reads), 1)
            self.keep(sim_plan("Another", cls="LMP2"))
            for _ in range(50):
                self.assertEqual(self.app.saved_plans_count(None), 2)
            self.assertEqual(len(reads), 2)
            # Another session's filter is worked out from the plans kept: no read.
            self.assertEqual(self.app.saved_plans_count({"game": "sim", "track": TRACK, "cls": CLS}), 1)
            self.assertEqual(len(reads), 2)
            # And between two looks nothing is asked of the disk at all.
            with mock.patch.object(server, "PLANS_LOOK_S", 3600.0), \
                    mock.patch.object(server.Path, "stat", side_effect=AssertionError("looked at the disk")):
                for _ in range(50):
                    self.assertEqual(self.app.saved_plans_count(None), 2)
            self.assertEqual(len(reads), 2)

    def test_between_two_looks_the_count_is_the_last_one(self):
        self.assertEqual(self.app.saved_plans_count(None), 0)
        with mock.patch.object(server, "PLANS_LOOK_S", 3600.0):
            self.keep(sim_plan("Here"))
            self.assertEqual(self.app.saved_plans_count(None), 0)      # not looked at again yet
        self.assertEqual(self.app.saved_plans_count(None), 1)

    def test_a_read_windows_refused_is_tried_again(self):
        self.keep(sim_plan("Here"))
        real, answers = savedplans.read, [([], "unreadable")]

        def read_once_refused(folder, **how):
            return answers.pop() if answers else real(folder, **how)

        with mock.patch.object(server.savedplans, "read", read_once_refused):
            self.assertEqual(self.app.saved_plans_count(None), 0)
            self.assertEqual(self.app.saved_plans_count(None), 1)      # the same file, read at the next look

    def test_a_file_another_program_holds_keeps_the_plans_last_read(self):
        # The button must not go for it: the count stays the last good one until the file can be read.
        self.keep(sim_plan("Here"))
        self.assertEqual(self.app.saved_plans_count(None), 1)
        self.keep(sim_plan("Another", cls="LMP2"))                     # the file has changed...
        real, held = savedplans.read, [True]

        def read_held(folder, **how):
            return ([], "unreadable") if held[0] else real(folder, **how)

        with mock.patch.object(server.savedplans, "read", read_held):
            for _ in range(5):                                         # ...and cannot be read for now
                self.assertEqual(self.app.saved_plans_count(None), 1)
            self.assertEqual(self.app.saved_plans_count({"game": "sim", "track": TRACK, "cls": CLS}), 1)
            held[0] = False
            self.assertEqual(self.app.saved_plans_count(None), 2)      # free again: read at the next look

    def test_the_update_loop_never_waits_for_a_file_that_is_held(self):
        # savedplans.read tries a refused read again for about a third of a second. Not here: this is
        # the update loop's thread, so one try, no pause, and again at the next look.
        self.keep(sim_plan("Here"))
        self.assertEqual(self.app.saved_plans_count(None), 1)
        self.keep(sim_plan("Another", cls="LMP2"))
        pauses, tries = [], []

        def refused(path):
            tries.append(path)
            raise PermissionError(13, "held by another program")

        with mock.patch.object(savedplans, "_pause", pauses.append), \
                mock.patch.object(savedplans.Path, "read_bytes", refused):
            self.assertEqual(self.app.saved_plans_count(None), 1)
            self.assertEqual((len(tries), pauses), (1, []))
            self.assertEqual(self.app.saved_plans_count(None), 1)      # the next look: one more try
            self.assertEqual((len(tries), pauses), (2, []))
            # The picker's own read (a request's thread) still waits a moment for the file, as ever.
            self.assertEqual(savedplans.read(self.logs_dir), ([], "unreadable"))
            self.assertEqual(len(pauses), savedplans.RETRIES)
        self.assertEqual(self.app.saved_plans_count(None), 2)

    def test_a_fault_in_the_count_never_stops_the_loop(self):
        self.keep(sim_plan("Here"))
        with mock.patch.object(self.app, "saved_plans_count", side_effect=RuntimeError("boom")):
            self.assertEqual(self.app._plans_shown(), 0)
            self.assertEqual(self.app._plans_shown(in_pass=True), 0)
            self.app._wait("Waiting for the game")
        self.assertEqual(self.count(), 0)
        self.assertEqual(self.app._plans_shown(), 1)

    def test_the_count_changes_nothing_on_disk(self):
        self.keep(sim_plan("Here"))
        before = folder_now(self.logs_dir)
        for now in (None, {"game": "sim", "track": TRACK, "cls": CLS}):
            self.assertEqual(self.app.saved_plans_count(now), 1)
        self.assertEqual(folder_now(self.logs_dir), before)


class ModeServerTests(unittest.TestCase):
    """The app in Track Guide Mode behind a real server: what the pages are given."""

    def serve(self, app):
        port = wiring.free_port()
        httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        return f"http://127.0.0.1:{port}"

    def get(self, base, path):
        with urllib.request.urlopen(base + path, timeout=5) as resp:
            return resp.read().decode("utf-8")

    def test_the_state_the_pages_poll(self):
        app = wiring.demo_app()
        wiring.run_demo(app, passes=3)
        base = self.serve(app)
        state = json.loads(self.get(base, "/api/state"))
        tg = state["track_guide"]
        self.assertIs(tg["on"], True)
        self.assertEqual(tg["status"], "disabled")                     # the demo race: a race, with other cars
        self.assertTrue(tg["reason"])
        self.assertIn(tg["status"], WORDS)
        self.assertEqual(state["saved_plans"], 0)
        self.assertEqual(json.loads(self.get(base, "/api/health"))["mode"], "track-guide")
        # Between sessions the view stays up, waiting.
        app._wait("Waiting for Le Mans Ultimate.")
        waiting = json.loads(self.get(base, "/api/state"))
        self.assertEqual((waiting["track_guide"]["on"], waiting["track_guide"]["status"]), (True, "waiting"))
        self.assertEqual(waiting["saved_plans"], 0)

    def test_in_race_engineer_mode_the_view_stays_hidden(self):
        app = wiring.demo_app(mode=wiring.ENGINEER, voice_on=False)
        seen = wiring.run_demo(app, passes=3)
        self.assertIsNone(seen[-1]["track_guide"])
        self.assertEqual(seen[-1]["saved_plans"], 0)
        app._wait("Waiting for the game")
        waiting = json.loads(app.state_json)
        self.assertNotIn("track_guide", waiting)
        self.assertEqual(waiting["saved_plans"], 0)

    def test_the_pages_as_served(self):
        base = self.serve(wiring.demo_app())
        for path in ("/", "/pit"):
            page = self.get(base, path)
            self.assertIn('<section id="tgm" hidden aria-live="polite"', page, path)
            self.assertIn("function drawTgm(tg, waiting)", page, path)
        for path in ("/stops", "/review", "/setup"):
            self.assertIn('<script src="/tabs.js" defer></script>', self.get(base, path), path)
        self.assertIn("Track Guide Mode is on", self.get(base, "/tabs.js"))
        self.assertIn(".tgm-cover{", self.get(base, "/tabs.css"))
        self.assertEqual(set(server.STATIC), {"/tabs.css", "/tabs.js"})    # no new file is served for it


class SourceTextTests(unittest.TestCase):
    def test_the_files_keep_their_line_endings_and_hold_nothing_personal(self):
        for name in ("race_engineer/web/index.html", "race_engineer/web/pit.html", "race_engineer/web/tabs.js",
                     "race_engineer/web/tabs.css", "race_engineer/server.py", "tests/test_trackguide_pages.py"):
            raw = (ROOT / name).read_bytes()
            self.assertNotIn(b"\n", raw.replace(b"\r\n", b""), name)   # no bare LF
            self.assertNotIn(b"192.168." + b"2.", raw, name)           # only the example address, if any
            self.assertNotIn(b"Users" + b"\\", raw, name)              # no home path


if __name__ == "__main__":
    unittest.main()
