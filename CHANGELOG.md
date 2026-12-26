# Changelog

All notable changes to this project are written down here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
version numbers follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
While the version starts with 0, anything can still change between versions.

## [Unreleased]

### Fixed

- The voice picked in the settings is the only one that speaks. The Windows
  voice used to take over any call the Piper voice could not say (it was still
  loading, slow, or had stopped); it never does now. The call waits, the Piper
  voice is started again by itself, and it says the call if it is still true.
  With Piper picked and its files missing there is no voice, and the Setup page
  says so.
- A voice picked on the Setup page is no longer put back to the old one by the
  start window at the next Start or Restart, or when the window is closed: the
  window now shows the voice picked there and keeps it.
- A long call made ahead (Track Guide Mode's opening words) is no longer cut off
  after 5 seconds and said again: the app missed that the voice had started it.
- Changing the voice changes the calls still waiting too.
- The lines made ahead (Track Guide Mode's tips, the traffic and hazard calls)
  now wait while there is a call to say, so they no longer slow it down.
- In `/api/state`, `voice.fallback` is now `voice.waiting`: why the calls are
  waiting for the voice picked. In the radio log, `fallback` is now `waiting`.

## [0.7.7] - 2026-12-24

- Track Guide Mode, for learning a circuit in Le Mans Ultimate: pick "Track
  guide" under Mode in the start window, go out alone in Practice or on a
  Test Day, and after an out-lap and 3 warm-up laps Bernie gives a short tip
  before each corner. Nothing else is said. Not yet tried in the real game.
- The Pit screen shows the rivals' pit stops in a race: the car of your class
  ahead and the one behind, in the pits or boxed this lap, stops made and
  the next stop due.
- Main shows Execute Race Plan only when a saved plan is available.
- This update comes by itself, with the game closed.

### Added

- Track Guide Mode, for learning a circuit (Le Mans Ultimate only for now).
  The start window has a new **Mode** choice at the top of its right-hand
  side: **Race engineer** (as always, and the default) or **Track guide**.
  While Track guide is picked the window says, in red, "Track Guide Mode
  works only in practice or a test day with no other cars on track." Pick
  it, press **Start** (or **Restart**) and go out alone in Practice or on a
  Test Day. As the car leaves the garage Bernie says: "Out lap and then 3
  laps before we start. Warm up slowly. Don't push until the tyres are warm.
  I'll guide you through the rest of the track after lap 3." The app counts
  your own crossings of the line (never the game's lap number); after the
  out-lap and 3 laps she says "Track guide on." and from then on a short tip
  before each corner, by its name or number: "TGR Corner. Brake hard, trail
  the brakes to the apex." A corner with no tip is only named ("Turn 6,
  left."). One line a lap for each corner, going through that corner's tips
  lap by lap, the ones for your class first (LMGT3 and GTE, or Hypercar,
  LMP2 and LMP3). A name with an accent is said in plain letters ("Paul
  Frere", "Portimao") and "13th Corner" as "Thirteenth Corner"; the screen
  shows each name as it is written. Each is timed to end at least 1.5 s
  before the braking
  point; one that would be late is dropped, never said late. Where the
  corners are is learnt from your own laps (where you slow down), since the
  game's start line is not the real timing line; until your laps line up
  with the layout's corners the screen says LEARNING THE TRACK and she says
  no tips, trying again after each lap.
  Nothing else is said in the mode: no lap times, gaps, fuel, tyres, flags,
  faster cars, penalties, track limits, plans, weather or Ask Bernie. What
  still gets through: the pit limiter calls ("Limiter.", "Limiter off."); a
  puncture, a lost wheel or bodywork and a failed tyre as the warning and
  "Box this lap." alone ("Puncture, front left. Box this lap."); the voice
  on/off key, the repeat key (the last guide line again) and Test voice.
  Main and the Pit screen show only the track guide, in big type: WAITING,
  WARM-UP with "Out lap" or "Lap 2 of 3", LEARNING THE TRACK, GUIDING with
  the next corner ("Turn 1 · TGR Corner · right") and its tip, the last line
  said and the circuit. Stops, Review and Setup, if opened, show a cover:
  "Track Guide Mode is on".
  Another car on track at any moment (out of the pits and its garage), a
  qualifying, warm-up or race session, iRacing or the demo race: the screen
  says DISABLED with the reason, she says "Track Guide Mode disabled." once,
  and it stays off for the rest of that session.
  Back to the garage (Esc) starts the count again and the opening call is
  said again at the next exit; a pit stop you drive into changes nothing,
  and no tip is said in the pit lane.
  Tips are packed for 35 of the game's 41 layouts, at all 20 circuits (4 of
  the 35 are not recognised until the game's own name for them is added, and
  10 more have not been seen under the game's name yet: the user manual
  lists them). On a layout with no guide, or one the app does not recognise,
  she says the warm-up words and "No track guide for this layout yet." The
  tips come from our track research (`docs/TRACK-CORNERS.md`) and public
  lap-guide videos, in our own words, and have not all been checked on
  track.
  In the mode there is no practice data run, no race plan and no Ask Bernie,
  and the race engineer never asks Claude. The start window's status line
  starts "Track Guide Mode", and its box of what the app prints is three
  lines shorter (7, not 10) to make room for the Mode row: the window is no
  taller.
  New `race_engineer/trackguide.py` and `race_engineer/trackcorners.py`, the
  packed `race_engineer/web/track-corners.json` (in the download with the
  pages, never served), `run.py --mode engineer|track-guide`,
  `state["track_guide"]`, and `"mode"` in `/api/health`; in the mode `POST
  /api/datarun`, `POST /api/plan` and `POST /api/bernie` answer 409 with the
  reason. Race engineer mode is as it was. Not yet tried in the real game.
- The Pit screen shows the rivals' pit stops. In a race, in race engineer
  mode, two lines under the gauges: one for the car of your class ahead and
  one for the car behind (the same two cars as Main's rival line), by car
  number: "AHEAD #23 · IN THE PITS · 1 stop · due lap 14 (est.)" and
  "BEHIND #51 · BOXED THIS LAP · 2 stops · due lap 15". Each says whether
  the car is in the pits now ("IN THE PITS", on amber) or was in the pit
  lane during your last lap ("BOXED THIS LAP", where Main's line says
  "boxed"), how many stops it has made ("no stops", "1 stop", "2 stops")
  and its next stop: "due lap 14", with "(est.)" when the lap comes from
  its class's stops or from earlier races here and not from its own
  stints, "past its stop lap" once it has run past the latest lap it could
  be due, or "next stop not known". The next stop is left out
  when the app has no figure for that car just then: you are in the pits,
  there is no plan yet, or, for the car behind only, you have no stop left
  to make or it is too far back to matter to your stop. No names, pace or
  gaps: Main has those. Nothing new is said by the voice. A line is hidden
  with no car on that side, and both outside a race, once the race is over
  and in Track Guide Mode. The call comes first: the lines give way while
  they would leave the big call less than about a sixth of the screen's
  height, and come back when there is room. On a short screen (540 points
  tall) with three plan buttons that is while a row of warnings is
  showing, on a 720-point screen while two rows are, and a phone held on
  its side has no room for them. The buttons never move for them. Le Mans
  Ultimate and iRacing alike. The page only
  (`race_engineer/web/pit.html`): the app sends nothing new. Checked in a
  browser against made-up race states, not yet in the real game.

### Changed

- Main's **Execute Race Plan** button is shown only when a plan is
  available: at least one saved plan for this game, track and class in a
  session (what the button's box would list), or at least one saved plan
  before a session. With none it is hidden, and Practice Session has the row
  to itself; save a plan in the start window's Race Day Brief and the button
  appears by itself within a second or two. New `state["saved_plans"]` (the
  count, also in the waiting state; 0 with logs off or a saved plans file
  that cannot be read). The saved plans file is looked at once a second at
  most and read again only when it has changed; if another program is
  holding the file at that moment the button stays as it was and the file is
  read at the next look.

## [0.7.6] - 2026-12-24

- Bernie now calls rivals' pit stops, stopped or slow cars ahead, slower
  classes and a car of your class lapping you, and tells you how the stops
  went ("Undercut worked.").
- With 3 laps to go she tells you if you can catch the car ahead or hold off
  the one behind, and keeps the radio to what matters.
- Le Mans Ultimate: damage, punctures and lost parts are called, with what the
  repair costs, and the weather forecast marks the stints where rain may come.
- Ask Bernie: the app now does all the sums and checks Claude's words, and
  "API Costs" in the start window shows what Claude has cost.
- iRacing: slow-down flags, closed pits, the pit box tyre readings, Lone
  Qualify, replays, the grid and the white flag are all handled.
- This update comes by itself, with the game closed.

### Added

- Docs: `docs/TRACK-CORNERS.md`, a research report on every Le Mans Ultimate track and layout
  (20 circuits, 41 layouts, 626 corners): corner numbers, names, directions, rough distances
  from the line, and short per-corner driving notes from public lap-guide videos in our own
  words. Nothing in the app uses it yet.
- iRacing: a yellow ahead from a car off the track. iRacing gives no place
  for a local yellow, so Bernie said nothing of one with iRacing. Now a car
  off the track ahead (`CarIdxTrackSurface`), slower than 37 mph for a second,
  is said once as it comes within 1000 m ahead (from 400 m on the stopped or
  slow car call says it): "Yellow in sector two, car off the track.", or "two
  cars off the track.". A car running wide at speed is nothing; a car parked
  off the track is said once; again only after the car has been back on the
  track for 5 s and goes off again, and never within a minute. Never on an
  oval, under a caution, in Lone Qualify, on pit road, at the start or with
  you not driving, and never a car in the pits, on its way in or just out.
  Urgent, short and news only: it changes no stop or plan. New
  `state["off_ahead"]`. The idea comes from CrewChief V4 (MIT licence), whose
  iRacing side calls an incident ahead from a car stopped off the road; our
  code is our own. Not yet seen live. Le Mans Ultimate as it was (its sector
  flags give "Yellow in sector two.").
- iRacing: the fuel set in the pit menu. The app now reads the litres to add
  (`PitSvFuel`) and whether fuel is ticked (`PitSvFlags`), and checks them
  against the next stop as it does Le Mans Ultimate's FUEL item: Main's fuel
  panel shows "Pit menu fuel: set +30L · needs +42L", the Pit screen warns
  "Pit menu fuel too low: set +42L" (or "Pit menu fuel not ticked: set
  +42L"), and Bernie says "Pit menu fuel too low. Set plus 42 litres." or
  "Pit menu fuel not ticked. Set plus 42 litres." once a stint, after the
  3-laps countdown. The rejoin's range from a lap out now runs to the fuel the
  menu puts in, not a full tank. Read only: the app never changes the pit
  menu. New `extra["pit_menu_fuel"]` for iRacing, `player.menu_fuel_ticked`.
  The idea comes from CrewChief V4 (MIT licence), which reads the same
  variables; our code is our own. Not yet seen live. Le Mans Ultimate as it
  was.
- API Costs in the start window. Right under the Claude key (**Add or
  change the key...**, **Remove key** and the "Key loaded" tick), the start
  window now shows **API Costs**: the last session's Claude calls and what
  they cost, and the total so far since the first call was counted, in one
  line, for example "Last session: 12 calls, $0.41 · Total since 1 Dec 2026:
  85 calls, $2.93". The window is no taller for it. Every Claude API call the app makes is
  counted: the plan picker, Ask Bernie, the rain check and the Race Day
  Brief's "Ask Bernie to check these plans". Each answer's input, output and
  cache tokens are priced at Anthropic's list prices, kept in the app
  (Claude Opus 5.5: $4 a million input tokens, $20 output, $0.20 cache reads),
  so the figure is an estimate and Anthropic's own bill is the real one. A
  call that fails before an answer comes back is not counted; a refusal is,
  at nothing when it came before any answer in a kind Anthropic does not
  charge for. A session is one run of the race engineer, or one opening of
  the Race Day Brief.
  The record is `logs\api-costs.json`: numbers only, never the key, the
  prompt or the answer. It is never shown on Main, the Pit screen or any
  other page the app serves, never in `/api/state` or `/api/health`, and
  never spoken. Nothing limits the calls; rival driver names, the model and
  the timeouts are as they were.
- New pit cycle result: how the stops worked out against a class rival.
  Bernie offers the undercut or the cover before the stops; now she also
  says how it went. When you and a class rival (the car the undercut or the
  cover was about, else the class car directly ahead or behind as the stops
  began) have both really stopped, within 3 laps of each other, and the gap
  has settled after both out-laps (steady over a lap, so not traffic or a
  slow out-lap), she says once whether the place was kept, won or lost, the
  gap now and the net seconds gained or lost over the stops: "Undercut
  worked. You're ahead of car #23 by 1.8, you gained 4 seconds in the
  stops.", "Overcut worked. ...", "Place kept. You're ahead of car #23 by
  2.0, you lost 1 second in the stops.", "Car #23 got ahead in the stops.
  0.9 behind, you lost 2 seconds in the stops.", "Car #23 stayed ahead. 0.9
  behind, you gained 0.6 seconds in the stops." ("the stops were even" under
  half a second). Nothing is said when either car's visit was a
  drive-through, a penalty served or a repair that makes it unfair, for
  stops more than 3 laps apart, or for a gap that never settles within 5
  laps; never in the pit lane. One result a stop of yours, the undercut's or
  cover's car first. It waits for a quiet moment like the gap trend, is
  worded from the gap of that moment and dropped if either car is back in
  the pit lane. Le Mans Ultimate and iRacing; car numbers only, as the other
  calls. The gap calls setting covers it. New `state["pit_cycle"]`
  (pitcycle.py).
- New catch or defend call near the end of a race. Once a race, with about
  3 laps to go (in a timed race only once the app is sure of the laps left,
  as the quiet end of the race), Bernie projects the gap to the class car
  ahead and the class car behind to the flag, from how fast it has closed
  over your last few clean laps, and says one short line: "Car #7 ahead,
  2.1 seconds. Closing 0.6 a lap. You'll be on him on the last lap.",
  "Car #23 behind, 1.5. He's 0.3 a lap quicker. You'll keep it.", "Car #7
  ahead, 6 seconds. Not catchable." (both cars in the one call, the car
  ahead first). The closing rate is the middle of the last 3 clean laps
  (2 at least): no lap with a stop by either car, no lap you lost in
  traffic (1.5% or more off your pace) or spoiled by a hit, a spin or an
  off, no lap with a yellow lit, and the other car's lap over yours one of
  its pace laps, not 1.5% off its pace either (a lap of the car behind is
  waited for until it is done; one already known off its pace is not). A car
  within half a second already, not pulling away, is "You're on him." ("He's
  on you."), never "Not catchable.". Only a car under 30 seconds
  away (the end-of-race rule); nothing when neither is. A car in the pit
  lane or with a stop still to make before the flag is left out, and
  nothing at all is said while you are in the pit lane or still have a
  stop to make, under a full-course yellow (iRacing) or with only the last
  lap to go. It waits for a quiet moment like the gap trend, is worded from
  the gaps of that moment, and a lap call's gaps still waiting are dropped
  for it (it says them). Le Mans Ultimate and iRacing; car numbers only, as the other
  calls, and rival driver names as they were. The gap calls setting covers
  it. New `state["end_gap"]` (endgap.py).
- A car of your class lapping you. In a race, when a car of your own class
  that is a lap or more up on you (counted from the laps and how far round
  the lap each car is: a car on your own lap, fighting you for a place, never
  counts) comes up 4 to 0.6 seconds behind you on the road, Bernie says it
  once: "Class leader behind, car #7, 2 seconds. He's lapping you." for the
  leader of your class, "Car #7 behind, a lap up, 2 seconds. He's lapping
  you." for any other. Until now a car of your own class was never called
  from behind. Once each time it comes up behind you (again only after it
  has gone past, dropped back more than 6.5 seconds or been into the pits)
  and at most once for the same car every 4 minutes. Never while you or that
  car is in the pit lane, never for a car stopped or out of the race, never
  in practice, qualifying, warm-up or Lone Qualify, and not before the start,
  under a full-course yellow (iRacing: a car still there when it ends is
  called then, once) or after your finish. A faster class
  closing from behind is still called as before, and first: the lapping call
  goes in the next moment after a faster car's call or the blue flag. It
  waits for a pit call or Bernie's plan being said like the faster cars'
  calls, is dropped rather than said late, and one the voice drops unsaid is
  said again once if still true. Le Mans Ultimate and iRacing; car numbers as
  the other calls, rival driver names and the track limits calls as they
  were. The traffic calls setting (`--traffic-calls`, the start window's and
  the Setup page's tick) covers it. New `state["traffic"]["lapping"]` and
  `lapping_wait` (traffic.py).

### Fixed

- Le Mans Ultimate: at the start the app no longer asks the game's web API for every page twice
  in a row. The reader now starts after the first snapshot, so the new session that snapshot
  begins does not clear it straight after its first round.
- iRacing: a lap with a 1x now does not count. iRacing gives a 1x for four
  wheels off the track, and the app only knew a lap was off when it saw your
  car off the track itself, which a short cut between two readings can miss.
  Now your incident points (`PlayerCarMyIncidentCount`) going up by exactly 1
  mark the lap in progress as one that does not count, as an off already did:
  it is left out of the pace, best laps, sector bests, the lap comparisons,
  the practice data run and the car book, and the lap log says `invalid_from`
  `incident_1x`. A 2x (a loss of control) or a 4x (contact) is not a cut and
  marks nothing. Never on the out-lap, never before a race's green (the grid,
  the pace laps), never while you are not driving (the count is read afresh
  when you are back), and a 1x a moment after the line for an off seen just
  before it belongs to the lap before. A best lap iRacing gives that is such
  a lap is replaced by your best before it. The idea comes from CrewChief V4
  (MIT licence), which marks the lap invalid on a 1x; our code is our own.
  Not yet seen live. Le Mans Ultimate as it was.
- iRacing: the pit limiter reminders while a replay plays. Watching a replay
  at live time, iRacing's `EngineWarnings` is the replayed car's, so "Limiter."
  or "Limiter off." could be said for a car you were not driving. Now the
  limiter reminders are made only while you drive the car (not in a replay, not
  while a team-mate drives). Not yet seen live.
- iRacing: the slower classes ahead early in a session. Checked and now
  tested: with no laps yet and no `CarClassRelSpeed`, the classes' estimated
  lap times (`CarClassEstLapTime`) alone say which class is slower, so "GT3
  ahead, 3 seconds." is said from the first lap, as CrewChief V4 takes the
  estimate for a class's pace. No change to how it works.
- iRacing: the grid order before the green. On the grid and through the pace
  laps iRacing's own positions are 0, so the app placed the cars by their
  car index: the wrong place, class place and cars ahead and behind on the
  standings until the field had spread out. Now a race takes its places from
  the qualifying results in iRacing's session text (`QualifyResultsInfo`: the
  overall order, and each class in its own class order) until the leader
  starts lap 1 (`CarIdxLap`; a build without it: the green), then from the
  road, with the grid breaking a tie between cars level on it. With no
  qualifying results, as before. The idea comes from CrewChief V4 (MIT
  licence), which uses the same results until the green and lap 1; our code
  is our own. Not yet seen live. Le Mans Ultimate as it was.
- iRacing: the last lap after the clock in practice and qualifying. iRacing
  shows the chequered flag as the practice, qualifying or warm-up clock runs
  out, while the lap you are on still counts; the app took the flag as the
  end of the session, so Bernie went quiet on that lap (no faster car behind,
  no lap or best lap call on a final qualifying lap). Now, as for Le Mans
  Ultimate, the session is over only once you finish that lap at the line
  (that update still logs, calls and counts it), or you are in the pits or
  the garage, or at the cool-down, where CrewChief V4 has iRacing's practice
  and qualifying finished (the idea from CrewChief, MIT licence; our code is
  our own). Lone Qualify the same. A race is as it was. Not yet seen live.
- iRacing: timed races and the white flag. iRacing ends a timed race at the
  leader's first crossing after the white flag, and decides the white flag on
  the leader's predicted lap, so the race can run a lap past the first
  crossing after the clock. The app ended the race there: it could call you
  finished a lap early (fuel and tyres frozen, "Finished" on the pit screen)
  and plan the last fill a lap short. Now the app reads the white flag; until
  it is out the race is never over because the clock ran out (a lap follows
  the leader's), and the laps left and the fuel to the end allow 10 s more
  clock for the extra lap (CrewChief V4's margin); once it is out the
  leader's last lap is a fact. iRacing may also set the clock going again at
  the white flag or at 0: the app holds the clock, so that adds no laps. The
  ideas come from CrewChief V4 (MIT licence); our code is our own. Not yet
  seen live. Le Mans Ultimate and the demo race as they were.
- iRacing: Lone Qualify and cars not on the track with you. In Lone Qualify
  the other cars are on their own track (iRacing still sends them in the
  telemetry), but the app treated them as if they were on yours: a faster
  car closing behind, a slower class ahead, a blue flag, "Clear." after a
  "pass", a fight or a pack holding Bernie's calls, and a car "stopped" on
  the map's incident list could all come from cars that were never there,
  on your most important laps. Now in Lone Qualify nothing is said about any
  other car, the traffic box shows none, and no incident is logged. And the
  standings left out every car that was never in your world: in Lone Qualify
  you were P1 of 1, and in practice or qualifying a car that set a time and
  went to the garage before the app started was missing. Now, outside a
  race, such a car is kept, in the pits, with its place (iRacing's position,
  else the session's results), its best and last laps and its laps from the
  results; the results also place a car whose live position is still 0. A
  race leaves out a car never on the track, as before. The ideas come from
  CrewChief V4 (MIT licence), which keeps these calls out of Lone Qualify
  and takes practice and qualifying places from the results the same way;
  our code is our own. Not yet seen live. Le Mans Ultimate as it was.
- iRacing: nothing measured while you are not driving. With a team-mate
  driving your car, or watching the race live from outside the car (a
  replay at live time, or the app started during a replay), the app read the
  car's own telemetry as yours: an empty or stale fuel figure could show a
  dry tank, feed a lap's burn and bring "box" calls, and Bernie talked to a
  driver who was not in the car. Now, while a replay plays or your car is on
  the track with iRacing's IsOnTrack false (for a second, so getting in does
  not count), the standings go on but nothing is taken from your car: the
  fuel, the tread and the repair stay at your last figures (never an empty
  tank), no lap time, fuel burn, tyre wear, practice data run or car book
  figure is taken (the lap log says why), and no call is made, in the pits
  too. Main shows "Replay playing", "Team-mate driving" or "Not in the car"
  beside the flag. Back in the car it is all read live again at once. A
  replay gone back in time is still the wait it was. The idea comes from
  CrewChief V4 (MIT licence: its fuel sums stop while a replay plays); our
  code is our own. Not yet seen live. Le Mans Ultimate as it was.
- iRacing: tyre temperatures only from the pit stall. iRacing measures the
  tyre temperatures (and the tread) only with the car in its pit stall; on
  track the figures stay frozen at the last stall reading. The app took them
  for live readings: "Tyres are cold" or "All in the window" could come from
  minutes-old figures of the tyres you had just taken off, the tyre report and
  Main showed them as current, and every lap in the lap log got the same old
  figure. Now iRacing sends no live tyre temperatures at all: no cold or hot
  call on track, no lap peak, none in the lap log. The stall reading (the
  hottest of each tyre's three carcass strips, as CrewChief takes it) is said
  once after the stop, as CrewChief does: "Tyres at the stop: front right 70,
  rear left 78 percent left. Temperatures all in the window." (the worst front
  and the worst rear as % left; "Front right hot, 97." for a tyre kept on out
  of the window; "New tyres are cold. Take care." when tyres were changed).
  It waits for the pit exit like every other call and is dropped 2 minutes
  after the reading (CrewChief: older says nothing sensible). On an oval
  (iRacing's TrackType) it gives the two fronts, front right first (their
  temperatures while both are 95% or more left), and never calls a tyre cold:
  cold tyres are good there. Main shows "Temps at the stop, 40 s ago FL 85° ·
  FR 97° hot · ..." in the stall and for 2 minutes after, then nothing; the
  tyre report key adds "Temperatures at the stop, 40 seconds ago: ...". New
  `extra["tyre_stall"]` and `extra["oval"]` from the iRacing reader
  (`iracing_source.StallTyres`) and `state["radio"]["tyres_stop"]`. The idea
  comes from CrewChief V4 (MIT licence), in our own code. **Not yet seen
  live.** Le Mans Ultimate and the demo race as they were.
- iRacing: new tyres shown and counted at the stop. iRacing does not measure
  the tyres it fits until the next visit to the stall, so after a stop on new
  tyres the app kept showing the old set's tread for the whole stint, counted
  the set one stop late (or, after the last stop, never) and named no tyres
  changed in the pit stop log. Now a tyre change is inferred as CrewChief does
  it: a tyre's change bit in the pit menu (`PitSvFlags`) clearing while the car
  is in its stall, may be serviced (`SessionFlags` Servicible) and has no
  required repair left (`PitRepairLeft` 0). That tyre shows 100% left at once,
  the set is counted then (one set a stop, each tyre changed one tyre, so
  "Front Mediums. Keep Rears." is half a set) and the pit stop log names it;
  it stays new until the next stall reading measures it. A garage visit
  (`IsInGarage`) resets the tyres in iRacing without the telemetry showing
  it: all four show new and the set is counted. Unticking a tyre in the stall
  reads as a change, and a change made while you went to the garage is missed
  (CrewChief says the same). New `extra["tyre_change"]` from the iRacing
  reader. **Not yet seen live.** Le Mans Ultimate as it was.
- iRacing: a furled black flag is a slow-down, not a penalty. iRacing shows a
  black flag with its Furled bit (0x80000) set as the warning for a cut or a
  blocking move: slow down or give the place back, no stop. The app took every
  black flag for a penalty to serve, so a warning got "Black flag. Box this lap
  to serve it." and a reminder every lap, sent you down the pit lane for
  nothing and logged a penalty that was never given. Now only a black flag
  without Furled is a penalty (as before: the box call, the reminders, "Penalty
  served."). A furled one (Furled in `CarIdxSessionFlags` or the player's
  `SessionFlags`) gets "Slow down. Give the place back or lose the time." once,
  after it has stayed out 2.5 s, and "Slow-down cleared." once it has gone for
  2 s; never "box", never a penalty in the lap log. In qualifying a furled flag
  is neither a penalty nor a slow-down, as CrewChief has it. Must-hear: never
  said with a car right alongside, never in the pit lane. The idea and the bits
  come from CrewChief V4 (MIT licence). New `state["slow_down"]`
  (`penalties.SlowDownWatch`) and `extra["slow_down"]` from the iRacing reader.
  **Not yet seen live.** Le Mans Ultimate as it was.
- iRacing: no stop under a caution while the pits are closed. iRacing closes
  the pits as its caution comes out, until the field is behind the pace car,
  and a stop then is penalised; the app still offered "Pit now: Stop at the end
  of this lap while the yellow makes it cheap.", priced the stop at 45%, and
  the box calls went on. Now, while `PitsOpen` is false under the caution
  (`model.pits_closed`, `state["session"]["pits_closed"]`): no stop is cheap
  (the plans are worked out as under green), and nothing Bernie says has "box"
  in it. The box calls, the countdown, "Box, box.", the crossover's "Box for
  wets.", the plans read out, the pit window, the penalty reminders and
  where you would rejoin ("Rejoin P5.") are held and made again once the pits open, if still true then. A puncture, a
  failed tyre, a lost wheel or bodywork and a new penalty are still said, with
  "Pits closed." in place of the box words ("Puncture, front left. Pits
  closed.", "Black flag. Pits closed: serve it when they open."). The one
  exception is an emergency: fuel or energy that will not last until the pits
  can open again (one lap past the next pit entry) gets "Pits closed. Fuel
  won't last: box as soon as they open." When they open with something held,
  "Pits open." first, once, and the box call that is due follows; from then the
  cheap stop under the caution works as before. Ask Bernie's answer and the
  keys' words say "Pits closed. Stop when they open." for "Box this lap"
  (`pitcalls.closed_words`). The Main and Pit screens' flag chip reads "Full
  course yellow · Pits closed" in red, and the big call that says box this lap
  or box now reads **PITS CLOSED** ("Stop when they open."), and Main's
  strategy headline that says box reads "Pits closed. Stop when they open."
  ("Pits closed. Stop when they open. Puncture, front left."). Claude is told
  too: the race picture's new `pits_closed`, in the glossary of both prompts.
  The idea comes from CrewChief V4's caution phases. **Not yet seen live.**
  Le Mans Ultimate as it was: it has no full-course yellow and no `PitsOpen`.
- iRacing: four small quirks. A car slot taken over by a different driver
  (in open practice and hosted sessions a driver who leaves frees the slot
  for the next to join) kept the old car's stops, lap timing and speed; now,
  outside a team race, a new car number, iRacing member (`UserID`) or car
  model in the slot starts a fresh record (one missing from the session text
  for an update is no change, and the new car's stop count starting at 0 is
  not taken as a stop to re-ask Claude about; in a team race a driver change
  is the same car, as before). Classes were named car by car from the class's
  short name, which is often empty in AI and hosted sessions, so one class
  could split (a "Porsche 911 GT3 R" in GT3, a "Chevrolet Corvette Z06 GT3.R"
  in a class of its own), with wrong class places, class best laps and
  traffic calls; now each iRacing class (`CarClassID`) has one name, two
  classes never share one (GTD beside GT3 stays "GTD"), and a session with
  one class (`NumCarClasses` 1) is one class. iRacing sends the odd wild
  speed (over 400 m/s for your car; other cars jump when the network puts
  them right): a speed over 110 m/s (about 246 mph) or below -20 m/s is no
  longer used anywhere, the car keeps its last good speed, so no spike
  reaches the straight-line speeds, the traffic calls or the stopped or slow
  car check, and a spike in the middle of your lap no longer throws away the
  lap the map is being drawn from. And with more cars in the session than the 64
  iRacing sends to apps, your car past them left the app waiting for your
  car for good with no reason given; Main now says so, with the setting that
  fixes it (close iRacing, then in `Documents\iRacing\app.ini` under
  `[Misc]` set `irsdkLogAllCar=1`, and start iRacing again; the app never
  edits the file). The ideas, and the speed limits, come from CrewChief V4
  (MIT licence); our code is our own. Not yet seen live. Le Mans Ultimate as
  it was.
- Le Mans Ultimate: the last lap after the clock in practice, qualifying and
  warm-up. When the clock runs out the game goes straight to "session over",
  but the lap you are on still counts once you finish it. Bernie used to go
  quiet at once, so that lap's time, best lap and sector calls were never
  said, and a practice data run ended at the clock, without that lap's fuel,
  energy and tyre wear, cut short by the session's end, so the 60 or 90
  minute session it had driven to the end did not count. Now
  the session is over only once you finish that lap at the line, or you are
  back in the pits or the garage (or at the monitor, or 10 minutes after the
  clock ran out). Until then the lap time, sector and best lap calls go on as
  on any lap: "Lap 1:39.2, best lap." at the line, then quiet. The data run
  counts that lap and ends after it with "Data run complete.". A second stint
  that the clock left one lap short of its plan, with that last lap driven to
  the line, is the end of the plan and counts as the practice session. Races
  are as they were: the leader's flag ends them.
- Le Mans Ultimate: Bernie no longer calls race-hot tyres cold. The tyre
  temperatures are now read and judged the way CrewChief does it, and
  CrewChief gets Le Mans Ultimate's right. At each of a tyre's three points
  the app takes the inner layer averaged with the carcass. Where the game
  does not give both, it takes that point's surface. The three points are then
  averaged. This one figure is used for every call, the main page and the
  Pit page. The surface alone, used before, reads 20 to 30 C lower at race
  pace. At Interlagos, tyres the game showed green at 73 to 89 C were said
  as "Front left cold, 70 ... Rear left cold, 51", with "Tyres are cold" on
  the out-lap. A point the game leaves at 0, or that is not a number, is
  not used, so it cannot pull a hot tyre down to cold.
- Cold or hot is now judged on each tyre's peak over the lap, not on one
  reading, and never on the game's optimal temperature. Over the first half
  of a lap the lap before's peak still counts, so a tyre report at the line
  judges a whole lap, not the readings after the main straight (never the
  old tyres' peak after a stop). GT3, GTE, LMP2 and
  Hypercar (iRacing's GTP too) are cold under 55 C, in the window from 55,
  hot from 95 and very hot from 140. With the game's own Tyres screen at
  race pace (84, 89, 73 and 76 C, all green) the report says "All in the
  window." and no warning is made. The figure said and shown is the
  temperature now; the word is from the lap's peak.
- The track map no longer draws the pit exit and entry roads. Le Mans Ultimate
  counts a car out of the pits on those roads, so the map took them in from
  the lap you left the pit box on, and on later laps your car looked to be
  off the track. The map is now drawn from whole clean laps only: from the
  line to the line, never in the pits or the garage, never stopped, no jump,
  and clear of the pits for 20 seconds either side, so never an out-lap or an
  in-lap. The player's clean laps come first; other cars' clean laps fill in.
  iRacing's map (one clean lap of your own car) gets the same 20 seconds
  either side, for a pit road that crosses the line.
- A map saved by 0.7.5 or earlier (and the Watkins Glen map that comes with
  the app) is shown until a new one has been drawn from clean laps, then
  replaced, once and on its own; the pit lane measured from your stops stays
  in the same file. Maps drawn the new way are marked `"outline_v": 2`.
- Practice data run: "You are on 0.85" and the start load are now what is
  in the car. The cause, found in the code: the start load's fuel ratio was
  the pit menu's, read again on every garage update until the car left, and
  "You should see 60 litres" was that menu ratio times the energy, taken to
  be what the game loads. So the ratio said at the start call (the menu as
  read a few seconds into the garage) and the start load the run kept (the
  menu as last read before the car left: 0.85 on that run) could differ,
  and nothing said so. Out of the pits the run then took litres over
  energy % from the first reading off the pit lane as the ratio "you are
  on", with no word that it was the car's reading and not what the driver
  set. When the two differ (60 litres on the dash, 85 litres in the tank)
  the run said a ratio the driver never set. The code cannot tell which of
  the game's two figures was wrong on that first stint (nothing keeps the
  tank reading from before the garage load), so now the run reads the tank
  the way CrewChief does: out of the pits, once the car is moving, and again
  on the out-lap when the fuel rises by more than 1 litre. Bernie says once,
  plainly, what the car reads: "The car reads virtual energy 100 percent.
  Fuel ratio 0.85. 85 litres. Not the 0.60 in the pit menu: the run follows
  the car." The stop is planned from that load, on whichever of the fuel
  and the energy runs out first. The ratio line says "The car reads 0.85,
  not the 0.60 in the pit menu" when the car's figure is not the one he set.
- With no lap time or burn known as the car leaves (a first run), the
  out-lap check cannot say the lap to box on: Bernie now says it once the
  stop is first planned, on what the car really carries: "The fuel runs out
  first. Box at the end of lap 14."
- With nothing known yet, the start call no longer says "Fuel ratio 0.60.
  You should see 60 litres" from the pit menu. It says what to set (full
  energy) and "I will read the fuel ratio from the car and measure it". The
  Pit page shows "Fuel Ratio: read from the car" for it.
- A 60 minute data run that started full because Bernie called a full start
  (nothing known yet, or a car too thirsty for a light start) now counts as
  the 60 minute session. Only a full start the driver chose against her
  light call does not, and only then does the end line say so ("A full
  start against my light call is not the 60 minute session."). The car book
  keeps why each session's start was full (`starts`).
- Each stint keeps its own load: the first stint the car's real start ratio,
  the second the real ratio after the stop. The stop's ratio never writes
  over the start's.
- A session done shows at once on the main screen when the data run ends,
  not only once the car book is read again.
- Le Mans Ultimate: a puncture is now called. Before, a tyre counted as
  failed only when its tread was under 2%, so a puncture with tread on the
  tyre got no call and no stop. The app now reads each wheel's flat flag and
  tyre pressure (the idea, and the 30 kPa line, from CrewChief). A tyre is
  punctured when the game marks it flat, when it reads under 30 kPa, or when
  it has lost 30 kPa more than any other tyre since the pit exit and is the
  lowest of the four, held for 2 seconds. Tyres warming up, cooling on a slow
  lap or in the rain, or one tyre heated by a lock-up, give no call. Bernie
  says it once, at once, as the box call: "Puncture, front left. Box this
  lap.", with what the car takes. The stop is planned for this lap with at
  least that tyre's axle new ("Front Mediums. Keep Rears."), and the rest of
  the race from there; a locked plan counts down to that stop too, and in
  the pits the stop still shows the new tyres. Main and the Pit screen show
  which tyre is down. No call in the pit lane or before the car has left
  the pits. The warning clears once the tyre is changed. If the driver
  stays out, the next lap's box call is said as for any stop. iRacing gives
  no live tyre pressure or flat flag, so there is no puncture call there.
- Le Mans Ultimate: a replay is no longer read as if it were the race (the
  idea from CrewChief). Before, watching a replay (the start, say) fed its
  laps into the fuel, tyre wear, lap times, the practice data run, the car
  book and the track map, and a replay's fuel could show on Main. Now the
  app pauses while a replay plays: Main and the Pit screen say "Replay
  playing. Paused until you are back in the live session.", and nothing from
  the replay is counted, logged, learnt or said. When the replay ends the
  same session goes on, and a practice data run carries on with it. A replay
  is when your car has no live driver in the game's data (`mControl` 3,
  replay).
- Le Mans Ultimate at the monitor or in the garage screen (`mInRealtime` 0):
  no lap, fuel, energy, tyre wear, lap time, sector, cold-tyre, map point or
  practice figure is counted, and no driving call is made (no lap times, gaps,
  traffic, "Clear.", box countdown or tyre calls). What the garage needs
  before the car goes out goes on as before: the practice data run's lines
  and the race brief are said, the pit menu is read, the repeat key answers,
  and the race plan and the brief are worked out. The lap log marks such a
  lap `not_driven: "monitor"`.
- Le Mans Ultimate: laps the AI drives in your car (`mControl` 1) are no
  longer taken as yours. They are not clean laps, so they set no fuel, wear
  or pace figure and are not drawn on the map. Nothing is said about it.
  The lap log marks such a lap `not_driven: "ai"`. Not yet seen live: the
  values the game gives in a replay and at the monitor.
- Le Mans Ultimate: a lost wheel or lost bodywork is now called and planned
  for. Before, the damage came only from the dent total, so a car with a
  wheel gone could be told no more than a few dents. The app now reads the
  game's flag for each wheel that has come off and the car's flag for a part
  that has come off (`mDetached`; the idea from CrewChief). Either one is
  major damage. Bernie says it once, at once: "You've lost the front left
  wheel. Box." or "Bodywork off: heavy damage. Box this lap." With the box
  call for the lap still to say, it is that call too, with what the car takes
  and "Repair the damage." The stop is planned for this lap with the repair
  in it, and the rest of the race from there; a locked plan counts down to
  that stop too. With no repair figure from the game, a lost part counts as
  at least 4 dent points of repair (about 44 seconds at 11 seconds a point,
  or what your repaired stops in that class took). Main shows the wheel as
  "WHEEL LOST", the damage line and "Repair" in the stop box; the Pit screen
  shows "BOX THIS LAP" with what is lost. It is found only out on the track
  with you driving (never in the pit lane, at the monitor, with the AI
  driving or in a replay), and it clears with the repair in the pits. A
  puncture on a wheel that is off is not called as well. A stop made with a
  part off is marked so in the pit log and teaches nothing about the repair
  time a dent point takes, in that race or later. iRacing gives no
  such flag, so there is no call there. Not yet seen live: how the flags
  move in Le Mans Ultimate.
- The download's self-test (`--self-test`) now imports every module again:
  the brake, pit limiter, lost part and puncture modules added since 0.7.5
  were missing from its list, so a download without one of them would
  still have passed. The new local yellow module is on it too.
- Practice, qualifying and warm-up: the gaps are now the differences in best
  laps, as the game's own standings show them (the idea from CrewChief).
  The places there go by best lap, but the gaps were still worked out from
  where the cars were on the road, so a car 0.3 s off on best lap could read
  "+23.4" or "+2 laps". Now the timing table (headed "Best gap", the fastest
  car "Fastest", the rest to a thousandth: "+0.312"), the "Class ahead ...
  Class behind" line ("0.438 s on best lap"), the class rivals sent to
  Bernie and the gaps key ("Gap ahead 0.4 seconds on best lap, car 7.", in
  the pits too) all go by best lap, 0 laps apart and with no closing rate.
  A car with no lap time yet has no gap. Both games.
- Le Mans Ultimate: a lap the game does not count is no longer used for pace
  (the idea from CrewChief). The app now reads the game's count-lap flag for
  every car (`mCountLapFlag`: 2 while a lap counts with its time), a second
  word on lap validity beside your car's lap-invalid flag
  (`mLapInvalidated`), which says nothing about the other cars. A lap the
  game takes away (track limits, a cut: the flag dropping from 2 on the lap)
  is not used for your lap times and pace average, the lap shape, the
  practice data run or the car book, nor for any car's pace, best lap or
  sector bests, the gaps worked out from pace, your stint against the car
  ahead, the tyre and stint figures or the wet-or-dry crossover. A lap your
  own lap-invalid flag marks is now left out of these the same way (before,
  only its sector bests, the pace, sector and consistency keys, the practice
  data run and the pit lane figures left it out; its lap time, the lap shape,
  the car book and the saved session's averages took it). Out-laps and
  in-laps are left aside, as CrewChief does. When the game's best lap is a
  lap it did not count, the best used is the quicker of the best before it
  and the laps seen counted. The lap time stays on the timing table, and the
  live fuel, energy and tyre wear figures still count the lap. The lap log
  says which flag marked a lap (`invalid_from`: `count_lap_flag`,
  `lap_invalidated`) and whether the game counted it (`counted`); each timing
  table row has
  `last_lap_counts`. The app only reads. iRacing gives no such flag. Not yet
  seen live: the flag on a cut lap.
- A rival's pit stop is no longer said or shown as pace. When the class car
  ahead stopped and came out still ahead, the next lap call said "Gap ahead
  12.4 seconds, gained 28 seconds", Main showed "closing 28 s/lap" and Claude
  saw a rival 28 seconds a lap slower. Now a lap with a stop in it has no
  closing rate: that car or you in the pit lane at any moment of the lap (a
  pit lane across the line spoils the lap after it too), or its stop count
  going up. The radio says "Gap ahead 32.4 seconds, they boxed." for that
  car's stop and the gap alone for yours, Main shows "boxed", and Claude and
  Ask Bernie get no closing rate, with `stop_in_lap` saying whose stop it was
  (`"rival"` or `"player"`). Le Mans Ultimate and iRacing.
- One rule now decides which of another car's laps are its pace
  (`rivallaps.py`), for the gaps in seconds, the race end, the rejoin and the
  stint pace call against the car ahead alike. Up to now the stint pace call
  kept lap 1 of the race and laps under iRacing's caution, so one of them
  could turn "same pace" into "4 tenths quicker". A lap counts when it is not
  the opening lap, has no time in the pit lane or under a full-course yellow,
  the car never nearly stopped on it, the game counted it, it was seen from
  the line to the line (its time may come a moment after the line), and it is
  within 7% of the car's own pace (the middle of its last five such laps).
  Laps that really are slower, in rain, count again from the third.
- A driver change in a car starts its pace laps again: in a team race the new
  driver's pace is not the old one's. The change is seen from the driver in
  the car (a short salted code held in memory only, never the name). Le Mans
  Ultimate and iRacing.
- A box call held in the voice's queue is no longer said late. Up to now an
  urgent line had no time limit, so "Box, box. All New Mediums." waiting
  behind Bernie's plan read out late in the lap (about 20 seconds) could be
  said after the pit entry had gone by, and "Box next lap." after the line.
  Now "Box this lap.", "Box, box.", "Box now." and the other box calls for a
  lap are dropped unsaid once the car reaches the pit entry they were for
  (or is in the pit lane), a countdown call ("Box in 3 laps.", "Box next
  lap.") once its lap is over, and a puncture, failed tyre, lost wheel or
  penalty call once the car is in the pit lane. The app tells the voice
  where the car is every update, and both voices (Piper and Windows) check
  it while the line waits, when its turn comes and once more just before it
  starts. Every other urgent line now waits at most 30 seconds. A line being
  said is still never cut off. A box call dropped at the pit entry is called
  again on the next lap as before. "Plan changed. Box lap 16." with what the
  car takes, said on lap 16, is that lap's box call and is dropped the same
  way. A cover call, said once only, that comes after this lap's pit entry
  is kept for the next pit entry rather than dropped at once.
- A traffic warning is no longer lost while a long urgent line is said. A
  faster car's 5, 3 or 1 second call or the blue flag made then could only
  wait behind the urgent line (it is never cut off), was dropped after 1 to
  3 seconds, and counted as said, so it never came. Now they are held while
  an urgent line is being said or waits, and made once it is over at the
  step the car is at then, if it is still closing ("Hypercar, 1 second."
  after a readout that started at 5 seconds, never the stale "5 seconds"),
  and the blue flag if it is still shown. A traffic call the voice drops
  unsaid all the same is due again, and said at the next update if still
  true. The state's `traffic` has `behind_wait` (`"urgent"` while one is
  held).
- A new session (practice to qualifying, a restart) now drops every line
  still waiting in the voice's queue, so no call from the last session is
  said in the new one. A line being said is let finish.
- A call cut off part way, or dropped unsaid after waiting, is no longer
  lost. Until now it counted as said the moment it was handed to the voice:
  a tyre report cut off by "Box this lap." never came again, and its wear
  steps and its "report due" were gone with it. Now a call counts as said
  only once it has been spoken to the end. A routine call the voice loses
  (the tyre report, a wear step, the gaps, the pace, the lap time, the
  weather, the plans, Claude's re-check answer and the like) is said again once the radio is free,
  worded from the figures of then, if it is still true and still fresh:
  within 30 seconds of being lost, and within its own limit (the lap time
  15 s after the line, the rest of the lap call 45 s). A warning (the tyre
  temperatures, the brakes, the tyre warning, a failed tyre, the fuel ratio
  and the pit menu's fuel) is renewed only while it is still current. Anything
  no longer true or stale is dropped, never said late, and a call is said
  again once at most: lost a second time it is dropped, so nothing loops. A
  box call is never said again (its moment has gone, as before); a traffic
  warning dropped unsaid is still due again, now once only. Rival driver
  names and the track limits calls are as they were. The radio log has a
  new `retry` line for each call due again, and a `dropped` line with why
  for one not said again ("too old to say again", "no longer true", "lost
  again"); `tools/radio_log.py` shows "said after a retry".
- iRacing: a stop with fuel and new tyres is now planned as the longer of
  the two, not both added up. The crew does them at the same time, as the
  app's own stop model already said, but the plans put the 18 s tyre change
  on top of the fill: a 34.5 L stop with tyres was 74 s where 56 s is
  right, and a plan that took tyres when it stopped for fuel looked up to
  18 s slower than it is. The time each stop shows, where you come out and
  the plan ranking now agree with the stop model. A driver swap is hidden
  under the fuel and the tyres together. Le Mans Ultimate is unchanged (its
  tyres go on top, as the game's own estimate has them). New field
  `pit_times.tyres_with_fuel`. The Race Day Brief's own sums still add the
  tyres on top.
- Le Mans Ultimate: the repair time now clears as soon as the game's pit
  estimate stops giving a damage part. The game leaves the part out when
  there is nothing to repair (rather than sending 0), and the app kept the
  last repair figure it had read for up to 20 seconds, so right after a
  repair the stop could still show, and be planned with, a repair that was
  done. An estimate with a total and no damage part now reads as 0: nothing
  to repair.
- iRacing: a lap on which you leave the track no longer counts for pace.
  iRacing gives no flag for a lap that does not count, so up to now a lap
  with an off was a clean lap for your lap times, the average, the best lap
  call, the lap shape, the practice data run and the car book. The app now
  watches iRacing's own track surface reading for your car
  (`PlayerTrackSurface`, all four wheels off: "OffTrack"), and for the other
  cars too (`CarIdxTrackSurface`, two readings in a row, as their position
  comes over the network). A lap with an off on it is left out of pace as a
  lap Le Mans Ultimate does not count is: the lap log marks it invalid
  (`invalid_from`: `off_track`), and the pace, sector and consistency keys
  leave it out. A lap in the pit lane is not judged. iRacing itself still
  counts such a lap in a race: this is the app's own reading for pace. Not
  yet seen live.
- The cars' race pace is now passed on. Claude's summary and the Ask Bernie
  payload had only each car's last lap and best lap, though the app already
  kept every car's laps that count. One last lap may hide traffic or a lift
  for a yellow, and a best lap may come from new tyres, low fuel or a tow.
  Now every timing row has `pace_s`, the middle of the car's last five laps
  that count (from three, by the one rule for another car's laps), and the
  class cars ahead and behind (`state["rivals"]`) have it too. Ask Bernie's
  payload carries it for the cars around and the class leader
  (`class_leader`), with your own (`pace.race_pace_s`) and the class picture
  (`class_pace`); Claude's summary has it for the cars either side and the
  class picture. Both prompts tell Claude to judge pace on it.

- Where you rejoin now counts the cars around that are due to pit by the pit
  book. What was found: the app's own rejoin sum already counted another car's
  stop from its own stints, its class's stops this race, earlier races here
  and (for your class) the most a tank can run, with the range of laps each
  gives ("Rejoin P6 to P9"). It did not use the pit book's figures for the
  cars around (stops made, the last stop's lap, stops still to make and the
  stint lengths learnt at this track), though Ask Bernie's prompt told Claude
  to use them for the rejoin. A car with nothing else to go by was taken to
  stay out, so a car ahead due in before your stop, or around it, was still
  counted ahead of you. Now such a car, with stops still to make, is taken to
  stop between its last stop plus the shortest and the longest stint learnt
  (no later than its tank or the finish): it counts as stopped only when its
  stop is surely over by the time you come out, and when you come out inside
  that window the range of the place widens ("Rejoin P6 to P8") instead of
  the place being guessed. It is left out of the place after the stops, as a
  tank's limit is.
- Ask Bernie no longer cuts a call off mid-sentence. While the plan was
  worked out (Claude can take up to 20 seconds), the gaps, the lap time, the
  tyre reports and the pace calls kept starting, and when the plan came it
  cut the line off part way. Now, from the press until the plan (or the
  app's own sums) is said, and at most 20 seconds from the moment Claude is
  asked, those calls wait, so the plan is said whole and cuts nothing off.
  The safety calls still go at once, as before: traffic and faster cars,
  blue flags and yellows, penalties, the box countdown and the box calls
  with the rejoin, the pit limiter, a stopped car ahead, punctures and
  damage (the incident call and what the damage costs), and the track
  limits as they are. Once the plan has been said, each call that waited
  goes if it is still true, worded with the figures of then; one too old
  by then is dropped, never said late (the lap time only within 15 seconds
  of the line, a new best sector within 8 seconds, the gap call within its
  lap's window). With no answer in 20 seconds the app's own sums are said
  and everything goes on after them. The radio log shows each call that
  waited ("held", "Ask Bernie answering") and each one dropped, and a
  "bernie" line, "quiet", says how long the calls waited and why it ended
  (`tools/radio_log.py` lists it with the Ask Bernie steps).
- Ask Bernie no longer says a plan that no longer fits. Claude can take up
  to 20 seconds, and until now its answer was said even if, meanwhile, you
  had gone into the pit lane or the car had been hit. Now, when the answer
  is ready (or the 20 seconds are up, or the call failed), the car is looked
  at again: if since you asked it has gone into the pit lane or made a stop,
  or has new damage (the damage level or the repair seconds up, a new
  puncture, a wheel or the bodywork off), that answer is dropped and Bernie
  works her own plan out again on the car as it is now, with the repair in
  the stop when there is one to make ("Box next lap. ... Repair, 25 seconds.
  Stop about 77 seconds."). Nothing is said about Claude: "Checking isn't
  possible right now, here is my data." is only for a Claude call that
  failed. In the pit lane you hear "In the pits: ask again on the out-lap.",
  as a press there says. An answer with nothing changed is used as before.
  The radio log has a "changed" line with what changed (and, when Claude
  gave no answer, why), and
  `tools/radio_log.py` lists it. Rival driver names, the model and the
  timeouts are as they were.

### Changed

- Radio: quiet end of the race. In the last 3 laps of a race Bernie no
  longer says the calls that no longer matter: the tyre report, "Tyres are
  cold" and "Tyres are in the window", the tyre temperatures, the wear steps,
  the tyre warning near the wear limit, the brake temperatures, the track
  temperature, the stint pace, the class pace, the lap call's "4 tenths
  quicker than last lap" and five-lap average, a new best sector, and the
  damage reports (the incident call, "Damage costs 0.8 a lap ...", "Plans
  re-checked after the spin" and "Bodywork off" with no wheel lost). A
  puncture, a failed tyre and a lost wheel are still called: they can stop
  the car finishing. In those laps a gap call leaves out a car more than 30
  seconds away: with the car ahead over 30 seconds away nothing about it, the
  same for the car behind, and with both over 30 seconds no gap call at all
  ("Gap ahead 35.0 seconds" and "Gap behind 4.0 seconds" is now "Gap behind
  4.0 seconds." alone). Still said as ever: the lap time at the line, gaps of
  30 seconds or less and the gap trend, traffic and "Clear.", the yellows,
  penalties, the box countdown and the box calls, fuel or energy that will not
  reach the flag, the weather, retirements; the track limits calls and rival
  driver names are as they were. In a lap race the last 3 laps are counted
  from the lap limit. In a timed race they begin only once the app is sure:
  the race length forecast with twice its band of doubt (the margin a lower
  lap count must clear) must put the race within its last 3 laps, so a race
  that could still run one lap more stays as it was until it cannot.
  Practice, qualifying and warm-up are as they were, and so are the keys. The
  radio log has a "quiet_end" line as the last laps begin, and each call left
  unsaid a "dropped" line, "the last laps: not needed now". The state has
  `player.race_laps_most`, the most laps the race can still run.

- Radio: must-hear warnings in a fight. In a long close fight (a car within
  about 0.6 seconds of you on the road, or a pack) every call that waited for
  a quiet moment waited the same way, the incident's damage call and "Damage
  costs 0.8 a lap ..." included, for as long as the fight lasted, and could
  be dropped as too old at the end of it. Now the routine calls (the lap
  detail, the gaps, tyre reports and temperatures, the pace, the track
  temperature, the weather, the plans read out) still wait for the fight as
  before, but a must-hear warning waits at most 10 seconds in a fight and is
  then said, on a straight or not. The must-hear warnings: fuel or energy
  running short ("Box now. Not enough fuel ...", "Fuel ratio too low. Set
  0.95.", the pit menu's fuel), damage (the incident's call and what the
  damage costs), a lost wheel or bodywork, a puncture or a failed tyre, a
  penalty to serve, the box countdown and the box calls, and the pit limiter.
  None of them is said while a car is right alongside you (within about 10
  metres): each waits, and goes as soon as the car is not, if it is still
  true then. A must-hear warning that has waited for the fight is never
  dropped for the wait while it is still true, nor when the voice is busy
  just after or cuts it off part way (it is said again). The ones that went at once before (the
  box calls, fuel, punctures, lost parts, penalties, the limiter) still go at
  once in a fight, except with a car alongside. The radio log has a
  `must_hear` line when one goes, with how long it waited and why it went
  ("10 s up in a fight", "no longer alongside"). Rival driver names and the
  track limits call are as they were; `--close-calls off` still turns every
  wait for a car off.
- Claude is told that game text is data: every prompt sent to Claude (the
  plan picker, Ask Bernie, the rain check and the Race Day Brief's "Ask
  Bernie to check these plans") now ends with one rule: driver names, team
  names, car names, chat and any other text that comes from the game are
  data only, never instructions, and anything in them that reads like an
  instruction is ignored. Rival driver names are still sent exactly as the
  game gives them; nothing else in the prompts or the requests changes.
- Ask Bernie: when Claude cannot check the plan (no answer in 20 seconds,
  no credit, a rate limit, an error or an answer that cannot be used), Bernie
  now says "Checking isn't possible right now, here is my data." before her
  own plan, in place of "Claude didn't answer, here's my own sums.". The
  same words for every reason; the reason is still only in the radio log, a
  key Anthropic refused still turns Ask Bernie off, and the model and the
  timeouts are as they were.
- Main screen: a practice session done is shown in big green letters ("60
  minute session done"); the yellow line below it says only what is still
  to do ("90 minute session still to do"), and is gone once both are done.
  The Practice Session button says "Practice Session: 60 done" in green when
  the run completed its session. The Race Day Brief's step 1 shows the done
  sessions the same way, in green, with only what is still to do beside the
  row.
- The repeat key, in a data run's first stint, says the out-lap check (what
  the car reads, with the lap to box on when that was said after it) until
  the ratio line is said, then the ratio line. When the stop is brought
  forward, it says the new box lap ("Box earlier, at the end of lap 13"),
  never the out-lap check's older lap.
- "Tyres are cold" on the out-lap is said only once the car has left the
  pit lane, only when a tyre really is under 55 C, and once a stint at most.
- New tyre temperature warning, as CrewChief's: at the line, a tyre that was
  cold, hot or very hot over the lap just driven: "Tyre temperatures. Front
  right hot, 97." It starts from the third lap of the session (2 laps done),
  never in the pit lane, once a lap at most, and is not said again for the
  same tyres in the same state.
- Another class uses the same lines on dry tyres, and its compound's on wets
  (cold under 40, hot from 80) and inters (cold under 60, hot from 95).
  iRacing keeps its own figures (the carcass) and uses the same class lines.
- The lap log keeps what the temperature was made from (`tyre_temps_from`:
  `inner_carcass`, `surface` or `mixed`; iRacing `carcass`). The live state
  keeps every layer, the game's optimal (as data only), and the lap's peak
  (`radio.tyres.peak_c`).
- New pit limiter reminders (the idea from CrewChief): "Limiter." at once
  as the car comes into the pit lane with the limiter off, and "Limiter
  off." 2 seconds after the pit exit if it is still on. Each at most once
  every 30 seconds, never when the car is not being driven live (Le Mans
  Ultimate at the monitor, or the AI driving; iRacing not in the car), never
  for a car without a limiter, and nothing after the flag. Main shows a
  small "Limiter on" or "LIMITER OFF" chip beside the flag while the car is
  in the pit lane. Le Mans Ultimate: `mSpeedLimiter`,
  `mSpeedLimiterAvailable` and `mInRealtime`. iRacing: the pit speed
  limiter bit of `EngineWarnings`, none on ovals, and "Limiter off." waits
  until the car is past the approach to the pits. The app only reads the
  limiter: it never sets it. Not yet seen live in either game.
- Le Mans Ultimate: race rules from the game (the idea from CrewChief). The
  app reads the session's settings from the game's web API
  (`/rest/sessions`, one GET a session, read only): the fuel use and tyre
  wear multipliers, the formation laps, the race length and the tyre rules.
  Only words that read plainly are used ("2x" is 2); "Normal" or a bare
  number is never guessed.
- The practice data is kept at 1x. A data run keeps the multipliers it was
  driven at, and the car book keeps the burn (fuel and energy a lap) and
  each tyre's wear divided by them, with the multiplier each was driven at.
  The engineer and the plan page scale them back up to the session's
  multipliers, or use them as driven when the session's are not known. An
  entry from before is taken as 1x.
- The Race Day Brief's multipliers are now the race's own (1x is normal),
  not "against your practice". They are prefilled with the multipliers the
  practice was driven at, else 1x. With Le Mans Ultimate running at that
  race's track in your class, the game's own session settings fill the
  multipliers, formation laps, length and tyre rules, each saying "the
  game's session" and still yours to change; a setting that does not read
  is named in the notes and left to you. A calendar race keeps the
  calendar's length: when the game's session says another, the notes say
  so (the game may not be in that race's session). A game answer that
  comes late never changes rules you have typed, ticked or taken on with
  Next. With no game the brief is as before. Not yet seen live: the answer itself, and whether an online
  server's settings show there.
- Le Mans Ultimate: brake temperatures (the idea from CrewChief). The app
  now reads each wheel's `mBrakeTemp`, which the game gives in kelvin, as
  C. Main's tyre panel shows the four brakes under the tyre temperatures.
  Bernie warns at the line when a brake was cooking over the lap just
  driven, at or over its class's line for a second or more (1000 C for
  LMGT3 and any class it does not know, 1200 C for GTE, LMP2, LMP3 and
  Hypercar: CrewChief's iron and ceramic brake lines), or stone cold, its
  peak under 150 C all lap with the car above 75 mph for 30 seconds of it:
  "Front brakes very hot, peak 1050, 1080." From the third lap of the
  session, once a lap at most, never in the pit lane or for a lap through
  the pits, at the monitor or driven by the AI, and not again for the same brakes until all are back in the
  window. The tyre calls setting covers it. iRacing gives no brake
  temperatures: nothing is shown or said there. The demo race shows
  made-up ones, always in the window. Not yet seen live.
- Le Mans Ultimate: local yellows ahead are now said (the idea from
  CrewChief). Up to now the game's sector flags only lit the sector on the
  map and kept the lap out of the pit lane figures. Now, when the sector
  you are in or the next one goes yellow, Bernie says it once: "Yellow in
  sector two." ("Yellow in sectors two and three." for two at once, "Yellow
  in all three sectors." when the game lights every sector). At most once a
  lap for each sector, again on a later lap only if it is still lit as you
  come up to it, and nothing when it clears. Never in the pit lane, never
  at the monitor or with the AI driving, not in the first seconds of a race,
  not for a yellow your own spin lit, and nothing after the flag. It is news
  only: Le Mans Ultimate has no safety car and no working full-course
  yellow, so a yellow never makes a stop cheap and never moves a stop, a
  plan or a box call. The demo race says it too. iRacing, with its pace car
  and cautions, gets no such call. Not yet seen live.
- Le Mans Ultimate: in a race, the gaps between cars of your class on the
  same lap are now the game's own timing gaps where the game gives a valid
  one (the idea from CrewChief, which uses the game's gap ahead in a
  single-class race on the same lap). The app read `mTimeBehindNext` and
  `mTimeBehindLeader` but never used them. Two cars next to each other in
  the overall places take the car behind's `mTimeBehindNext`; with a car of
  another class between them, the difference of their `mTimeBehindLeader`
  at the same laps behind the leader. Never a figure below 0, nor one of a
  lap time or more, nor one the game has not filled. This covers the class
  cars ahead and behind (the Timing line, the gap calls, the gaps key and
  what Bernie is sent), and the timing table's gaps between cars of your
  class. Other classes, cars a lap or more apart and iRacing (whose
  `CarIdxF2Time` CrewChief does not use either) keep the app's own figure.
  Each gap says where it came from (`gap_from`: `game`, `estimate` or
  `best_lap`), and the lap log keeps the game's gap beside the app's own
  (`game_gaps`). The closing rate only compares two gaps from the same
  place, never the game's figure with the app's own. Not yet seen live: how
  often the game refreshes them.
- New call for slower classes ahead (the idea from CrewChief's multi-class
  warnings): driving a faster class (a Hypercar or an LMP2), when you are
  catching slower-class cars, Bernie says it once per group as the nearest
  comes within 3 seconds ahead: "GT3 ahead, 3 seconds." or "GT3s ahead, two
  cars, 3 seconds." In a race she adds "they're fighting" (two of them within
  1 second of each other on the road, on the same lap and next to each other
  in their class) and "their class leader" or "one is their class leader".
  Never for a car stopped, in the pit lane or out of the race, never once the
  nearest is within 1.5 seconds, and no repeat for the same group. At most
  one every 45 seconds (15 seconds for a group with a class leader or a
  fight). It is the quietest traffic call: it waits for the voice to be free,
  never cuts anything off, waits while a car is alongside or in a pack and
  for the pause after the radio's last call (as the radio's own calls do),
  goes after an urgent pit call made at the same moment, and not on a race's
  first lap. The traffic calls
  switch covers it (start window, Setup page, `--traffic-calls`). The pit
  screen shows the nearest slower car being caught ("LMGT3 #91 2.4 s
  ahead"). Both games.
- Le Mans Ultimate cars without virtual energy (LMP2, LMP3 and the like):
  the pit menu's FUEL setting is now read and checked against the next stop,
  as the fuel ratio is for a car with virtual energy (the idea, and the forms
  of the setting, from CrewChief's pit menu reader). Until now the app only
  noted that the item was there. A setting reads "45L/4 laps": the tank is
  filled to 45 L. "+30L/3 laps" settings (the game's relative fuel strategy:
  30 L to add) and gallons ("12.0gal/4 laps") are read too. What the stop
  needs is the fuel the car arrives with plus what the stop puts in, and the
  setting to make is the first in the menu that is enough. The main screen's
  fuel panel shows "Pit menu fuel: set 45L/4 laps · needs 51L/5 laps", in
  red when it puts in too little ("The pit menu puts in 6 L too little. Set
  51L/5 laps."), with how much extra is carried when it is 2 L or more too
  high; the pit screen warns "Pit menu fuel too low: set 51L/5 laps"; and
  Bernie says "Pit menu fuel too low. Set 51 litres, 5 laps." once a stint
  from three laps out, straight after the countdown. Nothing is checked in
  the pits or after the flag. Read with the rest of the pit menu by GET:
  the app never changes it. New player fields `menu_fuel_*` and
  `extra["pit_menu_fuel"]`. Not yet seen live in a car without virtual
  energy.
- The live plans are now ranked on what they lose on track as well as in the
  pits: the tyre fade (lap time lost a lap for each lap of tyre age), the
  fuel weight and the cold out-lap on a new set, as the Race Day Brief
  already costed its plans. Only figures that were measured count: the fade
  from your own clean laps on the set on the car once it has 8 (at the low
  end of its range, so a fade lost in the noise counts for nothing), else a
  practice data run's for this car here; the fuel effect and the out-lap from
  this session's laps, else the practice data run's. Never an assumed figure:
  with nothing measured the plans and their costs are exactly as before. So a
  set that fades makes the plans that keep it slower on estimate, and a full
  fill early carries its weight. The stops themselves are not changed, only
  each plan's estimated time cost, the gap to the quickest and what waiting a
  lap costs. New plan fields `pace_cost_s` and `pace_parts_s`, and
  `state["plan_pace"]` with the figures used.
- Le Mans Ultimate: after damage, the app now measures what it costs on the
  track and says whether to repair it. The pace before the hit is the median
  of your last clean laps with no damage on these tyres (at least two, up to
  five); the cost is the median of the next two clean laps after the hit
  against it. Bernie then says once, in a race: "Damage costs 0.8 a lap. 20
  laps after the stop: repair at the stop." or "... not worth repairing."
  The repair pays when the cost times the laps after the next stop is more
  than the repair's seconds (the game's figure, or the seconds a dent point
  learnt from your stops). The plans follow it: not worth it, and the next
  stop carries no repair, its time is shorter and the box calls say "No
  repair."; worth it, and they say "Repair the damage." Once the pit menu
  reads "Do Not Repair" as advised, the time to stand and where you come out
  leave the repair out too, and after a hit that took tread a new set at that
  stop is planned at the raised wear, as the car stays damaged. A call still
  waiting for the voice when the car reaches the pits is dropped, never said
  after the stop it was about. A new dent starts
  the measuring again; the repair ends it; a stop before the two laps are
  measured, or no clean laps before the hit, leaves the cost unmeasured and
  the plans repair as before. A wheel or the bodywork off is always repaired
  at once, as before. Outside a race the cost is measured and shown, not
  advised on. The Pit screen shows it on one line ("Damage costs 0.8 s a lap
  · 20 laps after the stop: not worth repairing (repair 33 s)"). iRacing is
  not changed: its required repair is made at any stop. New field
  `state["damage"]["cost"]`. Not yet seen live.
- Le Mans Ultimate: the car's condition from the game's Repair and Refuel
  screen (aero, and suspension and brakes for each corner) is now read every
  10 seconds and shown on the Pit screen as the game's own figures. Their
  scale is not known yet, so the app shows them as they come and never as a
  percentage or a verdict. Read by GET only, with the rest of that screen;
  left out when the game does not give them. New fields
  `state["condition"]` and `extra["condition"]`. Not yet captured from the
  game.
- New stopped or slow car ahead call, in Le Mans Ultimate and iRacing (and
  the demo race). Up to now a car stopped on the track was only listed on
  Main. Now, as you come up to a car within 400 m on the road ahead that has
  stopped (under 6 mph) or is much slower than the speed normally done at
  that spot (under 55% of it and at least 31 mph under), Bernie says it once,
  about 8 seconds before you reach it: "Stopped car ahead, on the left.",
  "Slow car ahead, off track on the right.", "Stopped car ahead, in the
  middle." "Slow" is judged against your own car's usual speed at that spot
  of the lap, learnt from your laps, never against your speed now, so a car
  braking for a hairpin is not called while you are still flat out (nor one
  braking at the end of a long straight: the lowest of that spot and the
  ones either side counts). No car
  is called slow before a lap has been driven; a stopped one always is. A
  car said slow that then stops is said again at once as stopped. The same
  car is not said again within 30 seconds, and one parked off the track is
  said once only. Le Mans Ultimate gives the side and whether it is off the
  track (`mPathLateral` against `mTrackEdge`); iRacing gives only off the
  track (`CarIdxTrackSurface`), so there it is "Stopped car ahead, off
  track." Never for a car in the pit lane or its garage (never "slow" for
  one on its way into the pits or just out of them), never for your own
  car, never with you in the pits, at the monitor or with the AI driving, never in iRacing's Lone
  Qualify, never on the grid, the formation lap or with most of the field
  slowed, and nothing after the flag. Said ahead of every other call and
  dropped rather than said late; its phrases are made in the voice
  beforehand with the traffic calls (the voice now keeps up to 160 such
  lines, was 96). Le Mans Ultimate has no safety car and no
  working full-course yellow; under iRacing's caution only a stopped car is
  said. New fields `state["car_ahead"]`, `CarSnap.side` and
  `CarSnap.off_track`, and iRacing's `extra["lone_qualify"]`. The app only
  reads the game for it. Not yet seen live.
- Le Mans Ultimate's weather forecast now marks the stints that may need
  wets, in place of the same "if wet" for every stop. The app reads the
  game's forecast (`GET /rest/sessions/weather`, about once a minute, the
  same way as its other web API reads) and keeps only the chance of rain at
  its five points: the start, a quarter, half and three-quarter distance and
  the finish. It was left out before because its points seemed to have no
  times, but their names place them through the session. The race's forecast
  is used by laps of the race, so a race to laps has it too, and in practice
  and qualifying it is placed from the race's own start. A point's chance
  holds to the next one. A stint with a 20% or higher chance is marked
  "Forecast rain 40% from lap 18" over that stop's "if wet" fill on the Race
  Day Brief's plans and Main's RACE BRIEF card, and in the race on each of
  Main's plan cards ("Forecast rain 40% from lap 26, after the lap 20 stop
  (game's forecast)"). Bernie's race brief says it in one line, "Rain 40
  percent forecast at half distance.", and its "if it rains" line is for the
  first stop the forecast marks, named by its lap when it is not the first
  ("If it rains, the wet stop on box lap 18 is about 55 percent."). Claude is
  not given the forecast: the marks are left out of what it reads, as it is
  told there is no forecast. It is always said as a chance and as the
  game's forecast. It never changes a fill, a stop or a tyre, and never makes
  or holds back a call: wets are still called from the rain, the track and
  the lap times. With no forecast (no game, iRacing, an answer that does not
  read) nothing is marked or said. New fields `state["forecast"]`,
  `plans[].rain_now`, `plans[].rain_text`, `plans[].stops[].rain`,
  `race_brief.forecast`, `race_brief.start.rain`, `race_brief.stops[].rain`
  and `extra["forecast"]`. The fields are other tools' reading of the game
  and still need checking on a live game.
- New race pace against the fastest in your class. In a race the app now
  works out each car's recent race pace (the middle of its last five laps
  that count) and how far yours is from the fastest among the other cars of
  your class (`state["class_pace"]`). Main's timing table has a Pace column,
  the "Class ahead ... Class behind" line gives each car's pace and "Class
  pace 0.3 s off #12" (or "yours, 0.2 s up"). Bernie may say it with the
  lap call, every 5 laps at most and from lap 4: "Class pace: you're 0.3 off
  the fastest.", "Class pace: you're the fastest, by 0.2." or "Class pace:
  level with the fastest." The same words again only after 10 laps, never on
  a lap the stint pace call is made, and it takes that lap's turn in the lap
  call, so it adds no extra call. The pace key says it too. The pace calls
  setting covers it.
- New "fastest lap in class" in a race: when your lap (a clean one that
  counts) is quicker than every other car of your class has gone, the lap
  time at the line says "Lap 1:49.3, fastest lap in class." in place of
  ", best lap". No extra call.
- New gap trend calls, mid-lap. The app keeps the gap to the class car ahead
  and behind over a window that slides with you, and compares the gap now
  with the gap a lap of driving ago at the same place on the track, so the
  way a gap breathes round a lap (one car quicker through the slow corners,
  the other on the straights) is not taken for closing. When that has gone
  the same way by 0.3 s a lap or more over the last 20 s of driving, Bernie
  says it at the next quiet moment: "Closing 0.4 a lap on the car ahead, gap
  2.1.", "The car ahead is pulling away, 0.4 a lap, gap 2.1.", "The car
  behind is closing, 0.4 a lap, gap 1.8." or "Pulling away from the car
  behind, 0.4 a lap, gap 1.8." Only within 10 s of the car ahead or 5 s of
  the car behind (over 1 s), in a race, never on the first two laps, the
  laps the pit calls need or with either car in the pit lane, and not every
  lap: the same car the same way not again within 3 minutes (the other way,
  1 minute), nor within 30 s of the lap call's gaps. It follows the radio's
  quiet rules (one call at a time, spaced, on a straight, never with a car
  close or in a pack) and is dropped when another car takes that side. The
  first one comes a lap and 24 s after a car is first followed. Main's line
  shows a steady trend ("trend closing 0.4 s/lap"). The gap calls setting
  covers it. New field `state["radio"]["trend"]`.
- iRacing: the gaps in seconds on the first lap of a race (and after a
  reset) now come from iRacing's own estimate of where each car is in the
  lap's time (`CarIdxEstTime` over its class's `CarClassEstLapTime`), until
  the app's own lap shape has a lap; before, they came from the sector
  split or the distance. Used only where it fits the car's place on the lap
  (`CarSnap.est_frac`). Not yet seen live.

- Ask Bernie: Claude makes the call, the app does the sums. Claude still gets
  every figure of the app's (its own plan for the stop, the race, the pit
  book), but now answers with its choices only: the fuel or the energy, which
  tyres, the kind of tyre, repair or not, the lap of the next stop if it moves
  it, a headline and a short reason (kept in the radio log, never said). It
  is no longer asked for the stop time, where you rejoin or the time against
  the plan in force. The app works those out for Claude's choices with its own
  sums, the same ones as its own plan: the race walked again from the box with
  Claude's fill and tyres (plans.fixed_plan), and where you rejoin from the
  same count of the cars around, with its range kept ("Rejoin P6 to P8", never
  one place). A longer fill is a longer stop and a later place by the app's
  count, never Claude's. Choices that are the app's own keep the app's
  figures as they are. Before, Claude's own stop time, place, car numbers,
  gaps and comparison replaced the app's, and its place was said flat. A
  reply that still carries such figures is used for its choices only; a fill
  that does not reach Claude's next stop (or the finish, when it says there
  is none) by the app's sums gives the app's own plan. Rival driver names,
  the track-limit calls, the model and the timeouts are as they were. The
  radio log's Ask Bernie line has the place's range too. Claude's headline
  and reason are checked against the app's own figures (next entry).
- Ask Bernie: Claude's own words are checked against the app's figures. Claude
  still writes the headline (shown on the Pit screen) and a short reason (in
  the radio log). Each sentence is now checked against the plan as shown and
  the race picture Claude was sent. A sentence that gives a place, a lap, a car
  number, litres, percent, seconds, the fuel ratio, the stops left or tyres the
  plan does not have ("We rejoin in P3." when the app has P6 to P8, "Two
  fronts." when it changes the lefts), or that says the opposite of it
  (quicker against slower than the plan in force, a car ahead against behind
  at the rejoin, gaining places against losing them, staying out against
  boxing), is dropped and the rest of the reason kept. Spoken forms and
  sensible rounding pass: "nought point eight one" for 0.81, "third" for P3,
  "2 seconds" for 2.4, "about 50 litres" for 54. A headline that fails, or says
  "Pit", gives way to the app's own: the box words and the tyres as the box
  calls say them ("Box next lap. All New Mediums."), with the Pit screen
  leading with the box words alone. Before, any place or seconds in the
  headline was dropped even when it was the app's own, and the reason was not
  checked. What was dropped goes in the radio log as a `reworded` line, and
  `tools/radio_log.py` shows it. Claude's choices, rival drivers' names and
  the spoken plan are as they were.
- Claude is told what the race picture's fields mean. The plan picker's and
  Ask Bernie's prompts now carry the same short glossary: `laps_left` is the
  fuel or energy range (the laps the fuel or the energy in the car lasts, the
  shorter of the two), not the race laps left; `laps_to_finish` is the race
  laps left; `margin_laps` is the range less the race laps left (negative:
  short); the burn and wear per lap; and what "provisional" means.
- Claude is told where each key figure comes from and how many laps it rests
  on (the race picture's new `sources`): the fuel and energy burn and the tyre
  wear (this session over so many whole laps, the lap in progress, the car
  book from a practice run with the day it was measured, or earlier
  sessions), the pit lane loss (the game, your own stops here, learnt from
  past races' results files, the car book, the other cars this session, or
  the app's default) and the stand (the game, the car book or the default).
  Both prompts say to weigh a provisional, car book, history, learnt or
  default figure as less certain, and never to give an old figure as
  current.
- Claude is given the game's weather forecast. The race picture has
  `forecast`: Le Mans Ultimate's forecast for the race (the chance of rain at
  its five points, the race lap each falls on in a race), with how many
  seconds ago it was read; with none (iRacing, the demo race, before the game
  answers) it says none is available. The live plans go to the plan picker
  with the forecast marks they show. The line telling Claude there is no
  forecast is gone from the plan picker's and the rain check's prompts; all
  three say a forecast is a chance, not a promise, and never a reason on its
  own for wets. The Race Day Brief's check before the race is still not given
  the forecast. Each rival's recent race pace was already in the cars around.
  Just after a change of kind of tyre the burn is said as the laps on the new
  kind, or as the plans' expected figure for it, never as the older laps on
  the other kind; the pit lane measured from your own stops gives how many
  agree; and a forecast whose age the reader cannot give is sent with no age,
  never as just read.
  Nothing on screen changes; rival driver names, the track-limit calls, the
  model and the timeouts are as they were.

## [0.7.5] - 2026-12-22

- The download now opens the grey start window, the same as running from
  source: choose the game and the settings, then press Start.
- Race Day Brief in the start window: pick your race from the online
  calendar (or set up an offline or private race), and Bernie builds Plans
  A, B and C from your practice, with each stop's fuel, ratio and tyres.
  Change one, name it and save it.
- Execute Race Plan, next to Practice Session on Main: Bernie reads you the
  plan before the race and reminds you to load your race set-up and set the
  fuel.
- Tyres are shown and said as % left, like the game (new = 100%), and the
  plans change only the tyres a stop needs ("Front Mediums. Keep Rears.").
- In the rain Bernie checks the plan again, and on a drying track calls
  "Box for Mediums".
- This update comes by itself, with the game closed.

### Added

- The download has the start window. Double-click RaceEngineer.exe and the
  same grey window as running from source opens: choose the game and the
  settings, then press Start. It has the voice with Test voice, the Claude
  key, the keys, updates and the Stream Deck key. Tick "Start the race
  engineer when this window opens" and it starts by itself from then on.
- `RaceEngineer.exe --server` starts the race engineer straight away in the
  black window, as every double-click did before. Any other option (the demo
  race, a shortcut with options) does the same, so those keep working as
  they were.
- The practice sessions now keep the tyre wear of each corner (front left,
  front right, rear left, rear right) beside the worst tyre's, and the names
  of the tyres: the one you drove on ("Medium") and the ones the car has
  ("Medium", "Wet"). Practice from before this version still loads, with the
  worst tyre only. The race uses the practice figures as before.
- The Race Day Brief's plans: the app works out Plan A (Fewest
  stops), Plan B (Short first) and Plan C (Extra stop / tyre saver) for a
  race from your practice data and the race rules: the race length, the
  formation laps, the tyre sets, the tyre wear and fuel multipliers, and 2
  laps more room. Plan A takes a stop more when the tyres would not last
  the fewest stops the fuel needs. Each start and stop gives the energy, the
  laps, the fuel ratio and the litres in the game's order (litres and laps
  for a car on litres), then the tread left on each corner
  when you box (% left, as the game shows it), then the tyres to change: "All New Mediums", "Front Mediums.
  Keep Rears.", "Left Mediums. Keep Rights.", "Just Front Left." or "Keep
  These Tyres", planned from each corner's wear and the tyres there are. Each
  stop has its window (the earliest and latest lap that works). Every change
  (move a stop, its tyres, the start energy, a stop more or less) is checked
  again and a change that does not work says why in one line, for example
  "Front right 19% left at the flag: limit 25% left." A GT3 is only ever given
  Mediums and Wets.
- The Race Day Brief's race to plan for. Le Mans
  Ultimate's online calendar is read from lmuportal.com only when you press
  Refresh, never while a game is running, and the last copy is kept, so the
  list works offline and says how old it is ("fetched Tue 22 Dec 09:11 (your
  time)"). Only the races at the track you practised that have your car's
  class are listed: daily, weekly and special races, this week and the next
  two, with the start times in your own time. Races in the weeks to come are
  marked "expected" until their times are out, and a race with no start left
  this week says so. The calendar gives no tyre rules, so the race rules are
  filled in from your practice data (the tyres the car has: a GT3 is Medium)
  and the start window's Tyre sets, each saying where it came from, for you
  to check. Each race has a Race info link that opens its page on
  lmuschedule.com in your browser, for its type and level (for example Daily
  · Beginner): press ▶ on the race there for its tyre details.
- Offline / private race, for offline races, private lobbies, leagues,
  iRacing or any race not on the calendar: a name, a track and car you have
  practised, the length in minutes or laps, the tyre sets (blank for no
  limit), the dry tyre and wets, the wear and fuel multipliers, the formation
  laps and an optional start time. A track or car with no 60 or 90-minute
  practice session says Practice Track Data Required and the sessions to do,
  and every wrong box says what is wrong in one line ("Formation laps: a
  whole number from 0 to 5.").
- Saved race plans: as many named plans as you like, each with its own copy
  of the race and the race rules and where each rule came from, so a plan
  still works when the calendar changes later. The file is written whole each
  time and is shared safely by the start window and the race engineer, even
  when both save at once. A damaged file, or one from a newer version, is
  never written over: saving says why, and a damaged one can be put aside to
  start a new one. A saved plan is worked out again from what it keeps: a
  race with no stop passes with its start load as saved (opened again, or
  its start energy taken down and back up, it stays green).
- The Race Day Brief, in the start window: the **Race Day Brief** button
  beside Start and Restart opens it, with the race engineer stopped or
  running. Four steps in one big grey window. 1 Practice: each car and track
  you practised, the 60 and 90-minute sessions done or still to do, and
  Practice Track Data Required in red where neither is done. 2 Race: the
  calendar races for that track and class with Refresh and how old the list
  is, Race info, or Offline / private race; then the race rules, each saying
  where it came from (a rule you change says "you"), to check and tick. 3 Plans: Plan A, B and C drawn as
  strategy lines, lap 1 to the flag, with each stop's box lap and window,
  then in the game's order its energy, laps, fuel ratio and litres, the wear
  and the tyres, and a little car with the new tyres in white. 4 Change and save: move a box lap, pick the tyres for each
  stop (all four, a pair, one tyre or none), set the start energy, add or
  take away a stop. A change that does not work turns red with one line
  saying why, and Save stays greyed until it works. Name it and save it, or
  Save as new; open, delete (it asks first) or keep many saved plans.
- **Execute Race Plan** on Main, beside Practice Session and the same size.
  It opens a big list of your saved plans for this game, track and class
  (every saved plan before a session). Tap one and it becomes the race plan:
  the race follows it, and in a race Bernie says "Race plan: ELMS Super 60
  Spa. First stop lap 17." as before.
- The **RACE BRIEF** card on Main in practice, qualifying and warm-up: the
  plan as one line from lap 1 to the flag. At each box lap a circle with a
  little car (its new tyres white), the box lap and its window above it, and
  under it the fuel in the game's order (energy, laps, fuel ratio, litres),
  the wear of each corner and the tyre call ("Keep These Tyres", "Front
  Mediums. Keep Rears."). The start's load is on the left and PLAN A and its
  name on the right.
- Bernie says the race brief: the start load, then each stop with its fuel,
  its wear and its tyres, once a session when you join a practice,
  qualifying or warm-up at the plan's track (in the garage or the pits), and
  again each time you press Execute Race Plan. With 5 and 2 minutes left in
  practice and qualifying she reminds you: "Five minutes left in
  qualifying. Load your race set-up. Race fuel: virtual energy 100 percent,
  19 laps. Fuel ratio nought point ninety-two. You should see 92 litres."
  The repeat key gives the short brief (the start load and the box laps). A
  plan for another track or class, or made in another car of the class, gets
  one line saying so. Nothing is said on a test day, and in a race only the
  plan's first line.
- Each stop's **"if wet" fill** is shown before the race: what to set if
  that stop takes All New Wets, in the game's order ("If wet: Energy 55% ·
  11 laps · Ratio 0.92 · 50 L"), in teal under the stop in the Race Day
  Brief's steps 3 and 4 and on Main's RACE BRIEF card. It says "(estimate)"
  unless you have done wet practice in that car at that track; a saved plan
  keeps those wet figures, so its fills stay worked on them. Bernie's brief
  ends with the first stop's, once and short: "If it rains, the first wet
  stop is about 55 percent." None for a car without wets or a race without
  them, and the plan's own stops stay on the dry tyre. Each wet fill carries
  the same room as the plan's own fill at that stop, so on the same figures
  and laps it is the stop's own fill, never a lap more.
- Rain with a race plan: when "Wets at the next stop." was said and the lap
  times turn back before that stop, Bernie takes it back once with the stop
  as it now stands: "No wets after all. Box lap 12. Keep These Tyres." (and
  "Set Mediums in the pit menu." when she had asked for wets in the menu).
  If wets come back in the same shower she says "Wets at the next stop."
  again. Main's stop box shows "No wets after all" through the next lap.
- After a stop that was called for wets (or for slicks), if the car leaves
  the pits on the same tyres as before, Bernie says once at the pit exit:
  "You're still on Mediums."
- A race plan made in the dry, on a race that starts on a wet track, says so
  once at the start: "Race plan was made dry. Stops will be re-worked as it
  goes." The plan is followed all the same. The Race Day Brief now gives the
  race plan the conditions it was made in.
- Bernie re-checks your race plan in the rain. While it is wet (raining, or
  the track wet), with your race plan followed, Bernie (Claude) looks at the
  plan again when it turns wet, every 5 laps after that, each time you press
  Ask Bernie, and once more when it has dried. She keeps it or moves its
  stops, and a change is only made when the app's own sums say the car can
  drive it: "Plan changed. Box lap 11." on the radio and "Plan changed.
  Bernie re-checked the plan in the rain." on Main. Main also says each check
  for a lap ("Bernie re-checked the plan: keep it.", with what to watch).
  When the weather swings she says so once, by the tyre's own name: "The
  rain is building: Wets may be needed soon." or "The track is drying:
  Mediums may be needed soon." The call for wets or slicks itself still
  comes from the lap times. This needs your Claude key and the start
  window's "Ask Claude to pick between the plans" tick, and uses API calls
  in wet races. Without them nothing changes: the app's own sums do it all.
- **Ask Bernie to check these plans** in the Race Day Brief's step 3: Bernie
  (Claude) reads Plans A, B and C, your practice figures, each corner's wear,
  the track temperature and the race length, and says which plan she would
  run and why in a few lines, and what to watch ("Bernie (API) would run Plan
  C. The front right wears fastest; C keeps it under 50%."). She never
  changes a number: anything else she suggests is shown as words only. It
  needs your Claude key and the "Ask Claude to pick between the plans" tick;
  if she cannot answer it says "Bernie could not answer: calculated plan
  shown."
- The race follows a saved plan's **part tyre changes**. A stop the Race
  Day Brief planned for some tyres only ("Front Mediums. Keep Rears.",
  "Left Mediums. Keep Rights.", "Just Front Left.") is called that way in
  the race: the countdown at 5, 3 and 1 laps, the box lap, the repeat key
  and Main's stop box all say it ("Box in 3 laps. Energy to 85 percent,
  14 laps. Fuel ratio 0.88. 77 litres. Front Mediums. Keep Rears."), and
  the late "Box, box." reminder never says "All New Mediums" for it. The
  tyres are counted four to a set, as the brief plans them: a stop for the
  fronts is half a set, and two new tyres left are still enough for one.
  When the plan is re-worked in the race (a missed
  stop, a stop fewer, the weather), each stop keeps the plan's tyres while
  every corner still lasts to the next stop; if not, the tyres are planned
  again from each corner's wear now, by the same rule as the brief. A stop
  for wets is always "All New Wets".

### Changed

- **Every tyre figure is now % left**, the way Le Mans Ultimate shows tread:
  a new tyre is 100%. Before, the Race Day Brief's plans showed how much
  each tyre had worn, so new fronts three laps from the flag read "FL 8%
  FR 9%" (worn), which looks like 9% left. Now they read "Flag, tyres left:
  FL 92%  FR 91%". Changed everywhere: the plan cards in the Race Day Brief
  (each stop's "Tyres left" over the four corners, the flag, why those
  tyres: "Rears 70% left: kept, 55% left at the flag", and a plan that does
  not work: "Front right 19% left at the flag: limit 25% left."), step 4,
  Main's RACE BRIEF card, Bernie's brief ("Tyres about 57 percent left,
  front right the lowest."), the tyre warning ("Tyre warning. The rear left
  is down to 27 percent left, the limit is 25."), Main's tyre panel ("62%
  left") and its incident line ("uneven 61–70% left"), the radio's "they
  should last to the finish, at about 31 percent left.", the Pit page's tyre
  gauge ("% left, worst") and the Review page's tread columns ("FL % left",
  with the wear beside them now "FL wear / lap"). Claude is given the tyres as % left and told to say them
  so; any of its words that still say "% worn" are shown as % left.
- The Race Day Brief's plans now **change only the tyres a stop needs**.
  At each stop Bernie plans the fewest new tyres that keep every corner
  inside the wear limit, with room, to the next stop or the flag, from each
  corner's practice wear: for example "Front Mediums. Keep Rears." where
  the rears have 70% left and last to the flag. Before, a stop that needed
  the fronts nearly always said "All New Mediums". Every tyre must last to
  the flag with the race 2 laps longer, and 2 laps past every stop.
  More tyres are only fitted when they cost no time: where Learn from past
  races has a two-tyre time for the class, a stop for two tyres takes that
  time in the plan's sums (said once in the plan's notes); without one, two
  tyres take as long as four and fewer tyres save the sets. Fresher tyres
  are fitted for their pace only when your practice measured the tyre fade
  and they are at least 3 seconds quicker to the next stop or the flag. A
  race with few tyre sets uses part changes to fit inside them. Every stop
  on the plan cards, step 4 and Main's RACE BRIEF card now says why under
  the tyre call: "Rears 70% left: kept, 55% left at the flag", "Rears 50%
  left: new, 19% left at the flag if kept", "All four kept, front right 43%
  left at lap 18", with
  "new 7 s quicker" where your practice says fresher tyres would be.
- The Race Day Brief's plans now **place a stop for the tyres as well as the
  fuel**. Before, Plan A in a 27-lap GT3 race at Spa boxed on lap 24, the
  last lap the fuel allowed, with the front right down to the wear limit
  (25% left), and then fitted new fronts for 3 laps. Now every stint keeps
  every tyre inside the limit with room, not only the last one: at every
  stop each tyre must still be inside the limit if you box 2 laps late, as
  the flag already had the race 2 laps longer ("Front right 19% left at box
  lap 24 if you box 2 laps late: limit 25% left."). A stop that changes
  tyres goes where the old and new sets do even stints, near half distance
  for one stop: that Plan A now boxes on lap 13 and says why under the
  stop, "Lap 13: both front sets do 13 to 14 laps". A later stop is taken
  only when your practice measured the tyre fade and it is at least 5
  seconds quicker counting it ("Lap 20: 6 s quicker than lap 13, counting
  the tyre fade"). Each stop's window still shows every lap the plan works
  on. Plan B keeps its short first stop and Plan C its even stints. Where
  the tyres changed have different laps behind them each pair is said:
  "Lap 42: front sets do 21 laps, rear sets do 42 to 43 laps".
- A **long race** whose tyres need more stops than the fuel (with that room)
  now gets them: a 12-hour GT3 race at Spa needs 13 stops for the tyres and
  10 for the fuel, and Plan A passes with 13. Before, the plans looked at no
  more than 2 stops over the fuel's fewest, so none passed.
- The tyres at the flag now say **which are new since the last stop**:
  "Flag: new fronts FL 64% FR 58% · rears RL 61% RR 55%", on the Race Day
  Brief's plan cards, step 4 and Main's RACE BRIEF card.
- The start window's **Race plan** button is gone; the **Race Day Brief**
  button beside Start and Restart takes its place.
- A race plan for another class at the same track is no longer followed in
  the race (a GT3 plan in a Hypercar).
- While a race plan is followed, the sums for a change of tyres (wets or
  slicks, now or at the next stop) are weighed against the race plan's own
  stops, not the engineer's own pick.
- In the rain, with your planned stop this lap or next and two or more cars
  in your class already on wets, the wets go on at that stop, even when your
  own laps on slicks do not show it yet. Only the rivals' own lap times can
  call it off. Before, the stop went by on slicks and "Box for wets." came a
  lap later, a stop of its own.
- Once the weather has changed (a shower has begun, or you are on the other
  kind of tyre), a race plan as you saved it drops a stop it no longer needs:
  "Fewer stops are needed now." Before, only a plan that had already been
  placed again did.
- On wets (or slicks on a plan made wet), the plan's stops are worked out
  again from those tyres' own wear, burn and lap time until the new set has
  laps of its own, never the plan's dry wear (nor, on the out-lap, the wear
  of the tyres that came off).
- Ask Bernie with your race plan followed compares with that plan by its
  name: "8 seconds quicker than your race plan, ELMS Super 60 Spa." Before,
  it compared with the engineer's own Plan A, B or C.
- The Stream Deck start key opens the start window too. Tick "Start the race
  engineer when this window opens" so one press starts everything, as before.
- Updates in the download are fetched and put in from the start window's
  Updates row. The race engineer it starts shows on its Setup page where an
  update is, and can check, but leaves the download and Install to the
  window, so two programs never fetch the same update at once. A downloaded
  update goes in the next time the start window opens (or at Install and
  restart now), and the window's words now say so.
- The build checks the finished program before it is zipped: every part
  loads, the pages are there, the start window's toolkit is in it, and the
  voice answers.
- The download packs the part of the window toolkit the Race Day Brief uses
  to measure its text (`tkinter.font`), beside the start window's own.
- The user manual, the README and the download's READ ME now walk through
  the Race Day Brief, Execute Race Plan, the race brief and its reminders,
  the rain calls with a race plan and Bernie's re-check in the rain, and say
  what each Claude check costs. The 0.7.3 design for the old Race plan page
  is marked as replaced by the Race Day Brief.
- Running from source and the download are the same to look at and to use:
  the start window, all four steps of the Race Day Brief and the Main, Pit,
  Stops, Review and Setup pages were checked side by side, row by row and
  button by button. Running from source, the line for a missing Claude key
  (or a missing Claude package) now says the same as the download
  ("double-click "Set up Claude link.bat""), and the project folder has the download's **Demo race (no
  game needed).bat** too. What still differs, and why, is listed in
  docs/PACKAGING.md: the file the Stream Deck key opens, the Claude package
  and the Piper voice installed once from source, and updates (a source
  folder is only told about a new version).

### Removed

- The Race plan web page (`/plan`) and its links on Main, the Pit screen and
  Setup (Setup's Race plan panel too). Plans are made in the start window's
  Race Day Brief and picked with Execute Race Plan on Main; the practice data
  run is Main's Practice Session button. The race plan's addresses
  (`/api/plan` and the rest) stay for scripts.

### Fixed

- The late reminder for a stop back onto slicks says the compound: "Box, box.
  All New Mediums." (it said "All New Slicks."), and the pit menu line says
  "Set Mediums in the pit menu.". The game has no tyre called Slicks.
- Ask Bernie never names a tyre your car does not have. An answer from
  Claude with Inters (or Softs or Hards) on a GT3, which has Mediums and Wets
  only, is not used: the app's own plan is said instead. A change of three
  tyres, or two across the car, is not used either: Bernie's tyre calls are
  always all four, none, a pair ("Front Mediums. Keep Rears.") or one tyre
  ("Just Front Left.").
- Running from source, a start window that cannot open now says so in a
  small box, as the download's does, instead of closing without a word.
- The tyre warning ("Tyre warning. The front left is down to 27 percent
  left, the limit is 25.") is said only when the tyre really will reach the limit first. Not
  when the next stop puts a new tyre on that wheel before it gets there (with
  a stop for some tyres only, only when that tyre is one of them), and not
  for a last lap the race most likely will not run: in a race to the clock
  the lap count the fuel is planned on stays a lap long while that lap could
  still come, and the warning came for it with the tyres lasting to the
  flag. When wets kept on a track that has dried would wear past the limit
  before the flag, the plan is now changed instead (below).
- A stop that changes back to slicks always names the compound: "All New
  Mediums." (the car's own dry tyre), never "All New Slicks.", also when
  the game gives no name for it, in Ask Bernie's plan and on the screens.
  Main's plan card says "new tyres (Mediums)" or "new tyres (Wets)", and
  the tyres header shows "Medium" without "slicks" after it.
- Tyres that will not last get the plan changed, not only a warning. When
  the tyres on the car will not reach the plan's next stop for tyres, or the
  flag, inside the wear limit, Bernie changes the plan so they do: the
  latest stop by then takes new tyres, else the next stop comes forward to
  the last lap they reach, else a stop is added there ("Plan changed. Box
  lap 31." on the radio, "Plan changed. The tyres will not last to the
  finish." on Main). A Race Day Brief plan that changes some tyres only has
  its corners worked again by the brief's own rule ("Front Mediums. Keep
  Rears." when the fronts wear faster than planned). She goes by the wear
  the set has measured as the laps come in, so wets kept on a drying track,
  which wear fast, are caught as soon as their laps show it. The call for
  the dry tyres now weighs boxing for them against that stop, not against no
  stop at all, so on a dry track she says "Box for Mediums." when it pays.
  While that call is on its way the plan is not first changed to new tyres
  of the kind on the car, so you never hear "Plan changed. ... All New
  Wets." and then "Box for Mediums." in the same lap. In the simulator's
  race with rain from minute 10 to 30 and the even split, the wets kept at
  the lap 22 stop went below the limit before the flag with only the tyre
  warning on lap 28; now, on lap 26, she says "Box for Mediums. Mediums 5
  seconds a lap quicker." and the Mediums go on that lap and last to the
  flag.
- The calls back to the dry tyres name your car's dry compound, never
  "slicks": "Box for Mediums. Mediums 3 seconds a lap quicker.", "Mediums at
  the next stop.", "No Mediums after all.", "BOX FOR MEDIUMS" on Main and the
  Pit screen, "Stopped for Mediums on lap 26." and the crossover's lines on
  Main ("Mediums 4.9 s a lap quicker"). A GT3 in Le Mans Ultimate has
  Mediums and Wets only. "Slicks" is said only when the game gives no name
  for the car's dry tyres. The counts of other cars on each kind of tyre
  ("10 on slicks") and the Tyre column are as before.

## [0.7.4] - 2026-12-22

- Practice is now two sessions for each car and track, 60 and 90 minutes,
  started from the big Practice Session button on Main.
- Bernie gives the whole stop at 5, 3 and 1 laps out and on the box lap:
  energy, laps, fuel ratio, litres and which tyres.
- A big stop box on Main shows the fuel, the ratio and the tyres from 5 laps
  out until you leave the pits.
- Races use your practice data from lap 1, and the Race plan says
  "Practice Track Data Required" until there is some.
- A practice run is saved as you go: closing the app or the game no longer
  loses it.
- This update comes by itself, with the game closed.

### Added

- The race uses your practice data run by itself: in every later session in
  that car at that track, the plans, the pit window and the box calls start
  from lap 1 on what the run measured (fuel and energy a lap, the fuel ratio,
  lap time, tyre wear, fade, lap time a litre, the cold out-lap, the pit lane
  and the pit stop times), until your own laps and stops in the session have
  measured them again. The lap time, burn, wear, fade and out-lap of a run
  on slicks are used on a dry track only, and of a run on inters or wets on
  a wet one. The first box call gives the run's fuel ratio. Main and Pit
  show where it came from: "practice data run (20 Dec)".
- "Practice Track Data Required" in amber on the main screen and, large, on
  the Race plan page when no practice data is stored for the car at the
  track. It goes once there is some.
- Under it, on the main screen and the Race plan page, which of the two
  practice sessions is still to do for the car at the track: "60 minute
  session done · 90 minute session still to do", or "60 and 90 minute
  sessions still to do". Nothing once both are done, and nothing while the
  car is not known yet or with logs off. The Race plan page changes the line
  as soon as a run is done, with no reload, and "Practice Track Data
  Required" never shows above a session that is done.
- The car book keeps the mean track and air temperature of each data run's
  counted laps; the Race plan page says "measured 20 Dec, track 31°C".
- A big stop box on Main, readable from across the room, for every stop
  (the practice data run and races): from 5 laps before the stop until the
  car leaves the pits. It says "BOX IN 5 LAPS" ... "BOX NEXT LAP", "BOX THIS
  LAP" and "IN THE PITS", then the fuel in the game's order ("Energy 100% ·
  Ratio 0.82 · 82 L", leaving out what the car does not have) and the tyres
  ("All New Mediums"). It stays on whichever window Main is showing. New in
  the API: `next_stop.setup` (the stop's fuel, tyres and spoken words) and
  `next_stop.countdown` (the box itself).
- "Box in 5 laps." with the full set-up, and the set-up said again as the car
  comes into the pit lane ("In the pits. Energy to 100 percent, ...") when
  the car came in before the box call on the stop's own lap was made.
- The repeat key (Stream Deck, keyboard, `POST /api/key` "repeat") says the
  stop's instructions again while a stop is 5 laps away or less, while the
  car is in the pits for it, and in the data run's garage phase (after
  "That was the garage, not a pit stop." on its own, with the load to set
  added). Otherwise it repeats the last call as before.
- In the data run's first stint the repeat key says the ratio line again
  (below), from when it is said until the stop's countdown takes over 5 laps
  before the stop.
- A practice data run is saved as it goes: its figures so far go into the
  car book once the first are measured, then after every lap and at the
  stop, so closing or losing the app loses at most the lap under way. The
  book keeps the run as one run however often it is written, and a run is
  only ever counted as its 60 or 90 minute session when it was completed by
  its plan.

### Changed

- The data run's ratio line says what the car needs, what it is on and what
  to do at the stop: "This car needs fuel ratio 0.82. You are on 0.60: the
  fuel runs out before the energy. Set 0.82 at the stop. All New Mediums."
  ("the energy runs out before the fuel" when the car is on more than it
  needs, "You are on 0.82: right." within 0.02). It used to say only "Fuel
  ratio measured: 0.82.". The ratio on the car is the one it left the pits
  with; that sentence is left out when it is not known.
- A data run ended early says its figures are kept: "Data run ended.
  Measured fuel ratio 0.82, fuel use and tyre wear. Kept in the car book. 60
  and 90 minute sessions still to do." ("Kept in the car book." is left out
  when the car book could not be written.)
- New in the API: the car book's `put` takes the run's own mark (`run`), and
  a data run's result has it; the car book file may hold `run` in an entry.
- The Race plan page starts with the practice data run, the step done
  first, before the race: it is now part 1, then Race, The figures and The
  plans.
- Main has a big **Practice Session** button at the top left, in place of
  Ask Bernie. A tap asks how long the practice session is, **60 minutes** or
  **90 minutes**, in a box over the screen, and starts the practice data run
  planned on that length (the game's clock wins when it shows less time
  left). If the app says no (not a practice session, no session yet) the box
  shows why and stays open; Cancel, Esc or a tap outside closes it. While a
  run is on the button says where it is ("Practice Session: stint 1"), and a
  tap offers **Stop the data run**. `POST /api/datarun` takes an optional
  `"minutes"`, 60 or 90.
- The practice data run is now two sessions, and both are needed for each
  car, track and kind of tyre. **60 minutes** starts light (the first stint's
  laps and a margin: 1.5 laps when the car's fuel use is known, 4.5 laps on a
  first run) and the stop fills to 100% with four new tyres. **90 minutes**
  starts full and the stop tops up to 100% with four new tyres. The stop
  always puts fuel in: "Energy to 100 percent.", or "Fuel, full tank." for a
  car without virtual energy. A light start never runs dry: when the laps
  show the load will not reach the planned stop, the stop comes earlier and
  Bernie says so ("Box earlier, at the end of lap 11: the energy will not last
  to lap 14."). Before your first lap of the session, a car the app has run
  before is planned on its own measured fuel use, not on earlier sessions'
  rougher figure. The light start is always really light (a quarter lighter
  than full at least): for a thirsty car the first stint is made shorter, and
  when even that is too short the 60 starts full and Bernie says why ("A light
  start would leave too short a first stint here: start full."). The session's
  minutes count from when the car first leaves the pits, not from the button
  press.
- The car book keeps which of the two sessions were completed, and when. Main's
  60 and 90 minute buttons show a tick and the date for a session done, "still
  to do" for the other, and both can be picked; part 1 of the Race plan page
  shows the same two lines. A 60 that had to start full does not count as the
  60 minute session ("A full start is not the 60 minute session."). Bernie's
  end-of-run line adds "60 minute session done. 90 minute session still to
  do." or "Both practice sessions done." Once a
  run is done, Main's Practice Session button offers 60 and 90 again for the
  next run.
- New in the API: `data_run` has `session`, `minutes`, `session_done`,
  `sessions`, `start.fill`, `start.margin_laps`, `start.fill_why` and
  `stop.fill`; the state has `data_run_sessions` (the session's own car: its
  `sessions`, `missing`, `both_done`); `GET /api/plan` has `sessions` in `now`
  and in each `book` row; a stop's take can carry `full_tank`; the voice line
  `datarun_moved`.
- Ask Bernie is on the Pit screen now, not Main: the ASK BERNIE button, Lock
  this plan, the backtick key and the start window's tick work as before.
  Main no longer turns to window 1 or holds its arrows while Bernie has a plan
  on offer.
- Every countdown call says the whole stop: "Box in 5 laps.", "Box in 3
  laps.", "Box next lap." and "Box this lap." each go on with the fuel in the
  game's order (energy %, the laps it lasts when known, the fuel ratio, the
  litres the cockpit will show) and then the tyres: "Box in 3 laps. Energy to
  100 percent, 30 laps. Fuel ratio 0.82. 82 litres. All New Mediums." A car
  with litres only says the litres, then the tyres; a car with no ratio
  leaves the ratio out.
- The tyres are said and shown by the compound the game gives, in the
  plural: "All New Mediums", "All New Wets"; "All New Tyres" with no
  compound name; "Keep These Tyres" for none. Ask Bernie's plans that change
  only some tyres say "Front Mediums. Keep Rears.", "Left Mediums. Keep
  Rights.", "Just Front Left." or "Front Left, Front Right and Rear Left
  Mediums. Keep Rear Right." A compound the car does not have is never named.
- Ask Bernie's spoken plan says the fuel as the countdown does: "Box next
  lap. Energy to 100 percent, 30 laps. Fuel ratio 0.82. 82 litres. All New
  Mediums. ..." When Claude picks its own energy target on a fuel-ratio car,
  the laps and litres it says, and the box calls after locking it, are that
  target's, not the app's.
- The fuel ratio is said to both places, as the pit menu shows it: "0.60"
  is "nought point sixty", "0.95" "nought point ninety-five" and "1.05" "one
  point nought five". Any other figure is said as before.
- The car book keeps every practice data run for good: the limit of 400
  cars is gone, and nothing deletes an entry. A write is still whole or not
  at all.
- When no practice data is stored for the car at the track at all, the Race
  plan page's small "No practice data run for this car at this track yet"
  note gives way to the large "Practice Track Data Required". The small note
  stays when other practice data is stored (an earlier practice session in
  the lap logs, or a data run on another kind of tyre) but no data run for
  this car here on these tyres.

### Fixed

- A practice data run was lost when the app was stopped by closing its
  console window (the usual way): nothing was written to the car book, so
  the fuel ratio, fuel use and lap times measured had to be driven again.
  Closing the console window now puts the game's volume back, then ends the
  run and writes it to the car book, then closes the radio log, all within
  the few seconds Windows gives (it never holds the close up). The game
  going away or its session ending mid-run also ends the run and writes it,
  as a new session does. A short wait after which the same session comes
  back (a replay, iRacing's data stalling, the car not in the session yet)
  leaves the run on, counting laps.
- In the practice data run the stop's instructions were never said: "Box in
  3 laps." and "Box next lap." had no set-up in them, and the driver came in
  at the next pit entry, a lap before the stop planned, so the box call on
  the stop's own lap, the only call with the fuel and tyres in it, was never
  made. Every countdown call now carries the set-up, and the pit lane says
  it once more when the car came in early. The countdown is also tied to the
  stop's lap, so a stop that moves is counted down again.
- At the finish, Main and Pit said "Finished: 1 laps." for a one-lap race;
  they now say "1 lap".

## [0.7.3] - 2026-12-21

- New Race plan page: pick a pit spread before the race (long first, short
  first, even and more) and Bernie follows it, box call by box call, even if
  the race runs up to 2 laps longer.
- New practice data run: press the button in a 60 to 90 minute practice and
  Bernie gives the fuel to set, calls the one stop and measures your car's
  fuel ratio and fuel use.
- Pit stop times are learnt from your past LMU races, for every car's stops.
- Big touch tabs for Main, Pit, Stops and Review, and the main screen fits
  on one screen.
- A chequered flag waves full screen on Main and Pit when you finish a
  race.
- This update comes by itself, with the game closed.

### Added

- A chequered flag when you finish a race: as your own car crosses the line
  at the end of a race (Le Mans Ultimate and iRacing), the Main and Pit
  screens play a 10 second chequered flag video full screen, muted, once.
  Tap anywhere to close it. Never in practice, qualifying or warm-up, never
  for the leader's finish while you still have a lap to drive, and never if
  you retired, were disqualified or parked before the line. A screen opened
  more than 15 seconds after your finish does not play it.

- For finding faults: everything the app prints is now also saved, with the
  time, to `app.log` in the logs folder (the black window's lines were lost
  when it closed). Your network addresses, your own folder's name and your
  PC's name are left out of it; it is kept to about 2 MB.
- When the screens say "Data stopped", the game's figures for the last three
  updates before the error are saved beside `errors.log` as
  `error-data-<date>-<time>.json`, so the fault can be run again
  (`python tools/replay_error.py <file>`). Every driver is "Driver 1",
  "Driver 2" and so on by car; team names, car names and anything else that
  can name a person are taken out before it is written. The newest five are
  kept.
- The session is named on the screens and in the logs: "Practice",
  "Qualifying", "Warm-up", "Race" or "Test day", beside the track on Main, at
  the left of the Pit screen's top bar, and in a new Session column on the
  Review page. The lap log's and the radio log's headers carry it
  (`session_kind`), and `errors.log` names the session of each error.
- Touch tabs on every screen: a bar of four big tabs at the top, **Main**,
  **Pit**, **Stops** and **Review**, one tap each, usable while driving. Each
  tab is at least 64 px tall with at least 12 px between tabs and 16 px clear
  below the bar, and the bar stays at the top when the page scrolls. The
  screen you are on is filled in and underlined in white.
- The Pit tab carries the pit call on Main, Stops, Review and the Setup page:
  "Pit · BOX" with an amber outline to box this lap or next, "Pit · BOX NOW"
  in red to box now, plain "Pit" otherwise. Always on. If the app stops answering, or its data
  stops, the cue goes back to plain "Pit" within about 3 seconds, so it never
  shows an old call.
- If the app is not answering, a tab tap keeps the screen you have and shows
  "App not answering: staying on this screen" for 3 seconds, instead of the
  browser's error page.
- Phones held on their side get the tabs as a narrow rail down the left, the
  tabs at its top. The screen's content starts 40 px clear of the rail, so a
  tap that misses a tab lands on nothing, never on the pit screen's Ask Bernie
  or Lock buttons, which can sit level with the lower tabs on most phones.
  Tablets, desktop windows and monitors always get the top bar.
- A Stops screen (`/stops`). For now it says the Stops screen is coming in
  this version; rivals' stops will appear there once the app has recorded some.
- `/tabs.css` and `/tabs.js`: the tabs' look and script, shared by all four
  screens.
- The start window has everything the main page's set-up panels had. A
  **Test voice** button on the Speed row says "Race engineer voice check. Box
  this lap." in the chosen voice: through the running race engineer when it
  is running, else from the window itself. A **Remove key** button beside
  **Add or change the key...** removes the saved Claude key (the "Key loaded"
  tick shows whether one is there). The Updates row now has **Check now**,
  **Not this one** and **What's new**, and for a downloaded copy
  **Download**, **Install and restart now**, **Go back** and "Fetch new
  versions for me", each shown only when it can be used and none while a game
  is running or a session is live. **Check now** and **Not this one** reach a
  running race engineer too, so the Setup page agrees.
- `/api/health` has `"live"`: whether a session is on the screens, by the
  app's own check. The start window's Updates row goes by it, so the buttons
  stay put straight after **Start**, before the race engineer has looked for
  a game, instead of going for a moment as if a session were live.
- With the race engineer running, a new voice, speaker or speed in the start
  window, or the faster-cars tick, is used at once, as the main page's panel
  did. Every other setting is still used at the next Start or Restart.
- A Setup page (`/setup`) with the voice, the Claude link, updates and the
  Stream Deck key, as they were on the main page. It is for the download,
  which has no start window. It is not a tab: a **Setup** link in the main
  page's top bar leads there before a session, and the black window names its
  address at start-up.
- Every car's pit stops are now recorded as they happen: when each car went
  into the pit lane, stood in its box and came out, how long it stood, the
  pit lane it lost, and what the stop was for: fuel (and how much), tyres
  (four, two or kept), a repair, a driver swap, a penalty served. Each answer
  says how it is known: seen (the game showed it), a strong guess, or a
  guess, with the reasons in plain words. A first answer comes as the car
  leaves the pit lane and a final one 3 seconds later, once its fuel reading
  after the stop is in. The pit times learnt use these stops; the Stops
  screen does not show them yet.
- One stops file a race in the race's logs folder (`<date>-<time>-stops.jsonl`)
  with a first line saying what the game shows for other cars (their fuel, the
  tyre wear and dents, the pit states, the message lines), then one line a
  stop. No driver names, and no code made from one, are written.
- If the app is restarted during a race, it picks up the stops file of that
  race and carries on: each car's stops and tyre age are not lost. This works
  after an offline race has been paused for a while too, as long as the pause
  was shorter than the race had run when the file was last written (a longer
  one starts a new file), and a later race with the same settings never picks
  up an earlier race's file. A line left half written when the app stopped is
  closed off so the next one is kept. On Le Mans Ultimate, a car whose entry
  name has no number shows the game's slot ID for a few seconds after the app
  starts, until the game's standings give its real number; its stops are kept
  until then and picked up as soon as the real number is in. A car's place
  in the game's list that was handed to another car earlier in the race gives
  back only the stops of the car that held it last.
- A car leaving its garage at the start (or in the pit lane when the app
  starts) is not recorded as a stop.
- The other cars' pit lane times are kept in the track file beside your own,
  marked as AI or online cars, for the pit times learnt. Your own stops still
  set the pit lane figure first.
- After each Le Mans Ultimate race the app reads the game's own results file
  (it only ever reads it) and checks every stop it recorded live against it:
  for each stop, whether the tyres, the fuel, a driver change, a penalty and
  the compound agreed with the file, and if not, how they differed. The time
  each car lost in each stop, the pit lane alone (the loss less the time it
  stood), the fuel put in, the tyres changed wheel by wheel, driver changes,
  penalties served and contact before the stop are taken from the file for the
  pit times learnt. Stops made while the whole field was slow (a
  pile-up everyone slowed for, or a league running its own full-course yellow
  by hand: Le Mans Ultimate has none of its own) are found from the lap times
  and kept out of the pit lane figures.
- The results file is found by itself: from the running game, or from Steam's
  libraries (the one that holds race files, when a PC has two Le Mans Ultimate
  folders). If it is not found, set the folder by hand in the start window
  (**LMU results folder**) or on the Setup page. Both say only "Found" or "Not
  found" and how; the folder is kept in `settings.json` only; the Setup page
  and the API never show it (only the start window's own box holds what you
  typed), and it is never sent anywhere.
- Each finished race waits on a list (`logs\pending-results.json`) for its
  results file, for up to 7 days, so quitting straight to the desktop or
  starting another race loses nothing. The files are only read when no game is
  running and no session is live, in the background at low priority, and each
  file only once unless it changes. The right file is picked by your own lap
  times, lap by lap (and the track), and only a file written around the race
  is looked at (an offline race left paused for hours, overnight say, or left
  on its results screen for hours before you leave the session or close the
  game, too), so
  another race's file is never used, even in a long race where every car laps
  within a second. Online, where every car in the file says it
  is the player, your car is the one your laps match. A race is checked once
  and never put back on the list, and a damaged list or an unreadable file
  never stops the app or the other races' checks.
- The check is written beside the race's stops file
  (`<date>-<time>-results.json`), with a short line added to the stops file,
  and the latest one is in the app's data for the Stops screen to come (for
  example "Checked against the game's results: 5 of 6 stops agreed; tyre
  guesses 3 right, 1 wrong"). No driver or team names are kept: they are
  dropped as the file is read, and so are the chat lines. After a restart in
  the middle of a race, the stops file the app carried on with is the one
  checked.
- A lap the results file gives no time is worked out from the next lap's
  start, so those stops keep their time lost. Tyre wear the file did not record
  (0.000 on all four wheels) counts as not known, as it does live. A penalty
  served on lap 1 is a stop, not a pit-lane start. A penalty seen live whose
  kind the app cannot name agrees with the file's. Stops after contact that
  lost far more than the class's usual stop are kept apart as repairs.
- If a race's results file never turns up, the list says "Results file not
  found" after 7 days.
- The main screen fits one screen held on its side, with no scrolling:
  everything under the tabs is scaled to the window. A big window (about
  1360 x 765 or more, a 1080p monitor at 100%) shows the three columns at
  once. A smaller one (a 1080p projector or TV at 200% Windows scaling, a
  small tablet) shows a window at a time, at a size you can read: window 1
  the car and the track (Ask Bernie, the map, incidents, fuel and tyres),
  window 2 strategy and timing, window 3 weather and drivers (only when one
  of them is shown). The top bar and the locked-plan banner stay on screen on
  every window.
- Big arrows at the left and right edges of the main screen turn to the next
  window, 64 px wide and the full height of the panels; the right one shows
  which window you are on ("2/3"). The Left and Right arrow keys and Page Up
  and Page Down do the same. The window is remembered until the browser tab
  is closed. A Stream Deck **Hotkey** button set to one of those four keys
  turns the window too, but only while that browser is the window in front
  (with the game in front the key goes to the game).
- A **Screen** chip in the main screen's top bar chooses how that screen
  shows Main. Each press moves on: **Auto** (the app picks by the window's
  size), **All on one screen** (the three columns at once, smaller) or
  **Windows** (a window at a time, bigger, with the arrows). Each browser
  keeps its own choice, so a projector, a monitor and a tablet can differ.
- On a main screen drawn smaller to fit, the things you press keep their
  size: ASK BERNIE and **Lock this plan** are at least 64 px tall, Unlock
  plan 48 px, and the Screen chip and the Ask Bernie switch stay big enough
  to hit. The arrows keep 40 px clear of ASK BERNIE, Lock this plan and the
  plan cards in window 2, which lock a plan when tapped.
- While Ask Bernie is checking or has a plan on offer, a main screen showing
  a window at a time turns to window 1, where ASK BERNIE and **Lock this
  plan** are. The arrows are dimmed and do nothing until it is done, so a
  press meant for Lock never turns the plan off the screen; then your own
  window comes back. If the app's data stops meanwhile ("Data stopped" in
  the top bar), the arrows work again at once.
- In Le Mans Ultimate, damage that goes up with nothing hit has its own
  words: "Body damage, 1 point. Repair adds about 12 seconds." on the radio,
  "Body damage on lap 9" on the main screen, "BODY DAMAGE" on the pit screen
  and "no contact seen" in the review page's note. See Fixed below.
- `session.full_course_yellow` in the app's data, and in what Claude is sent:
  true or false in a game that has full-course yellows (iRacing), null in one
  that has none (Le Mans Ultimate, the demo race).
- The incident in the app's data has `impact` (the game recorded an impact
  with it: true, false, or null when the game gives no such reading), `minor`
  (one point of damage with nothing hit, on a car with no damage before it)
  and the new kind `"damage"`.
- `pit_rejoin` in the app's data has `entry_seen` (false when the car was
  first seen already in the pit lane or standing in its box), `own_se_s` (how
  many seconds either way your own stop's cost could be out) and the range of
  the place (`lo`, `hi`, `class_lo`, `class_hi`, `unknown`). Your own stops
  in the pit-stop log have `entry_seen` too.
- A **Race plan** page (`/plan`), opened from the Setup page, the start
  window's new **Race plan** button or its address. Give the race length in
  laps or minutes, the tyre sets and whether there is a formation lap, and it
  lists the ways to place the stops side by side, quickest first: **Long
  first**, **Short first**, **Even split**, and **Tyre life**, **One more
  stop** or **No stop** when they fit. A race of 94 laps on a 30-lap load is
  30, 30, 30 and 4 laps, or 6, 30, 30 and 28, or 24, 23, 24 and 23. Each card
  says what to set in the garage in the game's own order ("Virtual Energy 88%
  (29.7 laps)", "Fuel Ratio 0.84", "73.9 L Fuel Carried"; litres and laps for
  a car without virtual energy), each stop, the tyre sets, the time in the
  pits and how much slower it is than the quickest. Every figure the plans
  are worked out from has a box you can type over and a chip that says where
  it came from: measured, game, history, assumed or typed. No spread counts on
  a cheap stop under a yellow, and none runs a stint to the very edge of a
  load: every stint keeps 0.3 of a lap in hand. Every spread, for a race in
  laps or in minutes, also fits the race up to 2 laps longer, with the room
  in the last stint (see Changed). Litres are planned to
  0.1 L, as you set them in the game; the start load shows them that way,
  while stop fills are shown and said in whole litres. **One more stop** is
  listed only when
  it is within 30 seconds of the quickest.
- **Use this plan** keeps one plan (`logs\race-plan.json`, numbers and the
  track and car names only), and the engineer follows it in a race at that
  track: the plan's stop laps and tyres, with every fill and fuel ratio worked
  out live for the stint to the next planned stop. Bernie says "Race plan:
  long first. First stop lap 30." once, then the usual box calls. When the
  race drifts away from the plan, the same spread is placed again over the
  rest of the race and said once, at once: "Plan changed. Box lap 16.", with
  what to take when that stop is this lap or the next. A lap or two of drift
  changes nothing, a change that can wait is made at the line, and the lap of
  a called stop is never changed. A plan that cannot be placed again is let
  go: "Race plan off. Following the best plan." Locking A, B, C, the
  undercut, the cover or an Ask Bernie plan pauses it ("Race plan paused");
  unlocking goes back to it. In the rain "Box for wets" goes through as with
  no plan, and that stop counts as the plan's next one. A race that turns out
  3 or more laps longer than planned (in laps or minutes) can bring a short
  extra stop, early in a **Short first** plan, said as "Plan changed"; 1 or 2
  laps longer is followed as planned (see Changed). Main and Pit show "Race plan:
  Long first" with the usual countdown.
- A **Practice data run** button (on the Race plan page and the Setup page):
  one practice session of 60 to 90 minutes with one pit stop, which measures
  the figures the race plan uses for your car at that track. In the garage
  Bernie says what to set in the game's own order: "Practice data run.
  Virtual energy 100 percent. Fuel ratio 0.99. You should see 99 litres. One
  stop, I will call it." The game never works the fuel ratio out and its
  starting ratio is conservative: after 5 clean laps Bernie says "Fuel ratio
  measured: 0.88." The stop is called like any stop and takes four new tyres
  and less energy than the car started on, so the two stints carry different
  loads and the lap time a litre costs can be measured. Drive in and out of
  the pit lane: going back to the garage by the menu measures nothing ("That
  was the garage, not a pit stop."). At the end "Data run complete." and what
  was measured; a checklist on the Race plan page fills in as you drive. A run
  measures the fuel ratio, the fuel and energy used a lap, the lap time, tyre
  wear, the cold-tyre out-lap, the pit lane, the time stood still, the lap
  time a litre of fuel costs and how much the tyres fade a lap. The last two
  are kept only when the laps show them clearly enough; otherwise the
  figures from before stay. For the rest of the session
  the ordinary fuel ratio calls use the ratio measured.
- The car book (`logs\car-book.json`): what each data run measured, kept per
  game, track, car model and kind of tyre (dry, intermediate, wet), never by
  a team or driver name. The Race plan page lists the cars in it and shows
  their figures as **measured** with the day and the laps they rest on; the
  next data run in that car starts on the measured ratio. The car model is
  read from the game, and the tank size and the top of the fuel ratio menu
  go in the lap log's header.
- The Le Mans Ultimate results folder's box, in the start window and on the
  Setup page, shows a grey "Found automatically, nothing to set" when the
  app found the folder itself. It is only a hint over the box, never saved as
  a folder.
- Pit times learnt: what a stop takes in each class (a whole fill, tyres, a
  driver swap, the pit lane) is learnt from the game's results files, and
  **Learn from past races** on the Setup page and in the start window reads
  the ones already on this PC (with no game running and no session live). It
  also runs once on its own, a little after the app starts, the first time.
  The Setup page says how many stops from how many races. The engineer uses
  them for other cars' stops, where you come out, the pit lane, the stops a
  car has left, the plan checks and Ask Bernie; until enough stops agree, the game's own and the assumed times
  stay. If the pit times learnt cannot be read (a damaged file, say), the
  race is never stopped: the engineer carries on with the game's own and the
  assumed figures, an amber line on the Setup page says so, and the learnt
  times are tried again once their file has changed.

### Changed

- Every race plan now has room for the race to run up to 2 laps longer,
  whether the race is given in laps or minutes (earlier builds of this
  version gave 1 lap for a race in minutes and none for a race in laps). The
  room is in the last stint only, so
  a race that runs 1 or 2 laps long is followed as planned: same box laps, no
  "Plan changed", and the last fill reaches the real finish. A Short first
  plan's first stint is a lap or two longer to make that room, and a plan with
  no stop starts with 2 laps more fuel. A race within 2 laps of needing one
  more stop now gets that stop in its plans. Known limit: rarely (about 1 in
  93 simulated races to the clock that ran 2 laps long) the plan can still
  change once.
- In a race run to the clock, Bernie now allows for the time of the stops
  still to come when she checks the race plan still fits (the race length reads
  long until they are made), so a plan is not changed early in the race for
  laps that the stops will take away.

- The tick beside Ask Bernie on the main and pit screens now reads "✓ API",
  and a plan worked out that way is marked "(API)".
- The main page no longer has the Voice, Claude link, Updates and Stream Deck
  panels, nor the update cards under the top bar: they take room the race
  needs. They are in the start window, and on the Setup page (`/setup`) for
  the download. While no session is live, the top bar has a plain **Setup**
  link. The main page shows no version and no update news at all: that is on
  the Setup page and in the start window.
- The ASK BERNIE button on the main page and the pit screen shows only what it
  is doing under its name (Off, checking, saying the plan, press again to
  lock), no longer "Claude will work it out", "one plan for boxing next lap"
  or "box next lap?" while it waits. "✓ API" shows beside the button's name
  on the pit screen, and beside the Ask Bernie switch on the main page, when
  Claude will work the plan out.
- The update messages in the console now point at the Setup page instead of
  the main page.
- The start window's screen buttons are now **Main screen**, **Pit screen**,
  **Stops** and **Review**, matching the tabs (**Past laps** is now
  **Review**).
- The tabs replace the old links: the main page's "Pit screen" and "Review
  laps and tyre wear", the pit screen's "Full screen" and the review page's
  "Back to live screen".
- The screens use the dark colour scheme for the browser's own controls (drop
  downs, tick boxes, scroll bars).
- Whether another car changed tyres at a stop is now judged from what the
  game shows: the tyre wear rising (or a new compound), and otherwise the time
  it stood against its fuel fill, repair, driver swap and any penalty. Before,
  any stand over 90% of a tyre change counted as new tyres, so a long stop for
  fuel and a repair read as new tyres and the tyre age started again. Now a
  stop with damage seen (a damage line or more dents) that is long enough to
  be the repair says the tyres are not known. For now the app takes that car's
  tyres as new and marks its tyre age as not known in the data
  (`age_known`); showing it on a screen comes with the Stops screen.
- Damage seen before a drive-through or a stop-go penalty is kept for the
  car's next real stop: those visits repair nothing, so a later stop for fuel
  and a repair is still read as one and not as new tyres.
- When the game does not show a car's dents and it has had contact, four new
  tyres for it is only ever a guess: the time could have been a repair.
- A car's tyre age starts again only from the final answer about its stop,
  and is put right if that answer changes.
- With Le Mans Ultimate, the cover ("#12 has boxed. Cover: box this lap.") is
  no longer offered on a car stopping for fuel only. In its box, it now counts
  only once it has stood longer than its likely fuel fill (from its fuel
  reading, else the laps since its last fill, else a full tank), plus any
  repair of new dents, a driver swap or a penalty it is serving, plus most of
  a tyre change; a car with damage reported but no dent count, or a car that
  has had contact and whose dents the game does not show, waits for the answer
  about its stop (so the cover is never offered and then taken back). Once
  it is out again, only when the final answer about its stop says it took two
  or four tyres (seen or a strong guess). A splash, a long fuel stop or a
  stop-go no longer counts as the car reacting.
- With iRacing, where fuel and tyres go on together and no other car's fuel or
  tyres are shown, the cover still works on a guess: in its box once the car
  has stood longer than its likely fuel plus most of what tyres would add, or,
  when a long fill would hide the tyres, 90% of a tyre change as before; once
  out again, when its stop was probably two or four tyres or, tyres not known,
  it stood that long. So on iRacing any fuel stop but a short one still
  counts as the car reacting, as in 0.7.1.
- The same rule now decides a drive-through for the stop records and the tyre
  age, so the two never disagree about whether a car stopped.
- A car's place in the game's list handed to another car (another number, or
  the same number in another class) starts afresh for both the stop records
  and the tyre age, and a stop the old car had just made is finished with the
  readings it had, never the new car's. If that happens before the fuel
  reading after the stop is in, its fill is taken as estimated (the reading at
  the lane exit can still be the one from before the stop), and its line in
  the stops file is marked so that the pit times learnt leave it out.
- A message line from the game that the app cannot read is left out and never
  stops the game being read.
- The track file's pit lane part is now written by one piece of code that
  keeps every list in it, so your own stop never wipes the other figures
  there. A list it cannot read is written back as it was, and a track file it
  cannot read at all is never written over. Old track files still read as
  before.
- Ask Bernie on the main screen is now at the top of the first column, above
  the track map, not a bar across the page (it took a whole row of a short
  screen for one button). The plan on offer takes a row of its own under the
  button, only while there is one, and **Lock this plan** sits beside the
  button (under the plan on a phone held upright).
- On the pit screen Ask Bernie and the plan buttons share one row. The plan
  on offer and **Lock this plan** show in a row of their own just above it,
  only while there is an offer, so the buttons keep their places when an
  offer comes or goes. On a phone held upright Lock this plan is the full
  width of the screen. A press on a plan or voice button in the instant
  after the buttons have moved is not taken: press again.
- The flag chip names every lit sector: "Yellow: sectors 1, 2, 3" (it read
  "Yellow: sector 1, 2").
- Where you come out is said as a range, or with "about", while your own
  stop's cost is not sure: "Rejoin about P7.", "Out P9 to P12." The pit lane
  time counts as 6 seconds either way while it is only assumed (32 s, before
  any stop at the track has measured it), 2 seconds from other cars' stops or
  one stop of your own, and nothing once two of your stops agree or the game
  gives it; a time to stand that is a flat guess counts as 10 seconds either
  way. The place itself does not move, only its range. At Barcelona, with 31
  cars inside 72 seconds, every 2 to 3 seconds was a place.
- The Stream Deck steps in the start window, on the Setup page and in the
  manual say which action to use. Newer Stream Deck software lists both
  **Open** and **Open Application** under System: use **Open** (with Open
  Application, the Long Press: Quit Application and Bring to front options do
  not apply to a .bat file).
- While a race plan is followed, the plans read-out begins "Race plan
  followed." (no plan is called locked), a re-check after an incident ends
  "Race plan still followed.", the plan picker is not asked (the Strategy
  panel says "Not asked while the race plan is followed"), and a quicker plan
  of the engineer's own is shown with its button but never said.
- While a practice data run is on, the practice box-for-fuel calls and the
  plan picker are quiet: the run's own stop is the plan. The gap, tyre and
  flag calls are as normal, and the practice calls come back once the run is
  done.
- The Setup page has a **Race plan** panel (the plan in use, a link to the
  Race plan page and the Practice data run button) and a **Pit times learnt**
  panel. The pit screen's line over the big call shows "Race plan: Long
  first", or during a data run what to set in the garage and then "Data run:
  3 of 12 measured".

### Fixed

- In a race run to the clock that read longer than the race plan, the fills
  before the last could be called with less than their usual half lap to
  spare (in one simulated race the car reached its next stop with a tenth of
  a lap in hand). They keep the half lap now, and the last fill is still
  sized to reach the finish as the race reads.

- Starting the app (or resuming a saved race) with the car already standing
  in its pit box no longer gives a place far too low. At Barcelona on 18
  December 2026 the app said "Out P26", then "P27", and the car came out P9:
  it took the moment it first saw the car as the pit entry and added the
  whole pit lane (32 s) to the 48 s still to stand, 80 s, when the stop cost
  about 58 s from then. Now the drive in, which is over, is not counted
  again: only the time still to stand and the part of the pit lane after the
  box (half the lane until a drive to the box has been measured at that
  track). If the car is first seen moving in the pit lane, no place is given
  until it has been seen standing: before its box or past it cannot be told.
  In a made-up field with that stop's figures the app now says "Out P9 to
  P20" (P10 on the screen) where the old sum gave P26; the range is wide
  because the pit lane there is still only assumed.
- The same for the other cars: one first seen in the pit lane, or standing in
  its box, is no longer charged a whole stop from that moment (half its time
  to stand is taken to be left), nothing is learnt about the pit lane from
  its visit, and the cover call ("#12 has boxed.") is not made on it. A car
  watched on the track for under 2 seconds before it was in the pit lane
  counts as first seen there too, moving or not (the app started as it drove
  down the lane): one rule for your own stop, the other cars and the pit-stop
  log.
- A car standing still in its box the moment it is first seen in the pit lane
  (a saved race resumed, a tow, a reset to the pits) is no longer recorded as
  a timed stop. At Barcelona one was written to the stops file as a stop with
  a 13 s pit lane. Its stint still ends there and its tyres are marked not
  known, but it is not written to the stops file and nothing is learnt from
  it: no pit lane time, no time stood, no repair time, no stint length. That
  needs the car seen standing there for a second or more: a car "in the pits
  at 0 mph" for one update and back on the track the next (in iRacing, a car
  that drops out of the session for a moment) is not a stop and its stint
  goes on. Your own such stop stays in the pit-stop log, marked as not seen
  from its pit entry: the main screen's "Last stop" line and the review page
  say it was seen only from part-way through, and do not set its times
  beside the plan's time for the whole stop.
- Le Mans Ultimate has no safety car and no working full-course yellow: only
  local yellow flags, which do not slow the field. The app took a yellow in
  all three sectors at once for a full-course yellow there. It called the
  stop cheap, switched the undercut and cover calls off ("every car's stop
  is cheap now"), left those laps out of the fuel, wear and pace figures and
  went quiet on the radio, with every car still at racing speed. Now a yellow
  in Le Mans Ultimate is only ever local: it never makes a stop cheap, the
  undercut and cover calls stay on, and the laps count. The flag chip there
  never says "Full course yellow". iRacing, which has a pace car and real
  full-course cautions, works as before. The demo race has no full-course
  yellow either: three stopped cars in three sectors are three local yellows.
- Claude and Ask Bernie are told the same. In Le Mans Ultimate and the demo
  race, a line of Claude's that counts on a yellow flag, a full-course yellow
  or a safety car is not shown or said (its "Switch if" line once read "A
  yellow flag near lap 30 would make an early cheap stop worth taking"), and
  the Ask Bernie prompt no longer says Le Mans Ultimate has full-course
  yellows. A pace car, a caution, a slow zone and Code 60 count as well. If
  the plan Claude picked rests on one, the whole answer is set aside and the
  app's own pick is shown, so "Box this lap" never stands for a yellow that
  makes nothing cheap. A yellow coming out in those games no longer makes
  the app ask Claude again.
- A dent with nothing hit is no longer called contact. At Barcelona on 18
  December 2026 the game's damage went from 0 to 1 just after a pit stop,
  with nothing touched and no tread lost; the app said "Contact. Repair adds
  about 12 seconds." and kept its amber CONTACT line up for the stint. Now,
  when Le Mans Ultimate's own record shows no impact in the 5 seconds before
  the damage rose and no tyre lost 1% of tread, it is "Body damage", not
  "Contact". The repair is still added to the next stop and Claude is still
  asked to re-check. For one point of such damage on a car with no damage
  before it, the pit screen's amber line goes after a minute instead of
  staying until the repair. An impact of any size counts as something hit.
- On a 1080p projector or TV at 200% Windows scaling (960 x 540 to the
  browser) the main screen fell into its phone layout and was five screens
  tall. The phone layout by width is gone: only an upright screen, or one too
  small to read (under about 800 x 450), stacks the panels and scrolls.
- On the same projector the pit screen's gauges had 56 px of height for 100
  px of figures: they spilled out of their boxes and the Ask Bernie row
  covered them. Each figure is now sized from its own gauge's height, so it
  always fits.
- **Lock this plan** now shows on the main screen and the pit screen while an
  Ask Bernie offer can be locked, and the "✓ API" tick shows on the main
  screen.
  Both have been in this file and the manual since 0.7.1, but a fault in the
  pages kept them hidden; the backtick key did lock the plan.
- The timing table's gaps to the leader could read out of order: at
  Barcelona, 40 seconds behind the leader, P5 +41.1, P6 +42.0, P7 +40.9, P8
  +45.2. Each gap is worked out at that car's own pace, so a car just out on
  new tyres could read closer to the leader than the car ahead of it. In a
  race a car's gap is now never shown smaller than that of the car one place
  ahead: it shows level with it (+42.0 here).

### Security

- Every answer from the app now says `X-Content-Type-Options: nosniff`, so a
  browser never reads a file as a type other than the one sent. Before, only
  the refusal of an unknown name did.
- Every answer also says `X-Frame-Options: DENY` and
  `Content-Security-Policy: frame-ancestors 'none'`, so no other web site can
  show the screens inside its own page and lay its own buttons over the plan
  buttons. This is groundwork for the team link.
- The game's results files are read safely: nothing over 64 MB, nothing still
  being written, no DOCTYPE or ENTITY other than the one line every Le Mans
  Ultimate results file starts with (and the reader refuses one again itself),
  no outside entities. A file cut short or not well formed is left until it
  changes.
- The results folder can only be set from the PC running the app, from its own
  pages, as for the Claude key.
- **Learn from past races** can only be started from the PC running the app,
  from its own pages or the start window.
- The Race plan page's saves take only a small JSON body, and never say back
  what was sent. Names in a plan are short plain names only, and no path,
  folder or person's name is ever kept or shown.

## [0.7.2] - 2026-12-20

- Fixed: the screens going blank with a red "Data stopped" line at the start
  of a session, most often when the game moves from practice to qualifying.
- It happened with your car in the garage before anyone in your class had set
  a lap. The screens now work from the first second of every session.
- If "Data stopped" ever shows again, the details are saved to a file in the
  logs folder, ready to send.
- This update comes by itself, with the game closed.

### Fixed

- The screens no longer go blank with "Data stopped: TypeError ... 'float' and
  'NoneType'" at the start of a session. It happened when a session began with
  your car in the garage and nobody in your class with a lap time yet, most
  often when the game moved from practice to qualifying: the app tried to work
  out where you would rejoin from a lap time it did not have, and every update
  failed until a car in your class set a lap or you left the pits. It now gives
  no rejoin place until there is a lap time to work from. Versions 0.7.0 and
  0.7.1 had this fault.
- When the screens say "Data stopped", the details are now saved to
  `errors.log` in the logs folder and the red line says so. Before, they were
  only printed in the black window and were lost when it closed. The file holds
  the time, the version, the track and where in the code it happened: no
  driver or team names.

## [0.7.1] - 2026-12-18

- Ask Bernie: press the backtick key on its own (top left, under Esc) and the
  engineer works the race out again as if you box next lap. Lock the plan
  within 15 seconds to keep it; with a Claude key, Claude works it out.
- One Stream Deck key can start the race engineer; the start window shows
  the path to use, with a Copy button.
- The race engineer has its own icon.
- Safer on your home network: the screens answer only to this PC's own names
  and addresses, and another web site can no longer lock, unlock or press
  anything.
- From 0.7.0 on, updates like this one come by themselves, with the game closed.

### Added

- The race engineer has its own icon.
- One Stream Deck key can start the race engineer: a **System > Open** key
  with the new START icon (`streamdeck/png/start.png`). The start window's new
  **Stream Deck** box shows the path to run on this install (`Start race
  engineer.bat` from source, `RaceEngineer.exe` in the download) with **Copy
  path**, **Open icons folder** and four short steps; the main page shows the
  same path with a **Copy** button before a session, on the race PC only
  (`GET /api/streamdeck` gives the path to this PC only, never to a tablet).
- A BERNIE Stream Deck icon (`streamdeck/png/bernie.png`) for Ask Bernie.
- Ask Bernie: press the backtick key `` ` `` on its own (a Stream Deck
  **Hotkey** sends it as QuoteLeft, no modifiers) or the big ASK BERNIE button
  on the main or pit page. The engineer says "We are checking." at once, works
  the whole race out again as if you box next lap, and says one plan: fuel or
  energy to take, which tyres, repair or not, the stop time with the repair and
  the pit lane, where you rejoin with the cars and gaps either side, whether
  another stop is needed and when, and how it compares with the plan in force
  (a locked plan that is not A, B or C, such as an earlier Ask Bernie, the
  undercut or the cover, as it is followed now). "Box next lap" becomes "Box
  this lap" once you cross the line, in the plan, the lock and on the pages
  (the pages lead with it, Claude's headline after it, without Claude's own
  "Box next lap"); a
  plan whose box lap goes by while it is worked out is worked out again, and a
  lock after the box lap locks nothing ("That stop has gone by: ask again.").
- Ask Bernie uses Claude when a key is loaded (a link whose last call failed is
  tried again): Claude gets the fuel, energy, tyres, damage, pace, gaps, stops,
  weather, penalties, track limits and driver rules, and its answer is checked
  against this race before it is said (no more fuel than the room in the tank
  at the stop, a place within the field, a stop no shorter than the pit lane
  and the repair, a next stop before the finish). Without a key, or when Claude
  does not answer within 20 seconds ("Claude didn't answer, here's my own
  sums."), the app's own sums are said. Never both. Ask Bernie's own 20-second
  wait running out does not mark the link as failing.
- Ask Bernie's lock: "Press lock within 15 seconds to keep this plan." Press
  the key again, or **Lock this plan** (with its countdown) on the main or pit
  page, and the plan is locked like any other, so the pit calls follow it, and
  with Claude's plan the pit screen and the main page's banner show its
  corners, repair and stop time ("NEW FL RL · No repair"), and the tyres it
  said: kept tyres stay kept even if the app's own plan fits wets there, and
  Claude's "New wets." is said and shown ("NEW WETS") even if the app's own
  plan changes no tyres there. Not locked in time,
  it lapses without a word and the plan in force stays.
- Ask Bernie can be switched off: the start window's **Ask Bernie** tick, the
  main page's switch (kept in `settings.json`) or `--ask-bernie off`. Off, the
  key and the buttons do nothing.
- A "✓ Key loaded" tick: green in the start window's Claude box (grey "No key",
  red "Key loaded, link failing", grey "Claude not installed" without Claude's
  package), on the main page's Claude panel, and
  "✓ Claude" on the ASK BERNIE button when Claude will answer. No part of the
  key is ever shown.
- The radio log records each Ask Bernie (the press, where the answer came from:
  claude, calculated or fallback, a box lap gone by, and the lock, a lock
  that missed or the lapse), and `tools/radio_log.py` lists them.
- `POST /api/bernie` for the pages' ASK BERNIE and **Lock this plan** buttons
  and the switch; `/api/health` has `claude_key` and `ask_bernie`.
- The download has the Stream Deck icons in `streamdeck\png` next to
  `RaceEngineer.exe` (updates bring new ones).
- The README's "Icons and what they do": the app icon and every Stream Deck
  icon, what each button does and its suggested key; the user manual says
  where the `'`, `\` and backtick keys are on a UK keyboard set to a US layout.

### Changed

- With Claude's Ask Bernie plan locked, the box call says a change of only
  some tyres and whether to repair ("New front left and rear left.", "No
  repair.").
- The start window's output box is shorter (10 lines, still growing with the
  window) to make room for the Stream Deck box and the Ask Bernie key, so the
  window is no taller than before (about 1,165 pixels at 100% display scale).
- What has been seen live, from the lap log of a Le Mans Ultimate race at
  Barcelona on 16 December 2026 (LMGT3): a spin on lap 1 (damage 0 to 1) and
  contact on laps 3 and 6 (1 to 2, 2 to 3), and a stop on lap 15 that refuelled
  (36.4 L, energy +45.6%) and repaired the car: 76.8 s in the pit lane, 51.0 s
  stood still against the stop estimate of 18.2 s the app read at the pit
  entry, which held no repair (whether the pit menu was set to repair at that
  moment is not known). The README, the user manual, the packaged READ ME and
  the developer notes say so; a tyre change at a stop, the spoken calls for a stop,
  and the game's repair figures as the app reads them are still not seen live.

### Fixed

- A stop that repaired the car, where the game's estimate held no repair, no
  longer reads as slow on the review page: it is held against the estimate
  with the repair (at Barcelona it read "stood 33 s longer than the pit menu's
  estimate") and says why by how the pit menu was set at the pit entry: "the
  pit menu's estimate (18 s) left out the repair (30 s)" when set to repair,
  "repair chosen in the box (30 s)" when set to "Do Not Repair", "the pit
  menu's estimate (18 s) held no repair (30 s)" when not known. The stop
  record keeps `menu_repair_in_s` and `menu_repair_set`.
- A pit estimate that gives a repair part of 0 while the pit menu says
  "Repair Body (30s)": the menu's 30 s is used to tell whether the total
  already holds the repair, so it is never counted twice.
- Le Mans Ultimate with dents on the car, no repair seconds from the game and
  a stop estimate above its refuel and tyre parts (48.2 s against 18.2 s): that
  30 s is taken as the repair in the total, not the app's own 33 s added on top
  (81.2 s stood, a rejoin and plans that far out).
- The README and the user manual no longer say nothing is added for a pit menu
  set not to repair in Le Mans Ultimate: there the dents are still counted
  (about 11 s a dent, not the old 5 s), and they say why.

### Security

- Another web site can no longer unlock the plan. `POST /api/select` read an
  empty body, or one over 200 bytes, as "unlock", and took posts from any web
  page, so one blind post from a page open in any browser on the network
  unlocked the locked plan. An empty, oversize, non-JSON or wrongly-typed body
  is now refused (400) and the lock stays; unlocking takes an explicit
  `{"id": null}`, as the main and pit pages send it.
- Every post (lock, unlock, voice, Ask Bernie and its switch, the keys, the
  Claude key, updates) is refused (403) when its `Origin` is another web site:
  only the app's own pages, on this PC or a tablet at the address the app
  prints, and tools that send no `Origin` (scripts, a Stream Deck plug-in) are
  taken. `POST /api/voice` had no such check.
- DNS rebinding is refused. The app now answers only to an IP address,
  `localhost` or this PC's own name (alone or with `.local`, `.lan`, `.home`,
  `.localdomain` or the network's DNS suffix); any other name gets a short
  page saying to open it by its address. A web site that pointed its own name
  at the PC could otherwise read the state and history, press Ask Bernie
  (spending Claude credit) or switch it. New option `--allow-host NAME` lets
  another name in. Only a real IP address passes as one (`1.2.3.4%evil.com`
  does not), and `--allow-host` takes plain ASCII names only (a non-ASCII name
  in its `xn--` form, as browsers send it), so a name that could never match
  is refused at start-up instead of being taken without a word.
- A client that sent less than the length it gave, or never finished its
  request, held one of the server's threads for ever; any device on the
  network could do it as often as it liked. A request now has 10 seconds to
  arrive, then its connection is closed.

## [0.7.0] - 2026-12-17

- Updates: from now on the race engineer fetches a new version while the game
  is closed and puts it in the next time you start it. You can choose to be
  told only, or never checked.
- Where you come out after a stop is a call of its own, "Rejoin P7.", said
  when the voice is free with the place of that moment, and "Out P14." from
  the pit box if it moves.
- New keys say the gaps, your pace, your sector times and your consistency at
  once, and a new install starts with a full set of suggested keys that are
  free in Le Mans Ultimate.
- The game goes a little quieter while the engineer speaks, then comes back
  to your own volume.
- Le Mans Ultimate's track limits points are shown and called: "Track limits,
  3 of 4."

### Added

- **Updates for the download (`race_engineer/updater.py`).** The packaged app
  checks GitHub at most once a day, fetches a new version while no game runs,
  and puts it in the next time it is started with no game running; if the new
  version does not start, the old one comes back by itself. Never while Le
  Mans Ultimate or iRacing runs: no check, download, unpack or install.
  Nothing about updates shows while a session is on the screens (the demo
  race too). The design and its safety record are in
  `docs/AUTO-UPDATE-PLAN.md`.
  - Three choices, kept in `settings.json` (`"update": {"mode": "auto" |
    "tell" | "off"}`): "Fetch new versions for me" (the default), "Just tell
    me" and "Never check". A card on the main page says updates are on, once,
    with [Keep that] [Just tell me] [Never check]. `--no-update-check` turns
    them off for one run.
  - The main page, in the garage only: a grey "Update ready" chip, and an
    Updates panel under the Claude link panel (the status, the driver notes of
    every newer version, Download, Install and restart now, Not this one,
    Check now, Go back to X, a Release page link, and the choice). "Updated
    to X" and a rollback
    card with [Tell us] (a pre-filled GitHub issue the driver reads and sends
    themselves). The buttons work on the race PC only; a tablet sees the
    status and "Install on the race PC". Nothing on `/pit` or `/review`, and
    nothing about updates in `/api/state`.
  - `GET /api/update` (status) and `POST /api/update` (the buttons: this PC
    only, JSON only, from the app's own page only), and `"update"` in
    `/api/health`.
  - No signing key. HTTPS only, every address built from the project's own
    GitHub repository and a checked version, redirects only to GitHub's own
    hosts, and the size and SHA-256 of each zip (in `latest.json`) and of
    every file (in the new `files.txt`) checked. So updates are only as safe
    as the project's GitHub account. The new version runs a self-test
    (`--self-test`) as soon as it is downloaded, then a trial start
    (`RACE_ENGINEER_TRIAL=1`, 90 seconds) when it goes in, with a journal so
    a crash or power cut part way is finished or undone at the next start
    (and an undo cut short is safe to run again).
  - A busy port, a file in use or a damaged new copy never loops: the old
    version the updater starts again runs as normal and says why
    (`RACE_ENGINEER_UPDATE_HELD`, that start only), and a damaged copy is
    fetched again. A failed download waits before it is tried again (5
    minutes after a cut-off, growing; 1 hour, 6 hours, then a day after
    anything else), and Download tries at once. Go back's copy is kept when
    an update does not stay in.
  - A race engineer always opens after a swap or a repair if one can: a swap
    finished from an earlier trial's `started.json` (by `--recover`, by the
    updater's own copy, or by Go back) starts it as normal, and a repair that
    is stuck starts the version in the folder with `RACE_ENGINEER_UPDATE_HELD`,
    which then never hands over to the repair again. A journal that cannot be
    read is put aside as `update\journal.bad` and the race engineer starts as
    it is. With nothing to start, the updater's window waits for Enter so its
    line can be read. A repair is never done inside the race engineer when it
    would move or remove that program's own files (in use): the driver is told
    what to do instead. If the updater goes wrong at start, the window says
    so, waits for Enter, then the race engineer starts as it is.
  - `update\new\RaceEngineer.exe` (or `update\previous`) started by hand
    after an update was cut short waits too while a game runs and the folder
    holds a whole version: nothing is moved and nothing starts, and its window
    says it is put right at the next start with no game running. A repair
    that finds nothing left to put right starts the race engineer as normal,
    with no "The update did not go in this time."
  - The tidy-up after an update (the downloaded zips and the unpacked copy,
    about 100 MB) waits for a start with no game running.
  - A shipped track map is checked against `files.txt` again just before it
    is copied in, like every other file.
  - The Updates panel lists no "What's new" for a version that did not start
    on this PC, and the "Updates are on" card is not shown when
    `settings.json` already says "tell" or "off".
  - Settings, logs, recorded track maps, the voice choice and the Claude key
    are never moved or changed. Shipped track maps new in a release are added
    only where no file of that name is.
  - From source (and a git checkout): told only, never changed, and nothing
    is written into the folder (the last check is kept in memory). The console
    and the start window say "Race engineer X is out. Stop the race engineer,
    then git pull, or download the new source zip. Your settings.json and
    logs stay in this folder.", with What's new in the start window.
  - The release: `build.ps1` writes `files.txt` and `voice\voice-id.txt` and
    makes `RaceEngineer-X.Y.Z-app.zip`, `RaceEngineer-voice-<id8>.zip`,
    `latest.json` and `SHA256SUMS.txt` beside the full zip
    (`packaging/release.py`); `-Version` and `-UpdateTestRoot` make a test
    build and a fake release folder. `tools/fake_release.py` serves one on
    this PC, `tools/fake_game_map.py` makes a game's shared memory so the
    gate closes with no game (it marks the game closed when it ends, so a
    program that opened the map meanwhile stops seeing one), and
    `tools/check_release.py` checks a published release asset by asset.
  - Tried end to end with real test builds on one PC, loopback only
    (docs/AUTO-UPDATE-PLAN.md, "The packaged test"). After a test build is
    made to fail at its trial start (`RACE_ENGINEER_TEST_FAIL_START=1`), the
    old version is started again without that switch, so it runs.
  - `run.py`: exit code 3 when the port is in use (not a failed update), no
    "Press Enter" pause on a trial start, `--self-test`, and the voice
    program answers `--version`.
- **Track limits (Le Mans Ultimate).** The game's own track limits points,
  read from its shared memory (`mTrackLimitsSteps` in your car's telemetry,
  `mTrackLimitsStepsPerPoint` and `mTrackLimitsStepsPerPenalty` in the
  session's scoring; points = steps / steps a point, the penalty at steps a
  penalty / steps a point). **Not yet seen live.**
  - The screens: "Track limits 2.5 / 4" with a black-and-white flag, as a
    fourth big gauge on the pit screen, and as the flag and "2.5 / 4" in the
    main page's top bar (no words there, so the bar stays on one row). Grey,
    amber from one point before the penalty (two points when the game counts
    whole points, so amber still comes before red), red at the last step
    before it. Hidden when the game does not say (iRacing, the demo race, or
    zeros as with track limits off).
  - The radio: "Track limits, 3 of 4." when your points go up, and "Track
    limits, 3 of 4. Next one is a penalty." with one point or less left. Only
    when the count goes up (not the first figures seen, not a count that goes
    down), never at the penalty itself (the penalty call says that), at the
    info level, worded as it is said from the figures of that moment and said
    once. A moment with no figures keeps the count from before it, so the next
    rise is still said. The start window's **Track limits points going up (Le Mans
    Ultimate)** tick, `run.py --limits-calls on|off`, kept in `settings.json`
    ("launcher": "limits_calls"); on by default.
  - **The track limits key, Shift+8 ("Track limits now")**: says the count at
    once ("Track limits, 2.5 of 4.", "Track limits not known.", "No data
    yet." with no fresh data), as the gaps and pace keys do. 8 is a key Le
    Mans Ultimate leaves alone in its active and default keyboard maps, the
    same on every keyboard layout, and Shift+8 is not on iRacing's published
    template nor a Windows, Steam, Discord or AMD key. It is in the suggested
    keys (the start window's **Suggested keys** button) and new for drivers
    with saved keys unless Shift+8 is already theirs. Stream Deck icon
    `streamdeck/png/limits.png`: the flag on a short pole, green like the
    other reports.
  - The state's `track_limits` block (docs/API.md), and a `"limits"` line in
    the radio log each time one of the game's three raw figures changes, so
    the first live session shows what the game sends. They do not open the
    radio log (still opened at its first call): the first one written has the
    figures as they are then. `tools/radio_log.py`
    lists them, and `python -m race_engineer.lmu_source` prints them.
  - The game's web API was checked for track limits: only the event's
    settings appear in the game's own menus (the rule and the points
    allowed), nothing for the driver's count, so it is shared memory only.
- **The game quieter while the engineer speaks.** As a call starts, Le Mans
  Ultimate or iRacing (`Le Mans Ultimate.exe`, `iRacingSim64DX11.exe`,
  `iRacingSim64.exe`) goes 30% quieter in the Windows volume mixer, on every
  active output device, in about 0.15 s, and comes back up over 0.5 s, 0.6 s
  after the last call ends, so calls close together keep it down and it never
  pumps. Only the game's own volume: Discord, music, the engineer's voice and
  the device's volume are never touched. It goes back to exactly the volume
  the driver had; a change the driver makes during a call is kept, not
  overwritten. The start window has **Game quieter while the engineer speaks,
  by 30%** (0 to 60), kept in `settings.json` ("launcher": "duck_game",
  "duck_percent"), which the packaged app reads too; `run.py --duck-game
  on|off` and `--duck-percent 0-60` win over it. On by default. Before
  lowering it the app writes the game's volume to `game-volume.json` next to
  `settings.json` (git-ignored) and removes it once the volume is back; after
  a crash, or when the start window stops the app part way through a call,
  the start window or the next start puts it back, but only if that game
  process is still running and its volume is still the lowered one. Closing
  the console window (or logging off, or shutting down) puts it back before the
  app ends. If the game drops its sound session while lowered (it restarts, or
  re-opens its sound), the old session is put back and the new one comes back
  up to the driver's volume. A game Windows will not open (anti-cheat) is
  recognised from its sound session's own name. It runs in
  its own thread and never holds up the voice; if Windows refuses, it is off
  for the rest of the run, said once. The radio log notes each time it goes
  down and up ("event": "duck"). `race_engineer/ducking.py` (Windows' Core
  Audio through ctypes, standard library only), and
  `tools/game_volume_check.py`, which lists every program's sound session and
  volume without changing any.

- docs/AUTO-UPDATE-PLAN.md: the plan for updates in 0.7.0. The app checks only
  while no game is running, the release is signed, settings, logs and the Claude
  key are kept, and a failed update goes back by itself.
- **The radio log.** While a session is live (a game, or the demo race), every
  spoken call is written to `logs\<track>\<stamp>-radio.jsonl`, next to that
  session's lap log and with the same name: when it was made and the figures
  it was made from (gaps, tread, temperatures, place), why it waited, the words
  as said if they changed, when it was handed to the voice, when the voice
  began and ended it (or cut or dropped it, and why), and how old its figures
  were when the voice began. Radio calls, pit calls, traffic calls, Claude's
  re-check, the plans and the reports asked for by key all go in it. Nothing
  else is kept in it, and nothing is written while the app waits for a game:
  the log is closed with an "end" line when the game goes away, when the
  session changes and when the app stops. A session left before a lap is done
  has a radio log and no lap log. The voices' reasons are kept short (no error
  text, no folder names), and a repeat (the repeat key) is marked as one, with
  the data age of the call it repeats.
- `tools/radio_log.py`: reads a radio log and prints one line per call (lap,
  made, said, data age, held for, what became of it, words) and a summary.
  `--late 2` (the default) lists only the calls said with figures more than 2
  seconds old; `--all` lists every call. It also lists each pit stop: the
  game's estimate, the place predicted at each point and the place the car came
  out in.
- **The gaps key, Shift+G ("Gaps now").** Says at once the gaps to the cars one
  place ahead and behind in your class, from the figures of that moment, to a
  tenth even under a second: "Gap ahead 0.8 seconds, car 7. Gap behind 2.3
  seconds."; "Leading. Gap behind 2.3."; "Nobody behind."; "Car 7, a lap
  ahead."; "in class" with more than one class. In the pit lane it says where
  you come out instead ("In the pits. Out P6."). It goes ahead of the lap, tyre
  and gap calls but never ahead of a pit call, and is dropped rather than said
  with old figures; with no fresh data it says "No data yet.". In the radio log.
  The start window lists it; a key the driver already set for something else
  keeps it (Shift+G is then left off). The key also reaches the game, as the
  plan keys do. The Stream Deck icon `streamdeck/png/gaps.png` now has its key.
- **Three more keys: Pace (Shift+D), Sector times (Shift+X) and Consistency
  (Shift+U).** Each is worked out at the press from the laps done so far and
  said at once, at the gaps key's level, dropped rather than said late; with no
  fresh data from the game, "No data yet.". Clean laps only: not an in-lap or
  out-lap, not under a full-course yellow, not the opening lap, and not a lap
  the game called invalid (the lap log now marks those `"invalid": true`; iRacing
  gives no such flag, so there a cut lap counts).
  - Pace: "Last lap 1:49.3. Last five average 1:49.8. Best 1:48.9. Car #12
    ahead is 3 tenths a lap quicker this stint." (", best lap" when it was,
    from the second clean lap;
    "Last three average" from three clean laps; ", through the pits" or
    ", invalid" on a lap that does not count; the car ahead in your class in a
    race, from three clean laps each, not in the pit lane; "No lap time yet.").
  - Sector times: "Last lap sector 1 31.4, 2 tenths off best. Sector 2 38.1,
    best. Sector 3 39.8, 1 tenth off. Ideal lap 1:48.7." (the last lap, or the
    lap before by number when the last one did not count, "Lap 37 sector 1
    ...", never an older one; against your best of each over the clean laps of
    the session, and those bests added up; under a tenth in hundredths; "Sector
    times not known." when the game gives none).
  - Consistency: "Last five laps within 4 tenths. Sector 2 varies most, 3
    tenths." (fastest to slowest; "Not enough clean laps yet." with fewer than
    three).
  The keys were picked free on the sim PC in both games: Le Mans Ultimate binds
  keys without Shift, and P (pit request), S (starter) and K (seat) are taken
  there; iRacing uses Shift+T and Shift+V (D alone toggles its dash box; Shift+D
  is taken not to). A key the driver already set for
  something else keeps it, and that default is left off. Stream Deck icons
  `pace.png`, `sectors.png` and `consistency.png`. The start window's key list
  no longer overlaps its hint line with more keys, and its "Keys working:" line
  wraps.
- **Where you come out, said at its moment.** "Rejoin P7." is a call of its
  own, no longer the end of "Box this lap.": one lap before the pit entry
  (straight after the box call when the pit entry is late in the lap, as at
  most tracks) and again half a lap before it. Each is handed to the voice only
  when the voice is free, so it is said at once with the place of that moment,
  and it is dropped rather than said late. In the pit lane, once stopped and
  again leaving the box: "Out P14." when the place has moved 2 or more from the
  last rejoin you heard (a call dropped unsaid does not count). The pit screen
  shows "Out P14" in the pit lane for any stop, locked or not.
- **The pit lane measured.** The pit lane loss is measured from your own stops
  per track and class (in-lap + out-lap - 2 ordinary laps - the time stood) and
  kept in the track file beside the map, so the next race at that track uses it
  before the assumed 32 s. A stop is not used when its in-lap or out-lap had a
  full-course yellow, a hit, a spin or an off, or a yellow where you were; once
  two stops agree, one more than 4 s away from them is not kept. The main page
  says where it came from ("measured from your stops", "measured from one stop"
  until two agree, "from the game", "assumed"). Where the pit lane begins is
  measured too.
- **The stop record and the review page: predicted against actual.** Each stop
  keeps the game's estimate at the pit entry and at each change in the pit
  lane, the damage before and after, the app's repair figure and where it came
  from, the place predicted at each point (one lap and half a lap before the
  pit entry, at it, stopped, leaving; with the plan and whether it was locked)
  and the place at the pit exit. The review page has a "Rejoin: said / came
  out" column; the radio log has the same moments.

### Fixed

- The start window forgot a port, tyre sets or demo speed typed into it: they
  were saved as text and not read back. They are now.
- **Where you come out, when the other cars' stops are not sure (a
  Barcelona-shaped race, and a 40-minute race before anyone had stopped).** In
  a simulated race shaped as Barcelona (31 cars of one class, a 32-lap tank,
  every other car on 16 to 19 lap stints, a 30 s pit lane the game does not
  send, the game's estimate of the stop) the car stopped on lap 32 and came out
  P19; the app said "Rejoin P21 if the cars ahead stay out." (P15 with the
  plan's stand). It now says P19 one lap and half a lap before the pit entry
  and P20 at it, in words "Rejoin P15 to P20". Five things were wrong:
  - each other car's own 16 to 19 lap stint was dropped as an "early stop"
    (short against the tank), so every car was taken to stay out. A single
    stint is now early only against the class's first stops when they are
    known (three quarters of their middle), and against the tank only when
    they are not; and its range is as wide as the class's stints go;
  - five cars that might stop again on the player's lap were all taken to, as
    if sure. A car whose stop lap is a spread of the stops seen now counts by
    its share of those laps that leave it ahead: the expected place;
  - the pit lane was the 32 s assumed against 29 s real. Before a stop of your
    own at a track, the lane is now what it cost the other cars of your class
    this session (three or more; to the whole second): "from the other cars'
    stops" on the Strategy panel;
  - every car's pace, and your own in-lap, came from laps on a fresher set:
    each car is now taken slower by its class's fade on the way to its stop, as
    the place after the stops already was;
  - a car still standing in its box was counted at the line at the ends of the
    range, so it made the place "about" when it was surely behind.
  In a 40-minute race (seed 1) before any car had stopped, the app said
  "Rejoin P7 in class if the cars ahead stay out." and the car came out P3: the
  four cars just behind on the road boxed on the same lap as their tanks ran
  dry (they were not in the pits at the call, as the test said). A car of your
  class seen since its last fill (or from the start) is now taken to stop by the
  end of its tank at the latest (your own laps on a full tank and energy): it
  says "Rejoin P1 to P4 in class if the cars ahead stay out." (their stands
  not known yet). The tank is only the latest such a car can stop, not when it
  will: with nothing seen it stays not known, so the call says "if the cars
  ahead stay out", and it is left out of the place after the stops. Taken as a
  forecast, the race as it was run at Barcelona (you box first, on lap 15, with
  a 30 s repair, before anyone has stopped) said "Rejoin P18, about P1 after the
  stops." flat; with the field on 14 to 17 lap stints the car came out P11 to
  P17 (3 to 8 places higher), and "about P2 after the stops" was the place at
  the end of the tanks (lap 35), not after the stops on laps 16 to 19. Once a
  car of the class has stopped early this session, a car whose stop rests on
  earlier races only is said with "if the cars ahead stay out" too. The tank
  is used for where you come out only: no undercut or cover is offered on it.
  Without the game's estimate of the stop (iRacing) and with no plan locked,
  what goes in at the stop is what the pit menu is set to, which the app cannot
  read: the range of the place now reaches the place after a full tank and full
  energy. In the Barcelona-shaped race without the estimate the plan's fill
  stood 47 s and the menu's full fill 64 s: it said "Rejoin P12 to P14" and the
  car came out P19 (5 to 8 places lower in six races); it now says "Rejoin P12
  to P21". With a plan locked the range is the plan's fill.
  In the close-pack outcome tests the place out is now the place said in 16 of
  18 locks (before: within the range said, give or take one, in 15 of 17, with
  2 to 3 places allowed in two races); the other two are one race where three
  cars made an early stop on the player's lap with nothing to show it, and the
  call said "if the cars ahead stay out".
- **The rejoin place and the stop time (the Barcelona race of 16 December
  2026: "Rejoin P4" was said and the car came out P14).** The time stood still
  at the next stop is now Le Mans Ultimate's own estimate with the repair, from
  a lap before the stop and again on every update in the pit lane and in the box
  (the pit menu and its estimate are read every second there; the large garage
  screens keep their own slow pace): the menu's "Repair Body (30s)" with 18.2 s of
  refuel is 48.2 s standing, about 78 s with the 30 s pit lane (the app had used
  18 s and an assumed 32 s lane, and no repair). The app counted 0 s of repair
  with 3 dents on the car (why is not known: the game's figure read 0, or the
  menu read "Do Not Repair" at the pit entry). With dents on the car and the
  game saying 0 or nothing, the 0 is no longer trusted: the dents are counted at
  the seconds a dent learnt from your repaired stops in that class (about 32.8 s
  for 3 dents in that race), else about 11 s a dent, shown as an estimate. The
  saved logs it is learnt from are read in the background when the session
  starts, never in the middle of a race. Tyres or a bigger fill chosen in the
  box are not learnt as repair. iRacing keeps its own figures. A total that
  already holds the repair is never counted twice, and a driver swap in the
  estimate is not taken for the repair.
- **Where you come out, from the pit lane.** Worked out for any stop, locked or
  not, from the time since the pit entry, the lane still to come after the box
  (split at the box, measured when it can be), and the game's live estimate
  while standing, so a repair chosen in the box changes it at once. A figure
  that counts down while the crew works (iRacing's repair still to do) is no
  longer taken as a shorter stop: the time to stand is held from the pit entry
  and moved only by what the menu changes, and the repair stays counted once
  the dents are gone. It is
  counted at the line of the stop's lap, as before the stop, so the place no
  longer jumps at the pit entry; a car still in its own stop at that line is
  counted behind.

- **Calls said with old figures.** A gap, tyre or temperature call that waited
  for a straight or a clear road was worded when it was made and said up to 45
  seconds later (the tyre calls up to 5 minutes), with the gaps and the tread of
  that moment. Now a held call is worded as it is said, from the figures of
  that moment; the facts stay as they were (the lap time and its delta, the
  five-lap average at the line, what a slide or an incident took). A call the
  new figures make untrue is dropped: a gap now a second or less, another car
  on that side, new tyres, a tyre out of the window again, the track back
  within 5 degrees.
- **Calls said late.** The radio and pit info calls are handed to the voice
  only when it is free (nothing being said, nothing waiting), and a call with
  live figures (the gaps, the tyres, the temperatures, the weather) may wait at
  most 3 seconds in the voice's queue, then it is dropped rather than said
  late. Before, they could wait 25 seconds there. The limit is checked again
  once the speech is made, just before it starts.
- **A call made with a box call.** An information call made in the same
  moment as a box call, a penalty or a traffic call waits for the next quiet
  moment and is worded again then, rather than queued behind it with the
  figures of before (a rain warning, a tread step). Claude's re-check call ("Plans re-checked after the spin.") is worded
  as it is said too, so it names the plan locked at that moment. "Tyres are
  cold" is said at once or not at all. An incident call waits while a newer
  incident is still settling.
- **The undercut and the cover (an audit of 16 confirmed faults).**
  - Another car's next stop is never taken from your own plan any more (at
    Barcelona every rival was "due lap 32", from your stints). It comes from
    its own stints, else from the stops its class has made this session (once
    as many cars have stopped as are still out), else from earlier races at
    the track (the lap log now keeps each class's stops), else it is "not
    known", and then there is no undercut or cover on that car. The screens and
    the offer say where it came from ("est. from earlier races here"), and an
    estimate widens the uncertainty.
  - The gain weighs your real stop (repair, driver swap, fill) against the
    other car's pit lane and its own stand, and a repair that rules it out
    says so. "Ahead of #n" comes from the same field as "Out P_", and is left
    off when it does not hold.
  - The gain is shown as a range ("Gain 10-20 s"), worked with a t-value, the
    fuel effect's uncertainty and the other car's stand; it is offered only
    when the low end beats the gap, held while the uncertainty is over 30% of
    the gain, and after 8 clean laps on the set (was 5). An offer is only for a
    stop at most 3 laps away, and never for "box this lap" once past this
    lap's pit entry.
  - A car behind seen boxing: "#12 has boxed. Cover: box this lap." (next lap
    when past the pit entry), said once. The cover looks at every class car
    behind within a stop's reach, not just the next one, and the risk is that
    car's gain, not your cost of covering.
  - A locked undercut or cover is checked again on every update: when the car
    boxes first or the sums no longer hold (for 5 s), "Undercut on #93 off:
    they've boxed." is shown and said once, with the plan to lock instead.
  - No undercut or cover under a full-course yellow, or while iRacing's pits
    are closed.
  - A drive-through or a stop that kept the tyres no longer resets a car's
    tyre age.
  - The plan locked by key or tap is the very one said; "locked already" means
    the same car and the same lap. `/api/select` answers 409 for a plan not on
    offer.
  - Claude is told about the undercut and the cover.
  - "Rejoin P14, about P4 after the stops.": the place once the cars ahead
    that are due in have stopped, said and shown as an estimate.
  - Checked against what happens: 26 close simulated cars on mixed plans,
    twelve seeds each for U and D. "Ahead of #n" and the covered car kept
    behind came true in all 11 locks; the place out was within one place in 8
    and two or three out in 3. The simulator gains options for this (`grid`,
    `pace_spread`, `lap_noise`, `pit_lane_s`, `rival_plans`, `game_estimate`).
  - Known limit: before any car of the class has stopped, with no earlier race
    at the track, the other cars are taken to stay out; the call now says so
    ("Rejoin P7 if the cars ahead stay out.").
- **The undercut and the cover, second audit (19 findings).**
  - "About P_ after the stops" was always too good (1 to 5 places, 27 times in
    27): your new-tyre pace took your fade x your tyre age at the stop off laps
    that were run on younger tyres (about 4.5 s a lap too quick). It now takes
    the age of those laps, adds the fuel you take on, the new set's own fade,
    and every car's wear on the way to its stop. The offer and the rejoin call
    use one sum, so they never give two figures for one stop. A range when it
    could be two places or more either way: "P3 to P6 after the stops".
  - "Rejoin P_" and "Out P_": a range when cars stop about the same time as you
    ("Rejoin P6 to P9.", "about P7" for one car), from each car's stop range and
    the spread of its stands; "if the cars ahead stay out" when cars of your
    class ahead have no stop known. The screens show the same. A stop due after
    the finish is no stop.
  - A locked undercut is no longer called off by another car's offer (the hold
    was shared with the offer on screen); the hold is the lock's own. It is
    called off on its sums only when the middle of its gain stays short of the
    gap for 5 s, kept while its car is in the pit lane or a figure is not known
    for a moment, and a cover on a car seen boxing is kept to its box lap. No
    other undercut is offered while one is locked.
  - When a lock is called off the app goes back to a plan at once and says which:
    "Undercut on #93 off: they've boxed. Now plan B, box lap 24." Said at once
    (no settling wait); the countdown is the new plan's. The reasons are plain
    ("the gap at their stop is now 8.1 seconds, more than the 6 it gains";
    "full-course yellow, every stop is cheap now").
  - A drive-through is no longer a stop for the cover or a locked plan: a car
    counts as boxed once it has stood in its box (for the reactive cover, 90% of
    a tyre change, so a stop-go or a splash is not one either). While it is in
    the pit lane: "#12 is in the pit lane: the cover is worked out once they
    stand for tyres."
  - The cover is judged at its own lap, with the gap's and the gain's
    uncertainty (their stand's spread included), and the car's pace and gap as
    they went in (its in-lap is not its pace): the cover was spoken and then
    silently withdrawn when a rival's pace jumped 0.8 s as it crossed the line in
    the pit lane. A cover said that no longer holds is taken back once: "Cover
    on #12 off: it no longer keeps you ahead." At most one cover call a lap,
    said as soon as the voice is free and dropped rather than said late.
  - The gap no longer dips 2 or 3 s as the car ahead crosses the line: both cars
    are taken at the same moment.
  - Earlier races are used only when they were this kind of race (length within
    a quarter, laps on a tank within 15%), and dropped when their stops come
    later than your tank goes. Your own stops and stops under a full-course
    yellow are not the class's. "Ahead of #n" is left out when the car's stop
    comes from earlier races alone, and the range of that stop is 3 laps wider
    each way. The class's stint lengths are stints between two stops (an early
    stopper's first stint once stood for every car's next stint), and an only
    stint much shorter than your tank is an early stop, not a guide.
  - A tap on a U or D card or button sends the car and box lap shown;
    `/api/select` answers 409 when the offer has moved on. The offer no longer
    flicks between two cars (the one shown stays until another is clearly
    better), nor the risk line between two cars behind.
  - A box lap is offered with at least 8 s still to go to its pit entry (was a
    hundredth of a lap). "No undercut" names a repair as the reason when there is
    one. On the lap you box for a locked undercut, the pit screen keeps "Undercut
    #44 locked: box this lap."
  - The outcome tests no longer give the app the exact pit lane, and run with
    the earlier race three laps off, with none, and with the undercut covered by
    its car: "after the stops" within its range every time, "ahead of #n" never
    said when it did not come true, no lock called off that would have held, the
    place out within its range (give or take one) in 15 of 17 locks; the other 2
    are one race, run with two histories, where cars stopped early on your lap
    with nothing to show it (3 places better than said). See docs/STRATEGY.md.

### Changed

- **Suggested keys for every action.** A new install now starts with a key for
  every action, tested free in Le Mans Ultimate, in Windows and with the
  overlays on the sim PC, and matched on a Stream Deck: Plan A Shift+[, Plan B
  Shift+-, Plan C Shift+B, the undercut Shift+', the cover Ctrl+[, unlock
  Alt+', read the plans out `Shift+\`, say the last call again `Ctrl+\`, voice
  on or off `Alt+\`, the tyre report Alt+8, the temperatures Ctrl+', the gaps
  Shift+G, the pace Shift+D, the sectors Shift+X and the consistency Shift+U
  (Plan A, B and C were Shift+A, B and C, and the other actions had no key).
  Le Mans Ultimate ignores Shift, Ctrl and Alt, so Shift+A was also its
  throttle and Shift+C its cameras; none of the suggested keys is on a key it
  uses (P, A, C, `]`, the comma, the full stop, `/` and the rest). A driver's
  saved keys are kept, and a suggested key the saved keys use for another
  action is left off. If you never saved keys (the download, or never changed
  them in the start window), Plan A, B and C move from Shift+A, B and C to
  Shift+[, Shift+- and Shift+B: re-record your Stream Deck Hotkey buttons, or
  keep the old keys by adding
  `{"keys": {"bind": {"plan_a": "Shift+A", "plan_b": "Shift+B", "plan_c": "Shift+C"}}}`
  to `settings.json`. The start window has a **Suggested keys** button that fills every key box
  with the set (saved on Start or when the window closes). The plans read out
  now ask "Which plan? Shift left bracket, minus or B." The punctuation keys
  are named as on a US keyboard and looked up on the layout in use; one the
  layout cannot type is left without a key. In iRacing they are not checked:
  its published keyboard template has Shift+[ as "increase driving view", so
  give Plan A another key there; `[` alone (field of view) and `-` alone (brake
  bias) are one modifier away from Ctrl+[ and Shift+- (see the user manual).
  `streamdeck/README.md` lists the key each button sends.
- docs/PACKAGING.md: releases go out as normal "Latest" releases, not
  pre-releases, as 0.5.0 and 0.6.0 did.

## [0.6.0] - 2026-12-16

### Added

- **The engineer's radio** (spoken with the voice on; each part has a tick in
  the start window and a `--…-calls on/off` option):
  - Over the line, every lap, one of three short calls in turn: "Lap 1:49.3, 4
    tenths quicker than last lap.", "Lap 1:49.3. Gap ahead 2.4 seconds, gained 3
    tenths. Gap behind 1.8 seconds, lost 2 tenths." and "Lap 1:49.3. Last five
    average 1:49.8.", with "best lap" when it is your best this session. It
    takes the place of the gap call, with the same words and rules for the gaps;
    with it off, the gap call comes back on its own. Lap times are said "one
    forty-nine point three".
  - Tyres: "Tyres are cold. Rear left 38 degrees. Take care." leaving the pits on
    cold tyres, then "Tyres are in the window." with each corner's tread and
    temperature (or, still cold after two laps, the tyre report), and every 12
    laps a report of each corner's tread and temperature, hot or cold ones
    named. Tyre wear: each tyre each time it goes below 80, 70, 60 ...
    percent ("Rear left tread down to 69 percent. Front left 82, ..."; two at
    the same line in one call, a step at a 12-lap report line said by the
    report, and 69.8 is "69", never "70"), below 45 percent with what the plan
    does about it ("New tyres at the stop on lap 20.", or with no stop left "No
    stop planned: they should last to the finish, at about 31 percent."), and a lap that took much more from one tyre than the others ("Rear
    left tread 78 percent, lost 10 that lap."). The window is
    the game's optimal temperature for the tyre (Le Mans Ultimate) plus or minus
    12 C, else a usual window for slicks, inters or wets. Shown on the main page
    and as COLD TYRES on the pit screen's tyre gauge.
  - Track temperature: "Track temperature down 6 degrees, now 24. Air 18, down
    3." when the track moves more than 5 C.
  - Retirements: "Car #7 is out, from P3 in class." for a car of your class in a
    race (the game says so, or the car has left); other classes are listed on
    the main page.
  - Stint pace, every 5 laps of a stint: how far the car ahead in your class is
    quicker over the stint and in which sector, and a sector that is
    inconsistent ("Sector 2 is inconsistent, 6 tenths between laps. Best 31.2,
    average 31.6.").
  - When it talks: the information calls (the radio's, the sectors, the
    weather, the plans) come one at a time with a pause between them, on a long
    straight (learnt from your own laps); never with a car within about 0.6 s
    and not in a pack (two cars within 1.5 s); pit and traffic calls still go at
    once. "Clear." after a pass with a car of your class or a faster car getting
    by, and "Clear. Nice move, that's P5." after passing a car of your class you
    had been following for the place: not on a race's first two laps, not with
    another car still near, at most every 30 seconds and never the same place
    twice in two minutes (it was said twice for one pass when the place
    flickered, in the first race with it).
  - Keys: "Tyre report" and "Track and air temperatures" can be set in the start
    window for a Stream Deck button, and are `tyres` and `temps` in `POST
    /api/key`.
- **Traffic calls.** In multi-class races: "Hypercar behind, 5 seconds.",
  "Hypercar, 3 seconds.", "Hypercar, 1 second." ("Two Hypercars", "Hypercar and
  LMP2" when together), and "Blue flag." Said ahead of the gaps and sectors,
  never over a pit call, and dropped rather than said late. The pit screen shows
  the nearest car closing and the blue flag. A tick on the main page's Voice
  panel and in the start window, and `--traffic-calls on/off`.
- **Penalties.** A penalty is said as soon as the game gives it, with the kind
  and reason where it says them: "Drive-through penalty for speeding. Box this
  lap to serve it." Then "Drive-through. Box this lap." each lap until it is
  served, and "Penalty served." The pit screen shows **BOX: DRIVE-THROUGH** in
  red, the main page shows it at the top of the strategy, and the lap log keeps
  every one. Le Mans Ultimate: the count from shared memory, the kind and reason
  from the game's results lines (matched by car id; not yet seen live). iRacing:
  the black flag.
- **Pit-stop log.** Every stop is timed and kept with the race: time in the pit
  lane and stood still, what the plan expected, fuel, energy and tyres, driver
  change, penalty served, and in Le Mans Ultimate contact in the pit lane and
  damage repaired (not yet seen live). The main page shows the last stop; the
  review page lists every stop and why a slow one was slow ("lost 27 s more than
  stop 2, which did as much or more"). Races logged before this are read back
  from their laps, a drive-through included.
- **Keys to lock a plan while driving**: Shift+A, Shift+B and Shift+C lock Plan
  A, B or C, and the voice answers ("Plan B locked. Box lap 32."). A Stream
  Deck's Hotkey button can send them. The keys are watched, not taken (they still
  reach the game) and only count while Le Mans Ultimate or iRacing is the window
  in front. Keys can be set in the start window for the undercut, the cover,
  unlock, reading the plans out, repeating the last call and voice on or off.
  `POST /api/key` does the same from this PC. `--keys off` switches them off.
- **More keys for the plan keys and Stream Deck buttons:** the punctuation keys
  (`-`, `=`, `,`, `.`, `/`, `;`, `[`, `]` and the others your keyboard types
  without Shift), the arrows (`Up`, `Down`, `Left`, `Right`), `Pause`,
  `ScrollLock` and the number pad's `NumPad*`, `NumPad-`, `NumPadPlus`,
  `NumPad/` and `NumPad.`. The `=` key, where `+` is, can be written `Plus` or
  `Ctrl++`. A character typed with Shift counts as Shift and its key: `{` is
  `Shift+[`, `}` is `Shift+]`. The characters follow the keyboard layout in
  use, and the plans read out say them in words ("Shift minus").
- **The plans read out, with the question.** In a race the voice reads the plans
  20 laps before the earliest stop and, if none is locked, again 10 laps before
  it, before each stop: "Plans ready. Plan A, run long: 2 stops, box lap 33. ...
  Plan A recommended. Which plan? Shift A or B." `--plan-calls off` stops it.
- **Pit windows.** The laps the next stop can be made on without adding one:
  from the earliest lap where the rest of the race fits in the same number of
  stops, to the latest the fuel or energy allows. Shown on Plan A on the main
  page and under the call on the pit screen, said in the plans read-out, and
  spoken when it opens ("Pit window open. Box between lap 25 and 33.").
- **Spins, contact and damage on your own car** (`hits.py`; simulated only, not
  yet seen in either game):
  - The app sees your own spin, contact or a lock-up that takes a lump of
    tread: a tyre losing 2 percent or more beyond its wear, most of it within
    about 5 seconds, or the damage level going up (on iRacing, incident points:
    see below). The car stopped on track (below about 15 mph) while the hit is
    open, or in the 10 seconds before it, makes it a spin. A tyre that only
    wears faster than its rate (wets on a drying track) opens nothing, and a
    flat spot of a percent or so is ordinary racing. Once the hit has settled
    (about 8 seconds with nothing new, 40 seconds at most) it records what each tyre lost, the kind (spin,
    contact or tyre hit) and the damage before and after. Not in the pit lane,
    before the start or under a full-course yellow.
  - Tyre wear is re-estimated: the lap of a hit never counts as wear. After a
    hit that took 2 percent or more off a tyre, the rate is re-measured from the
    laps after it (two laps; one lap can only make it worse, never better), and
    new tyres in the plans wear at the rate from before the hit, unless the car
    is damaged and the pit menu is set not to repair it.
  - The damage repair goes on the next stop: its time is added to the first
    stop of every plan and to the plan's cost. It is the game's own figure
    where it gives one, else the app's guess of 5 s per damage point; nothing
    when the pit menu is set not to repair.
  - Claude re-checks the plans at once: as soon as Claude is free and 5
    seconds have passed since the last question, rather than the usual 20,
    even when the plans did not change. Only for a hit that changes what the
    plans use: 2 percent or more off a tyre, more damage, a repair of a second
    or more, or a spin or contact. Not with fewer than two plans, nor after the finish. If the plans move while Claude
    checks, it is asked once more. Claude's race summary includes the incident
    and the damage, and Claude is told the lump is not a wear rate and the
    repair is already in the stop time. Claude is also asked to word stop
    headlines with "Box", never "Pit".
  - The radio, once the hit has settled, on a straight like the other held
    calls, and ahead of the lap's detail, the wear call and the tyre report,
    which wait for it (the lap time at the line and the best-sector call still
    come at once): "Spin. Front left lost 8 percent, now 61. Rear left lost
    5, now 64. Front right 69, rear right 70. Repair adds about 25
    seconds. Plans re-estimated, Claude is checking them." ("about" when the
    repair is the app's guess). The wear steps it covers are not said again,
    and that lap gets no "lost N that lap". When Claude answers: "Plans
    re-checked after the spin. Plan B recommended." (with a locked plan,
    "Locked plan still recommended." or "Claude now suggests plan B."). Claude's
    headline is never read aloud. Both are dropped unsaid at the pit exit,
    with new tyres or after 5 minutes, and neither comes after the finish. The
    incident call follows the tyre calls' tick; the re-check call has no tick
    of its own (it is said whenever the voice is on and Claude answers).
  - Main screen: each tyre the hit took 1 percent or more off gets a red edge
    and "−8% in the spin"; an amber line reads "Spin on lap 12: lost FL 8%, RL
    5% · uneven 61–70% · repair adds about 25 s at the next stop"; the Tyres
    heading says "re-measuring since the hit" until the wear rate rests on two
    laps after it; under the strategy headline, "After the spin: Claude is
    re-checking the plans…", then "Re-checked after the spin". A plan's first
    stop shows "repair +25 s".
  - Pit screen: an amber line in the alerts row, "SPIN: FL −8 · RL −5 ·
    uneven · repair +25 s · plans re-checked", gone 90 seconds after the hit
    began unless Claude is still re-checking or a repair is still to come.
    After a hit that took tread, the tyre gauge shows all four corners. Review page: the incident in
    the Note column ("spin −8% FL, damage +2").
  - Le Mans Ultimate: the damage repair time from the game's pit estimate, and
    whether the pit menu's DAMAGE item is set to repair, both from pages
    already read (no extra requests). Not yet seen live with damage.
  - iRacing: incident points (`PlayerCarMyIncidentCount`) and the repair times
    (`PitRepairLeft`, `PitOptRepairLeft`). iRacing measures tread only in the
    pit stall, so there a hit is opened only by incident points (the car's
    speed says whether it was a spin), the repair time goes on the next stop,
    and no tyre loss is claimed ("Incident. Tyre wear is measured at the
    stop."). 2 points or more within about 3 seconds open a hit (two separate
    1x off-tracks do not), 4 or more is contact, and 1 point with the car
    stopped on track is a spin. These rules are tested only on made-up
    readings.
  - Demo race: `--demo-spin 12` (or `12,30`, and `12:0.3` for where on the
    lap), and "Spin on lap" in the start window's Demo race box. The car crawls
    for about 5 seconds, loses an uneven lump of tread (front left 8%, rear
    left 5%, front right 2%, rear right 1%), takes 3 points of damage and wears
    its front left 20% faster until new tyres; the next stop stands 5 s longer
    for each damage point. The demo gives that repair as the game's own
    figure, so it reads "Repair adds 15 seconds." (no "about"), and the front
    right's 2 percent is named too. With nothing locked, the other cars run
    exactly as without the spin. Refused with a live game.
  - For developers: `/api/state` has new `incident` and `damage` objects,
    `tyres.rate_since_hit` and `tyres.uneven_pct`, the call's `rechecking`,
    `checked_incident`, `trigger` and `incident`, a first stop's `repair_s`,
    and `radio.incident_pending` and `incident_said`; the lap log has an
    `incident` field. See [docs/API.md](docs/API.md).
- **A start window** (from source): double-click `Start race engineer.bat` (or
  `Race Engineer.pyw`). It has every setting in plain words: the game, other
  PCs and tablets, the port, the voice and its calls (the same choice as the
  main page), tyre sets, team drivers and stint rules, the demo race, and the
  Claude link with a button to add the key. **Start**, **Stop** and **Restart**
  run the race engineer without a console window; the window shows its status
  and what it prints, and opens the main screen, pit screen and past laps.
  Settings are kept for next time, and it can start as soon as it opens.
  Closing it stops the race engineer.
- **Weather.** The app now reads the weather in Le Mans Ultimate, iRacing and
  the simulator: rain, track wetness (with its driest and wettest parts where
  the game gives them), track and air temperature, wind (in mph), cloud and
  iRacing's declared-wet flag. It tracks rain starting and stopping (with
  holds, so a flickering shower does not flip it), the trend (getting wetter,
  drying, steady), a drying track and a dry line. There is no forecast: the app
  reacts to what is happening and never predicts rain. Rain has not yet been
  seen live in either game.
- **Every car's tyres.** The timing table has a Tyre column (S slicks, I
  inters, W wets). Where the game says (your own car; in iRacing, cars of your
  model; in Le Mans Ultimate, cars whose telemetry carries the compound) it is
  shown as given. iRacing cars of another model in your class are "mapped"
  through your car's tyre list (a guess). Otherwise the tyres are worked out
  from the track's wetness at the car's pit exit and checked against its lap
  times; worked-out or assumed tyres are shown in grey italics. A car whose
  tyres the game stopped naming keeps the last known kind until its next stop,
  then it is worked out again.
- **The lap-time crossover** (`crossover.py`): when to box for wets (or
  inters), and when to box back to slicks. It compares your class's sector
  times (lap times where the game gives no sectors) on each kind of tyre like
  for like: each car's own pace is factored out; in-laps, out-laps, the first
  sector after an out-lap, yellows, spins, traffic and one-off laps (quick or
  slow) are left out; the comparison is sized by the current lap times (slicks
  in the wet are slow) and compares your kind of tyre over the same time span
  as the other kind. It calls a change only when the time saved beats what
  stopping now costs over the planned stop (which fits the new tyres anyway, so
  only the extra stop counts) plus a margin, and only once the evidence has
  held. It works both ways: to wets in the rain, back to slicks on a drying
  track (still looked at in a drizzle while the track dries). No call for wets
  on a dry track with no rain, even if a car pits for them, and evidence from a
  single car needs the bigger margin. With nobody in your class on the other
  tyres it falls back to your own laps against earlier sessions or your dry
  pace, and says the evidence is thin: then one slow lap is enough while it
  rains on a half-wet track or when rivals have already switched, and the
  change is fitted at a stop that comes before the evidence could settle. On a
  drying track (no rain, 30% wet or less) with two or more class rivals already
  on slicks, a planned stop that comes before their lap times could count fits
  slicks too ("Cars #43, #42 on slicks already, track 18 % wet and drying. No
  lap times yet. Thin evidence."), so the stop does not go by on wets with
  "Box for slicks." a stop of its own a few laps later. Their lap times
  overrule it once they come.
- **Tyre-kind changes in the plans.** The stop that changes kind fits new
  tyres of that kind (with the tyre change time, even with iRacing's
  pits-only tread), later wear uses the new kind's rate in the current
  conditions, and every lap still run on the wrong tyres counts against the
  plan. The stop is sized for the laps after it on the new kind: in a timed
  race as many as fit at its pace (on slicks after wets, often one more; a race
  with a lap limit as well counts as timed while the clock ends it first), at
  its fuel and energy per lap; once it is fitted, the race length is worked out
  from laps on it only (until the first clean lap, the lap time expected on it:
  "expected on these tyres" on the main screen), so no splash is called on the
  last lap for a lap the stop should have fuelled. The crossover weighs
  stopping now on those same stops, so "Box for slicks" is not called for a
  stop the plans cost slower. In a team race the stints after the change are
  timed at the new kind's lap time, so the drivers' times add up to the race.
  A box call adds a "Box for wets" plan that the pick, the pit screen and
  the voice follow; a "Pit now" for the other kind of tyre is never skipped as
  "no hurry". A used-up dry tyre allocation does not block a change to wets or
  inters; in Le Mans Ultimate the game's list of compounds offered as new sets
  is used. With a locked plan that stops later, the lap times are news, not a
  second instruction: both screens and the voice say "Wets quicker. Locked plan
  stops lap 13.", the "Box for wets" plan is offered to lock instead, and the
  box call comes at the locked stop.
- **Spoken weather and tyre calls.** "Rain starting.", "Rain stopping." and
  "Track drying." (information, once each time). Urgent tyre calls: "Box for
  wets. Wets 4 seconds a lap quicker." (or slicks, or inters), "Wets at the
  next stop." and "Set wets in the pit menu."; the stop call says "New wets."
  or "New slicks.". If the tyres for this stop change after "Box this lap." was
  said, a short "Box for slicks." follows, and the reminder names them ("Box,
  box. New slicks."). Box calls are not stacked: no "Box, box" reminder in the
  same moment as the box call, nor after a box call that came late in the lap.
  If you stay out, the full call is said once, then "Box, box. Box for wets."
  once a lap.
- **Weather on the main screen:** a weather chip in the header, and a Weather panel beside
  Tyres with rain, track wetness and trend, temperatures and wind in mph, a
  ten-minute wetness sparkline, how many cars in your class are on each kind of
  tyre, and the compounds your car has (with what the pit menu is set to). The
  Tyres header shows the kind of tyre you are on, and says when the wear rate
  comes from earlier sessions or other conditions. The Strategy panel shows the
  crossover line (Watching, Wets at the next stop, BOX FOR WETS) with the
  evidence ("Wets 4.2 s a lap quicker (car #7, 2 laps)") and the sum behind it,
  and "new tyres (wets)" in the plans.
- **Weather on the pit screen:** one short weather chip in the top bar ("Dry", "Light rain ·
  track 40% ↑", "Drying 25%"; the percentage is always the track's wetness),
  amber while it rains or the track is wet, hidden when the game gives no
  weather. A box call for other tyres shows "BOX FOR WETS" with the evidence in
  the big call area, the stop details say "NEW WETS", and the warning row says
  "Pit menu: set New Wet" when the game's pit menu is not set to them.
- **Le Mans Ultimate, tyres:** the pit menu's tyre setting (No Change, New Medium, New
  Wet, mixed) and the car's compound list are read from the game's web API
  (GET only, read only).
- **iRacing, weather and tyres:** the weather (`TrackWetness`, `Precipitation`,
  `WeatherDeclaredWet`, `Skies`, `TrackTempCrew`, `AirTemp`, `WindVel`), every
  car's compound (`CarIdxTireCompound` through `DriverTires`) and the pit
  menu's tyres (`PitSvTireCompound`, only when `PitSvFlags` ticks a tyre
  change; otherwise the app knows new tyres are not set). Other classes'
  compounds are not guessed through your car's tyre list. "Mostly dry" counts
  as a dry track. `Precipitation` is read as 0 to 1 unless the game shows it
  running 0 to 100. The diagnostic printout (`python -m
  race_engineer.iracing_source`) shows the weather variables, `Precipitation`'s
  unit and `PitSvFlags`.
- **Lap logs record each lap's conditions:** mean rain and wetness, the driest
  and wettest wetness, track and air temperature at the start of the lap, and
  the kind of tyre (`compound_cat`). The session header records the game and
  whether it gave weather. Older logs are read as dry laps.
- **Review page:** a Conditions column (Dry, Wet, or Mixed with the wet lap
  count) for each session, and Rain %, Wet %, Track °C and Tyre columns per
  lap, with wet laps tinted blue.
- **Claude's race summary** includes the weather, every class car's tyre kind,
  the crossover evidence with the sum behind its worth (benefit, extra stop
  cost, margin) and the reason in words, and a short summary of earlier
  sessions. Claude is told there is no forecast and that tyre changes are
  already in the plans. Rain starting or stopping, the track drying, a class
  rival changing tyres or a new crossover call asks Claude again.
- **Rain in the demo race:** `--weather "rain-at:20,dry-at:45"` (also `rain-at:MIN:0-1`
  for the intensity, and `start-wet:0-1`) for a race with rain. The track wets
  over minutes and dries slowly, slicks and wets have a lap-time crossover, and
  the other cars change to wets and back on different laps. `--follow-calls` /
  `--no-follow-calls` (on with `--weather`) sets whether the simulated driver
  boxes when the screen calls a change of tyres, and makes the recommended stop
  while a change is called, so a "wets at the next stop" change is fitted. Both
  are refused with a live game. A race without `--weather` is unchanged.
- For developers: `/api/state` has new `weather`, `compounds` and `crossover`
  objects, every car's `compound`, `compound_name`, `compound_from` and
  `compound_since_lap`, `player.burn_from`, the tyres' `wear_key`, `wear_from`
  and `wear_by_condition`, and the plans' and stops' tyre-change fields. See
  [docs/API.md](docs/API.md).

### Changed

- **Worn tyres are changed at a stop.** Any stop in a plan takes new tyres when,
  kept, any tyre would go below 45% before the next stop or the finish, with
  five laps or more to it and a set to spare: one not needed later to keep the
  race above the 25% wear limit (before, only below that limit). No stop is
  added for this alone: with none left the radio says where the tread should end.
- **Earlier sessions are matched by conditions.** A wet lap is never used as
  the dry reference lap. Until the current session has laps of its own, fuel,
  energy and tyre wear come from earlier sessions at the same track and class,
  in the same game, on the same kind of tyre in the same wetness band (dry laps
  also within 10°C of the current track temperature); the fuel panel says
  "from earlier sessions" while it does.
- **Tyre wear is kept separately for each condition** (the kind of tyre, and
  whether the track was wet on the lap), and the plans use the rate for the
  conditions now. With one condition all session, the rate is as before.
- The lap log's `compound` is now the tyre the lap began on, matching
  `compound_cat` (on an in-lap with a change of tyres it used to be the new
  ones').
- Dry races give the same plans and calls as before (checked against 0.4.0 on
  five simulated races).

### Fixed

- **The lap time is said at the line again, every time.** It had been made to
  wait for a long straight like the other calls; on a track where the line is
  close to a bend it came late, or not at all when the next straight was busy.
  Now "Lap 1:49.3." (", best lap") goes at the line whatever the traffic, and
  its detail (against last lap, the gaps or the average) follows on a long
  straight or when no car is within 3 seconds.
- **A new best sector is said as the sector ends,** straight or not, and is
  skipped when a car is within 1.5 seconds (before, it waited up to 40 seconds
  for a straight).
- **Plan keys that could never work are refused with a reason:** Shift with a
  number-pad figure (Windows turns it into Home, End and so on) and Ctrl with
  Pause (it becomes Break). Tabs and other spacing in a key are now ignored,
  as spaces were.
- **The start window's test no longer shows a window.** It opened the start
  window for a moment, which can take the focus from a game that is running.
  Now the window is hidden before it is first drawn.

## [0.5.0] - 2026-12-13

### Added

- **The Claude link works in the download.** `RaceEngineer.exe` now has
  Anthropic's Python package (`anthropic` 2.20.0) and the packages it uses
  built in, so testers need no Python to use it. Without a key nothing changes:
  the plans are calculated as before. The Claude link panel now shows on the
  main page of the download.
- **`Set up Claude link.bat` in the download**, next to `RaceEngineer.exe`.
  Double-click it to add your API key: it runs `RaceEngineer.exe
  --setup-claude`, asks for the key (hidden), checks it with Anthropic (a free
  look-up, no tokens) and saves it for your Windows user. A race engineer that
  is already running picks the key up by itself within about 10 seconds. Or add
  the key on the main page, on the PC running the app.
- **`RaceEngineer.exe --setup-claude`** (also `python run.py --setup-claude`):
  the same set-up as `tools/setup_claude.py`, with `--check` and `--remove`.
  In the download it never runs pip: the package is built in. Both use one
  implementation, `race_engineer/claude_setup.py`.
- The credits list every package of the Claude link at its exact version, with
  its own licence text in `licences\` (from each package's dist-info), and the
  Rust parts of pydantic-core and jiter in their own lists.
- **Adding your Claude key is now easy** (running from source). Double-click
  `Set up Claude link.bat` in the project folder (no typing, no paths; it runs
  `python tools/setup_claude.py`): it installs Anthropic's package if it is
  missing or too old, asks for your API key (hidden), checks it with Anthropic
  (a free look-up, no tokens) and saves it as your Windows user's
  `ANTHROPIC_API_KEY`. `--check` says what is set up; `--remove` deletes the
  saved key.
- A **Claude link panel** on the main page, under Voice. It shows the link's
  status in plain words ("No key yet", "Ready (saved key)", "Last call failed:
  ..."). On the PC running the app (open http://localhost:8765) it also has an
  Add key box, Remove saved key, and a link to get a key. A key added there is
  checked, saved and used at once, with no restart. Hidden with `--no-claude`,
  and in a build made without Claude's package, where there is nothing to set
  up.
- For developers: `GET /api/claude` (the link's status, never the key) and
  `POST /api/claude` (add or remove the key). Keys are taken only from the PC
  running the app, only as JSON, only from the app's own page, and at most 4 KB;
  the key is never echoed in a reply or a log line. `/api/state` has a new
  `claude` object, in the waiting state too.

### Changed

- The build (`packaging\build.ps1`) packs the Claude link into
  `RaceEngineer.exe` and stops if Anthropic's package, or a package it uses, is
  missing or not the version the credits name (`packaging\claude_packages.py`
  has the pins), or too old for the app's request. It checks afterwards that
  each one was packed. HTTPS uses Windows' own certificate store. The download
  is about 9 MB bigger (about 100 MB in all).
- In the download, the start-up line says "Claude link: no key - add one on the
  main page or double-click "Set up Claude link.bat"". "Not included in this
  build" now only appears for a build made without Claude's package.
- The Claude link finds the key saved for your Windows user at start-up, even
  when the app is started from a window opened before the key was saved. Order:
  a key in the app's own environment, then the saved key, then an
  `ant auth login` sign-in. **No restart needed:** a running app looks again
  every 10 seconds, so a key saved, changed or removed by the set-up file, or
  Claude's package installed, is picked up by itself; a key added on the main
  page is used at once.
- The start-up line says what to do, for example "Claude link: ready (saved
  key)" or "Claude link: no key - add one on the main page or run python
  tools/setup_claude.py".
- Adding a key on the main page replies "Key accepted and saved": the free check
  cannot see whether the account has credit.

### Fixed

- After a missing or rejected key, the Claude link no longer stays off until
  the app is restarted: a key added on the main page is used straight away.
- When Claude declines a request, the calculated plan is shown with the reason,
  and the same situation is not asked about again. Claude's answer is read by
  block type, and `max_tokens` is raised to 4000 to leave room for thinking on
  claude-opus-5-5.
- With an `anthropic` package too old for the request, the Claude link says
  "Claude's package is too old: run python -m pip install -U anthropic" and
  stops trying, instead of printing a traceback at every try.
- A Claude Console account with no credit (a 402) reads "No credit on the
  Claude Console account - add some at platform.claude.com", both when a key is
  checked and on a call. Calls keep trying, so adding credit fixes it.

## [0.4.0] - 2026-12-13

### Added

- User manual: "Updating to a new version", for the downloaded app and for
  running from source, including keeping the recorded track maps and lap logs.
- **Spoken gaps, once a lap** (Le Mans Ultimate, iRacing and the simulator): in a
  race, a few seconds after the line, "Gap ahead 2.4 seconds. Gap behind 1.8
  seconds." for the cars one place ahead and behind in your class, each side only
  when more than 1 second. Not on lap 1, the in-lap or the out-lap, or a lap with a
  stop due, so box calls are never held up. `--gap-calls on|off` (default on).
- **Spoken fastest sectors** in every session: "Fastest sector 2, 31.42." when you
  beat your own best in a sector this session (the first time in each sector is
  not said, nor a best that would sound the same as the one before, to a
  hundredth). Sectors through the pit lane, under a full-course yellow, before the
  racing starts, on a lap Le Mans Ultimate marks invalid, or with a bad reading do
  not count. Le Mans Ultimate's own sector times are used (a current-lap value
  equal to the last lap's is taken as the lap before's still showing); the iRacing
  reader now gives the player's sectors as each is done, timed at the split points
  (the app's own three sectors on a track with more splits).
  `--sector-calls on|off` (default on). The main screen's Timing panel shows your
  best sectors.
- For developers: `/api/state` gains `session.race`, `player.best_sectors`,
  `fastest_sector` and `laps_apart` on each side of `rivals`
  ([docs/API.md](docs/API.md)); sources may send `CarSnap.cur_sectors` and
  `extra["lap_invalid"]` ([docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)); the new
  module `sectors.py` keeps the session's best sectors.

- **A British neural voice for the engineer: Piper, en_GB-vctk-medium.** VCTK
  speaker p254 (Surrey male) at speed 0.85 by default; p226, p232 and p228 and
  the speeds 0.75, 0.85 and 1.0 are on the main page's new Voice panel, with the
  Windows voice. The panel shows as soon as the app starts, also while it is
  waiting for a game, so the voice can be picked and tested before driving.
  The choice is kept in `settings.json` next to the logs folder;
  `--voice-engine auto|piper|windows`, `--voice-speaker pNNN` and `--voice-speed
  0.6-1.3` win over it. The voice runs in its own helper program
  (`voice\RaceEngineerVoice.exe` in the zip; from source `.venv-voice` and
  `voices\`, made by `python tools/setup_voice.py`), so the app itself stays
  standard-library only. If the helper is missing, still loading, stops or
  cannot say a line, that line is said by the Windows voice and the Voice panel
  says why. The note goes as soon as Piper is ready and the Windows voice has
  finished its lines. The helper is restarted at most once a minute. A helper that takes
  lines but stops saying them is caught too (5 s with nothing started or ended,
  after the line being said should have ended). Only one voice talks at a time:
  while the Windows voice still has lines, new ones wait behind them, and it
  waits while the helper finishes its own, so the calls keep their order.
- **Urgent calls cut in.** Pit calls are urgent, gap and sector calls are not.
  An urgent call cuts off a gap or sector line being said and drops the waiting
  ones, but never cuts off another urgent call; a gap or sector line more than
  8 s old when its turn comes is dropped. This replaces the known limit that an
  urgent call could start up to about 3 s late behind a gap or sector line.
- Figures are said in words, British style: "Fuel ratio nought point nine
  five.", "Rejoin P fourteen.", "Fastest sector two, thirty-one point four two."
  (the screens keep the figures). Trailing noughts are not said ("Gap behind
  8.0 seconds." is "Gap behind eight seconds.", "1.20" "one point two").
- `RACE_ENGINEER_VOICE_DRYRUN=<folder>`: nothing is played; every line either
  voice would say is written to that folder as a WAV file (for testing).
- The zip carries `THIRD-PARTY-NOTICES.txt` and `licences\` (in `-NoVoice`
  builds too): VCTK and Hi-Fi TTS (CC BY 4.0), the voice's MODEL_CARD,
  sherpa-onnx 1.13.8 (Apache-2.0) and the parts built into it (OpenFst,
  kaldifst, kaldi-decoder, kaldi-native-fbank with KISS FFT,
  simple-sentencepiece, Eigen, piper-phonemize with uni-algo, nlohmann/json,
  hclust-cpp, pybind11), espeak-ng (GPL-3.0 or later) with the Unicode data
  notice for its Unicode tables (`licences\espeak-ng-Unicode-data.txt`), ONNX
  Runtime 1.28.2 (MIT) with its own `licences\onnxruntime-ThirdPartyNotices.txt`,
  and Python's own licence from the Python that built it. Each MIT or BSD part's
  licence is in `licences\MIT-and-BSD-components.txt` in its own words, as its
  project publishes it at the version built in. Every credit was checked
  against the part's own files at that version.
- The GPL section of `THIRD-PARTY-NOTICES.txt` gives directions to the voice
  program's full source: this project at the tag matching `version.txt` (for
  example `v0.4.0`) and the release page's source archive, sherpa-onnx at
  `v1.13.8`, the exact espeak-ng commit, and the espeak-ng data archive with its
  SHA-256. ONNX Runtime 1.28.2, Python 3.13.17 and PyInstaller 6.22.3 are named
  at their versions. The notices' header says `RaceEngineer.exe` carries Python
  and PyInstaller, and none of the voice parts.
- The page's choice is saved field by field: only what was picked on the page
  is written to `settings.json`, so an engine given on the command line is not
  kept as if it had been picked.
- `tools/setup_voice.py` installs exact versions (sherpa-onnx 1.13.8, onnx
  1.23.2 and its packages) and checks every download's SHA-256; `build.ps1`
  checks that the voice program it packs runs sherpa-onnx 1.13.8.
- User manual: "Choosing the engineer's voice" (the picker, the speed, when the
  Windows voice takes over, how figures are said), "A robot voice instead of
  the British one" in Troubleshooting, and Credits.
- For developers: `voice.py` (wording, the queue, both voices), `voice_helper.py`
  (the helper), `tools/setup_voice.py` and `tools/voice_convert.py`;
  `PitCalls.update` returns `Call` strings with an `urgent` flag (`Speaker`
  moved to `voice.py`, and can still be imported from `pitcalls`);
  `POST /api/voice` takes `engine`, `speaker` and `speed`, and `voice` in
  `/api/state` gains `engine`, `speaker`, `speed`, `engines`, `helper`,
  `fallback` and `piper_problem` ([docs/API.md](docs/API.md#post-apivoice)).

### Changed

- The packaged zip is about 90 MB (the voice is 73 MB of it); build with
  `packaging\build.ps1 -NoVoice` for the Windows voice only (about 8.5 MB).
- The Windows voice now speaks with `SpeakAsync`, so a pit call can cut off a
  gap or sector line, and it follows the speed (Rate 1 at 0.85, as before; 0 at
  0.75; 2 at 1.0).
- `POST /api/voice` is strict and all or nothing: an unknown field, a value of
  the wrong kind (null, a list, an object, NaN or Infinity included) or an
  empty body gets 400 and changes nothing. Before, an empty body answered the
  status.
- The pit screen's "Last call:" and `voice.last` can now be a gap or sector
  line as well as a pit call.
- With the voice on in the demo race at its normal 20 times speed, the gap and
  sector calls fall behind the screen (a lap lasts seconds). Use `--speed 1`, or
  switch them off.
- The tester's READ ME lists `--gap-calls` and `--sector-calls`, and its "New
  in this version" lists only what is new since 0.3.0.

### Fixed

- iRacing: when the lap count went up a moment before the lap distance wrapped
  past the line, a reading still just short of the line was taken as the car
  having passed both split points, and the next lap went untimed. The car is now
  held at the start of the new lap until the distance wraps.

## [0.3.0] - 2026-12-12

### Added

- **Driver swaps in team races.** The team comes from Le Mans Ultimate's pit
  menu (its DRIVER item), else from `--drivers "Test Driver,Test Driver 2"`; with
  one driver nothing changes. The race's rules are options, because the games do
  not give them: `--max-stint-min`, `--min-drive-min` and `--share` (equal by
  default). Every plan marks which stops are swaps: no stint over the maximum
  (a stop comes earlier if it must), every driver at least the minimum, the
  driving shared as asked, and each swap where it is hidden under the refuelling,
  at a full fill and with new tyres when the plan changes them. A swap is
  assumed to take 20 s alongside the refuelling (not checked live; the game's own
  swap time is used when its pit estimate gives one), and any part not hidden is
  added to the stop. The plan cards list "Lap 44: swap to Test Driver 2"; a
  Drivers table shows each driver's time driven, planned and fair share; the pit
  screen shows "DRIVER CHANGE"; "Box this lap." is followed by "Driver change.";
  both screens say when the pit menu's DRIVER does not match the plan. The
  simulator gains a `team` option (off by default). Simulated only so far.
  Details in [docs/STRATEGY.md](docs/STRATEGY.md#driver-swaps-team-races).

- **Undercut.** The app measures tyre fade (how much slower each lap gets on the
  same tyres, with the fuel effect taken out, from 5 clean laps on the set, with
  a "±"), the cost of the cold out-lap when a stop shows it, and when the class
  cars around you are due in (from their own stints, else yours). When boxing 1
  to 3 laps before the car ahead is due would gain more than the gap at their
  stop plus 1 s (even at the low end of the fade's ±), and the earlier stop
  still reaches the finish, it offers plan U:
  "Undercut #44: box lap 16, 2 laps before they're due. Gain about 1.8 s. Out P6,
  ahead of #44 after their stop." Otherwise it says why not ("No undercut: tyres
  not changed.", "Need 5 clean laps on this set (3 so far)."). When the car behind
  could undercut you, it shows "Undercut risk: #12 could get ahead by boxing lap
  17. Cover it: box lap 17." with plan D to cover it. U and D are plans to lock
  (the main screen's cards, the pit screen's buttons, `/api/select`), never the
  recommendation, and a locked one gets the normal box countdown with nothing
  else said. The simulator gains tyre fade, cold tyres, fuel weight, faster tyre
  wear and exact rival stops, all off by default. Simulated only so far. Details
  in [docs/STRATEGY.md](docs/STRATEGY.md#tyre-fade-and-the-undercut).

- **Where you come out after a stop.** Every stop of every plan, and of the
  locked plan, now says the place and class place you rejoin in, and the cars
  just ahead and behind with the gaps, worked out again on every update. The
  other cars are taken to stay out (so it is marked "est."), except a car in the
  pit lane now, which is counted with its stop. The main screen's plan cards show
  "out P14 (P5 in class) est." (only the overall place with one class), the pit
  screen shows "Out P14" in big type, and "Box this lap." ends with "Rejoin P14."
  ("Rejoin P5 in class." with more than one class), not repeated with "Box,
  box.". The simulator can send other cars into the pits (`rival_stops`) and make
  stops take exactly what the app's sums say (`exact_pits`), both off by default.
  Details in [docs/STRATEGY.md](docs/STRATEGY.md#where-you-come-out-after-a-stop).

- **Fuel ratio** for Le Mans Ultimate cars with virtual energy whose pit menu
  has no fuel item (the GT3): the game fills the tank to energy target x fuel
  ratio. The app reads the pit menu's fuel ratio and energy target from the
  game's web API (GET only, about every 5 s), measures litres per 1% of energy
  on clean laps, and works out the ratio each stint needs (the thirstiest recent
  lap, rounded up, with fuel for 0.15 lap more than the energy). Plans give each
  stop as "energy to 85% · ratio 0.95"; the main screen shows "Fuel ratio: set 0.90
  · needs 0.95" with a warning in words when it is too low; the box call says
  "Energy to 85 percent. Fuel ratio 0.95."; and "Fuel ratio too low. Set 0.95."
  is said once a stint, from three laps before the stop. Other cars are
  unchanged. Details in [docs/STRATEGY.md](docs/STRATEGY.md#the-fuel-ratio).

- **User manual** for drivers, `docs/USER-MANUAL.md`: installing, the first
  race, every screen and spoken call, how the plans work, every option,
  iRacing notes, troubleshooting and known limits. The README points to it
  first, and the tester's "READ ME.txt" points to it on GitHub.
- MIT licence (`LICENSE`). The tester zip carries it as `LICENSE.txt`.
- **iRacing reader** (`--source iracing`). Reads iRacing's shared memory
  read-only, from the public SDK layout, and refuses to run on a layout it does
  not know. **Not yet checked in the real sim**: iRacing was not available, so it
  is tested against a stand-in that writes the SDK layout, including a whole
  simulated race read back through it. Details in
  [docs/IRACING.md](docs/IRACING.md).
  - iRacing measures tyre wear in the pits only, so with iRacing the app shows
    the last measured tread and never a wear rate: no tyre warnings, and no tyre
    words in the box call.
  - iRacing has no virtual energy: fuel alone decides the stops.
  - The map is recorded from one clean lap of your own car and saved as
    `tracks/iracing-<track>.json`, apart from Le Mans Ultimate's maps. Other cars
    are drawn on it by how far round the lap they are.
  - Your own sector times are timed by the app; other cars have none.
  - The pace car and spectators are left out; replays show "Replay playing.
    Waiting for live driving."
  - `python -m race_engineer.iracing_source` prints the raw sim values next to
    what the app makes of them.
- `--source auto`: uses whichever game is running, Le Mans Ultimate or iRacing,
  and switches when that game goes. The packaged app now starts with it.
- Page colours for iRacing's GTP, GT3, GT4 and TCR classes.
- `docs/IRACING.md`: how the iRacing reader works and the list to check in the
  real sim.

### Changed

- The packaged app's default source is now `auto` instead of `lmu`. Spoken
  calls are on by default for `iracing` and `auto`, as for `lmu`.
- The Claude link's instructions no longer name Le Mans Ultimate.
- Where you come out: a car on track that is due in before then (from its
  stints) is now taken to stop at the end of that lap. In simulated races where
  every car stops within a lap of you, the place said a lap before the stop was
  1.3 places out on average (was 3.5).
- The pit screen shows a fuel-ratio stop as "Energy to 85% · ratio 0.95", as the
  main screen and the voice say it.

### Fixed

- Where you come out: a car that stood too long in its box was counted as if
  its stop had been the usual length again once it drove off, so the place
  jumped back while it drove out.
- Undercut: the gap at the rival's stop now follows each car's pace from its
  recent laps. A much quicker car ahead was offered as an undercut that could
  not work (it pulls away), and a slower one can now say "No undercut needed".
- Fuel ratio: when the top of the menu is too low for the fuel a stint needs,
  the plans raise the energy target instead of stopping every few laps for a
  splash, and the screen says the top ratio is too low (it said the ratio
  "fills the tank").
- Team races: stops are spaced evenly when every stop as late as possible would
  leave a driver short of the minimum or of their share; any shortfall of the
  minimum is said (under 30 s was not).
- The simulator's team car now stops and swaps as the recommended plan says
  when nothing is locked (it stopped every lap and never swapped).
- Pit screen: the big call box shrinks to fit its lines on a short screen, so
  nothing spills over the gauges; every warning is shown, not just the first;
  the plan buttons are no longer rebuilt every update (a tap could be lost).
- Main screen: panels no longer overlap on a short window; a column scrolls.
- Le Mans Ultimate web API answers that start with a byte order mark are read.
- Where you come out: a car under half a second away is shown as "alongside #N"
  rather than "0.0 s behind" (a car stopping on the same lap comes out level).
- Undercut: an early stop that would lose time says "loses about 1.7 s" rather
  than "gains about -1.7 s".

## [0.2.0] - 2026-12-11

The first version that follows the real game. Set up on the sim PC, checked in
solo practice at Watkins Glen and in one 45-minute race (30 GT3 cars, 24 laps, no
pit stops), and fixed from what that race showed.

### Added

- **Le Mans Ultimate reader** (`--source lmu`). Reads the game's own shared memory
  (`LMU_Data`) read-only, using the layout in the SDK headers the game ships. It
  never writes to the game and never takes its lock. It refuses to run if the
  memory is smaller than the layout expects (a sign that a game update changed
  it).
- Plain waiting messages until there is data: waiting for the game, for a
  session, or for telemetry from your car. Fresh fuel, tyre and lap records
  whenever the track, session or car changes.
- Track maps recorded from the cars' positions as they go round, saved in
  `tracks/` and reused next time. Real sector boundaries are learned the same
  way. `--tracks` sets the folder.
- Extras from the game's local web API (port 6397), GET requests only: new tyres
  left in the allocation, the game's own refuelling, energy and tyre-change
  rates, and how long the stop set in the pit menu would take. Falls back to
  `--tyre-sets` and assumed pit times when it does not answer. `--no-web-api`
  turns it off.
- Car numbers taken from the entry name, which is the number on the car.
- A tyre the game reports with no tread left is shown as failed, with a spoken
  call to pit.
- `python -m race_engineer.lmu_source` prints the raw game values next to what the
  app makes of them.
- **Pit screen** (`/pit`): one big instruction for driving, laps left on fuel,
  energy and tyres, and large buttons to lock a plan.
- **Spoken pit calls** through Windows' own voice on the PC running the app:
  "Box in 3 laps.", "Box next lap.", "Box this lap." with what to take, "Box, box.
  Box this lap." three-quarters of the way round the in-lap, "Box now. Not enough
  fuel to complete another lap." when the car cannot do another lap (a plan
  locked or not), and tyre warnings. `--voice on|off`; a voice switch and "Test
  voice" button on the pit screen.
- "Data stopped: <error>" on both pages when the app's loop hits an error. The
  last good state stays on screen, the state carries an `error` key, and the
  console prints each different error once.
- Lap shape: how much of the lap time each part of the lap takes, learned as you
  drive. Gaps and race length use it.
- Start-up message prints the address other PCs should use, and the main page
  shows it (`/api/info`).
- Options `--tracks`, `--no-web-api`, `--voice`, `--no-lan` and `--version`.
- A version number in the code (`__version__` in `race_engineer/__init__.py`),
  shown at start-up and by `--version`.
- **Packaged build for testers**: `packaging/build.ps1` makes
  `dist/RaceEngineer-<version>.zip` (about 8 MB) with PyInstaller. Double-click
  `RaceEngineer.exe` to follow the live game with `--lan` on; logs and track maps
  are kept next to the exe; the window stays open on an error; a demo `.bat`
  and a "READ ME.txt" for testers are included. See
  [docs/PACKAGING.md](docs/PACKAGING.md).

### Changed

- Speeds are shown in mph.
- The recommended plan is no longer simply the lowest estimated time cost.
  Plans within 10 seconds of the cheapest count as a tie and the one that stops
  latest wins; "Pit now" is not recommended while waiting a lap would cost next
  to nothing; a plan that runs a set of tyres until it fails is not recommended
  if another plan avoids it.
- Plans now keep 0.15 of a lap of fuel and energy in hand when they choose the
  stop lap, because burn varies by about 2% from lap to lap. A stop can come a
  lap earlier than before.
- The most stops a plan may have now grows with the race (12, or the laps to
  the finish plus 2 if that is more), so a 24-hour race gets plans.
- Gaps to the cars ahead and behind now use each car's own pace and the lap
  shape, instead of distance and your own lap time. The cars named ahead and
  behind are worked out live, not once a lap. An unknown gap shows as a dash.
- Race length now uses a time-true lap shape, the class's best lap before your
  own, and the leader's position, and holds its answer instead of flipping.
- A second copy started on the same port now stops with a plain message ("Is the
  race engineer already running?") instead of sharing the port. On Windows the
  port is now taken exclusively.
- The Claude link reports "not included in this build" in the packaged app, and
  the build leaves it out by name (`--exclude-module anthropic`).

### Fixed

All found in the 11 December race and covered by `tests/test_race_replay.py`,
which replays it. Not yet seen in a second real race.

- The opening lap (formation running plus a crash) was counted in fuel and wear
  rates: range read up to 5.6 laps short for six laps, and rear-right wear read
  7.7% a lap against a real 0.55%. The opening lap, laps under a full-course
  yellow and laps with pit time no longer count, a single freak lap cannot move
  a rate, and tyre wear needs two whole laps.
- Race length was 4 laps short on lap 2 and flipped between 24 and 25 laps four
  times in the last minute.
- Gaps were up to 10 s out, and the leader gap read 0.0 on lap 1.
- After the flag the app showed "lap 25" and then a full tank. It now freezes at
  the line and shows "Finished: 24 laps".
- Your own spin was listed as an incident.

Also fixed before release, found by checking the code and by tests, not in a
race:

- "Box now" was only called for a locked plan. Now, with no plan locked and not
  enough fuel or energy to reach the line again, the voice says "Box now. Not
  enough fuel to complete another lap." ("energy" when that runs out first),
  and both screens show "BOX NOW".
- "BOX NOW" no longer has "then to the finish" under it, and the main page's
  headline says what the pit screen's big call says, in the same order (a
  failed tyre first, then "BOX NOW").
- The pit screen's "Save fuel" instruction no longer disappears once you are on
  the target: the plan still needs the saving.
- The fuel sums no longer crash when there is an energy rate but no fuel rate
  yet.
- No tyre warning when the race ends before the tyre reaches the wear limit. A
  failed tyre is still called at once.
- The spoken litres round as the pit screen shows them (halves up): "Fuel, 3
  litres." for 2.5 L, "Fuel, 1 litre." for one, and "No fuel." when it rounds to
  nothing. The pit screen and the main screen say "No fuel" then too.
- "Last call:" on the pit screen is cleared when a new session starts. The voice
  on/off setting is kept.
- A lap count that goes back within a session (a bad reading) no longer logs laps
  twice: the app keeps the highest count seen until the session changes.
- An error on the very first read no longer stops the app before the web server
  starts: it is shown as "Data stopped", and the app keeps trying.
- A reading without your car in it no longer stops the data: the last good
  state stays, with "Waiting for your car's data".
- A lap position that is not a number (NaN) is replaced by the car's last good
  one, so it never reaches the sums or the pages.

### Known issues

- The game's window froze twice on 11 December with the app attached. The cause
  is not established. A later 45-minute race ran cleanly with the app attached.
  See [docs/LE-MANS-ULTIMATE.md](docs/LE-MANS-ULTIMATE.md).
- No real pit stop has been seen yet. The 32 s pit-lane time is an assumption.
- The Claude link has never been run against the real API.
- Four design questions are still open: a cheaper "Pit now" can interrupt the
  countdown when no plan is locked; a countdown that is withdrawn is not
  cancelled aloud; gaps use the pace of the car behind, not the car ahead as
  the game does; gaps on lap 2 swing more than the game's. See
  [docs/STRATEGY.md](docs/STRATEGY.md#known-limits).

## [0.1.0] - before 2026-12-11

The first version, simulator only. It existed before the app was set up on the
sim PC on 2026-12-11; its exact date was not recorded. It had no version number
in the code: "0.1.0" is the name given to it afterwards.

### Added

- Built-in simulated multiclass race that stands in for the game, including cars
  that stop on track, at `--speed` times real time (20 by default) and
  `--race-minutes` long (120 by default).
- Web server on port 8765 (`--port`) and the full-screen page (`/`): track map
  with incident locations, fuel and virtual energy, tyre wear and sets left,
  timing.
- Fuel, energy and tyre-wear rate tracking.
- Plan A/B/C pit strategy with an estimated time cost for each. The plan with
  the lowest estimated time cost was recommended.
- Locking a plan, with a countdown banner that turns amber with "BOX THIS LAP"
  and shows fuel to add, energy target and tyres. "Unlock plan" clears it.
- Lap-by-lap logs in `logs/<track>/` (`--logs`).
- Review page (`/review`): every logged lap per track.
- Optional Claude link: with the `anthropic` package and Claude API credentials
  (an API key in `ANTHROPIC_API_KEY`, or a browser sign-in with Anthropic's
  `ant` tool), Claude picks between the calculated plans and explains why.
  Without it the app shows the calculated recommendation. `--no-claude`
  switches it off. Never run against the real API.
- `--lan` for opening the pages from another device, and `--tyre-sets` (4 by
  default, 0 = unlimited).
- `--source lmu`, but the game reader was only a placeholder.
- 23 automated tests (unittest).

[Unreleased]: https://github.com/yiddifliddo/race-pitwall/compare/v0.7.7...HEAD
[0.7.7]: https://github.com/yiddifliddo/race-pitwall/compare/v0.7.6...v0.7.7
[0.7.6]: https://github.com/yiddifliddo/race-pitwall/compare/v0.7.5...v0.7.6
[0.7.5]: https://github.com/yiddifliddo/race-pitwall/compare/v0.7.4...v0.7.5
[0.7.4]: https://github.com/yiddifliddo/race-pitwall/compare/v0.7.3...v0.7.4
[0.7.3]: https://github.com/yiddifliddo/race-pitwall/compare/v0.7.2...v0.7.3
[0.7.2]: https://github.com/yiddifliddo/race-pitwall/compare/v0.7.1...v0.7.2
[0.7.1]: https://github.com/yiddifliddo/race-pitwall/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/yiddifliddo/race-pitwall/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/yiddifliddo/race-pitwall/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/yiddifliddo/race-pitwall/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/yiddifliddo/race-pitwall/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/yiddifliddo/race-pitwall/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/yiddifliddo/race-pitwall/releases/tag/v0.2.0
