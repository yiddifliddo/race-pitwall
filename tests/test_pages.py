"""The screens are plain HTML with a little script and no test runner of their own. These
checks only make sure the words for each state are there and tried in the right order, and
that every piece of the state the script reads is something the Engineer sends."""
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer import server
from race_engineer.engineer import Engineer
from race_engineer.simulator import Simulator

WEB = Path(__file__).resolve().parents[1] / "race_engineer" / "web"


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pit = (WEB / "pit.html").read_text(encoding="utf-8")
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")
        sim, eng = Simulator(race_minutes=10, seed=1), Engineer(log_dir=None)
        for _ in range(400):
            sim.step(0.5)
            cls.state = eng.update(sim.snapshot())

    def test_pit_page_tries_the_tyre_warning_before_no_stop_needed(self):
        warn = self.pit.index("n.phase === 'done' && n.tyre_risk")
        self.assertLess(warn, self.pit.index("'No stop needed'"))
        self.assertIn("'Tyre warning'", self.pit[warn:warn + 400])
        self.assertEqual(self.pit.count("No stop needed"), 2)        # the comment and the one honest use

    def test_pit_page_has_the_finish_states_ahead_of_everything_live(self):
        done, flag, live = (self.pit.index(s) for s in ("head = 'Finished'", "head = 'Chequered flag'", "!n.source"))
        self.assertLess(done, flag)
        self.assertLess(flag, live)
        self.assertIn("plural(p.laps_done, 'lap')", self.pit)

    def test_main_page_shows_the_finish(self):
        for words in ("finished: ['', 'Finished']", "laps were left in the car at the finish", "As the car ${"):
            self.assertIn(words, self.main)

    def test_every_player_field_the_pages_read_is_sent(self):
        sent = set(self.state["player"])
        for page in (self.pit, self.main):
            for key in set(re.findall(r"\bp\.([a-z_0-9]+)\b", page)) & {
                    "finished", "laps_done", "race_laps", "burn_laps", "avg_lap_from", "avg_lap_s", "lap",
                    "laps_to_finish", "fuel_per_lap", "laps_left", "status", "advice"}:
                self.assertIn(key, sent)
        for key in ("finished", "laps_done", "burn_laps", "avg_lap_from"):
            self.assertIn("p." + key, self.main + self.pit)

    def test_main_page_shows_a_dash_for_a_gap_that_is_not_known(self):
        # In the timing table and in the line about the cars ahead and behind: never "+0.0" or "– s".
        # Outside a race (gap_from 'best_lap') the gaps are best-lap differences, to the thousandth.
        self.assertIn("c.gap_s == null ? '–' : '+' + num(c.gap_s, c.gap_from === 'best_lap' ? 3 : 1)", self.main)
        self.assertIn("r[k].gap_s == null ? '–' : r[k].gap_from === 'best_lap' ? num(r[k].gap_s, 3) + ' s on best lap'"
                      " : num(r[k].gap_s) + ' s'", self.main)
        self.assertEqual(self.main.count("num(c.gap_s"), 1)
        self.assertEqual(self.main.count("num(r[k].gap_s"), 2)
        self.assertIn("head.textContent = best ? 'Best gap' : 'Gap';", self.main)
        self.assertIn("c.place === 1 ? (best ? 'Fastest' : 'Leader')", self.main)

    def test_main_page_only_shows_a_closing_rate_that_was_sent(self):
        self.assertIn("r[k].closing_s_per_lap == null ? ''", self.main)
        rival = next(r for r in self.state["rivals"].values() if r)
        for key in set(re.findall(r"\br\[k\]\.([a-z_0-9]+)\b", self.main)):
            self.assertIn(key, rival)
        row = self.state["cars"][0]
        for key in set(re.findall(r"\bc\.([a-z_0-9]+)\b", self.main)) & {
                "gap_s", "gap_laps", "place", "in_pit", "last_lap_s", "sectors", "sector_flags", "pit_stops",
                "number", "driver", "cls", "id", "x", "y", "speed_kph"}:
            self.assertIn(key, row)

    def test_main_page_shows_the_players_best_sectors_when_there_are_some(self):
        self.assertIn("s.player.best_sectors || []", self.main)
        self.assertIn("bs.some(b => b != null)", self.main)
        best = self.state["player"]["best_sectors"]
        self.assertEqual(len(best), 3)
        self.assertTrue(all(isinstance(b, float) for b in best))     # 200 s into a simulated race
        self.assertNotIn("best_sectors", self.pit)                    # nothing new on the pit screen

    def test_main_page_takes_the_pit_lane_word_from_the_state(self):
        self.assertEqual(self.state["pit_times"]["pit_lane_loss_source"], "assumed")
        self.assertIn("LANE_FROM[pt.pit_lane_loss_source] || 'assumed'", self.main)
        self.assertIn("measured: 'measured from your stops'", self.main)


class PitPageOrderTests(unittest.TestCase):
    """What the big call on the driving screen tries first. Each of these once told the driver to
    carry on ("No stop needed", "No plan yet") when the car needed something else."""

    @classmethod
    def setUpClass(cls):
        cls.pit = (WEB / "pit.html").read_text(encoding="utf-8")
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")
        start = cls.pit.index("function drawCall")
        cls.call = cls.pit[start:cls.pit.index("\nfunction ", start + 10)]

    def test_a_failed_tyre_is_called_before_any_plan_and_before_there_is_one(self):
        failed = self.call.index("else if (failed.length)")
        self.assertLess(self.call.index("head = 'Chequered flag'"), failed)      # nothing live once the flag is out
        self.assertLess(failed, self.call.index("!n.source"))                    # before "No plan yet"
        self.assertLess(failed, self.call.index("head = 'No stop needed'"))
        self.assertIn("head = 'BOX THIS LAP'", self.call[failed:failed + 220])   # the owner's "box" wording
        self.assertIn("!p.in_pit && s.tyres ? s.tyres.failed", self.call)        # not while already in the pits
        self.assertIn("' tyre has failed' : ' tyres have failed'", self.pit)

    def test_a_plan_that_needs_fuel_saved_is_not_shown_as_no_stop_needed(self):
        save = self.call.index("n.phase === 'done' && saving")
        self.assertLess(save, self.call.index("head = 'No stop needed'"))
        self.assertIn("head = 'Save fuel'", self.call[save:save + 300])
        self.assertIn("n.save.fuel_target", self.call[save:save + 400])
        # Decided by the plan, not by what is still to find: once the driver is on the target the
        # saving is still what makes it last (it once switched to "No stop needed" a quarter-lap in).
        self.assertIn("const saving = !!(n.save && n.save.fuel_target != null)", self.call)
        self.assertNotIn("still_to_find_pct > 0.2;", self.call)

    def test_box_now_is_shown_whether_or_not_a_plan_is_locked(self):
        box_now = self.call.index("n.phase === 'box' && n.laps_until == null")
        self.assertLess(self.call.index("p.in_pit && (!n.source"), box_now)
        self.assertLess(box_now, self.call.index("head = 'No plan yet'"))    # no source: it used to stop here
        self.assertIn("head = 'BOX NOW'", self.call[box_now:box_now + 120])
        self.assertEqual(self.call.count("head = 'BOX NOW'"), 1)

    def test_box_now_has_no_then_to_the_finish(self):
        # "BOX NOW" (the car cannot do another lap) has no stop lap, so nothing comes "then".
        then = self.call.index("'then to the finish'")
        self.assertIn("n.laps_until != null", self.call[self.call.rindex("if (", 0, then):then])
        start = self.main.index("function drawGuide")
        guide = self.main[start:self.main.index("\nfunction ", start + 10)]
        then = guide.index("'Then to the finish'")
        self.assertIn("g.phase === 'box' && g.laps_until == null", guide[guide.rindex("$('g-then')", 0, then):then])

    def test_the_pit_screen_says_no_fuel_when_the_litres_round_to_nothing(self):
        # As the voice does (pitcalls.take_words): never "Fuel +0 L".
        start = self.pit.index("function takeText")
        body = self.pit[start:self.pit.index("\n}", start)]
        self.assertIn("'No fuel'", body)
        self.assertIn("num(t.add_l, 0)", body)
        main = (Path(server.WEB) / "index.html").read_text(encoding="utf-8")   # the main screen agrees
        start = main.index("function takeText")
        self.assertIn("'No fuel'", main[start:main.index("\n}", start)])
        # A practice data run's fill on a car without virtual energy: "Fuel, full tank", as the voice says.
        self.assertIn("t.full_tank && Number(litres) > 0 ? 'Fuel: full tank'", body)
        self.assertIn("t.full_tank && Number(litres) > 0 ? 'Fuel: full tank'", main[start:main.index("\n}", start)])

    def test_both_pages_say_when_the_data_has_stopped(self):
        self.assertIn("s.error ? 'Data stopped: ' + s.error", self.pit)
        self.assertIn("s.error ? 'Data stopped: ' + s.error", self.main)

    def test_standing_in_the_pits_is_not_no_plan_yet(self):
        pits = self.call.index("p.in_pit && (!n.source || n.phase === 'done')")
        self.assertLess(pits, self.call.index("head = 'No plan yet'"))
        self.assertIn("head = 'In the pits'", self.call[pits:pits + 120])

    def test_a_car_out_of_the_race_early_is_stopped_not_finished(self):
        self.assertIn("if (p.stopped_early) { head = 'Stopped'", self.call)
        for page in (self.pit, self.main):
            self.assertIn("stopped_early ? 'Stopped' : 'Finished'", page)
        self.assertIn("laps were left in the car when it stopped", self.main)
        self.assertIn("p.stopped_early ? 'When it stopped, after ' : 'At the finish, after '", self.pit)

    def test_the_first_fuel_figure_is_marked_as_an_early_estimate(self):
        self.assertIn("p.burn_provisional && !p.finished ? ' (early estimate)' : ''", self.pit)

    def test_the_state_carries_what_these_words_read(self):
        sim, eng = Simulator(race_minutes=10, seed=1), Engineer(log_dir=None)
        for _ in range(300):
            sim.step(0.5)
            state = eng.update(sim.snapshot())
        self.assertIn("stopped_early", state["player"])
        self.assertIn("burn_provisional", state["player"])
        self.assertIn("save", state["next_stop"])
        self.assertIn("failed", state["tyres"])

    def test_the_call_box_shrinks_to_fit_its_lines(self):
        # A driver change, where the car comes out, a warning and an undercut line together were
        # taller than the box at 1280x720: the headline covered the top bar and the fuel ratio
        # warning was drawn under the gauges. Now everything in the box is scaled to fit it, and
        # the warnings have a full-size row of their own between the box and the gauges.
        self.assertIn('<div id="call"><div id="call-in">', self.pit)
        box = self.pit[self.pit.index('<div id="call">'):self.pit.index('<div class="gauges">')]
        self.assertLess(box.index("</div></div>"), box.index('<div id="alerts">'))
        self.assertLess(box.index('<div id="alerts">'), box.index('<div id="c-warn">'))
        self.assertIn("$('alerts').style.display = warn || ucText || tfText || incText ? 'flex' : 'none'", self.pit)
        self.assertIn("#c-head{font-size:clamp(44px,min(11.5vw,17vh),190px)", self.pit)
        self.assertRegex(self.pit, r"#call\{[^}]*overflow:hidden")
        start = self.pit.index("function fitCall")
        fit = self.pit[start:self.pit.index("\n}", start)]
        self.assertIn("inner.offsetHeight", fit)
        self.assertIn("'scale(' + k.toFixed(3) + ')'", fit)
        self.assertIn("drawButtons(s); fitCall(); }", self.pit)
        self.assertIn("window.addEventListener('resize', fitCall)", self.pit)

    def test_every_warning_is_shown_not_just_the_first(self):
        # A low fuel ratio once hid the pit menu's DRIVER advice on the driving screen.
        # (A car without virtual energy: the pit menu's FUEL setting too low is one of them, menufuel.py;
        # iRacing's fuel not ticked says so in its place.)
        self.assertIn("[n.warning, ratioLow ? 'Fuel ratio too low: set ' + num(p.ratio_recommended, 2) : '',\n"
                      "                menuFuelLow ? (p.menu_fuel_ticked === false ? 'Pit menu fuel not ticked: set ' + p.menu_fuel_rec\n"
                      "                               : 'Pit menu fuel too low: set ' + p.menu_fuel_rec) : '', menu, tyreMenu]\n"
                      "    .filter(Boolean).join(' · ')", self.call)

    def test_plan_buttons_are_not_rebuilt_when_only_their_words_change(self):
        # A tap landing while the buttons were rebuilt (a new pit lap or time) was lost.
        start = self.pit.index("function drawButtons")
        body = self.pit[start:self.pit.index("\n}", start)]
        self.assertIn("const key = JSON.stringify([all.map(p => [p.id, p.key, p.name]), locked, rec, v.on, v.available])",
                      body)
        self.assertIn("if (d.textContent !== detail(p)) d.textContent = detail(p)", body)

    def test_main_page_panels_are_never_drawn_over_each_other(self):
        # At 1280x720 a fuel-ratio team car's Fuel panel ran into the Tyres panel and the Drivers
        # table covered the tyres. Panels that must show what they hold keep their height; a
        # column taller than the screen scrolls.
        self.assertIn(".col{display:flex;flex-direction:column;gap:10px;min-height:0;min-width:0;overflow-y:auto}",
                      self.main)
        self.assertIn(".panel.fit{min-height:auto}", self.main)
        for head in ("<h2>Fuel and energy", "<h2>Tyres", "<h2>Drivers", "<h2>Strategy", "<h2>Weather"):
            opening = self.main[self.main.rindex("<section", 0, self.main.index(head)):self.main.index(head)]
            self.assertIn(" fit", opening.split(">")[0], head)


