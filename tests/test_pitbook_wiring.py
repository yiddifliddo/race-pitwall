"""The stand book in use (pitbook.py's figures in the Engineer, the undercut sums, the rejoin, the
start window and the server): what each sum does with a learnt figure, and that a bad book never
stops the app.

MADE-UP data only. The race is the app's own simulated one (simulator.py: "Demo Circuit", its made-up
cars); the stand book is filled from stops worked out in this file (a whole fill 30 s, four tyres
12 s, two 5 s, a fixed part of 28 s) and kept in a temporary folder. The Engineer is the real one,
fed the simulator's snapshots one a second, as tests/test_undercut.py drives it.

Nothing here starts a server, opens a port or a window, plays a sound, asks the network or sleeps:
the start window's part is its pure functions with stand-ins for the two HTTP calls and the wait.
Nothing reads the game's folder or the repo's logs or tracks."""
import contextlib
import io
import sys
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer import launcher
from race_engineer import pitbook as pb
from race_engineer import server
from race_engineer import stoptime
from race_engineer import undercut as uc
from race_engineer.engineer import Engineer
from race_engineer.plans import Assumptions
from race_engineer.rejoin import LANE_SE_S, Field, Rival, own_cost_se
from race_engineer.simulator import Simulator

# The truth every made-up stop is worked out from.
RATE = 30.0        # seconds for a whole fill
T4 = 12.0          # four tyres
T2 = 5.0           # two tyres
FIXED = 28.0       # the fixed part of a stop at the track: the pit lane and the base together
CLS = "Hypercar"   # the simulated player's class
CONTROL = {"a": "ai", "o": "online"}
PROBLEM = "The pit times learnt could not be read"


def clean(n=30, fixed=FIXED):
    """`n` stops with no noise and fills spread from 0.3 to 1.0: [(seconds lost, fill, tyres)]."""
    out = []
    for i in range(n):
        fill = round(0.3 + 0.7 * i / max(1, n - 1), 3)
        t = (0, 4, 2, 0, 4)[i % 5]
        out.append((round(fixed + RATE * fill + {0: 0.0, 2: T2, 4: T4}[t], 1), fill, t))
    return out


def race(track, cls, src="o", *, drive_throughs=(), lanes=(), cars=(), minutes=40.0):
    """One made-up race as results_xml gives it to the book: (parse, extract, samples)."""
    def sample(y, fill, t):
        return {"loss_s": y, "ve": fill, "fill": round(fill * 0.8, 3), "tyres": t, "swap": False,
                "control": CONTROL[src], "contacts": 0, "model": "Made-up Car Z", "lap": 10, "max_force": None}
    sm = {cls: {"fill": [sample(*s) for s in clean()], "repair": [],
                "lane": [{"lane_s": v, "control": CONTROL[src], "model": "Made-up Car Z"} for v in lanes],
                "drive_through": [{"loss_s": v, "control": CONTROL[src], "model": "Made-up Car Z"}
                                  for v in drive_throughs]}}
    return {"venue": track, "course": None, "race_minutes": minutes, "fuel_visible": True}, {"cars": list(cars)}, sm


def learn(book, name, made, game="sim"):
    parsed, ex, sm = made
    return book.learn(name, 100, parsed, ex, sm=sm, game=game)


def run(sim, eng, until, game=None):
    """The simulated race stepped a second at a time into the Engineer until `until(snap, state)`
    says so (or the race ends). The last snapshot and state."""
    snap = state = None
    while not sim.finished:
        sim.step(1.0)
        snap = sim.snapshot()
        if game:
            snap.extra["game"] = game
        state = eng.update(snap)
        if until(snap, state):
            break
    return snap, state


def laps(n):
    return lambda snap, state: next(c for c in snap.cars if c.id == snap.player_id).laps >= n


def updates(n):
    left = [n]

    def done(snap, state):
        left[0] -= 1
        return left[0] <= 0
    return done


class WithABook(unittest.TestCase):
    """A stand book in a temporary folder, with one made-up race's stops learnt for the simulated
    track and the player's class (filed under the simulator's game, "sim")."""
    drive_throughs = ()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.sim = Simulator(race_minutes=40, seed=2)
        self.track = self.sim.track.name
        self.book = pb.Book(self.tmp / pb.BOOK_NAME)
        learn(self.book, "made-up-1.xml", race(self.track, CLS, drive_throughs=self.drive_throughs))
        self.view = self.book.view("sim", self.track)
        self.eng = Engineer(log_dir=None, book=self.book)

    def rivals_field(self):
        """The rejoin sums' cars of this update ({car id: rejoin.Rival})."""
        return {t[-1].id: t[-1] for t in self.eng._rejoin_ctx[0]._cars}


