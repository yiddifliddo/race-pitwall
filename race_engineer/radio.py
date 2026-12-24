"""The engineer's radio: the calls that are neither about the stop (pitcalls.py) nor a faster class
closing, a car of the player's class about to lap the player, or slower classes ahead (traffic.py).

Radio.update(snap, state, lap_log) runs every update, before the pit calls, and gives state["radio"]
and Radio.calls, said at the voice's info level unless noted:

  Over the line ("lap_time" then "lap": the lap time at once, the rest later, see below): one of
      three short calls, in turn: "Lap 1:49.3, 4 tenths quicker than last
      lap." (against the lap before, when both were clean; "the same as last lap"), "Lap 1:49.3. Gap
      ahead 2.4 seconds, gained 3 tenths. Gap behind 1.8 seconds, lost 2 tenths." (in a race: the
      cars one place ahead and behind in the class; a side is left out as the old gap call left it
      out: 1 s or less, a lap or more apart, in the pits; never "gained" or "lost" over a lap with
      a stop in it, that car's or the player's: "Gap ahead 32.4 seconds, they boxed." when that car
      stopped, the gap alone when the player did), "Lap 1:49.3. Last five average 1:49.8."
      (from three clean laps: "Last three average"). One with nothing to add gives way to the next.
      In a race, every 5 laps at most (racepace.CLASS_PACE_EVERY; the same words again only after
      10), from lap 4 and never on a stint pace call's line, the class pace takes the lap's turn:
      "Class pace: you're 0.3 off the fastest." ("you're the fastest, by 0.2", "level with the
      fastest"): the player's recent race pace against the fastest among the other class cars, each
      the middle of its last five laps that count (racepace.py, the engineer's state["class_pace"]).
      ", best lap" goes with any of them when the lap beats every clean lap before it this session
      (from the third); in a race ", fastest lap in class" in its place when the lap (clean, from lap
      2) is also quicker than every other class car's best lap. It replaces the once-a-lap gap call (PitCalls is made with gap_calls off
      when this is on), and like it is not said on the laps the pit calls need: a stop due this lap
      or next, "Box now", a failed tyre, nor at the end of a lap through the pits.
  Tyres ("tyres"): out of the pits (or the garage, or first seen on track) on cold tyres, "Tyres are
      cold. Front left 41 degrees. Take care." (said at the traffic level: it matters now), then once
      all four have reached the window "Tyres are in the window." with each corner's tread and
      temperature; or, still not all in it after two laps of the stint, the tyre report (which says
      which are cold). Every 12 laps, and on the tyre report key: "Tyre report. Tread: fronts 72 and
      70, rears 80 and 78 percent. Temperatures: fronts 88 and 91, rears 85 and 86. All in the
      window." (or "Front right hot, 97."). Judged as CrewChief judges them (temp_limits): each
      tyre's PEAK over the lap being driven (started again at the line and at the pit exit; over
      the first half of a lap the lap before's peak counts too, so a report at the line judges a
      whole lap; in the pit lane, the temperature as it is) against the class's lines, never the game's optimal
      temperature: for GT3, GTE, LMP2 and Hypercar (iRacing's GTP too) cold under 55 C, in the
      window from 55, hot from 95, very hot from 140 (TEMP_LIMITS); another class the same, unless
      on wets or inters (COMPOUND_LIMITS). The figure said and shown is the temperature now; the
      word ("cold", "hot", "very hot") is from the peak. The temperature: in Le Mans Ultimate each
      point's inner layer averaged with the carcass, else the surface (lmu_source.tyre_temps, as
      CrewChief reads it; the surface alone reads 20 to 30 C lower at race pace and called hot
      tyres cold). iRacing gives none live (it measures them only in the pit stall), so none of
      these temperature calls is made with iRacing: see the tyres at the stop. The out-lap "Tyres
      are cold" is said only out of the pit lane, when a tyre really is under 55, once a stint at most.
  Tyres at the stop ("tyre_stop", iRacing: iracing_source.StallTyres), as CrewChief gives them: iRacing
      measures the tread and the temperatures (the hottest of each tyre's three carcass strips) only
      with the car in its pit stall, so a new reading there (a lap or more done, the race not over) is
      said once after the stop, within 2 minutes of it (STOP_TYRES_KEEP_S): "Tyres at the stop: front
      right 70, rear left 78 percent left. Temperatures all in the window." (the worst front and the
      worst rear; "Front right hot, 97." for a tyre kept on out of the window). A tyre changed at the
      stop is new: "New tyres are cold. Take care." On an oval (WeekendInfo TrackType) the two fronts,
      their temperatures while both are 95% or more left, and never a cold tyre (cold is good there).
      The screens show the reading in the stall and for 2 minutes after, with its age, never as live.
  Tyre temperatures ("tyre_temps"), at the line, as CrewChief's warning: a tyre cold, hot or very
      hot over the lap just ended (its peak), "Tyre temperatures. Front right hot, 97." Only on a lap
      begun with 2 laps done in the session (TEMP_WARN_AFTER_LAPS), out of the pit lane, once a lap
      at most, and not again for the same tyres in the same state (nor what the tyre report said);
      not while the out-lap's cold tyres are still watched, nor on a tyre report's lap.
  Brake temperatures ("brakes", Le Mans Ultimate; brakes.py), at the line, as CrewChief's warning: a
      brake cooking (at or over its class's cooking line, 1000 C for LMGT3, 1200 for GTE, LMP2, LMP3
      and Hypercar, for a second or more of the lap) or stone cold (its peak over the lap under 150 C
      with the car above 75 mph for 30 s of it), over the lap just ended, seen whole out of the pit
      lane: "Front brakes very hot, peak 1050, 1080." Only on a lap begun with 2 laps done in the
      session, once a lap at most, not again for the same brakes in the same state until all are back
      in the window, never for a lap through the pits. The tyre calls setting covers it.
  Wear ("wear"), at the line: the worst tyre each time it goes below 80, 70, 60 ... percent ("Rear
      left tread down to 69 percent. Front left 82, front right 85, rear right 78."), and a lap that
      took much more from one tyre than from the others, a lock-up or a slide ("Rear left tread 78
      percent, lost 10 that lap. ..."). New tyres start the steps again.
  Incidents ("incident"): a spin, a crash or a lock-up that took tread off the tyres or damaged the
      car (state["incident"], hits.py), once it has settled: "Spin. Front left lost 8 percent, now
      61. Rear left lost 5, now 64. Front right 69, rear right 70. Repair adds about 25 seconds.
      Plans re-estimated, Claude is checking them." ("Contact." when the damage rose, "Tyres took a
      hit." for a lump of tread alone; "Body damage, 1 point." when the damage rose with no impact
      recorded by the game and no tread lost, hits.py's kind "damage": at Barcelona on 18 December
      2026 that was called "Contact." with nothing touched; the tyres that lost 1 percent or more by how much they lost,
      the others close it; the repair when the game, or the damage, says it adds a second or more,
      "about" when it is the app's estimate; "Claude is checking them" only while Claude's re-check
      of this incident waits or runs, "Claude has re-checked them" once it has answered it, else
      just "Plans re-estimated.").
      On iRacing, which measures the tread only in the pit stall: "Incident. Tyre wear is measured
      at the stop." (or "Spin. ..."), with the repair. It goes before every other call that waits,
      once per incident, and is dropped at the pit exit or with new tyres. Said, it counts for the
      wear steps it covers, and the lap of the incident is not judged for "lost N that lap" (the
      call already said it); while an incident is still settling, or its call waits to be said, the
      wear call, the tyre report and the rest of the lap call wait for it (the lap time is not held).
  Temperatures ("temps"): when the track has warmed or cooled by more than 5 C since it was last
      said (or the session began): "Track temperature down 6 degrees, now 24. Air 18, down 3." On the
      temperature key: "Track 24 degrees, air 18. Since the start: track down 6, air down 3."
  Gap trend ("trend"): mid-lap, in a race, when the gap to the class car ahead (within 10 s) or
      behind (within 5 s), over 1 s, has closed or opened steadily by 0.3 s a lap or more
      (racepace.GapTrend: a window that slides with the car, the gap now against the gap a lap of
      driving ago at the same place, the same way over every such lap ended in the last 20 s), at
      any point of the lap once a lap and 24 s of the gap to that car are seen: "Closing 0.4 a lap on the car ahead, gap 2.1.", "The car ahead is
      pulling away, 0.4 a lap, gap 2.1.", "The car behind is closing, 0.4 a lap, gap 1.8.",
      "Pulling away from the car behind, 0.4 a lap, gap 1.8." Not every lap: the same car the same
      way not again within 3 minutes (the other way, 1 minute), nor within 30 s of the lap call's
      gaps or while they wait; never on a race's first two laps, the laps the pit calls need, with
      either car in the pit lane or a lap apart. The gap calls setting covers it. Worded again as it
      is said: dropped when another car is on that side or the trend is no longer steady.
  Pit cycle result ("cycle"): in a race, once the player and a class rival (the car the undercut or
      the cover was about, or the class car directly ahead or behind as the stops began) have both
      really stopped within 3 laps of each other and the gap has settled after both out-laps
      (state["pit_cycle"], pitcycle.py): "Undercut worked. You're ahead of car #23 by 1.8, you
      gained 4 seconds in the stops.", "Car #23 got ahead in the stops. 0.9 behind, you lost 2
      seconds in the stops." Once a stop; nothing after a drive-through, a penalty or a repair that makes it
      unfair. The gap calls setting covers it. Worded again as it is said, from the gap then:
      dropped when either car is back in the pit lane, the gap is not known, or after 2 minutes.
  Catch or defend at the end ("endgap"): once a race, with about 3 laps to go (end_laps: in a
      timed race only once the app is sure), the gap to the class car ahead and behind projected to
      the flag from the closing rate over the last few clean laps (state["end_gap"], endgap.py: no
      pit laps, no laps lost in traffic or spoiled by a hit, no yellows): "Car #7 ahead, 2.1 seconds.
      Closing 0.6 a lap. You'll be on him on the last lap.", "Car #23 behind, 1.5. He's 0.3 a lap
      quicker. You'll keep it.", "Car #7 ahead, 6 seconds. Not catchable." Only a car under 30 s
      (END_GAP_S), never one in the pit lane or about to pit; nothing when neither side has one. The
      gap calls setting covers it. Held (it waits for a straight, never in the pit lane), worded again
      as it is said from the gaps then; a lap call's gaps waiting with it are dropped (it says them),
      and no gap trend is made while it waits.
  Retirements ("out"): in a race, a car of the player's class out of it (the game says so, or it
      has left the session): "Car #7 is out, from P3 in class." Other classes are listed, not said.
  Stint pace ("pace"): every 5 laps of a stint, from 4 clean laps on, when there is something worth
      saying: how far off (or ahead of) the pace of the car ahead in the class over the stint, and
      in which sector most ("Car #7 ahead is 4 tenths a lap quicker this stint, most in sector 2,
      3 tenths."; the car ahead's laps by the one rule for another car's laps, rivallaps.py: no
      opening lap, pit lap, full-course yellow lap or lap far off its pace, and a driver change in
      it starts them again), and a sector whose times spread too much ("Sector 2 is inconsistent, 5 tenths
      between laps. Best 31.2, average 31.6.").
  Track limits ("limits", Le Mans Ultimate; limits.py): when the player's track limits points go up,
      "Track limits, 3 of 4.", and with one point or less left before the penalty "Track limits, 3 of
      4. Next one is a penalty." Only when the count goes up (the first figures seen, a count that
      goes down, new rules: nothing), never at or past the penalty (the pit calls' penalty call says
      that), and worded as it is said from the figures of that moment: dropped if the count has gone
      down since (a reset) or reached the penalty. Not known (iRacing, limits off): nothing; a short
      gap in the figures keeps the count last seen, so the next rise after it is still said.

Asked for by key (keys.py; server.py says them at once, from the latest update): the tyre report and
the temperatures (report()), and the pace, the sector times and the consistency (lap_report(): the
lap log as it is at the press, clean laps only, the game's invalid laps left out): "Last lap 1:49.3.
Last five average 1:49.8. Best 1:48.9. Car #12 ahead is 3 tenths a lap quicker this stint.", "Last
lap sector 1 31.4, 2 tenths off best. Sector 2 38.1, best. Sector 3 39.8, 1 tenth off. Ideal lap
1:48.7.", "Last five laps within 4 tenths. Sector 2 varies most, 3 tenths.", and the track limits
("Track limits, 2.5 of 4.", "Track limits not known."), and in a race the class pace ("Class pace:
you're 0.3 off the fastest."). iRacing gives no flag for a lap that does not count: a lap on which
the player left the track (PlayerTrackSurface, iracing_source.py) is taken as invalid for pace, so it
is no best lap, average or comparison there; a cut that stays on the track still counts.

When the calls above are said: they wait (Radio._held) and go one at a time, each SPACING_S after
the last one ended (the pit calls' info lines count: the server says so with Radio.spoke()), in the
order of HELD_ORDER, and
  - on a long straight (Straights: learnt from the player's own laps; until they are known, or on a
    track with none, anywhere), with room on it to say the call -- or, for the rest of the lap call
    (below), anywhere with no car within CLEAR_ROAD_S;
  - never while a car is within CLOSE_S on the road ("close"), and not in a pack (PACK_CARS cars
    within PACK_S) -- except a tyre call that has waited PACK_PATIENCE_S, which then goes on a
    straight anyway.
  - only when the voice is free (Radio.update's voice_free: nothing being said, nothing waiting,
    and no traffic call this update); and if an urgent pit call goes in the same update after all,
    the call is taken back (hold_back()) and waits for the next free moment, worded again then.
  - not while Ask Bernie works its plan out (Radio.update's hold_why, bernie.QUIET_WHY): the plan
    would cut the call off. Only an incident's call and the track limits (SAFETY_TAGS) still go.
Must-hear warnings in a fight (MUST_HEAR_TAGS: the incident's damage call): while a car is close or
there is a pack, one waits as the others do, but at most FIGHT_WAIT_S (10 s) from the first moment it
waited for the fight; then it goes at the next moment the voice is free, on a straight or not and
whatever the spacing, but never while a car is right alongside (ALONGSIDE_M, until CLEAR_M): then as
soon as it is not. Once it has waited for the fight it is never dropped as too old (nor as too old to
say again, once lost by the voice), whatever it waits for after (a car alongside, the voice busy, an
urgent pit call going first), only when it is no longer true (the pit exit, new tyres, the race over).
The radio log has a "must_hear" line when it
goes, with how long it waited and what let it go ("10 s up in a fight", "no longer alongside").
state["radio"] has "fight" and "alongside" for PitCalls, which holds its own must-hear warnings the
same way (pitcalls.py MUST_HEAR). Every other call waits in a fight as it always has.
The quiet end of a race (end_laps, end_quiet): in its last END_LAPS (3) laps, counting the one in
progress, the calls that no longer matter are not said: the tyre calls (the cold out-lap, the window,
the tyre report), the tyre temperatures, the wear, the brakes, the track temperature, the stint pace
and the incident's damage call (END_DROP_TAGS: made and dropped at once, "the last laps: not needed
now" in the radio log; the ones waiting as the last laps begin dropped too); the lap call is the lap
time and then only the gaps, no class pace, comparison or average; and a gap call leaves out a side
more than END_GAP_S (30 s) away (end_rivals; both: no gap call). The laps go by the most the race can
still run (state["player"]["race_laps_most"], racelength.most), so in a timed race they begin only
once the app is sure. The lap time, the gaps of 30 s or less, the gap trend, "Clear.", retirements and
the track limits are as ever; so are the pit calls' puncture, failed tyre, lost wheel, fuel and box
calls (pitcalls.py END_DROP has what they leave out). Not in practice, qualifying or warm-up.
The lap time itself is never held: it is said at the line ("Lap 1:49.3." or "Lap 1:49.3, best lap.",
tag "lap_time"), whatever the road and the track (a fact of the line, it may wait LAP_TIME_STALE_S
in the voice's queue), and the rest of the lap call ("4 tenths quicker than last lap.", the gaps or
the average: tag "lap") waits as above. (While Ask Bernie answers, the server holds the lap time
too, and says it after the plan only within LAP_TIME_STALE_S of the line.)
A held call is worded as it is said, not when it was made (_Held): the facts of its moment stay
(the lap's time and its delta, the five-lap average at that line, which tyre went under which step,
what a slide or an incident took, a retirement), and every live figure is read again then -- the
gaps (only the sides that were in the call, still the same car), the tread ("now 61"), the tyre
temperatures and window, the track temperature, the car ahead's pace. A call the fresh figures make
untrue or not worth saying is dropped: a gap now 1 s or less or another car on that side, tyres
changed since, a tyre out of the window again, the track back within 5 C of what was last said, the
car ahead changed (the pace call keeps only its sector part). Handed over, a call with live figures
(LIVE_TAGS) may wait voice.LIVE_STALE_S (3 s) in the voice's queue, then it is dropped rather than
said late; a retirement, INFO_STALE_S.
A call too old for its news is dropped (the rest of the lap call after LAP_HOLD_S, the tyre calls
after TYRE_KEEP_S). state["radio"]["busy"] says whether the info calls must wait now, and PitCalls
holds its own info calls (gaps, sectors, weather, plans) on it too. Pit calls and traffic calls are
never held. Each call has a number (`cid`) and what happens to it goes to the radio log
(radiolog.py): made with its figures, held and why (once each time the reason changes), reworded,
dropped and why.
A call counts as said only once the voice has said it to the end (the track limits call, NO_RETRY_TAGS,
as it always was: said once handed over). Handed over, it is followed
(Radio._sent, unfinished()) until the voice reports it: said to the end, it is said; cut off part way
(an urgent pit call or a traffic warning came) or dropped unsaid behind another line (voice.lost_line)
it is lost, and what handing it over counted as said is undone (the wear steps, the tyre report due,
the warning's tyres, the temperature baseline, the trend: each only if nothing has changed it since).
A lost call is held again, once, and said once the radio is free by the rules above, worded again
from the figures of then, if it is still true and fresh: within RETRY_FRESH_S (30 s) of being lost
and within its own keep (the lap time at the line within LAP_TIME_STALE_S, the rest of the lap call
within LAP_HOLD_S); a warning (the tyre temperatures, the brakes) only while it is still current.
Anything no longer true or stale is dropped, never said late; lost a second time, it is dropped (one
retry per call, never a loop). The radio log has a "retry" line for each call held again and a
"dropped" line for one not said again, with why.

Close quarters ("close"): when a pass is done, a car the player was alongside and is now clear of:
"Clear." (traffic level): after a pass with a car of the class, either way, or a faster class
getting by; not after the player's own pass of a slower class (a Hypercar in the GT3s would hear it
non-stop). When the pass was the player's, in a race, on a car of the same class it had been
following for a while, and the place is gained (better than when the move began): "Clear. Nice
move, that's P5." (the class place in a race with more than one class) -- at most every
OVERTAKE_GAP_S, and never the same place twice within PLACE_REPEAT_S (a place lost and taken back,
or a place that flickers, is not news again). Nothing at all on a race's first two laps (the field
is still bunched), nor while another car is near (within PACK_S). Never in iRacing's Lone Qualify
(extra["lone_qualify"]): the other cars are on their own track, so none is close, alongside or in a
pack there, and no call waits for one.

Nothing is said in the pit lane (the cold tyres only once out of it), before the start, under a
full-course yellow, or after the finish. Standard library only.
"""
from __future__ import annotations