class WeatherPageTests(unittest.TestCase):
    """The weather on the three pages: every field they read is one the Engineer sends."""

    @classmethod
    def setUpClass(cls):
        cls.pit = (WEB / "pit.html").read_text(encoding="utf-8")
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")
        cls.review = (WEB / "review.html").read_text(encoding="utf-8")
        sim, eng = Simulator(race_minutes=20, seed=3, weather="rain-at:1:0.8"), Engineer(log_dir=None)
        while sim.t < 12 * 60:
            sim.step(0.5)
            cls.state = eng.update(sim.snapshot())
        cls.laps = eng.lap_log

    def test_every_weather_field_the_pages_read_is_sent(self):
        sent = set(self.state["weather"])
        for page in (self.pit, self.main):
            fields = set(re.findall(r"\bw\.([a-z_]+)\b", page[page.index("const w = s.weather"):]))
            fields -= {"length"}
            self.assertTrue(fields)
            self.assertLessEqual(fields, sent, fields - sent)
        self.assertIn("rain_since_s", self.main)
        self.assertLessEqual({"history", "dry_line", "wind_mph", "trend", "drying"}, sent)

    def test_every_tyre_field_the_main_page_reads_is_sent(self):
        row = self.state["cars"][0]
        for key in set(re.findall(r"\bc\.(compound[a-z_]*)\b", self.main)):
            self.assertIn(key, row)
        weather = self.main[self.main.index("function drawWeather"):self.main.index("function drawTyres")]
        tyres = self.main[self.main.index("function drawTyres"):self.main.index("function drawStrategy")]
        for key in set(re.findall(r"\bcp\.([a-z_]+)\b", weather)):
            self.assertIn(key, self.state["compounds"])
        for key in set(re.findall(r"\bcp\.([a-z_]+)\b", tyres)):          # there, cp is compounds.player
            self.assertIn(key, self.state["compounds"]["player"])
        self.assertIn("wear_from", self.state["tyres"])
        self.assertIn("burn_from", self.state["player"])
        self.assertIn("p.burn_from === 'history'", self.main)
        self.assertIn("<th title=\"Tyres: S slicks, I intermediates, W wets", self.main)

    def test_the_main_page_weather_panel_and_chip(self):
        for el in ('id="h-wx"', 'id="weather-panel"', 'id="w-spark"', 'id="w-rain"', 'id="w-wet"', 'id="w-temp"',
                   'id="w-cars"', 'id="w-compounds"'):
            self.assertIn(el, self.main)
        self.assertIn("'wind ' + num(w.wind_mph, 0) + ' mph'", self.main)       # mph, never km/h
        self.assertNotIn("km/h", self.main[self.main.index("function drawWeather"):self.main.index("function drawTyres")])
        self.assertIn("drawWeather(s)", self.main)
        self.assertIn("$('weather-panel').style.display = w ? '' : 'none'", self.main)   # no weather: no panel

    def test_the_pit_screen_has_one_short_weather_line(self):
        self.assertEqual(self.pit.count('id="h-wx"'), 1)
        self.assertEqual(len(re.findall(r"weather|w-[a-z]+\"", self.pit[:self.pit.index("<script>")], re.I)), 0)
        body = self.pit[self.pit.index("const w = s.weather"):self.pit.index("function drawCall")]
        self.assertIn("wx.style.display = w ? '' : 'none'", body)                  # hidden with no weather
        self.assertIn("wx.className = 'chip' + (wet ? ' warn' : '')", body)       # amber while wet
        # The longest it can be: the longest rain words, a percentage and an arrow.
        self.assertLessEqual(len("Heavy rain 100% ↑"), 20)
        self.assertNotIn("forecast", self.pit.lower())

    def test_the_review_page_shows_the_conditions(self):
        for words in ("<th class=\"l\">Conditions</th>", "<th>Rain %</th>", "<th>Wet %</th>", "<th>Track °C</th>",
                      "<th class=\"l\">Tyre</th>", "tr.wet td{", "x.conditions", "l.wetness >= 0.10"):
            self.assertIn(words, self.review)
        for key in ("rain", "wetness", "track_temp_c", "compound_cat", "compound"):
            self.assertIn(key, self.laps[-1])
            self.assertIn("l." + key, self.review)
        self.assertGreater(self.laps[-1]["wetness"], 0.1)


def code_only(page: str) -> str:
    """A page without its comments (HTML, CSS and JavaScript), for what it can actually show."""
    page = re.sub(r"<!--.*?-->", "", page, flags=re.S)
    page = re.sub(r"/\*.*?\*/", "", page, flags=re.S)
    return re.sub(r"(?m)(^|\s)//[^\n]*", r"\1", page)


class UpdatePageTests(unittest.TestCase):
    """Updates are on the Setup page (/setup) and in the start window; Main shows no version and no update
    news at all, only the plain Setup chip. Garage only, and never server text put in as HTML."""

    @classmethod
    def setUpClass(cls):
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")
        cls.setup = (WEB / "setup.html").read_text(encoding="utf-8")
        cls.pit = (WEB / "pit.html").read_text(encoding="utf-8")
        cls.review = (WEB / "review.html").read_text(encoding="utf-8")

    def test_nothing_about_updates_on_the_pit_screen_or_the_review(self):
        for page in (self.pit, self.review):
            for words in ("/api/update", "Update ready", "upd-", "Updated to"):
                self.assertNotIn(words, page)

    def test_the_setup_page_has_every_update_part(self):
        for part in ('id="upd-card"', 'id="upd-news"', 'id="upd-panel"', 'id="u-mode"',
                     'data-choice="keep"', 'data-choice="tell"', 'data-choice="off"', 'id="un-tell"',
                     "Keep that", "Just tell me", "Never check", "Updated to ", 'id="u-link"',
                     'id="u-download"', 'id="u-install"', 'id="u-skip"', 'id="u-check"', 'id="u-back"'):
            self.assertIn(part, self.setup)
        # The Updates panel comes after the Claude link panel.
        self.assertLess(self.setup.index('id="claude-panel"'), self.setup.index('id="upd-panel"'))

    def test_main_has_no_version_and_no_update_news(self):
        # The owner: no version on the start-up screen. Update news is on /setup and in the start window.
        for gone in ('id="upd-card"', 'id="upd-news"', 'id="upd-panel"', 'id="u-mode"', 'id="u-install"',
                     "data-choice=", "postUpdate", "u-msg", "h-upd", "updHint", "pollUpdate", "drawUpdate",
                     "UPD_VERSION", "/api/update", "Updated to", "Update undone", "Update problem",
                     "Updates are on", "Back on ", " ready: ", " out: ", "u.latest", "u.ready"):
            self.assertNotIn(gone, self.main)
        code = code_only(self.main)
        self.assertNotIn("version", code.lower())
        self.assertNotRegex(code, r"\d+\.\d+\.\d+")      # no version number written into the page either
        # The plain Setup chip stays: no version, no news, just the way in.
        self.assertIn('<a class="chip" id="h-setup" href="/setup" title="The voice, the Claude link, updates and '
                      'the Stream Deck key">Setup</a>', self.main)

    def test_hidden_while_a_session_is_live(self):
        for page in (self.main, self.setup):
            self.assertIn("const live = !!(s.session && !s.waiting);", page)
        self.assertIn("if (liveSession) { if (upd) { upd = null; drawUpdate(); } return; }", self.setup)
        self.assertIn("show = !!u && !u.hidden && !liveSession", self.setup)

    def test_no_server_text_as_html_and_only_the_projects_own_links(self):
        for page in (self.main, self.setup):
            self.assertNotIn("innerHTML", page)
            self.assertNotIn("insertAdjacentHTML", page)
            self.assertNotIn("document.write", page)
        self.assertIn("startsWith(UPD_REPO + 'issues/new?')", self.setup)
        self.assertIn("const UPD_REPO = 'https://github.com/yiddifliddo/race-pitwall/';", self.setup)
        self.assertIn("'noopener,noreferrer'", self.setup)

    def test_the_setup_page_keeps_the_panels_rules(self):
        # "manual" (cannot be fetched for you) and "available" link to the release page, built from the
        # project's own address, never from server text.
        self.assertIn("(u.state === 'manual' || u.state === 'available') ? notesLink(u.latest) : null", self.setup)
        self.assertIn('id="u-link" style="display:none;color:var(--text2)" target="_blank" rel="noopener noreferrer"',
                      self.setup)
        # "Install on the race PC." only for the download: a source run is updated with git pull.
        self.assertIn("if (!can && u.kind === 'packaged' && (u.state === 'ready' || u.state === 'available'))",
                      self.setup)
        # "Paused" is never shown: the whole panel hides while a game runs.
        self.assertNotIn("paused: 'Paused'", self.setup)
        self.assertNotIn("h-upd", self.setup)

    def test_install_and_go_back_ask_first(self):
        self.assertRegex(self.setup, r"confirm\(`Install \$\{upd\.ready\} now\?")
        self.assertRegex(self.setup, r"confirm\(`Go back to \$\{upd\.previous\}\?")


