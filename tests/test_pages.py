"""The screens are plain HTML with a little script and no test runner of their own. These
checks only make sure the words for each state are there and tried in the right order, and
that every piece of the state the script reads is something the Engineer sends."""
import re
import sys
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
        self.assertIn("c.gap_s == null ? '–' : '+' + num(c.gap_s)", self.main)
        self.assertIn("r[k].gap_s == null ? '–' : num(r[k].gap_s) + ' s'", self.main)
        self.assertEqual(self.main.count("num(c.gap_s)"), 1)
        self.assertEqual(self.main.count("num(r[k].gap_s)"), 1)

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
        self.assertIn("[n.warning, ratioLow ? 'Fuel ratio too low: set ' + num(p.ratio_recommended, 2) : '', menu, tyreMenu]\n"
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
    and on /setup for the download, which has no start window."""

    @classmethod
    def setUpClass(cls):
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")
        cls.setup = (WEB / "setup.html").read_text(encoding="utf-8")

    def test_main_always_links_to_the_setup_page(self):
        # The download has no start window: Main's top bar always has a plain Setup link before a session
        # (no version, no update news), and hides it once a session is live.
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
        # What stays on Main for racing: the panels, Ask Bernie and its switch, the plan guide.
        for kept in ('id="team-panel"', 'id="weather-panel"', 'id="bernie"', 'id="bn-on"', 'id="guide"'):
            self.assertIn(kept, self.main)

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


if __name__ == "__main__":
    unittest.main()
