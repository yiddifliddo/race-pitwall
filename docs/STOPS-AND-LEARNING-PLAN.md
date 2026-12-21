# Stops, race recording and pit-time learning plan (for 0.7.3)

**Plan, partly built.** Written on 18 December 2026 for the project owner and
for whoever builds it. It folds in the owner's decisions after 0.7.1 and an
adversarial review of the first draft. In 0.7.3, items 1 to 5, 8 and 9 of the
work list below are in the code (marked **Done**, with what was built
differently); items 6 and 7 (the Stops screen's rows, the API behind them and
the radio lines) are left for a later release, and the `/stops` page says the
screen is coming. Where this plan names a line of today's code, it is to show
where the new work joins. How the pit times learnt are worked out now is in
[STRATEGY.md](STRATEGY.md#pit-times-learnt).

The owner's decisions this plan follows:

1. Record every race and learn pit times (every car's stops, per track and
   class) as extra context for Bernie, the undercut and rejoin sums, and
   Claude.
2. A fourth screen, **Stops**: who pitted and what for (tyres and compound,
   fuel, repair, driver swap, penalty), with times. Best guesses are clearly
   marked as guesses.

The touch tab bar that reaches the new screen is in
[TOUCH-TABS-PLAN.md](TOUCH-TABS-PLAN.md). How the Stops picture reaches
teammates is in [TEAM-LINK-PLAN.md](TEAM-LINK-PLAN.md).

## Goal

- Every rival stop in a race is timed and written down: when, how long the car
  stood, how much time it lost, and what it probably had done.
- After each Le Mans Ultimate race, the game's own results file is read (never
  written) and used to check those guesses and to measure the stops properly.
- Over many races the app learns, per track and class, what a pit stop costs:
  the pit lane, refuelling, four tyres, two tyres, a driver swap. These
  measured figures replace today's fixed guesses (a rival "stands 30 s",
  rejoin.py `RIVAL_SERVICE_S`).
- The undercut, the cover, the rejoin sums, Bernie and Claude all use the
  measured figures.
- Nothing is ever claimed as seen when it was guessed. A guess is never learnt
  from.

**Corrected on 18 December 2026.** LMU has no safety car and no working
full-course yellow: it has local yellow flags only, and they do not slow the
field. This plan first said LMU neutralises with full-course yellows, and the
app took a yellow in all three sectors for one. At Barcelona on 18 December
2026 that called stops cheap and switched the undercut off with every car at
racing speed. So in this plan "FCY" (a full-course yellow: the game has the
whole field slowed) is something only iRacing has, with its pace car. Only the
source can say one is out (`extra["full_course_yellow"]` is `True`,
`model.full_course_yellow`); it is never read from the flag or the sector
lights. In LMU a visit's FCY flag is always false, and three lit sectors are
three local yellows. The "yellow windows" of the results-file check are a
different thing: spans where the whole field was slow, measured from the lap
times. In LMU those are a pile-up everyone slowed for, or a league running its
own full-course yellow by hand.

## What the driver sees

### The Stops screen (`/stops`)

A new page, `web/stops.html`, reached from the tab bar on every screen (Main,
Pit, Stops, Review).

**As built (0.7.3):** the page and its tab are there, but it only says the
Stops screen is coming (the Pit tab still carries the pit call). Everything
else in this section is left for a later release (work list item 6).

**Top strip:**

- Class chips, and a sort switch: **Near me** or **Position**.
- The pit-time summary with where each figure came from, for example:
  "Pit lane 31 s (measured, 9) · full fuel ~38 s · 4 tyres +15 s · 2 tyres
  +7 s".
- A fuel badge, one of:
  - "Fuel seen";
  - amber "Fuel hidden on this server: what-for is a best guess";
  - "iRacing: other cars' fuel and tyres are best guesses".

**Rows.** In "Near me", our car is pinned at the top, then cars in our class by
gap (those within about 75 s first), then the rest. Each row shows:

1. Position in class and car number.
2. Gap.
3. Now: "Tyres 14 laps, MEDIUM", or amber "IN PIT 0:23" with a stand clock (no
   animation), "OUT LAP" or "GARAGE".
4. Last stop: "L23 · stood 41 s · lost 72 s".
5. Chips: FUEL 100% (or ENERGY ~60%? for virtual-energy classes),
   4 TYRES → SOFT, 2 TYRES LEFT, KEPT, DRIVER, REPAIR?, PEN S&G 10 s.
6. Next stop due, with a letter saying where the figure came from.
7. Stops left: "2 (1-2) est.".

Chips use words, never single letters: "2 TYRES LEFT", not "2 TYRES (L)",
because "(M)" on the same row means a compound.

How sure each fact is:

| Look | Meaning |
|---|---|
| Solid chip | Seen in the game's data |
| Dashed chip, grey italics, "?" | Best guess |
| Green tick | Checked against the game's results file |
| Red strike | The guess was wrong |

