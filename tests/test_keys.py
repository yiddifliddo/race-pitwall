"""The plan keys (race_engineer/keys.py), what they do in the app (App.key_action, POST /api/key),
and the plans read out when they are ready (pitcalls.plans_words). No real keyboard is watched
and nothing is played (the voice is off or in dry-run)."""
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer import keys  # noqa: E402
from race_engineer.pitcalls import PitCalls, key_words, plan_stage, plans_words  # noqa: E402
from race_engineer.server import App, keys_line  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402
from race_engineer.strategist import Strategist  # noqa: E402


class ComboTests(unittest.TestCase):
    def test_parse_and_format(self):
        self.assertEqual(keys.parse_combo("Shift+A"), (frozenset({"Shift"}), 0x41))
        self.assertEqual(keys.normal(" ctrl + alt + f5 "), "Ctrl+Alt+F5")
        self.assertEqual(keys.normal("win+ctrl+numpad1"), "Ctrl+Win+NumPad1")
        self.assertEqual(keys.normal("\tShift+A\n"), "Shift+A")          # any spacing
        self.assertEqual(keys.normal("b"), "B")
        self.assertEqual(keys.normal(""), "")

    def test_punctuation_arrows_and_number_pad(self):
        self.assertEqual(keys.parse_combo("-"), (frozenset(), 0xBD))
        self.assertEqual(keys.normal("shift+-"), "Shift+-")
        self.assertEqual(keys.normal("Alt+."), "Alt+.")
        self.assertEqual(keys.normal("ctrl+["), "Ctrl+[")
        self.assertEqual(keys.normal("Minus"), "-")
        self.assertEqual(keys.parse_combo("Ctrl++"), (frozenset({"Ctrl"}), 0xBB))   # the + key is the = key
        self.assertEqual(keys.parse_combo("Ctrl+Plus"), (frozenset({"Ctrl"}), 0xBB))
        self.assertEqual(keys.normal("numpad+"), "NumPadPlus")
        self.assertEqual(keys.normal("Shift+NumPad-"), "Shift+NumPad-")
        self.assertEqual(keys.normal("numpad*"), "NumPad*")
        self.assertEqual(keys.normal("ctrl+up"), "Ctrl+Up")
        self.assertEqual(keys.normal("Right"), "Right")
        self.assertEqual(keys.normal("pause"), "Pause")
        for text in ("-", "Shift+-", "Ctrl++", "NumPad+", "Alt+Left"):
            self.assertEqual(keys.normal(keys.normal(text)), keys.normal(text))     # the written form reads back

    def test_every_key_name_reads_back(self):
        for vk in sorted(set(keys._NAME_OF_VK) | keys._PUNCT_VKS):
            for mods in (frozenset(), frozenset({"Ctrl", "Alt"})):
                if vk == keys.VK["Pause"] and "Ctrl" in mods:
                    continue
                with self.subTest(vk=hex(vk), mods=mods):
                    self.assertEqual(keys.parse_combo(keys.format_combo(mods, vk)), (mods, vk))
        self.assertNotIn("+", [keys.key_name(v) for v in keys._PUNCT_VKS])   # "+" joins keys, never one

    def test_keys_said_aloud(self):
        from race_engineer.pitcalls import key_words
        self.assertEqual(key_words(["Shift+-", "Shift+[", "Shift+]"]), "Shift minus, left bracket or right bracket")
        self.assertEqual(key_words(["Ctrl+Plus", "NumPad-"]), "Ctrl plus or number pad minus")
        self.assertEqual(key_words(["Shift+A", "Shift+B", "Shift+C"]), "Shift A, B or C")
        plan_keys = [keys.SUGGESTED[a] for a in ("plan_a", "plan_b", "plan_c")]
        self.assertEqual(key_words(plan_keys), "Shift left bracket, minus or B")
        self.assertEqual(key_words(["Ctrl+\\", "Alt+'"]), "Ctrl backslash or Alt quote")

    def test_the_backtick_alone(self):
        # Ask Bernie's key: the backtick (US VK_OEM_3, 0xC0) with no modifier, said "backtick".
        mods, vk = keys.parse_combo("`")
        self.assertEqual(mods, frozenset())
        self.assertEqual(vk, keys._layout_vk("`")[0])
        self.assertIn(vk, (0xC0, 0xDF))                                    # a US or a UK keyboard
        self.assertEqual(keys.normal(" ` "), "`")
        self.assertEqual(keys.normal(keys.format_combo(frozenset(), vk)), "`")
        self.assertEqual(keys.spoken("`"), "backtick")
        self.assertEqual(key_words(["`"]), "backtick")
        self.assertEqual(keys.normal("Ctrl+`"), "Ctrl+`")
        self.assertEqual(key_words(["Ctrl+`"]), "Ctrl backtick")

    def test_a_shifted_character_is_shift_and_its_key(self):
        self.assertEqual(keys.parse_combo("{"), (frozenset({"Shift"}), 0xDB))
        self.assertEqual(keys.normal("{"), "Shift+[")
        self.assertEqual(keys.normal("ctrl+}"), "Ctrl+Shift+]")
        self.assertEqual(keys.normal("_"), "Shift+-")
        self.assertEqual(keys.problems({"plan_a": "{", "plan_b": "Shift+["})[0],
                         "Shift+[ is set for both Plan A and Plan B.")

    def test_bad_combos_say_why(self):
        for bad in ("Shift+", "Hyper+A", "Shift+Tab", "+A", "Shift+\t", "\x1b", "\b", "\U0001F600", "++",
                    "Shift+NumPad1", "Shift+NumPad.", "Ctrl+Pause", "Key65", "Key300"):
            with self.assertRaises(ValueError):
                keys.parse_combo(bad)

    def test_the_example_key_is_free_in_le_mans_ultimate(self):
        # Shift+A is the throttle too in Le Mans Ultimate, so the message does not suggest it.
        with self.assertRaises(ValueError) as cm:
            keys.parse_combo("Shift+")
        self.assertIn("Shift+B", str(cm.exception))
        self.assertNotIn("Shift+A", str(cm.exception))

    def test_problems(self):
        self.assertEqual(keys.problems(keys.DEFAULT_BIND), [])
        p = keys.problems({"plan_a": "Shift+A", "plan_b": "shift+a", "plan_c": "Shift+Tab"})
        self.assertEqual(len(p), 2, p)
        self.assertTrue(any("both" in x for x in p))

    def test_load(self):
        self.assertEqual(keys.load({}), {"on": True, "game_only": True, "bind": keys.DEFAULT_BIND})
        got = keys.load({"keys": {"on": False, "game_only": "no", "bind": {"plan_a": "ctrl+1", "plan_b": "Bad+X",
                                                                          "unlock": "Shift+U", "nope": "Shift+N"}}})
        self.assertFalse(got["on"])
        self.assertTrue(got["game_only"])
        want = dict(keys.SUGGESTED, plan_a="Ctrl+1", unlock="Shift+U", consistency="")   # Shift+U is the driver's
        self.assertEqual(got["bind"], want)                                  # plan_b: "Bad+X" is left out

    def test_the_gaps_key(self):
        self.assertEqual(keys.ACTIONS["gaps"], "Gaps now")
        self.assertEqual(keys.DEFAULT_BIND["gaps"], "Shift+G")
        self.assertEqual(keys.problems(keys.DEFAULT_BIND), [])
        # A driver who already set Shift+G for something else keeps it; the gaps key is left off.
        got = keys.load({"keys": {"bind": {"unlock": "Shift+G"}}})
        self.assertEqual((got["bind"]["unlock"], got["bind"]["gaps"]), ("Shift+G", ""))
        self.assertEqual(keys.problems(got["bind"]), [])
        # Set by the driver, it is kept.
        self.assertEqual(keys.load({"keys": {"bind": {"gaps": "Alt+G"}}})["bind"]["gaps"], "Alt+G")

    def test_the_pace_sector_and_consistency_keys(self):
        self.assertEqual((keys.ACTIONS["pace"], keys.ACTIONS["sectors"], keys.ACTIONS["consistency"]),
                         ("Pace", "Sector times", "Consistency"))
        self.assertEqual((keys.DEFAULT_BIND["pace"], keys.DEFAULT_BIND["sectors"], keys.DEFAULT_BIND["consistency"]),
                         ("Shift+D", "Shift+X", "Shift+U"))
        self.assertEqual(keys.problems(keys.DEFAULT_BIND), [])
        self.assertEqual(len(set(keys.DEFAULT_BIND.values())), len(keys.DEFAULT_BIND))
        # Not on the letters Le Mans Ultimate binds with no Shift on the sim PC (P pit request, S starter,
        # K seat), nor iRacing's Shift+T and Shift+V.
        for combo in ("Shift+P", "Shift+S", "Shift+K", "Shift+T", "Shift+V"):
            self.assertNotIn(combo, keys.DEFAULT_BIND.values())
        # A key the driver already set for something else stays theirs; that default is left off.
        for action, combo in (("pace", "Shift+D"), ("sectors", "Shift+X"), ("consistency", "Shift+U")):
            got = keys.load({"keys": {"bind": {"repeat": combo}}})
            self.assertEqual((got["bind"]["repeat"], got["bind"][action]), (combo, ""), action)
            self.assertEqual(keys.problems(got["bind"]), [])
            others = {a for a in ("pace", "sectors", "consistency") if a != action}
            self.assertTrue(all(got["bind"][a] == keys.DEFAULT_BIND[a] for a in others))
        # Set by the driver (even to nothing), it is kept.
        got = keys.load({"keys": {"bind": {"pace": "Alt+P", "sectors": "", "consistency": "F9"}}})
        self.assertEqual((got["bind"]["pace"], got["bind"]["sectors"], got["bind"]["consistency"]), ("Alt+P", "", "F9"))
        # Keys saved before these keys existed (a start window's whole set, Shift+P on the plans read
        # out): all three come on with their defaults.
        saved = {"plan_a": "Shift+[", "plan_b": "Shift+-", "plan_c": "Shift+B", "unlock": "Alt+G", "plans": "Shift+P",
                 "repeat": "Ctrl+,", "tyres": "Alt+8"}
        got = keys.load({"keys": {"bind": saved}})
        self.assertEqual((got["bind"]["pace"], got["bind"]["sectors"], got["bind"]["consistency"]),
                         ("Shift+D", "Shift+X", "Shift+U"))
        self.assertEqual(keys.problems(got["bind"]), [])
        # A watcher with the defaults runs each of them (in the game window only).
        seen = []
        w = keys.KeyWatcher(keys.DEFAULT_BIND, seen.append, foreground=lambda: "Le Mans Ultimate.exe")
        for letter in "DXU":
            w.key_down(keys.VK[letter], frozenset({"Shift"}))
            w.key_up(keys.VK[letter])
        self.assertEqual([w._jobs.get_nowait() for _ in range(3)], ["pace", "sectors", "consistency"])