class SetupPageTests(unittest.TestCase):
    """The set-up (voice, Claude link, updates, Stream Deck) is off the Main screen: in the start window,
    and on /setup (for a tablet, or the console race engineer)."""

    @classmethod
    def setUpClass(cls):
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")
        cls.setup = (WEB / "setup.html").read_text(encoding="utf-8")

    def test_main_always_links_to_the_setup_page(self):
        # A tablet or the console race engineer has no start window: Main's top bar always has a plain
        # Setup link before a session (no version, no update news), and hides it once a session is live.
        self.assertIn('<a class="chip" id="h-setup" href="/setup"', self.main)
        self.assertIn(">Setup</a>", self.main)
        head = self.main[self.main.index("<header>"):self.main.index("</header>")]
        self.assertIn('id="h-setup"', head)
        self.assertNotIn("h-upd", head)
        self.assertNotIn('id="h-setup" href="/setup" style="display:none"', self.main)
        self.assertIn("function drawSetupChip() { $('h-setup').style.display = liveSession ? 'none' : ''; }",
                      self.main)
        # It follows the session at once: hidden when it goes live, back when it ends.
        self.assertIn("if (live !== liveSession) { liveSession = live; drawSetupChip(); }", self.main)

    def test_main_has_no_set_up_panels(self):
        for gone in ('id="voice-panel"', 'id="claude-panel"', 'id="upd-panel"', 'id="sd-panel"', 'id="upd-card"',
                     'id="upd-news"', 'id="v-test"', 'id="c-add"', 'id="u-install"', 'id="sd-copy"',
                     'id="c-tick"', "drawVoice", "drawClaude", "drawStreamDeck", "/api/voice", "/api/claude",
                     "/api/streamdeck", ".ucard"):
            self.assertNotIn(gone, self.main)
        # What stays on Main for racing: the panels, the Practice Session button, the plan guide. Ask
        # Bernie is on the Pit screen, not Main.
        for kept in ('id="team-panel"', 'id="weather-panel"', 'id="practice"', 'id="ps-go"', 'id="guide"'):
            self.assertIn(kept, self.main)
        for gone in ('id="bernie"', 'id="bn-on"', 'id="bn-ask"'):
            self.assertNotIn(gone, self.main)

    def test_every_id_the_script_uses_is_on_the_page(self):
        # A panel moved off a page must take its script with it: a $('id') left behind throws, and on
        # Main that would stop the whole tick.
        for name, page in (("index.html", self.main), ("setup.html", self.setup)):
            ids = set(re.findall(r'\bid="([^"]+)"', page))
            used = set(re.findall(r"\$\('([^']+)'\)", page))
            self.assertTrue(used, name)
            self.assertEqual(sorted(used - ids), [], name)

    def test_the_setup_page_has_them_all(self):
        for part in ('id="voice-panel"', 'id="claude-panel"', 'id="upd-panel"', 'id="sd-panel"', 'id="v-test"',
                     'id="c-add"', 'id="u-install"', 'id="sd-copy"', "fetch('/api/state')", "<title>Race engineer: setup",
                     '<link rel="icon" href="/favicon.ico">', '<link rel="stylesheet" href="/tabs.css">'):
            self.assertIn(part, self.setup)
        # The four touch tabs, none of them current (Setup is not a tab).
        nav = self.setup[self.setup.index('<nav class="tabs"'):self.setup.index("</nav>")]
        self.assertEqual(nav.count('class="tab"'), 4)
        self.assertNotIn("aria-current", nav)

    def test_served_at_setup(self):
        self.assertEqual(server.PAGES["/setup"], "setup.html")
        self.assertNotIn("/setup.html", server.PAGES)


def func(page: str, name: str) -> str:
    """One function of a page's script, from its "function name(" to its closing brace."""
    start = page.index("function " + name + "(")
    return page[start:page.index("\n}\n", start) + 3]


def css_rule(page: str, selector: str) -> str:
    """The declarations of the first rule in the page's own style whose whole selector is `selector`
    (comments left out); '' with none."""
    css = re.sub(r"/\*.*?\*/", "", page[page.index("<style>"):page.index("</style>")], flags=re.S)
    m = re.search(r"(?:^|[}\n])[ \t]*" + re.escape(selector) + r"\{([^{}]*)\}", css)
    return m.group(1) if m else ""


