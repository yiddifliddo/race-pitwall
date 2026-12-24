"""The rivals' pit stops on the Pit screen (web/pit.html, drawRivals).

In a race, in race engineer mode, the Pit screen has one short line for the class car ahead and one
for the class car behind, the same two cars as Main's rival line, by number only: "AHEAD #23 · IN THE
PITS · 1 stop · due lap 14 (est.)". Its pit state first (in the pits now, else boxed this lap), then
how many stops it has made, then its next stop as the undercut sums have it: "due lap 14", "(est.)"
when the lap is not from the car's own stints, "past its stop lap", "next stop not known". Hidden
outside a race, once the race is over, with no car on a side and always in Track Guide Mode. The page
only: the app sends nothing new, and nothing new is said.

The page is read as text (there is no browser here), as tests/test_pages.py reads it: the words for
each state are there and tried in the right order, and every field the lines read is one the Engineer
sends. The Engineer runs on the simulator: no game, no sound, no network.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_pages import code_only, css_rule, func  # noqa: E402
from test_undercut import undercut_sim  # noqa: E402

from race_engineer import undercut as uc  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402

WEB = ROOT / "race_engineer" / "web"
# What the lines read: from the car on that side (state["rivals"][side], engineer._update_rivals) and
# from its row in the undercut sums (state["undercut"]["rivals"], engineer rival_row).
SIDE_FIELDS = {"number", "in_pit", "stop_in_lap", "pit_stops"}
ROW_FIELDS = {"due_lap", "due_from", "overdue"}
MATCH_FIELDS = {"side", "number"}


def read(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def words(path: str) -> str:
    """A file of the repo as one line of words (the docs are wrapped; a page comment loses its "//")."""
    return " ".join((ROOT / path).read_text(encoding="utf-8").replace("//", " ").split())


class PitRivalsPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pit, cls.main = read("pit.html"), read("index.html")
        cls.next, cls.parts = func(cls.pit, "rivalNext"), func(cls.pit, "rivalParts")
        cls.draw, cls.fit = func(cls.pit, "drawRivals"), func(cls.pit, "fitRivals")
        # Everything of the block's script, its comment left out: the constants and the four functions.
        start = cls.pit.index("const RIVAL_SIDES")
        cls.script = code_only(cls.pit[start:cls.pit.index(cls.fit, start) + len(cls.fit)])
        cls.tick = cls.pit[cls.pit.index("async function tick"):cls.pit.index("setInterval(tick, 250)")]
        cls.markup = cls.pit[cls.pit.index('<div id="c-rivals">'):cls.pit.index('<!-- The car\'s condition')]


class WordsTests(PitRivalsPage):
    """What each line says, and in which order it is tried."""

    def test_a_line_for_the_class_car_ahead_and_one_for_the_car_behind(self):
        self.assertIn("const RIVAL_SIDES = [['ahead', 'AHEAD', 'c-rv-ahead'], ['behind', 'BEHIND', 'c-rv-behind']];",
                      self.pit)
        self.assertIn("for (const [side, label, id] of RIVAL_SIDES) {", self.draw)
        # The same two cars as Main's rival line: state.rivals.ahead and state.rivals.behind.
        self.assertIn("const sides = live && s.rivals ? s.rivals : {}", self.draw)
        self.assertIn("const who = sides[side], line = $(id);", self.draw)
        self.assertIn("const r = s.rivals || {}, side = (k, label) => r[k] ?", self.main)
        self.assertIn("side('ahead', 'Class ahead')", self.main)
        self.assertIn("side('behind', 'Class behind')", self.main)
        # "AHEAD #23": the side and the car's number, in bold, first on the line.
        self.assertIn("return [label + ' #' + who.number, pit, ", self.parts)
        self.assertIn("const out = [el('b', '', head)];", self.draw)

    def test_in_the_pits_is_tried_before_boxed_this_lap(self):
        self.assertIn("const pit = who.in_pit ? 'IN THE PITS' : who.stop_in_lap === 'rival' ? 'BOXED THIS LAP' : '';",
                      self.parts)
        # A lap with the player's own stop in it (stop_in_lap "player") is not the rival's stop.
        self.assertNotIn("'player'", self.script)
        self.assertEqual(self.script.count("stop_in_lap"), 1)
        # Main says "boxed" from the same field; "box" wording, never "pitted".
        self.assertIn("r[k].stop_in_lap === 'rival' ? ', boxed'", self.main)
        self.assertNotIn("pitted", self.script.lower())
        # In the pits now: on amber; boxed this lap: amber letters.
        self.assertIn("el('span', who.in_pit ? 'pits' : 'boxed', pit)", self.draw)
        self.assertIn("background:var(--warn)", css_rule(self.pit, "#c-rivals .pits"))
        self.assertIn("color:var(--warn)", css_rule(self.pit, "#c-rivals .boxed"))

    def test_how_many_stops_it_has_made(self):
        # "no stops", "1 stop", "2 stops": the game's count, as the timing table has it.
        self.assertIn("const made = who.pit_stops == null ? '' : who.pit_stops > 0 ? plural(who.pit_stops, 'stop') "
                      ": 'no stops';", self.parts)
        self.assertIn("const plural = (n, w) => n + ' ' + w + (n === 1 ? '' : 's');", self.pit)

    def test_the_next_stop_not_known_then_overdue_then_the_due_lap(self):
        order = [self.next.index(words) for words in (
            "if (!row) return '';",
            "if (row.due_lap == null) return 'next stop not known';",
            "if (row.overdue) return 'past its stop lap';",
            "return 'due lap ' + row.due_lap + (RIVAL_EST.includes(row.due_from) ? ' (est.)' : '');")]
        self.assertEqual(order, sorted(order))
        self.assertEqual(self.next.count("return"), 4)
        # Main's order is the same: not known, past its stop lap, the due lap.
        self.assertIn("r.due_lap == null ? ' stop not known'\n      : r.overdue ? ' past its stop lap: not known' "
                      ": ' due lap ' + r.due_lap + (FROM[r.due_from] || '')", self.main)

    def test_est_is_for_a_due_lap_not_from_the_cars_own_stints(self):
        self.assertIn("const RIVAL_EST = ['class', 'history'];", self.pit)
        # ... which are the sources the app itself words as an estimate (undercut.DUE_WORDS).
        est = {src for src, words in uc.DUE_WORDS.items() if words.startswith("est.")}
        self.assertEqual(est, {"class", "history"})
        self.assertEqual(set(uc.DUE_WORDS) - est, {"its stints"})
        self.assertIn("'class': ' (est., class)', 'history': ' (est., earlier races)'", self.main)

    def test_the_order_on_the_line(self):
        # The side and number, the pit state, the stops made, the next stop.
        self.assertIn("return [label + ' #' + who.number, pit, [made, rivalNext(row)].filter(Boolean).join(' · ')];",
                      self.parts)
        self.assertIn("const [head, pit, rest] = rivalParts(label, who, "
                      "rows.find(x => x.side === side && x.number === who.number));", self.draw)
        order = [self.draw.index(words) for words in (
            "const out = [el('b', '', head)];",
            "if (pit) out.push(document.createTextNode(' · '), el('span', who.in_pit ? 'pits' : 'boxed', pit));",
            "if (rest) out.push(document.createTextNode(' · ' + rest));",
            "line.replaceChildren(...out);")]
        self.assertEqual(order, sorted(order))

    def test_the_next_stop_is_that_cars_own_row_or_left_out(self):
        # The row of the undercut sums for that side and that car; with none (the player in the pits,
        # no plan yet, a car behind out of reach of the cover sums) the next stop is left out.
        self.assertIn("rows = live && s.undercut ? s.undercut.rivals || [] : [];", self.draw)
        self.assertIn("rows.find(x => x.side === side && x.number === who.number)", self.draw)
        self.assertTrue(self.next.startswith("function rivalNext(row) {\n  if (!row) return '';\n"), self.next[:80])
        self.assertNotIn("next_stop", self.script)                    # never the player's own plan

    def test_no_driver_name_no_pace_and_no_gap(self):
        for bad in ("driver", "name", "pace", "gap", "closing", "laps_apart", "fade", "stand"):
            self.assertNotIn(bad, self.script, bad)
        self.assertEqual(set(re.findall(r"\bwho\.([a-z_]+)\b", self.script)), SIDE_FIELDS)
        self.assertEqual(set(re.findall(r"\brow\.([a-z_]+)\b", self.script)), ROW_FIELDS)
        self.assertEqual(set(re.findall(r"\bx\.([a-z_]+)\b", self.script)), MATCH_FIELDS)

    def test_nothing_goes_in_as_html_and_nothing_is_sent_or_said(self):
        for bad in ("innerHTML", "insertAdjacentHTML", "outerHTML", "post(", "fetch(", "/api/", "speak", "voice"):
            self.assertNotIn(bad, self.script, bad)
        self.assertNotIn("<button", self.markup)                      # nothing to press
        self.assertNotIn("<a ", self.markup)


class HiddenTests(PitRivalsPage):
    """When the lines are not there, and that they take no room then."""

    def test_only_in_a_race_that_is_still_on_and_never_in_track_guide_mode(self):
        self.assertIn("const ses = s.session, guide = s.track_guide;", self.draw)
        self.assertIn("const live = !!ses && ses.race === true && !ses.finished && !(s.player || {}).finished "
                      "&& !(guide && guide.on);", self.draw)
        # Not live: no car on either side, so neither line and not the block.
        self.assertIn("const sides = live && s.rivals ? s.rivals : {}", self.draw)

    def test_a_side_with_no_car_is_hidden_and_the_block_with_neither(self):
        self.assertIn("line.style.display = who ? 'block' : 'none';\n    if (!who) continue;\n    any = true;", self.draw)
        self.assertIn("rivalsAny = any;\n  if (!any) $('c-rivals').style.display = 'none';", self.draw)
        self.assertIn("block.style.display = rivalsAny ? 'flex' : 'none';", self.fit)
        self.assertEqual(self.script.count("'flex'"), 1)              # shown in one place only
        # Hidden until there is a line to show, and no room taken while hidden.
        self.assertTrue(css_rule(self.pit, "#c-rivals").startswith("flex:none;display:none;"))
        self.assertIn("let rivalsAny = false;", self.pit)
        self.assertEqual(self.pit.count("hidden = false"), 1)          # the chequered flag's own, as before

    def test_it_is_looked_at_on_every_state_with_a_session_or_without(self):
        # Before the session's own drawing (which needs a session), after the track guide's view: a
        # state with no session (between sessions) hides the lines; an error in it stops nothing else.
        order = [self.tick.index(words) for words in (
            "try { drawTgm(s.track_guide, s.waiting); } catch (e) {}",
            "try { drawRivals(s); } catch (e) { rivalsAny = false; }",
            "if (s.session) { drawTop(s); drawCall(s);",
            "drawButtons(s); fitCall(); }")]
        self.assertEqual(order, sorted(order))
        self.assertEqual(self.pit.count("drawRivals(s)"), 2)           # the function and its one call

    def test_track_guide_mode_keeps_its_view_script_to_itself(self):
        # The track guide's own script (compared between Main and Pit by tests/test_trackguide_pages.py)
        # has nothing of this block in it, and the block is under the view like the rest of the page.
        view = self.pit[self.pit.index("// Track Guide Mode (state.track_guide"):self.pit.index("let busy = false, fails = 0;")]
        for words in ("rival", "RIVAL", "c-rv-"):
            self.assertNotIn(words, view)
        self.assertLess(self.pit.index('<div id="c-rivals">'), self.pit.index('<section id="tgm"'))
        self.assertIn("if (part.id !== 'tgm' && part.id !== 'chequered') part.inert = on;", self.pit)
        self.assertNotIn("tabsCall", self.pit)

    def test_written_only_when_the_words_change(self):
        self.assertIn("const key = JSON.stringify([head, pit, rest, !!who.in_pit]);\n"
                      "    if (key === rivalKeys[side]) continue;", self.draw)
        self.assertLess(self.draw.index("if (key === rivalKeys[side]) continue;"), self.draw.index("line.replaceChildren("))


class LayoutTests(PitRivalsPage):
    """Where the block is, and that the call and the buttons come first."""

    def test_a_block_of_its_own_under_the_gauges(self):
        self.assertIn('    <span class="s" id="g-limits-s"></span></div>\n</div>\n\n'
                      "<!-- The rivals' pit stops (drawRivals): the class car ahead and the class car behind, "
                      "a line each, in a race. -->\n"
                      '<div id="c-rivals">\n  <div id="c-rv-ahead"></div>\n  <div id="c-rv-behind"></div>\n</div>\n',
                      self.pit)
        order = [self.pit.index(part) for part in (
            '<div id="call">', '<div id="alerts">', '<div class="gauges">', '<div id="c-rivals">', '<div id="cond">',
            '<div id="offer">', '<div id="actions">', '<div id="said">', '<section id="tgm"')]
        self.assertEqual(order, sorted(order))
        for part in ("c-rivals", "c-rv-ahead", "c-rv-behind"):
            self.assertEqual(self.pit.count(f'id="{part}"'), 1, part)
        # Every id the script asks for is on the page.
        ids = set(re.findall(r'\bid="([^"]+)"', self.pit))
        self.assertLessEqual({"c-rivals", "c-rv-ahead", "c-rv-behind", "call"}, ids)
        self.assertEqual(sorted(set(re.findall(r"\$\('([^']+)'\)", self.script)) - ids), [])

    def test_the_warnings_row_is_as_it_was(self):
        self.assertIn('<div id="alerts">\n  <div id="c-warn"></div>\n  <div id="c-inc"></div>\n  <div id="c-uc"></div>\n'
                      '  <div id="c-traffic"></div>\n</div>', self.pit)
        self.assertIn("$('alerts').style.display = warn || ucText || tfText || incText ? 'flex' : 'none'", self.pit)

    def test_big_enough_to_read_at_a_glance(self):
        block = css_rule(self.pit, "#c-rivals")
        self.assertIn("font-size:clamp(18px,min(2.6vw,4vh),40px)", block)
        self.assertIn("font-weight:650", block)
        self.assertIn("flex-direction:column", block)                 # a line each, one under the other
        self.assertTrue(block.endswith("line-height:1.1"), block)
        # Never under the warnings' smallest size, nor over their largest.
        self.assertIn("font-size:clamp(18px,min(2.6vw,4.5vh),40px)", css_rule(self.pit, "#c-uc"))
        # At 960 x 540 (a 1080p projector at 200% scaling) the two lines are under a tenth of the screen.
        size = min(max(18, min(0.026 * 960, 0.04 * 540)), 40)
        self.assertLess(2 * 1.1 * size, 0.1 * 540)
        self.assertEqual(code_only(self.pit).count("container-type"), 1)   # the gauges only, as before

    def test_its_height_comes_off_the_call_and_the_gauges_not_the_buttons(self):
        # The page is a column of the screen's height: this row is of fixed height (flex:none), the
        # call box and the gauges give, and the rows under it (the offer, the buttons) stay put.
        self.assertTrue(css_rule(self.pit, "#c-rivals").startswith("flex:none;"))
        self.assertTrue(css_rule(self.pit, "#call").startswith("flex:1.5;min-height:0;"))
        self.assertTrue(css_rule(self.pit, ".gauges").startswith("flex:1;min-height:4.6em;"))
        self.assertEqual(css_rule(self.pit, "#actions"), "flex:none;display:flex;gap:1vw;align-items:stretch;flex-wrap:wrap")

    def test_the_call_comes_first_on_a_short_screen(self):
        # Measured at 960 x 540 with three warnings up: the two lines left the call box 11 points.
        # They give way while the call box, with them shown, has less than this share of the screen.
        self.assertIn("const RIVALS_CALL_MIN = 0.16;", self.pit)
        self.assertEqual(self.fit, "function fitRivals() {\n"
                                   "  const block = $('c-rivals');\n"
                                   "  block.style.display = rivalsAny ? 'flex' : 'none';\n"
                                   "  if (rivalsAny && $('call').clientHeight < RIVALS_CALL_MIN * window.innerHeight) "
                                   "block.style.display = 'none';\n}\n")
        # Looked at before the call box is fitted, on every update and when the window changes size.
        fit_call = func(self.pit, "fitCall")
        self.assertTrue(fit_call.startswith("function fitCall() {\n  fitRivals();\n  const box = $('call')"), fit_call[:90])
        self.assertIn("drawButtons(s); fitCall(); }", self.tick)
        self.assertIn("window.addEventListener('resize', fitCall);", self.pit)
        self.assertEqual(self.pit.count("fitRivals()"), 2)             # the function and its one call


class SentTests(unittest.TestCase):
    """Every field the lines read is one the Engineer sends, in a simulated race and outside one."""

    @classmethod
    def setUpClass(cls):
        # The race of tests/test_undercut.py: a class car just ahead of the player and others behind.
        sim, eng = undercut_sim(), Engineer(log_dir=None)
        cls.seen, cls.pairs, cls.states = {}, [], 0
        for _ in range(4000):
            sim.step(0.5)
            state = eng.update(sim.snapshot())
            sim.follow(eng.orders)
            cls.states += 1
            cls.race = state["session"]["race"]
            for row in (state.get("undercut") or {}).get("rivals") or []:
                car = (state["rivals"] or {}).get(row["side"])
                if row["side"] in ("ahead", "behind") and car:
                    cls.pairs.append((row["side"], row["number"], car["number"]))
                    cls.seen.setdefault(row["side"], (row, car))
            if len(cls.seen) == 2 or sim.finished:
                break

    def test_both_sides_were_seen_in_the_race(self):
        self.assertIs(self.race, True)
        self.assertEqual(set(self.seen), {"ahead", "behind"}, self.states)

    def test_the_cars_fields(self):
        for side, (_, car) in self.seen.items():
            with self.subTest(side=side):
                self.assertLessEqual(SIDE_FIELDS, set(car))
                self.assertIsInstance(car["in_pit"], bool)
                self.assertIsInstance(car["pit_stops"], int)
                self.assertIn(car["stop_in_lap"], (None, "rival", "player"))
                self.assertTrue(str(car["number"]))

    def test_the_rows_fields(self):
        for side, (row, _) in self.seen.items():
            with self.subTest(side=side):
                self.assertLessEqual(ROW_FIELDS | MATCH_FIELDS, set(row))
                self.assertIsInstance(row["overdue"], bool)
                self.assertIn(row["due_from"], (None, *uc.DUE_WORDS))
                self.assertTrue(row["due_lap"] is None or isinstance(row["due_lap"], int))
                self.assertEqual(row["due_lap"] is None, row["due_from"] is None)   # no lap, no source

    def test_the_row_for_a_side_is_the_car_shown_on_that_side(self):
        # The page takes the row by its side and its number: in every state of the race the row
        # called "ahead" (and "behind") was the very car state["rivals"] had on that side.
        self.assertTrue(self.pairs)
        self.assertEqual([p for p in self.pairs if p[1] != p[2]], [])

    def test_outside_a_race_the_state_says_so(self):
        # Practice: there are cars either side (by best lap) but it is not a race, so no lines.
        sim, eng = Simulator(race_minutes=10, seed=1, session=1), Engineer(log_dir=None)
        state = None
        for _ in range(240):
            sim.step(0.5)
            state = eng.update(sim.snapshot())
        self.assertIs(state["session"]["race"], False)
        self.assertTrue(any(state["rivals"].values()))
        draw = func(read("pit.html"), "drawRivals")
        self.assertIn("ses.race === true", draw)


class NoRowTests(unittest.TestCase):
    """When the next stop is left out, as the docs tell it: the car behind has a row only from the cover
    sums, and they run only while the player has a stop to make."""

    @classmethod
    def setUpClass(cls):
        # A 20-minute race needs no stop: from the first plan on the player has no stop left to make
        # (next_stop phase "done"), with a class car ahead and one behind.
        sim, eng = Simulator(race_minutes=20, seed=3), Engineer(log_dir=None)
        cls.done = []
        for _ in range(4000):
            sim.step(0.5)
            state = eng.update(sim.snapshot())
            sim.follow(eng.orders)
            cars, rows = state["rivals"] or {}, (state.get("undercut") or {}).get("rivals") or []
            if state["session"]["race"] and (state.get("next_stop") or {}).get("phase") == "done" \
                    and not state["player"]["in_pit"] and cars.get("ahead") and cars.get("behind"):
                cls.done.append({side: any(r["side"] == side and r["number"] == cars[side]["number"] for r in rows)
                                 for side in ("ahead", "behind")})
            if len(cls.done) >= 200 or sim.finished:
                break

    def test_with_no_stop_left_the_car_behind_has_no_row_and_the_car_ahead_has(self):
        self.assertGreaterEqual(len(self.done), 200)
        self.assertEqual([d for d in self.done if d["behind"]], [])
        self.assertTrue(all(d["ahead"] for d in self.done))

    def test_the_docs_say_when_the_next_stop_is_left_out(self):
        manual, log, page = words("docs/USER-MANUAL.md"), words("CHANGELOG.md"), words("race_engineer/web/pit.html")
        # In the pits and before a plan, for either car; for the car behind, with no stop left as well.
        self.assertIn("For either car: while you are in the pits, and before there is a plan", manual)
        self.assertIn("For the car behind only: once you have no stop left to make (after your last stop, or in "
                      "a race you run without one), and while it is too far back to matter to your stop.", manual)
        self.assertIn("you are in the pits, there is no plan yet, or, for the car behind only, you have no stop left "
                      "to make or it is too far back to matter to your stop.", log)
        self.assertIn("and for the car behind (its row comes from the cover sums, which run only while the player "
                      "has a stop to make) also once the player has no stop left", page)
        # (The first wording gave the car behind one reason only.)
        for text in (manual, log):
            self.assertNotIn("the car behind is too far back to matter to your stop)", text)
        self.assertNotIn("for a car behind that is too far back to matter to your stop", manual)


class RoomDocsTests(unittest.TestCase):
    """When the lines give way, as the docs and the page's own comment tell it: the call boxes measured
    on the app's own page (Ask Bernie and three plan buttons in the row of buttons) against the limit.
    There is no browser here: the figures are the ones written in the page's comment, so a new limit
    fails here until the page is measured again and the docs are put right."""

    @classmethod
    def setUpClass(cls):
        cls.manual, cls.log = words("docs/USER-MANUAL.md"), words("CHANGELOG.md")
        cls.page = words("race_engineer/web/pit.html")
        cls.share = float(re.search(r"const RIVALS_CALL_MIN = ([0-9.]+);", read("pit.html")).group(1))

    def test_the_measured_call_boxes_are_in_the_pages_comment(self):
        self.assertIn("Measured on the app's own page, with Ask Bernie and three plan buttons in the row of buttons. "
                      "At 960 x 540 that is 86 points: the lines stay with no warning (the box has 123) and give way "
                      "to one row of warnings (82) or more (two: 41); the undercut line alone, when it fits one row, "
                      "still leaves them (90), and so does one row of warnings with one or two plan buttons (105). "
                      "At 1280 x 720 (115 points) they stay with one row (146) and give way to two (91); at "
                      "1920 x 1080 the box still has 251 with three rows up.", self.page)
        # (The first comment was measured on a page with no Ask Bernie button: 132, 97 and 56.)
        self.assertNotIn("and with one (97)", self.page)

    def test_the_figures_are_on_the_side_of_the_limit_the_docs_say(self):
        # The call box with the lines shown, in points: shown when it is at least the limit.
        for height, stay, go in ((540, (123, 90, 105), (82, 41, 11)), (720, (146,), (91,)), (1080, (251,), ())):
            limit = self.share * height
            with self.subTest(height=height):
                self.assertTrue(all(box >= limit for box in stay), limit)
                self.assertTrue(all(box < limit for box in go), limit)
        self.assertEqual((int(self.share * 540), int(self.share * 720)), (86, 115))   # as the comment has them
        self.assertLess(abs(self.share - 1 / 6), 0.01)                # "about a sixth of the screen's height"

    def test_the_docs_say_one_row_of_warnings_on_a_short_screen(self):
        self.assertIn("they give way whenever they would leave the call less than about a sixth of the screen's "
                      "height, and come back when there is room again", self.manual)
        self.assertIn("with three plan buttons: as soon as a row of warnings is showing (the red warning, your own "
                      "incident or the traffic row).", self.manual)
        self.assertIn("The amber undercut line on its own, when it fits one row, still leaves them, and so does one "
                      "row of warnings with only one or two plan buttons.", self.manual)
        self.assertIn("On a 720-point screen (1280 by 720): with two rows of warnings or more.", self.manual)
        self.assertIn("On a full 1080-point screen (1920 by 1080) they stay, three rows of warnings included.",
                      self.manual)
        self.assertIn("A phone held on its side has no room for them at all.", self.manual)
        self.assertIn("the lines give way while they would leave the big call less than about a sixth of the screen's "
                      "height, and come back when there is room. On a short screen (540 points tall) with three plan "
                      "buttons that is while a row of warnings is showing, on a 720-point screen while two rows are, "
                      "and a phone held on its side has no room for them.", self.log)
        # (Not "two or more rows" on a short screen: with the app's own row of buttons one row is enough.)
        for text in (self.manual, self.log):
            self.assertNotIn("give way while two or more rows of warnings are showing", text)

    def test_the_docs_say_what_boxed_this_lap_and_the_count_need(self):
        # "BOXED THIS LAP" only for a car that was on that side a lap earlier (engineer._update_rivals keeps
        # stop_in_lap for the same car at two line crossings); the count is the game's, stop in progress or not.
        self.assertIn("It is only shown for a car that was already next to you a lap earlier", self.manual)
        self.assertIn('so "IN THE PITS · 1 stop" can be a car making its first stop.', self.manual)
        self.assertIn("only for a car that was on that side at the line a lap earlier too", self.page)


if __name__ == "__main__":
    unittest.main()