**Drawer.** Tap a row to see every stop that car made, each with its "why" in
plain words ("stood 41 s; a full fill takes about 38 s; so tyres probably
kept").

**Glance mode.** A switch remembered on each device (in the browser's
localStorage), or the address `/stops?glance=1`. It shows four rows only (the
class car ahead, the one behind, and the next two due to stop) at double size,
no drawer, the fuel badge and the tab bar. It is never switched on by screen
width, because a tablet held upright is as narrow as a phone. The tab bar
always stays.

**After the race:** a card, "Checked against the game's results", with how
many guesses were right. Review gets a Stops section for each race.

**Pit screen:** only one new thing, an amber "#12 ahead IN PIT" in the alerts
row.

### On the radio

**Not built in 0.7.3** (work list item 7): none of the rival-stop lines below
is said yet.

Rival stop calls are information calls, so they go through radio.py's
information queue like every other one. That queue already waits for a
straight, spaces calls out, holds back near other cars and in packs, stays
quiet under a full-course yellow (iRacing) and at the start and finish, and re-words
LIVE-tagged lines when they are finally said.

- At most one rival-stop line a lap.
- None from our own box call to our pit exit.
- Only for the class car directly ahead or behind (within one stop's loss),
  and the undercut or cover target.
- Only for facts that were seen, or guesses marked strong. Weak guesses are
  never spoken.
- Rivals "boxed"; the word "box" on its own is kept for our own calls.

Example lines:

- "#12 ahead has boxed."
- "#12 out. 41 seconds. Fuel only, best guess."
- "#7 behind: driver change."
- "#12 long stop, 70 seconds. Repair, probably."
- After our own stop: "Three ahead still to stop."

An Options switch turns them off. An on-demand Stops key (and a Stream Deck
icon, through `/api/key`) reads out the nearest stops when asked.

### Options and Review

- Options shows the results folder as "found" or "not found", with a box to
  set it by hand. The path itself is never shown in logs or the API.
- Review gets **Learn from past races** (see "Learning from past races") and
  **Check now** (look again for the results file of a race just finished).

As built (0.7.3): the results folder is in the start window and on the Setup
page ("Found" or "Not found" and how; a grey "Found automatically, nothing to
set" in the box when the app found it itself). **Learn from past races** is on
the Setup page (in its **Pit times learnt** panel) and in the start window,
not on Review. **Check now** is not built.

## How it works

### 1. Recording live (`stopwatch.py`, one visit tracker)

There is one tracker of pit visits, not two. `undercut.Stints` already follows
each car into and out of the pit lane, and keeps doing so. It gains these
fields per visit: lane entry time, box arrival, box departure, lane exit, the
game's scoring step, an FCY flag (at entry or at any time in the visit;
iRacing only, see the correction above), a
local yellow in the entry sector (in LMU that is any lit sector the car is in,
all three lit included), and garage (`mInGarageStall`, or a visit over
300 s).

**A car standing in its box when first seen in the pit lane** (added 18
December 2026). A saved race resumed, a tow or a reset to the pits puts a car
in its box without it driving in: the game says "not in the pits" for one
update with the car at 0 mph, then "in the pits". Up to then the app took that
for a pit entry it had witnessed. At Barcelona on 18 December 2026 it wrote
the driver's own such visit down as a witnessed stop with a 13 s pit lane,
timed only from when the car was first seen. Now Stints marks the visit `unseen` (the car is under 3
mph, `rejoin.STANDING_KPH`, in the update it is first seen in the lane, and the
clock is known). The stint ends there and the visit is "partial" and counted;
it has no stand time, the tyres are not known afterwards (age 0, shown as
"age?"), it is never a drive-through, and it is left out of the class's stint
lengths. FieldStops does not make it a stop: it is not in `stops`, not written
to the stops file and not numbered, so nothing is learnt from it; it is kept
only as the car's last visit, with the verdict "partial" and no lane time.
Because it is not in the file, a restart after it resumes that car's stint
from its last recorded stop. The driver's own pit log keeps the stop with
`entry_seen` false, and the lane measuring and the repair-rate learning skip
it.

At lane exit, Stints hands the visit to a new `stopwatch.FieldStops`, which
adds the evidence below and a **provisional** verdict. Three seconds later,
once the fuel reading after the stop is in, the verdict becomes **final**.
Stints applies the tyre age only from the final verdict, and applies it again
if a later revision (the results-file check) changes it.

For each stop it records:

- Car id, number, class, car model, stop number and lap. The stop number is the
  app's own count of visits where the car stood. A car first seen mid-race (we
  joined late, or the app restarted) starts from the game's `mNumPitstops` and
  is marked "seen from lap X".
- How long it stood (`stand_s`), plus one scoring step, because the stand can
  only be timed to the game's scoring update, not to the app's 0.1 s loop. If
  the game fills `mPitState` 3 ("stopped") for other cars, that span is
  preferred.
- Lane time and lane loss, for the car and for its class.
- Drive-through: stood under 1 s.
- `pit_request_seen`: the car showed `mPitState` 1 ("request") before it
  turned in. Recorded but not used until a real race shows the game fills it
  for other cars. (The SDK header lists 0 none, 1 request, 2 entering,
  3 stopped, 4 exiting.)

**Fuel.** From `mFuelFraction` (0 to 255; the SDK says "fuel or battery").
Before = the last reading on track; after = the reading at exit + 3 s. The fill
is the difference. For virtual-energy classes the energy share is used when the
source gives it, because that is what sets the stand time. The game's web
standings may also carry fuel; that is not assumed. The first live race writes
the standings field names into the stops file header (names of drivers
removed), and only then is a field used. `fuel_visible` is true, false or
unknown.

**Tyres.** Compound and wear before and after, from the car's telemetry slot
(`_compounds` already scans the slots; whether other cars' slots are filled is
still to be seen live). A rise in any wheel's wear reading of more than 0.005
means that wheel was changed. Wear reads all zero means "not known".

The threshold is 0.005, not 0.05. Over 3,712 stops in the owner's results files
with wear on both sides, 145 rose by more than 0 but less than 0.05, and 20 of
those also changed compound, so they were certainly new tyres (short stints:
tyres at 0.97 come back at about 0.995). Wear never rises without a stop: only
18 of 97,136 clean lap pairs rose by more than 0.003.

**Driver change.** The driver name at entry differs from the one at exit, or a
DriverChange line is in the game's message stream. Only true or false is
stored. No name and no hash of a name is ever written.

**Penalty.** The penalty count drops during the visit, and/or a "served" line
is in the message stream in that window. The kind and seconds come from the
earlier "received" line for the same car.

**Damage since the car's last stop.** The number of contacts and the largest
force naming that car, "new suspension damage" or "new engine damage" lines,
and a rise in dents where the slot is filled.

**The message stream.** The game's message stream gives only the lines added
since the last scoring update, not a rolling buffer, and penalties.py notes
these lines are not yet seen live. So:

- The app reads at 10 Hz and can see the same lines twice: lines are deduped by
  (time, text).
- A late update can miss lines, so the stream is evidence, never the only
  proof.
- Lines are parsed by the car's slot number in brackets, never by the name
  (some online names are all lower case):
  `\((\d+)\) reported contact \(([\d.]+)\)` and
  `\((\d+)\) reports new (suspension|engine) damage`.
  Names are dropped as the line is parsed.
- The stops file header records which kinds of line were ever seen live.

### 2. The verdict: what was the stop for?

Each stop gets a verdict: tyres 4, 2, 0 or not known; how sure (seen, guess,
or checked); strength (strong or weak); the "why" words; the expected stand;
and what was left over.

In order:

1. **Seen.** The compound changed, or wear rose: tyres are seen.
2. **Explained by the stand time.** Expected stand = base + fill rate × fill
   (+ driver swap beyond the part hidden under the fuel) (+ penalty seconds).
   With no fuel reading, the fill is estimated from laps since its last fill
   × the class's burn, and marked as estimated. Then:
   - With damage evidence, a repair takes the leftover time first. Tyres are
     then "not known" unless the leftover is more than the repair estimate plus
     0.6 × a four-tyre change.
   - Otherwise: leftover at least 0.6 × a four-tyre change → 4 tyres (guess);
     0.25 to 0.6 × → 2 tyres (guess, shown "tyres?" until a two-tyre time has
     been learnt); below that → tyres kept (guess).
   - Under 1 s → drive-through. A 1 to 15 s stand with no fill and a penalty
     served → penalty, not service.
   - No pit-time model yet → "not known", never a guess.
3. **Pace check** (new tyres judged from lap times after the stop): a
   tie-breaker only, and off until the results-file checks show it helps.
4. **Tyre age** after the verdict:
   - 4 or 3 tyres → 0 laps;
   - kept → carries on;
   - 2 → halved, and the axle or side is recorded;
   - not known → 0, flagged "age?". The undercut and cover then widen their
     tyre-fade spread for that car and never make a confident offer on it.

A long fuel-only stand can outlast a short fill with tyres. That is why the
verdict always works from the expected stand for that car's fill, never from
the stand time alone.

**Our own stop** keeps the rich pit-log record it has today, plus a short "own"
row in the stops file with the tyres and fuel seen.

### 3. After each LMU race: the results file (`results_xml.py`, read-only)

LMU writes an XML results file per session into its `UserData\Log\Results`
folder. The app only ever reads it.

**Finding the folder**, in order:

1. The `lmu_results_dir` setting.
2. The running "Le Mans Ultimate" process's own path (asked for with the
   smallest Windows right, query-limited information), plus
   `UserData\Log\Results`.