class AStopUnderWay(WithABook):
    """A car standing in its box is judged on the stand it is making, not on its next stop."""

    def test_a_car_in_its_box_on_its_last_stop_is_given_the_fuel_to_the_finish(self):
        # A 40-minute race is 24 laps and a tank about 13: every car stops once, about lap 13, and its
        # next stop would be due on lap 26, after the finish. Asked about that one, the book gave a
        # car in its box no fuel at all.
        found = {}
        end = [None]                                  # the race's laps as of the update before

        def first_in_its_box(snap, state):
            for c in snap.cars:
                st, m = self.eng.stints.cars.get(c.id), self.eng._rmodel.get(c.id)
                if (c.cls == CLS and c.id != snap.player_id and c.in_pit and c.speed_kph < 5.0 and st is not None
                        and st._visit and st._visit.get("counted") and m is not None):
                    found.update(car=c, stint=st, m=m, end=end[0])
                    return True
            end[0] = self.eng._race_laps_now          # (the next update's models are made with it)
            return laps(16)(snap, state)

        snap, _state = run(self.sim, self.eng, first_in_its_box)
        self.assertTrue(found, "no car of the class was seen in its box")
        st, m = found["stint"], found["m"]
        self.assertEqual((m.stand_from, st.stands), ("learnt", []))      # nothing seen of its stands yet
        lap = st._visit["lap"]
        self.assertEqual(st.stops, [lap])
        self.assertGreater(m.due, found["end"])                           # its next stop: after the finish
        fill = (found["end"] - lap) / self.eng._tank_laps(snap)
        self.assertTrue(0.5 < fill < 0.95, fill)
        base = Assumptions().stationary_s
        want = [self.view.stand(CLS, fill, t, base_s=base)[0] for t in (0, 4)]
        self.assertLess(min(abs(m.stand_s - w) for w in want), 0.5, (m.stand_s, want))
        # Not the stand of its next stop, which has nothing to put in (20 s with tyres, 8 s without).
        empty = [self.view.stand(CLS, 0.0, t, base_s=base)[0] for t in (0, 4)]
        self.assertGreater(min(abs(m.stand_s - e) for e in empty), 5.0, (m.stand_s, empty))

    def stint_in_the_lane(self, into_pit=True):
        """A made-up car seen from the start, on track to the end of lap 13, then (with `into_pit`)
        driving into the pit lane and standing in its box."""
        def car(laps_done, frac, in_pit=False, kph=200.0):
            return SimpleNamespace(id=7, number="913", cls=CLS, laps=laps_done, lap_frac=frac, in_pit=in_pit,
                                   speed_kph=kph, last_lap_s=100.0)
        stints = uc.Stints()
        stints.update([car(0, 0.1)], False, 30.0, now_s=0.0)
        stints.update([car(12, 0.9)], False, 30.0, now_s=1250.0)
        if into_pit:
            stints.update([car(12, 0.97, True, 60.0)], False, 30.0, now_s=1260.0)
            stints.update([car(12, 0.99, True, 0.0)], False, 30.0, now_s=1270.0)
        return stints.cars[7]

    def asked(self, stint, tank=14.0):
        """The lap undercut.rival_stop asks the stand book about for this car."""
        got = []

        def learnt(st, lap):
            got.append(lap)
            return {"stand_s": 40.0, "se": 2.0, "n": 30, "total_s": 68.0}
        m = uc.rival_stop(stint, {}, None, tank, learnt=learnt)
        return got, m

    def test_the_book_is_asked_about_the_stop_under_way_not_the_one_after(self):
        # In on lap 13 of a long race, its next stop due on lap 26: the stop before its last. The
        # stand it is making is lap 13's (a whole tank), not lap 26's (what is left to the finish).
        stint = self.stint_in_the_lane()
        self.assertEqual((stint.stops, stint.stands, stint._visit["lap"]), ([13], [], 13))
        got, m = self.asked(stint)
        self.assertEqual(got, [13])
        self.assertEqual((m.due, m.stand_from, m.stand_s), (26, "learnt", 40.0))     # `due` is still its next stop

    def test_a_car_on_the_track_is_asked_about_its_next_stop(self):
        stint = self.stint_in_the_lane(into_pit=False)
        stint.stops, stint.stands = [6], [None]              # one stop, its stand not seen
        got, m = self.asked(stint, tank=None)
        self.assertEqual((got, m.due), ([13], 13))          # 6 laps a stint: lap 12, but never before the lap in progress
        # A car first seen in the pit lane has no visit to judge: its next stop, as on the track.
        stint.in_pit, stint._visit = True, None
        self.assertEqual(self.asked(stint, tank=None)[0], [13])