# The keys Le Mans Ultimate's controls use, written as keys.py names them. Le Mans Ultimate binds a key
# by itself and ignores Shift, Ctrl and Alt (Shift+P is P, its Pit Request), so no suggested key may be
# on one of these, whatever is held with it. From the game's default keyboard map, UserData\Controller\
# Presets\keyboard.json in the Le Mans Ultimate install (read by hand on the sim PC, December 2026;
# DirectInput key codes): Z brake, C CPU time and the cameras, F frame rate, R instant replay, Y restart
# race, A throttle, I AI control, ] toggle cursor, the comma and the full stop (steering, and the field
# of view), / launch control, = triples, 1 to 4 and 6, F1 to F9 (quick chat), F12 screenshot, Tab,
# Enter, Backspace, the arrows (pit menu), Insert, Home, End, PageUp, PageDown, the number pad 1 to 9
# and its Enter (cameras), and the right Shift and right Ctrl (MFD pages; the keys are pressed with the
# left ones). And as tried on the sim PC: P pit request, S the starter, K the seat.
# The test never reads the game's files.
LMU_KEYS = {"Z", "C", "F", "R", "Y", "A", "I", "P", "S", "K", "]", ",", ".", "/", "=",
            "1", "2", "3", "4", "6", "Tab", "Enter", "Backspace", "Up", "Down", "Left", "Right",
            "Insert", "Home", "End", "PageUp", "PageDown"} | {f"F{n}" for n in range(1, 10)} | {"F12"} \
    | {f"NumPad{n}" for n in range(1, 10)}