class MainOneScreenTests(unittest.TestCase):
    """Main fits one landscape screen and never scrolls (web/index.html fitScreen).

    A real race on 18 December 2026: Main on a 1080p projector at 200% Windows scaling (960 x 540
    points) fell under a 1000-point line into the phone layout and was five screens tall. Now
    everything under the tabs is scaled to the window; a big window shows the three columns, a
    smaller one a window at a time with arrows, and only an upright or tiny screen stacks."""

    @classmethod
    def setUpClass(cls):
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")
        cls.code = code_only(cls.main)
        cls.fit = func(cls.main, "fitScreen")
        consts = re.search(r"const FIT_W = (\d+), FIT_H = (\d+), FIT_MIN = ([\d.]+), FIT_MIN_ALL = ([\d.]+), "
                           r"PAGE_W = (\d+), PAGE_H = (\d+), PAGED_UNDER = ([\d.]+);", cls.main)
        cls.consts = [float(g) for g in consts.groups()]

    def layout(self, w, h, view="auto"):
        """What fitScreen decides for a window of w x h points: "stack", "windows" (one at a time) or
        "all" (the three columns), and the scale it starts from. The same sums as the page, with the
        page's own constants."""
        fit_w, fit_h, fit_min, _, page_w, page_h, paged_under = self.consts
        whole = min(w / fit_w, h / fit_h)
        if w <= h or (view == "auto" and whole < fit_min):
            return "stack", 1.0
        if view == "windows" or (view == "auto" and whole < paged_under):
            return "windows", min(1.0, w / page_w, h / page_h)
        return "all", min(1.0, whole)

    def test_no_phone_layout_under_1000_points(self):
        self.assertNotIn("max-width:1000px", self.main)
        self.assertNotIn("@media (max-width", self.main)
        self.assertNotIn("@media(max-width", self.main)
        # The stacked layout is still there, but asked for by the script (html.stack), not by a width.
        for rule in ("html.stack,html.stack body{height:auto}", "html.stack #fit-slot{overflow:visible}",
                     "html.stack #fit{position:static;display:block;height:auto}", "html.stack #deck{display:block}",
                     "html.stack main{display:block}", "html.stack .col{margin-bottom:10px;overflow:visible}",
                     "html.stack #map{height:60vw}"):
            self.assertIn(rule, self.main)
        self.assertIn("root.classList.toggle('stack', stack);", self.fit)

    def test_everything_under_the_tabs_is_in_the_scaled_wrapper(self):
        order = [self.main.index(part) for part in (
            "</nav>", '<div id="fit-slot"><div id="fit">', "<header>", '<section id="guide"', '<div id="deck">',
            '<button class="pg" id="pg-prev"', "<main>", "</main>", '<button class="pg" id="pg-next"',
            "</div>\n</div></div>\n", "</dialog>\n<script>")]       # (the Practice Session dialog: not scaled)
        self.assertEqual(order, sorted(order))
        self.assertEqual(self.main.count('id="fit-slot"'), 1)
        self.assertEqual(self.main.count('id="fit"'), 1)
        self.assertEqual(css_rule(self.main, "#fit-slot"),
                         "flex:1;min-height:0;min-width:0;position:relative;overflow:hidden")
        self.assertEqual(css_rule(self.main, "#fit"), "position:absolute;left:0;top:0;width:100%;height:100%;"
                                                      "display:flex;flex-direction:column;transform-origin:0 0")
        self.assertEqual(css_rule(self.main, "#deck"), "flex:1;min-height:0;display:flex")
        apply = func(self.main, "fitApply")
        for line in ("wrap.style.setProperty('--fit-z', z);", "wrap.style.width = slot.clientWidth / z + 'px';",
                     "wrap.style.height = slot.clientHeight / z + 'px';",
                     "wrap.style.transform = z === 1 ? '' : 'scale(' + z + ')';"):
            self.assertIn(line, apply)

    def test_the_pit_countdown_stays_on_every_window(self):
        # #guide (the locked plan's countdown) and the top bar are above the windows, not in one.
        inside = self.main[self.main.index("<main>"):self.main.index("</main>")]
        self.assertNotIn('id="guide"', inside)
        self.assertNotIn("<header>", inside)
        self.assertLess(self.main.index('<section id="guide"'), self.main.index('<div id="deck">'))
        self.assertLess(self.main.index('<div id="fit">'), self.main.index('<section id="guide"'))   # scaled with the rest
        hidden = self.code[self.code.index('main.paged[data-page="1"]'):self.code.index("display:none !important")]
        self.assertNotIn("guide", hidden)
        self.assertNotIn("header", hidden)
        self.assertNotRegex(self.code, r"(main\.paged|#deck\.paged|#deck\.held|html\.stack)[^{}]*(#guide|header)"
                                       r"[^{}]*\{[^{}]*display:none")

    def test_the_canvas_sizes_and_limits(self):
        self.assertEqual(self.consts, [1600, 900, 0.5, 0.4, 1280, 720, 0.85])
        self.assertIn("whole = Math.min(w / FIT_W, h / FIT_H)", self.fit)
        self.assertIn("const w = window.innerWidth, h = window.innerHeight", self.fit)

    def test_a_window_at_a_time_under_85_percent_of_the_big_canvas(self):
        self.assertIn("paged = !stack && (view === 'windows' || (view === 'auto' && whole < PAGED_UNDER));", self.fit)
        self.assertIn("const base = Math.min(1, paged ? Math.min(w / PAGE_W, h / PAGE_H) : whole), was = fitZ;",
                      self.fit)
        # The projector of 18 December (1080p at 200%): a window at a time at three quarters size.
        self.assertEqual(self.layout(960, 540), ("windows", 0.75))
        self.assertEqual(self.layout(1280, 720), ("windows", 1.0))
        self.assertEqual(self.layout(1359, 764)[0], "windows")
        for size in ((1360, 765), (1366, 768), (1600, 900), (1920, 1080), (2560, 1440)):
            self.assertEqual(self.layout(*size)[0], "all", size)
        self.assertEqual(self.layout(3840, 2160), ("all", 1.0))              # never bigger than full size

    def test_only_an_upright_or_tiny_screen_stacks(self):
        self.assertIn("const stack = w <= h || (view === 'auto' && whole < FIT_MIN);", self.fit)
        for size in ((540, 960), (768, 1024), (800, 800), (375, 812)):       # upright, whatever is chosen
            for view in ("auto", "all", "windows"):
                self.assertEqual(self.layout(*size, view=view)[0], "stack", (size, view))
        for size in ((799, 450), (800, 449), (740, 360), (812, 375)):        # too small to read on Auto
            self.assertEqual(self.layout(*size)[0], "stack", size)
        self.assertEqual(self.layout(800, 450)[0], "windows")                # half size: the smallest not stacked
        # A size chosen by hand holds on any screen on its side, however small.
        self.assertEqual(self.layout(740, 360, view="all")[0], "all")
        self.assertEqual(self.layout(740, 360, view="windows")[0], "windows")
        # Stacked: nothing is scaled, and the page scrolls as any page does.
        self.assertIn("if (stack) { wrap.style.width = wrap.style.height = wrap.style.transform = ''; "
                      "wrap.style.removeProperty('--fit-z'); fitZ = 1; return; }", self.fit)

    def test_it_shrinks_at_once_and_grows_back_only_by_5_percent(self):
        # Whatever is too tall for the screen brings the scale down in the same pass (never under the
        # floor: then that column scrolls). It grows back only when asked to (regrow: a resize, a
        # turn of the window, the ten-second check), and then only by 5% or more, so the page does
        # not breathe as the words change.
        self.assertIn("let z = regrow ? base : Math.min(base, fitZ), tooBig = 0;", self.fit)
        self.assertIn("const floor = view === 'all' ? FIT_MIN_ALL : FIT_MIN;", self.fit)
        loop = self.fit[self.fit.index("for (let i = 0; i < 4 && z > floor; i++) {"):]
        for line in ("const over = fitOver();", "if (over <= 1.01) break;", "tooBig = z;",
                     "z = Math.max(floor, z / over);", "fitApply(z);"):
            self.assertIn(line, loop)
        self.assertIn("if (paged !== wasPaged) regrow = true;", self.fit)
        self.assertTrue(self.fit.rstrip().endswith("fitZ = z;\n}"))
        over = func(self.main, "fitOver")
        self.assertIn("document.querySelectorAll('main > .col, main .panel.fit')", over)
        self.assertIn("if (e.clientHeight > 0) worst = Math.max(worst, e.scrollHeight / e.clientHeight);", over)

    # The Strategy window on the 960 x 540 projector with a plan locked, as measured in a browser: at
    # three quarters size the panel had 428 points for 605 of content (1.414 times over), and every
    # size down to 0.62 was tried: 0.62 fits. The content gets shorter as the scale falls, because
    # the canvas gets wider and the words wrap less. A straight line through those two readings.
    @staticmethod
    def over(z):
        return max(1.0, (0.3137 + 2.0956 * z) * z)

    def fitted(self, over, base, was, regrow=True, floor=0.5):
        """fitScreen's sums for one pass, the same steps in the same order. `over(z)` is how far over
        its height the content is at scale z (the page's fitOver() after fitApply(z))."""
        z, too_big = (base if regrow else min(base, was)), 0
        for _ in range(4):
            if z <= floor:
                break
            o = over(z)
            if o <= 1.01:
                break
            too_big = z
            z = max(floor, z / o)
        if too_big and over(z) <= 1.01:
            hi = too_big
            for _ in range(4):
                mid = (z + hi) / 2
                if over(mid) <= 1.01:
                    z = mid
                else:
                    hi = mid
        if regrow and z != was and was * 0.95 < z < was * 1.05:
            if z > was or over(was) <= 1.01:
                z = was
        return z

    def test_it_steps_back_up_to_the_biggest_size_that_fits(self):
        # One step of "divide by how far over" took 0.75 to 0.53 and stopped there, because 0.53 fits:
        # 14% smaller than the 0.62 that fits too, with empty space under both panels.
        self.assertAlmostEqual(self.over(0.75), 1.414, places=2)
        self.assertLessEqual(self.over(0.62), 1.01)
        one_step = 0.75 / self.over(0.75)
        self.assertAlmostEqual(one_step, 0.53, places=2)
        self.assertLessEqual(self.over(one_step), 1.01)
        # Now it halves the way back up, four times, and keeps the biggest that fits.
        z = self.fitted(self.over, 0.75, was=0.75)
        self.assertLessEqual(self.over(z), 1.01)
        self.assertGreater(z, 0.60)
        self.assertLess((0.62 - z) / 0.62, 0.02)                             # within 2% of the best
        # The page's own lines, in the order the sums above take them.
        back = self.fit[self.fit.index("if (tooBig && fitOver() <= 1.01) {"):]
        steps = ["let hi = tooBig;", "for (let i = 0; i < 4; i++) {", "const mid = (z + hi) / 2;", "fitApply(mid);",
                 "if (fitOver() <= 1.01) z = mid; else hi = mid;", "fitApply(z);", "fitZ = z;"]
        at = [back.index(line) for line in steps]
        self.assertEqual(at, sorted(at))
        self.assertLess(self.fit.index("z = Math.max(floor, z / over);"), self.fit.index("if (tooBig && fitOver()"))
        # Content that fits at the first try is never stepped at all, and the floor is still the floor.
        self.assertEqual(self.fitted(lambda z: 1.0, 0.75, was=0.75), 0.75)
        self.assertEqual(self.fitted(lambda z: 3.0, 0.75, was=0.75), 0.5)

    def test_the_ten_second_check_keeps_a_size_that_still_fits(self):
        # The page was sitting at 0.598 and fitting. The ten-second check starts again from the full
        # size, and took it to 0.531: 11% smaller with nothing changed on it. Within 5% either way
        # the page keeps the size it has while that still fits.
        self.assertEqual(self.fitted(self.over, 0.75, was=0.598), 0.598)     # the check lands a little over: kept
        self.assertEqual(self.fitted(self.over, 0.75, was=0.62), 0.62)       # a little under, and 0.62 still fits: kept
        z = self.fitted(self.over, 0.75, was=0.64)                           # 0.64 no longer fits: it shrinks
        self.assertLess(z, 0.62)
        self.assertLessEqual(self.over(z), 1.01)
        self.assertGreater(self.fitted(self.over, 0.75, was=0.55), 0.60)     # 5% or more to gain: it grows
        # Only on the check (regrow), and never across a change between windows and columns.
        self.assertIn("if (regrow && paged === wasPaged && z !== was && z > was * 0.95 && z < was * 1.05) {\n"
                      "    fitApply(was);\n"
                      "    if (z > was || fitOver() <= 1.01) z = was; else fitApply(z);\n"
                      "  }", self.fit.replace("\r\n", "\n"))
        # An update between checks shrinks from the size the page is at, and never grows.
        self.assertEqual(self.fitted(self.over, 0.75, was=0.598, regrow=False), 0.598)
        self.assertEqual(self.fitted(self.over, 0.75, was=0.55, regrow=False), 0.55)

    def test_when_it_is_fitted(self):
        self.assertIn("window.addEventListener('resize', () => fitScreen(true));", self.main)
        self.assertIn("setInterval(() => fitScreen(true), 10000);", self.main)
        # Once before the first state, and after every state is drawn (shrink only). Neither can stop
        # the data: a fault in the layout is swallowed where it is called.
        first = self.main.index("try { fitScreen(true); } catch (e) {}")
        self.assertLess(self.main.index("let lastState = null;"), first)
        self.assertLess(first, self.main.index("setInterval(tick, 250)"))
        tick = self.main[self.main.index("async function tick"):self.main.index("setInterval(tick, 250)")]
        # (Shrink only, unless the stop box came or went: then fitted afresh from the full size, and the
        # timing table drawn again for the room it now has.)
        after = tick.index("try { fitScreen(refit); if (refit && s.session) drawTiming(s); } catch (e) {}")
        self.assertLess(tick.index("drawPractice(s.data_run);"), after)
        self.assertLess(tick.index("drawIncidents(s);"), after)
        self.assertLess(tick.index("let refit = false;"), after)
        self.assertEqual(self.code.count("fitScreen(refit)"), 1)
        self.assertIn("lastState = s;", tick)

    def test_the_three_windows(self):
        self.assertIn("const PAGE_NAMES = ['the car and the track', 'strategy and timing', 'weather and drivers'];",
                      self.main)
        self.assertEqual(css_rule(self.main, "main.paged"), "grid-template-columns:1.15fr 1fr;padding:10px")
        # What each window leaves out. Window 1: the car and the track (Practice Session, map,
        # incidents, fuel, tyres). Window 2: strategy and timing. Window 3: weather and drivers.
        self.assertIn('main.paged[data-page="1"] > .col-c,\n'
                      'main.paged[data-page="1"] #weather-panel,\n'
                      'main.paged[data-page="1"] #team-panel,\n'
                      'main.paged[data-page="2"] > .col-a,\n'
                      'main.paged[data-page="2"] > .col-b,\n'
                      'main.paged[data-page="3"] > .col-a,\n'
                      'main.paged[data-page="3"] > .col-c,\n'
                      'main.paged[data-page="3"] > .col-b > .panel:not(#weather-panel):not(#team-panel)'
                      '{display:none !important}', self.main)
        self.assertIn('main.paged[data-page="2"] > .col-c{grid-column:1/-1;display:grid;'
                      'grid-template-columns:1fr 1.15fr;\n  grid-template-rows:minmax(0,1fr);overflow:hidden}', self.main)
        self.assertIn('main.paged[data-page="2"] > .col-c > .panel.fit{overflow-y:auto}', self.main)
        self.assertIn('main.paged[data-page="3"] > .col-b{grid-column:1/-1;flex-direction:row;align-items:flex-start}',
                      self.main)
        self.assertIn('main.paged[data-page="3"] > .col-b > .panel{flex:1 !important}', self.main)
        # The three columns carry the names those rules use, and each panel is in the one they expect.
        self.assertEqual(re.findall(r'<div class="col (col-[abc])">', self.main), ["col-a", "col-b", "col-c"])
        a, b, c = (self.main.index(f'<div class="col col-{x}">') for x in "abc")
        end = self.main.index("</main>")
        for part, lo, hi in (('<section id="practice"', a, b), ('id="map"', a, b), ('id="incidents"', a, b),
                             ("<h2>Fuel and energy", b, c), ("<h2>Tyres", b, c), ('id="weather-panel"', b, c),
                             ('id="team-panel"', b, c), ("<h2>Strategy", c, end), ('id="timing-panel"', c, end)):
            self.assertTrue(lo < self.main.index(part) < hi, part)
        pager = func(self.main, "drawPager")
        self.assertIn("deck.classList.toggle('paged', paged);", pager)
        self.assertIn("main.classList.toggle('paged', paged);", pager)
        self.assertIn("if (!paged) { main.removeAttribute('data-page'); return; }", pager)
        self.assertIn("if (main.getAttribute('data-page') !== String(now)) main.setAttribute('data-page', now);", pager)
        self.assertIn("$('pg-count').textContent = now + '/' + n;", pager)

    def test_window_3_is_only_there_with_weather_or_drivers(self):
        self.assertIn("const pageCount = () => $('weather-panel').style.display !== 'none' || "
                      "$('team-panel').style.display !== 'none' ? 3 : 2;", self.main)
        # Both start hidden, and each is shown or hidden by its own draw: the count follows them.
        self.assertIn('<section class="panel fit" id="weather-panel" style="flex:none;display:none">', self.main)
        self.assertIn('<section class="panel fit" id="team-panel" style="flex:none;display:none">', self.main)
        self.assertIn("$('weather-panel').style.display = w ? '' : 'none'", self.main)
        self.assertIn("panel.style.display = t ? '' : 'none';", func(self.main, "drawTeam"))
        # Window 3 with nothing to show (the weather gone, or no data yet after a reload) shows
        # window 1: never an empty screen. The window the driver chose is kept all the same: only
        # the arrows and the keys change it (it used to be forgotten on every reload).
        self.assertIn("const pageShown = n => page > n ? 1 : page;", self.main)
        pager = func(self.main, "drawPager")
        self.assertIn("const now = pageShown(n);", pager)
        self.assertNotRegex(pager, r"\bpage = ")
        self.assertEqual(len(re.findall(r"(?<![\w.])page = ", self.code)), 3)   # declared, read back, turned

    def test_the_arrows(self):
        self.assertIn('<button class="pg" id="pg-prev" type="button" aria-label="Previous window">&#8249;</button>',
                      self.main)
        self.assertIn('<button class="pg" id="pg-next" type="button" aria-label="Next window">&#8250;'
                      '<small id="pg-count"></small></button>', self.main)
        pg = css_rule(self.main, ".pg")
        self.assertTrue(pg.startswith("display:none;flex:none;"), pg)       # there only with a window at a time
        self.assertEqual(css_rule(self.main, "#deck.paged .pg"), "display:flex")
        # 64 real points wide whatever the scale: the width is divided by the scale it is drawn at,
        # and the scale is never above 1.
        self.assertIn("width:calc(64px / var(--fit-z,1));", pg)
        self.assertIn("Math.min(1, paged ?", self.fit)
        for part in ("touch-action:manipulation", "-webkit-tap-highlight-color:transparent", "user-select:none"):
            self.assertIn(part, pg)
        self.assertIn("dashed #fff", css_rule(self.main, ".pg:focus-visible"))
        self.assertNotIn(".pg:hover", self.main)
        self.assertIn("$('pg-prev').addEventListener('click', () => turnPage(-1));", self.main)
        self.assertIn("$('pg-next').addEventListener('click', () => turnPage(1));", self.main)
        turn = func(self.main, "turnPage")
        self.assertIn("page = (pageShown(n) - 1 + by + n) % n + 1;", turn)       # round and round, both ways
        self.assertIn("try { sessionStorage.setItem('main-window', page); } catch (e) {}", turn)
        self.assertIn("showWindow();", turn)
        # Remembered until the browser tab is closed; a blocked store never stops the page.
        self.assertIn("try { page = Math.max(1, parseInt(sessionStorage.getItem('main-window'), 10) || 1); } "
                      "catch (e) {}", self.main)
        # A new window has a new height for the timing table: its rows are drawn again.
        show = func(self.main, "showWindow")
        self.assertLess(show.index("fitScreen(true);"),
                        show.index("if (lastState && lastState.session) drawTiming(lastState);"))
        self.assertIn("word + ' window: ' + PAGE_NAMES[to - 1]", func(self.main, "drawPager"))   # where each one goes

    def test_the_keys(self):
        # Left and Right, Page Up and Page Down: the same as the arrows on screen. Nothing else.
        self.assertEqual(self.code.count("addEventListener('keydown'"), 1)
        self.assertNotIn("keyup", self.code)
        self.assertNotIn("keypress", self.code)
        start = self.main.index("document.addEventListener('keydown', ev => {")
        keys = self.main[start:self.main.index("\n});", start)]
        self.assertIn("const by = ev.key === 'ArrowRight' || ev.key === 'PageDown' ? 1 : "
                      "ev.key === 'ArrowLeft' || ev.key === 'PageUp' ? -1 : 0;", keys)
        self.assertEqual(sorted(set(re.findall(r"ev\.key === '([^']+)'", keys))),
                         ["ArrowLeft", "ArrowRight", "PageDown", "PageUp"])
        # Any other key, a stacked or three-column screen, the browser's own Ctrl, Alt and Windows
        # combinations, and typing in a box are all left alone: the return comes before preventDefault.
        guard = ("if (!by || !paged || ev.altKey || ev.ctrlKey || ev.metaKey || typingIn(ev.target) || "
                 "$('ps-dlg').open || $('rp-dlg').open) return;")   # (never behind the Practice Session or Execute Race Plan dialog)
        self.assertLess(keys.index(guard), keys.index("ev.preventDefault();"))
        self.assertIn("if (!ev.repeat) turnPage(by);", keys)                  # one window a press, not a spin
        self.assertIn("const typingIn = t => !!(t && t.matches && (t.isContentEditable || "
                      "t.matches('input:not([type=checkbox]), textarea, select')));", self.main)
        # The tabs keep Tab and Enter (tabs.js has no key handler of its own): never taken here.
        for key in ("'Enter'", "'Tab'", "' '", "'Escape'", "'ArrowUp'", "'ArrowDown'"):
            self.assertNotIn(key, keys)
        self.assertNotIn("nav.tabs", keys)
        # The comments say which keys, and what a Stream Deck button can and cannot do with them.
        for words in ("Right arrow or Page Down is the next window, Left arrow or Page Up the",
                      'A Stream Deck "Hotkey" button set to one of those four',
                      "only while this browser is the window in front",
                      "with the game in front it goes to the game"):
            self.assertIn(words, self.main)

    def test_nothing_holds_window_1_now_ask_bernie_is_off_main(self):
        # Ask Bernie held Main on window 1 while it had a plan on offer (its Lock button was there),
        # with the arrows dimmed. It is on the Pit screen now: the Practice Session button is first in
        # window 1, and the arrows and the keys always turn the window.
        col_a = self.main[self.main.index('<div class="col col-a">'):self.main.index('<div class="col col-b">')]
        self.assertTrue(col_a.split("\n")[1].strip().startswith('<section id="practice">'), col_a[:120])
        for gone in ("bernieUp", "bernieWindow", "drawBernie", "postBernie", "#deck.held", "'held'", "/api/bernie",
                     "aria-disabled", "bn-"):
            self.assertNotIn(gone, self.main)
        self.assertIn("if (!paged) return;", func(self.main, "turnPage"))
        tick = self.main[self.main.index("async function tick"):self.main.index("setInterval(tick, 250)")]
        self.assertIn("} catch (e) { fails++; }", tick)
        self.assertIn("drawPractice(s.data_run);", tick)
        self.assertEqual(self.code.count("drawPractice("), 3)                 # the function, the tick, a post's answer

    def test_the_screen_chip(self):
        head = self.main[self.main.index("<header>"):self.main.index("</header>")]
        self.assertIn('<button class="chip" id="h-view" type="button" title="', head)
        self.assertIn(">Screen: Auto</button>", head)
        self.assertLess(head.index('id="h-view"'), head.index('id="h-setup"'))
        self.assertIn("const VIEWS = ['auto', 'all', 'windows'], VIEW_NAMES = { auto: 'Auto', "
                      "all: 'All on one screen', windows: 'Windows' };", self.main)
        self.assertIn("function drawView() { $('h-view').textContent = 'Screen: ' + VIEW_NAMES[view]; }", self.main)
        # Kept in this browser (a projector, a monitor and a tablet each keep their own); a value
        # that is not one of the three is ignored, and a blocked store never stops the page.
        self.assertIn("try { const v = localStorage.getItem('main-screen'); if (VIEWS.includes(v)) view = v; } "
                      "catch (e) {}", self.main)
        start = self.main.index("$('h-view').addEventListener('click', () => {")
        click = self.main[start:self.main.index("\n});", start)]
        self.assertIn("view = VIEWS[(VIEWS.indexOf(view) + 1) % VIEWS.length];", click)      # round the three
        self.assertIn("try { localStorage.setItem('main-screen', view); } catch (e) {}", click)
        self.assertIn("drawView(); showWindow();", click)
        self.assertEqual(self.code.count("'main-screen'"), 2)
        # "All" may start smaller than Auto would allow; "Windows" is a window at a time on any size.
        self.assertEqual(self.layout(960, 540, view="all"), ("all", 0.6))
        self.assertEqual(self.layout(1920, 1080, view="windows"), ("windows", 1.0))
        # Hidden only on an upright screen, where nothing it offers applies. A small screen on its
        # side that Auto has stacked keeps it: there it is the only way to ask for All or Windows.
        self.assertIn("@media (orientation:portrait){ #h-view{display:none} }", self.main)
        self.assertNotIn("html.stack #h-view", self.main)

    def test_the_map_and_the_timing_keep_room(self):
        # A long strategy panel or a tall Ask Bernie offer never squeezes these to nothing, and the
        # map's panel never lets its map be drawn over the incidents under it.
        self.assertEqual(css_rule(self.main, "#map"), "flex:1;min-height:150px;width:100%")
        self.assertEqual(css_rule(self.main, "#map-panel"), "min-height:196px;overflow:hidden")
        self.assertIn('<section class="panel grow" id="map-panel">\n      <h2>Track map', self.main)
        self.assertEqual(css_rule(self.main, "#timing-panel"), "min-height:262px")
        self.assertIn('<section class="panel grow" id="timing-panel" style="overflow:hidden">', self.main)


