"""The lap-time crossover (crossover.py): which sector and lap times count, the like-for-like
comparison between kinds of tyre, and when that becomes a call to box for wets or slicks.

All made up: a class of cars lapping a made-up track (Field), each lap given as three sector times
and the kind of tyre the car is on."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer import crossover as xomod
from race_engineer.compounds import CarCompound
from race_engineer.crossover import Crossover, Sample
from race_engineer.model import CarSnap
from race_engineer.weather import Weather

PLAYER = 1


def lap(s=(30.0, 35.0, 35.0), cat="dry", **kw):
    """One lap: its three sector times and the kind of tyre. `pit`: into the pits at the end of it
    (and out on the next); `spin`: sector index with a stop on track; `sectors`: what the game
    reports as the lap's sectors (a left-over value)."""
    return dict(s=tuple(s), cat=cat, **kw)


class Field:
    """Cars of one class going round: {car id: [lap, ...]}. snap(t) gives every car as the game would."""

    def __init__(self, laps_by_car: dict, src: str = "game"):
        self.laps = laps_by_car
        self.src = src

    def where(self, cid: int, t: float):
        laps, t0, k = self.laps[cid], 0.0, 0
        while k < len(laps) - 1 and t0 + sum(laps[k]["s"]) <= t:
            t0 += sum(laps[k]["s"])
            k += 1
        return k, t - t0

    def snap(self, t: float) -> tuple[list[CarSnap], dict]:
        cars, cats = [], {}
        for cid, laps in self.laps.items():
            k, e = self.where(cid, t)
            cur, prev = laps[k], laps[k - 1] if k else None
            done, acc = [], 0.0
            for x in cur["s"][:2]:
                if acc + x <= e:
                    done.append(x)
                    acc += x
                else:
                    break
            j = len(done)
            frac = (j + min(1.0, (e - acc) / cur["s"][j])) / 3.0
            in_pit = bool((prev and prev.get("pit") and frac < 0.05) or (cur.get("pit") and frac >= 0.95))
            speed = 10.0 if cur.get("spin") == j else 200.0
            last = None if prev is None else tuple(prev.get("sectors", prev["s"]))
            sectors_given = cur.get("no_sectors") or (prev or {}).get("no_sectors")
            cars.append(CarSnap(
                id=cid, number=str(cid if cid != PLAYER else 94), driver="", cls="GT3", place=1, laps=k,
                lap_frac=frac, x=0.0, y=0.0, speed_kph=speed, in_pit=in_pit,
                last_lap_s=None if prev is None else sum(prev["s"]),
                last_sectors=None if sectors_given else last,
                cur_sectors=None if (sectors_given or not done) else tuple(done)))
            # `cat_at`: the book gives this lap's kind of tyre only from that far round it.
            cats[cid] = cur["cat"] if frac >= cur.get("cat_at", 0.0) or prev is None else prev["cat"]
        return cars, cats


class Book:
    """The CompoundBook's interface for the crossover: get(car id)."""

    def __init__(self, cats: dict, src: str = "game"):
        self.cats, self.src = cats, src

    def get(self, cid):
        cat = self.cats.get(cid)
        return None if cat is None else CarCompound(cat, None, self.src, 0, 0.0)


def run(xo: Crossover, field: Field, until: float, start: float = 0.0, dt: float = 1.0, **kw):
    t = start
    while t <= until:
        cars, cats = field.snap(t)
        me = next(c for c in cars if c.id == PLAYER)
        extra = {k: (v(t) if callable(v) else v) for k, v in kw.items()}
        xo.note(t, cars, me, book=Book(cats, field.src), **extra)
        t += dt
    return t


def samples(xo, car, kind=None):
    return [s for s in xo.samples if s.car == car and (kind is None or s.kind == kind)]