class SuggestedKeysTests(unittest.TestCase):
    def test_the_set(self):
        self.assertEqual(keys.DEFAULT_BIND, keys.SUGGESTED)
        self.assertEqual(set(keys.SUGGESTED), set(keys.ACTIONS))           # a key for every action
        self.assertEqual(keys.SUGGESTED, {
            "plan_a": "Shift+[", "plan_b": "Shift+-", "plan_c": "Shift+B", "undercut": "Shift+'", "cover": "Ctrl+[",
            "unlock": "Alt+'", "plans": "Shift+\\", "repeat": "Ctrl+\\", "voice": "Alt+\\", "tyres": "Alt+8",
            "temps": "Ctrl+'", "gaps": "Shift+G", "pace": "Shift+D", "sectors": "Shift+X", "consistency": "Shift+U",
            "limits": "Shift+8", "ask": "`"})
        self.assertEqual(keys.problems(keys.SUGGESTED), [])
        self.assertEqual(len(set(keys.SUGGESTED.values())), len(keys.SUGGESTED))
        for action, combo in keys.SUGGESTED.items():
            self.assertEqual(keys.normal(combo), combo, action)               # written the standard way

    def test_none_is_on_a_key_le_mans_ultimate_uses(self):
        for action, combo in keys.SUGGESTED.items():
            *mods, base = combo.split("+")
            with self.subTest(action=action, combo=combo):
                self.assertNotIn(base, LMU_KEYS)
                # Never the key alone, but Ask Bernie: the backtick, which no game here uses.
                self.assertEqual(bool(mods), action != "ask")
                self.assertNotIn("Win", mods)
        for old in ("Shift+A", "Shift+C", "Shift+P"):                       # throttle, cameras, pit request
            self.assertNotIn(old, keys.SUGGESTED.values())

    def test_a_fresh_settings_gets_the_whole_set(self):
        for settings in ({}, {"keys": {}}, {"keys": {"on": True, "bind": {}}}, {"voice": {"on": True}}, None):
            got = keys.load(settings)
            self.assertEqual(got["bind"], keys.SUGGESTED, settings)
            self.assertEqual(keys.problems(got["bind"]), [])
            self.assertTrue(all(got["bind"].values()))

    def test_saved_keys_without_ask_bernie_get_the_backtick(self):
        # Keys saved before Ask Bernie: every one kept, and the new action gets its suggested key.
        saved = {a: c for a, c in keys.SUGGESTED.items() if a != "ask"}
        saved["plan_a"] = "Shift+A"
        got = keys.load({"keys": {"on": True, "bind": saved}})
        self.assertEqual(got["bind"]["ask"], "`")
        self.assertEqual(got["bind"]["plan_a"], "Shift+A")
        self.assertEqual(keys.problems(got["bind"]), [])

    def test_saved_keys_are_kept(self):
        # A start window saves every action, "" for none: all of it is the driver's, none suggested.
        saved = {a: "" for a in keys.ACTIONS}
        saved.update(plan_a="Shift+A", plan_b="Shift+B", plan_c="Shift+C", gaps="Shift+G", repeat="F9")
        got = keys.load({"keys": {"on": True, "game_only": True, "bind": saved}})
        self.assertEqual(got["bind"], saved)
        # One action saved as none stays none; the rest are suggested.
        got = keys.load({"keys": {"bind": {"plan_a": ""}}})
        self.assertEqual(got["bind"], dict(keys.SUGGESTED, plan_a=""))

    def test_a_saved_key_on_a_suggested_combo_leaves_that_suggestion_off(self):
        for action, combo in keys.SUGGESTED.items():
            other = "repeat" if action != "repeat" else "voice"
            got = keys.load({"keys": {"bind": {other: combo}}})
            with self.subTest(action=action, combo=combo):
                self.assertEqual(got["bind"][other], combo)                  # the driver's
                self.assertEqual(got["bind"][action], "")                    # that suggestion left off
                self.assertEqual(got["bind"], dict(keys.SUGGESTED, **{other: combo, action: ""}))
                self.assertEqual(keys.problems(got["bind"]), [])
        # A saved key that is not a key is left out, and that action keeps its suggested key.
        got = keys.load({"keys": {"bind": {"plan_a": "Hyper+Q"}}})
        self.assertEqual(got["bind"]["plan_a"], "Shift+[")

    def test_a_layout_that_cannot_type_a_key_leaves_it_off(self):
        # On a German layout [ needs AltGr: the race engineer cannot watch it, so no key.
        real = keys._layout_vk
        with mock.patch.object(keys, "_layout_vk", lambda ch: None if ch == "[" else real(ch)):
            got = keys.suggested()
            self.assertEqual((got["plan_a"], got["cover"]), ("", ""))
            self.assertEqual(keys.load({})["bind"], got)
            self.assertEqual(keys.problems(keys.load({})["bind"]), [])
            self.assertEqual({a: c for a, c in got.items() if c},
                             {a: c for a, c in keys.SUGGESTED.items() if a not in ("plan_a", "cover")})