import copy
import math
import statistics
import time
from collections import deque

from . import brakes as brakesmod
from . import limits as limitsmod
from . import endgap
from . import pitcycle
from . import racepace
from .model import full_course_yellow, not_driven
from .plans import TYRE_CHANGE_PCT
from .radiolog import RadioLog
from .rivallaps import RivalLaps
from .voice import INFO, LIVE_STALE_S, TRAFFIC, lost_line
from .weather import compound_category

# Close quarters.
CLOSE_S = 0.6               # a car this close on the road (either side): the info calls wait
BUSY_HOLD_S = 2.0           # ... and still wait this long after it has gone
ALONGSIDE_M = 10.0          # nearer than this (centre to centre): alongside
CLEAR_M = 16.0              # an alongside car this far away: clear
CLEAR_QUIET_S = 4.0         # "Clear." no more often than this
FOLLOW_S = 1.5              # a car of the class this close ahead: being followed
FOLLOW_MIN_S = 15.0         # ... for this long before a pass counts as a fight for the place
FOLLOW_FORGET_S = 30.0      # not followed for this long: the following starts again
PLACE_WAIT_S = 5.0          # the place must improve within this long after the pass
OVERTAKE_FROM_LAP = 3       # in a race, no pass calls before this lap: the field is still bunched
OVERTAKE_GAP_S = 30.0       # "Nice move" no more often than this
PLACE_REPEAT_S = 120.0      # ... and the same place not again within this long (lost and taken back)
# When to talk: one call at a time, on a long straight, not in a pack.
PACK_S = 1.5                # cars this close on the road (either side)...
PACK_CARS = 2               # ... this many of them: a pack, and the info calls wait
SPACING_S = 6.0             # quiet between one info call's end and the next
WORDS_PER_S = 2.6           # the voice's pace, to tell how long a call lasts
STRAIGHT_BINS = 200         # the lap in this many pieces, to learn where the straights are
STRAIGHT_MIN_M = 350.0      # a straight at least this long
STRAIGHT_SPAN_M = 120.0     # over this distance...
STRAIGHT_DEG = 6.0          # ... the car turns less than this
STRAIGHT_V_FRAC = 0.6       # ... and is above this share of its top speed
STRAIGHT_ROOM_S = 6.0       # a call starts with this long of straight left (or its own length, if shorter)
STRAIGHT_FIT = 0.6          # ... or, on a track of short straights, this share of the longest one
PACK_PATIENCE_S = 90.0      # a tyre call kept waiting this long goes on a straight even in a pack
# Over the line.
LAP_HOLD_S = 45.0           # the rest of the lap call waits this long for its moment, then is dropped
LAP_TIME_STALE_S = 15.0     # the lap time itself, said at the line, is dropped if the voice is this late
CLEAR_ROAD_S = 3.0          # no car within this many seconds on the road: the rest of the lap call goes anywhere
TRAFFIC_S = 1.5             # a car this near on the road: traffic, and a new best sector is not said
AVG_LAPS = 5
GAP_MIN_S = 1.0             # as the old gap call: a gap of 1.0 s or less is left out
# Tyres.
REPORT_EVERY = 12           # laps between tyre reports
COLD_REPORT_LAPS = 2        # still not in the window after this many laps of the stint: the report anyway
WEAR_STEP = 10              # each tyre's tread said each time it goes below a multiple of this...
WEAR_FROM = 80              # ... from this percent down
# The steps each tyre's tread is said at (TYRE_CHANGE_PCT, 45: the plans change tyres below it, and
# the call says so).
WEAR_STEPS = tuple(sorted(set(range(WEAR_FROM, 0, -WEAR_STEP)) | {int(TYRE_CHANGE_PCT)}, reverse=True))
LOSS_PCT = 3.0              # one tyre losing this much tread in a lap...
LOSS_TIMES = 2.0            # ... and this many times the usual (the median of the four, and the
                            # median of what that tyre lost on its recent laps): said
LOSS_LAPS = 3               # laps back to back needed before a loss is judged
LOSS_HISTORY = 6            # the recent laps of each tyre's loss kept
TYRE_KEEP_S = 300.0         # the tyre calls wait this long for a moment to be said
# Tyre temperatures, judged as CrewChief judges them: each tyre's peak over the lap against the
# class's lines (C): cold under the first, hot from the second, very hot ("cooking") from the third.
# Never the game's optimal temperature (Le Mans Ultimate's mOptimalTemp is kept as data only).
TEMP_LIMITS = (55.0, 95.0, 140.0)           # GT3, GTE, LMP2 and Hypercar (CrewChief's for all four)
TEMP_LIMIT_CLASSES = ("lmgt3", "gt3", "gte", "lmp2", "hypercar", "gtp")   # (iRacing's GTP: its Hypercar)
COMPOUND_LIMITS = {"wet": (40.0, 80.0, 105.0), "inter": (60.0, 95.0, 110.0)}   # another class on these
TEMP_WARN_AFTER_LAPS = 2    # the tyre temperature warning only on laps begun with this many done
TEMP_WARN_KEEP_S = 60.0     # ... and it waits this long for its moment, then is dropped
# iRacing's tyres at the stop (it measures them only in the pit stall: iracing_source.StallTyres).
STOP_TYRES_KEEP_S = 120.0   # the summary waits this long from the reading (CrewChief: 2 minutes), then is dropped
OVAL_TEMPS_FROM_PCT = 95.0  # on an oval, both fronts this much left or more: their temperatures instead of the tread
PEAK_CARRY_FRAC = 0.5       # over this much of a new lap, the lap before's peak still counts
STATE_WORDS = {"cold": "cold", "hot": "hot", "cooking": "very hot"}
# Temperatures.
TEMP_STEP_C = 5.0           # the track must move more than this to be said
# Stint pace.
PACE_EVERY = 5
PACE_MIN_LAPS = 4
PACE_LAPS = 6               # the laps compared (the most recent clean ones of the stint)
PACE_SAY_S = 0.2            # a difference to the car ahead worth saying (a lap)
TREND_AHEAD_S = 10.0        # the gap trend: the car ahead followed within this many seconds ...
TREND_BEHIND_S = 5.0        # ... the car behind within this many (over GAP_MIN_S: closer, it is right there)
TREND_REPEAT_S = 180.0      # the same trend on the same car not said again within this long ...
TREND_REVERSE_S = 60.0      # ... the other way, not within this long
TREND_AFTER_GAPS_S = 30.0   # ... nor this soon after the lap call said the gaps
TREND_KEEP_S = 20.0         # the trend call waits this long for its moment, then is dropped
CYCLE_KEEP_S = pitcycle.RESULT_KEEP_S   # the pit cycle result waits this long for its moment, then is dropped
ENDGAP_KEEP_S = endgap.RESULT_KEEP_S    # the catch-or-defend call waits this long for its moment, then is dropped
ENDGAP_WHY = "the catch-or-defend call says the gaps"
SPREAD_SAY_S = 0.2          # a sector's spread (standard deviation) worth saying, at least...
SPREAD_SAY_FRAC = 0.008     # ... and this share of the sector
CLOCK_BACK_S = 5.0          # the clock going back this far is a restart (as the sources take it)
OUT_AFTER_S = 60.0          # race time before a car leaving the session counts as out
GONE_S = 15.0               # a car missing this long has left
# Track limits.
LIMITS_KEEP_S = 120.0       # the track limits call waits this long for its moment, then is dropped
INFO_STALE_S = 25.0         # a call with no live figures (a retirement) may wait this long in the voice's queue
# The held calls whose words carry live figures (gaps, tread, temperatures, the car ahead): worded
# again as they are said, and given voice.LIVE_STALE_S in the voice's queue.
LIVE_TAGS = ("lap", "tyres", "wear", "tyre_report", "tyre_temps", "tyre_stop", "incident", "temps", "pace", "limits", "trend",
             "cycle", "endgap")
# What saying a held call changes (Radio.hold_back() puts it back).
RELEASE_STATE = ("_wear_said", "_wear_pending", "_report_due", "_report_steps", "_temps_said",
                 "_incident_pending", "_incident_steps", "_incident_done", "_quiet_until", "_temp_warned",
                 "_brake_warned", "_trend_said", "_gaps_said_at")
# The held calls that still go while Ask Bernie works its plan out (Radio.update's hold_why): an
# incident's damage and the track limits (as they are). Every other held call waits for the plan.
SAFETY_TAGS = ("incident", "limits")
# Must-hear warnings in a fight: the held calls that wait at most FIGHT_WAIT_S while a car is close
# or there is a pack (the incident's damage call), then go (on a straight or not, the spacing or not),
# but never while a car is right alongside (ALONGSIDE_M): then as soon as it is not. Once they have
# waited for the fight they are never dropped as too old. Every other held call waits as it always has.
MUST_HEAR_TAGS = ("incident",)
FIGHT_WAIT_S = 10.0         # a must-hear warning waits at most this long in a fight
# The quiet end of a race (end_laps): in the last END_LAPS laps the calls that no longer matter are
# not made (END_DROP_TAGS: the tyre calls, the tyre temperatures and the wear, the brakes, the track
# temperature, the stint pace, the incident's damage call; the lap call keeps the lap time and the
# gaps only), and no gap call names a car more than END_GAP_S away (end_rivals).
END_LAPS = 3                # the last this many laps of a race, the one in progress counted
END_GAP_S = 30.0            # in them, a car further away than this is not in a gap call
END_DROP_TAGS = ("tyres", "tyre_report", "tyre_temps", "tyre_stop", "wear", "brakes", "temps", "pace", "incident")
END_WHY = "the last laps: not needed now"
# Which held call goes first when several wait (by tag; a retirement has none).
HELD_ORDER = {"incident": -1, "limits": -0.5, "lap_time": -0.2, "lap": 0, "wear": 1, "tyres": 2, "tyre_stop": 2.5, "tyre_report": 3, "tyre_temps": 3.5, "brakes": 3.6, None: 4, "endgap": 4.1, "cycle": 4.2, "trend": 4.5, "pace": 5, "temps": 6}
# Lost calls (voice.lost_line: cut off part way, or dropped unsaid behind another line): said again
# once the radio is free, if still true and fresh, at most once each.
RETRY_FRESH_S = 30.0       # a lost call is said again only this soon after it was lost (and within its own keep)
RETRY_MAX = 1              # times a lost call is held again: lost once more, it is dropped
SENT_FORGET_S = 120.0      # a call handed over with no word from the voice this long: forgotten (counted as said)
# What handing a call over changed that is not undone when the voice loses it: the pause after it.
NOT_UNDONE = ("_quiet_until",)
# The held calls that stay as they were: the track limits call counts as said once handed over.
NO_RETRY_TAGS = ("limits",)
WHEELS = ("front left", "front right", "rear left", "rear right")
# Incidents (hits.py).
INCIDENT_NAME_PCT = 1.0     # a tyre that lost this much tread in the incident is named with its loss
INCIDENT_HEAD = {"spin": "Spin.", "contact": "Contact.", "tyres": "Tyres took a hit."}
INCIDENT_NOUN = {"spin": "the spin", "contact": "the contact", "tyres": "the hit", "damage": "the damage"}


def end_laps(state: dict | None) -> int | None:
    """In a race, the laps still to run counting the one in progress, as sure as the app can be of
    them: the most laps the race can still run (state["player"]["race_laps_most"]: racelength.most,
    the forecast with twice the band of doubt) less the laps done. In a lap race that is the laps
    left; in a timed race it is never fewer than they can be, so a race "within the last 3 laps" by
    it is surely there. None outside a race, once the car has finished, or while it is not known."""
    state = state if isinstance(state, dict) else {}
    session, player = state.get("session") or {}, state.get("player") or {}
    if not session.get("race") or session.get("finished") or player.get("finished"):
        return None
    most, done = player.get("race_laps_most"), player.get("laps_done")
    if not isinstance(most, int) or isinstance(most, bool) or not isinstance(done, int) or isinstance(done, bool):
        return None
    return max(0, most - done)


def end_quiet(state: dict | None) -> bool:
    """The quiet end of a race: within its last END_LAPS laps, surely (end_laps)."""
    n = end_laps(state)
    return n is not None and n <= END_LAPS


def end_rivals(rivals: dict | None) -> dict:
    """The cars either side for a gap call in the last laps of a race: a side more than END_GAP_S
    away left out (both: no gap call at all)."""
    out = {}
    for side, r in (rivals or {}).items():
        gap = r.get("gap_s") if isinstance(r, dict) else None
        if side in ("ahead", "behind") and isinstance(gap, (int, float)) and gap > END_GAP_S:
            continue
        out[side] = r
    return out


class RadioCall(str):
    """One radio call: its words, its level (voice.INFO or voice.TRAFFIC), how long it may wait in
    the voice's queue, and its tag (a newer call with the same tag replaces a waiting one); for the
    radio log, its number (`cid`), when its figures were read (`worded_at`, time.time()) and the
    figures themselves."""
    urgent = False

    def __new__(cls, text: str, priority: int = INFO, stale_s: float = INFO_STALE_S, tag: str | None = None,
                cid: int | None = None, worded_at: float | None = None, figures: dict | None = None):
        call = super().__new__(cls, text)
        call.priority, call.stale_s, call.tag = priority, stale_s, tag
        call.cid, call.worded_at, call.figures = cid, worded_at, figures
        return call


class _Held:
    """A call waiting for its moment (Radio._held). `build(ctx)` words it and gives (words,
    figures): with ctx None from the figures it was made from (the facts of the moment), else from
    the live figures of this update (Radio._ctx) -- run again as it is said, so the gaps, the tread
    and the temperatures are the ones of that moment. No words: no longer true or worth saying, and
    the call is dropped. h[0] is its words as last built, h[1] when it was made, h[2] how long it
    may wait, h[3] its tag. Handed to the voice, it is kept (Radio._sent) until the voice has said it
    to the end; cut off or dropped there, it is held once more (`retries`, `lost_at`) with what
    handing it over counted as said undone (`said`: {state name: (before, after)})."""
    __slots__ = ("build", "made", "keep", "tag", "words", "figures", "first", "cid", "why",
                 "retries", "lost_at", "said", "sent_at", "fight_from")

    def __init__(self, build, made: float, keep: float, tag: str | None, words: str, figures: dict, cid: int):
        self.build, self.made, self.keep, self.tag = build, made, keep, tag
        self.words, self.figures, self.first, self.cid = words, figures, words, cid
        self.why: str | None = None          # why it waits, as last logged
        self.retries = 0                     # times held again after the voice lost it (RETRY_MAX at most)
        self.lost_at: float | None = None    # session time the voice lost it (None: never)
        self.said: dict | None = None        # what handing it over the first time counted as said
        self.sent_at: float | None = None    # session time it was last handed to the voice
        self.fight_from: float | None = None # a must-hear warning: when it first waited for a fight

    def __getitem__(self, i):
        return (self.words, self.made, self.keep, self.tag)[i]


def _four(x) -> list | None:
    """Four figures (one a tyre), or None."""
    if x and len(x) == 4 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in x):
        return list(x)
    return None


def _round_all(xs, nd: int = 1):
    return None if xs is None else [None if v is None else round(v, nd) for v in xs]


def _fixed(words: str, figures: dict):
    """A held call's words that do not change (a retirement): the same words whenever said."""
    return lambda ctx: (words, figures)


def _gap_figures(rivals: dict | None) -> dict:
    out = {}
    for side in ("ahead", "behind"):
        r = (rivals or {}).get(side)
        if r:
            out[side] = {"number": r.get("number"), "gap_s": r.get("gap_s"),
                         "closing_s_per_lap": r.get("closing_s_per_lap"), "stop_in_lap": r.get("stop_in_lap")}
    return out


# -- words ----------------------------------------------------------------------------------------

def lap_time_words(s: float) -> str:
    """1:49.3 (tenths, rounded half up; under a minute: 58.4)."""
    t = math.floor(s * 10 + 0.5) / 10
    m, sec = divmod(t, 60)
    return f"{int(m)}:{sec:04.1f}" if m else f"{sec:.1f}"


def delta_words(x: float) -> str:
    """3 tenths, 1 tenth, 1.2 seconds (x >= 0)."""
    t = math.floor(abs(x) * 10 + 0.5) / 10
    if t < 1.0:
        n = int(round(t * 10))
        return f"{n} tenth" + ("" if n == 1 else "s")
    return f"{t:.1f} seconds"


def gap_part(r: dict | None, side: str) -> str:
    """ "Gap ahead 2.4 seconds, gained 3 tenths." (the old gap call's words, and the change) for one side, or "" when it is not said (see the module notes).
    A lap with a stop in it has no change (engineer._update_rivals: "stop_in_lap"): "Gap ahead 32.4
    seconds, they boxed." for that car's stop, the gap alone for the player's: a stop is not pace."""
    if not r or r.get("in_pit") or r.get("gap_s") is None or (r.get("laps_apart") or 0) >= 1:
        return ""
    gap = math.floor(r["gap_s"] * 10 + 0.5) / 10
    if gap <= GAP_MIN_S:
        return ""
    words = f"Gap {side} {gap:.1f} seconds"
    closing = r.get("closing_s_per_lap")
    if r.get("stop_in_lap") == "rival":
        words += ", they boxed"
    elif closing is not None and not r.get("stop_in_lap"):
        gained = closing if side == "ahead" else -closing
        if math.floor(abs(gained) * 10 + 0.5) == 0:
            words += ", no change"
        else:
            words += f", {'gained' if gained > 0 else 'lost'} {delta_words(gained)}"
    return words + "."


def own_delta_words(lap_s: float, prev_s: float | None, best_before_s: float | None) -> str:
    """The lap against the one before: ", 4 tenths quicker", ", 2 tenths slower", ", the same"; and
    ", best lap" before it when it beats every clean lap before it this session. "" with nothing to
    compare (the first clean lap, or the lap before was not clean)."""
    words = ""
    if best_before_s is not None and lap_s < best_before_s:
        words += ", best lap"
    if prev_s is not None:
        d = lap_s - prev_s
        if math.floor(abs(d) * 10 + 0.5) == 0:
            words += ", the same"
        else:
            words += f", {delta_words(d)} {'quicker' if d < 0 else 'slower'}"
    return words


def average_words(recent: list[float]) -> str:
    """ "Last five average 1:49.8." (from three laps: "Last three average"); "" with fewer."""
    if len(recent) < 3:
        return ""
    n = min(AVG_LAPS, len(recent))
    label = "five" if n == 5 else {3: "three", 4: "four"}.get(n, str(n))
    return f"Last {label} average {lap_time_words(sum(recent[-n:]) / n)}."


LAP_VARIANTS = ("delta", "gaps", "average")