class OneLaneOnBothSides(WithABook):
    """Every sum that sets a rival's stop against the player's uses the same pit lane for both."""

    def test_a_rivals_stop_is_the_lane_and_its_stand_never_the_books_whole_stop(self):
        m = uc.RivalStop(stand_s=50.0, stand_from="learnt", total_s=70.0)
        self.assertEqual(m.stop_s(32.0), 82.0)               # not 70: the book's fixed part is not the player's lane
        self.assertEqual(uc.RivalStop(stand_s=30.0).stop_s(29.0), 59.0)

    def test_the_rejoin_sums_charge_a_rival_the_players_own_lane(self):
        # The book has a fixed part for this track (28 s) but no pit lane of its own (no
        # drive-throughs), the usual state after Learn from past races: the player's lane stays the
        # assumed 32 s. The same service must cost a rival what it costs the player.
        self.assertIsNone(self.view.lane(CLS))
        self.assertIsNotNone(self.view.total(CLS, 1.0, 4))
        _snap, state = run(self.sim, self.eng, laps(5))
        pit = state["pit_times"]
        self.assertEqual((pit["pit_lane_loss_s"], pit["pit_lane_loss_source"]), (32.0, "assumed"))
        field = self.rivals_field()
        learnt = {cid: m for cid, m in self.eng._rmodel.items() if m.stand_from == "learnt"}
        self.assertGreaterEqual(len(learnt), 4)
        for cid, m in learnt.items():
            self.assertIsNotNone(m.total_s)
            self.assertGreater(abs(m.total_s - (32.0 + m.stand_s)), 5.0)     # the book's lane is another one
            self.assertAlmostEqual(field[cid].stop_s, 32.0 + m.stand_s, places=6)
        # The whole stop learnt for the track is still shown beside the stand.
        rows = [r for r in state["undercut"]["rivals"] if r["stand_from"] == "learnt"]
        self.assertTrue(rows)
        for r in rows:
            self.assertEqual(r["stop_s"], round(learnt[r["id"]].total_s, 1))


