"""Track Guide Mode's corner data (trackcorners.py and web/track-corners.json): which layout a track
name and lap length of the game are, what is never told apart by length, what the shipped file
holds (short tips, corners in lap order, no speeds in km/h, nothing personal), that it goes in the
download but is never served, and that nothing here can raise.

No game, no server, no sound, no network: the shipped file, and made-up files in a temporary folder.
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import schedule, trackcorners, trackguide, voice  # noqa: E402
from race_engineer.trackcorners import Corners, find, lookup, read  # noqa: E402

WEB = ROOT / "race_engineer" / "web"
FILE = WEB / "track-corners.json"

# Le Mans Ultimate's own course names and lap lengths (its results files, 24 Dec 2026), and the
# layout each one is.
SEEN = (
    ("Bahrain International Circuit", 5386.8, "BahrainWEC_2023/Bahrain"),
    ("Bahrain Outer Circuit", 3511.1, "BahrainWEC_2023/Outer"),
    ("Bahrain Paddock Circuit", 3810.8, "BahrainWEC_2023/Paddock"),
    ("Circuit de Barcelona", 4655.1, "Barcelona_2025/ELMS"),
    ("Circuit of the Americas", 5497.4, "CotAWEC_2024/Cota"),
    ("Daytona International Speedway Road Course", 5733.8, "Daytona_2026/Daytona"),
    ("Fuji Speedway", 4535.8, "FujiWEC_2023/Fuji"),
    ("Autodromo Enzo e Dino Ferrari", 4900.7, "ImolaWEC_2024/Imola"),
    ("Aut\u00f3dromo Jos\u00e9 Carlos Pace", 4273.2, "Interlagos_2024/Interlagos"),
    ("WeatherTech Raceway Laguna Seca", 3590.4, "LagunaSeca_2026/Laguna"),
    ("Circuit de la Sarthe", 13624.0, "LeMans_2023/LeMans"),
    ("Autodromo Nazionale Monza", 5780.6, "Monza_2023/Monza"),
    ("Monza Curva Grande Circuit", 5745.1, "Monza_2023/Grande"),
    ("Paul Ricard - 1A", 5698.6, "PaulRicard_2025/1A"),
    ("Paul Ricard - ELMS", 5807.3, "PaulRicard_2025/ELMS"),
    ("Algarve International Circuit", 4635.3, "PortimaoWEC_2023/Portimao"),
    ("Lusail International Circuit", 5405.4, "Qatar_2024/Qatar"),
    ("Michelin Raceway Road Atlanta", 4083.5, "RoadAtlanta_2026/RoadAtlanta"),
    ("Sebring International Raceway", 5820.3, "Sebring_2023/Sebring"),
    ("Sebring School Circuit", 3083.3, "Sebring_2023/School"),
    ("Silverstone Grand Prix Circuit - ELMS", 5869.2, "Silverstone_2025/ELMS"),
    ("Circuit de Spa-Francorchamps", 6981.6, "Spa_2023/Spa"),
    ("Watkins Glen International", 5454.9, "WatkinsGlen_2026/WatkinsGlen"),
)
# Told apart by name only, never by length.
PAIRS = (("PaulRicard_2025/1A", "PaulRicard_2025/1AV2"), ("Monza_2023/Monza", "Monza_2023/Grande"),
         ("LeMans_2023/LeMans", "LeMans_2023/Mulsanne"), ("Silverstone_2025/WEC", "Silverstone_2025/ELMS"),
         ("FujiWEC_2023/Fuji", "FujiWEC_2023/FujiCl"))
NAME_ONLY = {k for pair in PAIRS for k in pair} | {"PaulRicard_2025/1AV2Short"}
# Names the game might give a layout it has not been seen to name (made up for these tests).
MADE_UP = ("Paul Ricard - 1AV2", "Paul Ricard - 1A-V2", "Circuit Paul Ricard", "Paul Ricard - 1AV2 Short",
           "Le Mans Mulsanne Circuit", "Circuit de la Sarthe - Mulsanne", "24 Heures du Mans",
           "Silverstone Grand Prix Circuit", "Silverstone Grand Prix Circuit - WEC", "Silverstone Circuit",
           "Fuji Speedway Classic", "Fuji Speedway - Classic Layout", "Monza Circuit", "Autodromo Nazionale Monza GP")
PRIVATE = re.compile(r"[A-Za-z]:[\\/]|\\\\|/home/|/Users/|Users\\|AppData|https?:|www\.|@|\d{1,3}(?:\.\d{1,3}){3}", re.I)


def shipped() -> dict:
    return json.loads(FILE.read_bytes().decode("utf-8"))


def venue(key: str) -> str:
    return key.split("/")[0]


def sweep(length: float, pct: float = 3.0, step: float = 0.05):
    """Lap lengths from `pct` % under `length` to `pct` % over it."""
    n = round(pct / step)
    return [length * (1.0 + k * step / 100.0) for k in range(-n, n + 1)]


def strings(v):
    """Every key and every text value of a JSON value."""
    if isinstance(v, dict):
        for k, x in v.items():
            yield k
            yield from strings(x)
    elif isinstance(v, list):
        for x in v:
            yield from strings(x)
    elif isinstance(v, str):
        yield v


class ByNameTests(unittest.TestCase):
    def test_every_seen_name_with_its_length_finds_its_layout(self):
        self.assertEqual(len(SEEN), 23)
        self.assertEqual(len({name for name, _l, _k in SEEN}), 23)
        for name, length, key in SEEN:
            with self.subTest(name=name):
                got = lookup(name, length)
                self.assertIsNotNone(got)
                self.assertEqual((got["key"], got["by"], got["game_len"]), (key, "name", length))
                self.assertEqual(find(name, length), (key, "name"))
                self.assertTrue(got["c"])
                self.assertTrue(got["title"])
                # As the game gives it: any case, and the length to many places.
                self.assertEqual(lookup(name.upper(), length + 0.04)["key"], key)

    def test_the_file_has_those_names_and_no_other(self):
        names = shipped()["names"]
        self.assertEqual(names, {schedule._fold(name): [key, length] for name, length, key in SEEN})

    def test_a_length_within_half_a_percent_is_that_layout(self):
        for name, length, key in SEEN:
            for pct in (-0.45, 0.45):
                with self.subTest(name=name, pct=pct):
                    self.assertEqual(lookup(name, length * (1 + pct / 100))["key"], key)

    def test_a_length_point_six_percent_off_finds_none(self):
        for name, length, _key in SEEN:
            for pct in (-0.6, 0.6, -5.0, 5.0, 100.0):
                with self.subTest(name=name, pct=pct):
                    self.assertIsNone(lookup(name, length * (1 + pct / 100)))
                    key, why = find(name, length * (1 + pct / 100))
                    self.assertIsNone(key)
                    self.assertIn("the name is known with a lap of", why)

    def test_a_name_never_seen_at_no_venue_finds_none(self):
        lengths = [length for _n, length, _k in SEEN]
        for name in ("Some Other Circuit", "Nordschleife", "Circuit", "International Raceway", "Grand Prix Circuit"):
            for length in lengths:
                self.assertIsNone(lookup(name, length), (name, length))
        self.assertEqual(find("Some Other Circuit", 5000.0), (None, "the name is not known"))


class NoGuideTests(unittest.TestCase):
    def test_a_guessed_layout_is_given_with_no_guide(self):
        for name, length, key in (("Bahrain Paddock Circuit", 3810.8, "BahrainWEC_2023/Paddock"),
                                  ("Sebring School Circuit", 3083.3, "Sebring_2023/School")):
            got = lookup(name, length)
            self.assertEqual((got["key"], got["sure"], got["guide"], got["why"]), (key, "guess", False, "guess"))
            self.assertFalse(trackguide.layout_ok(got))
            self.assertTrue(trackguide.layout_title(got))
        got = lookup("Fuji Speedway", 4535.8)
        self.assertEqual((got["sure"], got["guide"], got["why"]), ("ok", True, None))
        self.assertTrue(trackguide.layout_ok(got))

    def test_the_flag_is_what_the_guide_itself_goes_by(self):
        data = trackcorners.load()
        self.assertIsNone(data.problem)
        why = {}
        for key in data.layouts:
            got = data.entry(key)
            self.assertEqual(got["guide"], trackguide.layout_ok(got), key)
            self.assertEqual(got["guide"], got["why"] is None, key)
            self.assertEqual(trackguide.layout_title(got), got["title"])
            self.assertIsInstance(got["c"], list)
            if got["why"]:
                why[key] = got["why"]
        self.assertEqual(why, {"BahrainWEC_2023/Endurance": "guess", "BahrainWEC_2023/Paddock": "guess",
                               "FujiWEC_2023/FujiCl": "no length", "PaulRicard_2025/1AV2Short": "guess",
                               "Sebring_2023/School": "guess", "Silverstone_2025/International": "guess"})

    def test_no_length_and_no_places(self):
        doc = {"v": 1, "names": {"a": ["V/A", 4000.0], "b": ["V/B", 5000.0], "c": ["V/C", 6000.0]}, "venues": {},
               "layouts": {"V/A": {"title": "A", "len": None, "sure": "ok", "c": [{"n": "1", "pos": 100}]},
                           "V/B": {"title": "B", "len": 5000, "sure": "ok", "c": [{"n": "1", "pos": None}]},
                           "V/C": {"title": "C", "len": 6000, "sure": "ok", "c": [{"n": "1", "pos": 100}]}}}
        data = Corners(doc)
        self.assertEqual([lookup(n, m, data=data)["why"] for n, m in (("A", 4000), ("B", 5000), ("C", 6000))],
                         ["no length", "no places", None])
        for name, length in (("A", 4000), ("B", 5000), ("C", 6000)):
            got = lookup(name, length, data=data)
            self.assertEqual(got["guide"], trackguide.layout_ok(got))


class SameCornersTests(unittest.TestCase):
    def test_same_is_followed(self):
        data = trackcorners.load()
        sames = {k: lay["same"] for k, lay in data.layouts.items() if "same" in lay}
        self.assertEqual(sames, {"ImolaWEC_2024/ImolaELMS": "ImolaWEC_2024/Imola",
                                 "PortimaoWEC_2023/PortimaoELMS": "PortimaoWEC_2023/Portimao",
                                 "Spa_2023/SpaELMS": "Spa_2023/Spa", "Spa_2023/SpaEnd": "Spa_2023/Spa"})
        for key, base in sames.items():
            got, of = data.entry(key), data.entry(base)
            self.assertEqual(got["c"], of["c"], key)
            self.assertTrue(got["c"])
            self.assertEqual(got["key"], key)
            self.assertNotEqual(got["title"], of["title"])
            self.assertTrue(got["guide"], key)
            self.assertNotIn("same", got)

    def test_a_same_that_leads_nowhere_is_no_guide(self):
        doc = {"v": 1, "names": {"a": ["V/A", 4000.0], "b": ["V/B", 5000.0], "c": ["V/C", 6000.0]}, "venues": {},
               "layouts": {"V/A": {"title": "A", "len": 4000, "sure": "ok", "same": "V/A"},
                           "V/B": {"title": "B", "len": 5000, "sure": "ok", "same": "V/Gone"},
                           "V/C": {"title": "C", "len": 6000, "sure": "ok", "same": "V/A"}}}
        data = Corners(doc)
        for name, length in (("A", 4000), ("B", 5000), ("C", 6000)):
            got = lookup(name, length, data=data)
            self.assertEqual((got["c"], got["guide"], got["why"]), ([], False, "no places"))

    def test_what_is_given_is_a_copy(self):
        got = lookup("Fuji Speedway", 4535.8)
        first = json.dumps(got, sort_keys=True)
        got["c"][0]["tips"]["all"].append("Changed.")
        got["c"].pop()
        got["title"] = "Changed"
        self.assertEqual(json.dumps(lookup("Fuji Speedway", 4535.8), sort_keys=True), first)


class ByVenueTests(unittest.TestCase):
    """A name the game has not been seen to give: by the venue's word in it, then by length among
    that venue's layouts."""

    def test_a_layout_not_seen_yet_is_found_by_its_venue_and_length(self):
        for name, length, key in (("Circuit of the Americas - National", 3690.0, "CotAWEC_2024/National"),
                                  ("Watkins Glen International - Short", 3925.0, "WatkinsGlen_2026/WatkinsGlenShort"),
                                  ("Lusail Short Circuit", 3701.0, "Qatar_2024/QatarShort"),
                                  ("Silverstone National Circuit", 2639.0, "Silverstone_2025/National"),
                                  ("Indianapolis Motor Speedway Road Course", 3925.0, "Indianapolis_2026/Indianapolis_RC"),
                                  ("Grand Prix of Long Beach", 3150.0, "LongBeach_2026/LongBeach"),
                                  ("Bahrain Endurance Circuit", 6280.0, "BahrainWEC_2023/Endurance"),
                                  ("Silverstone International Circuit", 2979.0, "Silverstone_2025/International")):
            with self.subTest(name=name):
                got = lookup(name, length)
                self.assertIsNotNone(got)
                self.assertEqual((got["key"], got["by"], got["game_len"]), (key, "venue", None))
                self.assertEqual(find(name, length), (key, "venue"))
        # Found, but a guessed layout is still no guide.
        self.assertFalse(lookup("Bahrain Endurance Circuit", 6280.0)["guide"])
        self.assertTrue(lookup("Lusail Short Circuit", 3701.0)["guide"])

    def test_only_within_one_and_a_half_percent(self):
        self.assertEqual(lookup("Circuit of the Americas - National", 3702 * 1.014)["key"], "CotAWEC_2024/National")
        self.assertEqual(lookup("Circuit of the Americas - National", 3702 * 0.986)["key"], "CotAWEC_2024/National")
        for length in (3702 * 1.016, 3702 * 0.984, 5497.4, 5513.0, 100.0):
            self.assertIsNone(lookup("Circuit of the Americas - National", length), length)
        self.assertEqual(find("Circuit of the Americas - National", 4500.0)[1], "no layout of that venue is that long")

    def test_the_same_corners_under_other_pits(self):
        for name, length, base in (("Circuit de Spa-Francorchamps - Endurance", 6981.6, "Spa_2023/Spa"),
                                   ("Autodromo Enzo e Dino Ferrari - ELMS", 4900.7, "ImolaWEC_2024/Imola"),
                                   ("Algarve International Circuit - ELMS", 4635.3, "PortimaoWEC_2023/Portimao")):
            with self.subTest(name=name):
                got = lookup(name, length)
                self.assertEqual((venue(got["key"]), got["by"], got["guide"]), (venue(base), "venue", True))
                self.assertNotEqual(got["key"], base)
                self.assertEqual(got["c"], trackcorners.load().entry(base)["c"])

    def test_a_name_that_fits_two_venues_finds_none(self):
        doc = {"v": 1, "names": {},
               "venues": {"One/A": ["alpha"], "Two/B": ["bravo"]},
               "layouts": {"One/A": {"title": "A", "len": 4000, "sure": "ok", "c": [{"n": "1", "pos": 100}]},
                           "Two/B": {"title": "B", "len": 4000, "sure": "ok", "c": [{"n": "1", "pos": 100}]}}}
        data = Corners(doc)
        self.assertEqual(find("Alpha Ring", 4000, data), ("One/A", "venue"))
        self.assertEqual(find("Bravo Ring", 4000, data), ("Two/B", "venue"))
        self.assertEqual(find("Alpha Bravo Ring", 4000, data), (None, "the name fits more than one venue"))

    def test_two_layouts_of_a_venue_near_in_length_find_none(self):
        def data(b_len, c_len=None):
            lay = {"V/A": {"title": "A", "len": 4000, "sure": "ok", "c": [{"n": "1", "pos": 100}]},
                   "V/B": {"title": "B", "len": b_len, "sure": "ok", "c": [{"n": "1", "pos": 100}]}}
            if c_len is not None:
                lay["V/C"] = {"title": "C", "len": c_len, "sure": "ok", "c": [{"n": "1", "pos": 100}]}
            return Corners({"v": 1, "names": {"vringb": ["V/B", float(b_len or 1)]} if b_len else {},
                            "venues": {"V/A": ["vring"]}, "layouts": lay})
        self.assertEqual(find("V Ring Other", 4000, data(5000)), ("V/A", "venue"))
        # Within 2.5% of each other: by name only, whatever the length.
        for b_len in (4000, 4040, 4099, 3905):
            for length in sweep(4000.0):
                self.assertIsNone(find("V Ring Other", length, data(b_len))[0], (b_len, length))
        self.assertEqual(find("V Ring Other", 4000, data(4040))[1],
                         "two layouts of that venue are that long: by name only")
        # Well apart: found within 1.5% of its own length, and not beyond.
        for pct in (-1.45, -1.0, 0.0, 1.0, 1.45):
            self.assertEqual(find("V Ring Other", 4000 * (1 + pct / 100), data(4400)), ("V/A", "venue"), pct)
        for pct in (-3.0, -1.55, 1.55, 3.0, 10.0):
            self.assertEqual(find("V Ring Other", 4000 * (1 + pct / 100), data(4400)),
                             (None, "no layout of that venue is that long"), pct)
        # 3% apart: found at its own length, not at one the other is nearly as near to.
        self.assertEqual(find("V Ring Other", 4000, data(4120)), ("V/A", "venue"))
        self.assertEqual(find("V Ring Other", 4050, data(4120)),
                         (None, "two layouts of that venue are near that length"))
        # A layout of the venue with no length could be any length: by name only.
        self.assertEqual(find("V Ring Other", 4000, data(5000, c_len=0)),
                         (None, "a layout of that venue has no length: by name only"))

    def test_a_seen_layout_is_never_given_under_another_name(self):
        # The venue rule is for the layouts not seen yet only.
        for name, length in (("Fuji Speedway - WEC", 4535.8), ("Daytona Road Course", 5733.8),
                             ("Sebring 12 Hours Course", 5820.3), ("Bahrain Grand Prix Circuit", 5386.8),
                             ("Road Atlanta", 4083.5), ("Laguna Seca", 3590.4), ("Interlagos", 4273.2)):
            self.assertIsNone(lookup(name, length), name)