def lap_words(entry: dict, recent: list[float], rivals: dict | None, race: bool, gaps: bool,
              prev_s: float | None = None, best_before_s: float | None = None,
              variant: str | None = None, fastest_in_class: bool = False) -> str:
    """The call over the line (see the module notes). `variant`: "delta" (the lap against the one
    before: "Lap 1:49.3, 4 tenths quicker than last lap."), "gaps" ("Lap 1:49.3. Gap ahead 2.4
    seconds, gained 3 tenths. Gap behind ..."), "average" ("Lap 1:49.3. Last five average 1:49.8.");
    None: all of them in one call. ", best lap" goes with every one (", fastest lap in class" in its
    place with `fastest_in_class`: in a race, the lap beat every other class car's best lap). A
    variant with nothing to add gives the lap time alone."""
    clean = entry.get("clean")
    best = ", best lap" if clean and best_before_s is not None and entry["lap_time_s"] < best_before_s else ""
    if clean and fastest_in_class:
        best = ", fastest lap in class"
    time_words = f"Lap {lap_time_words(entry['lap_time_s'])}"
    if variant == "delta":
        own = own_delta_words(entry["lap_time_s"], prev_s, None) if clean else ""
        if own:
            own += " as last lap" if own == ", the same" else " than last lap"
        return f"{time_words}{best}{own}."
    if variant is None:
        own = own_delta_words(entry["lap_time_s"], prev_s, best_before_s) if clean else ""
        parts = [f"{time_words}{own}."]
    else:
        parts = [f"{time_words}{best}."]
    if variant in (None, "average"):
        parts.append(average_words(recent))
    if variant in (None, "gaps") and race and gaps:
        parts += [gap_part((rivals or {}).get("ahead"), "ahead"), gap_part((rivals or {}).get("behind"), "behind")]
    return " ".join(p for p in parts if p)


def lap_detail(entry: dict, recent: list[float], rivals: dict | None, race: bool, gaps: bool,
               prev_s: float | None, variant: str) -> str:
    """The rest of the lap call, said after the lap time when there is a moment: "4 tenths quicker
    than last lap." ("The same as last lap."), the gaps, or "Last five average 1:49.8."; "" when the
    variant has nothing to add."""
    if variant == "delta":
        own = own_delta_words(entry["lap_time_s"], prev_s, None) if entry.get("clean") else ""
        if not own:
            return ""
        own = own[2:]
        return own[0].upper() + own[1:] + (" as last lap." if own == "the same" else " than last lap.")
    if variant == "average":
        return average_words(recent)
    if variant == "gaps" and race and gaps:
        return " ".join(p for p in (gap_part((rivals or {}).get("ahead"), "ahead"),
                                    gap_part((rivals or {}).get("behind"), "behind")) if p)
    return ""


def tread_figure(t: float) -> int:
    """A tread said aloud: whole percent, but never rounded up to a step it is under (69.8: 69)."""
    v = round(t)
    return v - 1 if v in WEAR_STEPS and t < v else v


def wear_words(tread: list, worst: int | list, lost: float | None = None, advice: str | None = None) -> str:
    """ "Rear left tread down to 69 percent. Front left 82, front right 85, rear right 78." or, after
    a lap that took much more from one tyre than the others (a lock-up, a slide), "Rear left tread
    78 percent, lost 10 that lap. ..."

    `worst` is the tyre named first, or the tyres that went below a step, most worn first (the one
    with `lost` first). Another follows as "Rear right down to 79."; the tyres not named close the
    call, and `advice` (a tyre below TYRE_CHANGE_PCT: what the plan does about it) ends it."""
    named = list(worst) if isinstance(worst, (list, tuple)) else [worst]
    first = WHEELS[named[0]].capitalize()
    parts = [f"{first} tread {tread_figure(tread[named[0]])} percent, lost {lost:.0f} that lap." if lost is not None
             else f"{first} tread down to {tread_figure(tread[named[0]])} percent."]
    parts += [f"{WHEELS[i].capitalize()} down to {tread_figure(tread[i])}." for i in named[1:]]
    others = ", ".join(f"{WHEELS[i]} {tread_figure(tread[i])}" for i in range(4) if i not in named)
    if others:
        parts.append(f"{others[0].upper()}{others[1:]}.")
    if advice:
        parts.append(advice)
    return " ".join(parts)


def change_words(state: dict | None, wheel: int | None = None, tread: list | None = None) -> str:
    """What the plan does about a tyre (`wheel`, at `tread`) below TYRE_CHANGE_PCT: "New tyres at the
    stop on lap 31.", "The stop on lap 31 keeps these tyres.", "No stop planned: they should last to
    the finish, at about 31 percent left." (the tread left, as the game shows it) ... Only what the plan knows: with no wear rate yet (the stop's
    new_tyres None) it says to plan them."""
    state = state or {}
    ns = state.get("next_stop") or {}
    tyres = state.get("tyres") or {}
    take = ns.get("take")
    if take and take.get("lap") is not None:
        lap = take["lap"]
        if take.get("new_tyres") is True:
            return f"New tyres at the stop on lap {lap}."
        if take.get("new_tyres") is None:
            return f"Plan new tyres for the stop on lap {lap}."
        if tyres.get("sets_left") == 0:
            return f"No new set left for the stop on lap {lap}."
        return f"The stop on lap {lap} keeps these tyres."
    if ns.get("phase") == "done":
        if ns.get("tyre_risk"):
            return "They will not last to the finish: plan a stop for tyres."
        if ns.get("tyre_risk") is None:
            return "No stop planned."
        # Where that tyre ends: its own wear a lap over the laps left.
        rates = tyres.get("wear_per_lap") or []
        laps = (state.get("player") or {}).get("laps_to_finish")
        end = None
        if wheel is not None and tread and wheel < len(rates) and rates[wheel] and laps is not None:
            end = tread[wheel] - rates[wheel] * laps
        return ("No stop planned: they should last to the finish" +
                (f", at about {max(0, round(end))} percent left." if end is not None else "."))
    return "Change them at the next stop."


def _whole(x: float) -> int:
    """Rounded to a whole number, halves up (8.5: 9)."""
    return int(math.floor(x + 0.5))


def incident_noun(inc: dict | None) -> str:
    """ "the spin", "the contact", "the hit", "the damage"; "the incident" when the kind is not
    known, or on iRacing a hit seen only from its incident points (no tread measured)."""
    kind = (inc or {}).get("kind")
    if (inc or {}).get("lost_pct") is None and kind not in ("spin", "contact"):
        return "the incident"
    return INCIDENT_NOUN.get(kind, "the incident")


def damage_head(inc: dict | None) -> str:
    """ "Body damage, 1 point." for a hit of kind "damage" (hits.py: the damage level rose with no
    impact recorded and no tread lost); "Body damage." when the rise is not known."""
    before, after = (inc or {}).get("damage_before"), (inc or {}).get("damage_after")
    rise = after - (before or 0) if isinstance(after, int) and isinstance(before or 0, int) else 0
    return f"Body damage, {rise} point{'' if rise == 1 else 's'}." if rise > 0 else "Body damage."


def repair_words(damage: dict | None) -> str:
    """ "Repair adds 24 seconds." (the game's figure) or "Repair adds about 25 seconds." (the app's
    estimate from the damage); "" when the repair adds under a second (none, or set not to repair)."""
    secs = (damage or {}).get("repair_s") or 0.0
    if secs < 1.0:
        return ""
    n = _whole(secs)
    about = "about " if damage.get("repair_from") == "estimate" else ""
    return f"Repair adds {about}{n} second{'' if n == 1 else 's'}."


def incident_words(inc: dict, tread: list | None = None, damage: dict | None = None, plans: bool = False,
                   claude: str | None = None, advice: str | None = None) -> str:
    """The incident call (see the module notes). `tread`: each tyre's tread now (else the tread
    when the incident settled); `damage`: state["damage"]; `plans`: there are plans to re-estimate;
    `claude`: "checking" (the Claude link is asking about them), "checked" (it has answered) or
    None (no Claude link); `advice`: what the plan does about a tyre now below TYRE_CHANGE_PCT."""
    lost = inc.get("lost_pct")
    kind = inc.get("kind")
    if lost is None:
        # iRacing: the tread is measured only in the pit stall, so no loss is claimed.
        parts = [INCIDENT_HEAD["spin"] if kind == "spin" else INCIDENT_HEAD["contact"] if kind == "contact"
                 else "Incident.", "Tyre wear is measured at the stop."]
    else:
        parts = [damage_head(inc) if kind == "damage" else INCIDENT_HEAD.get(kind, "Incident.")]
        now = tread if tread and len(tread) == 4 and all(t is not None for t in tread) else inc.get("after_pct")
        if now and (len(now) != 4 or any(t is None for t in now)):
            now = None
        hit = sorted((i for i in range(4) if lost[i] is not None and lost[i] >= INCIDENT_NAME_PCT),
                     key=lambda i: -lost[i])
        if hit:
            for j, i in enumerate(hit):
                figure = f", now {tread_figure(now[i])}" if now else ""
                parts.append(f"{WHEELS[i].capitalize()} lost {_whole(lost[i])}{' percent' if j == 0 else ''}{figure}.")
            if now:
                others = ", ".join(f"{WHEELS[i]} {tread_figure(now[i])}" for i in range(4) if i not in hit)
                if others:
                    parts.append(f"{others[0].upper()}{others[1:]}.")
        if advice:
            parts.append(advice)
    parts.append(repair_words(damage))
    if plans:
        parts.append({"checking": "Plans re-estimated, Claude is checking them.",
                      "checked": "Plans re-estimated, Claude has re-checked them."}.get(claude, "Plans re-estimated."))
    return " ".join(p for p in parts if p)


def _steps_under(tread: list) -> set:
    """(tyre, step) for each step (WEAR_STEPS: 80, 70, 60, 50, 45, 40 ...) each tyre is under."""
    return {(i, s) for i, t in enumerate(tread) for s in WEAR_STEPS if t < s}


def limits_from(cls: str | None, cat: str | None) -> str:
    """Where the temperature lines come from: "class" (GT3, GTE, LMP2, Hypercar), "compound" (another
    class on wets or inters) or "usual" (another class on dry tyres: the same lines as the four)."""
    if (cls or "").strip().lower() in TEMP_LIMIT_CLASSES:
        return "class"
    return "compound" if cat in COMPOUND_LIMITS else "usual"


def temp_limits(cls: str | None, cat: str | None) -> tuple[float, float, float]:
    """(cold under, hot from, very hot from), C, for the player's class and the kind of tyre: TEMP_LIMITS
    for GT3, GTE, LMP2 and Hypercar whatever the tyre (as CrewChief), and for any other class too
    unless it is on wets or inters (COMPOUND_LIMITS)."""
    return COMPOUND_LIMITS[cat] if limits_from(cls, cat) == "compound" else TEMP_LIMITS


def tyre_state(temps: list | None, cls: str | None, cat: str | None) -> list[str] | None:
    """Each tyre "cold", "ok", "hot" or "cooking" (very hot) against the lines of temp_limits (None
    with no temperatures). The figures given should be each tyre's peak over the lap (Radio)."""
    if not temps:
        return None
    cold, hot, cooking = temp_limits(cls, cat)
    return ["cold" if t < cold else "cooking" if t >= cooking else "hot" if t >= hot else "ok" for t in temps]


def _pair(a, b, unit: str = "") -> str:
    return f"{a:.0f} and {b:.0f}{unit}"


def tyre_detail_words(tread: list | None, temps: list | None) -> str:
    """ "Tread: fronts 72 and 70, rears 80 and 78 percent. Temperatures: fronts 88 and 91, rears 85
    and 86." (either part alone when the game gives only that; "" with neither)."""
    parts = []
    if tread:
        t = [tread_figure(x) for x in tread]
        parts.append(f"Tread: fronts {_pair(t[0], t[1])}, rears {_pair(t[2], t[3], ' percent')}.")
    if temps:
        parts.append(f"Temperatures: fronts {_pair(temps[0], temps[1])}, rears {_pair(temps[2], temps[3])}.")
    return " ".join(parts)


def _odd_words(temps: list, states: list) -> list[str]:
    """ "Front right hot, 97." for each tyre not in the window: the word from its state (judged on
    the lap's peak), the figure the tyre's temperature now."""
    return [f"{WHEELS[i].capitalize()} {STATE_WORDS[s]}, {temps[i]:.0f}." for i, s in enumerate(states) if s != "ok"]


def tyre_report_words(tread: list | None, temps: list | None, cls: str | None, cat: str | None,
                      peak: list | None = None) -> str:
    """The tyre report (see the module notes); "" with nothing to report. The figures said are the
    temperatures now; cold or hot is judged on `peak` (each tyre's peak over the lap), else on them."""
    parts = [tyre_detail_words(tread, temps)]
    if temps:
        states = tyre_state(_four(peak) or temps, cls, cat)
        odd = _odd_words(temps, states)
        parts.append(" ".join(odd) if odd else "All in the window.")
    return ("Tyre report. " + " ".join(parts)) if parts[0] else ""


def stop_tyre_words(tread: list | None, temps: list | None, new: list | None, cls: str | None, cat: str | None,
                    oval: bool = False) -> str:
    """iRacing's tyres at the stop, as CrewChief gives them: the reading taken in the pit stall, said
    once after it (Radio._stop_tyres). "Tyres at the stop: front right 70, rear left 78 percent left.
    Temperatures all in the window." The worst front and the worst rear, as percent left; on an oval
    the two fronts, front right first, or their temperatures while both are still 95% or more left
    ("Tyres at the stop: front right 85, front left 80 degrees."). The temperatures of the tyres kept
    on, against the class's lines: "Front right hot, 97." for one out, else "Temperatures all in the
    window."; never a cold one on an oval (cold tyres are good there, as CrewChief has it). A tyre
    changed at the stop is new: "New tyres are cold. Take care." (never on an oval). "" with nothing."""
    tr, tp = _four(tread), _four(temps)
    new = (list(new or []) + [False] * 4)[:4]
    parts, temps_said = [], False
    if oval:
        if tp and not (new[0] or new[1]) and (tr is None or min(tr[0], tr[1]) >= OVAL_TEMPS_FROM_PCT):
            parts.append(f"Tyres at the stop: front right {tp[1]:.0f}, front left {tp[0]:.0f} degrees.")
            temps_said = True
        elif tr:
            parts.append(f"Tyres at the stop: front right {tread_figure(tr[1])}, front left {tread_figure(tr[0])} "
                         f"percent left.")
    elif tr:
        f, r = min((0, 1), key=lambda i: tr[i]), min((2, 3), key=lambda i: tr[i])
        parts.append(f"Tyres at the stop: {WHEELS[f]} {tread_figure(tr[f])}, {WHEELS[r]} {tread_figure(tr[r])} "
                     f"percent left.")
    if tp and not temps_said:
        states = stop_tyre_states(tp, new, cls, cat, oval)
        kept = [i for i in range(4) if not new[i]]
        odd = [f"{WHEELS[i].capitalize()} {STATE_WORDS[states[i]]}, {tp[i]:.0f}." for i in kept if states[i] != "ok"]
        if odd:
            parts.extend(odd)
        elif kept and not oval:
            parts.append("Temperatures all in the window.")
    if any(new) and not oval:
        parts.append("New tyres are cold. Take care.")
    return " ".join(parts)


def stop_tyre_states(temps: list, new: list | None, cls: str | None, cat: str | None, oval: bool = False) -> list:
    """Each tyre at the stop: "new" (changed there), else its state against the class's lines
    (tyre_state), "cold" read as "ok" on an oval."""
    new = (list(new or []) + [False] * 4)[:4]
    states = tyre_state(temps, cls, cat) or ["ok"] * 4
    return ["new" if n else "ok" if oval and st == "cold" else st for st, n in zip(states, new)]


def stop_tyre_state(stall: dict | None, cls: str | None, cat: str | None, oval: bool = False) -> dict | None:
    """state["radio"]["tyres_stop"]: iRacing's pit stall reading for the screens, None with none."""
    if not stall:
        return None
    tp = _four(stall.get("temps_c"))
    if tp is None and _four(stall.get("tread_pct")) is None:
        return None
    lim = temp_limits(cls, cat)
    return {"temps_c": _round_all(tp), "states": None if tp is None else stop_tyre_states(tp, stall.get("new"), cls, cat, oval),
            "tread_pct": _round_all(stall.get("tread_pct")), "new": list(stall.get("new") or [False] * 4),
            "age_s": stall.get("age_s"), "in_stall": bool(stall.get("in_stall")), "oval": oval,
            "window_c": [lim[0], lim[1]], "cooking_c": lim[2]}


def temp_warning_words(temps: list, states: list) -> str:
    """The tyre temperature warning: "Tyre temperatures. Front right hot, 97." ("" when all are in
    the window)."""
    odd = _odd_words(temps, states)
    return ("Tyre temperatures. " + " ".join(odd)) if odd else ""


def cold_words(temps: list, states: list) -> str:
    coldest = min((i for i, s in enumerate(states) if s == "cold"), key=lambda i: temps[i])
    return f"Tyres are cold. {WHEELS[coldest].capitalize()} {temps[coldest]:.0f} degrees. Take care."


def _signed(x: float) -> str:
    n = int(math.floor(abs(x) + 0.5))
    return "unchanged" if n == 0 else f"{'up' if x > 0 else 'down'} {n}"


def temp_change_words(track: float, track_was: float, air: float | None, air_was: float | None) -> str:
    """ "Track temperature down 6 degrees, now 24. Air 18, down 3." """
    d = track - track_was
    words = f"Track temperature {'up' if d > 0 else 'down'} {abs(d):.0f} degrees, now {track:.0f}."
    if air is not None and air_was is not None:
        words += f" Air {air:.0f}, {_signed(air - air_was)}."
    return words


def temp_report_words(track: float | None, air: float | None, track0: float | None, air0: float | None) -> str:
    if track is None and air is None:
        return "No temperatures from the game."
    now = " ".join(p for p in (f"Track {track:.0f} degrees." if track is not None else "",
                               f"Air {air:.0f}." if air is not None else "") if p)
    since = [f"track {_signed(track - track0)}" if track is not None and track0 is not None else "",
             f"air {_signed(air - air0)}" if air is not None and air0 is not None else ""]
    since = [s for s in since if s]
    return now + (f" Since the start: {', '.join(since)}." if since else "")


def place_words(place: int, multi: bool) -> str:
    return f"P{place}" + (" in class" if multi else "")


def out_words(number: str, reason: str | None, place: int | None, multi: bool) -> str:
    head = f"Car #{number} disqualified" if reason == "dq" else f"Car #{number} is out"
    return head + (f", from {place_words(place, multi)}." if place else ".")


def _median(xs):
    return statistics.median(xs) if xs else None


def ahead_pace_diff(mine: list[dict], theirs: list[dict]) -> float | None:
    """The player's median lap over the stint minus the car ahead's, over the laps both have (at
    most PACE_LAPS, at least 3); None with fewer."""
    n = min(len(mine), len(theirs or []), PACE_LAPS)
    if n < 3:
        return None
    return _median([x["lap_time_s"] for x in mine[-n:]]) - _median([x["lap_time_s"] for x in theirs[-n:]])