def by_lap(xo, car, with_cat=False):
    """{lap number: [kind (, cat)] ...} of a car's samples (every lap is 100 s here)."""
    out = {}
    for s in samples(xo, car):
        out.setdefault(int((s.t - 0.01) // 100) + 1, []).append((s.kind, s.cat) if with_cat else s.kind)
    return out


def wx(wetness=0.5, rain=0.5, raining=True, trend="wetter"):
    return SimpleNamespace(now=Weather(rain=rain, wetness=wetness), raining=raining, trend=trend)


class DropRuleTests(unittest.TestCase):
    """Only ordinary running counts."""

    def test_opening_lap_first_lap_seen_in_lap_out_lap_and_warm_up_sector_are_dropped(self):
        laps = [lap() for _ in range(8)]
        laps[3]["pit"] = True                                     # in at the end of lap 4, out on lap 5
        xo = Crossover()
        run(xo, Field({PLAYER: [lap() for _ in range(8)], 2: laps}), 8 * 100 - 1)
        got = by_lap(xo, 2)
        self.assertNotIn(1, got)                                  # the opening lap, also the first seen
        self.assertEqual(got[2], ["s1", "s2", "s3", "lap"])
        self.assertEqual(got[4], ["s1", "s2"])                    # the in-lap: its sectors before the pit lane only
        self.assertNotIn(5, got)                                  # the out-lap: nothing
        self.assertEqual(got[6], ["s2", "s3"])                    # the lap after it: not the first sector (warming
        self.assertEqual(got[7], ["s1", "s2", "s3", "lap"])       # up), so not the lap either

    def test_full_course_yellow_local_yellow_and_a_spin_spoil_what_they_touch(self):
        xo = Crossover()
        laps = [lap() for _ in range(6)]
        laps[3]["spin"] = 2                                       # lap 4: a spin in sector 3
        fcy = lambda t: 100 <= t < 120                             # lap 2, sector 1
        yellow = lambda t: [False, 220 <= t < 240, False]          # lap 3, sector 2
        run(xo, Field({PLAYER: [lap() for _ in range(6)], 2: laps}), 599, fcy=fcy, yellow_sectors=yellow,
            stop_kph=25.0)
        got = by_lap(xo, 2)
        self.assertEqual(got[2], ["s2", "s3"])                    # the full-course yellow's sector and the lap go
        self.assertEqual(got[3], ["s1", "s3"])                    # the yellow sector and the lap go
        self.assertEqual(got[4], ["s1", "s2"])                    # the spin's sector and the lap go
        self.assertEqual(got[5], ["s1", "s2", "s3", "lap"])

    def test_a_change_of_tyres_unknown_tyres_and_sectors_that_do_not_add_up(self):
        xo = Crossover()
        laps = [lap() for _ in range(8)]
        for i in range(3, 8):
            laps[i]["cat"] = "wet"
        laps[3]["cat_at"] = 0.5                                   # the book says wets from half way round lap 4
        laps[4]["sectors"] = (30.0, 35.0, 30.0)                   # lap 5's sectors are left over: 95 s, not 100
        laps[6]["cat"] = laps[7]["cat"] = "unknown"
        run(xo, Field({PLAYER: [lap() for _ in range(8)], 2: laps}), 799)
        got = by_lap(xo, 2, with_cat=True)
        self.assertEqual(got[3], [("s1", "dry"), ("s2", "dry"), ("s3", "dry"), ("lap", "dry")])
        self.assertEqual(got[4], [("s1", "dry"), ("s3", "wet")])  # not the sector it changed in, nor the lap
        self.assertEqual(got[5], [("s1", "wet"), ("s2", "wet")])  # no sector 3 and no lap: 95 s is not 100 s
        self.assertEqual(got[6], [("s1", "wet"), ("s2", "wet")])  # then not known: sector 3 and the lap go
        self.assertNotIn(7, got)                                  # unknown tyres count for nothing

    def test_only_the_players_class(self):
        xo = Crossover()
        field = Field({PLAYER: [lap() for _ in range(4)], 2: [lap() for _ in range(4)]})
        other = CarSnap(id=3, number="3", driver="", cls="LMP2", place=1, laps=0, lap_frac=0.0, x=0, y=0,
                        speed_kph=200.0, in_pit=False)
        for t in range(0, 400):
            cars, cats = field.snap(float(t))
            me = next(c for c in cars if c.id == PLAYER)
            xo.note(float(t), cars + [other], me, book=Book({**cats, 3: "dry"}))
        self.assertEqual(samples(xo, 3), [])
        self.assertTrue(samples(xo, 2))


def field_of(n_dry=3, n_wet=2, laps=10, dry=(30.0, 35.0, 35.0), wet=(29.0, 34.0, 33.0), change_lap=None,
             player_cat="dry", pace=None):
    """A class with the player, `n_dry` other cars on slicks and `n_wet` on wets from the start (or,
    with `change_lap`, changing to wets at a stop on that lap)."""
    cars = {PLAYER: [lap(dry if player_cat == "dry" else wet, player_cat) for _ in range(laps)]}
    for i in range(n_dry):
        cars[10 + i] = [lap(dry, "dry") for _ in range(laps)]
    for i in range(n_wet):
        cid = 20 + i
        if change_lap is None:
            cars[cid] = [lap(wet, "wet") for _ in range(laps)]
        else:
            cars[cid] = [lap(dry, "dry") for _ in range(change_lap)] + [lap(wet, "wet") for _ in range(laps - change_lap)]
            cars[cid][change_lap - 1]["pit"] = True
    for cid, k in (pace or {}).items():
        cars[cid] = [dict(x, s=tuple(v * k for v in x["s"])) for x in cars[cid]]
    return Field(cars)


class ComparisonTests(unittest.TestCase):
    def test_gain_from_three_sectors(self):
        xo = Crossover()
        run(xo, field_of(), 999)
        ev = xo.compare(999.0, 100.0, "dry", "wet")
        self.assertTrue(ev["enough"])
        self.assertEqual(ev["mode"], "sectors")
        self.assertAlmostEqual(ev["gain"], 4.0, places=6)         # 1 + 1 + 2 s a lap
        self.assertEqual(ev["cars"], ["20", "21"])
        self.assertFalse(ev["inferred_only"])
        self.assertGreater(ev["se"], 0.0)

    def test_gain_from_some_sectors_is_scaled_to_the_lap(self):
        xo = Crossover()
        xo.player_id = PLAYER
        for i, (k, own, other) in enumerate([("s1", 30.0, 29.0), ("s2", 35.0, 34.0)] * 2):
            xo._add(Sample(100.0 + i, PLAYER, "94", k, own, "dry", "game", 0.5))
            xo._add(Sample(100.0 + i, 20, "20", k, other, "wet", "game", 0.5))
        ev = xo.compare(110.0, 100.0, "dry", "wet")
        self.assertEqual(ev["mode"], "sectors")
        self.assertAlmostEqual(ev["gain"], 2.0 * 100.0 / 65.0, places=6)   # 2 s over 65 s of lap, to 100 s

    def test_laps_only_when_the_rivals_give_no_sectors(self):
        # iRacing: no sector times for other cars, so their laps are compared.
        cars = {PLAYER: [lap(cat="dry") for _ in range(8)],
                10: [lap(cat="dry", no_sectors=True) for _ in range(8)],
                20: [lap((29.0, 34.0, 33.0), "wet", no_sectors=True) for _ in range(8)],
                21: [lap((29.0, 34.0, 33.0), "wet", no_sectors=True) for _ in range(8)]}
        xo = Crossover()
        run(xo, Field(cars), 799)
        self.assertEqual(samples(xo, 20, "s1"), [])
        ev = xo.compare(799.0, 100.0, "dry", "wet")
        self.assertEqual(ev["mode"], "laps")
        self.assertAlmostEqual(ev["gain"], 4.0, places=6)          # 100 s against 96 s

    def test_a_quick_car_on_wets_is_not_read_as_wets_being_quick(self):
        # Car 20 is 3 % quicker than the rest. It changes to wets on lap 5, where wets and slicks are
        # equal: the 3 % is its own pace, not the tyres.
        same = (30.0, 35.0, 35.0)
        xo = Crossover()
        run(xo, field_of(n_dry=3, n_wet=1, laps=12, wet=same, change_lap=5, pace={20: 0.97}), 1199)
        self.assertAlmostEqual(xo.pace(20), 0.97, places=3)
        ev = xo.compare(1199.0, 100.0, "dry", "wet")
        self.assertTrue(ev["enough"])
        self.assertLess(abs(ev["gain"]), 0.3)                     # raw times would say 3 s a lap

    def test_one_slow_sector_in_traffic_does_not_move_the_gain(self):
        clean = Crossover()
        run(clean, field_of(n_dry=3, n_wet=3), 999)
        traffic = Crossover()
        f = field_of(n_dry=3, n_wet=3)
        f.laps[11][8] = lap((30.0 * 1.08, 35.0, 35.0), "dry")      # one sector 8 % slow, near the end
        run(traffic, f, 999)
        a, b = clean.compare(999.0, 100.0, "dry", "wet"), traffic.compare(999.0, 100.0, "dry", "wet")
        self.assertAlmostEqual(a["gain"], b["gain"], places=6)

    def test_the_player_s_own_laps_on_the_old_tyres_are_not_rival_evidence(self):
        xo = Crossover()
        xo.player_id = PLAYER
        for i in range(3):
            xo._add(Sample(100.0 + i, PLAYER, "94", "s1", 29.0, "wet", "game", 0.1))
        ev = xo.compare(110.0, 100.0, "dry", "wet")
        self.assertFalse(ev["any"])

    def test_candidates_follow_the_weather(self):
        self.assertEqual(Crossover.candidates("dry", "wetter", True), ["inter", "wet"])
        self.assertEqual(Crossover.candidates("wet", "wetter", True), [])         # nobody goes to slicks in the rain
        self.assertEqual(Crossover.candidates("wet", "drying", False), ["inter", "dry"])
        self.assertEqual(Crossover.candidates("dry", "drying", False), ["inter", "wet"])   # a very wet track drying
        self.assertEqual(Crossover.candidates("unknown", None, False), [])


BASE = {"est_time_cost_s": 50.0, "stops": [{"lap": 30}]}
RACE = {"current_lap": 10, "lap_frac": 0.5, "laps_to_finish": 30.0}


def follow_costing(extra):
    """plans.follow_plan stand-in: stopping now costs `extra[0]` s more than the plan in force, and
    is an extra stop; the planned stop (lap 30) costs what the plan does."""
    def follow(**kw):
        if kw["stop_lap"] == BASE["stops"][0]["lap"]:
            return dict(BASE)
        return {"est_time_cost_s": BASE["est_time_cost_s"] + extra[0],
                "stops": [{"lap": kw["stop_lap"]}, {"lap": BASE["stops"][0]["lap"]}]}
    return follow


class Decision:
    """Feeds a Crossover samples (rivals on `to` quicker by `gain` a lap over three sectors) and
    assesses it every second."""

    def __init__(self, test, *, player_cat="dry", to="wet", gain=6.0, weather=None, extra=30.0, **assess):
        self.test, self.xo = test, Crossover()
        self.xo.player_id = PLAYER
        self.player_cat, self.to, self.gain = player_cat, to, gain
        self.weather = weather or wx()
        self.extra = [extra]
        self.assess_kw = assess
        self.t = 0.0
        self.n = 0
        # The cars on the player's kind of tyre: plenty, already.
        for i in range(6):
            for k, secs in zip(("s1", "s2", "s3"), (30.0, 35.0, 35.0)):
                self.xo._add(Sample(self.t, 10 + i % 3, str(10 + i % 3), k, secs, player_cat, "game", 0.5))

    def sector(self, car=20, k=None, gain=None, dt=8.0):
        """One more sector on the other tyres, `dt` s on; returns the assessment."""
        k = k or ("s1", "s2", "s3")[self.n % 3]
        own = {"s1": 30.0, "s2": 35.0, "s3": 35.0}[k]
        g = self.gain if gain is None else gain
        self.t += dt
        self.n += 1
        self.xo._add(Sample(self.t, car, str(car), k, own - g * own / 100.0, self.to, "game", 0.5))
        for i in range(3):                                         # and the player's kind keeps coming
            self.xo._add(Sample(self.t, 10 + i, str(10 + i), k, own, self.player_cat, "game", 0.5))
        return self.assess()

    def assess(self):
        kw = dict(ref_lap=100.0, player_cat=self.player_cat, weather=self.weather, plans=[BASE], race=RACE,
                  follow=follow_costing(self.extra))
        kw.update(self.assess_kw)
        return self.xo.assess(self.t, **kw)


class DecisionTests(unittest.TestCase):
    def test_box_only_after_the_evidence_has_held(self):
        d = Decision(self)
        seen = [d.sector()["status"] for _ in range(2)]
        self.assertEqual(seen, ["watch", "watch"])                 # two sectors: not enough to say anything
        first = d.sector()
        self.assertEqual(first["status"], "watch")                 # enough to report, and worth it, but not held
        self.assertGreater(first["worth_s"], 0)
        self.assertEqual(first["gain_s_per_lap"], 6.0)
        self.assertIn("Wets 6.0 s a lap quicker (car #20, 1 lap)", first["text"])
        self.assertIn("against 30 s for an extra stop", first["why"])
        self.assertEqual([d.sector()["status"] for _ in range(2)], ["watch", "watch"])   # 2 more sectors, 16 s
        box = d.sector()                                            # the third new one
        self.assertEqual((box["status"], box["call"], box["to"], box["to_word"]), ("box", "box", "wet", "wets"))
        self.assertEqual(box["episode"], 1)
        self.assertEqual(box["evidence"], "rivals")
        self.assertFalse(box["thin"])

    def test_the_hold_needs_time_as_well_as_sectors(self):
        d = Decision(self)
        outs = [d.sector(dt=1.0) for _ in range(8)]                  # three new sectors after it is worth it, in 5 s
        self.assertEqual({o["status"] for o in outs}, {"watch"})
        d.t += 10.0                                                 # 15 s on, nothing new: now it has held
        self.assertEqual(d.assess()["status"], "box")

    def test_a_box_call_holds_until_clearly_worse_then_lets_go(self):
        d = Decision(self)
        for _ in range(6):
            out = d.sector()
        self.assertEqual(out["status"], "box")
        worth = out["worth_s"]
        d.extra[0] += worth + 3.0                                   # now 3 s against: within the hysteresis
        self.assertEqual(d.sector()["status"], "box")
        d.extra[0] += 4.0                                           # 7 s against: let go
        after = d.sector()
        self.assertNotEqual(after["status"], "box")
        self.assertIsNone(after["call"])
        self.assertEqual(after["status"], "next_stop")              # still quicker: fit them at the planned stop

    def test_a_single_quick_lap_never_makes_a_call(self):
        d = Decision(self)
        outs = [d.sector(gain=8.0) for _ in range(3)]               # one quick lap by car 20 ...
        self.assertNotIn("box", [o["status"] for o in outs])
        d.t += 60.0                                                 # ... then it pits: nothing new comes
        for _ in range(10):
            d.t += 5.0
            self.assertNotEqual(d.assess()["status"], "box")

    def test_a_one_off_quick_lap_among_others_on_wets_does_not_move_the_call(self):
        d = Decision(self, gain=0.0)
        for car in (20, 21, 22):
            for _ in range(3):
                out = d.sector(car=car)
        quick = [d.sector(car=20, gain=6.0) for _ in range(3)]
        for car in (21, 22):
            for _ in range(3):
                quick.append(d.sector(car=car))
        self.assertTrue(all(o["status"] in ("watch", "none") for o in quick))
        self.assertLess(abs(quick[-1]["gain_s_per_lap"]), 0.5)

    def test_back_to_slicks_works_the_same_way(self):
        d = Decision(self, player_cat="wet", to="dry", gain=4.0,
                     weather=wx(wetness=0.08, rain=0.0, raining=False, trend="drying"))
        for _ in range(6):
            out = d.sector()
        # (No dry compound known: "slicks".)
        self.assertEqual((out["status"], out["to"], out["to_word"]), ("box", "dry", "slicks"))
        self.assertTrue(out["text"].startswith("Slicks 4.0 s a lap quicker"))

    def test_back_to_the_dry_kind_by_the_cars_dry_compound(self):
        # The car's dry compound known (a GT3 in Le Mans Ultimate: Medium): "Mediums", never "slicks"
        # (the big call reads "BOX FOR MEDIUMS" from to_word).
        d = Decision(self, player_cat="wet", to="dry", gain=4.0, dry_name="Medium",
                     weather=wx(wetness=0.08, rain=0.0, raining=False, trend="drying"))
        for _ in range(6):
            out = d.sector()
        self.assertEqual((out["status"], out["to"], out["to_word"]), ("box", "dry", "Mediums"))
        self.assertTrue(out["text"].startswith("Mediums 4.0 s a lap quicker"), out["text"])
        self.assertEqual(xomod.cat_word("dry", "Hard"), "Hards")
        self.assertEqual(xomod.cat_word("dry", "Medium / Wet"), "slicks")      # not one dry compound
        self.assertEqual(xomod.cat_word("dry", "Wet"), "slicks")
        self.assertEqual(xomod.cat_word("wet", "Medium"), "wets")

    def test_going_against_the_trend_only_counts_a_few_laps(self):
        d = Decision(self, weather=wx(wetness=0.6, rain=0.0, raining=False, trend="drying"))
        for _ in range(3):
            out = d.sector()
        self.assertEqual(out["horizon_laps"], xomod.HORIZON_AGAINST_TREND_LAPS)
        self.assertAlmostEqual(out["benefit_s"], 6.0 * 5, places=0)
        with_trend = Decision(self)
        for _ in range(3):
            out = with_trend.sector()
        self.assertEqual(out["horizon_laps"], 30.0)
        self.assertAlmostEqual(out["benefit_s"], 6.0 * 20.5, places=0)   # to the planned stop on lap 30

    def test_no_wets_for_the_car_or_none_left_makes_no_call(self):
        for kw, words in (({"has": lambda cat: cat != "wet"}, "No wets for this car."),
                          ({"sets_left": lambda cat: 0}, "No new wets left.")):
            d = Decision(self, **kw)
            for _ in range(6):
                out = d.sector()
            self.assertEqual((out["status"], out["call"], out["text"]), ("no_sets", None, words))

    def test_a_dry_race_with_everyone_on_slicks_is_none(self):
        xo = Crossover()
        run(xo, field_of(n_dry=4, n_wet=0), 999)
        out = xo.assess(999.0, ref_lap=100.0, player_cat="dry", weather=None, plans=[BASE], race=RACE,
                        follow=follow_costing([30.0]), others_on={"dry": ["10", "11"]})
        self.assertEqual((out["status"], out["call"], out["text"]), ("none", None, None))
        w = wx(wetness=0.0, rain=0.0, raining=False, trend="steady")
        out = xo.assess(1000.0, ref_lap=100.0, player_cat="dry", weather=w, plans=[BASE], race=RACE,
                        follow=follow_costing([30.0]), others_on={"dry": ["10", "11"]})
        self.assertEqual(out["status"], "none")

    def test_frozen_in_the_pits_and_a_new_start_after(self):
        d = Decision(self)
        for _ in range(6):
            out = d.sector()
        self.assertEqual(out["status"], "box")
        inside = d.xo.assess(d.t + 1, ref_lap=100.0, player_cat="dry", weather=d.weather, plans=[BASE], race=RACE,
                             follow=follow_costing(d.extra), in_pit=True)
        self.assertEqual(inside["status"], "box")
        # Out on wets: the call is over, and a later one is a new episode.
        d.player_cat = "wet"
        out = d.xo.assess(d.t + 2, ref_lap=100.0, player_cat="wet", weather=d.weather, plans=[BASE], race=RACE,
                          follow=follow_costing(d.extra))
        self.assertIsNone(out["call"])
        self.assertGreater(out["episode"], inside["episode"])


class ThinEvidenceTests(unittest.TestCase):
    """Nobody in the class on the other tyres: the player's own laps."""

    def own_laps(self, xo, times, cat="dry", wetness=0.5, start=0.0):
        t = start
        for secs in times:
            t += secs
            xo._add(Sample(t, PLAYER, "94", "lap", secs, cat, "game", wetness))
            xo._own_added += 1
        return t

    def test_slow_laps_on_a_wet_track_against_dry_pace(self):
        xo = Crossover()
        xo.player_id = PLAYER
        xo._dry_laps.extend([100.0] * 3)                            # this session's dry pace
        t = self.own_laps(xo, [118.0, 118.0])                       # 18 % off it on slicks
        kw = dict(ref_lap=100.0, player_cat="dry", plans=[BASE], race=RACE, follow=follow_costing([30.0]))
        out = xo.assess(t, weather=wx(wetness=0.42), **kw)
        self.assertEqual((out["evidence"], out["thin"], out["status"]), ("assumed", True, "watch"))
        self.assertAlmostEqual(out["gain_s_per_lap"], 118.0 - 106.0, places=6)
        self.assertAlmostEqual(out["margin_s"], xomod.THIN_MARGIN_S + out["gain_se_s"] * 20.5, delta=0.15)
        self.assertIn("Wets likely quicker: 18.0 s off your dry pace, track 42 % wet. Thin evidence.", out["text"])
        t = self.own_laps(xo, [118.0, 118.0], start=t)              # two more of the player's own laps: held
        out = xo.assess(t, weather=wx(wetness=0.42), **kw)
        self.assertEqual(out["status"], "box")

    def test_not_below_the_wetness_floor_nor_without_a_dry_lap(self):
        xo = Crossover()
        xo.player_id = PLAYER
        xo._dry_laps.extend([100.0] * 3)
        t = self.own_laps(xo, [118.0, 118.0])
        kw = dict(ref_lap=100.0, player_cat="dry", plans=[BASE], race=RACE, follow=follow_costing([30.0]))
        out = xo.assess(t, weather=wx(wetness=0.25), **kw)          # a slow lap here is traffic, not the track
        self.assertIsNone(out["gain_s_per_lap"])
        self.assertEqual(out["status"], "watch")
        fresh = Crossover()
        fresh.player_id = PLAYER
        t = self.own_laps(fresh, [118.0, 118.0])
        out = fresh.assess(t, weather=wx(wetness=0.5), **kw)
        self.assertEqual(out["text"], "No dry lap to compare yet.")
        out = fresh.assess(t, weather=wx(wetness=0.5), history_dry_ref=100.0, **kw)   # earlier sessions' dry lap
        self.assertEqual(out["evidence"], "assumed")

    def test_earlier_sessions_on_wets_here(self):
        xo = Crossover()
        xo.player_id = PLAYER
        xo._dry_laps.extend([100.0] * 3)
        t = self.own_laps(xo, [118.0, 118.0])
        hist = {"laps": [{"lap_time_s": 110.0, "session_dry_ref_s": 102.0}] * 3, "dry_ref_s": 102.0}
        asked = []
        out = xo.assess(t, ref_lap=100.0, player_cat="dry", weather=wx(wetness=0.5), plans=[BASE], race=RACE,
                        follow=follow_costing([30.0]),
                        history_laps=lambda cat, band: asked.append((cat, band)) or hist)
        self.assertEqual(asked, [("wet", "wet")])
        self.assertEqual((out["evidence"], out["thin"]), ("history", True))
        self.assertAlmostEqual(out["gain_s_per_lap"], 118.0 - 110.0 * 100.0 / 102.0, places=2)
        self.assertIn("(your earlier sessions here). Thin evidence.", out["text"])

    def test_back_to_slicks_on_own_laps_when_nearly_dry(self):
        xo = Crossover()
        xo.player_id = PLAYER
        xo._dry_laps.extend([100.0] * 3)
        t = self.own_laps(xo, [110.0, 108.0, 106.0], cat="wet", wetness=0.08)
        kw = dict(ref_lap=100.0, player_cat="wet", plans=[BASE], race=RACE, follow=follow_costing([30.0]))
        out = xo.assess(t, weather=wx(wetness=0.10, rain=0.0, raining=False, trend="drying"), **kw)
        self.assertEqual((out["to"], out["evidence"], out["thin"]), ("dry", "assumed", True))
        self.assertAlmostEqual(out["gain_s_per_lap"], 107.0 - 103.0, places=6)
        self.assertIn("Your laps 2.0 s quicker each lap.", out["text"])
        wet_still = xo.assess(t, weather=wx(wetness=0.2, rain=0.0, raining=False, trend="drying"), **kw)
        self.assertIsNone(wet_still["gain_s_per_lap"])               # above 0.12: not on own laps

    def test_inferred_tyres_only_are_thin_too(self):
        xo = Crossover()
        run(xo, Field(field_of().laps, src="inferred"), 999)
        ev = xo.compare(999.0, 100.0, "dry", "wet")
        self.assertTrue(ev["inferred_only"])
        out = xo.assess(999.0, ref_lap=100.0, player_cat="dry", weather=wx(), plans=[BASE], race=RACE,
                        follow=follow_costing([30.0]))
        self.assertTrue(out["thin"])
        self.assertIn(" · inferred", out["text"])
        self.assertTrue(out["margin_s"] >= xomod.THIN_MARGIN_S)


class ReviewFixTests(unittest.TestCase):
    """Regression checks for the crossover review findings (F1, F3, F4, F8, F9, F10, F13)."""

    def own_laps(self, xo, times, cat="dry", wetness=0.5, start=0.0):
        return ThinEvidenceTests.own_laps(self, xo, times, cat, wetness, start)

    def fresh(self):
        xo = Crossover()
        xo.player_id = PLAYER
        xo._dry_laps.extend([100.0] * 3)
        return xo

    def test_stopping_now_is_charged_against_the_planned_stop_with_new_tyres_too(self):
        # F1: the change fits new tyres at the planned stop anyway, so stopping now costs only what
        # stopping earlier costs (4 s here), not the 25 s tyre change on top.
        asked = []

        def follow(**kw):
            asked.append(kw)
            tyres = 25.0 if kw.get("fresh_tyres") else 0.0
            return {"est_time_cost_s": 50.0 + tyres + (0.0 if kw["stop_lap"] == 30 else 4.0),
                    "stops": [{"lap": kw["stop_lap"]}]}
        d = Decision(self, follow=follow)
        for _ in range(6):
            out = d.sector()
        self.assertEqual(out["extra_stop_s"], 4.0)
        self.assertIn("against 4 s for stopping now", out["why"])
        self.assertEqual(out["status"], "box")
        self.assertTrue(asked and all(kw["fresh_tyres"] for kw in asked))
        self.assertEqual({kw["stop_lap"] for kw in asked}, {10, 30})
        # A stop of its own (one more than planned) is still "an extra stop".
        d = Decision(self)
        out = [d.sector() for _ in range(3)][-1]
        self.assertIn("for an extra stop", out["why"])

    def test_what_the_plans_lose_on_track_is_not_weighed_twice(self):
        # The plans' time on track (plans.build_plans' `pace`: the fade, the fuel weight, the cold
        # out-lap) is in their est_time_cost_s; the crossover weighs the new kind's gain itself, so
        # stopping now is charged the stops only (plans.stop_cost_s): still 4 s, not 4 s + 20 s.
        def follow(**kw):
            tyres = 25.0 if kw.get("fresh_tyres") else 0.0
            pace = 20.0 if kw["stop_lap"] != 30 else 0.0
            return {"est_time_cost_s": 50.0 + tyres + pace + (0.0 if kw["stop_lap"] == 30 else 4.0),
                    "pace_cost_s": pace, "stops": [{"lap": kw["stop_lap"]}]}
        d = Decision(self, follow=follow)
        for _ in range(6):
            out = d.sector()
        self.assertEqual(out["extra_stop_s"], 4.0)
        self.assertEqual(out["status"], "box")

    def test_own_laps_fit_the_change_at_a_stop_that_comes_before_they_can_hold(self):
        # F3: two of the player's own laps never come before a stop 1.5 laps away (the in-lap is not
        # clean): the change is fitted there on the evidence as it stands.
        race = {"current_lap": 10, "lap_frac": 0.5, "laps_to_finish": 30.0}

        def follow(**kw):
            return {"est_time_cost_s": 50.0 + (40.0 if kw["stop_lap"] != 11 else 0.0), "stops": [{"lap": kw["stop_lap"]}]}
        for stop_lap, want in ((11, "next_stop"), (30, "watch")):
            base = {"est_time_cost_s": 50.0, "stops": [{"lap": stop_lap}]}
            xo = self.fresh()
            t = self.own_laps(xo, [118.0, 118.0])
            kw = dict(ref_lap=100.0, player_cat="dry", weather=wx(wetness=0.42), plans=[base], base=base,
                      race=race, follow=follow)
            self.assertEqual(xo.assess(t, **kw)["status"], "watch")
            self.assertEqual(xo.assess(t + 20.0, **kw)["status"], want, stop_lap)

    def test_one_own_lap_holds_when_the_rain_or_the_rivals_back_it_up(self):
        # F3: raining on a track at least half wet, or class rivals already on wets: one new lap of
        # the player's own is enough to hold; otherwise two.
        kw = dict(ref_lap=100.0, player_cat="dry", plans=[BASE], race=RACE, follow=follow_costing([30.0]))
        for weather, others, want in ((wx(wetness=0.6), None, "box"), (wx(wetness=0.42), None, "watch"),
                                      (wx(wetness=0.42), {"wet": ["20"]}, "box"),
                                      (wx(wetness=0.6, raining=False, rain=0.0), None, "watch")):
            xo = self.fresh()
            t = self.own_laps(xo, [118.0, 118.0])
            self.assertEqual(xo.assess(t, weather=weather, others_on=others, **kw)["status"], "watch")
            t = self.own_laps(xo, [118.0], start=t)
            self.assertEqual(xo.assess(t, weather=weather, others_on=others, **kw)["status"], want,
                             (weather.now.wetness, weather.raining, others))

    def test_a_stop_without_a_change_keeps_the_holds(self):
        xo = self.fresh()
        t = self.own_laps(xo, [118.0, 118.0])
        kw = dict(ref_lap=100.0, player_cat="dry", weather=wx(wetness=0.42), plans=[BASE], race=RACE,
                  follow=follow_costing([30.0]))
        xo.assess(t, **kw)
        since = xo._box_since
        self.assertIsNotNone(since)
        xo.assess(t + 30.0, in_pit=True, **kw)
        xo.assess(t + 60.0, **kw)                                    # out again, still on slicks
        self.assertEqual(xo._box_since, since)

    def test_drier_tyres_are_watched_in_a_drizzle_on_a_drying_track(self):
        # F4: on wets in a drizzle, the track drying: slicks are still compared.
        self.assertEqual(Crossover.candidates("wet", "wetter", True, wetness=0.2), ["inter", "dry"])
        self.assertEqual(Crossover.candidates("wet", "drying", True, wetness=0.6), ["inter", "dry"])
        self.assertEqual(Crossover.candidates("wet", "steady", True, wetness=0.6), [])
        self.assertEqual(Crossover.candidates("wet", "steady", True, wetness=0.6, rivals_on={"dry"}), ["inter", "dry"])
        self.assertEqual(Crossover.candidates("dry", "wetter", True, wetness=0.2), ["inter", "wet"])

    def test_no_wetter_tyres_on_a_dry_track_without_rain(self):
        # F9, F13: one car on wets on a dry track (a mistake, a strategy, a glitch) is no call.
        self.assertEqual(Crossover.candidates("dry", "steady", False, wetness=0.02), [])
        self.assertEqual(Crossover.candidates("dry", "steady", False, wetness=0.2), ["inter", "wet"])
        self.assertEqual(Crossover.candidates("dry", "steady", True, wetness=0.02), ["inter", "wet"])
        xo = Crossover()
        run(xo, field_of(n_dry=3, n_wet=1, wet=(29.0, 34.0, 33.0)), 999)
        out = xo.assess(999.0, ref_lap=100.0, player_cat="dry", weather=wx(wetness=0.0, rain=0.0, raining=False,
                                                                           trend="steady"),
                        plans=[BASE], race=RACE, follow=follow_costing([30.0]), others_on={"wet": ["20"]})
        self.assertIsNone(out["call"])
        self.assertNotEqual(out["status"], "box")

    def test_one_car_s_evidence_has_the_thin_margin(self):
        one = Decision(self)
        for _ in range(3):
            out = one.sector()
        self.assertAlmostEqual(out["margin_s"] - out["gain_se_s"] * 20.5, xomod.THIN_MARGIN_S, delta=0.3)
        two = Decision(self)
        for i in range(6):
            out = two.sector(car=20 + i % 2)
        self.assertAlmostEqual(out["margin_s"] - out["gain_se_s"] * 20.5, xomod.CROSS_MARGIN_S, delta=0.3)

    def test_outliers_go_either_side(self):
        self.assertEqual(xomod._drop_outliers([100.0] * 4 + [80.0]), [100.0] * 4)     # a short cut or a glitch
        self.assertEqual(xomod._drop_outliers([100.0] * 4 + [120.0]), [100.0] * 4)    # traffic
        self.assertEqual(xomod._drop_outliers([100.0, 95.0]), [100.0, 95.0])           # too few to judge

    def test_windows_follow_the_lap_as_it_is_now(self):
        # F8: slicks on a wet track lap in 130 s, not the 100 s dry pace: the windows are sized by it.
        xo = Crossover()
        xo.player_id = PLAYER
        self.assertEqual(xo.lap_scale(0.0, 100.0), 100.0)
        t = 130.0
        xo._add(Sample(t, PLAYER, "94", "lap", 130.0, "dry", "game", 0.5))
        t += 3 * 130.0                                               # an in-lap, an out-lap and a warm-up lap
        xo._add(Sample(t, PLAYER, "94", "lap", 130.0, "dry", "game", 0.5))
        self.assertEqual(xo.lap_scale(t + 10.0, 100.0, "dry", PLAYER), 130.0)
        self.assertEqual(xo.lap_scale(t + 10.0, 100.0, "wet"), 100.0)  # nothing on wets: the dry pace
        med, laps = xo.own_recent(t + 10.0, "dry", 100.0)
        self.assertEqual((med, laps), (130.0, [130.0, 130.0]))

    def test_the_players_kind_is_compared_over_the_same_time_as_the_other(self):
        # F10: the track got wetter at t=330 (slicks 5 % slower from then); wets came out at t=350.
        # Slicks before then are not like for like: only the slicks sectors since count.
        xo = Crossover()
        xo.player_id = PLAYER
        base = {"s1": 30.0, "s2": 35.0, "s3": 35.0}
        t = 100.0
        while t <= 400.0:
            for k, secs in base.items():
                slow = 1.05 if t >= 330.0 else 1.0
                for car in (10, 11, 12):
                    xo._add(Sample(t, car, str(car), k, secs * slow, "dry", "game", 0.4))
                if t >= 350.0:
                    for car in (20, 21):
                        xo._add(Sample(t, car, str(car), k, secs * 1.02, "wet", "game", 0.4))
            t += 10.0
        ev = xo.compare(400.0, 100.0, "dry", "wet", trend="wetter")
        self.assertTrue(ev["enough"])
        self.assertAlmostEqual(ev["gain"], 3.0, delta=0.3)          # 105 against 102 (the whole window: 100, -2 s)


class RivalsOnSlicksTests(unittest.TestCase):
    """On wets, the track drying, class rivals already gone to slicks but none of their laps clean
    yet, and the planned stop comes first: slicks are fitted there, not a stop of their own later."""

    DRYING = dict(wetness=0.18, rain=0.0, raining=False, trend="drying")

    def assess(self, xo=None, *, stop_lap=11, weather=None, others=None, t=100.0):
        xo = xo or Crossover()
        xo.player_id = PLAYER
        base = {"est_time_cost_s": 50.0, "stops": [{"lap": stop_lap}]}
        return xo, xo.assess(t, ref_lap=100.0, player_cat="wet", weather=weather or wx(**self.DRYING),
                             plans=[base], base=base, race=RACE, follow=follow_costing([30.0]),
                             others_on={"dry": ["43", "42"]} if others is None else others)

    def test_slicks_at_a_stop_that_comes_before_the_rivals_laps(self):
        _xo, out = self.assess()                                     # the stop 1.5 laps away
        self.assertEqual((out["status"], out["to"], out["evidence"], out["thin"], out["call"]),
                         ("next_stop", "dry", "switched", True, None))
        self.assertIsNone(out["gain_s_per_lap"])
        self.assertEqual(out["cars"], ["43", "42"])
        self.assertEqual(out["text"], "Cars #43, #42 on slicks already, track 18 % wet and drying. "
                                      "No lap times yet. Thin evidence.")
        self.assertEqual(out["episode"], 1)

    def test_not_without_the_conditions_for_it(self):
        for why, kw in (("the stop is far off: their laps will come first", {"stop_lap": 30}),
                        ("one car may be gambling", {"others": {"dry": ["43"]}}),
                        ("still raining", {"weather": wx(wetness=0.18, rain=0.3, raining=True, trend="drying")}),
                        ("too wet", {"weather": wx(wetness=0.35, rain=0.0, raining=False, trend="drying")}),
                        ("not drying", {"weather": wx(wetness=0.18, rain=0.0, raining=False, trend="steady")})):
            _xo, out = self.assess(**kw)
            self.assertNotEqual(out["status"], "next_stop", why)
            self.assertNotEqual(out["evidence"], "switched", why)

    def test_once_called_it_stays_to_the_stop(self):
        xo, out = self.assess()
        self.assertEqual(out["status"], "next_stop")
        steady = wx(wetness=0.15, rain=0.0, raining=False, trend="steady")   # the trend reads steady for a moment
        _xo, out = self.assess(xo, weather=steady, t=110.0)
        self.assertEqual((out["status"], out["episode"]), ("next_stop", 1))

    def test_rivals_lap_times_overrule_it(self):
        # Their laps come in and say slicks are slower: no change at the stop.
        weather = wx(**self.DRYING)
        base = {"est_time_cost_s": 50.0, "stops": [{"lap": 11}]}
        d = Decision(self, player_cat="wet", to="dry", gain=-4.0, weather=weather, plans=[base], base=base,
                     others_on={"dry": ["20", "21"]})
        for i in range(6):
            out = d.sector(car=20 + i % 2)
        self.assertEqual(out["evidence"], "rivals")
        self.assertLess(out["gain_s_per_lap"], 0)
        self.assertEqual(out["status"], "watch")
        # And quicker: the change stays at the stop.
        d = Decision(self, player_cat="wet", to="dry", gain=1.0, weather=weather, plans=[base], base=base,
                     others_on={"dry": ["20", "21"]})
        for i in range(3):
            out = d.sector(car=20 + i % 2)
        self.assertEqual((out["evidence"], out["status"]), ("rivals", "next_stop"))

    def test_the_plans_fit_slicks_at_that_stop(self):
        from race_engineer.plans import build_plans
        _xo, out = self.assess()
        race = dict(current_lap=10, lap_frac=0.5, laps_to_finish=20.0, fuel_l=20.0, fuel_per_lap=3.0,
                    capacity_l=100.0, change={"to": out["to"], "name": "Medium",
                                        "gain_s_per_lap": out["gain_s_per_lap"] or 0.0,
                                        "horizon_laps": out["horizon_laps"], "box": False})
        plans = build_plans(**race)
        first = plans[0]["stops"][0]
        self.assertEqual((first["compound"], first["compound_change"]), ("dry", True))


class RivalsOnWetsTests(unittest.TestCase):
    """The same the other way (Race Day Brief plan, phase 8): on slicks, raining on a track 30 % wet
    or more, class rivals already gone to wets but none of their laps clean yet, and the planned stop
    this lap or next: wets are fitted there, not a stop of their own a lap or two later."""

    RAIN = dict(wetness=0.42, rain=0.4, raining=True, trend="wetter")

    def assess(self, xo=None, *, stop_lap=11, weather=None, others=None, t=100.0):
        xo = xo or Crossover()
        xo.player_id = PLAYER
        base = {"est_time_cost_s": 50.0, "stops": [{"lap": stop_lap}]}
        return xo, xo.assess(t, ref_lap=100.0, player_cat="dry", weather=weather or wx(**self.RAIN),
                             plans=[base], base=base, race=RACE, follow=follow_costing([30.0]),
                             others_on={"wet": ["43", "42"]} if others is None else others)

    def test_wets_at_a_stop_that_comes_before_the_rivals_laps(self):
        _xo, out = self.assess()                                     # the stop 1.5 laps away
        self.assertEqual((out["status"], out["to"], out["evidence"], out["thin"], out["call"]),
                         ("next_stop", "wet", "switched", True, None))
        self.assertIsNone(out["gain_s_per_lap"])
        self.assertEqual(out["cars"], ["43", "42"])
        self.assertEqual(out["text"], "Cars #43, #42 on wets already, track 42 % wet and raining. "
                                      "No lap times yet. Thin evidence.")

    def test_not_without_the_conditions_for_it(self):
        for why, kw in (("the stop is far off: their laps will come first", {"stop_lap": 30}),
                        ("one car may be gambling", {"others": {"wet": ["43"]}}),
                        ("not raining", {"weather": wx(wetness=0.42, rain=0.0, raining=False, trend="steady")}),
                        ("too dry", {"weather": wx(wetness=0.2, rain=0.4, raining=True, trend="wetter")})):
            _xo, out = self.assess(**kw)
            self.assertNotEqual(out["status"], "next_stop", why)
            self.assertNotEqual(out["evidence"], "switched", why)

    def test_the_players_own_laps_do_not_overrule_the_rivals_change(self):
        # The player's own laps on slicks (thin: against their dry pace) read "not yet quicker" on a
        # track getting wetter by the minute: the rivals' change still puts wets on at the stop.
        xo = Crossover()
        xo.player_id = PLAYER
        xo._dry_laps.extend([100.0] * 3)
        for i, t in enumerate((100.0, 205.0, 310.0)):
            xo._add(Sample(t, PLAYER, "94", "lap", 104.0, "dry", "game", 0.42))
        xo._own_added = 3
        _xo, out = self.assess(xo, t=320.0)
        self.assertLess(out["gain_s_per_lap"], 0)
        self.assertEqual((out["status"], out["to"], out["evidence"], out["thin"]), ("next_stop", "wet", "switched", True))
        self.assertEqual(out["text"], "Cars #43, #42 on wets already, track 42 % wet and raining. "
                                      "Your own laps say not yet. Thin evidence.")

    def test_rivals_lap_times_overrule_it(self):
        # Their laps come in and say wets are slower: no change at the stop.
        base = {"est_time_cost_s": 50.0, "stops": [{"lap": 11}]}
        d = Decision(self, player_cat="dry", to="wet", gain=-4.0, weather=wx(**self.RAIN), plans=[base], base=base,
                     others_on={"wet": ["20", "21"]})
        for i in range(6):
            out = d.sector(car=20 + i % 2)
        self.assertEqual(out["evidence"], "rivals")
        self.assertLess(out["gain_s_per_lap"], 0)
        self.assertEqual(out["status"], "watch")


if __name__ == "__main__":
    unittest.main()
