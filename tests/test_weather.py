"""Checks for the weather (weather.py), every car's kind of tyre (compounds.py), tyre wear kept
per condition (tyres.py) and matching earlier sessions by conditions (history.py)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer import history
from race_engineer import weather as wx
from race_engineer.compounds import CompoundBook
from race_engineer.model import CarSnap
from race_engineer.tyres import TyreTracker
from race_engineer.weather import Weather, WeatherTracker, compound_category


def reading(rain=0.0, wet=0.0, lo=None, hi=None, track=30.0, air=20.0, **kw):
    return Weather(rain=rain, wetness=wet, wetness_min=lo, wetness_max=hi, track_temp_c=track, air_temp_c=air,
                   source=kw.pop("source", "sim"), **kw)


def feed(tr, start, end, step=1.0, **kw):
    """Readings every `step` s from `start` to `end`; kw values may be functions of t."""
    t = start
    while t <= end + 1e-9:
        vals = {k: (v(t) if callable(v) else v) for k, v in kw.items()}
        tr.update(t, reading(**vals))
        t += step
    return tr


class HelperTests(unittest.TestCase):
    def test_compound_categories(self):
        for name, cat in (("Medium", "dry"), ("Soft", "dry"), ("Hard", "dry"), ("Wet", "wet"), ("New Wet ", "wet"),
                          ("Rain", "wet"), ("Intermediate", "inter"), ("Medium / Wet", "unknown"),
                          ("Wet / Wet", "wet"), ("Soft / Hard", "dry"), (None, "unknown"), ("", "unknown"),
                          ("N/A", "unknown"), ("-", "unknown"), (" Medium ", "dry")):
            self.assertEqual(compound_category(name), cat, name)

    def test_words_bands_and_numbers(self):
        self.assertEqual(wx.wet_words(0.0), "Dry")
        self.assertEqual(wx.wet_words(0.5), "Moderately wet")
        self.assertEqual(wx.wet_words(1.0), "Extremely wet")
        self.assertIsNone(wx.rain_words(0.01))
        self.assertEqual(wx.rain_words(0.1), "Drizzle")
        self.assertEqual(wx.rain_words(0.9), "Heavy rain")
        self.assertEqual([wx.band(w) for w in (None, 0.05, 0.2, 0.5, 0.9)], ["dry", "dry", "damp", "wet", "very wet"])
        self.assertEqual(wx.norm_precip(50), 0.5)              # a percentage
        self.assertEqual(wx.norm_precip(0.3), 0.3)
        self.assertIsNone(wx.norm_precip(float("nan")))
        self.assertEqual(wx.unit(1.7), 1.0)
        self.assertEqual(wx.unit(-2), 0.0)
        self.assertIsNone(wx.finite(True))
        self.assertIsNone(wx.finite("x"))
        self.assertEqual(wx.IRACING_WET_WORDS[1], "Dry")
        self.assertEqual(wx.IRACING_WET_WORDS[7], "Extremely wet")
        self.assertEqual(wx.norm_precip(0.5, percent=True), 0.005)   # a session seen running 0..100

    def test_iracing_mostly_dry_is_a_dry_lap(self):
        # "Mostly dry" sits inside the dry band (not on its edge at 0.10), and keeps its words.
        w = wx.IRACING_WETNESS[2]
        self.assertEqual(wx.IRACING_WET_WORDS[2], "Mostly dry")
        self.assertEqual(wx.wet_words(w), "Mostly dry")
        self.assertEqual(wx.band(w), "dry")
        self.assertLess(w, wx.TRACK_WET_FROM)
        self.assertEqual(wx.band(wx.IRACING_WETNESS[3]), "damp")        # "Very lightly wet" is damp


class WeatherTrackerTests(unittest.TestCase):
    def test_no_weather_no_state(self):
        tr = WeatherTracker()
        tr.update(10.0, None)
        self.assertIsNone(tr.state())
        self.assertFalse(tr.seen)
        self.assertEqual(tr.lap_conditions(), {"rain": None, "wetness": None, "wetness_min": None,
                                               "wetness_max": None, "track_temp_c": None, "air_temp_c": None})
        self.assertIsNone(tr.lap_wetness())

    def test_rain_needs_a_hold_and_a_flicker_does_not_stop_it(self):
        tr = feed(WeatherTracker(), 0, 60)                       # dry for a minute
        feed(tr, 61, 75, rain=0.3)                               # 15 s of rain: not yet
        self.assertFalse(tr.raining)
        feed(tr, 76, 90, rain=0.3)
        self.assertTrue(tr.raining)
        self.assertEqual(tr.episodes["rain"], 1)
        self.assertEqual(tr.rain_started_at, 61)
        feed(tr, 91, 120, rain=0.0)                              # a 30 s break: a shower flickering
        self.assertTrue(tr.raining)
        feed(tr, 121, 130, rain=0.3)
        feed(tr, 131, 180, rain=0.0)                             # 50 s dry: stopped
        self.assertFalse(tr.raining)
        self.assertEqual(tr.episodes, {"rain": 1, "rain_stop": 1, "drying": 0})

    def test_already_raining_when_the_app_starts_is_not_the_rain_starting(self):
        tr = feed(WeatherTracker(), 0, 10, rain=0.5, wet=0.6)
        self.assertTrue(tr.raining)
        self.assertEqual(tr.episodes["rain"], 0)
        s = tr.state()
        self.assertEqual(s["rain_words"], "Rain")
        self.assertEqual(s["rain_since_s"], 10.0)

    def test_declared_wet_without_a_rain_figure_counts_as_rain(self):
        tr = WeatherTracker()
        for t in range(0, 40):
            tr.update(float(t), Weather(wetness=0.3, declared_wet=t >= 5, source="iracing"))
        self.assertTrue(tr.raining)

    def test_trend_wetter_then_drying_with_hysteresis(self):
        tr = feed(WeatherTracker(), 0, 200, wet=lambda t: 0.001 * t)      # +0.06 a minute
        self.assertEqual(tr.trend, "wetter")
        self.assertAlmostEqual(tr.slope, 0.06, places=3)
        feed(tr, 201, 400, wet=0.2 + 0.0002 * 200)                         # flat
        self.assertEqual(tr.trend, "steady")
        feed(tr, 401, 700, wet=lambda t: max(0.0, 0.24 - 0.0006 * (t - 400)))   # -0.036 a minute
        self.assertEqual(tr.trend, "drying")

    def test_not_enough_samples_no_trend(self):
        tr = feed(WeatherTracker(), 0, 40, wet=lambda t: 0.01 * t)
        self.assertIsNone(tr.trend)
        self.assertIsNone(tr.state()["trend"])

    def test_drying_needs_a_hold_and_no_rain(self):
        tr = feed(WeatherTracker(), 0, 120, rain=0.6, wet=0.6)
        feed(tr, 121, 200, rain=0.0, wet=lambda t: 0.6 - 0.001 * (t - 120))
        self.assertFalse(tr.drying)                             # the rain has just stopped
        feed(tr, 201, 400, rain=0.0, wet=lambda t: 0.6 - 0.001 * (t - 120))
        self.assertTrue(tr.drying)
        self.assertEqual(tr.episodes["drying"], 1)
        feed(tr, 401, 700, rain=0.0, wet=0.32)                  # stops drying: steady
        self.assertFalse(tr.drying)

    def test_dry_line(self):
        tr = WeatherTracker()
        tr.update(0.0, reading(wet=0.2, lo=0.05, hi=0.4))
        self.assertTrue(tr.state()["dry_line"])
        tr.update(1.0, reading(wet=0.2, lo=0.15, hi=0.45))
        self.assertFalse(tr.state()["dry_line"])
        tr.update(2.0, reading(wet=0.2))                         # no spread given: never a dry line
        self.assertFalse(tr.state()["dry_line"])

    def test_lap_conditions_are_time_weighted(self):
        tr = WeatherTracker()
        tr.update(0.0, reading(rain=0.0, wet=0.0, track=31.0, air=21.0))
        tr.update(30.0, reading(rain=1.0, wet=0.4, track=25.0, air=18.0))      # 30 s dry
        tr.update(100.0, reading(rain=1.0, wet=0.4, track=25.0, air=18.0), lap_done={"lap": 1})   # 70 s wet
        c = tr.lap_conditions()
        self.assertEqual(c["rain"], 0.7)
        self.assertEqual(c["wetness"], 0.28)
        self.assertEqual((c["wetness_min"], c["wetness_max"]), (0.0, 0.4))
        self.assertEqual((c["track_temp_c"], c["air_temp_c"]), (31.0, 21.0))   # as the lap began
        self.assertEqual(tr.lap_wetness(), 0.4)                   # the new lap: nothing averaged yet

    def test_state_keys_units_and_history(self):
        tr = feed(WeatherTracker(), 0, 900, step=1.0, rain=0.4, wet=0.5)
        tr.update(901.0, reading(rain=0.4, wet=0.5, wind_ms=10.0, clouds=0.8))
        s = tr.state()
        for key in ("rain", "rain_words", "raining", "rain_since_s", "wetness", "wetness_min", "wetness_max",
                    "wet_words", "words_from", "band", "track_temp_c", "air_temp_c", "wind_mph", "clouds",
                    "declared_wet", "trend", "trend_per_min", "drying", "dry_line", "episodes", "history", "source"):
            self.assertIn(key, s)
        self.assertEqual(s["wind_mph"], 22.4)                     # mph, not km/h
        self.assertEqual((s["wet_words"], s["words_from"], s["band"]), ("Moderately wet", "app", "wet"))
        self.assertLessEqual(len(s["history"]), 40)
        self.assertGreater(len(s["history"]), 30)
        self.assertTrue(all(b[0] - a[0] >= 14.9 for a, b in zip(s["history"], s["history"][1:])))
        self.assertLessEqual(s["history"][-1][0] - s["history"][0][0], 600)
        tr.update(902.0, Weather(wetness=0.37, words="Lightly wet", source="iracing"))
        self.assertEqual((tr.state()["wet_words"], tr.state()["words_from"]), ("Lightly wet", "game"))

    def test_the_clock_going_back_starts_the_samples_again(self):
        tr = feed(WeatherTracker(), 100, 300, wet=0.3)
        tr.update(5.0, reading(wet=0.3))
        self.assertEqual(len(tr.samples), 1)


def car(cid, laps=3, frac=0.5, in_pit=False, last=None, cls="LMGT3", compound=None, src=None, speed=200.0):
    return CarSnap(id=cid, number=str(cid), driver=f"Driver {cid}", cls=cls, place=cid, laps=laps, lap_frac=frac,
                   x=0.0, y=0.0, speed_kph=speed, in_pit=in_pit, last_lap_s=last, compound=compound,
                   compound_from=src)


class Weathery:
    """A WeatherTracker stand-in: just what CompoundBook reads."""

    def __init__(self, wet, raining=False, trend="steady"):
        self.now, self.raining, self.trend = Weather(wetness=wet), raining, trend


class CompoundBookTests(unittest.TestCase):
    def test_the_game_and_mapped_compounds_win(self):
        book = CompoundBook()
        me, a, b = car(1), car(2, compound="Wet", src="game"), car(3, compound="Medium", src="mapped")
        book.update(10.0, [me, a, b], me, Weathery(0.3), {"compounds_available": ["Medium", "Wet"]}, "Medium")
        self.assertEqual((book.get(1).cat, book.get(1).src), ("dry", "game"))
        self.assertEqual((book.get(2).cat, book.get(2).name, book.get(2).src), ("wet", "Wet", "game"))
        self.assertEqual((book.get(3).cat, book.get(3).src), ("dry", "mapped"))
        self.assertEqual(book.player_cat, "dry")
        self.assertEqual(book.name_for("wet"), "Wet")
        self.assertEqual(book.name_for("dry"), "Medium")
        self.assertTrue(book.has("wet"))
        self.assertFalse(book.has("inter"))

    def test_first_sight_is_assumed(self):
        book = CompoundBook()
        me, other = car(1), car(2)
        book.update(10.0, [other, me], me, Weathery(0.0), {}, "Wet")
        self.assertEqual((book.get(2).cat, book.get(2).src), ("wet", "assumed"))   # the player's kind
        book2 = CompoundBook()
        book2.update(10.0, [other, me], me, Weathery(0.05), {}, None)
        self.assertEqual(book2.get(2).cat, "dry")                                  # a dry track
        book3 = CompoundBook()
        book3.update(10.0, [other, me], me, Weathery(0.5), {}, None)
        self.assertEqual(book3.get(2).cat, "unknown")

    def run_stop(self, book, me, cid, wx_, t0=100.0, laps=4):
        book.update(t0, [me, car(cid, laps=laps, in_pit=True, speed=60)], me, wx_, {}, "Medium")
        book.update(t0 + 1, [me, car(cid, laps=laps, frac=0.05, in_pit=False)], me, wx_, {}, "Medium")

    def test_inferred_to_wets_at_the_pit_exit_and_back(self):
        book, me = CompoundBook(), car(1)
        book.update(0.0, [me, car(2)], me, Weathery(0.0), {}, "Medium")
        self.run_stop(book, me, 2, Weathery(0.3, raining=True))
        c = book.get(2)
        self.assertEqual((c.cat, c.src, c.since_lap), ("wet", "inferred", 4))
        self.assertEqual(book.changes[-1][1:], (2, "dry", "wet", "inferred"))
        self.run_stop(book, me, 2, Weathery(0.15), t0=500.0, laps=12)
        self.assertEqual((book.get(2).cat, book.get(2).src), ("dry", "inferred"))

    def test_raining_and_getting_wetter_counts_below_the_wet_level(self):
        book, me = CompoundBook(), car(1)
        book.update(0.0, [me, car(2)], me, Weathery(0.0), {}, "Medium")
        self.run_stop(book, me, 2, Weathery(0.15, raining=True, trend="wetter"))
        self.assertEqual(book.get(2).cat, "wet")
        book2 = CompoundBook()
        book2.update(0.0, [me, car(2)], me, Weathery(0.0), {}, "Medium")
        self.run_stop(book2, me, 2, Weathery(0.15, raining=False))           # a stop for fuel: no change
        self.assertEqual((book2.get(2).cat, book2.get(2).src), ("dry", "assumed"))

    def test_the_lap_time_check_turns_a_wrong_guess_round(self):
        book, me = CompoundBook(), car(1)
        known = {3: ("Wet", 120.0), 4: ("Wet", 121.0), 5: ("Medium", 140.0), 6: ("Medium", 141.0)}
        w = Weathery(0.3, raining=True)

        def field(t, laps, mine_last=None, pit=False, frac=0.5, last_known=True):
            cars = [me]
            for cid, (name, lap) in known.items():
                cars.append(car(cid, laps=laps, compound=name, src="game", last=lap if last_known else None))
            cars.append(car(2, laps=laps, in_pit=pit, last=mine_last, frac=frac, speed=60 if pit else 200))
            book.update(t, cars, me, w, {}, "Medium")

        field(0.0, 3)
        field(10.0, 4, pit=True)                    # car 2 stops ...
        field(20.0, 4)                              # ... and goes out: taken as wets
        self.assertEqual(book.get(2).cat, "wet")
        field(100.0, 5, mine_last=150.0)            # its out-lap (not clean from the pit lane)
        field(240.0, 6, mine_last=140.5)            # its first clean lap: with the slicks
        c = book.get(2)
        self.assertEqual((c.cat, c.src, c.flipped), ("dry", "inferred", True))

    def test_a_game_named_car_gone_quiet_is_worked_out_after_its_next_stop(self):
        book, me = CompoundBook(), car(1)
        book.update(0.0, [me, car(2, compound="Medium", src="game")], me, Weathery(0.0), {}, "Medium")
        book.update(5.0, [me, car(2)], me, Weathery(0.0), {}, "Medium")       # quiet, still out: kept
        self.assertEqual((book.get(2).cat, book.get(2).src), ("dry", "game"))
        self.run_stop(book, me, 2, Weathery(0.4, raining=True))                # then a stop in the rain
        self.assertEqual((book.get(2).cat, book.get(2).src), ("wet", "inferred"))
        book2 = CompoundBook()
        book2.update(0.0, [me, car(2, compound="Medium", src="game")], me, Weathery(0.0), {}, "Medium")
        self.run_stop(book2, me, 2, Weathery(0.0))                             # a dry stop: no clue
        self.assertEqual((book2.get(2).cat, book2.get(2).src), ("dry", "assumed"))   # no longer the game's

    def test_pit_menu_and_counts(self):
        book, me = CompoundBook(), car(1)
        book.update(0.0, [me], me, None, {"compounds_available": ["Medium", "Wet"]}, "Medium")
        self.assertIsNone(book.state()["pit_menu"])                     # not read yet
        book.update(1.0, [me], me, None, {"pit_menu_tyres": "Wet", "pit_menu_tyres_mixed": False,
                                          "new_tyres_by_compound": {"Medium": 8, "Wet": 6},
                                          "compounds_new_offered": ["Medium", "Wet"]}, "Medium")
        s = book.state()
        self.assertEqual((s["pit_menu"], s["pit_menu_cat"], s["pit_menu_mixed"]), ("Wet", "wet", False))
        self.assertEqual(s["new_offered"], ["Medium", "Wet"])
        self.assertEqual(book.sets_left("wet"), 1)
        self.assertEqual(book.sets_left("dry"), 2)
        self.assertEqual(s["player"], {"name": "Medium", "cat": "dry"})
        book.update(2.0, [me], me, None, {"pit_menu_tyres": None}, "Medium")      # "No Change"
        self.assertIsNone(book.state()["pit_menu"])
        self.assertTrue(book.pit_menu_known)


class TyreConditionTests(unittest.TestCase):
    @staticmethod
    def drive(tr, laps, wear, key, start_lap=0, tread=None):
        tread = tread or [100.0] * 4
        for lap in range(start_lap, start_lap + laps):
            for i in range(10):
                tr.update(lap, i / 10, [t - w * i / 10 for t, w in zip(tread, wear)], False, condition=key)
            tread = [t - w for t, w in zip(tread, wear)]
        tr.update(start_lap + laps, 0.0, tread, False, condition=key)
        return tread

    def test_one_condition_is_the_old_rate(self):
        old, new = TyreTracker(), TyreTracker()
        tread = [100.0] * 4
        for lap in range(6):
            wear = [2.0 + 0.1 * lap, 1.5, 1.2, 1.0]
            for i in range(10):
                now = [t - w * i / 10 for t, w in zip(tread, wear)]
                old.update(lap, i / 10, now, False)
                new.update(lap, i / 10, now, False, condition="dry-dry")
            tread = [t - w for t, w in zip(tread, wear)]
            old.update(lap + 1, 0.0, tread, False)
            new.update(lap + 1, 0.0, tread, False, condition="dry-dry")
            self.assertEqual(old.per_lap, new.per_lap, lap)
        self.assertEqual(new.wear_from, "laps")
        self.assertEqual(old.wear_from, "laps")                       # no condition given: one key, as before

    def test_rates_are_kept_per_condition(self):
        tr = TyreTracker()
        tread = self.drive(tr, 4, [2.0, 2.0, 1.0, 1.0], "dry-dry")
        self.assertEqual([round(r, 2) for r in tr.per_lap], [2.0, 2.0, 1.0, 1.0])
        tread = self.drive(tr, 1, [1.0, 1.0, 0.5, 0.5], "dry-wet", start_lap=4, tread=tread)
        # One lap in the wet is not a rate yet: the dry rate stands in ("other conditions").
        self.assertEqual(tr.condition, "dry-wet")
        self.assertEqual(tr.wear_from, "other conditions")
        self.assertEqual([round(r, 2) for r in tr.per_lap], [2.0, 2.0, 1.0, 1.0])
        self.drive(tr, 2, [1.0, 1.0, 0.5, 0.5], "dry-wet", start_lap=5, tread=tread)
        self.assertEqual(tr.wear_from, "laps")
        self.assertEqual([round(r, 2) for r in tr.per_lap], [1.0, 1.0, 0.5, 0.5])
        st = tr.state()
        self.assertEqual(st["wear_key"], "dry-wet")
        self.assertEqual(st["wear_by_condition"]["dry-dry"], [2.0, 2.0, 1.0, 1.0])

    def test_a_seed_from_history_until_there_are_laps(self):
        tr = TyreTracker()
        tr.update(0, 0.0, [100.0] * 4, False, condition="wet-wet")
        self.assertIsNone(tr.wear_from)
        tr.seed("wet-wet", [3.0, 3.0, 2.0, 2.0])
        self.assertEqual((tr.per_lap, tr.wear_from), ([3.0, 3.0, 2.0, 2.0], "history"))
        tr.seed("dry-dry", [None] * 4)                                   # nothing to seed with
        self.assertNotIn("dry-dry", tr.seeds)

    def test_sets_left_per_compound(self):
        tr = TyreTracker(allocation_sets=4)
        self.assertEqual(tr.sets_left_for("dry"), 3)                     # no per-compound count: the allocation
        # ... which is not a count of wets (rarely part of it): not known, so never blocks the change.
        self.assertIsNone(tr.sets_left_for("wet"))
        self.assertIsNone(tr.sets_left_for("inter"))
        tr.sets_used, tr.tyres_fitted = 5, 16                             # the allocation used up (F6) ...
        self.assertEqual(tr.sets_left_for("dry"), 0)
        self.assertIsNone(tr.sets_left_for("wet"))                       # ... still says nothing about wets
        tr.new_tyres_left = 0                                             # nor does the game's single total
        self.assertIsNone(tr.sets_left_for("wet"))
        tr.new_tyres_left = None
        tr.new_by_compound, tr.compound_names = {"Wet": 9}, {"wet": "Wet", "dry": "Medium"}
        self.assertEqual(tr.sets_left_for("wet"), 2)
        self.assertEqual(tr.sets_left_for("dry"), 0)

    def test_no_new_wets_offered_is_none_left(self):
        # Le Mans Ultimate lists the compounds it offers new tyres of: none of a kind is 0 sets of it.
        tr = TyreTracker()
        tr.new_tyres_left = 12
        tr.new_offered = ["Medium"]
        self.assertEqual(tr.sets_left_for("wet"), 0)
        self.assertEqual(tr.sets_left_for("dry"), 3)
        tr.new_offered = ["Medium", "Wet"]
        self.assertIsNone(tr.sets_left_for("wet"))
        tr.new_offered = None                                             # not known: no block
        self.assertIsNone(tr.sets_left_for("wet"))


def write_log(folder, name, cls, laps, game=None):
    folder.mkdir(parents=True, exist_ok=True)
    rows = [{"type": "session", "track": "Test Ring", "cls": cls, "started": name, "game": game}] + laps
    (folder / name).write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def lap(n, t, wet=None, rain=None, cat=None, compound="Medium", fuel=3.0, wear=(1.0, 1.0, 0.8, 0.8), temp=None,
        clean=True):
    row = {"lap": n, "lap_time_s": t, "clean": clean, "fuel_used_l": fuel, "energy_used": 5.0,
           "tyre_wear": list(wear), "compound": compound, "pitted": False, "sectors_s": [t / 3] * 3}
    if wet is not None:
        row.update(wetness=wet, rain=rain or 0.0, compound_cat=cat, track_temp_c=temp)
    return row


class HistoryConditionsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.track = self.dir / "test-ring"

    def test_old_logs_read_as_dry_laps(self):
        self.assertEqual(history.lap_band({"lap": 1}), "dry")
        self.assertEqual(history.lap_cat({"compound": "Medium"}), "dry")
        self.assertEqual(history.lap_cat({"compound": "Wet"}), "wet")
        self.assertEqual(history.lap_cat({}), "dry")
        self.assertEqual(history.lap_cat({"compound_cat": "wet", "compound": "Medium"}), "wet")

    def test_a_wet_lap_is_never_the_dry_reference(self):
        write_log(self.track, "20260101-120000.jsonl", "LMGT3",
                  [lap(i, 130.0, wet=0.5, cat="wet", compound="Wet") for i in range(1, 6)])
        self.assertIsNone(history.reference_lap(self.dir, "test-ring", "LMGT3"))
        self.assertAlmostEqual(history.reference_lap(self.dir, "test-ring", "LMGT3", band="wet", cat="wet"), 130.0)
        write_log(self.track, "20251201-120000.jsonl", "LMGT3", [lap(i, 100.0) for i in range(1, 6)])   # old log
        self.assertAlmostEqual(history.reference_lap(self.dir, "test-ring", "LMGT3"), 100.0)
        self.assertAlmostEqual(history.reference_lap(self.dir, "test-ring", "LMGT3", cat="dry"), 100.0)

    def test_seed_by_conditions_temperature_and_game(self):
        write_log(self.track, "20260103-120000.jsonl", "LMGT3",
                  [lap(i, 101.0, wet=0.0, fuel=3.2, temp=45.0) for i in range(1, 6)], game="lmu")   # hot
        write_log(self.track, "20260102-120000.jsonl", "LMGT3",
                  [lap(i, 100.0, wet=0.0, fuel=3.0, temp=28.0) for i in range(1, 6)], game="lmu")
        write_log(self.track, "20260101-120000.jsonl", "LMGT3",
                  [lap(i, 128.0, wet=0.5, cat="wet", compound="Wet", fuel=2.7, wear=(3, 3, 2, 2))
                   for i in range(1, 6)], game="lmu")
        dry = history.seed(self.dir, "test-ring", "LMGT3", "dry", "dry", track_temp_c=30.0)
        self.assertEqual((dry["fuel_per_lap"], dry["lap_s"], dry["sessions"], dry["laps"]), (3.0, 100.0, 1, 5))
        self.assertTrue(dry["temp_checked"])
        both = history.seed(self.dir, "test-ring", "LMGT3", "dry", "dry")       # no temperature now: both
        self.assertEqual(both["sessions"], 2)
        wet = history.seed(self.dir, "test-ring", "LMGT3", "wet", "wet")
        self.assertEqual((wet["fuel_per_lap"], wet["wear_per_lap"]), (2.7, [3, 3, 2, 2]))
        self.assertIsNone(history.seed(self.dir, "test-ring", "LMGT3", "dry", "wet"))
        self.assertIsNone(history.seed(self.dir, "test-ring", "LMP2", "dry", "dry"))
        self.assertIsNone(history.seed(self.dir, "test-ring", "LMGT3", "dry", "dry", game="iracing"))
        self.assertIsNone(history.seed(self.dir, "test-ring", "LMGT3", "dry", "dry", min_laps=6))
        self.assertIsNone(history.seed(self.dir, "test-ring", "LMGT3", "dry", "dry",
                                       skip_file="20260102-120000.jsonl", track_temp_c=30.0))

    def test_conditions_laps_with_each_sessions_dry_reference(self):
        write_log(self.track, "20260101-120000.jsonl", "LMGT3",
                  [lap(i, 100.0 + i * 0.1, wet=0.0) for i in range(1, 5)] +
                  [lap(i, 125.0, wet=0.5, cat="wet", compound="Wet") for i in range(5, 8)])
        got = history.conditions_laps(self.dir, "test-ring", "LMGT3", "wet", "wet")
        self.assertEqual(len(got["laps"]), 3)
        self.assertEqual(got["dry_ref_s"], 100.25)
        self.assertEqual(got["laps"][0]["session_dry_ref_s"], 100.25)
        self.assertEqual(got["laps"][0]["file"], "20260101-120000.jsonl")
        self.assertEqual(history.conditions_laps(self.dir, "test-ring", "LMGT3", "inter", "wet"),
                         {"laps": [], "dry_ref_s": None})

    def test_overview_says_dry_wet_or_mixed(self):
        write_log(self.track, "20260101-120000.jsonl", "LMGT3", [lap(1, 100.0), lap(2, 100.0)], game="sim")
        write_log(self.track, "20260102-120000.jsonl", "LMGT3",
                  [lap(1, 100.0, wet=0.0), lap(2, 120.0, wet=0.4, cat="wet")])
        write_log(self.track, "20260103-120000.jsonl", "LMGT3", [lap(1, 120.0, wet=0.4), lap(2, 120.0, wet=0.6)])
        sessions = {s["file"]: s for s in history.overview(self.dir)[0]["sessions"]}
        self.assertEqual(sessions["20260101-120000.jsonl"]["conditions"], "dry")
        self.assertEqual(sessions["20260101-120000.jsonl"]["game"], "sim")
        self.assertEqual((sessions["20260102-120000.jsonl"]["conditions"], sessions["20260102-120000.jsonl"]["wet_laps"]),
                         ("mixed", 1))
        self.assertEqual(sessions["20260103-120000.jsonl"]["conditions"], "wet")


if __name__ == "__main__":
    unittest.main()