class SuggestedKeysDocsTests(unittest.TestCase):
    """What the docs say about the suggested keys. iRacing's published keyboard template
    (iracing.com/keyboard-shortcuts, checked December 2026) has Shift+[ as "Increase Driving View",
    [ alone as the field of view and - alone as brake bias, and no Ctrl+[ at all."""
    ROOT = Path(__file__).resolve().parents[1]
    DOCS = ("README.md", "CHANGELOG.md", "docs/USER-MANUAL.md", "packaging/READ ME.txt")

    def text(self, name):
        return " ".join((self.ROOT / name).read_text(encoding="utf-8").split())

    def test_the_iracing_note_follows_its_template(self):
        for name in self.DOCS:
            with self.subTest(name):
                text = self.text(name)
                self.assertIn("increase driving view", text)
                self.assertNotIn("Ctrl+[ also move", text)
                self.assertNotIn("Shift+[ and Ctrl+[", text)

    def test_drivers_who_never_saved_keys_are_told_plan_a_b_and_c_move(self):
        for name in self.DOCS:
            with self.subTest(name):
                text = self.text(name).replace("` ", " ").replace("`", "")
                self.assertIn("never saved keys", text)
                self.assertIn('"plan_a": "Shift+A", "plan_b": "Shift+B",', text)
        # What the docs give to keep the old keys reads back as the old keys.
        old ={"plan_a": "Shift+A", "plan_b": "Shift+B", "plan_c": "Shift+C"}
        self.assertEqual({a: c for a, c in keys.load({"keys": {"bind": old}})["bind"].items() if a in old}, old)

    def test_the_full_stop_is_named_with_the_comma(self):
        # Le Mans Ultimate's default map steers with the comma and the full stop.
        for name in ("docs/USER-MANUAL.md", "docs/ARCHITECTURE.md", "race_engineer/keys.py"):
            with self.subTest(name):
                self.assertIn("comma and full stop", self.text(name))


class WatcherTests(unittest.TestCase):
    # The watcher's own rules, with keys of the tests' own (letters read the same on every layout).
    BIND = {"plan_a": "Shift+A", "plan_b": "Shift+B", "plan_c": "Shift+C"}

    def watcher(self, front="Le Mans Ultimate.exe", game_only=True):
        seen = []
        w = keys.KeyWatcher(self.BIND, seen.append, game_only=game_only, foreground=lambda: front)
        return w, seen

    def test_the_suggested_keys_in_the_game(self):
        w = keys.KeyWatcher(keys.SUGGESTED, print, foreground=lambda: "Le Mans Ultimate.exe")
        for action, combo in keys.SUGGESTED.items():
            mods, vk = keys.parse_combo(combo)
            with self.subTest(action=action, combo=combo):
                self.assertEqual(w.key_down(vk, mods), action)
                w.key_up(vk)
                if mods:                                                # Ask Bernie's backtick is the key alone
                    self.assertIsNone(w.key_down(vk, frozenset()))      # the key alone: the game's, not ours
                    w.key_up(vk)
                else:
                    self.assertIsNone(w.key_down(vk, frozenset({"Shift"})))   # Shift+` (a tilde): not ours
                    w.key_up(vk)

    def test_shift_a_in_the_game(self):
        w, _ = self.watcher()
        self.assertEqual(w.key_down(0x41, frozenset({"Shift"})), "plan_a")
        self.assertEqual(w._jobs.get_nowait(), "plan_a")

    def test_other_programs_and_other_modifiers_do_nothing(self):
        w, _ = self.watcher(front="Discord.exe")
        self.assertIsNone(w.key_down(0x41, frozenset({"Shift"})))
        w.key_up(0x41)
        w, _ = self.watcher()
        self.assertIsNone(w.key_down(0x41, frozenset()))                  # plain "a"
        w.key_up(0x41)
        self.assertIsNone(w.key_down(0x41, frozenset({"Shift", "Ctrl"})))
        w.key_up(0x41)
        self.assertIsNone(w.key_down(0x51, frozenset({"Shift"})))         # Shift+Q: nothing set
        w, _ = self.watcher(front="iRacingSim64DX11.exe")
        self.assertEqual(w.key_down(0x43, frozenset({"Shift"})), "plan_c")
        w, _ = self.watcher(front="notepad.exe", game_only=False)
        self.assertEqual(w.key_down(0x42, frozenset({"Shift"})), "plan_b")

    def test_a_held_key_counts_once(self):
        w, _ = self.watcher()
        self.assertEqual(w.key_down(0x41, frozenset({"Shift"})), "plan_a")
        self.assertIsNone(w.key_down(0x41, frozenset({"Shift"})))         # Windows repeating it
        w.key_up(0x41)
        self.assertEqual(w.key_down(0x41, frozenset({"Shift"})), "plan_a")

    def test_actions_run_on_the_worker(self):
        w, seen = self.watcher()
        w.key_down(0x42, frozenset({"Shift"}))
        w._jobs.put(None)
        w._work()
        self.assertEqual(seen, ["plan_b"])

    def test_no_keys_or_not_windows(self):
        w = keys.KeyWatcher({}, print)
        self.assertFalse(w.start())
        self.assertEqual(w.problem, "no keys set")
        with mock.patch.object(keys.sys, "platform", "linux"):
            w = keys.KeyWatcher(keys.DEFAULT_BIND, print)
            self.assertFalse(w.start())
            self.assertIn("Windows", w.problem)

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_real_watch_starts_and_stops(self):
        w = keys.KeyWatcher({"plan_a": "Ctrl+Alt+Shift+F24"}, lambda a: None)
        self.assertTrue(w.start(), w.problem)
        thread_id = w._thread_id
        self.assertTrue(thread_id)
        w.stop()
        for _ in range(50):
            if not w.running:
                break
            import time
            time.sleep(0.05)
        self.assertFalse(w.running)