class MainStopBoxTests(unittest.TestCase):
    """The big stop box on Main (the projector's page): from 5 laps before every stop until the car
    leaves the pits, "BOX IN 5 LAPS" ... "IN THE PITS", the fuel and the tyres, drawn from
    state.next_stop.countdown, above Main's windows so the window switching never hides it."""

    @classmethod
    def setUpClass(cls):
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")
        cls.code = code_only(cls.main)
        cls.draw = func(cls.main, "drawStopBox")

    def test_it_is_above_the_windows_with_the_banner(self):
        body = self.code[self.code.index("<body"):]
        box, deck, guide = body.index('<section id="stopbox"'), body.index('<div id="deck">'), body.index('<section id="guide"')
        self.assertLess(guide, box)
        self.assertLess(box, deck)                     # not in any window: never switched away
        for part in ('<div id="sb-head"></div>', '<div id="sb-fuel"></div>', '<div id="sb-tyres"></div>'):
            self.assertIn(part, body[box:deck])

    def test_it_shows_the_countdown_and_goes_when_there_is_none(self):
        self.assertIn("const c = (s.next_stop || {}).countdown", self.draw)
        for part in ("$('sb-head').textContent = c.head;", "$('sb-fuel').textContent = c.fuel || '';",
                     "$('sb-tyres').textContent = [c.tyres || '', c.repair ? 'Repair' : '']"):
            self.assertIn(part, self.draw)
        self.assertIn("box.className = !on ? '' :", self.draw)
        self.assertIn("#stopbox{display:none;", self.code)
        self.assertIn("#stopbox.on{display:flex}", self.code)
        # In the pits white, the last lap amber all over.
        self.assertIn("c.laps_until == null ? 'pit' : c.laps_until <= 1 ? 'now' : 'soon'", self.draw)

    def test_the_screen_is_fitted_again_when_it_comes_or_goes(self):
        tick = self.code[self.code.index("refit = drawStopBox(s)") - 400:]
        self.assertIn("else refit = drawStopBox({});", tick[:1200])
        self.assertIn("return changed;", self.draw)

    def test_it_is_big(self):
        head = css_rule(self.main, "#sb-head")
        self.assertRegex(head, r"font-size:(6\d|[7-9]\d)px")
        self.assertRegex(css_rule(self.main, "#sb-fuel,#sb-tyres") or css_rule(self.main, "#sb-lines"),
                         r"font-size:(3\d|[4-9]\d)px")

    def test_every_key_it_reads_is_sent(self):
        sim, eng = Simulator(race_minutes=30, seed=2), Engineer(log_dir=None)
        seen = {}
        for _ in range(20000):
            sim.step(0.5)
            state = eng.update(sim.snapshot())
            card = state["next_stop"].get("countdown")
            if card:
                seen.setdefault(card["head"], card)
            if "IN THE PITS" in seen:
                break
        self.assertEqual(list(seen)[:6], ["BOX IN 5 LAPS", "BOX IN 4 LAPS", "BOX IN 3 LAPS", "BOX IN 2 LAPS",
                                          "BOX NEXT LAP", "BOX THIS LAP"])
        self.assertIn("IN THE PITS", seen)
        for card in seen.values():
            self.assertTrue({"head", "laps_until", "fuel", "tyres", "words"} <= set(card))
            self.assertTrue(card["fuel"] and card["tyres"], card)