def ahead_pace_words(mine: list[dict], theirs: list[dict], ahead_number: str | None, even: bool = False) -> str:
    """The stint pace against the car ahead in the class: "Car #7 ahead is 4 tenths a lap quicker this
    stint, most in sector 2, 3 tenths." or "You are 3 tenths a lap quicker than car #7 ahead this
    stint."; "" under PACE_SAY_S (with `even`, the pace key: "Car #7 ahead, same pace this stint.")
    or with fewer than 3 laps each."""
    if not theirs or ahead_number is None:
        return ""
    diff = ahead_pace_diff(mine, theirs)
    if diff is None:
        return ""
    if abs(diff) < PACE_SAY_S:
        return f"Car #{ahead_number} ahead, same pace this stint." if even else ""
    n = min(len(mine), len(theirs), PACE_LAPS)
    where = ""
    ms = [x["sectors_s"] for x in mine[-n:] if x.get("sectors_s")]
    ts = [x["sectors_s"] for x in theirs[-n:] if x.get("sectors_s")]
    if len(ms) >= 3 and len(ts) >= 3 and diff > 0:
        per = [_median([s[k] for s in ms]) - _median([s[k] for s in ts]) for k in range(3)]
        k = max(range(3), key=lambda j: per[j])
        if per[k] >= 0.05:
            where = f", most in sector {k + 1}, {delta_words(per[k])}"
    if diff > 0:
        return f"Car #{ahead_number} ahead is {delta_words(diff)} a lap quicker this stint{where}."
    return f"You are {delta_words(diff)} a lap quicker than car #{ahead_number} ahead this stint."


def pace_words(mine: list[dict], theirs: list[dict], ahead_number: str | None) -> str:
    """The stint pace call; "" with nothing worth saying. `mine` / `theirs`: recent clean laps as
    {"lap_time_s", "sectors_s"}."""
    parts = [ahead_pace_words(mine, theirs, ahead_number)]
    secs = [x["sectors_s"] for x in mine[-PACE_LAPS:] if x.get("sectors_s")]
    if len(secs) >= PACE_MIN_LAPS:
        worst = None
        for k in range(3):
            vals = [s[k] for s in secs]
            sd, mean = statistics.pstdev(vals), statistics.fmean(vals)
            if sd >= max(SPREAD_SAY_S, SPREAD_SAY_FRAC * mean) and (worst is None or sd > worst[1]):
                worst = (k, sd, min(vals), mean)
        if worst:
            k, sd, best, mean = worst
            parts.append(f"Sector {k + 1} is inconsistent, {delta_words(sd * 2)} between laps. "
                         f"Best {best:.1f}, average {mean:.1f}.")
    return " ".join(p for p in parts if p)


# -- the pace, sector and consistency keys ---------------------------------------------------------
# Worked out at the press from the lap log as it is then (keys.py "pace", "sectors", "consistency";
# server.py says them). A clean lap: not through the pits (in-lap, out-lap), not under a full-course
# yellow, not the session's opening lap (the lap log's "clean"), and not one the game called invalid.

KEY_WINDOW = 12            # the laps looked back over for the last five clean ones (as the lap call's average)
_COUNT = {3: "three", 4: "four", 5: "five"}


def key_clean(e: dict) -> bool:
    """A lap the keys count: clean, not through the pits, not invalid, with a time."""
    return bool(e.get("clean") and not e.get("pitted") and not e.get("invalid") and e.get("lap_time_s"))


def _three(xs) -> list | None:
    if xs and len(xs) == 3 and all(isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 for v in xs):
        return list(xs)
    return None


def _recent_clean(lap_log: list[dict]) -> list[dict]:
    """The last five clean laps among the last KEY_WINDOW laps."""
    return [e for e in lap_log[-KEY_WINDOW:] if key_clean(e)][-AVG_LAPS:]


def _off_words(diff: float) -> str:
    """How far a sector was off the best: "4 hundredths", "2 tenths", "1.1 seconds"."""
    n = math.floor(diff * 100 + 0.5)
    if n < 10:
        n = max(n, 1)
        return f"{n} hundredth" + ("" if n == 1 else "s")
    return delta_words(diff)


def pace_report(lap_log: list[dict], *, stint_from: int = 0, ahead: dict | None = None,
                ahead_laps: list[dict] | None = None, race: bool = False, in_pit: bool = False,
                class_pace: dict | None = None) -> tuple[str, dict]:
    """The pace key: "Last lap 1:49.3. Last five average 1:49.8. Best 1:48.9. Car #12 ahead is 3
    tenths a lap quicker this stint." The last lap (", best lap" when it beat every clean lap before
    it, from the second; ", through the pits", ", invalid" or ", not counted" when it is not a clean
    one), the average of the last five clean laps (from three), the best clean lap this session
    (left out when it is the last lap), and in a race, out of the pit lane, the stint against the
    car one place ahead in the class (from 3 clean laps each: ahead_pace_words), and the class pace
    (`class_pace`, the engineer's state["class_pace"]: "Class pace: you're 0.3 off the fastest.",
    racepace.class_pace_words). "No lap time yet." before the first lap. Returns (words, figures for
    the radio log)."""
    if not lap_log:
        return "No lap time yet.", {"laps": 0}
    last = lap_log[-1]
    clean = [e for e in lap_log if key_clean(e)]
    figs: dict = {"lap": last.get("lap"), "lap_time_s": last.get("lap_time_s"), "clean": key_clean(last)}
    parts = []
    if last.get("lap_time_s"):
        note = ""
        if key_clean(last):
            earlier = [e["lap_time_s"] for e in clean if e is not last]
            if earlier and last["lap_time_s"] < min(earlier):
                note = ", best lap"
        elif last.get("pitted"):
            note = ", through the pits"
        elif last.get("invalid"):
            note = ", invalid"
        else:
            note = ", not counted"
        parts.append(f"Last lap {lap_time_words(last['lap_time_s'])}{note}.")
    else:
        parts.append("Last lap time not known.")
    recent = [e["lap_time_s"] for e in _recent_clean(lap_log)]
    avg = average_words(recent)
    if avg:
        parts.append(avg)
        figs["average_s"], figs["average_laps"] = round(sum(recent) / len(recent), 3), len(recent)
    if clean:
        best = min(clean, key=lambda e: e["lap_time_s"])
        figs["best_s"] = best["lap_time_s"]
        if best is not last:
            parts.append(f"Best {lap_time_words(best['lap_time_s'])}.")
    if race and not in_pit and ahead is not None:
        mine = [e for e in clean if (e.get("lap") or 0) >= stint_from]
        words = ahead_pace_words(mine, ahead_laps or [], ahead.get("number"), even=True)
        diff = ahead_pace_diff(mine, ahead_laps or [])
        figs["ahead"] = {"number": ahead.get("number"), "diff_s": None if diff is None else round(diff, 3)}
        if words:
            parts.append(words)
    if race and class_pace:
        words = racepace.class_pace_words(class_pace)
        if words:
            parts.append(words)
            figs["class_pace"] = {"off_s": class_pace.get("off_s"), "fastest": class_pace.get("fastest_number")}
    return " ".join(parts), figs


def sectors_report(lap_log: list[dict]) -> tuple[str, dict]:
    """The sector key: the last lap's three sectors against your best of each over the clean laps this
    session, and the ideal lap (those bests added up): "Last lap sector 1 31.4, 2 tenths off best.
    Sector 2 38.1, best. Sector 3 39.8, 1 tenth off. Ideal lap 1:48.7." Only a lap just done is said:
    the last lap, or when that one was not clean (a pit lap, an invalid lap) the one before, named
    ("Lap 37 sector 1 ..."); never an older one. The bests are the clean laps' only (the lap log is the
    whole session), not the session's fastest-sector bests (sectors.SectorBests), which also take the
    sectors of laps the keys do not count. "No sector times yet." before the first lap; "Sector times
    not known." when the game gives none; "Sector times not known for the last lap." when that lap has
    none; "No clean lap yet."; "No clean lap since lap 37." when neither of the last two laps was."""
    if not lap_log:
        return "No sector times yet.", {"laps": 0}
    if not any(_three(e.get("sectors_s")) for e in lap_log):
        return "Sector times not known.", {"sectors": None}
    clean = [e for e in lap_log if key_clean(e)]
    if not clean:
        return "No clean lap yet.", {"sectors": None}
    lap = clean[-1]
    n = lap.get("lap")
    last = lap is lap_log[-1]
    if not last and not (len(lap_log) >= 2 and lap is lap_log[-2]):
        # Neither of the last two laps was clean (a stop, a yellow): an older lap's sectors are not said.
        words = f"No clean lap since lap {n}." if n is not None else "No clean lap in the last two."
        return words, {"sectors": None, "lap": n}
    secs = _three(lap.get("sectors_s"))
    if not secs:
        words = "Sector times not known for the last lap." if last or n is None else f"Sector times not known for lap {n}."
        return words, {"sectors": None, "lap": n}
    timed = [s for s in (_three(e.get("sectors_s")) for e in clean) if s]
    best = [min(s[k] for s in timed) for k in range(3)]
    head = "Last lap" if last else (f"Lap {n}" if n is not None else "Last clean lap")
    parts, said_best = [], False
    for k, (t, b) in enumerate(zip(secs, best)):
        lead = f"{head} sector {k + 1}" if k == 0 else f"Sector {k + 1}"
        diff = t - b
        if diff <= 0.0005:
            rel = "best"
        else:
            rel = f"{_off_words(diff)} off" + ("" if said_best else " best")
            said_best = True
        parts.append(f"{lead} {lap_time_words(t)}, {rel}.")
    ideal = sum(best)
    parts.append(f"Ideal lap {lap_time_words(ideal)}.")
    return " ".join(parts), {"lap": n, "sectors_s": secs, "best_s": [round(b, 3) for b in best],
                             "ideal_s": round(ideal, 3)}


def _spread_words(x: float) -> str:
    """A spread said aloud: "a tenth" (under one), "4 tenths", "1 second", "1.7 seconds"."""
    t = math.floor(x * 10 + 0.5)
    if t == 0:
        return "a tenth"
    return "1 second" if t == 10 else delta_words(x)


def consistency_report(lap_log: list[dict]) -> tuple[str, dict]:
    """The consistency key, over the last five clean laps (from three): the spread of the lap times
    and of each sector, fastest to slowest, and the sector that varies most: "Last five laps within
    4 tenths. Sector 2 varies most, 3 tenths." ("Sectors all within a tenth." when none spreads a
    tenth, rounded; nothing about the sectors when the game gives none). A sector can spread more than
    the whole lap (one sector made up in another), so its spread is not said as "between laps".
    "Not enough clean laps yet." with fewer than three."""
    laps = _recent_clean(lap_log)
    if len(laps) < 3:
        return "Not enough clean laps yet.", {"laps": len(laps)}
    times = [e["lap_time_s"] for e in laps]
    spread = max(times) - min(times)
    parts = [f"Last {_COUNT[len(laps)]} laps within {_spread_words(spread)}."]
    figs: dict = {"laps": [e.get("lap") for e in laps], "spread_s": round(spread, 3)}
    secs = [s for s in (_three(e.get("sectors_s")) for e in laps) if s]
    if len(secs) >= 3:
        ranges = [max(s[k] for s in secs) - min(s[k] for s in secs) for k in range(3)]
        k = max(range(3), key=lambda j: ranges[j])
        figs["sector_spread_s"] = [round(r, 3) for r in ranges]
        if math.floor(ranges[k] * 10 + 0.5) == 0:
            parts.append("Sectors all within a tenth.")
        else:
            parts.append(f"Sector {k + 1} varies most, {_spread_words(ranges[k])}.")
            figs["sector"] = k + 1
    return " ".join(parts), figs


# -- the radio ------------------------------------------------------------------------------------

def speech_s(words: str) -> float:
    """About how long the voice takes to say `words`."""
    return len(words.split()) / WORDS_PER_S


class Straights:
    """Where the long straights are, learnt from the player's own laps: the lap in STRAIGHT_BINS
    pieces, each with where the car was (x, y) and its speed. A piece is straight when the car
    turns less than STRAIGHT_DEG over STRAIGHT_SPAN_M around it, at more than STRAIGHT_V_FRAC of
    its top speed; a run of them at least STRAIGHT_MIN_M long is a long straight. Without positions
    (iRacing before its map is recorded) the fast pieces are taken (90% of the top speed and up).
    Learnt again each time the line is crossed, once nine pieces in ten have been seen."""

    def __init__(self, bins: int = STRAIGHT_BINS):
        self.n = bins
        self.xy: list = [None] * bins
        self.v: list = [None] * bins
        self.runs: list[tuple[int, int]] = []   # (first piece, how many)
        self.longest_s = 0.0                    # the longest one, in seconds at the speeds learnt
        self.known = False                      # learnt at least once
        self.length: float | None = None
        self._last_bin: int | None = None

    def note(self, frac: float, x: float, y: float, speed_kph: float, length: float | None) -> None:
        if not (length and length > 0 and math.isfinite(frac)):
            return
        self.length = length
        b = int((frac % 1.0) * self.n) % self.n
        if math.isfinite(x) and math.isfinite(y) and (x or y):
            self.xy[b] = (x, y)
        if math.isfinite(speed_kph) and speed_kph > 5:
            v = self.v[b]
            self.v[b] = speed_kph if v is None else 0.7 * v + 0.3 * speed_kph
        if self._last_bin is not None and b < self._last_bin - self.n // 2:
            self.learn()                                 # over the line
        self._last_bin = b

    def _heading(self, a: int, b: int) -> float | None:
        p, q = self.xy[a % self.n], self.xy[b % self.n]
        if p is None or q is None or math.hypot(q[0] - p[0], q[1] - p[1]) < 1.0:
            return None
        return math.degrees(math.atan2(q[1] - p[1], q[0] - p[0]))

    def learn(self) -> None:
        n = self.n
        if not self.length or sum(v is not None for v in self.v) < 0.9 * n:
            return
        bin_m = self.length / n
        top = max(v for v in self.v if v is not None)
        have_xy = sum(p is not None for p in self.xy) >= 0.9 * n
        k = max(1, int(round(STRAIGHT_SPAN_M / 2 / bin_m)))
        straight = []
        for i in range(n):
            v = self.v[i]
            if v is None:
                straight.append(False)
            elif have_xy:
                h1, h2 = self._heading(i - k, i), self._heading(i, i + k)
                turn = None if h1 is None or h2 is None else abs((h2 - h1 + 180.0) % 360.0 - 180.0)
                straight.append(turn is not None and turn < STRAIGHT_DEG and v >= STRAIGHT_V_FRAC * top)
            else:
                straight.append(v >= 0.9 * top)
        need = math.ceil(STRAIGHT_MIN_M / bin_m)
        if all(straight):
            self.runs = [(0, n)]
        else:
            start = next(i for i in range(n) if not straight[i])     # runs counted from a bend
            runs, i = [], 0
            while i < n:
                j = (start + i) % n
                if straight[j]:
                    m = 0
                    while m < n - i and straight[(j + m) % n]:
                        m += 1
                    if m >= need:
                        runs.append((j, m))
                    i += m
                else:
                    i += 1
            self.runs = runs
        # How long the longest takes at the speeds learnt: no call needs more room than it can give.
        self.longest_s = max((sum(bin_m / max(self.v[(f + j) % n] / 3.6, 1.0) for j in range(c))
                              for f, c in self.runs), default=0.0)
        self.known = True

    def useful(self) -> bool:
        """Whether to wait for a straight: they are known and there is at least one."""
        return self.known and bool(self.runs)

    def room_s(self, frac: float, speed_kph: float) -> float | None:
        """Seconds of long straight left ahead of the car at `frac` (None: not on one)."""
        if not self.runs or not self.length or not math.isfinite(frac):
            return None
        b = int((frac % 1.0) * self.n) % self.n
        for first, count in self.runs:
            into = (b - first) % self.n
            if into < count:
                left_m = (count - into) * self.length / self.n
                return left_m / max(speed_kph / 3.6, 15.0) if math.isfinite(speed_kph) else None
        return None


class _Near:
    """A car near the player on the road."""

    def __init__(self):
        self.alongside = False
        self.side_before = 0        # +1 ahead, -1 behind: where it was when it came alongside
        self.follow_s = 0.0         # how long the player has followed it (same class, close behind)
        self.follow_last = None     # session time last followed
        self.place_before = None    # the player's place when it came alongside from ahead
        self.last_d = None          # metres ahead (+) or behind (-) at the last update


