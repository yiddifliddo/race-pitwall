"""The player's own incident on the three pages: a spin, contact or lock-up that took tread off
the tyres or damaged the car. The pages have no test runner of their own, so these checks read
the page text, as tests/test_pages.py does: every incident, damage and tyre field the scripts
read is one the Engineer sends (the shared contract below), the words are there, and the
driving screen's alerts row still shows every warning."""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

WEB = Path(__file__).resolve().parents[1] / "race_engineer" / "web"

# What the Engineer sends (hits.py, engineer.py, tyres.py, strategist.py, plans.py).
INCIDENT_KEYS = {"n", "open", "kind", "lap", "at_s", "ago_s", "before_pct", "after_pct", "lost_pct",
                 "damage_before", "damage_after", "points", "uneven_pct", "stops_before", "current",
                 "impact", "minor"}
DAMAGE_KEYS = {"level", "repair_s", "repair_from", "repair_set", "optional_s"}
# ... and with a wheel or the bodywork off (lostparts.py), these as well.
LOST_KEYS = {"major", "lost_wheels", "lost_bodywork", "lost_n"}
LAP_LOG_INCIDENT_KEYS = {"n", "kind", "lost_pct", "damage_before", "damage_after"}
# "damage": the damage level rose with no impact recorded by the game and no tread lost (hits.py).
KINDS = {"spin", "contact", "tyres", "damage"}


def _body(page: str, name: str) -> str:
    """One function's text, from its first line to the next top-level function or constant."""
    start = page.index(name)
    ends = [i for i in (page.find("\nfunction ", start + 10), page.find("\nconst ", start + 10),
                        page.find("\n// ", start + 10)) if i > 0]
    return page[start:min(ends)]


class IncidentPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")
        cls.pit = (WEB / "pit.html").read_text(encoding="utf-8")
        cls.review = (WEB / "review.html").read_text(encoding="utf-8")

    # --- every field read is one that is sent ------------------------------------------------

    def test_every_incident_field_the_pages_read_is_in_the_contract(self):
        for name, page in (("main", self.main), ("pit", self.pit)):
            script = page[page.index("<script>"):]
            fields = set(re.findall(r"\binc\.([a-z_]+)\b", script)) | set(re.findall(r"\bs\.incident\.([a-z_]+)\b", script))
            self.assertTrue(fields, name)
            self.assertLessEqual(fields, INCIDENT_KEYS, (name, fields - INCIDENT_KEYS))
            dmg = set(re.findall(r"\bdmg\.([a-z_]+)\b", script))
            self.assertTrue(dmg, name)
            self.assertLessEqual(dmg, DAMAGE_KEYS | LOST_KEYS, (name, dmg - DAMAGE_KEYS - LOST_KEYS))
            self.assertIn("s.damage", script)
            self.assertIn("s.incident", script)

    def test_the_review_note_reads_only_the_lap_logs_incident_fields(self):
        body = _body(self.review, "function hitNote")
        fields = set(re.findall(r"\bh\.([a-z_]+)\b", body))
        self.assertLessEqual(fields, LAP_LOG_INCIDENT_KEYS, fields - LAP_LOG_INCIDENT_KEYS)
        self.assertIn("hitNote(l.incident)", self.review)
        # In the Note column, ahead of "pit stop" and "yellow".
        self.assertIn("el('td', 'l', [hitNote(l.incident), l.pitted ? 'pit stop' : ''", self.review)
        self.assertIn("'−' + num(v, 0) + '% ' + NAMES[i]", body)      # "spin −8% FL"
        # Damage only when the incident added some (contract C4): "damage +N", N the rise.
        self.assertIn("const added = h.damage_after != null ? h.damage_after - (h.damage_before || 0) : 0;", body)
        self.assertIn("added > 0 ? 'damage +' + num(added, 0) : ''", body)
        self.assertNotIn("h.damage_after > 0", body)

    def test_the_call_fields_for_the_recheck_are_the_strategists(self):
        # strategist.current() (contract C1): "rechecking" is the n of the incident whose request is
        # pending or running; "checked_incident" the highest n Claude has answered this session,
        # sticky, so "re-checked" does not fall back to "re-estimated" once that answer is replaced.
        for page in (self.main, self.pit):
            self.assertIn("c.rechecking === inc.n", page)
            self.assertIn("c.checked_incident != null && c.checked_incident >= inc.n", page)
            self.assertNotIn("c.incident === inc.n", page)
            self.assertNotIn("c.rechecking != null", page)

    def test_the_tyre_fields_are_the_tyre_trackers(self):
        # rate_since_hit is null once every wheel's rate rests on 2 laps or more (contract C3).
        self.assertIn("t && t.rate_since_hit != null ? 're-measuring since the hit'\n"
                      "                                 : t && WEAR_FROM[t.wear_from] ? WEAR_FROM[t.wear_from] : ''", self.main)
        # Ordinary front/rear wear no longer brings up the driving screen's four-corner gauge.
        self.assertNotIn("t.uneven_pct", self.pit)
        for page in (self.main, self.pit):
            self.assertIn("const UNEVEN_PCT = 5;", page)

    # --- no text from the state goes in as HTML ---------------------------------------------

    def test_no_page_uses_inner_html(self):
        for page in (self.main, self.pit, self.review):
            self.assertNotIn("innerHTML", page)
            self.assertNotIn("insertAdjacentHTML", page)
            self.assertNotIn("outerHTML", page)
            self.assertNotIn("document.write", page)

    # --- the kind words -----------------------------------------------------------------------

    def test_the_kind_words(self):
        self.assertIn("const HIT_KIND = { spin: ['Spin', 'the spin'], contact: ['Contact', 'the contact'], "
                      "tyres: ['Tyre hit', 'the hit'], damage: ['Body damage', 'the damage'] };", self.main)
        self.assertIn("HIT_KIND[inc && inc.kind] || ['Incident', 'the incident']", self.main)
        self.assertIn("const HIT_WORD = { spin: 'SPIN', contact: 'CONTACT', tyres: 'TYRE HIT', "
                      "damage: 'BODY DAMAGE' };", self.pit)
        self.assertIn("const HIT_NOTE = { spin: 'spin', contact: 'contact', tyres: 'tyre hit', "
                      "damage: 'no contact seen' };", self.review)
        for page, name in ((self.main, "HIT_KIND"), (self.pit, "HIT_WORD"), (self.review, "HIT_NOTE")):
            line = page[page.index("const " + name):page.index("};", page.index("const " + name))]
            self.assertEqual(set(re.findall(r"\b([a-z]+):", line)), KINDS, name)

    # --- the main screen ----------------------------------------------------------------------

    def test_main_page_marks_the_hit_wheels(self):
        body = _body(self.main, "function drawTyres")
        self.assertIn("d = el('div', 'wheel' + (hit ? ' hit' : ''))", body)
        self.assertIn("hit = lost[i] != null && lost[i] >= 1", body)
        self.assertIn("(hit ? ' · −' + num(lost[i], 0) + '% in ' + kind : '')", body)
        self.assertIn(".wheel.hit{border-color:var(--crit)}", self.main)
        self.assertIn("$('t-incident').textContent = incidentText(s)", body)
        # Before "No tyre data" returns: the damage line shows with no tyre data too.
        self.assertLess(body.index("incidentText(s)"), body.index("'No tyre data'"))

    def test_main_page_incident_line_sits_above_the_set_line(self):
        self.assertIn('<div class="small" id="t-incident"></div>\n      <div class="small" id="t-line1"></div>', self.main)
        body = _body(self.main, "function incidentText")
        for words in ("`Incident on lap ${inc.lap}: tyre wear is measured at the stop`",
                      "`${hitWords(inc)[0]} on lap ${inc.lap}`", "': lost '", "`uneven ${num(Math.min(...t.tread_pct), 0)}–", "0)}% left`",
                      "'repair adds ' + (dmg.repair_from === 'estimate' ? 'about ' : '')", "' s at the next stop'",
                      "dmg && dmg.repair_s >= 1", "dmg.repair_set === false && dmg.level > 0"):
            self.assertIn(words, body)
        # iRacing (no tread measured live) is tried first: no tyre loss is claimed there. It is told
        # by before_pct, not lost_pct: lost_pct is null on every open hit, LMU included (C5).
        self.assertIn("if (inc && inc.before_pct == null) lead = `Incident on lap ${inc.lap}: tyre wear is measured at the stop`;", body)
        self.assertNotIn("!inc.lost_pct) lead", body)
        self.assertLess(body.index("inc.before_pct == null"), body.index("hitWheels(inc.lost_pct)"))
        # An open LMU hit: "Spin on lap 12 · still measuring", no "no tread lost" yet.
        self.assertIn(": inc.open || !inc.lost_pct ? '' : ': no tread lost'", body)
        self.assertIn("if (inc.open) parts.push('still measuring');", body)

    def test_main_page_strategy_says_when_claude_rechecks(self):
        self.assertIn('<div class="headline" id="s-headline">–</div>\n      <div class="small" id="s-incident"></div>', self.main)
        self.assertIn("$('s-incident').textContent = recheckText(s)", self.main)
        body = _body(self.main, "function recheckText")
        self.assertIn(": Claude is re-checking the plans…`", body)
        self.assertIn("`Re-checked after ${kind}` + (c.source === 'claude' && c.age_s != null ? ', ' + Math.round(c.age_s) + ' s ago' : '')", body)
        # Nothing with no incident, nor once the car or the session has finished; this is tried first.
        self.assertIn("if (!inc || (s.player || {}).finished || (s.session || {}).finished) return '';", body)
        self.assertLess(body.index("if (!inc ||"), body.index("re-checking the plans"))
        # Re-checking only for the incident on show, and tried before re-checked: a new incident's
        # request beats the last answer.
        self.assertIn("if (c.rechecking === inc.n) return `After ${kind}: Claude is re-checking the plans…`;", body)
        self.assertLess(body.index("c.rechecking === inc.n"), body.index("c.checked_incident"))

    def test_main_page_plan_card_shows_the_repair(self):
        body = _body(self.main, "function drawStrategy")
        self.assertIn("if (first.repair_s) bits.push('repair +' + first.repair_s + ' s');", body)
        self.assertLess(body.index("'repair +'"), body.index("bits.push('about ' + first.est_stop_s + ' s')"))

    # --- the driving screen -------------------------------------------------------------------

    def test_pit_alerts_row_still_shows_every_warning(self):
        alerts = self.pit[self.pit.index('<div id="alerts">'):self.pit.index('<div class="gauges">')]
        ids = re.findall(r'<div id="(c-[a-z]+)"></div>', alerts)
        self.assertEqual(ids, ["c-warn", "c-inc", "c-uc", "c-traffic"])
        call = self.pit[self.pit.index("function drawCall"):self.pit.index("\nfunction fitCall")]
        self.assertIn("$('alerts').style.display = warn || ucText || tfText || incText ? 'flex' : 'none'", call)
        for el_id, var in (("c-warn", "warn"), ("c-inc", "incText"), ("c-uc", "ucText"), ("c-traffic", "tfText")):
            self.assertIn(f"$('{el_id}').style.display = {var} ?", call)
            self.assertIn(f"$('{el_id}').textContent = {var}", call)
        self.assertIn("const incText = p.finished || s.session.finished ? '' : hitText(s);", call)
        self.assertRegex(self.pit, r"#c-inc\{display:none;background:var\(--warn\)")
        self.assertIn("font-size:clamp(18px,min(2.6vw,4.5vh),40px)}\n#c-uc", self.pit)   # as big as the others

    def test_pit_incident_line_words(self):
        body = _body(self.pit, "function hitText")
        for words in ("'wear measured at the stop'", "HIT_WHEELS[i] + ' −' + num(v, 0)", "bits.push('uneven')",
                      "'repair +' + num(dmg.repair_s, 0) + ' s'", "'re-checking'", "'plans re-checked'",
                      "inc.open ? 'measuring' : 'plans re-estimated'",
                      "((measured && HIT_WORD[inc.kind]) || 'INCIDENT') + ': ' + bits.join(' · ')"):
            self.assertIn(words, body)
        # Not measured on track (iRacing) is told by before_pct, not lost_pct (contract C5): an open
        # LMU hit reads "SPIN: measuring", not "INCIDENT: wear measured at the stop".
        self.assertIn("const measured = inc.before_pct != null;", body)
        self.assertIn("if (!measured) bits.push('wear measured at the stop');", body)
        self.assertNotIn("!inc.lost_pct", body)
        self.assertNotIn("inc.lost_pct && HIT_WORD", body)

    def test_pit_incident_alert_clears_when_stale(self):
        # The amber alert takes height from the big call box: it shows only while the incident is
        # open, under 90 s old, being re-checked, or has a repair to come.
        self.assertIn("const INC_FRESH_S = 90;", self.pit)
        body = _body(self.pit, "function hitText")
        # A minor one (hits.py "minor": one point of damage, no impact recorded, no tread lost) is
        # shown for a minute and is not held up by its repair: at Barcelona on 18 December 2026 one
        # dent the driver never felt kept the amber row up for the stint.
        self.assertIn("const INC_MINOR_S = 60;", self.pit)
        self.assertIn("const fresh = inc.open || (inc.ago_s != null && inc.ago_s < (inc.minor ? INC_MINOR_S : INC_FRESH_S)) "
                      "|| c.rechecking === inc.n || (repair && !inc.minor);", body)
        self.assertIn("const repair = !!(dmg && dmg.repair_s >= 1);", body)
        self.assertIn("if (!fresh) return '';", body)
        self.assertLess(body.index("if (!inc) return '';"), body.index("const fresh"))
        self.assertLess(body.index("if (!fresh) return '';"), body.index("bits.push("))

    def test_pit_incident_alert_stays_for_one_more_point_on_a_damaged_car(self):
        # The page drops a minor record after a minute whatever the repair. So "minor" must never be
        # said of a car that already carries damage: real contact takes it from 0 to 3, the reading
        # then goes 3 to 4 with nothing hit, and that record replaces the first. Marked minor,
        # "BODY DAMAGE: repair +44 s" left the driving screen 60 s later with the repair still to come.
        from types import SimpleNamespace
        from race_engineer.hits import SETTLE_S, HitTracker
        h, t, extra = HitTracker(), 200.0, {"damage": 0, "impact_s": None, "impact_force": None}

        def drive(seconds):
            nonlocal t
            for _ in range(int(seconds * 2)):
                t += 0.5
                h.update(SimpleNamespace(tyre_tread_pct=[90.0] * 4, extra=dict(extra)),
                         SimpleNamespace(speed_kph=200.0, in_pit=False), laps=int(t // 100), lap_frac=(t % 100) / 100,
                         in_pit=False, racing=True, rates=[0.0] * 4, lap_s=100.0, now_s=t)
        drive(20)
        extra.update(damage=3, impact_s=t, impact_force=4000.0)
        drive(SETTLE_S + 2)
        self.assertEqual((h.state()["kind"], h.state()["minor"]), ("contact", False))
        drive(120)
        extra["damage"] = 4
        drive(SETTLE_S + 2)
        inc = h.state()
        self.assertEqual((inc["kind"], inc["damage_before"], inc["damage_after"], inc["open"]), ("damage", 3, 4, False))
        self.assertFalse(inc["minor"])
        # The page's rule, as read above, 200 s after it with a 44 s repair to come: still shown.
        ago_s, repair, rechecking = 200.0, True, None
        fresh = inc["open"] or ago_s < (60 if inc["minor"] else 90) or rechecking == inc["n"] or (repair and not inc["minor"])
        self.assertTrue(fresh)

    def test_pit_tyre_gauge_shows_the_four_corners(self):
        self.assertIn(".gauge .quad{display:grid;grid-template-columns:1fr 1fr;", self.pit)
        self.assertIn(".gauge .quad .hit{color:var(--crit)}", self.pit)
        quad = _body(self.pit, "function gaugeQuad")
        self.assertIn("el('span', lost && lost[i] != null && lost[i] >= 1 ? 'hit' : '')", quad)
        self.assertIn("el('small', '', w), document.createTextNode(num(tread[i], 0) + '%')", quad)
        gauges = _body(self.pit, "function drawGauges")
        # Only when the incident took 1% or more off a wheel: not for ordinary uneven wear, which
        # would shrink the big figure within a few laps of every stint.
        self.assertIn("const lost = s.incident ? s.incident.lost_pct : null;", gauges)
        self.assertIn("if (hitWheels(lost).length) return gaugeQuad('g-tyres', t.tread_pct, lost, sub, lvl);", gauges)
        self.assertNotIn("uneven", gauges.split("const lost")[1])
        self.assertIn("filter(x => x[0] != null && x[0] >= 1)", self.pit[self.pit.index("const hitWheels"):])
        # A failed tyre and the finish still come first, as they did.
        self.assertLess(gauges.index("(t.failed || []).length"), gauges.index("gaugeQuad("))
        self.assertLess(gauges.index("if (p.finished)"), gauges.index("gaugeQuad("))
        # The gauge value stays big: the grid is half the size of the single figure, no smaller.
        self.assertIn(".gauge .v{font-size:clamp(30px,6vw,100px)", self.pit)
        self.assertIn("font-size:.55em", self.pit[self.pit.index(".gauge .quad{"):])

    def test_wheel_order_matches_the_tyre_tracker(self):
        from race_engineer import tyres
        self.assertEqual(list(tyres.WHEELS), ["FL", "FR", "RL", "RR"])
        for page in (self.main, self.pit):
            self.assertIn("const HIT_WHEELS = ['FL', 'FR', 'RL', 'RR'];", page)


class IncidentStateTests(unittest.TestCase):
    """Once the Engineer sends the incident (hits.py), the keys the pages read are in its state."""

    def test_the_state_has_the_keys_the_pages_read(self):
        try:
            from race_engineer import hits  # noqa: F401
            from race_engineer.engineer import Engineer
            from race_engineer.simulator import Simulator
        except ImportError as exc:  # pragma: no cover - the core part is not in this checkout yet
            self.skipTest(f"no hit tracker yet: {exc}")
        sim, eng = Simulator(race_minutes=10, seed=1), Engineer(log_dir=None)
        state = None
        for _ in range(300):
            sim.step(0.5)
            state = eng.update(sim.snapshot())
        self.assertIn("incident", state)
        self.assertIn("damage", state)
        self.assertIsNone(state["incident"])                          # nothing happened in this race
        self.assertIn("rate_since_hit", state["tyres"])
        self.assertIn("uneven_pct", state["tyres"])
        if state["damage"] is not None:
            self.assertLessEqual(set(state["damage"]), DAMAGE_KEYS)


if __name__ == "__main__":
    unittest.main()