3. Steam's library list (registry plus `libraryfolders.vdf`), choosing the
   library whose Results folder holds files ending `R1.xml`. A PC can have two
   LMU folders (one may hold only a Plugins folder), so the first one found is
   not good enough.

The path stays in settings.json only. Options shows "found" or "not found".

**When it is read.** At race end (finished + 60 s, a move away from the race
session, or the game gone), an entry goes into `logs\pending-results.json`:
the lap log's stamp, track, class, session start time and the player's lap
times. A low-priority thread looks at the pending list every 10 s while no
session is live, at every app start, and when Check now is pressed. An entry
expires after 7 days with "Results file not found". This covers the driver who
sits in the menu, quits straight away, or starts another race.

**Reading safely.**

- Only a file whose size has not changed for 3 s, opened read-only in binary.
- Files over 64 MB are refused (the largest real one is 6.3 MB).
- Files with DOCTYPE or ENTITY in the first 4 KB are refused. Python 3.13's
  parser already limits entity expansion and never fetches outside entities,
  so this is a second guard.
- A parse error means "not readable yet", and it is tried again later.

**Matching the race.** Lap times decide it. In a real check, the 18 lap times
in one of the owner's lap logs matched one car in the results file 18 of 18
within 0.01 s, and every other car 0. So:

1. 80% or more of the player's logged laps within 0.01 s of one driver's lap
   times, with every other car well below. That picks both the file and our
   car. It needs no new field, so it also works for old lap logs.