class ABadBook(WithABook):
    """No read of the stand book can raise out of an update: the app keeps running on today's figures."""

    def quietly(self, n, **kw):
        """`n` updates with what is printed on stderr kept: (state, stderr text)."""
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            _snap, state = run(self.sim, self.eng, updates(n), **kw)
        return state, err.getvalue()

    def assert_todays_figures(self, state):
        learnt = state["stops"]["learnt"]
        self.assertTrue(str(learnt["problem"]).startswith(PROBLEM), learnt)
        self.assertEqual(learnt["classes"], {})
        model = state["stops"]["models"][CLS]
        self.assertEqual((model["from"], model["parts"]), ("assumed", {}))
        self.assertNotIn("learnt", {m.stand_from for m in self.eng._rmodel.values()})
        self.assertNotEqual(state["pit_times"]["pit_lane_loss_source"], "learnt")

    def test_the_book_is_in_use_when_nothing_is_wrong(self):
        state, err = self.quietly(20)
        learnt = state["stops"]["learnt"]
        self.assertIsNone(learnt["problem"])
        self.assertIn(CLS, learnt["classes"])
        self.assertEqual(state["stops"]["models"][CLS]["from"], "learnt")
        self.assertIn("learnt", {m.stand_from for m in self.eng._rmodel.values()})
        self.assertEqual(err, "")

    def test_a_read_that_raises_is_counted_once_and_todays_figures_are_used(self):
        for name in ("model", "lane", "part", "stint", "stand", "total", "summary"):
            with self.subTest(read=name):
                self.setUp()
                with mock.patch.object(pb.View, name, side_effect=TypeError("made-up fault")):
                    state, err = self.quietly(30)                # raised out of every update before
                self.assert_todays_figures(state)
                self.assertIn("TypeError", state["stops"]["learnt"]["problem"])
                self.assertEqual(err.count("Traceback"), 1, err)   # said once, not five times a second

    def damaged(self, change):
        """A view as a hand-edited stand-book.json would give it: the real figures with one thing of
        the wrong shape put in by `change(class entry, track key)`."""
        good = self.view
        entry = {"name": CLS, "figures": good.figures(CLS), "stints": {
            k: [[n, 40, "o", 1] for n in (11, 12, 12, 13, 13, 14)] for k in ("first", "fuel", "tyre")}}
        change(entry, good.track)
        return pb.View("sim", good.track, good.track_name, {pb.key(CLS): entry}, good.rev)

    def test_a_book_with_a_figure_of_the_wrong_shape_never_stops_an_update(self):
        def no_count(entry, track):
            entry["figures"]["tyres2"] = {"v": 5.0, "sure": "high", "src": "online"}        # no "n"

        def fixed_as_text(entry, track):
            entry["figures"]["tracks"][track]["fixed"] = "28.0"

        def start_as_a_word(entry, track):
            entry["figures"]["start"] = {"base": "eight", "from": "game"}

        def minutes_as_text(entry, track):
            for rows in entry["stints"].values():
                rows[0][1] = "forty"

        for change in (no_count, fixed_as_text, start_as_a_word, minutes_as_text):
            with self.subTest(damage=change.__name__):
                self.setUp()
                with mock.patch.object(self.book, "view", return_value=self.damaged(change)):
                    state, _err = self.quietly(30)               # raised out of every update before
                self.assertIn(CLS, state["stops"]["models"])
                if state["stops"]["learnt"]["problem"]:
                    self.assert_todays_figures(state)

    def test_a_book_that_cannot_give_its_figures_at_all_is_a_problem_not_an_error(self):
        with mock.patch.object(self.book, "view", side_effect=ValueError("made-up fault")):
            state, err = self.quietly(30)
        self.assert_todays_figures(state)
        self.assertEqual(err.count("Traceback"), 1, err)

    def test_a_book_that_cannot_take_the_games_own_figures_is_a_problem_not_an_error(self):
        # (exact_pits: the simulator gives the pit timing as the game does, so the book is given it.)
        self.sim = Simulator(race_minutes=40, seed=2, exact_pits=True)
        with mock.patch.object(self.book, "seed", side_effect=TypeError("made-up fault")) as seed:
            state, err = self.quietly(30)
        self.assertEqual(seed.call_count, 1)                     # once a session, not once an update
        self.assertEqual(state["stops"]["learnt"]["problem"],
                         "The stand book could not take the game's own pit times (TypeError)")
        self.assertIn(CLS, state["stops"]["learnt"]["classes"])  # what was read before is still in use
        self.assertEqual(err.count("Traceback"), 1, err)

    def test_the_book_is_tried_again_once_it_has_changed(self):
        with mock.patch.object(pb.View, "stint", side_effect=TypeError("made-up fault")):
            state, _err = self.quietly(5)
        self.assert_todays_figures(state)
        state, err = self.quietly(5)                             # the same book: not read again
        self.assert_todays_figures(state)
        self.assertEqual(err, "")
        learn(self.book, "made-up-2.xml", race(self.track, CLS))  # another race learnt: the book has changed
        state, err = self.quietly(5)
        self.assertIsNone(state["stops"]["learnt"]["problem"])
        self.assertEqual((state["stops"]["models"][CLS]["from"], err), ("learnt", ""))

    def stints_only(self):
        """A view of a class with stint lengths at this track but too few stops for a fill time (three:
        the book's own figures for them). Only the lengths are in use: for the stops a car has still
        to make."""
        parsed, ex, sm = race(self.track, CLS)
        sm[CLS]["fill"] = sm[CLS]["fill"][:3]
        few = pb.Book(self.tmp / "few-stops.json")
        learn(few, "made-up-3.xml", (parsed, ex, sm))
        got = few.view("sim", self.track)
        self.assertIsNone(got.part(CLS, "fill"))
        entry = {"name": CLS, "figures": got.figures(CLS), "stints": {
            k: [[n, 40, "o", 1] for n in (11, 12, 12, 13, 13, 14)] for k in ("first", "fuel", "tyre")}}
        return pb.View("sim", got.track, got.track_name, {pb.key(CLS): entry}, got.rev)

    def stops_left_from(self, state):
        return {r["stops_left"]["from"] for r in state["stops"]["cars"].values() if r["stops_left"]}

    def test_stint_lengths_alone_give_the_stops_a_car_has_still_to_make(self):
        with mock.patch.object(self.book, "view", return_value=self.stints_only()):
            state, err = self.quietly(120)
        self.assertEqual((state["stops"]["learnt"]["problem"], err), (None, ""))
        self.assertEqual(state["stops"]["models"][CLS]["from"], "assumed")       # no time of the book's is in use
        self.assertEqual(self.stops_left_from(state), {"learnt"})

    def test_a_stint_read_that_raises_with_no_fill_time_learnt_is_counted_once(self):
        # With no fill time the lengths are the one thing read from the book for the rivals' stops:
        # the other reads of them all come after a fill time, so this one had no test of its own.
        with mock.patch.object(self.book, "view", return_value=self.stints_only()), \
                mock.patch.object(pb.View, "stint", side_effect=TypeError("made-up fault")):
            state, err = self.quietly(30)
        self.assert_todays_figures(state)
        self.assertIn("TypeError", state["stops"]["learnt"]["problem"])
        self.assertEqual(err.count("Traceback"), 1, err)

    def test_stint_lengths_that_are_not_numbers_never_stop_an_update(self):
        # The lengths are read under the guard and used after it, in the stops a car has still to make.
        for laps in ("twelve", [12], float("nan")):
            with self.subTest(laps=laps):
                self.setUp()
                answer = {"fuel": {"laps": laps, "lo": 11, "hi": 13, "n": 6, "like": True}}
                with mock.patch.object(self.book, "view", return_value=self.stints_only()), \
                        mock.patch.object(pb.View, "stint", return_value=answer):
                    state, err = self.quietly(120)               # raised out of every update from the 106th before
                self.assert_todays_figures(state)
                self.assertEqual(err.count("Traceback"), 1, err)
                self.assertNotIn("learnt", self.stops_left_from(state))

    def test_a_model_from_the_book_that_is_not_one_never_stops_an_update(self):
        # The model is read under the guard and used after it, in sums all through the update.
        wrong = {"not a model": lambda today: {"fuel_tank_s": 30.0},
                 "nothing": lambda today: None,
                 "a time as text": lambda today: replace(today, tyres2_s="5.0"),
                 "no base": lambda today: replace(today, base_s=None),
                 "a time that is not a number": lambda today: replace(today, tyres4_s=float("nan")),
                 "a part half named": lambda today: replace(today, parts=(("tyres2",),))}
        for what, answer in wrong.items():
            with self.subTest(model=what):
                self.setUp()
                with mock.patch.object(pb.View, "model", side_effect=lambda cls, today, answer=answer: answer(today)):
                    state, err = self.quietly(30)
                self.assert_todays_figures(state)
                self.assertIn("TypeError", state["stops"]["learnt"]["problem"])
                self.assertEqual(err.count("Traceback"), 1, err)