class MainPracticeSessionTests(unittest.TestCase):
    """Main, the screen on the second monitor while the game runs, has a Practice Session button where
    Ask Bernie was. A tap asks for the session length, 60 or 90 minutes, in a dialog in the page (not
    the browser's own box), and starts the practice data run with it (POST /api/datarun). Ask Bernie
    stays on the Pit screen."""

    @classmethod
    def setUpClass(cls):
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")
        cls.pit = (WEB / "pit.html").read_text(encoding="utf-8")
        cls.code = code_only(cls.main)

    def test_ask_bernie_is_gone_from_main_and_still_on_the_pit_screen(self):
        for part in ('<section id="bernie"', 'id="bn-ask"', 'id="bn-lock"', 'id="bn-on"', 'id="bn-claude"', "ASK BERNIE",
                     "Lock this plan", "/api/bernie", "drawBernie", "/bernie.png", "#bernie", "#bn-"):
            self.assertNotIn(part, self.main)
        for part in ('<div id="bernie">', 'id="bn-ask"', 'id="bn-lock"', 'src="/bernie.png"', "ASK BERNIE",
                     "Lock this plan (", "'/api/bernie'", "function drawBernie(b, s) {", "drawBernie(s.bernie, s);"):
            self.assertIn(part, self.pit)

    def test_the_button_is_big_and_at_the_top_left_of_window_1(self):
        self.assertIn('<div class="col col-a">\n    <section id="practice">\n'
                      '      <button id="ps-go" type="button" aria-haspopup="dialog">Practice Session</button>\n'
                      '      <button id="rp-go" type="button" aria-haspopup="dialog">Execute Race Plan</button>\n'
                      '    </section>\n    <section class="panel grow" id="map-panel">', self.main)
        go = css_rule(self.main, "#ps-go")
        for part in ("font-size:26px", "font-weight:750", "min-height:74px", "touch-action:manipulation"):
            self.assertIn(part, go)
        # 64 real points tall at least whatever the canvas is scaled to, as the tabs are, and 40 real
        # points in from the left arrow, as the plan cards are.
        # Execute Race Plan beside it is the same size (each takes half the row).
        self.assertEqual(css_rule(self.main, "html:not(.stack) #ps-go,html:not(.stack) #rp-go"),
                         "min-height:max(74px, calc(64px / var(--fit-z,1)))")
        self.assertEqual(css_rule(self.main, "#practice>button"), "flex:1 1 0;min-width:0")
        rp = css_rule(self.main, "#rp-go")
        for part in ("font-size:26px", "font-weight:750", "min-height:74px", "touch-action:manipulation"):
            self.assertIn(part, rp)
        self.assertEqual(css_rule(self.main, "main.paged #practice"), "padding-left:calc(40px / var(--fit-z,1))")
        self.assertEqual(css_rule(self.main, "#practice"), "display:flex;flex:none;align-items:center")

    def test_the_dialog_asks_60_or_90_minutes_and_can_be_closed_three_ways(self):
        dlg = self.main[self.main.index('<dialog id="ps-dlg"'):self.main.index("</dialog>")]
        for part in ('aria-labelledby="ps-title"', '<h2 id="ps-title">Practice Session</h2>',
                     '<div id="ps-ask">How long is the practice session?</div>',
                     '<button type="button" class="go" id="ps-60">60 minutes<span class="ps-mark" id="ps-60-mark"></span></button>',
                     '<button type="button" class="go" id="ps-90">90 minutes<span class="ps-mark" id="ps-90-mark"></span></button>',
                     '<button type="button" class="stop" id="ps-stop" hidden>Stop the data run</button>',
                     '<div id="ps-msg" role="status" aria-live="polite"></div>',
                     '<button type="button" id="ps-cancel">Cancel</button>'):
            self.assertIn(part, dlg)
        # In the page, over it (a modal dialog), outside the scaled canvas: its sizes are real points.
        self.assertIn("</div>\n</div></div>\n<dialog id=\"ps-dlg\"", self.main)         # after #fit closes
        self.assertIn("</div></dialog>\n<script>", self.main)                          # before the script that uses it
        self.assertEqual(self.main.count("<dialog"), 2)                       # (and Execute Race Plan's)
        self.assertNotRegex(self.code, r"\b(window\.)?(confirm|prompt|alert)\(")
        self.assertIn("min-height:72px", css_rule(self.main, "#ps-dlg button"))
        self.assertIn("flex-wrap:wrap", css_rule(self.main, "#ps-dlg .ps-row"))
        self.assertNotIn("--fit-z", self.code[self.code.index("#ps-dlg{"):self.code.index("html:not(.stack) #ps-go")])
        # The button opens it; with no data run on it asks for the length, with one on it offers to stop it.
        self.assertIn("$('ps-go').addEventListener('click', psOpen);", self.main)
        opened = func(self.main, "psOpen")
        for line in ("$('ps-ask').textContent = on ? 'A data run is on.'\n"
                     "    : psRun ? 'Data run done. How long is the next practice session?' : 'How long is the practice session?';",
                     "$('ps-60').hidden = $('ps-90').hidden = on;", "$('ps-stop').hidden = !on;", "dlg.showModal();"):
            self.assertIn(line, opened)
        # A run that is done is not "on": the tap offers 60 or 90 again (a new run) and Cancel, not Stop.
        self.assertIn("const dlg = $('ps-dlg'), on = !!psRun && psRun.phase !== 'done';", opened)
        # Closed by Cancel, by a tap outside it (on the backdrop, which is the dialog itself), and by
        # Escape (a modal dialog's own: showModal). Never by the arrow keys turning the window under it.
        self.assertIn("$('ps-cancel').addEventListener('click', () => $('ps-dlg').close());", self.main)
        self.assertIn("$('ps-dlg').addEventListener('click', ev => { if (ev.target === $('ps-dlg')) $('ps-dlg').close(); });",
                      self.main)
        self.assertEqual(css_rule(self.main, "#ps-dlg").split(";")[0], "padding:0")    # the words fill it: only the backdrop is "outside"
        self.assertIn("$('ps-dlg').open || $('rp-dlg').open) return;", self.main)

    def test_the_post_carries_the_minutes(self):
        from race_engineer import datarun
        sent = re.findall(r"\$\('ps-(\d+)'\)\.addEventListener\('click', \(\) => psSend\(\{ on: true, minutes: (\d+) \}\)\);",
                          self.main)
        self.assertEqual(sent, [("60", "60"), ("90", "90")])
        self.assertEqual(tuple(int(m) for _, m in sent), datarun.RUN_MINUTES)
        self.assertIn("$('ps-stop').addEventListener('click', () => psSend({ on: false }));", self.main)
        send = func(self.main, "psSend")
        self.assertIn("fetch('/api/datarun', { method: 'POST', headers: { 'Content-Type': 'application/json' }, "
                      "body: JSON.stringify(body) });", send)
        self.assertIn("if (psSending) return;", send)                         # one press, one request
        self.assertEqual(self.code.count("'/api/datarun'"), 1)
        # A new run asked for after one is done: an answer still showing the old run done does not
        # hold the button on it (the next state has the new run).
        self.assertIn("if (!(body.on && j.data_run && j.data_run.phase === 'done')) psHold = Date.now() + 1500;", send)
        self.assertEqual(send.count("psHold = "), 1)

    def test_the_60_and_90_buttons_say_which_session_is_done_and_which_is_still_to_do(self):
        from race_engineer import datarun
        draw = func(self.main, "drawSessions")
        self.assertIn("for (const m of ['60', '90']) {", draw)
        self.assertEqual(tuple(re.findall(r"'(\d+)'", draw)), datarun.SESSIONS)
        self.assertIn("$('ps-' + m + '-mark').textContent = !ses ? '' : at ? '✓ done ' + at : 'still to do';", draw)
        tick = self.main[self.main.index("async function tick"):self.main.index("setInterval(tick, 250)")]
        self.assertIn("drawSessions(s.data_run_sessions);", tick)
        self.assertEqual(self.code.count("drawSessions("), 2)              # the function and the tick
        # Both stay pickable: nothing hides or disables one for being done.
        self.assertNotIn("disabled", draw)
        self.assertNotIn("hidden", draw)
        self.assertIn("#ps-dlg .ps-mark{display:block;", self.main)
        self.assertIn("#ps-dlg .ps-mark:empty{display:none}", self.main)
        self.assertIn("min-height:72px", css_rule(self.main, "#ps-dlg button"))

    def test_a_refusal_is_shown_in_the_apps_own_words_and_the_dialog_stays_open(self):
        send = func(self.main, "psSend")
        ok = send.index("if (r && r.ok && j && j.ok === true) {")
        done = send.index("return;", ok)
        self.assertLess(ok, send.index("$('ps-dlg').close();"))
        self.assertLess(send.index("$('ps-dlg').close();"), done)             # closed only when the app took it
        self.assertEqual(send.count(".close()"), 1)
        refused = send[done:]
        self.assertIn("psSay(j && typeof j.error === 'string' && j.error.trim() ? j.error.trim()", refused)
        self.assertIn(", true);", refused)
        say = func(self.main, "psSay")
        self.assertIn("$('ps-msg').textContent = words;", say)               # the app's words as text, never HTML
        self.assertIn("$('ps-msg').classList.toggle('bad', !!bad);", say)
        self.assertEqual(css_rule(self.main, "#ps-msg.bad"), "color:var(--crit)")
        self.assertNotIn("innerHTML", self.code)
        # The words the app refuses with are its own plain sentences (server.datarun_post).
        for words in (server.DATARUN_NO_SESSION, server.DATARUN_NOT_HERE):
            self.assertTrue(words.endswith("."), words)

    def test_the_button_follows_the_data_run(self):
        from race_engineer import datarun
        draw = func(self.main, "drawPractice")
        self.assertIn("psRun = d && typeof d === 'object' && d.on !== false ? d : null;", draw)
        self.assertIn("go.textContent = done ? 'Practice Session: ' + psRun.session + ' done'\n"
                      "    : psRun ? 'Practice Session: ' + (PS_PHASE[psRun.phase] || 'on') : 'Practice Session';", draw)
        # A run done that completed its session: green, and says which ("Practice Session: 60 done").
        self.assertIn("const done = !!psRun && psRun.phase === 'done' && psRun.session_done === true", draw)
        self.assertIn("go.classList.toggle('done', done);", draw)
        self.assertIn("if (!fromPost && Date.now() < psHold) return;", draw)
        phases = re.search(r"const PS_PHASE = \{([^}]*)\};", self.main).group(1)
        self.assertEqual(re.findall(r"(\w+): '", phases), ["garage", "run1", "box", "run2", "done"])
        self.assertTrue(all(len(w) <= 8 for w in re.findall(r": '([^']*)'", phases)))       # short words
        self.assertEqual(datarun.DataRun().state()["phase"], "garage")
        source = Path(datarun.__file__).read_text(encoding="utf-8")
        for phase in ("run1", "box", "run2", "done"):
            self.assertIn(f'self.phase = "{phase}"', source)


class ShownWhenMeantTests(unittest.TestCase):
    """An element the stylesheet hides (#x{display:none}) is only ever shown by giving it a real
    display value. Clearing its own style ('') leaves the stylesheet's "none" in force: that kept
    "Lock this plan" off both pages, and the Claude chip off Main, from the day they were added."""

    def test_nothing_the_stylesheet_hides_is_shown_with_an_empty_style(self):
        for name in ("index.html", "pit.html", "setup.html", "stops.html", "review.html"):
            page = (WEB / name).read_text(encoding="utf-8")
            css = re.sub(r"/\*.*?\*/", "", page[page.index("<style>"):page.index("</style>")], flags=re.S)
            hidden = set()
            for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
                if re.search(r"display:\s*none", body):
                    hidden |= {m.group(1) for s in selectors.split(",") if (m := re.fullmatch(r"\s*#([\w-]+)\s*", s))}
            shown = set(re.findall(r"\$\('([\w-]+)'\)\.style\.display = [^;\n]*\? '' : 'none'", page))
            shown |= {i for _, i in re.findall(
                r"const (\w+) = \$\('([\w-]+)'\);\s*\n\s*\1\.style\.display = [^;\n]*\? '' : 'none'", page)}
            self.assertEqual(sorted(shown & hidden), [], name)

    def test_lock_this_plan_is_shown_while_the_offer_can_be_locked(self):
        for name in ("pit.html",):                      # (Ask Bernie is not on Main)
            page = (WEB / name).read_text(encoding="utf-8")
            self.assertRegex(page, r"#bn-lock\{[^}]*display:none")
            draw = func(page, "drawBernie")
            self.assertIn("const lock = $('bn-lock');\n"
                          "  lock.style.display = p && left != null && left > 0 ? 'block' : 'none';",
                          re.sub(r"\n\s*//[^\n]*", "", draw), name)
            self.assertIn("lock.textContent = 'Lock this plan (' + Math.ceil(left || 0) + ' s)';", draw)