2. The track: the file's TrackVenue or TrackCourse (layout tracks), normalised,
   equals the live track.
3. Tie-breakers: lap start times agree, then the race date and time within
   15 minutes.
4. Two files pass: the higher score wins. None pass: "not found".

Other cars are matched by car model and number, else by slot ids from the
stream.

**What is taken from it, per car** (no names; a driver swap is only its lap):

- A local reference lap: the median of up to 3 clean laps before the in-lap
  and 3 after the out-lap, so fuel, tyre and track changes cancel out. The
  race median if there are too few.
- **Yellow windows.** The results files have no full-course-yellow marker at
  all (none of "yellow", "caution", "safety" or "full course" outside a few
  chat lines in 119 files). So yellows are found from the field: any time span
  where the field's median lap is more than 1.15 × its reference lap. A stop
  whose in-lap or out-lap touches one is marked FCY and kept out of lane and
  total-loss learning. It still counts for the stand parts. (In LMU such a
  window is not the game's doing, as it has no full-course yellow: it is the
  whole field slow for a pile-up, or a league's own full-course yellow run by
  hand. The mark only keeps the stop out of the learning.)
- Per stop: the in-lap, the time in, the total time lost (in-lap + out-lap −
  2 × reference), fill (fuel and energy, plus 2 × the median used per lap),
  tyres per wheel (rise over 0.005; compound change), driver swap, penalty
  served, garage or retirement, and a second visit when two pit-flagged laps
  come in a row.

Known file facts that the reader relies on: a lap's time stamp is the lap
start; fuel, energy and wear are end-of-lap readings; the Pitstops count is
unreliable; on servers with "CFV 2" the file hides fuel, energy and wear.

**Written to** `logs\<track>\<stamp>-results.json` for a live race, or
`logs\<track>\results\<file name>.json` for a past race read by backfill, with
the lap log linked when lap times match one.

**Checking the live guesses.** Each live stop is paired with the file's stop on
the same car within one lap. The check block records tyres right, wrong or
unknown, fill error, swap and penalty right, and totals for Review. The best
pit-lane sample of all comes from here: total loss minus the live stand. With
CFV 2 the check covers stop laps, total loss and compounds only.

### 4. Learning (`pitbook.py`)

**Pit lane, per track and class.** stoptime.py's `LaneBook` stays the only
code that writes the `pit_lane` block. Today it loads only its own lists and
writes the whole block back, so a second writer's lists would be wiped on our
next stop, and could wipe ours. So LaneBook learns to load, keep and save every
list, and pitbook calls `LaneBook.add_field(...)`. New lists: other cars' live
lane losses, drive-through losses, and results-file losses. Each sample is
tagged with where it came from: offline AI, online, or our own.

Which lane figure is used, in order:

1. Our own measurement, when two agree.
2. Results-file and drive-through samples (3 or more within the agreement
   window). As built, else the stand book's pit lane for the track and class.
3. As built: one stop of our own that nothing agrees with yet.
4. Other cars' live samples.
5. Assumed.

Outliers are dropped (median absolute deviation); the last 20 are kept.
Excluded: FCY, local yellow, garage visits, penalties other than drive-throughs,
spins or offs on the in-lap or out-lap, and a visit whose pit entry was not
seen (the car first seen in the lane or standing in its box).

**Stand parts, per game and class**, in `logs\stand-book.json`: base time, fill
rate, four tyres, two tyres, driver swap, the number of samples, the spread,
and how many came from each source. Per-track figures are layered on top once a
track has 5 or more labelled stops; until then the class-wide figures are used.
(Lane and stand cannot be split from totals alone, and at a track where every
stop is a full fill, fuel cannot be told from the fixed time. Pooling across a
class's tracks fixes that.)

- Starting figures: for our own class, the game's own pit estimate, which the
  app already reads from LMU's pit-stop estimate (fuel, energy, tyres, damage,
  swap) and its pit timing screen. Crew timing is a game rule for the whole
  class. For other classes: today's assumptions in plans.py.
- Fill rate, tyres and swap can also be learnt from differences between stops
  at the same track in past results files, because the lane cancels out. The
  base only comes from live stand times.
- A robust fit (three rounds, outliers beyond three MADs dropped). The fill
  rate is not fitted when the fills seen are too alike (spread under 0.3 of a
  tank).
- Only seen or checked stops are learnt from. Never guesses. A stop line
  with `final_from_exit` true is skipped: no reading was taken after the
  lane exit (its slot went to another car, or the car left or was back in
  the pit lane, within 3 s), so its fuel after is dropped and its fill is
  only an estimate.
- iRacing: service is believed to refuel and change tyres at the same time, so
  its stand is fitted as max(fuel, tyres) + base, from our own iRacing stops.

**Stint lengths, per track, class and race kind:** first-stop lap, fuel stint
and tyre stint, from stops and results files, then from today's `field_stops`
in lap rows. Today's exclusions stay.