class TheRejoinCountsTheBook(WithABook):
    """The rejoin sums and the pit book's cars (the block Claude is sent for Ask Bernie: stops made, the
    last stop's lap, stops still to make and the stint lengths learnt here). A car with nothing of its
    own or its class's to go by was taken to stay out, and so counted ahead of the player's stop even
    when the book said it was due in before it. Now it is taken to stop within the learnt stint lengths
    of its last stop: surely stopped when even the longest is over by then, and the range of the place
    widened, never guessed, when the player comes out inside them."""

    @staticmethod
    def due_car(lo_lap=None, hi_lap=None):
        """A class car 20 s behind the player on the road (9.8 laps of 100 s laps against 10.0), its
        stop 60 s like the player's, and its next stop between the ends of laps `lo_lap` and `hi_lap`
        as the engineer makes it from the book (a bound: the latest for the place, `unknown`, left out
        of the place after the stops); no laps: nothing known, taken to stay out (as before)."""
        if lo_lap is None:
            return Rival(2, "22", CLS, 9.8, 100.0, stop_s=60.0)
        at = lambda lap: (lap - 9.8) * 100.0                     # noqa: E731 - the line at the end of that lap
        return Rival(2, "22", CLS, 9.8, 100.0, stop_at_s=at(hi_lap), stop_s=60.0, stop_lo_s=at(lo_lap),
                     stop_hi_s=at(hi_lap), stand_se=2.0, unknown=True, bound=True, tank=True)

    def out(self, rival):
        # The player at 10.0 now, boxing at the end of lap 12 (200 s away) for 60 s: out 260 s from now.
        return Field([rival], CLS).rejoin(260.0, 12.0, 100.0)

    def test_a_rival_due_in_within_our_stop_window(self):
        stays = self.out(self.due_car())                         # as before: stays out, so ahead of us
        self.assertEqual((stays["place"], stays["lo"], stays["hi"]), (2, 2, 2))
        # The book says it stops by the end of lap 11 (in and out by 180 s): behind us when we come out.
        before = self.out(self.due_car(10, 11))
        self.assertEqual((before["place"], before["lo"], before["hi"]), (1, 1, 1))
        # Its window, laps 11 to 13, takes in our stop: it may be in and out by then or still to stop.
        # The place stays as if it stays out (never a guess at a better one); the range says it may not.
        around = self.out(self.due_car(11, 13))
        self.assertEqual((around["place"], around["lo"], around["hi"]), (2, 1, 2))
        self.assertEqual(around["unknown"], 1)                   # "if the cars ahead stay out"
        # Left out of the place after the stops, as a tank's bound is.
        self.assertIsNone(Field([self.due_car(11, 13)], CLS).cycle(260.0, 12.0, 100.0, None))

    def test_the_engineer_takes_the_books_stint_lengths_for_a_car_with_nothing_else(self):
        with mock.patch.object(self.book, "view", return_value=ABadBook.stints_only(self)):
            state, err = ABadBook.quietly(self, 120)
        self.assertEqual(err, "")
        lefts = {int(cid): r["stops_left"] for cid, r in state["stops"]["cars"].items() if r["stops_left"]}
        self.assertTrue(lefts and {v["from"] for v in lefts.values()} == {"learnt"}, lefts)
        self.assertTrue(self.eng._book_due)
        field = self.rivals_field()
        for cid, (lo_lap, hi_lap) in self.eng._book_due.items():
            with self.subTest(car=cid):
                self.assertTrue(11 <= lo_lap < hi_lap <= 14, (lo_lap, hi_lap))   # no stop yet: the lengths learnt
                self.assertGreaterEqual(max(lefts[cid]["n"], lefts[cid]["hi"]), 1)
                self.assertIsNone(self.eng._rmodel[cid].next_lap())   # nothing of its own or its class's
                r = field[cid]
                self.assertIsNotNone(r.stop_at_s)                # counted to stop: no longer to stay out
                self.assertEqual(r.stop_at_s, r.stop_hi_s)       # the latest of the range, for the place
                self.assertLess(r.stop_lo_s, r.stop_hi_s)        # the earliest widens the range
                self.assertTrue(r.unknown and r.bound and r.tank)


