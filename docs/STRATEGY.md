# How the race engineer decides what to show and say

This page explains, rule by rule, how the app turns the game's numbers into the
fuel and tyre figures, the race length, the Plan A/B/C cards, the pit countdown
and the spoken calls. It is written for a driver who wants to know why the
screen says what it says, and for a developer who wants to find the rule in the
code.

The rules live in these files, all under `race_engineer/`:

| File | What it decides |
|---|---|
| `engineer.py` | which laps count, the reference lap time, gaps and rivals, the locked-plan guide, what happens after the flag |
| `fuel.py` | fuel and energy per lap, laps left, the "Pit within N laps" advice |
| `tyres.py` | tyre wear per lap, laps to the wear limit, failed tyres, sets left |
| `lapprofile.py` | how lap time is spread round the lap |
| `racelength.py` | how many laps your race will run |
| `plans.py` | the Plan A/B/C arithmetic and the pit stop time estimate |
| `strategist.py` | which plan is recommended, and the optional Claude link |
| `pitcalls.py` | the next stop, and when to say it out loud |
| `incidents.py` | stopped cars on the map |

Numbers in this page are the defaults in the code today. For how the app reads
the game, see [LE-MANS-ULTIMATE.md](LE-MANS-ULTIMATE.md). For setup and the
history of the live tests, see the [README](../README.md).

## Do I need Claude for the pit strategy?

No. Everything on this page works without Claude and without an internet
connection: the rates, the race length, the plans, the recommended plan, the
countdown and the spoken calls are all worked out by the app's own code.