**As built (0.7.3).** `pitbook.py` keeps the stand book; the module notes there
are the full rules, and [STRATEGY.md](STRATEGY.md#pit-times-learnt) the short
form. Changed from the design above:

- The crew timings (a whole fill, four tyres, two tyres, a swap, a repair, the
  base) stay class-wide across tracks: a crew works the same everywhere. What
  a track gets of its own, once it has 5 stops that fit, is its fixed part
  (the pit lane and the base together) and, where drive-throughs or live stand
  times split the two, its pit lane alone.
- The fit: a stop's loss = the track's fixed part + the fill's time x the
  share filled + four tyres + two tyres, every track of the class fitted
  together. A first line through the lower middle of the stops (35%), the
  stops near the densest half of what is left kept (the shorth), then three
  rounds of least squares dropping stops beyond three MADs. It needs 3 stops
  to spare over what it fits. The fill's time is fitted only with fills 0.3 of
  a tank apart; a tyre time only with stops both with and without tyres; one
  that cannot be fitted is held at its starting figure. A swap is the middle of
  the largest group of short-fill swap stops that agree; a repair the middle of
  what stops after contact took over their expected time.
- The base of a stand comes from live stand times, else from a track's fixed
  part less its pit lane as drive-throughs measured it (that one is used only
  for a whole stop, never for a stand).
- AI and online: once a class has 5 online or own stops they are fitted on
  their own (the owner's answer to question 2); the AI's stops then only fill
  in the fill's time while the online ones cannot show it, and a tyre time is
  never the AI's. Fewer than 5: every stop together.
- How sure: each figure carries its stops, its give or take and a word (high,
  medium, low); only medium and high are used. A tyre time the stops cannot
  show on its own is kept beside each track's fixed part it was fitted with
  (from 2 stops a side), so a whole stop there adds up; on 4 stops a side or
  fewer its give or take is widened to half the gap to its starting figure
  (half that at 5, none from 6), on the side that is unsure at that track:
  the stops with tyres (`se`), or, where the stops without tyres were the
  fewer, a stop with no tyres only (`se_without`).
- Two tyres (`View._service`): the four-tyre time is never changed by the
  two. Against a learnt four, two tyres take their own time only while it is
  the shorter, else 0.45 of that four. Against a four that is only the
  starting figure, two tyres keep the time and give or take the stops gave,
  even where that is longer than the assumed four; the four is not raised.
- The figures in the file carry the version of the sums (now 6, `sums`); a
  book from older sums is worked out again from its stops. The Engineer reads
  a copy made once a session. A book that cannot be read never stops a race:
  the game's own and the assumed figures are used, and the Setup page says so.
- iRacing: not built. iRacing writes no results file, and the learnt figures
  are not put into an iRacing pit model (service there runs fuel and tyres
  together). Left for later.

**Known limits, as built.**

- At a track where every stop seen took four tyres, a four-tyre stop there is
  right, but a stop with no tyres can read long until a stop with no tyres is
  seen there.
- A tyre time seen on only one stop is not used on its own.
- Where no four-tyre time is learnt, two tyres keep the time the stops gave,
  even if that is longer than the assumed four-tyre time; the four-tyre time
  is never raised.

### 5. Feeding the sums

- **A rival's stop time** = lane + expected stand for its next service ±
  spread, replacing the fixed 30 s ± 10 s. The next service is: fuel to the
  finish or a full tank, tyres if its tyre stint is due, and a swap if it is a
  team car. A car standing in its box now is judged on the stop under way, not
  its next one. The lane is the same pit lane figure the player's own stop is
  costed with, for every car, so the lane cancels out of every sum that sets a
  rival's stop against the player's (the undercut, the risk from behind, the
  cover, the rejoin field). The whole stop learnt for the track (lane and
  stand together) is shown, never used in a sum.
  **As built:** the learnt stand comes after what was seen today: the car's own
  stops this race, then its class's this session, then the stand book, then
  earlier races' lap logs, then the 30 s assumed. With its next service's tyres
  not sure, its give or take is widened by half a four-tyre change.
  **Left for a later release:** the lane as the car's own earlier lane this
  race when it is known (its box position changes its lane time). Not built.
- **The cover.** Today a car behind counts as "boxed" once it has stood about
  16 s (`COVER_STAND_SHARE` × the tyre change time), so a 38 s fuel-only stop
  wrongly counts. New rule: it counts once it has stood longer than its
  expected stand with no tyres (for its likely fill) plus 0.6 × a four-tyre
  change. Below that it is "in the lane", as today. After it leaves, the
  verdict decides: tyres changed (seen or strong) means it reacted; kept or not
  known means it did not. A splash or a fuel-only stop never counts.
- **The undercut** uses the corrected tyre age. A car marked "age?" is never a
  confident target.
- **A rival's fill** in the cover: the measured fill × its class tank when fuel
  is visible, else as today. **Left for a later release:** not built. The
  cover still takes a rival's fill as it did before (its burn a lap × its
  stint's laps, else the player's own fill).
- **Stops left** = ceil((laps left − laps on the tank) ÷ stint length), with a
  low-high range, marked "est.". As built, the stint length is the car's own
  this race, else its class's this race, else the fuel stint learnt for the
  class at this track, else a tank's laps (the player's class).
- **Bernie and Claude** read all this through the existing `ask_payload`
  `rival_stops`, extended with a stops summary: 6 cars in our class (3 places
  either side) plus the undercut or cover target, short keys, and the pit
  model (lane and stand parts with where they came from and how many samples),
  plus `fuel_visible`. A test keeps it under 1.2 KB. The existing "class rival
  #n pitted" trigger for Claude stays under the strategist's minimum interval.
  **As built:** a block of its own, `pit_book` (`pitbook.prompt_block`): the
  learnt pit times of our class at this track, each as [seconds, stops, where
  from], the stint lengths, and the stops so far of the class cars around by
  number (3 places either side, and the undercut or cover target), never over
  1,200 bytes as it is sent, with no names.