class TheLearntLane(WithABook):
    """A pit lane learnt from other cars is not sure to the second."""
    drive_throughs = (27.8, 27.9, 28.0, 28.1)

    def test_a_learnt_pit_lane_is_two_seconds_either_way(self):
        self.assertEqual(LANE_SE_S["learnt"], 2.0)
        self.assertEqual([own_cost_se(k) for k in ("learnt", "measured once", "seen", "measured")], [2.0, 2.0, 2.0, 0.0])

    def test_the_place_after_a_stop_has_a_range_with_a_learnt_lane(self):
        self.assertEqual(self.view.lane(CLS)["v"], 27.9)
        _snap, state = run(self.sim, self.eng, laps(5))
        pit = state["pit_times"]
        self.assertEqual((pit["pit_lane_loss_s"], pit["pit_lane_loss_source"], pit["pit_lane_loss_n"]),
                         (27.9, "learnt", 4))
        field = self.eng._rejoin_ctx[0]
        self.assertEqual((field.own_se_s, field.own_lane_se_s), (2.0, 2.0))     # 0.0 before: as if measured twice


class TheStartWindow(unittest.TestCase):
    """Learn from past races in the start window: its words from the first answer to the last."""
    BOOK = {"files": 0, "stops": 0, "classes": {}, "note": None, "read_only": False}
    # The answer to the press itself: the pass has begun, its files are not counted yet.
    FIRST = {"ok": True, "message": "Reading past races in the background", "on": True, "state": "running",
             "words": "Looking for past races", "running": True, "files": 0, "read": 0, "skipped": 0, "book": BOOK}

    @staticmethod
    def asked_later(read, skipped=0, files=119, **more):
        return {"on": True, "state": "running", "words": f"Reading {files} past races", "running": True,
                "files": files, "read": read, "skipped": skipped, "book": TheStartWindow.BOOK, **more}

    DONE = {"on": True, "state": "done", "words": "Read 119 past races, learnt from 600 stops", "running": False,
            "files": 119, "read": 119, "skipped": 0, "book": {**BOOK, "files": 119, "stops": 600}}

    def test_the_first_answer_says_it_is_reading_not_nought_of_nought(self):
        self.assertEqual(launcher.learn_words(self.FIRST), "Reading past races in the background")
        # A second press: the answer may still carry the last pass's counts. Not shown as this one's.
        again = {**self.FIRST, "files": 119, "read": 100, "skipped": 19}
        self.assertEqual(launcher.learn_words(again), "Reading past races in the background")
        # Asked while it is still looking for the files: its own words, never a count of nothing.
        looking = {**self.asked_later(0, files=0), "words": "Looking for past races"}
        self.assertEqual(launcher.learn_words(looking), "Looking for past races")
        self.assertEqual(launcher.learn_words({"running": True}), "Reading past races in the background")

    def test_the_count_is_shown_once_the_files_are_counted(self):
        self.assertEqual(launcher.learn_words(self.asked_later(30, 10)), "Reading past races: 40 of 119")
        # Pressed again while a pass is under way (refused): how far that pass has got.
        refused = self.asked_later(30, 10, ok=False, message="Already reading past races")
        self.assertEqual(launcher.learn_words(refused), "Reading past races: 40 of 119")
        self.assertEqual(launcher.learn_words(self.DONE),
                         "Read 119 past races, learnt from 600 stops. The book holds 600 stops from 119 races")
        self.assertEqual(launcher.learn_words(None), launcher.LEARN_NOT_RUNNING)

    def follow(self, first, later, **kw):
        """learn_follow with stand-ins for the two HTTP calls and the wait: (words said, calls made)."""
        said, calls, later = [], [], list(later)

        def post(port, path, body):
            calls.append(("POST", port, path, body))
            return first

        def get(port, path):
            calls.append(("GET", port, path))
            return later.pop(0)

        launcher.learn_follow(8765, said.append, post=post, get=get, sleep=lambda s: calls.append(("wait", s)), **kw)
        return said, calls

    def test_the_words_are_corrected_as_the_count_arrives_and_end_on_what_was_learnt(self):
        looking = {**self.asked_later(0, files=0), "words": "Looking for past races"}
        said, calls = self.follow(self.FIRST, [looking, self.asked_later(40), self.asked_later(40),
                                               self.asked_later(119), self.DONE])
        self.assertEqual(said, ["Reading past races in the background", "Looking for past races",
                                "Reading past races: 40 of 119", "Reading past races: 119 of 119",
                                "Read 119 past races, learnt from 600 stops. The book holds 600 stops from 119 races"])
        self.assertEqual(calls[0], ("POST", 8765, "/api/stops/backfill", {"action": "start"}))
        self.assertEqual(calls[1:3], [("wait", launcher.LEARN_POLL_S), ("GET", 8765, "/api/stops/backfill")])
        self.assertEqual([c[0] for c in calls].count("GET"), 5)          # asked until the pass ended, then no more

    def test_it_asks_no_more_when_refused_or_when_nothing_answers(self):
        refused = {"ok": False, "message": "Close the game first: past races are only read with no game running",
                   "running": False, "book": self.BOOK}
        said, calls = self.follow(refused, [])
        self.assertEqual((said, len(calls)), ([refused["message"]], 1))
        said, calls = self.follow(None, [])                                # the race engineer is not answering
        self.assertEqual((said, len(calls)), ([launcher.LEARN_NOT_RUNNING], 1))
        said, calls = self.follow(self.FIRST, [self.asked_later(40), None])   # it was stopped part-way
        self.assertEqual(said[-1], launcher.LEARN_NOT_RUNNING)
        self.assertEqual([c[0] for c in calls].count("GET"), 2)
        said = []
        launcher.learn_follow(None, said.append)                           # not started: nothing is asked
        self.assertEqual(said, [launcher.LEARN_NOT_RUNNING])

    def test_it_stops_following_after_another_press_and_never_follows_for_ever(self):
        said, calls = self.follow(self.FIRST, [self.asked_later(40)], going=lambda: False)
        self.assertEqual((said, [c[0] for c in calls]), (["Reading past races in the background"], ["POST", "wait"]))
        said, calls = self.follow(self.FIRST, [self.asked_later(40)] * 10, poll_s=2.0, max_s=6.0)
        self.assertEqual([c[0] for c in calls].count("GET"), 3)

    def test_asking_the_race_engineer_how_far_it_has_got(self):
        seen = []

        def urlopen(url, timeout):
            seen.append(url)
            return io.BytesIO(b'{"running": true, "files": 3}')

        self.assertEqual(launcher.api_get(8765, "/api/stops/backfill", urlopen=urlopen), {"running": True, "files": 3})
        self.assertEqual(seen, ["http://127.0.0.1:8765/api/stops/backfill"])

        def nothing(url, timeout):
            raise ConnectionRefusedError()
        self.assertIsNone(launcher.api_get(8765, "/api/stops/backfill", urlopen=nothing))
        self.assertIsNone(launcher.api_get(8765, "/x", urlopen=lambda url, timeout: io.BytesIO(b"[1, 2]")))