class PitShortScreenTests(unittest.TestCase):
    """The Pit screen on a short screen (web/pit.html). On the projector of 18 December 2026 (960 x 540
    points) the gauges had 56 points of height for 100 points of figures: they spilled out of their
    boxes and the Ask Bernie row was drawn over them."""

    @classmethod
    def setUpClass(cls):
        cls.pit = (WEB / "pit.html").read_text(encoding="utf-8")
        cls.code = code_only(cls.pit)

    def test_each_gauge_is_a_size_container_and_cuts_off_what_does_not_fit(self):
        gauge = css_rule(self.pit, ".gauge")
        self.assertIn("overflow:hidden", gauge)
        self.assertIn("container-type:size", gauge)
        self.assertIn("min-width:0", gauge)
        self.assertEqual(self.code.count("container-type"), 1)               # the gauges only

    def test_the_figure_is_sized_from_the_gauges_own_height(self):
        # Two declarations, in this order: the old size by the screen's width, for a browser that
        # does not know container units (it drops the second line whole); then the gauge's own
        # height (cqh) less its label and sub-line, never wider than the old size allowed.
        sizes = re.findall(r"\.gauge \.v\{font-size:([^;}]+)", self.code)
        self.assertEqual(sizes, ["clamp(30px,6vw,100px)", "clamp(14px,min(6vw,calc((100cqh - 2.3em) / 1.05)),100px)"])
        self.assertNotIn("cqh", sizes[0])
        self.assertIn("vw", sizes[0])
        self.assertEqual(self.code.count("cqh"), 1)
        self.assertIn("line-height:1.05", css_rule(self.pit, ".gauge .v"))   # the 1.05 the sum divides by
        # The 2.3em: the label (.9em) and the sub-line (.85em) at the page's line height of 1.3.
        self.assertIn("font-size:.9em", css_rule(self.pit, ".gauge .k"))
        self.assertIn("font-size:.85em", css_rule(self.pit, ".gauge .s"))
        self.assertIn("/1.3 system-ui", css_rule(self.pit, "body"))
        self.assertLessEqual((0.9 + 0.85) * 1.3, 2.3)
        # The four corners after an incident: two rows inside one line of the figure.
        quad = css_rule(self.pit, ".gauge .quad")
        self.assertIn("font-size:.52em", quad)
        self.assertTrue(quad.endswith("line-height:1"), quad)
        self.assertLessEqual(2 * 0.52 * 1, 1.05)

    def test_the_gauges_are_never_squeezed_to_nothing(self):
        gauges = css_rule(self.pit, ".gauges")
        self.assertTrue(gauges.startswith("flex:1;min-height:4.6em;"), gauges)
        self.assertIn("grid-auto-columns:minmax(0,1fr)", gauges)
        # At that floor and the smallest type (14 px) the figure still gets its smallest size (14 px).
        inner = 4.6 * 14 - 2 - 2 * 0.006 * 540                                # less the border, and the padding at 540 high
        self.assertGreaterEqual((inner - 2.3 * 14) / 1.05, 14)
        self.assertIn("min-height:0", css_rule(self.pit, "#call"))            # the call box is what gives way

    def test_ask_bernie_and_the_plan_buttons_share_a_row(self):
        pit = self.pit.replace("\r\n", "\n")
        self.assertIn('<div id="actions">\n<div id="bernie">\n  <button id="bn-ask" type="button">', pit)
        self.assertIn('<div class="bottom" id="buttons"></div>\n</div>\n<div id="said"></div>', pit)
        order = [pit.index(part) for part in (
            '<div class="gauges">', '<div id="offer">', 'id="bn-plan"', 'id="bn-lock"', '<div id="actions">',
            '<div id="bernie">', 'id="bn-ask"', 'id="buttons"', '<div id="said">')]
        self.assertEqual(order, sorted(order))
        self.assertEqual(pit.count('id="actions"'), 1)
        self.assertEqual(css_rule(self.pit, "#actions"),
                         "flex:none;display:flex;gap:1vw;align-items:stretch;flex-wrap:wrap")
        self.assertEqual(css_rule(self.pit, "#actions #bernie"), "flex:0 0 auto;min-width:0")
        self.assertEqual(css_rule(self.pit, "#actions .bottom"), "flex:1 1 20em;min-width:0")
        # Only the big button is in that row with the plan buttons: nothing in it comes or goes.
        bernie = pit[pit.index('<div id="bernie">'):pit.index('<div class="bottom" id="buttons">')]
        self.assertEqual(re.findall(r'id="([\w-]+)"', bernie), ["bernie", "bn-ask", "bn-claude", "bn-sub"])

    def test_a_plan_on_offer_has_a_row_of_its_own_above_the_buttons(self):
        """The plan on offer and Lock this plan were in the buttons' row, and took the whole of it:
        measured on a 960 x 540 screen, Lock A moved from x 292-432 to x 13-246 and down a row as the
        plan arrived, so a press on Lock A landed on Lock B; and as the 15 seconds ran out the
        buttons came back up under Lock this plan, so a late press on it landed on "Voice: on" and
        switched the spoken pit calls off. Now the offer has its own row, above, which comes and
        goes; the row with the buttons in it is the same with an offer as without."""
        pit = self.pit.replace("\r\n", "\n")
        self.assertIn('<div id="offer">\n  <div id="bn-plan" style="display:none">', pit)
        self.assertIn('  <button id="bn-lock" type="button">Lock this plan</button>\n</div>\n<div id="actions">', pit)
        self.assertEqual(css_rule(self.pit, "#offer"), "flex:none;display:none;gap:1vw;align-items:stretch;flex-wrap:wrap")
        self.assertEqual(css_rule(self.pit, "#offer.show"), "display:flex")
        # Shown by a class written afresh on every state, before anything can return: it never sticks.
        draw = func(self.pit, "drawBernie")
        show = draw.index("$('offer').className = b && b.on && b.plan ? 'show' : '';")
        self.assertLess(show, draw.index("if (!b) return;"))
        self.assertIn("const p = b.on ? b.plan : null", draw)
        # Nothing about the offer changes the row the buttons are in any more.
        self.assertNotIn("wide", self.code)
        self.assertNotIn("#actions #bernie.", self.code)
        self.assertEqual(self.code.count("$('bernie').class"), 1)
        # The page is a column of fixed height (the screen's), and the offer's height comes off the
        # two parts above that can give (the call box and the gauges): the rows under it stay put.
        body = css_rule(self.pit, "body")
        self.assertIn("display:flex;flex-direction:column", body)
        self.assertTrue(css_rule(self.pit, "#call").startswith("flex:1.5;min-height:0;"))
        self.assertTrue(css_rule(self.pit, ".gauges").startswith("flex:1;"))
        self.assertTrue(css_rule(self.pit, "#said").startswith("flex:none;"))

    def test_the_offer_wraps_on_a_narrow_screen(self):
        # A phone held upright (390 points wide): the row was one line that could not wrap, 633
        # points wide, with Lock this plan wholly off the right edge. Now it wraps: the plan across
        # the screen, Lock this plan across the screen under it. On a wide screen they share a row
        # and the plan takes what is left of it (its 999 against the button's 1).
        self.assertIn("flex-wrap:wrap", css_rule(self.pit, "#offer"))
        plan, lock = css_rule(self.pit, "#bn-plan"), css_rule(self.pit, "#bn-lock")
        self.assertTrue(plan.startswith("flex:999 1 18em;min-width:0;"), plan)
        self.assertTrue(lock.startswith("flex:1 1 auto;display:none;"), lock)
        self.assertNotIn("flex:none", lock)
        self.assertIn("min-width:0", css_rule(self.pit, "#actions #bernie"))
        # The plan's two lines are cut with "..." rather than widen the page.
        self.assertIn("white-space:nowrap;overflow:hidden;text-overflow:ellipsis", css_rule(self.pit, "#bn-take,#bn-out"))

    def test_a_press_on_a_button_that_has_just_moved_is_not_taken(self):
        """What still moves the buttons: the "Last call" line under them, which grows from one line
        to four on an upright phone as Bernie says the plan (measured: the buttons went up 46 points,
        most of a row, so a press on its way to Lock A came down on Lock C). A press within 0.7 s
        of a move does nothing."""
        self.assertIn("const MOVED_MS = 700;", self.pit)
        note = func(self.pit, "noteButtons")
        self.assertIn("[...$('buttons').children].map(b => { const r = b.getBoundingClientRect(); return [r.left, r.top]; })",
                      note)
        self.assertIn("at.length !== buttonsAt.length", note)
        self.assertIn("Math.abs(p[0] - buttonsAt[i][0]) > 3 || Math.abs(p[1] - buttonsAt[i][1]) > 3", note)
        self.assertIn("buttonsMoved = Date.now();", note)
        self.assertTrue(note.rstrip().endswith("buttonsAt = at;\n}"), note[-40:])
        self.assertIn("if (buttonsAt && (", note)                             # the first look is not a move
        self.assertIn("const justMoved = () => Date.now() - buttonsMoved < MOVED_MS;", self.pit)
        # Looked at after everything is drawn, on every state, and when the window changes size.
        pit = self.pit.replace("\r\n", "\n")
        tick = pit[pit.index("async function tick"):pit.index("setInterval(tick, 250)")]
        self.assertLess(tick.index("drawButtons(s);"), tick.index("noteButtons();"))
        self.assertLess(tick.index("drawBernie(s.bernie, s);"), tick.index("noteButtons();"))
        self.assertIn("window.addEventListener('resize', noteButtons);", pit)
        # Every button in the row asks first: the plans, the voice switch and the voice test.
        buttons = func(self.pit, "drawButtons")
        self.assertIn("b.onclick = () => {\n        if (justMoved()) return;", buttons.replace("\r\n", "\n"))
        self.assertIn("voice.onclick = () => { if (!justMoved()) post('/api/voice', { on: !v.on }); };", buttons)
        self.assertIn("test.onclick = () => { if (!justMoved()) post('/api/voice', { test: true }); };", buttons)
        # (A race plan gets nothing in the row: no Unlock, and no link to a page now gone.)
        self.assertNotIn("link", buttons)
        self.assertEqual(buttons.count("onclick"), 3)
        self.assertEqual(buttons.count("justMoved()"), 3)


class PartSeenStopTests(unittest.TestCase):
    """A stop of the player's own that the app first saw part-way through (started, or a saved race
    resumed, with the car in its box: Barcelona, 18 December 2026). It is kept in the pit-stop log
    with "entry_seen" false and its times run only from then. Main showed them as the whole stop:
    "61.0 s in the pit lane, 48.0 s stood still (planned 80 s for the whole stop)" read as a stop
    19 s quicker than planned."""

    @classmethod
    def setUpClass(cls):
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")
        cls.review = (WEB / "review.html").read_text(encoding="utf-8")

    def test_main_says_so_and_does_not_hold_it_against_the_plan(self):
        draw = func(self.main, "drawStrategy")
        self.assertIn("const part = ls && ls.entry_seen === false;", draw)
        self.assertIn("(part ? `, seen only from part-way through: ${ls.lane_s.toFixed(1)} s in the pit lane and "
                      "${ls.still_s.toFixed(1)} s stood still from then`", draw)
        self.assertIn(": `: ${ls.lane_s.toFixed(1)} s in the pit lane, ${ls.still_s.toFixed(1)} s stood still`) +", draw)
        # The plan's time for the whole stop is only set beside a stop seen whole.
        self.assertIn("(ls.expected_s != null && !part ? ` (planned ${ls.expected_s} s for the whole stop)` : '')", draw)
        self.assertEqual(draw.count("planned ${ls.expected_s} s"), 1)

    def test_the_log_sends_what_the_page_reads(self):
        from types import SimpleNamespace
        from race_engineer.pitlog import PitStopTracker

        def snap(t, fuel):
            return SimpleNamespace(elapsed_s=t, fuel_l=fuel, energy_pct=None, tyre_tread_pct=[60.0] * 4,
                                   tyre_compound="Medium", extra={})

        tracker = PitStopTracker()
        # A saved race resumed: "not in the pits" for one update with the car at 0 mph, then in its box.
        tracker.update(snap(99.5, 10.0), SimpleNamespace(in_pit=False, speed_kph=0.0), 9)
        for t, kph in ((100.0, 0.0), (140.0, 0.0), (150.0, 60.0)):
            tracker.update(snap(t, 10.0 if t < 140.0 else 60.0), SimpleNamespace(in_pit=True, speed_kph=kph), 9)
        tracker.update(snap(160.0, 60.0), SimpleNamespace(in_pit=False, speed_kph=150.0), 9)
        stop = tracker.state()["stops"][-1]
        self.assertIs(stop["entry_seen"], False)
        self.assertEqual((stop["lap"], stop["lane_s"], stop["fuel_added_l"]), (9, 60.0, 50.0))
        for key in ("still_s", "expected_s", "energy_added_pct", "tyres", "why"):
            self.assertIn(key, stop)
        # A stop driven into from the track says true, never nothing: the page tests for false.
        whole = PitStopTracker()
        for t, pit, kph in ((90.0, False, 150.0), (99.0, False, 150.0), (100.0, True, 60.0), (120.0, True, 0.0),
                            (150.0, True, 60.0), (160.0, False, 150.0)):
            whole.update(snap(t, 10.0), SimpleNamespace(in_pit=pit, speed_kph=kph), 9)
        self.assertIs(whole.state()["stops"][-1]["entry_seen"], True)

    def test_the_review_page_marks_it_too(self):
        from race_engineer import pitlog
        source = Path(pitlog.__file__).read_text(encoding="utf-8")
        saved = source[source.index("def session_stops"):]
        self.assertIn('"lane_loss_s", "entry_seen", "lost_part")})', saved)   # carried from the saved record
        self.assertIn("p.entry_seen === false ? 'seen only from part-way through: its times run from then' : ''",
                      self.review)