class Radio:
    def __init__(self, lap_calls: bool = True, gap_calls: bool = True, tyre_calls: bool = True,
                 temp_calls: bool = True, out_calls: bool = True, pace_calls: bool = True,
                 close_calls: bool = True, log: RadioLog | None = None, limits_calls: bool = True):
        self.lap_calls, self.gap_calls, self.tyre_calls = lap_calls, gap_calls, tyre_calls
        self.limits_calls = limits_calls      # the track limits call (Le Mans Ultimate)
        self.temp_calls, self.out_calls, self.pace_calls, self.close_calls = temp_calls, out_calls, pace_calls, close_calls
        # The radio log (radiolog.py): each call's number, what it was made from, why it waits.
        self.log = log if log is not None else RadioLog()
        self.calls: list[RadioCall] = []
        self._held: list[_Held] = []          # info waiting for its moment (see _Held)
        self._ctx: dict | None = None         # the live figures of this update, for the held calls' words
        self._released: tuple | None = None   # (held call, its RadioCall, what saying it changed): this update's
        # The calls handed to the voice and not yet said to the end (call number -> _Held), and what
        # the voice has reported on them since the last update (voice_event: dealt with in update()).
        self._sent: dict[int, _Held] = {}
        self._news: deque = deque()
        self._near: dict[int, _Near] = {}
        self._busy_until = -1.0
        self._last_t: float | None = None
        self._last_clear = -1e9
        self._overtake: dict | None = None    # a pass waiting for the place to come: {"by", "place", "number"}
        self._log_len = 0
        self._was_in_pit: bool | None = None
        self._stint_start_lap = 0             # the first lap of the stint (the out-lap)
        self._cold_watch = False
        self._said_window = False
        self._temps0: tuple | None = None     # (track, air) when first seen
        self._temps_said: tuple | None = None   # (track, air) as last said (or first seen)
        self._said_cold = False
        # Each tyre's peak temperature over the lap being driven (reset at the line and in the pit lane:
        # None there), the lap it is of, and the last lap's as it ended ((lap, peak), for the warning).
        self._peak: list | None = None
        self._peak_lap: int | None = None
        self._done_peak: tuple | None = None
        self._temp_warned: tuple | None = None   # the tyre states the last temperature warning (or report) said
        # iRacing's pit stall tyre reading (extra "tyre_stall"): the last one seen (its seq), and whether
        # any update has been seen yet (one there as the radio starts is not news).
        self._stall_seq = None
        self._stall_seen = False
        # The brakes over each lap (brakes.py), the last lap judged ({"lap", "peak_c", "states"}), and the
        # brake states the last brake warning said.
        self._brakes = brakesmod.BrakeLap()
        self._brake_lap: dict | None = None
        self._brake_warned: tuple | None = None
        self._race_t0: float | None = None    # race time first seen (retirements: a car leaving counts after a minute)
        self._pace: dict | None = None
        self._last_lap: dict | None = None
        self._seen: dict[int, dict] = {}      # car id -> {"number", "cls", "last", "place"} (race retirements)
        self._out: list[dict] = []
        # Every car's pace laps ({"lap", "lap_time_s", "sectors_s"}) for the stint pace against the car
        # ahead, by the engineer's rule for another car's laps (rivallaps.py).
        self.rival_laps = RivalLaps()
        self._pace_said_lap = None
        self._class_said: tuple | None = None  # (lap, words) the class pace was last said with the lap call
        # The gap to the class cars either side over a sliding window (racepace.GapTrend), the trend
        # last said each side ((car number, way, when)), when the lap call last said the gaps, the
        # driver's lap for the rate a lap, and the trend as shown (state["radio"]["trend"]).
        self._trend = racepace.GapTrend()
        self._trend_said: dict = {}
        self._gaps_said_at = -1e9
        self._lap_s: float | None = None
        self._trend_state: dict = {}
        self._cycle_made: set = set()          # the pit cycle results held (pitcycle.py): each said once
        self._endgap_made: set = set()         # the catch-or-defend calls held (endgap.py): one a race
        self._straights = Straights()
        self._quiet_until = -1e9               # no info call before this (one at a time, spaced)
        self._lap_variant = 0                  # which lap call is next (LAP_VARIANTS, in turn)
        self._overtake_said = -1e9             # when "Nice move" was last said...
        self._place_said: tuple | None = None  # ... and (place, when) it said
        self._early = False                    # a race's opening laps: no pass calls
        self._race = False
        self._pack = 0                         # cars within PACK_S on the road
        self._nearest_s = None                 # seconds to the nearest car on the road (None: none)
        self._wear_said: set = set()           # the (tyre, step) said on these tyres...
        self._wear_pending: set = set()        # ... and the ones in the wear call waiting to be said
        self._report_steps: set = set()        # ... or in the tyre report waiting (it says them)
        self._tread_before: tuple | None = None   # (lap, through the pits, tread) at the last line
        self._report_due = False               # the tyre report is due (said: no longer)
        self._drops: list = []                 # each tyre's tread lost a lap, laps back to back
        self._hit_laps: set = set()            # laps a hit was open on: no "lost N that lap" for them
        self._incident_done = 0                # the last incident (n) said, or dropped unsaid
        self._incident_pending: int | None = None   # the incident whose call waits to be said...
        self._incident_steps: set = set()      # ... and the wear steps it says
        # The track limits as last known: ((steps a point, steps a penalty), steps), or None (none yet).
        self._limits_seen: tuple | None = None
        self._end = False                      # the quiet end of a race (end_quiet): the last laps
        self.last_report: dict = {}
        self.state: dict = {"busy": False}

    # -- the reports the keys ask for -------------------------------------------------------------
    def report(self, what: str) -> str:
        r = self.last_report
        if what == "tyres":
            words = tyre_report_words(r.get("tread"), r.get("temps"), r.get("cls"), r.get("cat"), r.get("peak"))
            st = r.get("stall") if not r.get("temps") else None
            if st and _four(st.get("temps_c")):
                # iRacing: no live temperatures, the pit stall reading (while it is shown) with its age.
                states = stop_tyre_states(st["temps_c"], st.get("new"), r.get("cls"), r.get("cat"), r.get("oval"))
                temps = " ".join(f"{WHEELS[i].capitalize()} " + ("new." if x == "new" else
                                 f"{st['temps_c'][i]:.0f}{'' if x == 'ok' else ' ' + STATE_WORDS[x]}.")
                                 for i, x in enumerate(states))
                when = "now" if st.get("in_stall") else f"{st.get('age_s') or 0:.0f} seconds ago"
                words = " ".join(w for w in (words or "Tyre report.", f"Temperatures at the stop, {when}: {temps}") if w)
            return words or "No tyre data yet."
        if what == "temps":
            t0 = self._temps0 or (None, None)
            return temp_report_words(r.get("track"), r.get("air"), t0[0], t0[1])
        return ""

    def lap_report(self, what: str, state: dict, lap_log: list[dict]) -> tuple[str, dict]:
        """The pace, sector and consistency keys (keys.py "pace", "sectors", "consistency"), worked out
        now from the lap log and the state of the latest update: (words, figures). The car ahead only
        in a race (state["session"]["race"]) and out of the pit lane (state["player"]["in_pit"])."""
        if what == "sectors":
            return sectors_report(lap_log)
        if what == "consistency":
            return consistency_report(lap_log)
        if what == "limits":                   # the track limits as the latest update has them
            return limitsmod.key_words(state.get("track_limits"))
        player = state.get("player") or {}
        ahead = self._car_ahead(state)
        return pace_report(lap_log, stint_from=self._stint_start_lap, ahead=ahead,
                           ahead_laps=self.rival_laps.laps(ahead["id"]) if ahead else [],
                           race=bool((state.get("session") or {}).get("race")), in_pit=bool(player.get("in_pit")),
                           class_pace=state.get("class_pace"))

    # -- every update -----------------------------------------------------------------------------
    def update(self, snap, state: dict, lap_log: list[dict], voice_free: bool = True,
               hold_why: str | None = None) -> dict:
        """`voice_free`: the voice has nothing being said and nothing waiting (Speaker.free()); a
        held call is handed over only then, so it is said at once with the figures it was worded
        from. `hold_why`: the routine calls wait for this now (bernie.QUIET_WHY: Ask Bernie works its
        plan out); a held call of SAFETY_TAGS still goes. The calls said as they are made (the lap
        time, "Clear.", the cold tyres) are made as ever: the server holds the lap time."""
        self.calls = []
        self._released = None
        now = snap.elapsed_s
        if self._last_t is not None and now < self._last_t - CLOCK_BACK_S:
            # The clock went back as far as the sources call a restart. The laps already in the log
            # stay unsaid (a new session gets a new Radio anyway, with a new log).
            log_len = len(lap_log)
            for h in self._held:
                self._dropped(h, "the session restarted")
            self.__init__(self.lap_calls, self.gap_calls, self.tyre_calls, self.temp_calls, self.out_calls,
                          self.pace_calls, self.close_calls, self.log, limits_calls=self.limits_calls)
            self._log_len = log_len
        if self._last_t is None:
            self._log_len = len(lap_log)       # laps done before the radio started: not news
        # What the voice made of the calls handed to it: said to the end, or lost (held once more).
        self._heard(now)
        dt = 0.0 if self._last_t is None else max(0.0, min(1.0, now - self._last_t))
        self._last_t = now
        me = next((c for c in snap.cars if c.id == snap.player_id), None)
        player = state.get("player") or {}
        if me is None or not state.get("session"):
            return self.state
        extra = snap.extra or {}
        race = bool(state["session"].get("race"))
        over = bool(snap.finished or player.get("finished"))
        fcy = full_course_yellow(snap)         # never from the flag: Le Mans Ultimate has none (model.py)
        # The driver at the monitor or in the garage screen (Le Mans Ultimate's mInRealtime 0): no
        # driving call is made, and the held ones wait (the car is not being driven by anyone here).
        away = state["session"].get("in_car") is False
        quiet = over or bool(extra.get("no_racing")) or fcy or away
        multi = len({c.cls for c in snap.cars}) > 1
        place = player.get("class_place") if multi else player.get("place")
        # The quiet end of a race (end_quiet): in its last laps, surely so, the calls that no longer
        # matter are not made (END_DROP_TAGS), the lap call is the lap time and the gaps of END_GAP_S
        # or less, and the ones waiting are dropped (as it begins, and one the voice lost after).
        end = race and not over and end_quiet(state)
        if end and not self._end:
            self.log.event("quiet_end", None, laps_left=end_laps(state))
        if end:
            self._drop_tags(END_DROP_TAGS, END_WHY)
            for h in [h for h in self._held if h.tag == "lap" and (h.figures or {}).get("variant") != "gaps"]:
                self._held.remove(h)
                self._dropped(h, END_WHY)
        self._end = end

        # Tyres, temperatures: what the reports read.
        temps = extra.get("tyre_temps_c")
        cls = me.cls
        cat = compound_category(snap.tyre_compound) if snap.tyre_compound else "dry"
        # Cold or hot is judged on each tyre's peak over the lap (as CrewChief): kept from the line,
        # or from the pit exit, never in the pit lane (there, the temperatures as they are); over the
        # first half of a lap with the lap before's peak (_lap_peak).
        peak = self._lap_peak(_four(temps), me.laps + 1, bool(me.in_pit), me.lap_frac)
        # The brakes over the lap being driven (brakes.py): judged whole at the line, never in the pit lane,
        # and only a lap the player drove live all the way (not at the monitor, not the AI's: model.not_driven).
        brake_temps = brakesmod.four(extra.get("brake_temps_c"))
        self._brakes.note(brake_temps, me.laps + 1, bool(me.in_pit), me.speed_kph, now, cls,
                          live=not away and not_driven(snap) is None)
        tread = (state.get("tyres") or {}).get("tread_pct") or snap.tyre_tread_pct
        w = snap.weather
        track = getattr(w, "track_temp_c", None) if w is not None else None
        air = getattr(w, "air_temp_c", None) if w is not None else None
        # iRacing's tyres as measured in the pit stall (iracing_source.StallTyres): never live figures.
        stall = extra.get("tyre_stall") if isinstance(extra.get("tyre_stall"), dict) else None
        oval = bool(extra.get("oval"))
        self.last_report = {"tread": tread, "temps": temps, "peak": peak, "cls": cls, "cat": cat,
                            "track": track, "air": air, "stall": stall, "oval": oval}
        self._ctx = {"state": state, "tread": tread, "temps": temps, "peak": peak, "cls": cls, "cat": cat,
                     "track": track, "air": air, "stall": stall, "oval": oval}

        if not me.in_pit:
            self._straights.note(me.lap_frac, me.x, me.y, me.speed_kph, snap.track_length_m)
        self._early = race and me.laps + 1 < OVERTAKE_FROM_LAP
        self._race = race
        close = self._close(snap, me, now, dt, place, multi, quiet)

        # Out of the pits (or the garage), or first seen on track: a new stint.
        in_pit = bool(me.in_pit)
        if (self._was_in_pit or self._was_in_pit is None) and not in_pit:
            self._stint_start_lap = me.laps + 1
            self._cold_watch, self._said_window = True, False
            if self._was_in_pit:                 # out of the pits: the calls about the old stint go
                self._drop_tags(("wear", "tyre_report", "tyres", "tyre_temps", "incident", "brakes"), "out of the pits")
                self._report_steps = set()
                self._report_due = False         # (the window call says the tyres; the next report in 12)
                self._temp_warned = None
                self._brake_warned, self._brake_lap = None, None
        self._was_in_pit = in_pit
        states = tyre_state(peak, cls, cat)
        if self.tyre_calls and self._cold_watch and states and not in_pit and not over and not away and not end:
            if "cold" in states and not self._said_window and not self._said_cold:
                self._said_cold = True
                # A live temperature: said at once or not at all (LIVE_STALE_S).
                self._now_call(cold_words(temps, states), TRAFFIC, LIVE_STALE_S, "tyres",
                               {"temps_c": _round_all(temps)})
            elif all(st == "ok" for st in states):
                if self._said_cold:
                    self._hold(self._window_builder(tread, temps), now, TYRE_KEEP_S, "tyres")
                self._cold_watch, self._said_window, self._said_cold = False, True, False
            elif "cold" not in states and not self._said_cold:
                self._cold_watch = False       # none cold, one hot, nothing said: the report covers it
        if in_pit:
            self._said_cold = False
        self._stop_tyres(stall, me, in_pit, now, over, cls, cat, oval)

        # An incident (hits.py) still open: its laps are not judged for a slide at the line.
        inc = state.get("incident") if isinstance(state.get("incident"), dict) else None
        if inc is not None:
            if inc.get("open"):
                self._hit_laps.add(me.laps + 1)
            if inc.get("lap") is not None:
                self._hit_laps.add(inc["lap"])
        self._hit_laps = {k for k in self._hit_laps if k >= me.laps - 2}

        # Over the line.
        if len(lap_log) < self._log_len:
            self._log_len = 0
        new = lap_log[self._log_len:]
        self._log_len = len(lap_log)
        for entry in new:
            self._crossed(entry, lap_log, state, race, now, temps, tread, peak, cls, cat, quiet)

        # The incident, once it has settled.
        self._incident(inc, state, tread, now, over, end)

        # Track limits points, when they go up.
        self._limits(state.get("track_limits") if isinstance(state.get("track_limits"), dict) else None, now, over)

        # Temperatures.
        if track is not None:
            if self._temps0 is None:
                self._temps0 = self._temps_said = (track, air)
            elif self.temp_calls and abs(track - self._temps_said[0]) > TEMP_STEP_C and not over and not end:
                # Held until it can be said, and worded then from the temperatures of that moment;
                # the baseline moves only then, so a change that waited out a long stop is still said.
                if not any(h.tag == "temps" for h in self._held):
                    self._hold(self._temps_builder(track, air), now, 120.0, "temps")
            else:
                self._drop_tags(("temps",), END_WHY if end else "back within 5 degrees"
                                if self.temp_calls and not over else "race over")

        # Retirements.
        if race:
            self._retirements(snap, me, now, multi, over)

        # The gap trend to the class cars either side, and a steady one held to be said.
        self._gap_trend(state, me, now, race, quiet or in_pit or fcy)

        # How the stops worked out against a class rival (state["pit_cycle"], pitcycle.py): held once.
        self._pit_cycle(state, now, race, over)

        # Catch or defend at the end (state["end_gap"], endgap.py): held once a race.
        self._end_gap(state, now, race, over)

        # The info calls: one at a time and spaced out, on a long straight (once they are known),
        # never with a car close, and not in a pack (a tyre call kept waiting long goes anyway).
        close_now = self.close_calls and close["busy"]
        pack = self.close_calls and self._pack >= PACK_CARS
        straights = self._straights.useful()
        room = self._straights.room_s(me.lap_frac, me.speed_kph) if straights and not in_pit else None

        clear_road = self._nearest_s is None or self._nearest_s >= CLEAR_ROAD_S

        def on_straight(need_s: float, tag: str | None = None) -> bool:
            if tag in ("lap", "lap_time") and clear_road:   # the lap call (a lost lap time too): a straight, or a clear road
                return True
            # The room a call needs: its own length, at most STRAIGHT_ROOM_S, and never more than
            # most of the longest straight (a track whose straights all take under 6 s).
            need = min(need_s, STRAIGHT_ROOM_S, STRAIGHT_FIT * self._straights.longest_s)
            return not straights or (room is not None and room >= need)

        # A fight: a car close or a pack. A car right alongside (ALONGSIDE_M): no must-hear warning then.
        fight = close_now or pack
        alongside = self._alongside()
        for h in [h for h in self._held if (now - h.made > h.keep
                  or (h.lost_at is not None and now - h.lost_at > RETRY_FRESH_S)) and not self._fight_held(h)]:
            self._held.remove(h)
            self._dropped(h, "too old" if h.lost_at is None else "too old to say again")
        # Why every held call waits now, if it must (logged once each time the reason changes).
        base = ("in the pits" if in_pit else "not in the car" if away else "quiet: start, yellow or finish" if quiet
                else None)
        wait = (base or ("car close" if close_now else "voice busy" if not voice_free else
                "spacing after the last call" if now < self._quiet_until else None))
        for h in sorted(self._held, key=lambda h: HELD_ORDER.get(h.tag, len(HELD_ORDER))):
            tag, why, words, figs = h.tag, wait, None, None
            # A must-hear warning in a fight: it waits as the others do, but at most FIGHT_WAIT_S from
            # the first moment it waited for the fight; then it goes, but never with a car alongside.
            must = tag in MUST_HEAR_TAGS and base is None
            if must and (fight or alongside) and h.fight_from is None:
                h.fight_from = now
            over = must and h.fight_from is not None and now - h.fight_from >= FIGHT_WAIT_S
            if over:
                why = "car alongside" if alongside else "voice busy" if not voice_free else None
            elif must and why is None and alongside:
                why = "car alongside"
            if why is None and hold_why and tag not in SAFETY_TAGS:
                why = hold_why                   # Ask Bernie: said after the plan, if still true then
            if why is None and over and inc is not None and inc.get("open"):
                why = "incident settling"            # a newer incident still taking tread: its call says it
            elif why is None and over:
                words, figs = h.build(self._ctx)     # past the fight: no straight and no pack needed
                if words and h.retries and not self._still_current(h, self._ctx):
                    words = ""
            elif why is None:
                if tag in ("wear", "tyre_report", "incident") and inc is not None and inc.get("open"):
                    # The incident's own call says it, once it settles (an earlier incident's call
                    # too: its tread would be out of date while a newer one is still taking tread).
                    why = "incident settling"
                elif tag in ("wear", "tyre_report", "lap") and self._incident_pending is not None:
                    why = "incident first"       # the incident's call waits (no room for it yet): it goes first
                else:
                    # Worded now, from the figures of this moment (a lost warning said again only
                    # while it is still current).
                    words, figs = h.build(self._ctx)
                    if words and h.retries and not self._still_current(h, self._ctx):
                        words = ""
                    if pack and not (h.keep >= TYRE_KEEP_S and now - h.made >= PACK_PATIENCE_S):
                        why = "pack"
                    elif not on_straight(speech_s(words or h.words), tag):
                        why = "not on a straight"
            if why is not None:
                if why != h.why:
                    h.why = why
                    self.log.event("held", h.cid, why=why)
                continue
            self._held.remove(h)
            if not words:
                self._dropped(h, "no longer true", figs)
                continue
            if words != h.first:
                self.log.event("reworded", h.cid, words=words, figures=figs)
            if h.fight_from is not None and tag in MUST_HEAR_TAGS:
                # A must-hear warning that waited for a fight: what let it go, and how long it waited.
                self.log.event("must_hear", h.cid, tag=tag, waited_s=round(now - h.fight_from, 1),
                               why=("no longer alongside" if h.why == "car alongside" else
                                    f"{FIGHT_WAIT_S:.0f} s up in a fight" if over else "the fight is over"))
            h.words = words
            # A call said again (the voice lost it) goes at once or not at all: LIVE_STALE_S.
            stale = LIVE_STALE_S if tag in LIVE_TAGS or h.retries else INFO_STALE_S
            call = RadioCall(words, INFO, stale, tag, cid=h.cid, worded_at=time.time(), figures=figs)
            # What saying it changes, kept so hold_back() can undo it (an urgent call this update).
            before = {k: copy.copy(getattr(self, k)) for k in RELEASE_STATE}
            self._released = (h, call, before)
            self.calls.append(call)
            self.spoke(words, now)
            if tag == "wear":
                self._wear_said |= self._wear_pending
                self._wear_pending = set()
            elif tag == "tyre_report":
                self._report_due = False
                self._wear_said |= self._report_steps
                self._report_steps = set()
            if tag in ("tyre_report", "tyre_temps"):
                # What it said of the temperatures: the warning is not made again for the same.
                st = (figs or {}).get("states")
                self._temp_warned = tuple(st) if st and any(x != "ok" for x in st) else None
            if tag == "brakes":
                # What it said of the brakes: the warning is not made again for the same.
                st = (figs or {}).get("states")
                self._brake_warned = tuple(st) if st else None
            if tag == "temps" and track is not None:
                self._temps_said = (track, air)
            if tag == "lap" and (figs or {}).get("variant") == "gaps":
                self._gaps_said_at = now
            if tag == "trend" and figs:
                self._trend_said[figs["side"]] = (figs["number"], figs["way"], now)
            if tag == "incident":
                self._incident_said()
            self._handed(h, before, now)
            break
        busy = close_now or pack or now < self._quiet_until or not on_straight(STRAIGHT_ROOM_S)

        self.state = {
            "busy": busy, "close": close["cars"],
            # A fight (a car close or a pack) and a car right alongside: PitCalls holds its must-hear
            # warnings on these (at most FIGHT_WAIT_S in a fight, never with a car alongside).
            "fight": bool(fight), "alongside": alongside,
            "traffic": self.close_calls and self._nearest_s is not None and self._nearest_s < TRAFFIC_S, "held": len(self._held), "pack": pack,
            "straight": room is not None, "straights": len(self._straights.runs) if self._straights.known else None,
            "tyres": None if not temps else {"temps_c": temps, "peak_c": _round_all(peak), "states": states,
                                             "window_c": [list(temp_limits(cls, cat)[:2]) for _ in range(4)],
                                             "cooking_c": temp_limits(cls, cat)[2],
                                             "limits_from": limits_from(cls, cat),
                                             "from": extra.get("tyre_temps_from")},
            # iRacing's tyres at the stop (StallTyres): the pit stall reading, its age and the tyres
            # changed since, shown in the stall and for STALL_KEEP_S after (never as live temperatures).
            "tyres_stop": stop_tyre_state(stall, cls, cat, oval),
            "brakes": self._brake_state(brake_temps, cls),
            "temps": None if track is None else {
                "track_c": round(track, 1), "air_c": None if air is None else round(air, 1),
                "track_start_c": round(self._temps0[0], 1),
                "air_start_c": None if self._temps0[1] is None else round(self._temps0[1], 1)},
            "out": list(self._out),
            "pace": self._pace,
            # The gap trend each side (racepace.GapTrend): {"number", "closing_s_per_lap", "steady",
            # "span_s"}; a side is left out with no trend followed.
            "trend": self._trend_state,
            "last_lap": self._last_lap,
            "incident_pending": self._incident_pending,   # PitCalls' re-check call waits for it
            "incident_said": self._incident_done or None,
        }
        return self.state

    def hold_back(self, why: str) -> bool:
        """The held call handed over this update must wait after all (an urgent pit call goes in
        the same update: behind it, it would wait in the voice's queue and be dropped as stale). It
        is held again with what saying it changed undone, and worded again when it goes. False if
        none was handed over."""
        rel, self._released = self._released, None
        if rel is None:
            return False
        h, call, saved = rel
        self.calls = [c for c in self.calls if c is not call]
        if self._sent.get(h.cid) is h:           # never reached the voice: nothing to hear from it
            del self._sent[h.cid]
        if not h.retries:
            h.said = None                        # what handing it over changes: taken when it goes again
        for k, v in saved.items():
            setattr(self, k, v)
        self._held.append(h)
        h.why = why
        self.log.event("held", h.cid, why=why)
        if isinstance(self.state, dict) and "held" in self.state:
            self.state["held"] = len(self._held)
            self.state["incident_pending"] = self._incident_pending
            self.state["incident_said"] = self._incident_done or None
        return True

    def forget(self, why: str) -> None:
        """The session is over: the held calls are dropped unsaid (and the ones with the voice are
        no longer followed: a new session says none of them again)."""
        for h in self._held:
            self._dropped(h, why)
        self._held = []
        self._sent.clear()
        self._news.clear()

    # -- what the voice made of a call: said to the end, or lost ----------------------------------
    def voice_event(self, cid: int | None, status: str, why: str | None = None) -> None:
        """The voice's report on a line (server.py, from voice.Speaker.on_event, for this session's
        lines): only noted here (it comes from the voice's thread), dealt with at the next update."""
        if cid is not None and cid in self._sent and status in ("done", "interrupted", "dropped"):
            self._news.append((cid, status, why))

    def unfinished(self) -> list[int]:
        """The calls handed to the voice and not yet said to the end: none of them counts as said yet."""
        return sorted(self._sent)

    def _handed(self, h: _Held, before: dict, now: float) -> None:
        """A held call has just been handed to the voice: followed until the voice has said it to
        the end (_heard). What handing it over the first time counted as said is kept with it, so a
        call the voice loses can be made unsaid again."""
        h.sent_at, h.why = now, None
        if h.tag in NO_RETRY_TAGS:
            return
        self._sent[h.cid] = h
        if h.said is None:
            h.said = {k: (before[k], copy.copy(getattr(self, k))) for k in RELEASE_STATE
                      if k not in NOT_UNDONE and getattr(self, k) != before[k]}

    def _heard(self, now: float) -> None:
        """What the voice has reported since the last update (voice_event): a call said to the end is
        said; one cut off or dropped unsaid behind another line (voice.lost_line) is lost: what
        handing it over counted as said is undone, and it is held once more, to be said once the
        radio is free if still true and fresh (RETRY_FRESH_S, and its own keep). Lost again, it is
        dropped: one retry per call, never a loop. A call the voice never answers about is let go
        after SENT_FORGET_S."""
        while self._news:
            cid, status, why = self._news.popleft()
            h = self._sent.pop(cid, None)
            if h is None or status == "done" or not lost_line(status, why):
                continue                         # said to the end, or not lost (replaced, no longer true)
            if status == "interrupted":
                what = f"cut off ({why})" if why else "cut off"
            else:
                what = f"dropped ({why})"
            if h.retries >= RETRY_MAX:
                self._dropped(h, f"lost again: {what}; said again once at most")
                continue
            if now - h.made > h.keep and not self._fight_held(h):
                self._unsay(h)
                self._dropped(h, f"lost: {what}; too old to say again")
                continue
            self._unsay(h)
            if h.tag is not None and any(x.tag == h.tag for x in self._held):
                self._dropped(h, f"lost: {what}; a newer call says it")
                continue
            h.retries += 1
            h.lost_at, h.why = now, None
            self._held.append(h)
            self.log.event("retry", h.cid, why=what, fresh_s=RETRY_FRESH_S, tag=h.tag)
        for cid in [c for c, h in self._sent.items() if h.sent_at is not None and now - h.sent_at > SENT_FORGET_S]:
            del self._sent[cid]

    def _unsay(self, h: _Held) -> None:
        """A call the voice lost: what handing it over counted as said is undone, each part only if
        nothing has changed it since (a newer call's own bookkeeping stays)."""
        for k, (was, became) in (h.said or {}).items():
            if getattr(self, k) == became:
                setattr(self, k, copy.copy(was))

    def _still_current(self, h: _Held, ctx: dict | None) -> bool:
        """A lost warning is said again only while it is still true now: the tyre temperatures still
        out of the window, the same way, on every tyre it named, the brakes as the last lap judged still in the state it
        said. Every other call's words are made from the figures of now already (its build)."""
        figs = h.figures or {}
        if h.tag == "tyre_temps" and ctx is not None:
            was = figs.get("states") or []
            live = tyre_state(_four(ctx.get("peak")) or _four(ctx.get("temps")), ctx.get("cls"), ctx.get("cat"))
            # Every tyre it named still out of the window the same way (hot or very hot, or cold):
            # one back in the window, or gone the other way, would be said wrong.
            side = lambda s: "cold" if s == "cold" else "ok" if s == "ok" else "hot"   # noqa: E731
            named = [i for i, s in enumerate(was[:4]) if s != "ok"]
            return bool(live) and bool(named) and all(side(live[i]) == side(was[i]) for i in named)
        if h.tag == "brakes":
            lap = self._brake_lap or {}
            return lap.get("states") is not None and list(lap["states"]) == list(figs.get("states") or [])
        return True

    def spoke(self, words: str, now: float | None = None) -> None:
        """An info call was said (the radio's own, or a pit call's at the info level: the server
        says so): the next waits until it is over and SPACING_S more."""
        at = self._last_t if now is None else now
        if at is not None:
            self._quiet_until = max(self._quiet_until, at + speech_s(words) + SPACING_S)

    def spacing(self, now: float | None = None) -> bool:
        """The pause after the last info call (spoke) still runs: the slower classes ahead call
        (traffic.py, told by the server) waits for it as the radio's own info calls do."""
        at = self._last_t if now is None else now
        return at is not None and at < self._quiet_until

    def _hold(self, build, now: float, keep: float, tag: str | None = None, again: bool = False,
              figures: dict | None = None) -> None:
        """Hold a call until it can be said. `build`: its words (a str, said as they are, with
        `figures` for the log) or a function that words it (see _Held), run again as it is said. A
        call with the same tag is replaced. `again`: the same news made again with fresh figures (an
        unsaid wear step, a due report, the incident): it keeps the age and the number of the one it
        replaces, so its patience in a pack still runs out."""
        if isinstance(build, str):
            build = _fixed(build, figures or {})
        words, figs = build(None)
        if not words:
            return
        if self._end and tag in END_DROP_TAGS:
            # The last laps of a race (end_quiet): made, and dropped at once, never said.
            cid = self.log.new_id()
            self.log.event("made", cid, src="radio", tag=tag, priority=INFO, words=words, figures=figs, keep_s=keep)
            self.log.event("dropped", cid, why=END_WHY)
            return
        old = next((h for h in self._held if tag is not None and h.tag == tag), None)
        if old is not None and again and (now - old.made <= old.keep or self._fight_held(old)):
            old.build, old.words, old.figures, old.keep = build, words, figs, keep
            return
        if old is not None:
            self._held.remove(old)
            self._dropped(old, "too old" if now - old.made > old.keep else "a newer call came")
        cid = self.log.new_id()
        self._held.append(_Held(build, now, keep, tag, words, figs, cid))
        self.log.event("made", cid, src="radio", tag=tag, priority=INFO, words=words, figures=figs, keep_s=keep)

    def _alongside(self) -> bool:
        """A car right alongside the player now (within ALONGSIDE_M, until CLEAR_M: _close), with the
        close calls on (as the radio's wait for a car close)."""
        return bool(self.close_calls) and any(r.alongside for r in self._near.values())

    @staticmethod
    def _fight_held(h: _Held) -> bool:
        """A must-hear warning that has waited for a fight (a car close, a pack, a car alongside:
        `fight_from`): never dropped as too old (nor too old to say again) from then, whatever it waits
        for after (a car still alongside, the voice busy, an urgent pit call first), only once it is no
        longer true; it goes at the first moment the voice is free and no car is alongside."""
        return h.tag in MUST_HEAR_TAGS and h.fight_from is not None

    def _dropped(self, h: _Held, why: str, figures: dict | None = None) -> None:
        self.log.event("dropped", h.cid, why=why, figures=figures)

    def _drop_tags(self, tags: tuple, why: str) -> None:
        """The held calls with these tags are not news any more."""
        for h in [h for h in self._held if h.tag in tags]:
            self._held.remove(h)
            self._dropped(h, why)

    def _now_call(self, words: str, priority: int, stale_s: float, tag: str | None,
                  figures: dict | None = None, keep: float | None = None, now: float | None = None) -> RadioCall:
        """A call said as it is made (the lap time at the line, the cold tyres, "Clear."). `keep`: it
        is followed until the voice has said it to the end, and said again once if the voice loses
        it within `keep` of `now` (the lap time: a fact of the line, LAP_TIME_STALE_S)."""
        cid = self.log.new_id()
        self.log.event("made", cid, src="radio", tag=tag, priority=priority, words=words, figures=figures)
        call = RadioCall(words, priority, stale_s, tag, cid=cid, worded_at=time.time(), figures=figures)
        self.calls.append(call)
        if keep is not None and now is not None:
            h = _Held(_fixed(words, figures or {}), now, keep, tag, words, figures or {}, cid)
            h.sent_at, h.said = now, {}
            self._sent[cid] = h
        return call

    def _stop_tyres(self, stall: dict | None, me, in_pit: bool, now: float, over: bool, cls, cat, oval: bool) -> None:
        """iRacing's tyres at the stop (stop_tyre_words): a new pit stall reading (its seq), taken in
        the pits with a lap or more done and the race not over, is held and said once after the stop
        (the radio says nothing in the pit lane), within STOP_TYRES_KEEP_S of the reading (CrewChief:
        older says nothing sensible); the tyre calls setting covers it. A reading gone (the garage
        resets the tyres) drops it."""
        seen, self._stall_seen = self._stall_seen, True
        seq = None if stall is None else stall.get("seq")
        if stall is None:
            self._drop_tags(("tyre_stop",), "no pit stall reading now")
        if seq == self._stall_seq:
            return
        self._stall_seq = seq
        if not seen or seq is None or not self.tyre_calls or not in_pit or over or me.laps < 1:
            return
        keep = STOP_TYRES_KEEP_S - max(0.0, now - float(stall.get("at_s") or now))
        if keep > 0:
            self._hold(self._stop_builder(stall, cls, cat, oval), now, keep, "tyre_stop")

    def _stop_builder(self, stall: dict, cls, cat, oval: bool):
        """The tyres at the stop: from the reading of the moment it is said (the tyres changed since
        it was taken new), only while it is still the same reading."""
        first = dict(stall)

        def build(ctx):
            r, k, c, ov = first, cls, cat, oval
            if ctx is not None:
                r = ctx.get("stall")
                if not r or r.get("seq") != first.get("seq"):
                    return "", {}
                k, c, ov = ctx.get("cls") or cls, ctx.get("cat") or cat, bool(ctx.get("oval"))
            figs = {"tread_pct": _round_all(r.get("tread_pct")), "temps_c": _round_all(r.get("temps_c")),
                    "new": list(r.get("new") or []), "age_s": r.get("age_s"), "oval": ov}
            return stop_tyre_words(r.get("tread_pct"), r.get("temps_c"), r.get("new"), k, c, ov), figs
        return build

    # -- the words of the held calls, made again as they are said ---------------------------------
    def _lap_peak(self, temps: list | None, lap: int, in_pit: bool, frac: float | None = None) -> list | None:
        """Each tyre's peak temperature over the lap being driven (`lap`), as cold or hot is judged
        (CrewChief's way): started again at each new lap, and from the pit exit; in the pit lane none
        is kept and the temperatures as they are stand for it. The lap's peak as it ended is kept
        (self._done_peak) for the warning at the line. What is judged: that peak, and over the first
        PEAK_CARRY_FRAC of a lap (`frac`, the part of the lap driven) the lap before's too, so a
        report or a screen just after the line judges a whole lap, never a few readings on the
        straight. None with no temperatures."""
        if self._peak is not None and lap != self._peak_lap:
            self._done_peak = (self._peak_lap, self._peak)
        if temps is None:
            self._peak = None
            return None
        if in_pit:                               # the lap before's tyres are not carried out of the pits
            self._peak, self._peak_lap, self._done_peak = None, lap, None
            return temps
        if self._peak is None or lap != self._peak_lap:
            self._peak, self._peak_lap = list(temps), lap
        else:
            self._peak = [max(p, t) for p, t in zip(self._peak, temps)]
        done = self._done_peak
        if (done is not None and done[0] == lap - 1 and frac is not None and math.isfinite(frac)
                and 0.0 <= frac < PEAK_CARRY_FRAC):
            return [max(p, d) for p, d in zip(self._peak, done[1])]
        return list(self._peak)

    def _warn_builder(self, temps, states):
        """The tyre temperature warning (temp_warning_words): the states as the lap ended (judged on
        its peak), the figures those of the moment it is said."""
        temps0, states0 = _four(temps), list(states)

        def build(ctx):
            tp = temps0 if ctx is None else _four(ctx.get("temps")) or temps0
            if tp is None:
                return "", {}
            return temp_warning_words(tp, states0), {"temps_c": _round_all(tp), "states": list(states0)}
        return build

    def _window_builder(self, tread, temps):
        """ "Tyres are in the window." with each corner's tread and temperature: those of the
        moment it is said, and only while all four are still in the window."""
        tread0, temps0 = _four(tread), _four(temps)

        def build(ctx):
            tr, tp = tread0, temps0
            if ctx is not None:
                tr, tp = _four(ctx.get("tread")) or tread0, _four(ctx.get("temps"))
                states = tyre_state(_four(ctx.get("peak")) or tp, ctx.get("cls"), ctx.get("cat"))
                if not states or any(st != "ok" for st in states):
                    return "", {"temps_c": _round_all(tp)}
            return (f"Tyres are in the window. {tyre_detail_words(tr, tp)}".strip(),
                    {"tread_pct": _round_all(tr), "temps_c": _round_all(tp)})
        return build

    def _temps_builder(self, track: float, air: float | None):
        """The temperature change, from the temperatures of the moment it is said against the
        ones last said; nothing once the track is back within TEMP_STEP_C of them."""
        def build(ctx):
            tk, ar = (track, air) if ctx is None else (ctx.get("track"), ctx.get("air"))
            said = self._temps_said
            figs = {"track_c": None if tk is None else round(tk, 1), "air_c": None if ar is None else round(ar, 1)}
            if tk is None or said is None or abs(tk - said[0]) <= TEMP_STEP_C:
                return "", figs
            return temp_change_words(tk, said[0], ar, said[1]), figs
        return build

    def _limits_builder(self, steps0: int, rules: tuple):
        """ "Track limits, 3 of 4." from the figures of the moment it is said (a later point already
        in it); nothing once the count is not known, the rules changed, the count went down (a reset)
        or it reached the penalty (the penalty call says that)."""
        def build(ctx):
            block = limitsmod.status((steps0, *rules))
            if ctx is not None:
                cur = (ctx.get("state") or {}).get("track_limits") or {}
                if not cur.get("known") or (cur.get("steps_per_point"), cur.get("steps_per_penalty")) != rules \
                        or cur.get("steps") is None or cur["steps"] < steps0:
                    return "", {"steps": cur.get("steps")}
                block = cur
            figs = {"steps": block.get("steps"), "points": block.get("points"), "limit": block.get("limit"),
                    "steps_per_point": rules[0], "steps_per_penalty": rules[1]}
            return limitsmod.call_words(block), figs
        return build

    # -- the parts --------------------------------------------------------------------------------
    def _limits(self, block: dict | None, now: float, over: bool) -> None:
        """The track limits call (see the module notes): held when the points go up, said once."""
        if not block or not block.get("known"):
            # A gap (the telemetry missing for an update, the figures not making sense for a moment):
            # the count as last seen stays the baseline, so the next real rise is still said. A call
            # waiting is worded when it is said, and dropped then if the figures are still not known.
            # A new session or a restart gets a new Radio; new rules set a new baseline (below).
            return
        rules = (block["steps_per_point"], block["steps_per_penalty"])
        steps = block["steps"]
        seen, self._limits_seen = self._limits_seen, (rules, steps)
        if over:
            self._drop_tags(("limits",), "race over")
            return
        if seen is None or seen[0] != rules or steps == seen[1]:
            return                               # first seen, new rules, or no change: not news
        if steps < seen[1]:
            self._drop_tags(("limits",), "count went down")
            return
        if block.get("over"):                    # the penalty: the penalty call says it
            self._drop_tags(("limits",), "penalty")
            return
        if self.limits_calls:
            self._hold(self._limits_builder(steps, rules), now, LIMITS_KEEP_S, "limits")

    def _incident(self, inc: dict | None, state: dict, tread, now: float, over: bool, end: bool = False) -> None:
        """The incident call (see the module notes): held once the incident has settled, made again
        each update with fresh figures (and Claude's part as it goes), until it is said; dropped
        (and not made again) when the pit exit or new tyres take it, or it waits too long. In the
        last laps of a race (`end`: end_quiet) it is made once and dropped at once, never said: a
        damage report no longer matters then (a puncture or a lost wheel is the pit calls' own call)."""
        if self._incident_pending is not None and not any(h.tag == "incident" for h in self._held):
            self._incident_done = max(self._incident_done, self._incident_pending)    # dropped unsaid
            self._incident_pending, self._incident_steps = None, set()
        if inc is None or inc.get("open") or not isinstance(inc.get("n"), int) or inc["n"] <= self._incident_done:
            return
        n = inc["n"]
        fight_held = any(h.tag == "incident" and self._fight_held(h) for h in self._held)
        if not self.tyre_calls or over or ((inc.get("ago_s") or 0.0) > TYRE_KEEP_S and not fight_held):
            self._incident_done = max(self._incident_done, n)       # off, too late, or old news
            self._incident_pending = None
            self._drop_tags(("incident",), "race over or too old")
            return
        live = inc.get("lost_pct") is not None
        figures = tread if live and tread and len(tread) == 4 and all(t is not None for t in tread) \
            else (inc.get("after_pct") if live else None)
        steps, advice = set(), None
        if figures and len(figures) == 4 and all(t is not None for t in figures):
            steps = _steps_under(figures)
            change = [j for j, st in steps - self._wear_said if st == TYRE_CHANGE_PCT]
            if change:
                low = min(change, key=lambda j: figures[j])
                advice = change_words(state, low, figures)
        # Claude's part, from the call (strategist.current): "checking" only while this incident's
        # re-check waits or runs; "checked" once Claude has answered it; else nothing about Claude.
        call = state.get("call") or {}
        checked = call.get("checked_incident")
        if call.get("rechecking") == n:
            claude = "checking"
        elif ((call.get("incident") == n and call.get("source") == "claude")
              or (isinstance(checked, int) and checked >= n)):
            claude = "checked"
        else:
            claude = None
        words = incident_words(inc, figures, state.get("damage"), bool(state.get("plans")), claude, advice)
        if end:
            self._incident_done = max(self._incident_done, n)       # the last laps: not said
            self._incident_pending, self._incident_steps = None, set()
            self._hold(words, now, TYRE_KEEP_S, "incident",
                       figures={"incident": n, "kind": inc.get("kind"), "repair_s": (state.get("damage") or {}).get("repair_s")})
            return
        # Made again each update until it is said, so its figures are those of the moment it goes.
        self._hold(words, now, TYRE_KEEP_S, "incident", again=self._incident_pending == n,
                   figures={"incident": n, "kind": inc.get("kind"), "lost_pct": _round_all(inc.get("lost_pct")),
                            "tread_pct": _round_all(figures),
                            "repair_s": (state.get("damage") or {}).get("repair_s"), "claude": claude})
        self._incident_pending, self._incident_steps = n, steps

    def _incident_said(self) -> None:
        """The incident call was said: the wear steps it covers count as said, and a wear call
        waiting with nothing more to say goes."""
        self._incident_done = max(self._incident_done, self._incident_pending or 0)
        self._wear_said |= self._incident_steps
        if self._wear_pending:
            self._wear_pending -= self._incident_steps
            if not self._wear_pending:
                self._drop_tags(("wear",), "said with the incident call")
        self._incident_pending, self._incident_steps = None, set()

    def _close(self, snap, me, now: float, dt: float, place, multi: bool, quiet: bool) -> dict:
        """Cars close on the road; "Clear." after a pass; the overtake call."""
        length = snap.track_length_m if snap.track_length_m and snap.track_length_m > 0 else None
        v = max(me.speed_kph / 3.6, 15.0) if math.isfinite(me.speed_kph) else 15.0
        cars, seen, passes, pack, nearest = [], set(), [], 0, None
        # iRacing's Lone Qualify: the other cars are on their own track, never near the player's car
        # (no "Clear.", no fight or pack holding a call).
        lone = (snap.extra or {}).get("lone_qualify") is True
        if length and not me.in_pit and math.isfinite(me.lap_frac) and not lone:
            for c in snap.cars:
                if c.id == me.id or c.in_pit or c.out or not math.isfinite(c.lap_frac):
                    continue
                d = ((c.lap_frac - me.lap_frac + 0.5) % 1.0 - 0.5) * length     # + ahead, - behind (metres)
                if abs(d) / v < PACK_S:
                    pack += 1
                nearest = abs(d) / v if nearest is None else min(nearest, abs(d) / v)
                if abs(d) / v > max(CLOSE_S, FOLLOW_S) + 1.0 and c.id not in self._near:
                    continue
                rec = self._near.setdefault(c.id, _Near())
                seen.add(c.id)
                side = 1 if d > 0 else -1
                if abs(d) / v < CLOSE_S:
                    cars.append({"number": c.number, "cls": c.cls, "gap_m": round(d, 1)})
                # Following a car of the class for the place.
                if c.cls == me.cls and 0 < d and d / v < FOLLOW_S:
                    rec.follow_s += dt
                    rec.follow_last = now
                elif rec.follow_last is not None and now - rec.follow_last > FOLLOW_FORGET_S:
                    rec.follow_s, rec.follow_last = 0.0, None
                if abs(d) < ALONGSIDE_M:
                    if not rec.alongside:
                        rec.alongside, rec.side_before = True, (rec.side_before or side)
                        # The place as the move began: a place said later must be better than this
                        # (not one recorded while following, which may be from before a place was
                        # lost and taken back).
                        rec.place_before = place if rec.side_before > 0 else None
                elif abs(d) > CLEAR_M and rec.alongside:
                    rec.alongside = False
                    # A pass, one way or the other; not a car put somewhere else on the track (a jump).
                    if side != rec.side_before and rec.last_d is not None and abs(rec.last_d) <= CLEAR_M + 15.0 \
                            and abs(d) <= CLEAR_M + 15.0:
                        passes.append((c, rec, side))
                    rec.side_before = side
                elif not rec.alongside:
                    rec.side_before = side
                rec.last_d = d
                if abs(d) / v > max(CLOSE_S, FOLLOW_S) + 1.0 and not rec.alongside and rec.follow_last is None:
                    seen.discard(c.id)
        self._pack, self._nearest_s = pack, nearest
        for gone in set(self._near) - seen:
            del self._near[gone]
        for c, rec, side in passes:                      # with every car's distance known
            self._passed(c, me, rec, side, v, now, quiet)
        if cars:
            self._busy_until = now + BUSY_HOLD_S
        # The overtake: the place must come within PLACE_WAIT_S of the pass. "Nice move" at most every
        # OVERTAKE_GAP_S, and never the same place twice within PLACE_REPEAT_S; otherwise "Clear.".
        ov = self._overtake
        if ov is not None:
            if place is not None and ov["place"] is not None and place < ov["place"]:
                ps = self._place_said
                again = ps is not None and ps[0] == place and now - ps[1] < PLACE_REPEAT_S
                if not quiet and not again and now - self._overtake_said >= OVERTAKE_GAP_S:
                    self._now_call(f"Clear. Nice move, that's {place_words(place, multi)}.", TRAFFIC, 3.0,
                                   "clear", {"place": place})
                    self._last_clear = self._overtake_said = now
                    self._place_said = (place, now)
                else:
                    self._clear(now, quiet)
                self._overtake = None
            elif now - ov["at"] > PLACE_WAIT_S:
                self._clear(now, quiet)
                self._overtake = None
        return {"busy": now < self._busy_until, "cars": sorted(cars, key=lambda x: abs(x["gap_m"]))}

    def _clear(self, now: float, quiet: bool) -> None:
        if self.close_calls and not quiet and now - self._last_clear > CLEAR_QUIET_S:
            self._now_call("Clear.", TRAFFIC, 1.5, "clear")
            self._last_clear = now

    def _passed(self, c, me, rec: _Near, side: int, v: float, now: float, quiet: bool) -> None:
        """A pass is done. "Clear." after one with a car of the class (either way) or a faster class
        getting by (the player was passed); the player's own passes of slower classes say nothing (a
        Hypercar going through the GT3s would hear it every few seconds). Nothing in a race's opening
        laps (OVERTAKE_FROM_LAP), nor with another car still near (within PACK_S): not clear, and
        in a pack the driver is left to drive."""
        if c.cls != me.cls and side < 0:
            return
        fight = side < 0 and c.cls == me.cls and rec.follow_s >= FOLLOW_MIN_S and self._race
        if side < 0 and c.cls == me.cls:
            rec.follow_s, rec.follow_last = 0.0, None    # the following is over
        crowd = any(r.alongside or (r.last_d is not None and abs(r.last_d) / v < PACK_S)
                    for k, r in self._near.items() if k != c.id)
        if self._early or crowd or quiet or not self.close_calls:
            return
        if fight:
            # The player passed a car of the class it had followed: wait for the place (lapping a
            # car of the class changes no place, and then it is only "Clear.").
            self._overtake = {"at": now, "place": rec.place_before}
            return
        self._clear(now, quiet)

    def _crossed(self, entry: dict, lap_log: list, state: dict, race: bool, now: float, temps, tread, peak,
                 cls, cat, quiet: bool) -> None:
        if entry.get("lap_time_s") is None:
            return
        stint = [e for e in lap_log if e.get("lap", 0) >= self._stint_start_lap]
        clean = [e for e in lap_log[-12:] if e.get("clean") and not e.get("pitted") and e.get("lap_time_s")]
        recent = [e["lap_time_s"] for e in clean][-AVG_LAPS:]
        if self.lap_calls and not entry.get("pitted") and not quiet and not self._stop_near(state):
            # Against your own lap before (when both were clean, back to back) and your best clean lap.
            i = next((k for k, e in enumerate(lap_log) if e is entry), len(lap_log))
            before = lap_log[i - 1] if i > 0 else None
            prev_s = (before["lap_time_s"] if before and before.get("clean") and not before.get("pitted")
                      and before.get("lap_time_s") and before.get("lap") == entry.get("lap", 0) - 1 else None)
            earlier = [e["lap_time_s"] for e in lap_log[:i] if e.get("clean") and not e.get("pitted") and e.get("lap_time_s")]
            best_before = min(earlier) if len(earlier) >= 2 else None
            # In a race, a lap quicker than every other class car's best: "fastest lap in class".
            fastest = race and self._fastest_in_class(entry, state, earlier)
            # The lap time at once, at the line ("Lap 1:49.3, best lap."): never held back.
            bare = lap_words(entry, [], None, False, False, None, best_before, variant="average",
                             fastest_in_class=fastest)
            self._now_call(bare, INFO, LAP_TIME_STALE_S, "lap_time",
                           {"lap": entry.get("lap"), "lap_time_s": entry.get("lap_time_s"),
                            **({"fastest_in_class": True} if fastest else {})}, keep=LAP_TIME_STALE_S, now=now)
            self.spoke(bare, now)
            # Then one of three details, in turn, when there is a moment; one with nothing to add (no
            # gaps yet, say) gives way to the next. In a race, every CLASS_PACE_EVERY laps at most, the
            # class pace takes the lap's turn ("Class pace: you're 0.3 off the fastest.").
            rivals = state.get("rivals")
            if self._end:
                # The last laps of a race (end_quiet): after the lap time only the gaps, each side
                # END_GAP_S or less away (end_rivals); no pace, average or class pace.
                rivals = end_rivals(rivals)
                variant = "gaps"
                detail = lap_detail(entry, recent, rivals, race, self.gap_calls, prev_s, "gaps") \
                    if self.gap_calls else ""
            else:
                detail = self._class_pace_due(entry, state, race)
                variant = "class" if detail else None
            for k in range(len(LAP_VARIANTS) if not detail and not self._end else 0):
                variant = LAP_VARIANTS[(self._lap_variant + k) % len(LAP_VARIANTS)]
                if variant == "gaps" and not self.gap_calls:
                    continue
                detail = lap_detail(entry, recent, state.get("rivals"), race, self.gap_calls, prev_s, variant)
                if detail:
                    self._lap_variant = (self._lap_variant + k + 1) % len(LAP_VARIANTS)
                    break
            else:
                if not detail:
                    self._lap_variant = (self._lap_variant + 1) % len(LAP_VARIANTS)
            if variant == "class":
                self._class_said = (entry.get("lap") or 0, detail)
            self._last_lap = {"lap": entry["lap"], "words": f"{bare} {detail}".strip()}
            if detail:
                self._hold(self._lap_builder(entry, detail, variant, rivals), now, LAP_HOLD_S, "lap")
        laps_done = entry.get("lap", 0)
        stint_laps = laps_done - self._stint_start_lap + 1
        if laps_done and laps_done % REPORT_EVERY == 0:
            self._report_due = True          # until it is said: a report lap that is an in-lap, or
                                             # under a yellow, or a report dropped unsaid, moves on
        pitted = bool(entry.get("pitted"))
        say = self.tyre_calls and not quiet and not pitted
        if say and self._cold_watch and self._said_cold and stint_laps >= COLD_REPORT_LAPS:
            # Still not all in the window after two laps: the report anyway (it says which are
            # cold), so the wear and the temperatures are heard after the cold call.
            self._cold_watch, self._said_cold, self._report_due = False, False, True
        if say and self._report_due:
            # The lap's tread (as the wear steps read it), so a step that goes with the report is
            # the figure it says.
            build = self._report_builder(entry.get("tread_pct") or tread, temps, peak, cls, cat)
            if build(None)[0]:
                self._hold(build, now, TYRE_KEEP_S, "tyre_report", again=True)     # fresh figures
        self._temp_warning(entry, temps, cls, cat, say, now)
        self._brake_warning(entry, cls, say, now)
        self._wear(entry.get("tread_pct"), now, entry.get("lap"), pitted, say, state,
                   hit=entry.get("lap") in self._hit_laps or bool(entry.get("incident")))
        # Stint pace: every PACE_EVERY laps of the stint, from PACE_MIN_LAPS clean ones.
        mine = [e for e in stint if e.get("clean") and not e.get("pitted") and e.get("lap_time_s")]
        if self.pace_calls and race and len(mine) >= PACE_MIN_LAPS and stint_laps % PACE_EVERY == 0 and not quiet:
            ahead = self._car_ahead(state)
            theirs = self.rival_laps.laps(ahead["id"]) if ahead else []
            words = pace_words(mine, theirs, ahead["number"] if ahead else None)
            self._pace = {"lap": laps_done, "words": words or None}
            if words:
                self._hold(self._pace_builder(list(mine), ahead, words), now, 120.0, "pace")

    def _temp_warning(self, entry: dict, temps, cls, cat, say: bool, now: float) -> None:
        """At the line, the tyre temperature warning, as CrewChief's: each tyre judged on its peak over
        the lap just ended (tyre_state), and when any is cold, hot or very hot, "Tyre temperatures.
        Front right hot, 97." (the figure the temperature now). Only on a lap begun with
        TEMP_WARN_AFTER_LAPS (2) laps done in the session, out of the pit lane, once a lap at most, and
        not again for the same tyres in the same state (nor for what the tyre report says); not while
        the out-lap's cold tyres are still watched (the window call, or the report after two laps,
        says them), nor on a lap the tyre report goes (it says them)."""
        lap = entry.get("lap") or 0
        done = self._done_peak[1] if self._done_peak and self._done_peak[0] == lap else None
        if not say or self._was_in_pit or done is None or _four(temps) is None:
            return
        states = tyre_state(done, cls, cat)
        if all(st == "ok" for st in states):
            self._temp_warned = None             # all in the window: the next one out is news again
            self._drop_tags(("tyre_temps",), "all in the window again")
            return
        if lap <= TEMP_WARN_AFTER_LAPS or self._cold_watch or self._report_due:
            return
        if tuple(states) == self._temp_warned:
            return
        self._hold(self._warn_builder(temps, states), now, TEMP_WARN_KEEP_S, "tyre_temps")

    def _brake_warning(self, entry: dict, cls, say: bool, now: float) -> None:
        """At the line, the brake temperature warning (brakes.py): each brake judged over the lap just
        ended, seen whole out of the pit lane, and when any is cooking or stone cold, "Front brakes
        very hot, peak 1050, 1080." Only on a lap begun with brakes.WARN_AFTER_LAPS (2) laps done
        in the session, once a lap at most, and not again for the same brakes in the same state until
        all are back in the window."""
        lap = entry.get("lap") or 0
        judged = self._brakes.done(lap)
        states = brakesmod.lap_states(judged, cls)
        if states is None:
            return
        peak = [round(p) for p in judged["peak"]]
        self._brake_lap = {"lap": lap, "peak_c": peak, "states": states}
        if not say or self._was_in_pit:
            return
        if all(st == "ok" for st in states):
            self._brake_warned = None            # all in the window: the next one out is news again
            self._drop_tags(("brakes",), "all in the window again")
            return
        if lap <= brakesmod.WARN_AFTER_LAPS or tuple(states) == self._brake_warned:
            return
        self._hold(brakesmod.warning_words(peak, states), now, brakesmod.WARN_KEEP_S, "brakes",
                   figures={"lap": lap, "peak_c": peak, "states": list(states),
                            "cook_s": [round(c, 1) for c in judged["cook_s"]], "at_speed_s": round(judged["speed_s"], 1),
                            "lines_c": list(brakesmod.brake_lines(cls))})

    def _brake_state(self, temps, cls) -> dict | None:
        """state["radio"]["brakes"]: the brakes now and the last lap judged (brakes.py), for Main; None
        when the game gives no brake temperatures."""
        if temps is None:
            return None
        cold, cooking = brakesmod.brake_lines(cls)
        bl = self._brake_lap or {}
        return {"temps_c": [round(t) for t in temps], "lap": bl.get("lap"), "peak_c": bl.get("peak_c"),
                "states": bl.get("states"), "kind": brakesmod.brake_kind(cls), "cold_c": cold, "cooking_c": cooking}

    def _wear(self, tread: list | None, now: float, lap: int | None = None, pitted: bool = False,
              say: bool = True, state: dict | None = None, hit: bool = False) -> None:
        """At the line (every lap, `say` False when nothing may be said about it): each tyre's tread
        each time it goes below 80, 70, 60 ... percent (two that go below at the same line, one
        call), and a lap that took much more from one tyre than from the others (said with where
        it is now). A step counts as said only once its
        call has been said (Radio.update): one dropped unsaid is made again at the next line. The
        loss is judged only between two laps back to back, neither through the pits, and not on a
        lap with an incident (`hit`: its own call says what it took, and the lump stays out of the
        tyre's usual loss)."""
        if not tread or len(tread) != 4 or any(t is None for t in tread):
            return
        before, self._tread_before = self._tread_before, (lap, pitted, list(tread))
        prev = before[2] if before else None
        if prev and any(t > b + 5.0 for t, b in zip(tread, prev)):
            self._new_tyres(tread, [t > b + 5.0 for t, b in zip(tread, prev)])
            prev = None
        if not say:
            return
        lost, k = None, None
        if prev and not before[1] and not pitted and not hit \
                and (lap is None or before[0] is None or before[0] == lap - 1):
            drops = [b - t for t, b in zip(tread, prev)]
            k = max(range(4), key=lambda i: drops[i])
            own = [d[k] for d in self._drops]
            # Much more than the other three took, and than this tyre usually loses (a car that
            # always wears one tyre faster is not losing it): from LOSS_LAPS laps back to back.
            if len(own) >= LOSS_LAPS and drops[k] >= LOSS_PCT and drops[k] >= LOSS_TIMES * statistics.median(drops) \
                    and drops[k] >= LOSS_TIMES * statistics.median(own):
                lost = drops[k]
            self._drops = (self._drops + [drops])[-LOSS_HISTORY:]
        steps = _steps_under(tread) - self._wear_said
        change = any(st == TYRE_CHANGE_PCT for _, st in steps)
        report = any(h.tag == "tyre_report" for h in self._held)
        if steps and lost is None and not change and report:
            # The tyre report at this line says every tread: the steps go with it (said when it is).
            self._report_steps, self._wear_pending = steps, set()
            self._drop_tags(("wear",), "goes with the tyre report")
        elif steps or lost is not None:
            self._wear_pending, self._report_steps = steps, set()
            named = sorted({j for j, _ in steps}, key=lambda i: tread[i])
            if lost is not None:          # the slide first
                named = [k] + [i for i in named if i != k]
            low = min((j for j, st in steps if st == TYRE_CHANGE_PCT), key=lambda j: tread[j], default=None)
            self._hold(self._wear_builder(tread, named, lost, change, low, state), now, TYRE_KEEP_S, "wear", again=True)

    def _new_tyres(self, tread: list, changed: list) -> None:
        """New tyres (all, or some): the steps of each tyre changed start again from where it now is
        (a tyre not changed keeps what was said of it), and a wear call, report or incident call
        waiting about the old set is not news any more. (The new set's own window call stays.)"""
        self._wear_said = {(i, s) for i, s in self._wear_said if not changed[i]} \
            | {(i, s) for i, s in _steps_under(tread) if changed[i]}
        self._wear_pending, self._report_steps, self._drops = set(), set(), []
        self._drop_tags(("wear", "tyre_report", "incident"), "new tyres")

    def _lap_builder(self, entry: dict, detail: str, variant: str, rivals: dict | None):
        """The rest of the lap call. The lap against the one before and the average are facts of the
        line; the gaps are read again as it is said: each side that was in the call, still the same
        car, with its gap of that moment (and what was gained or lost over the lap), left out once 1 s
        or less; nothing left, the call is dropped."""
        base = {"lap": entry.get("lap"), "variant": variant}
        if variant != "gaps":
            return _fixed(detail, base)
        line = rivals or {}

        def build(ctx):
            if ctx is None:
                return detail, dict(base, gaps=_gap_figures(line))
            live = (ctx.get("state") or {}).get("rivals") or {}
            if self._end:
                live = end_rivals(live)          # the last laps: a car over END_GAP_S away is left out
            parts, figs = [], {}
            for side in ("ahead", "behind"):
                was, r = line.get(side), live.get(side)
                if not gap_part(was, side) or not r or r.get("number") != was.get("number"):
                    continue                     # not in the call, or another car there now
                figs[side] = _gap_figures({side: r})[side]
                part = gap_part(r, side)
                if part:
                    parts.append(part)
            return " ".join(parts), dict(base, gaps=figs)
        return build

    def _wear_builder(self, tread: list, named: list, lost: float | None, change: bool, low, state: dict | None):
        """The wear call: which tyres went below which step, and what a slide took that lap, are
        facts of the line; the tread said is the tread of the moment it is said (and what the plan
        does about a tyre below TYRE_CHANGE_PCT). Dropped if the tyres have been changed since."""
        line = list(tread)

        def build(ctx):
            now_t, st = line, state
            if ctx is not None:
                live = _four(ctx.get("tread"))
                if live is not None and any(live[i] > line[i] + 5.0 for i in range(4)):
                    return "", {"tread_pct": _round_all(live)}
                # (Tread only goes down on a set: never a figure above the line's.)
                now_t = [min(x, y) for x, y in zip(live, line)] if live is not None else line
                st = ctx.get("state")
            advice = change_words(st, low, now_t) if change else None
            return wear_words(now_t, named, lost, advice), {"tread_pct": _round_all(now_t), "lost_pct": lost}
        return build

    def _report_builder(self, tread, temps, peak, cls, cat):
        """The tyre report, from the tread and the temperatures of the moment it is said (cold or hot
        judged on the lap's peak of that moment)."""
        line_t, line_c, line_p = _four(tread), _four(temps), _four(peak)

        def build(ctx):
            tr, tp, pk, k, c = line_t, line_c, line_p, cls, cat
            if ctx is not None:
                live = _four(ctx.get("tread"))
                if live is not None and line_t is not None and any(live[i] > line_t[i] + 5.0 for i in range(4)):
                    return "", {"tread_pct": _round_all(live)}
                tr = [min(x, y) for x, y in zip(live, line_t)] if live is not None and line_t is not None \
                    else live or line_t
                live_c = _four(ctx.get("temps"))
                tp = live_c or line_c
                pk = _four(ctx.get("peak")) if live_c else line_p
                k, c = ctx.get("cls") or cls, ctx.get("cat") or cat
            states = tyre_state(pk or tp, k, c) if tp else None
            return tyre_report_words(tr, tp, k, c, pk), {"tread_pct": _round_all(tr), "temps_c": _round_all(tp),
                                                         "states": states}
        return build

    def _pace_builder(self, mine: list, ahead: dict | None, words: str):
        """The stint pace call: the player's laps are those at the line; the car ahead must still be
        the same car as it is said (else only the sector part, if any, is said)."""
        base = {"ahead": None if not ahead else ahead.get("number")}

        def build(ctx):
            if ctx is None:
                return words, base
            now = self._car_ahead(ctx.get("state") or {})
            same = now is not None and ahead is not None and now.get("id") == ahead.get("id")
            theirs = self.rival_laps.laps(now["id"]) if same else []
            return pace_words(mine, theirs, now["number"] if same else None), \
                {"ahead": now.get("number") if now else None, "same_car": same}
        return build

    def _class_pace_due(self, entry: dict, state: dict, race: bool) -> str:
        """The class pace for the lap call ("Class pace: you're 0.3 off the fastest.", from the engineer's
        state["class_pace"]: racepace.py), or "" when it is not due: only in a race, with the pace calls
        on, from lap CLASS_PACE_FROM_LAP, every CLASS_PACE_EVERY laps at most (the same words again only
        after CLASS_PACE_SAME_LAPS), and never on a stint pace call's line (it has its own pace call)."""
        lap = entry.get("lap") or 0
        if not (race and self.pace_calls) or lap < racepace.CLASS_PACE_FROM_LAP or entry.get("pitted"):
            return ""
        if (lap - self._stint_start_lap + 1) % PACE_EVERY == 0:
            return ""
        words = racepace.class_pace_words(state.get("class_pace"))
        if not words:
            return ""
        if self._class_said is not None:
            was, said = self._class_said
            if lap - was < racepace.CLASS_PACE_EVERY or (said == words and lap - was < racepace.CLASS_PACE_SAME_LAPS):
                return ""
        return words

    @staticmethod
    def _fastest_in_class(entry: dict, state: dict, earlier: list[float]) -> bool:
        """The lap just done (a clean lap that counts, from lap 2) is quicker than every other car of
        the player's class has gone (their best laps on the timing rows) and than the player's own
        clean laps before it: the fastest lap in the class. False with no other class car's best."""
        t = entry.get("lap_time_s")
        if not t or not entry.get("clean") or entry.get("pitted") or entry.get("invalid") or (entry.get("lap") or 0) < 2:
            return False
        p = state.get("player") or {}
        cars = state.get("cars") or []
        me = next((c for c in cars if c.get("id") == p.get("id")), None)
        if me is None:
            return False
        others = [c["best_lap_s"] for c in cars if c.get("cls") == me.get("cls") and c.get("id") != me.get("id")
                  and isinstance(c.get("best_lap_s"), (int, float)) and c["best_lap_s"] > 0]
        return bool(others) and t < min(others) and t < min(earlier, default=math.inf)

    def _gap_trend(self, state: dict, me, now: float, race: bool, quiet: bool) -> None:
        """The gap to the class car ahead and behind, every update, into the sliding window
        (racepace.GapTrend), and a steady trend held to be said ("Closing 0.4 a lap on the car ahead,
        gap 2.1."). Followed only in a race, on the same lap, neither car in the pit lane, with a gap
        from the game or the app's estimate (not quiet: the start, a yellow, the finish, the pit lane).
        Said only with the gap calls on, out of a race's first laps and the laps the pit calls need,
        within TREND_AHEAD_S of the car ahead or TREND_BEHIND_S of the car behind and over GAP_MIN_S,
        one at a time, not again for the same car the same way within TREND_REPEAT_S (the other way
        TREND_REVERSE_S), nor within TREND_AFTER_GAPS_S of the lap call's gaps or while they wait."""
        rivals = state.get("rivals") or {}
        pace = self.rival_laps.pace(me.id)
        avg = (state.get("player") or {}).get("avg_lap_s")
        self._lap_s = pace or (avg if isinstance(avg, (int, float)) and avg > 0 else None) or me.best_lap_s or me.last_lap_s
        out = {}
        for side in ("ahead", "behind"):
            r = rivals.get(side) or {}
            follow = bool(race and r and not quiet and not r.get("in_pit") and not me.in_pit
                          and r.get("gap_s") is not None and (r.get("laps_apart") or 0) == 0
                          and r.get("gap_from") in ("game", "estimate"))
            self._trend.note(side, now, r.get("number") if follow else None, r.get("gap_s") if follow else None,
                             r.get("gap_from"))
            t = self._trend.trend(side, now, self._lap_s) if follow else None
            if t is None or t["closing_s_per_lap"] is None:
                continue
            out[side] = {"number": r.get("number"), "closing_s_per_lap": round(t["closing_s_per_lap"], 2),
                         "steady": t["steady"], "span_s": t["span_s"]}
            if not t["steady"] or not self.gap_calls or self._early or self._stop_near(state):
                continue
            gap = t["gap_s"]
            if gap is None or gap <= GAP_MIN_S or gap > (TREND_AHEAD_S if side == "ahead" else TREND_BEHIND_S):
                continue
            way = 1 if t["closing_s_per_lap"] > 0 else -1
            last = self._trend_said.get(side)
            if last is not None and last[0] == r.get("number") and \
                    now - last[2] < (TREND_REPEAT_S if last[1] == way else TREND_REVERSE_S):
                continue
            if now - self._gaps_said_at < TREND_AFTER_GAPS_S or any(
                    h.tag in ("trend", "endgap") or (h.tag == "lap" and (h.figures or {}).get("variant") == "gaps")
                    for h in self._held):
                continue
            self._hold(self._trend_builder(side, r.get("number"), way), now, TREND_KEEP_S, "trend")
        self._trend_state = out

    def _trend_builder(self, side: str, number, way: int):
        """The gap trend call, worded as it is said: the same car still on that side, its trend still
        steady the same way, the rate and the gap of that moment; else dropped."""
        base = {"side": side, "number": number, "way": way}

        def build(ctx):
            now = self._last_t if self._last_t is not None else 0.0
            t = self._trend.trend(side, now, self._lap_s)
            if ctx is not None:
                live = ((ctx.get("state") or {}).get("rivals") or {}).get(side) or {}
                if live.get("number") != number:
                    return "", dict(base, now=live.get("number"))
            if not t or not t["steady"] or t["car"] != number or t["closing_s_per_lap"] is None \
                    or (1 if t["closing_s_per_lap"] > 0 else -1) != way:
                return "", base
            gap = t["gap_s"]
            if gap is None or gap <= GAP_MIN_S:
                return "", dict(base, gap_s=gap)
            return racepace.trend_words(side, t["closing_s_per_lap"], gap), \
                dict(base, closing_s_per_lap=round(t["closing_s_per_lap"], 2), gap_s=gap, span_s=t["span_s"])
        return build

    def _pit_cycle(self, state: dict, now: float, race: bool, over: bool) -> None:
        """The pit cycle result (state["pit_cycle"]["result"], pitcycle.PitCycle): held once for each
        result, in a race with the gap calls on, to be said by the rules of every held call (never in
        the pit lane, on a straight, not in a fight); worded again as it is said, from the gap then."""
        r = (state.get("pit_cycle") or {}).get("result")
        if not r or not race or over or not self.gap_calls or r.get("id") in self._cycle_made:
            return
        self._cycle_made.add(r["id"])
        self._hold(self._cycle_builder(r), now, CYCLE_KEEP_S, "cycle")

    def _end_gap(self, state: dict, now: float, race: bool, over: bool) -> None:
        """The catch-or-defend call (state["end_gap"]["result"], endgap.EndGap): held once, in a race
        with the gap calls on, to be said by the rules of every held call (never in the pit lane, on a
        straight, not in a fight); worded again as it is said, from the gaps then. A lap call's gaps
        waiting as it is held are dropped: it says them."""
        r = (state.get("end_gap") or {}).get("result")
        if not r or not race or over or not self.gap_calls or r.get("id") in self._endgap_made:
            return
        self._endgap_made.add(r["id"])
        for h in [h for h in self._held if h.tag == "lap" and (h.figures or {}).get("variant") == "gaps"]:
            self._held.remove(h)
            self._dropped(h, ENDGAP_WHY)
        self._hold(self._end_gap_builder(r), now, ENDGAP_KEEP_S, "endgap")

    @staticmethod
    def _end_gap_figures(r: dict) -> dict:
        return {"sides": [{k: s.get(k) for k in ("side", "number", "rate_s")} for s in r.get("sides") or []],
                "gaps": dict(r.get("gaps") or {}), "outcomes": dict(r.get("outcomes") or {}),
                "laps_left": r.get("laps_left")}

    def _end_gap_builder(self, made: dict):
        """The catch-or-defend call, worded as it is said: the same call still standing (endgap.EndGap
        keeps it while a side is still under 30 s, its car the same, out of the pit lane), with the gaps
        of that moment; else dropped."""
        rid = made.get("id")

        def build(ctx):
            if ctx is None:
                return made.get("words") or "", self._end_gap_figures(made)
            live = ((ctx.get("state") or {}).get("end_gap") or {}).get("result")
            if not live or live.get("id") != rid:
                return "", {"id": rid}
            return live.get("words") or "", self._end_gap_figures(live)
        return build

    @staticmethod
    def _cycle_figures(r: dict) -> dict:
        return {"rival": (r.get("rival") or {}).get("number"), "outcome": r.get("outcome"), "first": r.get("first"),
                "before_s": r.get("before_s"), "gap_s": r.get("gap_s"), "net_s": r.get("net_s")}

    def _cycle_builder(self, made: dict):
        """The pit cycle call, worded as it is said: the same result still standing (both cars out of
        the pit lane, the gap known), with the gap and the net seconds of that moment; else dropped."""
        rid = made.get("id")

        def build(ctx):
            if ctx is None:
                return made.get("words") or "", self._cycle_figures(made)
            live = ((ctx.get("state") or {}).get("pit_cycle") or {}).get("result")
            if not live or live.get("id") != rid:
                return "", {"id": rid}
            return live.get("words") or "", self._cycle_figures(live)
        return build

    @staticmethod
    def _stop_near(state: dict) -> bool:
        """The laps the old gap call kept quiet for the pit calls: a stop due this lap or next ("Box
        next lap.", "Box this lap."), "Box now", a failed tyre, a puncture, or a wheel or the bodywork
        off (lostparts.py)."""
        stop = state.get("next_stop") or {}
        until = stop.get("laps_until")
        if stop.get("phase") == "box" or (until is not None and until <= 1 and stop.get("phase") in ("run", "box")):
            return True
        tyres = state.get("tyres") or {}
        dmg = state.get("damage") if isinstance(state.get("damage"), dict) else {}
        return bool(tyres.get("failed") or tyres.get("punctured") or dmg.get("major"))

    @staticmethod
    def _car_ahead(state: dict) -> dict | None:
        p = state.get("player") or {}
        cars = state.get("cars") or []
        mine = next((c for c in cars if c["id"] == p.get("id")), None)
        if not mine:
            return None
        return next((c for c in cars if c["cls"] == mine["cls"] and c["class_place"] == mine["class_place"] - 1), None)

    def note_laps(self, snap) -> None:
        """Every car's completed laps (for the stint pace against the car ahead): called every update.
        The one rule for another car's laps (rivallaps.py): no opening lap, none through the pits, under
        a full-course yellow or nearly stopped on, none the game did not count, none far off the car's
        pace, and a driver change starts the car's laps again."""
        self.rival_laps.update(snap.cars, full_course_yellow(snap),
                               not_live=snap.player_id if not_driven(snap) else None)

    def _retirements(self, snap, me, now: float, multi: bool, over: bool) -> None:
        if self._race_t0 is None:
            self._race_t0 = now
        present = set()
        for c in snap.cars:
            present.add(c.id)
            rec = self._seen.get(c.id)
            if rec is None:
                # Already out when first seen (the app started mid-race): old news, listed not said.
                rec = self._seen[c.id] = {"number": c.number, "cls": c.cls, "out": c.out, "place": None}
                if c.out:
                    self._out.append({"number": c.number, "cls": c.cls, "reason": c.out, "at_s": None,
                                      "class_place": None, "mine": c.cls == me.cls})
            rec["last"] = now
            if c.out and not rec["out"]:
                rec["out"] = c.out
                self._retired(c.id, c.number, c.cls, c.out, rec["place"], me, now, multi, over)
            elif not c.out:
                rec["place"] = c.place
        for cid, rec in self._seen.items():
            if cid not in present and not rec["out"] and now - rec.get("last", now) > GONE_S \
                    and now - self._race_t0 > OUT_AFTER_S:
                rec["out"] = "left"
                self._retired(cid, rec["number"], rec["cls"], "left", rec["place"], me, now, multi, over)

    def _retired(self, cid, number, cls, reason, overall_place, me, now: float, multi: bool, over: bool) -> None:
        if cid == me.id or over:
            return
        cls_place = None
        if overall_place is not None:
            same = sorted((r["place"] for k, r in self._seen.items()
                           if r["cls"] == cls and r["place"] is not None and (not r["out"] or k == cid)))
            cls_place = same.index(overall_place) + 1 if overall_place in same else None
        self._out.append({"number": number, "cls": cls, "reason": reason, "at_s": round(now, 1),
                          "class_place": cls_place, "mine": cls == me.cls})
        if self.out_calls and cls == me.cls:
            self._hold(out_words(number, reason, cls_place if multi else overall_place, multi), now, 180.0,
                       figures={"number": number, "reason": reason, "class_place": cls_place})