class TheFilesClassNames(unittest.TestCase):
    """A results file names the classes "Hyper" and "GT3"; the live game shows "Hypercar" and "LMGT3".
    What the server hands on from a checked race is filed under the names the live game shows."""

    def test_a_files_class_is_named_as_the_live_game_names_it(self):
        self.assertEqual([server.live_class(x) for x in ("Hyper", "GT3", "LMP2", " hyper ", "Hypercar", "LMGT3")],
                         ["Hypercar", "LMGT3", "LMP2", "Hypercar", "Hypercar", "LMGT3"])
        self.assertEqual([server.live_class(x) for x in ("", None, "Made-up Class")], ["", "", "Made-up Class"])

    def test_two_of_the_files_classes_that_are_one_on_the_screens_are_put_together(self):
        ex = {"cars": [{"cls": "LMP2", "number": "913"}, {"cls": "LMP2_ELMS", "number": "914"}, {"cls": None}]}
        sm = {"LMP2": {"fill": [{"lap": 1}], "lane": []}, "LMP2_ELMS": {"fill": [{"lap": 2}], "drive_through": [{"lap": 3}]}}
        ex2, sm2 = server.live_classes(ex, sm)
        self.assertEqual([c["cls"] for c in ex2["cars"]], ["LMP2", "LMP2", ""])
        self.assertEqual(sm2, {"LMP2": {"fill": [{"lap": 1}, {"lap": 2}], "lane": [], "drive_through": [{"lap": 3}]}})
        # The file's own account is left as it was read: it goes into the race's results record.
        self.assertEqual(([c["cls"] for c in ex["cars"]], sorted(sm)), (["LMP2", "LMP2_ELMS", None], ["LMP2", "LMP2_ELMS"]))

    def test_a_checked_races_lanes_and_stops_are_found_by_the_live_class(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            sim = Simulator(race_minutes=40, seed=2)
            track = sim.track.name
            book = pb.Book(tmp / "logs" / pb.BOOK_NAME)
            app = SimpleNamespace(book=book, lock=threading.Lock(), _lane_inbox=[])     # what App._learn_race uses
            car = {"cls": "Hyper", "control": "ai", "number": "913", "model": "Made-up Car Z",
                   "stops": [{"lap": 12, "tyres": 4, "fill": 0.9}]}
            parsed, ex, sm = race(track, "Hyper", "a", lanes=(30.0, 30.1, 30.2), drive_throughs=(30.1,), cars=[car])
            sm["GT3"] = {"fill": list(sm["Hyper"]["fill"]), "repair": [], "lane": [], "drive_through": []}
            server.App._learn_race(app, {"track": track}, "made-up-1.xml", 100, parsed, ex, sm, None, [])
            # The stand book: asked with the live names, as the Engineer asks.
            view = book.view("lmu", track)
            self.assertIsNotNone(view.part("Hypercar", "fill"))
            self.assertIsNotNone(view.figures("LMGT3"))                  # "GT3" was never found by "LMGT3"
            # The pit lane samples wait for the update loop under the live names ...
            (to_track, game, rows), = app._lane_inbox
            self.assertEqual((to_track, game), (track, "lmu"))
            self.assertEqual(sorted(rows), [("Hypercar", "drive_through", 30.1, "ai"), ("Hypercar", "results", 30.0, "ai"),
                                            ("Hypercar", "results", 30.1, "ai"), ("Hypercar", "results", 30.2, "ai")])
            # ... and the Engineer, whose player is a "Hypercar", finds them in the track's file.
            eng = Engineer(log_dir=None, tracks_dir=tmp / "tracks", book=book)
            self.assertEqual(eng.learn_lanes(to_track, game, rows), 4)
            lanes = stoptime.LaneBook(stoptime.track_file(tmp / "tracks", track, "lmu"))
            self.assertEqual((lanes.learnt("Hypercar"), lanes.learnt("Hyper")), ((30.1, 4), None))
            _snap, state = run(sim, eng, updates(20), game="lmu")
            pit = state["pit_times"]
            self.assertEqual((pit["pit_lane_loss_s"], pit["pit_lane_loss_source"], pit["pit_lane_loss_how"]),
                             (30.1, "learnt", "results and drive-throughs"))
            self.assertEqual(state["stops"]["models"]["Hypercar"]["from"], "learnt")


if __name__ == "__main__":
    unittest.main()