### 6. Learning from past races (backfill)

A **Learn from past races** button on Review reads the old results files
already on this PC (119 at the time of writing) and builds the results files,
the books and the lap-log links from them.

- The button works only from this PC (like Updates and the Stream Deck setup),
  never from a tablet.
- It is refused while a game process runs or a session is live.
- It reads one file at a time, read-only, at below-normal priority.
- Samples from offline AI races are tagged as such, and the figures show the
  split (AI or online).

**As built (0.7.3):** the button is on the Setup page and in the start window
(Review has no Stops section yet), with `GET` and `POST /api/stops/backfill`
(from this PC only, JSON only, from the app's own page). A new book makes the
pass once by itself, as soon as no game runs and no session is live. A game
starting stops a pass at the next file, and it carries on later from where it
stopped: a file learnt from is never read again. The Setup page says how many
stops from how many races, and never a path or a file name.
`tools/scrub_results.py` was not built: the tests use made-up fixtures.

### 7. Restarting the app mid-race

If the app restarts, or starts during a race, it resumes the race's stops file
when a live race has the same session start (within 60 s) and track within
12 hours. Cars first seen mid-race are marked as above (and one first seen
standing in its box is not timed: see section 1). A car's stops in the
file are given back to it once the slot shows the same car number. On LMU a
car whose entry name has no number shows its slot ID until the web API's
standings arrive, so a stops entry that does not match yet is kept and tried
again when the car's number changes.

### 8. Files

All under `logs\`, which updates never touch.

| File | What it holds |
|---|---|
| `logs\<track>\<stamp>-stops.jsonl` | Header, then one line per stop, verdict revisions, and one check block |
| `logs\<track>\<stamp>-results.json` | What the results file said about this race |
| `logs\<track>\results\<file name>.json` | Same, for a past race read by backfill |
| `logs\pending-results.json` | Races still waiting for their results file |
| `logs\stand-book.json` | Stand parts per game and class, with per-track layers |
| track file `pit_lane` block | Pit lane samples (written only by LaneBook) |

The stops file is made by `Engineer.session_file(track, "-stops")`. history.py
only reads files named exactly `<date>-<time>.jsonl`, so the lap readers skip
it. Its header holds: game, track, class, race length, `fuel_visible`, which
telemetry slots are filled (compound, wear, dents), which pit states were seen
(1 and 3), which stream lines were seen live, the standings field names, the
session start time, the player's car model and the app version. No names and
no paths. `field_stops` stays in lap rows so old logs still read.

### 9. API

- `GET /api/stops?since=<rev>`: the slow part (every car's stop history,
  verdicts, the pit model, `fuel_visible`, checks). The `rev` changes only when
  a stop happens, a verdict is revised or a check comes in, so a page that is
  up to date gets a tiny answer.
- Every answer also carries a small `live` block (gap, in pit, stand clock and
  lap per car), which changes every second. Pages poll once a second.
- Past races: `?file=<stamp>`, checked against its own safe pattern
  `^\d{8}-\d{6}$`.
- `POST /api/stops/backfill` and `POST /api/stops/check`: from this PC only,
  with the same rules as the update buttons.
- `/stops` is added to `PAGES`. It gets the Host allow-list and Origin checks
  like every other route.

As built (0.7.3): `/stops` is in `PAGES`; `GET` and `POST /api/stops/backfill`
and `GET`/`POST /api/results-folder` are built. `GET /api/stops`, its `live`
block, `?file=` and `POST /api/stops/check` are not: left for a later release
with the Stops screen. The stop summaries and the pit times learnt are in
`/api/state` under `stops` (`stops.learnt` for the learnt figures).

## iRacing

- iRacing writes no results file, so iRacing stops are never checked.
- Other cars' fuel and tyres are not in the telemetry, so everything about
  what-for is a guess, and the fuel badge says so.
- Service is believed to run fuel and tyres together. On a long fill, new tyres
  are hidden inside the fuel time, so the verdict is "tyres not known". This is
  to be confirmed from the owner's own iRacing stops.
- iRacing counts every pit-road entry as a stop (drive-throughs too); the app's
  own count of visits where the car stood is used instead.
- Other cars' session flags (`CarIdxSessionFlags`) are not verified yet and are
  not relied on.

## Team races

When the team link ([TEAM-LINK-PLAN.md](TEAM-LINK-PLAN.md)) is on, the PC whose
game is driving the team car is the authority for the Stops picture. It sends
a compact digest (the slow part when it changes, the live block every 2 s,
about 2 to 6 KB, no names). Teammates' screens show it marked "from <name>'s
PC", and "stale, link down" when it ages. They never learn from it and never
save it into their books. Each PC records and learns only from its own game.
"Our car" means the team's car, whoever drives it.

## Privacy

- No driver names, and no hashes of names, in any file. A driver change is
  stored as yes or no.
- The results-file reader drops names as it reads.
- Results files and the game folder are only ever read.
- The results folder path is kept in settings.json only.
- Test fixtures come only from offline AI races the owner picks, scrubbed by a
  tool, plus made-up XML. No real online file is ever put in the repo.

## Tests

Fixture tool: `tools/scrub_results.py`, run by the owner on chosen offline AI
files only. It maps every name, team name, swap text and driver attribute to
"Driver NN" and "Team NN", rewrites incident, damage and sent lines by slot,
drops chat and scores, and keeps 6 to 8 cars and the laps near stops plus a
local reference. A privacy test fails on any name-like value outside
`^(Driver|Team) \d\d$`, any chat, or any stream text outside the known
templates (checked ignoring case). CFV 2, truncated, DOCTYPE/ENTITY, empty
race and Pitstops-disagreeing cases are made-up strings.

Unit tests, including:

- a splash or fuel-only stand behind is not a reaction (cover);
- a 0.97 → 0.995 wear rise is a change; a compound change with a small rise;
- LaneBook keeps the field lists across our own stop;
- duplicate stream lines deduped; names never stored; lower-case names parsed;
- field-slow yellow windows are excluded;
- lap-time matching on a Barcelona-like case, and on an old log with no new
  fields;
- the pending list survives a restart and expires;
- the starting figures from the game's estimate; the per-track layer after 5;
- `rev` stays the same while only gaps change;
- the Claude summary stays under its byte cap;
- the tab bar is present in glance mode;
- iRacing concurrent service gives "not known" on long fills;
- the provisional-to-final verdict updates the tyre age;
- resume after a restart;
- backfill is refused while a game runs.

No tests run while LMU or iRacing is running.

## Docs to update in the same change

README, CHANGELOG, docs/USER-MANUAL.md (the Stops screen, glance mode, the
Options results folder, the radio switch, Learn from past races, Check now),
docs/API.md (`/api/stops`, the team digest), docs/ARCHITECTURE.md (stopwatch,
results_xml, pitbook, LaneBook as the one writer), docs/LE-MANS-ULTIMATE.md (the
results folder, fields not yet seen live), docs/IRACING.md (concurrent service,
guesses only), docs/DEVELOPMENT.md (the test table).

## Work list, in order

1. **Done.** LaneBook loads, keeps and writes every list; `add_field`. Tests.
2. **Done.** `stopwatch.py`: visit fields in Stints, FieldStops, evidence,
   provisional and final verdicts, the stops file with header, resume. Tests.
   As built: the driver change is a salted short hash held in memory only
   (a fresh salt each run); the stops file keeps only `driver_change` true or
   false, so no name and no hash of one is ever written. The Engineer state
   carries a summary per car under `stops` for the screen, API and radio to
   come.
3. **Done.** The cover rule fix and the tyre-age hand-over from the final
   verdict. After review: the damage since a car's last stop is cleared only by
   a final service or garage stop (a drive-through or stop-go keeps it for the
   repair stop); four tyres is only a guess when the car's dents are not shown
   and it had contact; one drive-through rule (Stints'); the cover in the box
   counts a dent repair, a swap and a penalty, waits for the verdict with a
   damage line, and goes by the final verdict once out; iRacing keeps a cover
   on its own rule (guesses, 0.7.1's 90% when a long fill hides the tyres); a
   visit first seen half-way is not a stop; a slot handed to another car starts
   afresh; resume after a long pause of an offline race; `age_known` and the
   car model in each car's row of `state["stops"]`, the pit figures of every
   class each update.
4. **Done.** `results_xml.py`: folder finding, the pending list, safe reading,
   matching, extraction, yellow windows, the check block. Tests with made-up
   fixtures (`tests/fixtures`, made by `tools/make_results_fixtures.py`). As
   built:
   - Every real results file starts with rFactor's own internal DTD
     (`<!DOCTYPE rF [<!ENTITY rFEnt "rFactor Entity">]>`), so "refuse DOCTYPE
     or ENTITY in the first 4 KB" would refuse them all. Exactly that line is
     taken out; any other DOCTYPE or ENTITY anywhere is refused, and the tree
     is built with expat handlers that refuse a DTD, entity declarations and
     outside entities again (as defusedxml does, standard library only). Junk
     after `</rFactorXML>` (seen once) is cut off.
   - The wear rise is `stopwatch.WEAR_RISE`, 0.005, as live (the evidence
     above), not 0.05.
   - A first lap flagged `pit="1"` with no time is a pit-lane start, not a stop,
     unless a penalty was served before the end of lap 2 (a lap-1
     drive-through).
   - Matching is lap by lap: a logged lap counts only against the file's lap
     of the same number (one offset of -1, 0 or +1 per car). Matching against
     any lap of the car refused most long races: in a long race another car of
     the same model covers the whole band of lap times. At least 5 logged laps.
     Only a file written from 2 minutes before the session began to 6 hours
     after the race's end (its length, or the logged laps' total) is looked at,
     or 6 hours after the entry's latest update if that is later (an offline
     race paused overnight: the session start does not move).
   - A lap the file writes as `--.----` has its time from the next lap's `et`
     (marked, and never matched); wear of 0.000 on all four wheels is not known,
     as live.
   - Online every car says `isPlayer` 1: the matched car is marked the
     player's, the other humans "online".
   - A race checked or given up on is remembered in `pending-results.json`
     (`done`, 8 days) and never added again; the App builds the entry only
     when the race has new laps. One file that cannot be read, for any reason,
     is tried once and never stops the pass; a damaged `pending-results.json`
     never stops the app.
   - The entry also names the race's stops file, which after a restart
     mid-race is an older one with another stamp.
   - A served penalty takes its seconds from the received line before it
     (newer files give `Penalty`, `Time`, `Reason` as attributes).
   - The folder found automatically stays in memory; only a folder set by hand
     is in `settings.json` (`lmu_results_dir`). The API is
     `GET`/`POST /api/results-folder`, never with the path.
   - The pending entry is the lap log's stamp, track, class, session start,
     race length, the stops file's name and the player's lap times; added at
     the flag + 60 s, at a session change and when the game goes away (the
     same race again updates any of them, and the time of that update; the
     session change or the game going saves its time once even with the same
     laps, so a race left on the results screen for hours still finds its
     file);
     checked every 10 s with no game running and no session live, each file
     once per (size, time).
   - `state["stops"]["check"]` is `{"last", "pending"}`; the results file adds a
     `"check"` line to the stops file.
   - The pit lane sample is the loss less the live stand only for clean stops
     (no penalty, garage or yellow); a drive-through's whole loss.
   - The samples carry the contacts and the largest force before each stop; a
     stop after contact losing over 60 s more than its class's median goes to
     repair only.
   - A penalty seen live with no kind (a time penalty) agrees with the file's
     penalty.
   - Left for later: **Check now** and `POST /api/stops/check` (item 6, with the
     Stops screen); backfill and `tools/scrub_results.py` (not needed with
     made-up fixtures); the yellow detector has not seen a real yellow (none
     in the 119 files).
5. **Done.** `pitbook.py`: the stand book with starting figures, per-track
   layers, stint lengths; feeding the rival stop time, the undercut, the cover
   and stops left. Tests (`tests/test_pitbook.py`,
   `tests/test_pitbook_wiring.py`). As built: see "As built (0.7.3)" in
   section 4 (class-wide crew timings with a fixed part and pit lane per
   track, the robust fit, AI and online apart, how sure, the tyre times kept
   beside a fixed part, the two-tyre rule, sums version 6), and its known
   limits there. The learnt figures reach the stop verdicts and the cover
   through the pit model (`View.model`: the game's own figures for our class
   stay), the rival's stand (`View.stand`), the player's pit lane loss before
   two of our own stops agree, and stops left.
   - Left for a later release, not built now (two rules of section 5):
     a rival's fill in the cover from the measured fill (the cover takes it
     as before: its burn × its stint, else the player's own fill); and the
     lane as the car's own earlier lane this race (every car's stop is costed
     with the same pit lane as the player's own). Also not built: learning
     for iRacing.
6. **Left for a later release.** `/api/stops` and the `live` block;
   `web/stops.html` with rows, chips, drawer, glance mode and the after-race
   card; the Pit alert; Review's Stops section; **Check now** and
   `POST /api/stops/check`. (The tab bar from TOUCH-TABS-PLAN.md is built, and
   `/stops` shows that the screen is coming.)
7. **Left for a later release.** Radio lines and the Options switch; the Stops
   key and Stream Deck icon.
8. **Done.** The Claude and Bernie summary with its byte cap: the `pit_book`
   block (section 5), never over 1,200 bytes as sent.
9. **Done.** Learn from past races, on the Setup page and in the start window
   (section 6).
10. Docs for what is built: done in 0.7.3. The live checklist below waits for
    the Stops screen.

## Live checklist (rp-live updated with the game closed)

- Run one offline AI race and one online race. Send the stops file header line:
  it shows which fields the game fills for other cars.
- Check the standings field names line.
- Quit to the menu after a race and check the pending list clears.
- Compare the Stops screen with the results-file check card.
- In a team race, check a teammate's PC shows the digest marked as from the
  driver's PC.

## Open questions for the owner

Each has a recommended answer; the plan is written to the recommendation.

1. **Per track or pooled?** Per-track-and-class figures once a track has 5 or
   more checked stops, class-wide crew timings until then. *Recommended: yes.*
2. **Backfill.** May the app read all old results files (read-only, from this
   PC, only with no game running)? Should AI-race samples count the same as
   online ones? *Recommended: yes, read them; count AI samples, but prefer
   online ones once a class has 5 or more.*
3. **Names in Stops rows.** Show the driver in the car now, or number and car
   only? *Recommended: number and car only; Main's timing table already shows
   the driver.*
4. **Radio default.** Rival stop lines on (ahead, behind and the target, one a
   lap, seen or strong only), or off with the Stops key only? *Recommended: on,
   with the Options switch.*
5. **Pace check.** Off until the results-file checks show it helps, or on as a
   tie-breaker from the start? *Recommended: off until checked.*
6. **Contact force.** No threshold for "big enough to need a repair" is known.
   *Recommended: show REPAIR? only when a damage line or a dent rise is seen,
   and learn a force threshold from the results-file checks.*
7. **Results folder.** Find it automatically and show "found", or ask in
   Options first? *Recommended: automatic, with the Options box as a fallback.*
8. **Pending check.** Keep looking for a race's results file for 7 days?
   *Recommended: yes.*
9. **iRacing.** Guesses only, clearly marked, acceptable? *Recommended: yes.*
10. **Glance mode by the wheel.** Should the PC by the wheel open Stops in
    glance mode (a `/stops?glance=1` shortcut)? *Recommended: offer the
    shortcut; the default stays the full screen.*