The Claude link is an optional extra. If it is installed and signed in, Claude
reads the race summary and the plans the app has already worked out, picks one
of them and writes a short reason. It cannot change any number in a plan. Without
it the Strategy panel is labelled "Calculated" and the app picks the plan itself
(see [How the recommended plan is chosen](#how-the-recommended-plan-is-chosen)).

- The packaged build (`RaceEngineer.exe`) is built without the Claude link (see
  [PACKAGING.md](PACKAGING.md)). Its start-up message has the line "Claude
  link: Claude link not included in this build (calculated plans only)".
  Testers need no account and no key.
- Running from source, the link is only tried if the `anthropic` package is
  installed and API credentials are found. The credentials come from a Claude
  Console account, which is billed separately (see the
  [README](../README.md#optional-the-claude-link)). `--no-claude` switches the
  link off.
- The link has never been run against the real API (see the
  [README's status table](../README.md#status)).

One thing to know if you do use it: with no plan locked, the pit screen and the
voice follow the recommended plan, so Claude's pick would drive the countdown.
If Claude's answer is about plans whose stop laps have since changed, the app's
own pick is shown instead until a new answer arrives. Claude is asked at most
once every 20 seconds, only when the plans' stop laps change or something
happens (a lap completed, a flag change, a car in your class pitting), and only
when there are at least two plans to choose from.

## Which laps count as samples

Every rate in the app (fuel, energy, tyre wear, your lap time, the lap shape)
is built from laps that represent normal racing. One rule in `engineer.py`
decides which laps those are. A lap does **not** count if it is:

| Lap | Why it is left out |
|---|---|
| The first lap the app sees | The app may have started part-way round, so it never saw the whole lap. |
| The opening lap of a session (lap 1) | A rolling start includes formation running, a standing start includes the launch, and in practice it is the lap out of the garage. None of it is racing pace. |
| Any lap with time in the pits | The in-lap and the out-lap both include pit lane running, and fuel may have gone in. |
| Any lap with time under a full-course yellow | Behind the safety car a lap takes much longer on much less fuel. Three such laps once read as fuel for 59 laps with fuel for 24 in the car. |

A full-course yellow means the game's own full-course-yellow phase, or a yellow
flag showing in all three sectors at once (the way the simulator reports it). A
local yellow in one or two sectors does not spoil a lap.

On top of that, the fuel, energy and tyre trackers only take a lap if they saw
the whole of it: first seen within 5% of the start of the lap, last seen at
least 85% of the way round, nothing added to the tank during it, and some fuel
actually used. This stops one bad position reading from turning part of a lap
into a "lap". The tracker also copes with a car standing on the grid (the lap
starts when it moves off) and with a rolling start crossing the line before the
lap count goes up.

### Freak laps

A lap that counts can still be odd: a spin, a lock-up, a lap stuck behind slow
traffic. Instead of throwing such laps away by a rule, the app uses the middle
value (the median) of recent laps, so one odd lap among three or more moves
nothing:

- Fuel and energy: the median of the last five sample laps.
- Your lap time: the middle of your last five counted laps (with an even
  number, the quicker of the middle two).
- Tyre wear: needs two sample laps, uses the lower of two, then the median (see
  [Tyre wear](#tyre-wear-rate-and-tyre-life)).
- Lap shape: laps where the car stood still, or far off the pace, are not
  learned at all (see [The lap profile](#the-lap-profile)).

### Worked example: Watkins Glen, 11 December 2026

In the first real race (45 minutes, rolling start, 30 GT3 cars) lap 1 took
137.7 s, against about 112 s for a normal lap. It included formation running
and a crash. Before the fix that lap was counted, and for six laps the range
read up to 5.6 laps short and rear-right wear read 7.7% a lap against a real
0.55%. Now lap 1 never counts. Replaying that race through today's code
(`tests/test_race_replay.py`), lap 2 is the first sample, and from lap 3 the
screen shows 2.84 L and about 3.0% energy a lap, which is what the game's own
data gives (2.84 L, 3.02%). Until then it shows an early estimate (3.23 L on
lap 2).

## Fuel and energy per lap

Fuel is measured in litres. Virtual energy is a percentage of a full battery
(the game gives it as a fraction; the app shows %). Both use the same tracker.

- **Rate:** the median of the last five sample laps.
- **Early estimate:** before the first sample lap, the app works out a figure
  from the lap in progress, once a quarter of a lap has been driven at racing
  pace (not on the grid or the formation lap, not under a full-course yellow).
  It keeps the last such figure until a newer one is ready. The main screen
  marks it "provisional" and the pit screen "early estimate". Until three
  sample laps exist, the main screen also says how many laps the figure rests on.
- **Laps left:** fuel in the tank divided by fuel per lap, and the same for
  energy. The lower of the two is the one that limits you, and the screen says
  "limited by fuel" or "limited by energy". A car with no virtual energy shows
  no energy figure.

The fuel panel then compares laps left with laps to the finish (see
[Race length](#race-length)):

| Margin (laps left minus laps to the finish) | Status | Advice shown |
|---|---|---|
| 0.5 laps or more | OK | "No stop needed. N laps in hand on fuel/energy." |
| 0 to 0.5 laps | Tight | "Marginal: ... Save, or pit within N laps." |
| Below 0 | Stop needed | "Pit within N laps (fuel limited)." |
| Cannot reach the pits | Stop needed | "Will not reach the pits on fuel. Save now." |

"Pit within N laps" counts the times you will still cross the line (and so pass
the pit entry) on what is in the car. Until there is a rate at all, the panel
says "Collecting data: need one clean lap." With an energy rate but no fuel
rate yet, laps left on energy are shown and the rest waits for the fuel rate.

## Tyre wear rate and tyre life

Tread is shown as percent remaining (100 = new). The game reports it per wheel.

- **Two laps needed.** A wheel has no wear rate until it has two sample laps.
  With two it uses the lower of them, because a lump of wear (a kerb strike, a
  spin) only ever adds to a lap. From three laps on it uses the median. There is
  no mid-lap estimate for tyres: wear comes in lumps, so part of a lap says
  little about a whole one. Until then the screen says "wear rate: measuring",
  and there is no tyre warning.
- **Wear limit:** 25% tread. Below that a tyre is treated as finished. The
  limit is fixed in the code; there is no option for it.
- **Laps to the limit:** for each wheel, (tread minus 25) divided by its wear
  per lap. The wheel that gets there first is the "worst wheel", and only that
  wheel's tread and rate go into the plans.
- **Failed tyre:** a tyre with less than 2% tread is shown as failed at once (a
  puncture or a destroyed tyre, as the game reports it). This needs no rate.
- **Sets left:** if the game's web API answers, the app uses the game's count of
  new tyres left, divided by four for whole sets. Otherwise it counts tyre
  changes itself (any wheel's tread jumping up by more than 5 points) against
  `--tyre-sets` (default 4, 0 = unlimited).

In the Watkins Glen race the rear right wore about 0.55% a lap and the fronts up
to about 1% a lap. At the flag the worst tyre (the front right, at 78%) still had
about 53 laps to go to the 25% limit, so tyres never came into the plans in a
24-lap race. (Figures from the replay in `tests/test_race_replay.py`.)

## The lap profile

Distance round the lap is not time round the lap. At Watkins Glen sector 1 is
40% of the lap distance, but only about 34% of the lap time (38.4 s of a
112.5 s lap). Anything that turns "how far round the lap" into seconds needs
to know this: the time until you reach the line, the gap between two cars, and
so the race length.

`lapprofile.py` records, for each of your counted laps, how many seconds into
the lap you were at 64 evenly spaced points round it. The profile is the
median, point by point, over the last five laps it kept.

A lap teaches the profile nothing if:

- it does not count (see [Which laps count](#which-laps-count-as-samples));
- the car stood still in one place for more than 2 s (a spin would read as a
  very slow corner);
- it was more than 7% slower than the quickest lap kept (unless three such laps
  come in a row, which is taken as a new normal, rain for example, and the
  profile starts again from them);
- part of it went unseen for more than a tenth of a lap.

Until it has a lap of its own, the profile uses the sector split of your last
counted lap and the real sector boundaries the app has learned. Before that it
takes distance as time.

## Race length

The app works out one whole number: the laps in your race, done plus still to
do. "Laps to the finish" is the rest of the lap you are on plus the whole laps
after it.

### Timed races: the leader decides

A timed race ends when the **leader** first crosses the line after the clock
runs out. Every other car finishes the next time it crosses the line after
that. So your race length depends on where the leader will be when the clock
reaches zero, not only on you. The app forecasts:

1. When the leader next reaches the line, and how many more laps it does
   before the first crossing after the clock runs out. It uses the leader's
   own recent lap times (the middle of its last five normal laps) and the lap
   profile.
2. When the leader takes the flag, and how many crossings you make by then.
3. Nobody finishes with more laps than the leader.

Only a race session ends on the leader. In practice and qualifying the app
works from your own car and the clock.

Once the clock has run out and the leader has crossed the line, the count is a
fact, not a forecast, and it stops changing.

### Lap-limited races

A race with a lap limit ends when the leader completes the last lap. If the race
has a clock as well, whichever comes first decides. A clock that has run out
stays run out, even if the game stops sending it.

### The lap time the forecast uses

Your own laps come first: the middle of your last five counted laps. Before you
have a counted lap, the app uses, in order:

1. the average clean lap from the newest earlier session at this track in this
   class that has at least three clean laps (from the lap logs);
2. the fastest lap so far by another car in your class, if it beats your own;
3. whatever lap time you have.

The main screen says where the figure came from: "from earlier sessions",
"class best so far", or "your only lap".

On lap 2 at Watkins Glen the driver's only lap was the 137.7 s opening lap.
Planning on that made the race look 4 laps short. In the replay of that race
(which has no earlier sessions to draw on), the app now uses the class's best
lap so far instead (about 121 s, still an opening lap but far closer), and the
count is within one lap of the truth from then on.

### The held total, and why it holds the higher count

Close to a lap boundary (will the leader reach the line just before the clock
runs out, or just after?) the honest answer is "could be either". So the count
is held:

- It goes **up** as soon as the extra lap is possible: within a band of 0.08 of
  a lap, but never more than 2% of the time still to run. Planning fuel for one
  lap too many costs a little time; one lap too few ends your race.
- It comes **down** only when the extra lap is ruled out by twice that band,
  and has stayed ruled out for 5 seconds. This stops it flicking between two
  answers on small changes in lap time.
- While you or the leader are in the pits, the count is held (a car in the pit
  lane is not lapping at its pace), unless the clock has run out or the leader
  has done the laps.
- For a car that is not leading there are two close calls: the leader against
  the clock, and you against the leader's flag. Each is given its lap of doubt
  on its own, never both at once. Giving both once showed a lapped car two laps
  more than it would run.

At Watkins Glen the finish was a very close call: the leader crossed the line
for the 24th time 5.0 s after the clock ran out. In the replay of that race
the count read 23 at the end of lap 1, 24 from late on lap 2, 25 from the start
of lap 10, and came back to 24 half-way round lap 23, when 2% of the time left
had shrunk to a few seconds. The real race ran 24 laps. Holding 25 cost
nothing here (no stop was needed); in a race with a stop it would mean about one
lap's worth of extra fuel at the last stop.

### What is still imperfect

- The forecast assumes the leader keeps lapping at its recent pace. Traffic, a
  stop or a safety car near the end can move the answer late.
- In long simulated multi-class races the count still moves by several laps and
  can change back and forth (see [Known limits](#known-limits)).
- A lap-limited race, a standing start, finishing behind the leader and
  finishing a lap down have not been seen in the live game.

## Gaps and rivals

A gap in seconds is how long the car behind needs to reach where the car ahead
is now. The app works it out as:

- **how far behind, in laps of time:** whole laps count as whole laps, and the
  part of a lap between the two cars is read off the lap profile;
- **times the chasing car's own lap time:** its last lap if that was an ordinary
  lap within 3% of its usual pace, otherwise the middle of its last five
  ordinary laps, otherwise its best lap, otherwise the reference lap (for a car
  in another class, the quickest lap so far in that class).

Another car's lap is "ordinary" if it was not the opening lap, had no pit time,
no full-course yellow, and the car never slowed to a near stop on it.

On the timing table:

- A car one or more laps down shows its laps down, with no seconds.
- A gap that cannot be known yet (no lap time to go on, or the order on the road
  disagrees with the places) shows as a dash, never as 0.0.

**Rivals** are the cars one place ahead and one place behind you in your class.
They are worked out again on every update, so during a charge through the field
the names are the cars there now. The **closing rate** is the change in the gap
between two crossings of the line against the same car (positive means the gap
shrank). It is blank until there have been two crossings, and blank again as
soon as the car on that side changes.

In the first real race the old method (distance times your own lap time) was up
to 10 s out, and the rivals only changed once a lap. The replay tests now check
the leader gap and the gap to the car behind against the game's own figures at
the line, to within 1.5 s.

The game's own timing works a gap out with the pace of the car ahead, not the
car behind, so the two can differ by a few seconds. Which one the app should
use is still open (see [Known limits](#known-limits)).

## The pit stop time estimate

Every stop in a plan carries an estimated cost, used to compare plans with each
other. It is made of:

| Part | Default | When it counts |
|---|---|---|
| Pit lane loss | 32 s | Every stop. Time lost driving the pit lane instead of staying out. |
| Fuel hose on and off | 8 s | Only if fuel actually goes in. A stop that adds no fuel has no hose time. |
| Refuelling | litres added at 2.2 L a second | Only if fuel goes in. |
| Virtual energy fill | percentage points added at 2.5% a second | If the car has virtual energy. |
| Four new tyres | 18 s | Only if the stop takes tyres. |

Fuel and energy go in side by side, so the time stopped for them is the longer
of the two: (hose time plus refuelling time) or energy fill time. A tyre change
is added on top, because the game's pit data marks fuel and energy as done at
the same time and tyres as not.
Over a whole race, the game's own pit-menu estimate matched the fuel-and-energy
part of this sum to about 0.1 s. That is a comparison with the game's estimate,
not with a stop timed by hand.

**Where the numbers come from:**

- With the live game and its web API answering, the app reads the game's own
  refuelling rate, hose time (fuel insert plus fuel remove), energy fill rate
  and four-tyre change time. The Strategy panel then says "Pit timing from the
  game: fuel N L/s · four tyres N s".
- Otherwise (simulator, `--no-web-api`, or no answer) the defaults above are
  used, and the panel says "Pit timing: assumed".
- The pit lane loss of 32 s is **always** an assumption. The game does not
  give it, and it has not been measured from a real stop. The panel labels it
  "assumed".
- The panel also shows the game's own estimate for the stop as the pit menu is
  set right now, when the game gives it. That figure is shown only; the plans
  do not use it.

Under a full-course yellow, a stop made at the end of the current lap costs 45%
of its normal estimate, because the field is slowed and the pit lane loses less.

Example, from the plan arithmetic with the Watkins Glen rates in a longer race
(the full-course yellow example below, Run long): a stop adding 46.2 L and
taking energy from about 1% to 50% costs
32 + max(8 + 46.2 / 2.2, 49 / 2.5) = 32 + max(29.0, 19.6) = 61 s, with no tyre
change.

## The plans

The app works out up to three plans, labelled A, B and C in the order below.
All the numbers in them come from arithmetic. Each plan "walks" the rest of the
race lap by lap on the current rates, and lists its stops. "A stop on lap N"
means pitting at the end of lap N.

### How a plan is walked

- **Stay out as long as the car allows:** the stop is at the last time past the
  pits you can reach on both fuel and energy with 0.15 of a lap still in hand
  (`RESERVE_LAPS` in `plans.py`). Burn changes from lap to lap (2.78 to 2.88 L
  a lap at Watkins Glen, about 2% either way), so a stop reached with nothing
  in hand is a stop the car may not reach.
- **Fill only what the next stint needs:** enough for the laps left plus 0.5 lap
  of margin plus 1 more lap (a timed race can run a lap longer than predicted),
  but no more than a full energy battery's worth of laps and no more than the
  tank holds. Energy is filled to the level that stint needs, never lowered.
- **No stop** if what is in the car reaches the finish with 0.5 lap in hand.
- **Tyres:** a stop takes new tyres only if the current set would drop below
  the 25% limit before the following stop, and a set is left. If no set is
  left, the plan runs on and is marked with a tyre risk.
- A plan that cannot reach the pits (with that 0.15 lap in hand) is dropped.
  So is one with more stops than 12, or than the laps to the finish plus 2 if
  that is more. That is only a guard: a 24-hour race still gets its plans.
- If Run long itself cannot reach the pits, there are no plans at all. With no
  plan locked, the pit screen and the main page then say "BOX NOW" and the
  voice says "Box now. Not enough fuel to complete another lap." (see
  [The spoken calls](#the-spoken-calls)).

### Plan A: Run long

Stay out as long as the car allows, then full stints. If no stop is needed it is
called **Run to the finish**. If the fuel lasts but the tyres do not, its text
says so: "The fuel lasts to the finish, but the tyres go past the wear limit
before the end." The app never says "no stop needed" when only the fuel lasts.

### Plan B: Pit now

Stop at the end of this lap, then full stints. Under a full-course yellow its
text adds "while the yellow makes it cheap", and its first stop gets the 45%
discount. It is only offered when its stops are on different laps from Run long.

The app also works out what is lost by waiting one more lap (the same plan with
the first stop a lap later). That figure is used when choosing the recommended
plan.

### Plan C: tyres first, then saving, then fresh tyres

The third plan is the first of these that applies:

1. **Stop for tyres.** If running long takes a set past the 25% limit and a set
   is left, a plan that changes each set at the last time past the pits before
   it reaches the limit. If the fuel would last anyway, its text says "One stop
   for a new set when these reach the wear limit. The fuel would last without."
   It is only offered if it actually keeps the tyres better than running long.
2. **Save to cut a stop.** The smallest steady saving that removes one stop,
   tried in steps of 0.5% up to 12% (the most a driver is assumed to keep up).
   Saving is costed at 0.09 s of lap time per 1% saved, on every lap to the
   finish. Its text says, for example, "Lift and coast 5.5% a lap to make it on
   0 stops."
3. **Fresh tyres early.** When saving cannot remove a stop, the next stop on Run
   long keeps the old tyres, and a set is left: the same stops, but take new
   tyres at the next one for pace.

When Run long needs no stop, the only other plan offered is Stop for tyres, if
the tyres will not last. When Pit now is not offered, the third plan takes the
letter B.

### Tyre risk

A plan has a tyre risk if any set is run below the 25% limit, before a stop or at
the finish. Its card shows a "Tyre risk" chip, and the pit screen says "tyres go
past the wear limit". A plan that runs a set down to 5% or less is treated as
running it until it fails (see below). Tyres are always changed four at a time:
the plans have no single-side changes.

### Example

With the Watkins Glen rates (2.84 L and 3.02% a lap, 120 L tank) at the start of
lap 10 of a race with 25 laps to go, and 69.8 L and 72.8% energy in the car:

| Plan | Stops | Estimate |
|---|---|---|
| A Run long | end of lap 32, +5.5 L, energy to 11% | 42.5 s |
| B Pit now | end of lap 10, +5.5 L, energy to 77% | 42.5 s |
| C Save to cut a stop | none, saving 5.5% a lap | 12.4 s (5.5 × 0.09 × 25) |

Plan C is recommended: it is the quickest on estimate by 30 s. Pit now would be
left out anyway, because waiting a lap costs nothing. (Figures from running
`build_plans` with those inputs, and tyres at 90% wearing 0.55% a lap with three
sets left.)

## How the recommended plan is chosen

Without Claude, the app picks by estimated time cost, with three riders. In
order:

1. **Do not run a set until it fails.** A plan that takes a set down to 5% tread
   or less is left out, as long as another plan does not.
2. **Do not call "Pit now" when waiting costs little.** If pitting a lap later
   would lose less than 10 s, Pit now is left out. It stays in when waiting
   would lose 10 s or more (under a full-course yellow, for example) or when the
   car cannot wait a lap at all.
3. **Near-ties go to the later stop.** Estimates within 10 s of the cheapest
   count as a tie, because the estimates are rough. A tie goes to the plan
   whose first stop is latest (no stop at all is the latest of all), because it
   keeps the most options open. On the same lap, the cheaper estimate wins.

The plan card gives the reason, for example "Lowest estimated time cost", "As
quick as any on estimate, and it stops latest", or "Pitting now is quicker on
estimate, but no quicker than pitting a lap from now". The other cards say how
much slower they are on estimate, or "Runs a set of tyres until it fails".

**Full-course yellow.** Under a full-course yellow the Pit now stop costs 45% of
normal. Example with the Watkins Glen rates at the start of lap 30 with 19 laps
to go and 12 L and 13% energy in the car: Run long (stop at the end of lap 33)
is 61 s, Pit now is 27.5 s, and waiting a lap would lose 33.5 s, so Pit now is
recommended.
Without the yellow, the same two plans both cost 61 s, waiting costs nothing,
and Run long is recommended.

The estimates know nothing about track position, traffic or what rivals are
doing. That judgement is what the optional Claude link was meant to add.

## Locking a plan, and the guide

Tap a plan card on the main screen, or a "Lock" button on the pit screen, to lock
it. "Unlock plan" on the main screen, or tapping the locked button on the pit
screen, clears it. A plan can only be locked once there is a fuel rate. A locked
plan is followed and re-worked from the live numbers on every update. The guide
shows:

| Phase | Shown when | Headline |
|---|---|---|
| Run | the stop is two or more laps away | "Box in N laps" |
| Run | the stop is at the end of the next lap | "Box next lap" |
| Box | the stop is at the end of this lap | "BOX THIS LAP" with fuel to add, energy target and tyres |
| Box | the car cannot do another lap on fuel or energy | "BOX NOW" with "Not enough fuel (or energy) for another lap." |
| Pit | you are in the pits | "In the pits", with what this stop takes |
| Done | no more stops on this plan | "No more stops" |

Rules behind it:

- **The stop lap is kept.** If the car can no longer reach it, the guide warns
  "Cannot reach lap N on the fuel you have. Box by the end of lap M." and
  follows the later stop it can reach. If you drive past the planned stop, it
  warns "Missed the stop planned for lap N." and moves the stop to this lap.
- **Saving plans** are held as a target in litres a lap (and energy a lap), not
  as a percentage, so the saving is not asked for twice once your measured rate
  starts to show it. The guide shows the target and how much is still to find.
  "No more stops" then reads "No stop if you use N L a lap or less." On the pit
  screen the same plan shows "Save fuel" with the target, and keeps showing it
  once you are on target: the plan still needs the saving.
- **After the stop**, the rest of the race is planned as full stints. A locked
  Pit now or Fresh tyres early becomes Run long. A locked Stop for tyres keeps
  timing its later stops by the tyres as well.
- **A better plan** is pointed out ("Plan X is now about N s quicker on
  estimate", with a switch button) only when it beats the locked plan by 10 s
  more than the gap you accepted when you locked it, and has stayed that way for
  8 seconds.
- **No burn figure for a moment** does not mean the car cannot do another lap.
  The guide keeps what it last showed instead of calling "BOX NOW".
- The lock is cleared when the chequered flag comes out.

With no plan locked, the pit screen follows the recommended plan, labelled
"Recommended: plan A, Run long (not locked)". The voice follows it too.

## The spoken calls

Calls come out of the speakers or headset of the PC running the app, through
Windows speech. They are on by default with the live game and off in the
simulator; `--voice on` or `--voice off` overrides that, and the pit screen has
a switch and a "Test voice" button (it says "Race engineer voice check. Box this
lap.").

The calls follow the next stop: the locked plan's if one is locked, otherwise
the recommended plan's.

| Call | Fires when | Said |
|---|---|---|
| "Box in 3 laps." | the stop is exactly three laps away | once per stint |
| "Box next lap." | the stop is at the end of the next lap | once per stint |
| "Box this lap." plus what to take, for example "Energy to 50 percent. Fuel, 45 litres. Keep these tyres." | the stop is at the end of this lap | once per lap |
| "Box, box. Box this lap." | on the lap of the stop, once you are three-quarters of the way round | once per lap |
| "Box now." plus the reason, for example "Not enough fuel to complete another lap." | the car cannot do another lap: a locked plan says so, or with nothing locked no plan can reach the pits | once per lap |
| "Tyre warning. The rear right is nearly at the wear limit." | the worst tyre is 2 laps or less from the 25% limit, unless this lap is the stop and it takes new tyres, or the race ends before the tyre reaches the limit | once per set of tyres |
| "The front left tyre has failed. Box this lap." | a tyre has less than 2% tread | once per failure, per set |

What to take is said as "Energy to N percent." (if the car has energy), then
"Fuel, N litres." or "No fuel.", then "New tyres." or "Keep these tyres." (once
the tyre wear rate is known). The litres are rounded as the pit screen shows them
(halves up), so it is "Fuel, 1 litre." for one, and "No fuel." when it rounds to
nothing.

Rules:

- **Debounce.** A call must stay true for 2.5 seconds of session time before it
  is spoken, so a plan that flickers between two laps for a moment says nothing.
- **Once only.** Each call is said once. The countdown calls are reset when you
  leave the pits, so the next stint gets its own countdown. Tyre warnings are
  not reset by a stop; they are tied to the set of tyres.
- **Not in the pits.** Nothing is said while you are in the pit lane.
- **Not after the flag.** Nothing is said once the chequered flag is out or your
  race is over.
- **"Box in 3 laps" needs exactly three.** If the countdown jumps (from 4 laps
  straight to 2, say), that call is skipped.
- **"Box this lap" can repeat** on the next lap if you did not pit and the plan
  still asks for a stop on that lap. A locked plan always does: it moves a
  missed stop to the lap you are on.

A failed tyre also overrides the headline on both screens: "Box this lap: the
front left tyre has failed." (main screen) and "BOX THIS LAP" (pit screen),
whatever the plan says.

In the Watkins Glen race no stop was needed and no tyre came near the limit, so
the replay checks that nothing at all was said.

## Incidents

The game does not report where cars crash, so the app infers it. A car is
logged as an incident at the spot where it first slowed, if it:

- is not your own car (your own spin is not news to you, and in the first race
  it was wrongly listed);
- is not in the pit lane or garage;
- stays below 16 mph (25 km/h in the code) for 3 seconds.

The incident stays open until the car is back above 37 mph (60 km/h) or in the
pits. Nothing is logged in the first 20 seconds of a session, after the finish,
before the start and for 15 seconds after the green flag in a race (the live
game reader reports that; the simulator does not), or when
most of the field is slow at once (three or more cars, and more than half of
those on track, below 37 mph: a grid, a formation lap, the pack behind a safety
car). The sector is taken from the real sector boundaries when the app has
learned them. Two or more incidents in the same twentieth of the lap make a
"hot spot".

## After the flag

The chequered flag comes out when the leader finishes. From that moment the
plans, the guide and the lock are cleared, Claude is not asked, and nothing is
spoken. Until your own car crosses the line, the screens say "Chequered flag.
Finish this lap." and the race length is your current lap.

Once your car has crossed the line (or the game says it has finished):

- fuel, energy, tyres, laps and the rivals freeze as they were at the line;
- the headline reads "Finished: N laps." and the fuel panel says the figures
  are as the car crossed the line;
- the lap log stops at the last race lap.

If the car's race ends while the race itself is still running (it retired or
was put out), the headline reads "Stopped: N laps." instead, and the fuel panel
says the figures are as the car stopped.

Being in the pit lane when the flag comes out is not finishing: you still have
the line to cross. In the first race the app showed "lap 25" and then a full
tank after the flag; it now freezes at the line and shows "Finished: 24 laps".

## Known limits

**Simulated only, not seen in the live game:**

- A pit stop: refuelling and tyre-change detection, the stop time estimate, the
  32 s pit lane loss, the plans after a stop, and the spoken box calls through a
  real stop.
- A full-course yellow or safety car, and the 45% stop discount under it.
- A lap-limited race, a standing start, finishing behind the leader, finishing a
  lap down.
- Gaps and race length in a multi-class race.
- The new-tyre count changing when a set is fitted, and whether the game adds
  the tyre change time on top of refuelling as the app assumes.
- A car without virtual energy.
- The fixes from the first real race (opening lap, race length, gaps, rivals,
  after the flag, own spin) are covered by the replay test, but have not yet
  been seen in a second real race.

**Race length in long multi-class simulated races still swings.** Two two-hour
runs of the built-in simulator (seeds 1 and 2, the engineer updated every 0.5 s
of race time), done for this page, ended at 67 and 65 laps. In the first the
count read 70 or 71 for the first 26 laps. In the second it changed 15 times,
including four changes between 68 and 69 on one lap. The held total keeps it on
the high side, which is the safe way round, but the fuel to add at a stop is
sized from it. Part of the last-lap difference is the simulator itself: it ends
the whole session the moment the clock runs out, where the game waits for the
leader to cross the line, so in both runs the count was one lap above the
finish at the end.

**Open questions, not yet decided.** These four are known. How the app should
behave is still to be decided, so the code has not been changed for them:

1. **A cheaper "Pit now" can interrupt a countdown.** With no plan locked, the
   countdown follows the recommended plan, and if the recommendation switches,
   the stop lap moves. In the first of the simulated runs above the voice said
   "Box in 3 laps." on lap 10 for a stop at the end of lap 13, then "Box this
   lap." on lap 12, when Pit now became the recommendation. The simulated
   driver follows only a locked plan (otherwise it pits when its own fuel runs
   low), so it did not pit on lap 12, and on lap 13 the voice said "Box this
   lap." again for the original stop. Lock a plan to keep the countdown fixed.
2. **A withdrawn countdown is not cancelled aloud.** If the stop being counted
   down goes away, or moves to a later lap, nothing is said. The screens change;
   the voice stays quiet until the next call.
3. **Gaps use the pace of the car behind.** The app works a gap out with the
   chasing car's lap time (see [Gaps and rivals](#gaps-and-rivals)). The
   game's own timing uses the car ahead. So the two can differ by a few seconds:
   in the replayed race the median difference was about 3 s.
4. **Gaps on lap 2 swing more than the game's.** On the second lap of a race
   the gaps shown move about more than the game's own timing does.

**Other limits:**

- Time costs are rough. The pit lane loss (32 s), the cost of saving (0.09 s per
  1% a lap), the most saving a driver can keep up (12%) and the yellow discount
  (45%) are assumptions, not measurements.
- The plans see only the worst tyre, change all four tyres at once, and have no
  single-side or per-axle changes. The 25% wear limit is fixed.
- The plans assume today's rates hold to the finish: no weather, no change of
  pace with fuel load or tyre age.
- The calculated pick knows nothing about track position, traffic or rivals.
- A lap time from earlier sessions is matched on track and class only, not on
  the car, the weather or the fuel load. It is dropped as soon as you have a
  counted lap of your own.