# -- the race plan: its own page, and its lines on Setup, Main and Pit ---------------------------------

FOUND_HINT = "Found automatically, nothing to set"


def followed_race_plan():
    """A demo race in which the engineer follows a race plan whose one stop is later than the car can
    reach, so it is spread again: the last state, with the guide, the baseline and its change."""
    sim, eng = Simulator(race_minutes=40, seed=3, fuel_ratio=0.84), Engineer(log_dir=None)
    state = {}
    for _ in range(600):
        sim.step(0.5)
        state = eng.update(sim.snapshot())
    kept = eng.set_baseline({"key": "raceplan", "name": "Long first", "shape": "long_first",
                             "stop_laps": [state["player"]["lap"] + 6], "new_tyres": [True], "start": {}})
    assert kept is not None
    for _ in range(400):                                 # bounded: the change comes within a lap or two
        sim.step(0.5)
        state = eng.update(sim.snapshot())
        if (state.get("baseline") or {}).get("changed"):
            break
    return state


class RacePlanPageGoneTests(unittest.TestCase):
    """The Race plan page (web/plan.html, at /plan) is gone: plans are made in the start window's Race
    Day Brief and picked on Main with Execute Race Plan (tests/test_race_brief.py)."""

    def test_no_page_and_no_way_to_it(self):
        self.assertFalse((WEB / "plan.html").exists())
        for name in ("index.html", "pit.html", "setup.html", "review.html", "stops.html", "tabs.js", "tabs.css"):
            page = (WEB / name).read_text(encoding="utf-8")
            self.assertNotIn('href="/plan"', page, name)
            self.assertNotIn("'/plan'", page, name)


class RacePlanSetupTests(unittest.TestCase):
    """Setup with no Race plan panel (the plan is picked on Main), the results folder hint and the pit
    times that could not be read."""

    @classmethod
    def setUpClass(cls):
        cls.setup = (WEB / "setup.html").read_text(encoding="utf-8")

    def test_no_race_plan_panel(self):
        # Gone with the Race plan page: the plan is picked on Main (Execute Race Plan) and the
        # practice data run is Main's Practice Session button.
        for part in ('id="plan-panel"', 'id="rp-open"', 'id="rp-run"', "loadPlanInfo", "drawPlan", "drawRun", "/plan"):
            self.assertNotIn(part, self.setup)
        # The panels left keep their order.
        order = [self.setup.index(f'id="{name}"') for name in ("claude-panel", "res-panel", "upd-panel")]
        self.assertEqual(order, sorted(order))

    def test_a_folder_found_by_itself_says_there_is_nothing_to_set(self):
        self.assertIn(f"const RES_FOUND_HINT = '{FOUND_HINT}';", self.setup)
        self.assertIn("$('r-folder').placeholder = r.found && !r.set ? RES_FOUND_HINT : RES_SET_HINT;", self.setup)
        # Grey, and only ever a hint: the box's own value is never set to it.
        self.assertIn(".vrow input::placeholder{color:var(--text2);opacity:1}", self.setup)
        self.assertNotIn("$('r-folder').value = RES_FOUND_HINT", self.setup)
        self.assertNotRegex(self.setup, r"r-folder'\)\.value = (?!'')")

    def test_pit_times_that_could_not_be_read_are_said(self):
        self.assertIn('<div class="small" id="l-problem" style="color:var(--warn)"></div>', self.setup)
        self.assertLess(self.setup.index('id="learn-panel"'), self.setup.index('id="l-problem"'))
        self.assertIn("$('l-problem').textContent = learnt && learnt.problem ? String(learnt.problem) : '';", self.setup)
        # The engineer sends it with a stand book (one kept in memory here: no file): None while the
        # book reads, plain words when it does not.
        from race_engineer import pitbook
        sim, eng = Simulator(race_minutes=10, seed=1), Engineer(log_dir=None, book=pitbook.Book())
        for _ in range(20):
            sim.step(0.5)
            state = eng.update(sim.snapshot())
        self.assertIn("problem", state["stops"]["learnt"])
        self.assertIsNone(state["stops"]["learnt"]["problem"])


class RacePlanOnTheDrivingScreensTests(unittest.TestCase):
    """Main and Pit while a race plan is followed or a data run is on: its name on the guide line, the
    change note, and a link in place of Unlock (a race plan is not a lock the driver made here)."""

    @classmethod
    def setUpClass(cls):
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")
        cls.pit = (WEB / "pit.html").read_text(encoding="utf-8")
        cls.state = followed_race_plan()

    def test_the_engineer_sends_what_the_screens_read(self):
        s = self.state
        self.assertEqual((s["guide"]["key"], s["guide"]["name"]), ("raceplan", "Race plan: Long first"))
        self.assertEqual((s["baseline"]["key"], s["baseline"]["name"], s["baseline"]["status"]),
                         ("raceplan", "Long first", "following"))
        self.assertEqual((s["next_stop"]["source"], s["next_stop"]["plan_name"]), ("locked", "Race plan: Long first"))
        change = s["baseline"]["changed"]
        self.assertTrue(change["why"])
        self.assertEqual(change["to"][0], s["baseline"]["next_lap"])
        self.assertTrue(s["guide"]["warning"].startswith("Plan changed. "))
        for page in (self.main, self.pit):
            label, note = func(page, "planLabel" if page is self.main else "planLine"), func(page, "planChange")
            for key in set(re.findall(r"\bb\.([a-z_]+)\b", label + note)):
                self.assertIn(key, s["baseline"])
            for key in set(re.findall(r"\bch\.([a-z_]+)\b", note)):
                self.assertIn(key, change)
        self.assertIn("data_run", self.pit)

    def test_the_guide_line_names_the_race_plan(self):
        label = func(self.main, "planLabel")
        self.assertIn("if (g.key === 'raceplan') return 'Race plan: ' + (b && b.name ? b.name :", label)
        self.assertIn("(b && b.status === 'suspended' ? ' · ' + (b.key === 'datarun' ? 'Data run paused' : 'Race plan paused') : '')",
                      label)
        self.assertIn("$('g-lbl').textContent = planLabel(g, s.baseline);", self.main)
        line = func(self.pit, "planLine")
        self.assertIn("if (g && g.key === 'raceplan') return 'Race plan: ' + (b && b.name ? b.name :", line)
        self.assertIn("'Race plan paused'", line)
        self.assertIn("$('c-plan').textContent = planLine(s, n);", self.pit)
        # A plan the driver locked still says so.
        self.assertIn("return 'Locked plan: ' + g.name + ", label)
        self.assertIn("return 'Locked plan: ' + n.plan_name + ", line)

    def test_the_change_note_gives_why_and_the_new_stop_lap(self):
        for page in (self.main, self.pit):
            note = func(page, "planChange")
            self.assertIn("if (!ch || lap == null || lap < ch.at_lap || lap - ch.at_lap > 1) return '';", note)
            self.assertIn("return 'Plan changed. ' + (ch.why ? ch.why + ' ' : '') + "
                          "(to.length ? 'Next stop lap ' + to[0] + '.' : 'No more stops.');", note)
        self.assertIn("const change = planChange(s.baseline, s.player ? s.player.lap : null);", self.main)
        self.assertIn("$('g-warn').textContent = warn;", self.main)
        self.assertIn("const change = p.finished || s.session.finished ? '' : planChange(s.baseline, p.lap);", self.pit)
        # It stands in for the engine's own "Plan changed" words: said once, not twice.
        self.assertIn("g.warning && !(change && g.warning.startsWith('Plan changed.')) ? 'Warning: ' + g.warning : ''",
                      self.main)
        self.assertIn("engineSaysIt ? change + said.slice(n.warning.length)", self.pit)

    def test_a_race_plan_gets_no_unlock_and_no_link(self):
        # Not a lock the driver made here: no Unlock for it. The Race plan page it was changed on is
        # gone: a new plan is picked with Execute Race Plan on Main.
        self.assertNotIn("g-plan", self.main)
        self.assertIn("const OWN_PLANS = ['raceplan', 'datarun'];", self.main)
        self.assertIn("$('g-unlock').style.display = OWN_PLANS.includes(g.key) ? 'none' : '';", self.main)
        buttons = func(self.pit, "drawButtons")
        self.assertNotIn("raceplan", buttons)
        self.assertNotIn("/plan", buttons)
        self.assertNotIn("datarun", buttons)
        # No plan button says "tap to unlock" for it: the key is no button's.
        self.assertNotIn(self.state["guide"]["key"], [p["key"] for p in self.state["plans"]])

    def test_main_is_no_taller_for_it(self):
        # Only the Unlock button at the side (hidden for a race plan), and the note is the warning line.
        side = self.main[self.main.index('<div class="g-side">'):]
        side = side[:side.index("</div>")]
        self.assertEqual(re.findall(r'id="([^"]+)"', side), ["g-unlock"])
        self.assertIn("min-height:calc(48px / var(--fit-z,1))",
                      css_rule(self.main, "html:not(.stack) #g-unlock,html:not(.stack) #g-switch"))
        self.assertNotIn('href="/plan"', self.main)

    def test_a_data_run_on_the_pit_screen(self):
        call = func(self.pit, "drawCall")
        garage = call.index("else if (dr && dr.phase === 'garage') {")
        self.assertIn("head = 'Data run' + (dr.session ? ' · ' + dr.session + ' min' : ''); take = ''; "
                      "takeLines = loadLines(dr.start);", call[garage:garage + 300])
        # After the red calls (a failed tyre, a penalty), before anything that counts a stop down.
        self.assertLess(call.index("s.penalty.outstanding > 0"), garage)
        self.assertLess(garage, call.index("p.in_pit && (!n.source || n.phase === 'done')"))
        lines = func(self.pit, "loadLines")
        energy, ratio, litres = (lines.index(s) for s in ("'Virtual Energy '", "'Fuel Ratio '", "' L Fuel Carried'"))
        self.assertLess(energy, ratio)
        self.assertLess(ratio, litres)
        self.assertIn("out.push('Fuel ' + whole(st.fuel_l) + ' L' + laps(st.fuel_laps));", lines)
        # The pit menu's ratio (nothing measured yet) is never shown as the car's, nor litres from it.
        self.assertIn("if (st.fuel_ratio != null && st.ratio_from !== 'menu') {", lines)
        self.assertIn("out.push('Fuel Ratio: read from the car');", lines)
        line = func(self.pit, "planLine")
        self.assertIn("'Data run: ' + checks.filter(c => c.state === 'measured').length + ' of ' + checks.length + ' measured'",
                      line)
        self.assertIn("dr.phase === 'garage' ? 'Data run: set this in the garage'", line)

    def test_a_plan_with_no_stop_lap_yet_never_says_box_this_lap(self):
        # A data run waiting for a lap of fuel use has no stop lap: null <= 0 is true in a browser.
        call = func(self.pit, "drawCall")
        self.assertLess(call.index("else if (n.laps_until == null) {"), call.index("else if (n.laps_until <= 0) {"))
        self.assertIn("(g.phase === 'run' && g.stop_lap == null) ? '' :", self.main)


if __name__ == "__main__":
    unittest.main()