PLANS = [
    {"id": "A", "key": "long", "name": "Run long", "save_pct": 0.0,
     "stops": [{"lap": 13}, {"lap": 26}]},
    {"id": "B", "key": "now", "name": "Pit now", "save_pct": 0.0, "stops": [{"lap": 5}, {"lap": 14}, {"lap": 27}]},
    {"id": "C", "key": "save", "name": "Save fuel", "save_pct": 4.5, "stops": [{"lap": 20}]},
]


class PlansWordsTests(unittest.TestCase):
    def test_words(self):
        w = plans_words(PLANS, {"recommended": "A"}, 5, {"A": "Shift+A", "B": "Shift+B", "C": "Shift+C"})
        self.assertEqual(w, "Plans ready. Plan A, run long: 2 stops, box lap 13. Plan B, pit now: 3 stops, "
                            "box this lap. Plan C, save fuel: 1 stop, box lap 20, saving 4.5 percent. "
                            "Plan A recommended. Which plan? Shift A, B or C.")

    def test_without_keys_and_no_stop(self):
        w = plans_words([{"id": "A", "name": "No stop", "stops": []}], None, 3)
        self.assertEqual(w, "Plans ready. Plan A, no stop: no stop. Which plan? Lock one on the pit screen.")

    def test_key_words(self):
        self.assertEqual(key_words(["Shift+A", "Shift+B"]), "Shift A or B")
        self.assertEqual(key_words(["Ctrl+Alt+F1"]), "Ctrl Alt F1")
        self.assertEqual(key_words(["F1", "Shift+B"]), "F1 or Shift B")

    def state(self, **over):
        st = {"session": {"elapsed_s": 100.0, "race": True, "finished": False},
              "player": {"id": 1, "lap": 3, "laps_done": 2, "in_pit": False},
              "cars": [{"id": 1, "frac": 0.3}], "plans": PLANS, "call": {"recommended": "A"}, "guide": None}
        st.update(over)
        return st

    def test_said_once_when_ready_late(self):
        # The earliest stop (lap 13, "Pit now" left out) is 10 laps away: said once, not twice.
        calls = PitCalls(plan_calls=True, choose_keys={"A": "Shift+A"})
        self.assertEqual(calls.update(self.state()), [])                   # settling
        st = self.state(session={"elapsed_s": 103.0, "race": True, "finished": False})
        said = calls.update(st)
        self.assertEqual(len(said), 1)
        self.assertTrue(said[0].startswith("Plans ready."))
        self.assertFalse(said[0].urgent)
        st["session"]["elapsed_s"] = 300.0
        self.assertEqual(calls.update(st), [])

    def test_endurance_twenty_then_ten_laps_before(self):
        plans = [{"id": "A", "key": "long", "name": "Run long", "stops": [{"lap": 40}]},
                 {"id": "B", "key": "now", "name": "Pit now", "stops": [{"lap": 2}]},
                 {"id": "C", "key": "early", "name": "Early", "stops": [{"lap": 36}]}]
        calls, t, heard = PitCalls(plan_calls=True), [0.0], []

        def at(lap, guide=None, stops=0):
            for _ in range(2):
                t[0] += 5
                st = self.state(plans=plans, guide=guide,
                                session={"elapsed_s": t[0], "race": True, "finished": False},
                                player={"id": 1, "lap": lap, "laps_done": lap - 1, "in_pit": False},
                                cars=[{"id": 1, "frac": 0.3, "pit_stops": stops}])
                heard.extend((lap, c) for c in calls.update(st))

        for lap in range(2, 30):
            at(lap)
        self.assertEqual([lap for lap, _ in heard], [16, 26])                # 20 and 10 laps before lap 36
        heard.clear()
        plans[0]["stops"], plans[2]["stops"] = [{"lap": 80}], [{"lap": 76}]    # after the first stop
        for lap in range(37, 70):
            at(lap, guide={"key": "long"} if lap >= 60 else None, stops=1)
        self.assertEqual([lap for lap, _ in heard], [56])                    # locked by lap 66: not again

    def test_stage(self):
        self.assertEqual(plan_stage(PLANS, 3), 10)                           # lap 13 is 10 away
        self.assertEqual(plan_stage(PLANS, 0), 20)
        self.assertEqual(plan_stage([{"id": "A", "key": "long", "stops": [{"lap": 50}]}], 5), None)
        self.assertEqual(plan_stage([{"id": "A", "key": "none", "stops": []}], 5), 20)

    def test_not_when_locked_practice_first_lap_or_off(self):
        for st in (self.state(guide={"key": "long"}),
                   self.state(session={"elapsed_s": 100.0, "race": False, "finished": False}),
                   self.state(player={"id": 1, "lap": 1, "laps_done": 0, "in_pit": False}),
                   self.state(call={"thinking": True})):
            calls = PitCalls(plan_calls=True)
            calls.update(st)
            st["session"]["elapsed_s"] += 10
            self.assertEqual(calls.update(st), [], st)
        calls = PitCalls()                                                 # off unless asked for
        calls.update(self.state())
        self.assertEqual(calls.update(self.state(session={"elapsed_s": 110.0, "race": True})), [])