class NeverByLengthTests(unittest.TestCase):
    def test_the_pairs_told_apart_by_name_never_cross(self):
        data = trackcorners.load()
        seen = {key: (name, length) for name, length, key in SEEN}
        for pair in PAIRS:
            lengths = {m for k in pair for m in (data.seen.get(k), data.layouts[k].get("len")) if m}
            tries = sorted({round(x, 1) for m in lengths for x in sweep(m)})
            for k in pair:
                other = pair[1] if k == pair[0] else pair[0]
                if k in seen:                       # its own name, at any length near either of the two
                    name = seen[k][0]
                    for length in tries:
                        got = lookup(name, length)
                        self.assertIn(got and got["key"], (None, k), (name, length))
                        self.assertNotEqual(got and got["key"], other)
                    self.assertEqual(lookup(name, seen[k][1])["key"], k)
                    if other in seen:               # ... and at the other's own length: never the other
                        got = lookup(name, seen[other][1])
                        self.assertNotEqual(got and got["key"], other, name)

    def test_a_name_not_seen_never_gives_one_of_them(self):
        data = trackcorners.load()
        lengths = {m for k in NAME_ONLY for m in (data.seen.get(k), data.layouts[k].get("len")) if m}
        tries = sorted({round(x, 1) for m in lengths for x in sweep(m, pct=2.0, step=0.1)})
        for name in MADE_UP:
            self.assertNotIn(schedule._fold(name), data.names, name)
            for length in tries:
                got = lookup(name, length)
                self.assertNotIn(got and got["key"], NAME_ONLY, (name, length))
        # Monza's two are both seen, each under its own name with its own length.
        self.assertIsNone(lookup("Autodromo Nazionale Monza", 5745.1))
        self.assertIsNone(lookup("Monza Curva Grande Circuit", 5780.6))
        # Paul Ricard has a layout with no length, so none of its layouts is ever picked by length.
        for name in ("Paul Ricard - 3A", "Paul Ricard - 1AV2", "Circuit Paul Ricard"):
            for length in (3793.0, 5698.6, 5752.0, 5771.0, 5807.3, 5821.0):
                self.assertIsNone(lookup(name, length), (name, length))

    def test_near_equal_lengths_at_other_venues_never_match(self):
        data = trackcorners.load()
        every = sorted({m for k in data.layouts for m in (data.seen.get(k), data.layouts[k].get("len")) if m})
        for name, _length, key in SEEN:             # a seen name with any other circuit's length
            for length in every:
                got = lookup(name, length)
                self.assertIn(got and got["key"], (None, key), (name, length))
        for name, length, key in SEEN:              # a name of one venue never gives a layout of another
            for other in ("Some Other Circuit", "Grand Prix Circuit - ELMS", "International Circuit"):
                self.assertIsNone(lookup(other, length), (other, length))
        # The near-equal ones, by name: Sebring / Paul Ricard ELMS / Monza / Silverstone ELMS,
        # Algarve / Barcelona, Bahrain / Lusail, and COTA National / Lusail Short.
        for name, length, want in (("Lusail International Circuit", 5386.8, "Qatar_2024/Qatar"),
                                   ("Bahrain International Circuit", 5405.4, "BahrainWEC_2023/Bahrain"),
                                   ("Algarve International Circuit", 4655.1, "PortimaoWEC_2023/Portimao"),
                                   ("Circuit de Barcelona", 4635.3, "Barcelona_2025/ELMS"),
                                   ("Sebring International Raceway", 5807.3, "Sebring_2023/Sebring"),
                                   ("Paul Ricard - ELMS", 5820.3, "PaulRicard_2025/ELMS"),
                                   ("Autodromo Nazionale Monza", 5807.3, "Monza_2023/Monza"),
                                   ("Circuit of the Americas - National", 3701.0, "CotAWEC_2024/National"),
                                   ("Lusail Short Circuit", 3702.0, "Qatar_2024/QatarShort")):
            self.assertEqual(lookup(name, length)["key"], want, (name, length))
        for name, length in (("Sebring International Raceway", 5869.2), ("Silverstone Grand Prix Circuit - ELMS", 5820.3),
                             ("Autodromo Nazionale Monza", 5820.3)):
            self.assertIsNone(lookup(name, length), (name, length))

    def test_a_venues_word_is_in_no_other_venues_name(self):
        doc = shipped()
        self.assertEqual(sorted(doc["venues"]), sorted(set(doc["layouts"]) - {key for _n, _l, key in SEEN}))
        self.assertEqual(len(doc["venues"]), 18)
        words = {}
        for key, ws in doc["venues"].items():
            self.assertTrue(ws, key)
            for w in ws:
                self.assertEqual(w, schedule._fold(w))
                self.assertGreaterEqual(len(w), trackcorners.MIN_WORD)
                words.setdefault(w, set()).add(venue(key))
        for w, venues in words.items():
            self.assertEqual(len(venues), 1, w)
            for folded, (key, _length) in doc["names"].items():
                if w in folded:
                    self.assertEqual({venue(key)}, venues, (w, folded))
            for other, there in words.items():
                if other != w and (w in other or other in w):
                    self.assertEqual(there, venues, (w, other))
        # Every word is one the calendar's own table knows the track by, or part of one.
        known = {a for names in schedule.TRACK_ALIASES.values() for a in names}
        for w in words:
            self.assertTrue(any(w in a or a in w for a in known), w)


class ShippedFileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = FILE.read_bytes()
        cls.text = cls.raw.decode("utf-8")
        cls.doc = json.loads(cls.text)

    def corners(self):
        for key, lay in self.doc["layouts"].items():
            for c in lay.get("c", ()):
                yield key, c

    def test_its_name_and_its_place(self):
        self.assertTrue(FILE.is_file())
        self.assertEqual(trackcorners.FILE, "track-corners.json")
        self.assertEqual(trackcorners.PATH, FILE)
        self.assertIn("track-corners.json", {p.name for p in WEB.iterdir()})       # the exact name, and its case
        for p in [*WEB.iterdir(), *(ROOT / "race_engineer").glob("*.py"), *(ROOT / "tests").glob("*.py")]:
            self.assertNotIn("barcelona", p.name.lower())

    def test_it_is_one_line_of_minified_json(self):
        self.assertFalse(self.raw.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\n", self.raw)
        self.assertNotIn(b"\r", self.raw)
        self.assertEqual(self.text, json.dumps(self.doc, ensure_ascii=False, separators=(",", ":")))
        self.assertLess(len(self.raw), 400_000)

    def test_its_shape(self):
        self.assertEqual(list(self.doc), ["v", "names", "venues", "layouts"])
        self.assertEqual(self.doc["v"], 1)
        self.assertEqual(len(self.doc["layouts"]), 41)
        files = set()
        for key, lay in self.doc["layouts"].items():
            self.assertRegex(key, r"^[A-Za-z]+_20\d\d/[A-Za-z0-9_]+$")
            files.add(venue(key))
            self.assertLessEqual(set(lay), {"title", "len", "sure", "same", "c"}, key)
            self.assertIn(lay["sure"], ("ok", "guess"), key)
            self.assertTrue(isinstance(lay["title"], str) and lay["title"].strip(), key)
            self.assertTrue(lay["len"] is None or (isinstance(lay["len"], (int, float)) and 2000 < lay["len"] < 14000), key)
            self.assertNotEqual("same" in lay, "c" in lay, key)
            if "same" in lay:
                self.assertIn("c", self.doc["layouts"][lay["same"]], key)
                self.assertEqual(venue(lay["same"]), venue(key))
                self.assertEqual(lay["len"], self.doc["layouts"][lay["same"]]["len"])
        self.assertEqual(len(files), 20)
        for key, c in self.corners():
            self.assertEqual(list(c), ["n", "name", "say", "dir", "pos", "key", "tips"], key)
            self.assertTrue(c["n"] is None or isinstance(c["n"], str), key)
            self.assertIn(c["dir"], ("R", "L", "kink", "chicane", "R-L", ""), key)
            self.assertIsInstance(c["key"], bool, key)
            self.assertEqual(list(c["tips"]), ["all", "gt", "proto"], key)
            # The spoken name is the name up to its " (" or " / ", and there is none without a name.
            if c["name"] is None:
                self.assertIsNone(c["say"], key)
            else:
                self.assertEqual(c["say"], re.split(r" \(| / ", c["name"])[0].strip(), (key, c["name"]))
                self.assertTrue(c["say"])
        for name, (key, length) in self.doc["names"].items():
            self.assertIn(key, self.doc["layouts"])
            self.assertIsInstance(length, float)

    def test_every_tip_is_at_most_nine_words(self):
        n = 0
        for key, c in self.corners():
            for group in ("all", "gt", "proto"):
                self.assertLessEqual(len(c["tips"][group]), 3, (key, c["n"]))
                for tip in c["tips"][group]:
                    n += 1
                    self.assertIsInstance(tip, str)
                    self.assertEqual(tip, tip.strip())
                    self.assertTrue(1 <= len(tip.split()) <= 9, (key, c["n"], tip))
        self.assertGreater(n, 1500)

    def test_every_line_is_said_whole(self):
        # The voice drops what is not a plain letter, a figure or one of a few marks, with no pause
        # (voice.plain), and reads a figure and the letters after it apart (voice.spoken). No line the
        # guide makes from the shipped file may lose a letter or a pause that way.
        n = folded = paused = 0
        for key, c in self.corners():
            for group in (None, "gt", "proto"):
                lines = trackguide.corner_lines(c, group)
                tips = trackguide.corner_tips(c, group)
                if tips:
                    self.assertEqual(len(lines), len(tips), (key, c["n"]))     # one line a tip, in step
                for line in lines:
                    n += 1
                    self.assertEqual(voice.plain(line), line, (key, c["n"], line))
                    self.assertTrue(line.isascii(), (key, line))
                    heard = voice.spoken(line)
                    self.assertNotRegex(heard, r"\b(?:st|nd|rd|th)\b", (key, line))
                    self.assertTrue(line.endswith("."), (key, line))
            for tip in c["tips"]["all"] + c["tips"]["gt"] + c["tips"]["proto"]:
                paused += ";" in tip or "?" in tip
            folded += bool(c["say"]) and not c["say"].isascii()
        self.assertGreater(n, 3000)
        # The file does hold such names and tips (so this test is looking at something).
        self.assertGreater(folded, 0)
        self.assertGreater(paused, 100)
        by_say = {c["say"]: c for _key, c in self.corners() if c["say"]}
        self.assertEqual(trackguide.corner_lines(dict(by_say["Portim\u00e3o"], tips={}, dir="R"), None),
                         ["Portimao, right."])
        self.assertEqual(trackguide.corner_lines(dict(by_say["Paul Fr\u00e8re"], tips={}, dir="R"), None),
                         ["Paul Frere, right."])
        self.assertEqual(trackguide.corner_lines(dict(by_say["13th Corner"], tips={}, dir="R"), None),
                         ["Thirteenth Corner, right."])

    def test_corners_are_in_rising_order_of_place(self):
        placed = 0
        for key, lay in self.doc["layouts"].items():
            last = -1
            for c in lay.get("c", ()):
                if c["pos"] is None:
                    continue
                placed += 1
                self.assertTrue(isinstance(c["pos"], int) and not isinstance(c["pos"], bool), (key, c["n"]))
                self.assertGreater(c["pos"], last, (key, c["n"]))
                last = c["pos"]
                if lay["len"] is not None:
                    self.assertLess(c["pos"], lay["len"], (key, c["n"]))
        self.assertGreater(placed, 400)

    def test_every_guided_layout_has_key_corners(self):
        data = trackcorners.load()
        for key in data.layouts:
            got = data.entry(key)
            if got["guide"]:
                keys = sum(1 for c in got["c"] if c["key"] and c["pos"] is not None)
                self.assertGreaterEqual(keys, 3, key)

    def test_no_speed_in_kilometres(self):
        self.assertNotRegex(self.text, re.compile(r"km\s*/\s*h|kph|kmh|\bkm\b", re.I))

    def test_nothing_personal_in_it(self):
        home = Path.home()
        for s in strings(self.doc):
            self.assertIsNone(PRIVATE.search(s), s)
            self.assertNotIn("\\", s)
        low = self.text.lower()
        for word in (str(home), home.as_posix(), "192.168.", "localhost", "sk-ant"):
            self.assertNotIn(word.lower(), low)
        if len(home.name) >= 4:
            self.assertNotIn(home.name.lower(), low)


class NotServedTests(unittest.TestCase):
    def test_the_server_serves_only_its_own_names_and_this_is_not_one(self):
        from race_engineer import server
        self.assertEqual(server.WEB, trackcorners.PATH.parent)
        served = set(server.PAGES.values())
        for table in (server.STATIC, server.ICONS, server.MEDIA):
            served |= {name for name, _ctype in table.values()}
        paths = set(server.PAGES) | set(server.STATIC) | set(server.ICONS) | set(server.MEDIA)
        for name in sorted(served) + sorted(paths):
            self.assertNotIn("track-corners", name.lower())
            self.assertFalse(name.lower().endswith(".json"), name)
        # No page asks for it either: the pages get the guide's state from the server.
        for page in [*WEB.glob("*.html"), *WEB.glob("*.js")]:
            self.assertNotIn("track-corners", page.read_text(encoding="utf-8"), page.name)

    def test_it_goes_in_the_download_and_an_update_brings_it(self):
        build = (ROOT / "packaging" / "build.ps1").read_text(encoding="utf-8")
        self.assertIn(r'--add-data "$src\race_engineer\web;race_engineer\web"', build)
        from race_engineer import updater
        rel = "_internal/race_engineer/web/track-corners.json"
        self.assertEqual(updater.safe_rel(rel), rel)
        self.assertFalse(updater.protected(rel))
        import run
        self.assertIn("trackcorners", run.MODULES)
        self.assertIn("trackguide", run.MODULES)


class NeverRaisesTests(unittest.TestCase):
    def test_bad_names_and_lengths(self):
        nan, inf = float("nan"), float("inf")
        for name in (None, 5, 5.0, True, b"Fuji Speedway", "", "   ", "-", "x" * 5000, ["Fuji Speedway"], {"a": 1},
                     "Fuji Speedway"):
            for length in (None, "4535.8", "", nan, inf, -inf, 0, -4535.8, True, False, [4535.8], {}, 1e300, 10 ** 400):
                self.assertIsNone(lookup(name, length), (name, length))
                self.assertIsNone(find(name, length)[0])
                self.assertIsInstance(find(name, length)[1], str)
        for name in (None, 5, "", "x" * 5000, [], "\x00\x01"):
            self.assertIsNone(lookup(name, 4535.8), name)
        self.assertEqual(find("Fuji Speedway", None), (None, "no lap length"))
        self.assertEqual(find("", 4535.8), (None, "no track name"))

    def test_a_missing_or_corrupt_file_is_no_data(self):
        good = {"v": 1, "names": {"a": ["V/A", 4000.0]}, "venues": {"V/A": ["vring"]},
                "layouts": {"V/A": {"title": "A", "len": 4000, "sure": "ok", "c": [{"n": "1", "pos": 100}]}}}
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            gone = read(tmp / "nothing.json")
            self.assertIn("cannot be read", gone.problem)
            self.assertIn("cannot be read", read(tmp).problem)             # a folder
            cases = {"empty": b"", "words": b"not json at all", "cut": json.dumps(good).encode()[:60],
                     "bytes": b"\xff\xfe\x00\x01", "list": b"[1, 2]", "text": b'"corners"', "null": b"null",
                     "deep": b"[" * 100000, "old": json.dumps(dict(good, v=2)).encode(),
                     "true": json.dumps(dict(good, v=True)).encode(),
                     "none": json.dumps(dict(good, layouts={})).encode(),
                     "wrong": json.dumps(dict(good, layouts=[1])).encode(),
                     "big": b" " * (trackcorners.MAX_BYTES + 1)}
            for label, raw in cases.items():
                with self.subTest(label=label):
                    path = tmp / f"{label}.json"
                    path.write_bytes(raw)
                    data = read(path)
                    self.assertIsInstance(data.problem, str)
                    self.assertEqual((data.names, data.venues, data.layouts, data.seen), ({}, {}, {}, {}))
                    self.assertIsNone(lookup("A", 4000, data=data))
                    self.assertEqual(find("A", 4000, data), (None, data.problem))
            # Parts that are not right are left out; the rest still works.
            odd = {"v": 1,
                   "names": {"a": ["V/A", 4000.0], "b": ["V/Gone", 4000.0], "c": ["V/A"], "d": "V/A", "e": ["V/A", "x"],
                             "f": ["V/A", -1], "g": [5, 4000.0], "": ["V/A", 4000.0], "h": ["V/A", True]},
                   "venues": {"V/A": "vring", "V/B": ["v", 5, None, "Not Folded", "vring"], "V/Gone": ["vring"], "V/C": []},
                   "layouts": {"V/A": {"title": 5, "len": "long", "sure": None, "c": "corners"},
                               "V/B": {"len": 5000, "sure": "ok", "c": [5, None, "x", {"n": "1", "pos": 100}, {"pos": "9"}]},
                               "V/C": ["not a layout"], "": {"c": []}, "V/D": None}}
            path = tmp / "odd.json"
            path.write_text(json.dumps(odd), encoding="utf-8")
            data = read(path)
            self.assertIsNone(data.problem)
            self.assertEqual(data.names, {"a": ("V/A", 4000.0)})
            self.assertEqual(data.venues, {"V/B": ("vring",)})
            self.assertEqual(sorted(data.layouts), ["V/A", "V/B"])
            got = lookup("A", 4000, data=data)
            self.assertEqual((got["key"], got["title"], got["len"], got["sure"], got["c"], got["guide"]),
                             ("V/A", "V/A", None, "guess", [], False))
            got = lookup("V Ring Two", 5000, data=data)
            self.assertEqual((got["key"], got["by"], got["c"], got["guide"]),
                             ("V/B", "venue", [{"n": "1", "pos": 100}, {"pos": "9"}], True))
            # With a byte-order mark, as some editors save it.
            path.write_bytes(b"\xef\xbb\xbf" + json.dumps(good).encode())
            self.assertEqual(lookup("A", 4000, data=read(path))["key"], "V/A")
        for data in (Corners(None), Corners([]), Corners({}), Corners(problem="gone"), "data", 5):
            self.assertIsNone(lookup("A", 4000, data=data))
            self.assertIsNone(find("A", 4000, data)[0])

    def test_the_apps_own_file_is_read_once_and_a_bad_one_is_no_guide(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(trackcorners, "PATH", Path(tmp) / "track-corners.json"), \
                    mock.patch.object(trackcorners, "_loaded", None):
                self.assertIsNone(lookup("Fuji Speedway", 4535.8))
                self.assertIn("cannot be read", trackcorners.problem())
                self.assertIs(trackcorners.load(), trackcorners.load())
                guide = trackguide.TrackGuide(True, lookup=lookup)       # and the guide lives with that
                self.assertEqual(guide.update(None)[1], [])
        self.assertIsNone(trackcorners.problem())
        self.assertIs(trackcorners.load(), trackcorners.load())
        self.assertEqual(lookup("Fuji Speedway", 4535.8)["key"], "FujiWEC_2023/Fuji")


class LogTests(unittest.TestCase):
    def setUp(self):
        from unittest import mock
        patch = mock.patch.object(trackcorners, "_told", set())
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_track_not_found_is_logged_once_with_its_name_and_length(self):
        lines = []
        for _ in range(3):
            self.assertIsNone(lookup("Some Other Circuit", 5123.44, log=lines.append))
        self.assertEqual(lines, ['Track guide: no corner data for "Some Other Circuit" (5123.4 m): the name is not known.'])
        self.assertIsNone(lookup("SOME other circuit", 5123.1, log=lines.append))        # the same track
        self.assertEqual(len(lines), 1)
        self.assertIsNone(lookup("Some Other Circuit", 4000.0, log=lines.append))        # another layout of it
        self.assertIsNone(lookup("Fuji Speedway", 4600.0, log=lines.append))
        self.assertEqual(lines[1:], ['Track guide: no corner data for "Some Other Circuit" (4000.0 m): the name is not known.',
                                     'Track guide: no corner data for "Fuji Speedway" (4600.0 m): '
                                     'the name is known with a lap of 4535.8 m.'])

    def test_a_track_found_is_not_logged_and_a_log_that_fails_is_passed_over(self):
        lines = []
        self.assertIsNotNone(lookup("Fuji Speedway", 4535.8, log=lines.append))
        self.assertIsNotNone(lookup("Bahrain Paddock Circuit", 3810.8, log=lines.append))     # found: no guide, no log
        self.assertEqual(lines, [])

        def broken(line):
            raise OSError("disk full")
        self.assertIsNone(lookup("Some Other Circuit", 5000.0, log=broken))
        self.assertIsNone(lookup("Some Other Circuit", 5000.0, log="not a function"))
        self.assertIsNone(lookup("", 5000.0, log=lines.append))
        self.assertEqual(lines, [])

    def test_the_line_holds_one_line_of_plain_text(self):
        line = trackcorners.miss_words("Odd\r\nName\x00" + "x" * 500, float("nan"), "the name is not known")
        self.assertNotIn("\n", line)
        self.assertNotIn("\r", line)
        self.assertNotIn("\x00", line)
        self.assertLess(len(line), 300)
        self.assertIn("(no length)", line)
        many = []
        for k in range(trackcorners.TOLD_MAX + 50):
            lookup(f"Circuit number {k}", 4000.0, log=many.append)
        self.assertEqual(len(many), trackcorners.TOLD_MAX)


class WithTheGuideTests(unittest.TestCase):
    def test_every_guided_layout_gives_the_guide_lines_to_say(self):
        data = trackcorners.load()
        guided = 0
        for key in data.layouts:
            got = data.entry(key)
            if not got["guide"]:
                continue
            guided += 1
            for group in (None, "gt", "proto"):
                for c in trackguide.layout_corners(got):
                    for line in trackguide.corner_lines(c, group):
                        self.assertNotRegex(line, re.compile(r"km/h|kph", re.I))
                        self.assertTrue(line.endswith((".", "!", "?")), (key, line))
                        self.assertFalse(line.startswith(". "), (key, line))
            guide = trackguide.TrackGuide(True, layout=got)
            self.assertEqual(guide.update(None)[0]["status"], "waiting", key)
            self.assertEqual(guide.update(None)[0]["layout"], got["title"])
        self.assertEqual(guided, 35)


if __name__ == "__main__":
    unittest.main()