# The data run's ratio line, with the first real data run's figures (datarun.ratio_line).
RATIO_LINE = ("This car needs fuel ratio 0.82. You are on 0.60: the fuel runs out before the energy. "
              "Set 0.82 at the stop. All New Mediums.")


class AppKeyTests(unittest.TestCase):
    """App.key_action and POST /api/key with the demo race and the voice off (nothing is played)."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.app = App(lambda: Simulator(race_minutes=30, speed=1000), log_dir=d.name, use_claude=False,
                       strategist=Strategist(enabled=False), voice=False,
                       key_settings={"on": True, "game_only": True, "bind": dict(keys.DEFAULT_BIND)})
        self.said = []
        self.app.speaker.say = lambda text, urgent=True, even_if_off=False, **kw: self.said.append(text) or True

    def run_until_plans(self):
        for _ in range(20000):
            state = self.app.engineer.update(self.app.source.poll())
            if state["plans"] and state["player"].get("laps_done", 0) >= 1:
                return state
        self.fail("no plans")

    def test_no_plans_yet(self):
        self.assertEqual(self.app.key_action("plan_a"), (False, "No plans yet."))
        self.assertEqual(self.said, ["No plans yet."])

    def test_lock_unlock_and_read(self):
        state = self.run_until_plans()
        plan = state["plans"][0]
        done, words = self.app.key_action("plan_a")
        self.assertTrue(done)
        self.assertTrue(words.startswith("Plan A locked."), words)
        state = self.app.engineer.update(self.app.source.poll())
        self.assertEqual(state["guide"]["key"], plan["key"])
        self.assertIn("locked already", self.app.key_action("plan_a")[1])
        self.assertEqual(self.app.key_action("plan_c"), (False, "No Plan C right now.")) \
            if len(state["plans"]) < 3 else None
        done, words = self.app.key_action("plans")
        self.assertTrue(words.startswith("Plan A is locked."), words)
        self.assertIn("Which plan? Shift left bracket", words)
        self.assertEqual(self.app.key_action("unlock"), (True, "Plan unlocked."))
        state = self.app.engineer.update(self.app.source.poll())
        self.assertIsNone(state["guide"])
        self.assertEqual(self.app.key_action("unlock"), (False, "No plan locked."))

    def test_repeat_and_voice(self):
        self.assertEqual(self.app.key_action("repeat"), (False, "Nothing said yet."))
        self.app.speaker.last = "Box this lap."
        self.assertEqual(self.app.key_action("repeat"), (True, "Box this lap."))
        with mock.patch.object(self.app.speaker, "warm"):
            self.assertEqual(self.app.key_action("voice"), (True, "Voice on."))
        self.assertTrue(self.app.speaker.on)
        self.assertEqual(self.app.key_action("voice"), (True, "Voice off."))

    def fresh_state(self, **kw):
        """A state as the Engineer leaves it, the car seen just now."""
        st = {"session": {"elapsed_s": 500.0, "finished": False}, "player": {"id": 1, "lap": 8, "in_pit": False},
              "next_stop": {"phase": "run", "laps_until": 3, "countdown": None}, "data_run": None,
              "data_run_calls": None}
        st.update(kw)
        self.app.engineer._last_state = st
        self.app.engineer.car_seen_at = time.monotonic()

    def test_repeat_says_the_stop_while_it_is_counted_down(self):
        words = "Box in 3 laps. Energy to 100 percent, 30 laps. Fuel ratio 0.82. 82 litres. All New Mediums."
        self.app.speaker.last = "Gap ahead 2.4 seconds."
        self.fresh_state(next_stop={"phase": "run", "laps_until": 3, "countdown": {"head": "BOX IN 3 LAPS",
                                                                                   "words": words}})
        self.assertEqual(self.app.key_action("repeat"), (True, words))
        self.assertEqual(self.said, [words])
        # In the pits for it: the same card says "In the pits. ...".
        pit = "In the pits. Energy to 100 percent, 30 laps. Fuel ratio 0.82. 82 litres. All New Mediums."
        self.fresh_state(player={"id": 1, "lap": 11, "in_pit": True},
                         next_stop={"phase": "pit", "countdown": {"head": "IN THE PITS", "words": pit}})
        self.assertEqual(self.app.key_action("repeat"), (True, pit))
        # No stop within 5 laps: the last call, as before.
        self.fresh_state()
        self.assertEqual(self.app.key_action("repeat"), (True, "Gap ahead 2.4 seconds."))
        # An old update (no car seen for a while): never an old stop as if it were now.
        self.fresh_state(next_stop={"countdown": {"words": words}})
        self.app.engineer.car_seen_at = time.monotonic() - 60.0
        self.assertEqual(self.app.key_action("repeat"), (True, "Gap ahead 2.4 seconds."))

    def test_repeat_says_the_data_runs_garage_line_in_the_garage(self):
        start = "Practice data run, 60 minutes. Virtual energy 50 percent, 16 laps. Fuel ratio 0.99."
        lines = {"n": 1, "lines": [{"key": "datarun_start", "text": start, "at_s": 10.0},
                                   {"key": "datarun_ratio", "text": RATIO_LINE, "at_s": 400.0}]}
        self.app.speaker.last = "Gap ahead 2.4 seconds."
        self.fresh_state(player={"id": 1, "lap": 0, "in_pit": True}, data_run={"phase": "garage"},
                         data_run_calls=lines)
        self.assertEqual(self.app.key_action("repeat"), (True, start))
        # Back in the garage by the menu: the line for that, the latest one.
        again = dict(lines, lines=lines["lines"] + [{"key": "datarun_garage", "text": "That was the garage, not a "
                                                     "pit stop.", "at_s": 900.0}])
        # Said alone (the load had not changed since the start line): the key adds the load to set,
        # so the driver is always told what to set.
        start_load = {"energy_pct": 50, "energy_laps": 16.0, "fuel_ratio": 0.99, "fuel_l": 50.0}
        self.fresh_state(player={"id": 1, "lap": 9, "in_pit": True}, data_run={"phase": "garage", "start": start_load},
                         data_run_calls=again)
        self.assertEqual(self.app.key_action("repeat")[1], "That was the garage, not a pit stop. Set virtual energy "
                                                           "50 percent. Fuel ratio 0.99. You should see 50 litres.")
        # Said with a new load already: that line as it was.
        new = "That was the garage, not a pit stop. Set virtual energy 100 percent. Fuel ratio 0.88."
        newer = dict(lines, lines=lines["lines"] + [{"key": "datarun_garage", "text": new, "at_s": 900.0}])
        self.fresh_state(player={"id": 1, "lap": 9, "in_pit": True}, data_run={"phase": "garage", "start": start_load},
                         data_run_calls=newer)
        self.assertEqual(self.app.key_action("repeat")[1], new)
        # On track in the first stint: the ratio line (below).
        self.fresh_state(data_run={"phase": "run1"}, data_run_calls=lines)
        self.assertEqual(self.app.key_action("repeat"), (True, RATIO_LINE))

    def test_repeat_says_the_data_runs_ratio_line_until_the_countdown_takes_over(self):
        # The first real data run: 2.73 L and 3.36 % a lap, out on 100 % and 60 L, the stop on lap 16.
        start = "Practice data run, 60 minutes. Virtual energy 63 percent, 18 laps. Fuel ratio 0.99."
        lines = {"n": 1, "lines": [{"key": "datarun_start", "text": start, "at_s": 10.0}]}
        self.app.speaker.last = "Gap ahead 2.4 seconds."
        # Before the line is said: the last call.
        self.fresh_state(player={"id": 1, "lap": 5, "in_pit": False}, data_run={"phase": "run1"},
                         data_run_calls=lines)
        self.assertEqual(self.app.key_action("repeat"), (True, "Gap ahead 2.4 seconds."))
        # The out-lap check (what the car reads) is said first: the key says that until the ratio line.
        seen = ("The car reads virtual energy 100 percent. Fuel ratio 0.60. 60 litres. The fuel runs out first. "
                "Box at the end of lap 16.")
        lines = dict(lines, lines=lines["lines"] + [{"key": "datarun_seen", "text": seen, "at_s": 60.0}])
        self.fresh_state(player={"id": 1, "lap": 5, "in_pit": False}, data_run={"phase": "run1"},
                         data_run_calls=lines)
        self.assertEqual(self.app.key_action("repeat"), (True, seen))
        # With nothing known as the car left, the lap to box on comes after the check: the two together.
        plain = "The car reads virtual energy 100 percent. Fuel ratio 0.60. 60 litres."
        box = "The fuel runs out first. Box at the end of lap 14."
        later = dict(lines, lines=lines["lines"][:1] + [{"key": "datarun_seen", "text": plain, "at_s": 60.0},
                                                        {"key": "datarun_plan", "text": box, "at_s": 200.0}])
        self.fresh_state(player={"id": 1, "lap": 2, "in_pit": False}, data_run={"phase": "run1"},
                         data_run_calls=later)
        self.assertEqual(self.app.key_action("repeat"), (True, f"{plain} {box}"))
        # The stop brought forward after the out-lap check: the key says the new lap, never the old one.
        moved = "Box earlier, at the end of lap 13: the fuel will not last to lap 14."
        earlier = dict(later, lines=later["lines"] + [{"key": "datarun_moved", "text": moved, "at_s": 300.0}])
        self.fresh_state(player={"id": 1, "lap": 3, "in_pit": False}, data_run={"phase": "run1"},
                         data_run_calls=earlier)
        self.assertEqual(self.app.key_action("repeat"), (True, moved))
        # Said on lap 7: the key says it again, on every lap until the countdown.
        said = dict(lines, lines=lines["lines"] + [{"key": "datarun_ratio", "text": RATIO_LINE, "at_s": 700.0}])
        for lap in (7, 9, 10):
            self.fresh_state(player={"id": 1, "lap": lap, "in_pit": False}, data_run={"phase": "run1"},
                             data_run_calls=said)
            self.assertEqual(self.app.key_action("repeat"), (True, RATIO_LINE), lap)
        # 5 laps out the countdown takes over, to the pit exit (the rules as they were).
        words = "Box in 5 laps. Energy to 100 percent, 30 laps. Fuel ratio 0.82. 82 litres. All New Mediums."
        self.fresh_state(player={"id": 1, "lap": 11, "in_pit": False}, data_run={"phase": "run1"},
                         data_run_calls=said, next_stop={"phase": "run", "laps_until": 5,
                                                         "countdown": {"head": "BOX IN 5 LAPS", "words": words}})
        self.assertEqual(self.app.key_action("repeat"), (True, words))
        pit = "In the pits. Energy to 100 percent, 30 laps. Fuel ratio 0.82. 82 litres. All New Mediums."
        self.fresh_state(player={"id": 1, "lap": 15, "in_pit": True}, data_run={"phase": "box"},
                         data_run_calls=said, next_stop={"phase": "pit", "countdown": {"head": "IN THE PITS",
                                                                                       "words": pit}})
        self.assertEqual(self.app.key_action("repeat"), (True, pit))
        # After the stop: the line is spent (it was for the stop), the last call again.
        self.fresh_state(player={"id": 1, "lap": 17, "in_pit": False}, data_run={"phase": "run2"},
                         data_run_calls=said)
        self.assertEqual(self.app.key_action("repeat"), (True, "Gap ahead 2.4 seconds."))
        # An old update: never the line as if it were now.
        self.fresh_state(data_run={"phase": "run1"}, data_run_calls=said)
        self.app.engineer.car_seen_at = time.monotonic() - 60.0
        self.assertEqual(self.app.key_action("repeat"), (True, "Gap ahead 2.4 seconds."))

    def test_repeat_in_the_demo_race_says_the_countdown_of_the_stop(self):
        # Through the real Engineer: 5 laps or less before the stop, the repeat key says the stop's
        # countdown call with its set-up, as Main's stop box shows it.
        self.app.speaker.last = "Lap 1:49.3."
        for _ in range(40000):
            state = self.app.engineer.update(self.app.source.poll())
            card = state["next_stop"].get("countdown")
            if card and card["laps_until"] == 4:
                break
        else:
            self.fail("no stop within 5 laps")
        self.assertEqual(card["head"], "BOX IN 4 LAPS")
        done, words = self.app.key_action("repeat")
        self.assertTrue(done)
        self.assertEqual(words, card["words"])
        self.assertTrue(words.startswith("Box in 4 laps. Energy to ")
                        and words.endswith((" All New Mediums.", " Keep These Tyres.")), words)

    def post(self, body, ip="127.0.0.1", origin=None, raw=None):
        data = raw if raw is not None else json.dumps(body).encode()
        headers = {"Content-Length": str(len(data)), "Content-Type": "application/json"}
        if origin:
            headers["Origin"] = origin
        return self.app.key_post(ip, headers, io.BytesIO(data).read, 8765)

    def test_http_rules(self):
        self.assertEqual(self.post({"action": "plan_b"})[0], 200)
        self.assertEqual(self.post({"action": "plan_b"}, ip="192.168.1.50")[0], 403)
        self.assertEqual(self.post({"action": "plan_b"}, origin="http://evil.example")[0], 403)
        self.assertEqual(self.post({"action": "plan_b"}, origin="http://localhost:8765")[0], 200)
        self.assertEqual(self.post({"action": "launch"})[0], 400)
        self.assertEqual(self.post(None, raw=b"x" * 300)[0], 400)
        self.assertEqual(self.post(None, raw=b"{not json")[0], 400)

    def test_choose_keys_and_status(self):
        if sys.platform == "win32":
            self.assertEqual(self.app.choose_keys(), {"A": "Shift+[", "B": "Shift+-", "C": "Shift+B",
                                                      "U": "Shift+'", "D": "Ctrl+["})
        self.assertEqual(self.app.keys_status()["on"], False)              # not started in tests
        self.assertEqual(keys_line({"on": True, "game_only": True, "keys": {"plan_b": "Shift+B", "plan_a": "Shift+A"}},
                                   {"on": True}),
                         "Keys: Plan A Shift+A, Plan B Shift+B (only while the game is in front)")
        self.assertEqual(keys_line({}, {"on": False}), "Keys: off")


if __name__ == "__main__":
    unittest.main()
