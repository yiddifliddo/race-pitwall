# Race engineer for Le Mans Ultimate and iRacing, adapted from real world race modeling

A second screen for the sim racing games Le Mans Ultimate (LMU) and iRacing. It
runs on the PC that runs the game, reads the game's live data, and serves web
pages you can open
on a tablet, a spare monitor or another PC: fuel and virtual energy per lap, tyre
wear, the weather and when to box for wets or slicks, Plan A/B/C pit strategy
with a countdown to the stop, timing and gaps, a
track map with stopped cars marked, and a lap-by-lap review afterwards. It also
says the pit calls out loud in a natural British voice that runs on the PC
("Box next lap.", "Box this lap."). Nothing is
installed on the tablet or other PC; it only opens a web page. All the strategy
is worked out on your PC. You do not need a Claude account or API key; the
optional Claude link only adds a written opinion on which plan to pick,
Claude's call for Ask Bernie (the app still does the sums), and Bernie's checks of your race plan
(before the race and in the rain).

Le Mans Ultimate support has been checked in the real game. **iRacing support is
a beta and has not been checked in the real sim yet**: it was built from the
public iRacing SDK and tested against a stand-in (see [Status](#status)).

**Drivers: start with the [user manual](docs/USER-MANUAL.md).** It covers
installing, your first race, every screen and spoken call, how the plans work
and troubleshooting, in plain words. This README is the project overview.

## Contents

- [Features](#features)
- [Status](#status)
- [Quick start for testers](#quick-start-for-testers)
- [Run from source](#run-from-source)
- [Using it](#using-it)
- [Icons and what they do](#icons-and-what-they-do)
- [Options](#options)
- [Privacy and safety](#privacy-and-safety)
- [Known issues](#known-issues)
- [Documentation](#documentation)
- [Roadmap](#roadmap)
- [License](#license)

## Features

- **Two games:** Le Mans Ultimate and iRacing (beta: not yet checked in the
  real sim). `--source auto` (the packaged default) uses whichever one is
  running.
- **Fuel and virtual energy:** use per lap, laps left on each, and which one runs
  out first. (iRacing has no virtual energy: fuel only.)
- **Tyres:** wear per lap for each tyre, laps left before the wear limit, new
  sets left, and a warning for a tyre that has failed (no tread left). Le Mans
  Ultimate: a puncture is called at once, corner by corner, from the game's flat
  flag and the tyre pressures, and the stop is planned for it. iRacing
  measures wear and tyre temperatures only in the pit stall, so with iRacing
  the app shows the last measured tread but no wear rate and no tyre warnings,
  never takes an old temperature for a live one, and gives the tyres as a short
  summary after each stop, as CrewChief does ("Tyres at the stop: front right
  70, rear left 78 percent left. Temperatures all in the window."; on an oval
  the fronts, and never a cold tyre). Tyres changed at a stop show 100% left at
  once and the set is counted then (inferred from the pit menu's tyre ticks
  clearing in the stall, as CrewChief does it); a garage visit resets them to
  new. Not yet seen live.
- **Pit limiter:** "Limiter." as you come into the pit lane with the limiter
  off, and "Limiter off." 2 seconds after the pit exit if it is still on (the
  idea from CrewChief), at most once every 30 seconds each, only while you are
  driving. Main shows "Limiter on" or "LIMITER OFF" while you are in the pit
  lane. Le Mans Ultimate and iRacing (not on ovals); the app only reads it.
- **Local yellows ahead:** Le Mans Ultimate has local yellows only (no safety
  car, no working full-course yellow). When the sector you are in or the next
  one goes yellow, Bernie says it once, "Yellow in sector two." (the idea from
  CrewChief): at most once a lap for each sector, never in the pit lane, and
  nothing when it clears. News only: a yellow never makes a stop cheap and
  never brings a box call. iRacing gives no place for a local yellow, so
  there a car off the track and crawling 400 to 1000 m ahead is the yellow
  ahead: "Yellow in sector two, car off the track." (the idea from
  CrewChief), once for each off; never on an oval, under a caution or in Lone
  Qualify. Not yet seen live.
- **Stopped or slow car ahead:** as you come up to a car on the road ahead
  (within 400 m, about 8 seconds before you reach it) that has stopped or is
  much slower than the speed you normally do at that spot, Bernie says it
  once: "Stopped car ahead, on the left.", "Slow car ahead, off track on the
  right." Le Mans Ultimate gives the side; iRacing only says off the track
  ("Stopped car ahead, off track."). "Slow" is judged against your own laps
  at that spot, never your speed now. Never for a car in the pits, never
  with you in the pits, never in iRacing's Lone Qualify. Not yet seen live.
- **Brake temperatures:** Le Mans Ultimate only (iRacing gives none). Main's
  tyre panel shows the four brakes, and Bernie warns at the line when a brake
  was cooking over the lap (from 1000 C for LMGT3, 1200 C for GTE, LMP2, LMP3
  and Hypercar: CrewChief's lines) or stone cold at speed all lap (under
  150 C): "Front brakes very hot, peak 1050, 1080." From the third lap, once
  a lap at most, never in the pit lane.
- **Replays and the monitor:** only laps you drive live count. While Le Mans
  Ultimate plays a replay the app pauses ("Replay playing" on Main), so a
  replay never feeds the fuel, tyres, lap times, practice data or the map. At
  the monitor or in the garage screen no lap counts and no driving call is
  made, while the garage's calls, the pit menu, the plan and the brief go on.
  Laps the AI drives in your car do not count either (the idea from
  CrewChief). iRacing's replays are paused the same way. With iRacing,
  watching the race live from outside the car or a team-mate's stint keeps
  the standings going but counts nothing from your car (the fuel shown stays
  at your own last figure, never an empty tank) and says nothing, in the pits
  too; Main shows "Replay playing" or "Team-mate driving". Not yet seen live.
- **iRacing's Lone Qualify:** the other cars are on their own track, so
  Bernie says nothing about any of them (no traffic, slower class, blue flag,
  "Clear.", stopped car or incident), and the standings keep them with their
  places and best laps, as they keep a car that has sat in the garage since
  before the app started (the idea from CrewChief). Not yet seen live.
- **iRacing's grid, finish and white flag:** on the grid and through the pace
  laps the places are the qualifying order (iRacing's qualifying results,
  your class place too) until the leader starts lap 1. In practice and
  qualifying the lap you are on when the clock runs out still counts, so
  Bernie keeps calling it until you finish it (or pit). In a timed race the
  app allows for iRacing's white-flag rule, which can add a lap after the
  clock: the laps left and the fuel to the end include that lap until the
  white flag is out, and a clock iRacing sets going again at the white flag
  adds nothing. The ideas come from CrewChief. Not yet seen live.
- **iRacing's small quirks:** a driver who takes over a car slot another
  left starts with a clean record (outside a team race), every car of one
  iRacing class shows one class even when iRacing leaves the name empty, the
  odd wild speed iRacing sends is ignored, and with more than 64 cars Main
  says plainly if your car is past what iRacing sends, with the `app.ini`
  setting that fixes it (`irsdkLogAllCar=1`). The ideas come from CrewChief.
  Not yet seen live.
- **Laps the game does not count (Le Mans Ultimate):** a lap the game takes
  away (track limits, a cut) sets no lap time, pace, best lap, sector best,
  practice data or car book figure, for your car or any other car (the game's
  count-lap flag, beside your lap-invalid flag; the idea from CrewChief). Its
  time stays on the timing table, and the live fuel and tyre wear figures
  still count it. Not yet seen live.
- **Laps off the track (iRacing):** iRacing gives no flag for a lap that does
  not count, so a lap on which a car leaves the track (iRacing's own track
  surface reading: your car's `PlayerTrackSurface`, the others'
  `CarIdxTrackSurface`) is left out of pace the same way: no lap time, best
  lap, average, sector best, practice data or car book figure. Your own lap
  with a 1x (iRacing's incident point for four wheels off) is left out the
  same way, never on the out-lap or before the green (the idea from
  CrewChief). iRacing itself still counts it in a race; a cut that stays on
  the track with no 1x counts. Not yet seen live.
- **Weather and tyres:** rain, track wetness and its trend (getting wetter,
  drying), track and air temperature and wind in mph, from both games; which
  kind of tyre every car is on (slicks, inters, wets); and the lap-time
  crossover: "Box for wets" when your class's lap times on wets beat slicks by
  more than the extra stop costs, and back to the dry tyres on a drying track,
  named by your car's dry compound ("Box for Mediums"; "slicks" only when the
  game gives no name). Tyres that will not last to the next stop or the flag at
  the wear they have measured get the plan changed so they do. The calls
  react to what is happening; Le Mans Ultimate's own forecast only marks the
  plans' stints that may need wets ("Forecast rain 40% from lap 18") and gives
  Bernie's race brief one line ("Rain 40 percent forecast at half distance.").
  Simulated only so far. New in 0.6.0.
- **Spins, contact and damage:** after your own spin, contact or a lock-up
  that takes a lump of tread, the app measures what each tyre lost and
  re-measures the wear rate from the laps after it (the lump never counts as
  wear). The damage repair goes onto the next stop in every plan: the game's
  figure, or about 11 s per damage point when the game gives none (or what
  your repaired stops in that class took). In iRacing nothing is added when
  the pit menu is set not to repair; in Le Mans Ultimate the dents are still
  counted when the menu reads "Do Not Repair", because in the one race seen
  with damage the app read no repair and the stop stood 33 s longer. When the
  hit changes the plans, Claude is asked to re-check them at once. In Le Mans
  Ultimate, damage that goes up with nothing hit (the game records no impact
  and no tyre loses tread) is called "Body damage", not contact: at Barcelona
  on 18 December 2026 a dent appeared just after a pit stop with nothing
  touched. Its repair still goes onto the next stop. A lost wheel or lost
  bodywork (Le Mans Ultimate's flags for a part off the car; the idea from
  CrewChief) is major damage: Bernie says "You've lost the front left wheel.
  Box." or "Bodywork off: heavy damage. Box this lap." once, at once, and the
  stop is planned for this lap with the repair. In a Le Mans Ultimate race
  the app then measures what the damage costs: the next 2 clean laps against
  your pace before it, and Bernie says once whether the repair pays over the
  laps after the next stop ("Damage costs 0.8 a lap. 20 laps after the stop:
  repair at the stop." or "... not worth repairing."); the plans follow it,
  with "Repair the damage." or "No repair." in the box calls. The Pit screen
  shows the cost, and the car's condition from the game's Repair and Refuel
  screen (aero, suspension and brakes per corner) as the game's own figures,
  scale not known. Not yet seen live. iRacing
  measures tread only in the pit stall, so there a hit is seen only from your
  incident points (your speed tells a spin), its repair time goes on the stop,
  and no tyre loss is claimed. Seen live once in Le Mans Ultimate (Barcelona,
  16 December 2026, LMGT3: a spin, two contacts and a stop that repaired the
  car); simulated only in iRacing (`--demo-spin 12`). New in 0.6.0.
- **The hit on the radio and the screens:** one call once it has settled
  ("Spin. Front left lost 8 percent, now 61. ... Repair adds about 25 seconds.
  Plans re-estimated, Claude is checking them."; "about" when the repair time
  is the app's guess: the demo race gives the game's own figure, "Repair adds
  15 seconds."), then "Plans re-checked after the spin. Plan B recommended."
  when Claude answers. It starts "Spin.", "Contact.", "Tyres took a hit." or,
  for damage with nothing hit, "Body damage, 1 point." Both screens show the
  tyres it hit and the repair time; the review page notes it on its lap.
- **Pit plans:** up to three plans (A, B, C) worked out from your real numbers,
  each with its stop laps, fuel to add, energy target, tyres and an estimated
  time cost. One is marked as recommended.
- **Locked plan with a countdown:** tap a plan to lock it in. The app re-works it
  every update and counts down to the stop.
- **Race plan** (simulated only so far): a plan saved in the start window's
  Race Day Brief, picked on the main screen with **Execute Race Plan** (the
  button is there only when there is a saved plan to pick). The
  engineer follows it in the race ("Race plan: ELMS Super 60 Spa. First stop
  lap 30."), and places it again if the race drifts away from it ("Plan
  changed. Box lap 16."). Every plan has room for the race to run up to 2
  laps longer. Locking a plan of your own pauses it; rain still gets "Box for
  wets". In practice, qualifying and warm-up the **RACE BRIEF** card on Main
  draws it as one line from lap 1 to the flag, each stop with its "if wet"
  fill in teal, and Bernie says the brief: the start load and each stop's
  fuel in the game's order, its wear and its tyres, ending "If it rains, the
  first wet stop is about 55 percent.", with a reminder at 5 and 2 minutes
  left ("Load your race set-up. Race fuel: ..."). In the rain the plan is kept and worked again as the weather
  changes: wets (or Mediums) at the plan's own next stop when that pays ("Wets
  at the next stop."), taken back if the lap times turn back ("No wets after
  all. Box lap 12. Keep These Tyres."), "You're still on Mediums." if the pit
  menu was not changed, and a stop dropped when slower wet laps no longer need
  it. With a Claude key, Bernie also re-checks the plan while it is wet.
- **Practice data run** (simulated only so far): one button, one practice
  session of 60 to 90 minutes with one pit stop. Bernie says what to set in
  the garage in the game's own order (virtual energy and laps, fuel ratio,
  litres carried), calls the stop, and says what was measured. It measures
  the figures the race plan uses for that car at that track, above all the
  fuel ratio, which the game never works out and starts conservative. The
  figures are kept per car model in a car book, and the Race Day Brief plans
  on them. The tyre wear is kept for each corner, with the names of the
  car's tyres, so the Race Day Brief can plan which tyres to change at
  each stop (all four, a pair, one tyre or none).
- **Race Day Brief**: the **Race Day Brief** button in the start window,
  beside Start and Restart, plans a race before you start the race engineer,
  in four steps: your practice data, the race and its rules, Plan A, B and C
  drawn as strategy lines, then change, name and save the plan. The race to
  plan for comes from Le Mans Ultimate's online calendar (lmuportal.com, read only when you press
  Refresh and never while a game runs; the last copy works offline) or from
  **Offline / private race** for any other race, iRacing included. Each
  calendar race has a Race info link to its lmuschedule.com page, where ▶ on
  the race shows its tyre details. Plans are saved under your own names, as
  many as you like, each with its race rules and where each came from. Pick
  one on the main screen with **Execute Race Plan**.
- **Track Guide Mode** (Le Mans Ultimate only for now; not yet tried in the
  real game): pick **Track guide** in the start window's **Mode** and Bernie
  talks you round the circuit instead of engineering a race. Alone on track
  in practice or on a test day, after an out-lap and 3 warm-up laps, she says
  a short tip before each corner ("TGR Corner. Brake hard, trail the brakes
  to the apex.") and nothing else, and Main and the Pit screen show only the
  track guide. See [Track Guide Mode](#track-guide-mode).
- **Fuel ratio** (Le Mans Ultimate cars with virtual energy and no fuel item in
  the pit menu, such as the GT3): reads the pit menu's ratio and energy target,
  works out the ratio each stint needs from your own laps, and warns when the
  menu is set too low ("Fuel ratio: set 0.90 · needs 0.95").
- **Where you come out:** every stop on every plan gives your place after it,
  "out P14 (P5 in class) est.", and the cars just ahead and behind. An
  estimate: it counts cars in the pits or due in, and takes the rest to stay
  out. While the pit lane time at a track is only assumed, the place comes as
  a range or with "about" ("Rejoin about P7.", "Out P9 to P12.").
- **Undercut:** measures tyre fade from your laps and when the cars around you
  are due in (from their own stops, their class's, or earlier races at the
  track; never from your plan), and offers plan U when boxing early would get
  you ahead of the car in front, or plan D to cover a car behind (also the
  moment one boxes). Offers to lock, never the recommendation. A locked one is
  checked again all the time and called off when it no longer holds.
- **Driver swaps in team races:** marks which stops are swaps, keeps to the
  race's maximum stint and minimum drive time (`--max-stint-min`,
  `--min-drive-min`), shares the driving, and shows each driver's time.
- **Pit screen for driving** (`/pit`): one big instruction you can read at a
  glance, with large buttons to lock a plan. The gauges' figures size
  themselves to their boxes, so it reads on a short screen too (a 1080p
  projector at 200% Windows scaling). In a race it also shows the pit stops
  of the class cars just ahead and behind, a line each: in the pits now or
  boxed this lap, how many stops, and the lap the next one is due ("BEHIND
  #51 · BOXED THIS LAP · 2 stops · due lap 15").
- **The main screen on one screen:** held on its side, the main screen never
  scrolls. A big window shows everything at once; a smaller one (a projector
  or TV at 200% scaling, a small tablet) shows a window at a time at a size
  you can read, with a big arrow at each edge to turn to the next. The
  **Screen** chip in the top bar chooses: **Auto**, **All on one screen** or
  **Windows** (see [The pages](#the-pages)).
- **Touch tabs on every screen:** a bar of four big tabs at the top (Main, Pit,
  Stops, Review), one tap each, at least 64 px tall, usable while driving. On
  the other screens the Pit tab carries the pit call: amber "BOX" to box this
  lap or next, red "BOX NOW" to box now.
- **The chequered flag:** when your own car finishes a race, Main and Pit play
  a 10 second chequered flag video full screen, muted, once. A tap closes it.
  Only in a race (not practice, qualifying or warm-up), not if you retired or
  were disqualified, and not on a screen opened more than 15 seconds after your
  finish.
- **Spoken pit calls** through the speakers or headset of the PC running the app,
  always with "box" wording, figures said the British way ("Fuel ratio nought
  point ninety-five.", "Rejoin P fourteen."). A pit call cuts in over a gap or
  sector line.
- **A British voice for the engineer:** Piper's neural voice en_GB-vctk-medium,
  run on the PC's own processor (no internet), speaker p254 (a Surrey male) at
  speed 0.85 by default. The start window (or the Setup page at `/setup`)
  picks one of four speakers or the Windows voice, and the
  speed, with a **Test voice** button. Only the voice picked
  speaks; if the Piper voice stops, it is started again and says the call then.
- **The game quieter while the engineer speaks** (Windows): as a call starts,
  Le Mans Ultimate or iRacing goes 30% quieter in the Windows volume mixer
  (the game's own volume only, on every output device; Discord, music and the
  engineer are not touched), and back to exactly your own volume: it starts
  coming back 0.6 s after the last call ends, over half a second. Calls close
  together keep it down, so it never pumps. Change the game's volume yourself during a call and yours is kept. Off,
  or 0 to 60%, in the start window or with `--duck-game` and `--duck-percent`.
  If the app stops part way through a call, the next start puts the volume
  back. New in 0.7.0.
- **Spoken gaps and fastest sectors** (both games and the simulator): in a race,
  once a lap, the gaps to the cars just ahead and behind in your class when more
  than 1 second ("Gap ahead 2.4 seconds. Gap behind 1.8 seconds."); in any
  session, each new best sector time of yours ("Fastest sector 2, 31.42.").
  Never in front of a pit call. `--gap-calls off` and `--sector-calls off` stop
  them. **Shift+G** ("Gaps now") says the gaps at once, from the figures of that
  moment, to a tenth: "Gap ahead 0.8 seconds, car 7. Gap behind 2.3 seconds."
  (in the pit lane, where you come out: "In the pits. Out P6."; in practice,
  qualifying and warm-up, by best lap: "Gap ahead 0.4 seconds on best lap, car
  7.").
- **Pace, sector times and consistency on a key** (worked out at the press from
  your clean laps, never old figures): **Shift+D** "Last lap 1:49.3. Last five
  average 1:49.8. Best 1:48.9. Car #12 ahead is 3 tenths a lap quicker this
  stint."; **Shift+X** "Last lap sector 1 31.4, 2 tenths off best. Sector 2
  38.1, best. Sector 3 39.8, 1 tenth off. Ideal lap 1:48.7."; **Shift+U** "Last
  five laps within 4 tenths. Sector 2 varies most, 3 tenths."
- **Where you come out after a stop**, worked out ten times a second and said at
  its moment: "Rejoin P7." one lap and half a lap before the pit entry, a call
  of its own said when the voice is free (so with the place of that moment),
  and "Out P14." from the pit box when it has moved 2 places or more from the
  one you heard. The time stood still is the game's own estimate with the
  repair (Le Mans Ultimate's "Repair Body (30s)"; with dents and the game saying
  0, the dents are counted), held through the stop so a figure counting down in
  the box does not make it look shorter, and the pit lane loss is measured from
  your clean stops at each track and kept with the track map (before your first
  stop there, from what the lane cost the other cars of your class). The review page shows each prediction against where the car
  came out. If the app is started, or a saved race resumed, with the car
  already standing in its box, the drive into the pits is not counted again:
  only the time still to stand and the pit lane after the box (at Barcelona
  on 18 December 2026 it was, and the app said "Out P26" for a car that came
  out P9).
- **Keys to lock a plan while driving, and the plans read out** (Windows):
  with the suggested keys, Shift+[, Shift+- and Shift+B lock Plan A, B or C,
  Shift+' the undercut and Ctrl+[ the cover, Alt+' unlocks, `Shift+\` reads
  the plans out, `Ctrl+\` says the last call again, `Alt+\` turns the voice on
  or off, Alt+8 gives the tyre report, Ctrl+' the temperatures, Shift+G the
  gaps, Shift+D the pace, Shift+X the sector times, Shift+U the
  consistency, Shift+8 the track limits and the backtick `` ` `` alone asks
  Bernie (see below), and the voice answers ("Plan B locked. Box lap 32."). They were
  tested free in Le Mans Ultimate, which ignores Shift, Ctrl and Alt (Shift+P
  is its pit request P), in Windows and with the overlays; they are not
  checked in iRacing, whose published keyboard template has Shift+[ as
  "increase driving view", so give Plan A another key there (see the user
  manual). Keys you saved are kept; the start window's **Suggested keys**
  button fills in the set. If you never saved keys (the download, or never
  changed them in the start window), Plan A, B and C move from Shift+A, B and
  C to Shift+[, Shift+- and Shift+B: re-record your Stream Deck **Hotkey**
  buttons, or keep the old keys by adding
  `{"keys": {"bind": {"plan_a": "Shift+A", "plan_b": "Shift+B", "plan_c": "Shift+C"}}}`
  to `settings.json`. A Stream Deck's **Hotkey** button can send them. The keys are watched,
  not taken: they still reach the game, and they only count while Le Mans
  Ultimate or iRacing is the window in front, so typing in another program
  changes nothing. In a race the voice reads the plans out 20 laps before the
  earliest stop, and again 10 laps before it while none is locked ("Plans
  ready. Plan A, run long: 2 stops, box lap 13. ... Plan A recommended. Which
  plan? Shift left bracket, minus or B."), before each stop; when they are
  ready later than that, once. `--plan-calls off` stops it, `--keys off` the keys.
- **Ask Bernie** (the backtick key `` ` `` pressed alone, a Stream Deck key or
  the big ASK BERNIE button on the pit page): the engineer says "We
  are checking." at once, works the whole race out again as if you box next
  lap, and says one plan: fuel or energy to take, which tyres, repair or not,
  the stop time (the pit lane, the stand and any repair), where you rejoin with
  the cars and gaps either side, whether another stop is needed and when, and
  how it compares with the plan in force (your race plan by its name: "8
  seconds quicker than your race plan, ELMS Super 60 Spa."). The tyres are
  always said in the stop's own words ("Front Mediums. Keep Rears.", "Just
  Front Left.") and never a tyre the car does not have: Claude's Inters on a
  GT3 are not used, the app's own plan is said instead. With a Claude key loaded, Claude
  makes the call from the whole race picture and the app does the sums: Claude
  chooses the fuel or energy, the tyres, the repair and the next stop's lap,
  and the stop time, where you rejoin (with its range, "Rejoin P6 to P8"), the
  cars and gaps either side and the comparison are the app's own sums for
  those choices, never figures of Claude's. Where Claude chooses what the app
  would, the app's figures are said as they are. Claude's own headline and
  short reason are checked against the app's figures for the plan: a sentence
  with a place, lap, car, litres, percent, seconds or tyres the plan does not
  have, or that says the opposite (quicker or slower, ahead or behind, box or
  stay out), is dropped and the rest kept; a headline that fails gives way to
  the app's own ("Box next lap. All New Mediums."). Spoken forms and rounding
  pass ("nought point eight one", "third", "2 seconds" for 2.4), and what was
  dropped is in the radio log. Without a key (or if Claude does not
  answer within 20 seconds, or cannot: "Checking isn't possible right now,
  here is my data.") the app's own plan is said, never both. If you go into
  the pit lane or the car takes new damage while Claude answers, its answer
  is dropped and the app's own plan is worked out again on the car as it is
  now (with the repair, if there is one), with nothing said about Claude.
  While the plan is worked out (at most those 20 seconds) the routine calls
  wait (the gaps, the lap time, the tyre reports, the pace), so the plan is
  said whole and never cuts one off; the
  traffic calls, flags, penalties, the box countdown and box calls, the pit
  limiter, punctures and damage still go at once. A call that waited is said
  after the plan if it is still true, and dropped if it is too old by then,
  never said late. Where you rejoin counts the cars due to
  stop around your stop, by their own stints, their class's, earlier races or,
  with nothing else, the stint lengths the pit book learnt at this track. Then "Press lock within 15 seconds to
  keep this plan.": press the key again, or **Lock this plan** with its
  countdown on the pages, and the pit calls follow it ("Box this lap" once you
  have crossed the line; a lock after the lap of the stop locks nothing: "That
  stop has gone by: ask again."), and with Claude's plan the pit screen and
  the main page show its corners, repair and stop time; let it run out and
  nothing changes. On by default: the start window's **Ask Bernie** tick or
  `--ask-bernie off` turn it off. The button says only
  what it is doing under its name ("checking…", "press again to lock"), no
  idle line; "✓ API" beside it on the pit screen when Claude will work the
  plan out. (It is not on the main page: the **Practice Session** button is
  there in its place.) The start window and the Setup page's Claude panel show "✓ Key
  loaded" (never the key itself).
- **Traffic calls:** a faster class closing from behind is called at 5, 3 and 1
  seconds ("Hypercar, 3 seconds."), slower classes you are catching once per
  group ("GT3s ahead, two cars, 3 seconds, they're fighting."), and the blue
  flag, shown on the pit screen too. In a race, a car of your own class a lap
  up coming to lap you, once, 4 to 0.6 seconds behind ("Class leader behind,
  car #7, 2 seconds. He's lapping you.", "Car #7 behind, a lap up, 2
  seconds. He's lapping you."), at most once per car every 4 minutes.
- **The engineer's radio:** over the line, the lap time with one of three in
  turn: against your lap before (and "best lap", or in a race "fastest lap in
  class" when no other car of your class has gone quicker), the gaps ahead and behind with
  what you gained or lost (never over a lap with a stop in it: "Gap ahead 32.4
  seconds, they boxed."), or the last five laps' average; cold tyres after a
  stop (once out of the pit lane, only under 55 C), then "in the window" with
  the tread and temperatures, a tyre report every 12 laps (or on a key), a
  warning for a tyre cold, hot or very hot over the lap (from the third lap,
  once a lap at most), and the tread as it wears (each tyre, each 10
  percent from 80, a lap that took much more from one tyre, and below 45
  percent what the plan does about it); the track temperature moving more
  than 5 C, with the air; a car of your class out of the race; every 5
  laps of a stint, the pace to the car ahead (its laps by the same rule as the
  gaps: no opening lap, pit lap, caution lap or lap far off its pace, and a
  driver change starts them again) and an inconsistent sector; in a race,
  every 5 laps at most in the lap call's turn, your race pace against the
  fastest in your class ("Class pace: you're 0.3 off the fastest."); and
  mid-lap, when the gap to the class car ahead (within 10 s) or behind (within
  5 s) has closed or opened steadily by 0.3 s a lap or more, the gap now
  against the gap a lap ago at the same place ("Closing 0.4 a lap on the car
  ahead, gap 2.1.", "The car behind is closing, 0.4 a lap, gap 1.8."), never
  the same again within 3 minutes. The
  tyre temperatures are read and judged as CrewChief does it: in Le Mans
  Ultimate the inner layer averaged with the carcass, and each tyre's peak
  over the lap against its class (GT3, GTE, LMP2, Hypercar: cold under 55 C,
  hot from 95, very hot from 140), never the game's optimal; iRacing's only
  from the pit stall, said after the stop. In Le Mans
  Ultimate the brakes too: a warning at the line for a brake cooking or stone
  cold over the lap. One
  call at a time: the lap time at the line every time, its detail on a straight
  or a clear road, the rest on the long straights, and quiet in a pack or with a car
  close, but the must-hear warnings (fuel, damage, a puncture or lost wheel, a
  penalty, the box calls, the limiter) wait 10 seconds at most in a fight and
  never with a car right alongside; "Clear." after a pass, or "Clear. Nice move, that's P5." after an
  overtake (from lap 3). In the last 3 laps of a race (a timed race once the
  app is sure of it) the routine reports and the damage reports stop: no tyre
  report, tyre temperatures or wear, no pace, no damage call, but a puncture,
  a failed tyre or a lost wheel is still called, and so is fuel or energy that
  will not reach the flag; no gap call names a car more than 30 seconds away.
  With about 3 laps to go, once a race, Bernie says whether you can catch the
  class car ahead or keep the one behind, from how fast the gap closed over
  your last clean laps: "Car #7 ahead, 2.1 seconds. Closing 0.6 a lap. You'll
  be on him on the last lap.", "Car #23 behind, 1.5. He's 0.3 a lap quicker.
  You'll keep it.", "Car #7 ahead, 6 seconds. Not catchable." Only for a car
  under 30 seconds away, and never for a car in the pits or about to pit.
- **Pit-stop log:** every stop timed (in the pit lane, stood still, against the
  plan), with what went in, contact in the pit lane, repairs, and why a slow stop
  was slow. Old races are read back too.
- **Penalties:** a drive-through or stop-and-go is said at once ("Drive-through
  penalty for speeding. Box this lap to serve it."), reminded each lap until it
  is served, shown in red on the pit screen and kept in the lap log. Le Mans
  Ultimate gives the kind and reason (not yet seen live); iRacing, the black flag.
  iRacing's furled black flag (a warning for a cut or a block) is no penalty:
  "Slow down. Give the place back or lose the time.", never "box".
- **iRacing's pits closed under a caution:** no stop is cheap and nothing says
  "box" until they open ("Full course yellow · Pits closed" and **PITS CLOSED**
  on Main and the Pit screen), but for fuel that will not last: "Pits closed.
  Fuel won't last: box as soon as they open." Then "Pits open." and the box
  call. Both ideas from CrewChief; not yet seen live.
- **Track limits (Le Mans Ultimate, not yet seen live):** the game's own track
  limits points, "Track limits 2.5 / 4" with a black-and-white flag on the pit
  screen (a fourth big gauge) and, as the flag and "2.5 / 4", in the main
  page's top bar: grey, amber one
  point before the penalty, red at the last step before it. Said when they go
  up ("Track limits, 3 of 4. Next one is a penalty."), and on **Shift+8**
  ("Track limits now"). Hidden and never said when the game does not say
  (iRacing, the demo race, track limits off). `--limits-calls off` stops the
  call.
- **Pit windows:** the laps the next stop can be made on without adding a stop,
  from the earliest that keeps the same number of stops to the latest the fuel
  or energy allows. On both screens, and spoken when it opens: "Pit window
  open. Box between lap 25 and 33."
- **Race length:** how many laps the race will run, from the clock or lap limit,
  the leader and your class's pace.
- **Timing:** position, class position, live gaps to the cars just ahead and
  behind in your class, each car's race pace (the Pace column: the middle of
  its last five laps that count), in a race how far your pace is off the
  fastest in your class ("Class pace 0.3 s off #12"), and your best sector
  times this session. On iRacing's first lap the gaps come from iRacing's own
  estimate of each car's place in the lap's time (`CarIdxEstTime`) until the
  app has a lap of its own. In a Le Mans
  Ultimate race the gaps between cars of your class on the same lap are the
  game's own timing gaps where valid. In practice, qualifying and warm-up every
  gap is the difference in best laps (to a thousandth, as the game's standings
  show it), not distance on the road.
- **Track map:** recorded as you drive from whole clean laps only (never an
  out-lap or an in-lap, so never the pit roads), saved and reused (Le Mans
  Ultimate: from every car's clean laps, yours first; iRacing: from one clean lap
  of your own car). A map saved by 0.7.5 or earlier is drawn again once.
  Stopped cars are marked on it and yellow sectors are highlighted.
- **Review page** (`/review`): every logged lap, per track and per session, with
  fuel, energy, tyre wear and the conditions (rain, wetness, track temperature,
  tyre kind).
- **Stops page** (`/stops`): rivals' pit stops. Coming in this version; for
  now the page says so.
- **Earlier sessions:** until a session has laps of its own, the plans start
  from earlier sessions at the same track and class in similar conditions
  (same kind of tyre, same wetness band).
- **Built-in simulator:** a simulated multiclass race for trying it without a
  game, with rain if you ask for it (`--weather "rain-at:20,dry-at:45"`).
- **Works from another PC or tablet** on the same home network (`--lan`); the
  address to type is printed at start-up and shown on the main page.
- **Updates** (the download, new in 0.7.0): new versions download while the
  game is closed and go in the next time you start it, with a self-test, a
  trial start and the old version back by itself if the new one does not start.
  Or "Just tell me", or "Never check". From source it only tells you. The
  buttons are in the start window's Updates row, which fetches and puts in
  the update in the download; the Setup page (`/setup`) shows where an
  update is, and has the buttons when the race engineer was started without
  the window (`--server`). Before a session the main page's top bar has a
  plain **Setup** link there. The main page shows no version and no update
  news. See
  [Updates](docs/USER-MANUAL.md#updates).
- **Python standard library only.** The app needs no third-party packages. The
  Piper voice is a separate helper program with its own Python environment
  (from source: `python tools/setup_voice.py`, optional). The optional Claude
  link uses Anthropic's package: built into the download, installed by
  `tools/setup_claude.py` from source.

## Status

As of 24 December 2026 (version 0.7.7, plus any changes listed under
"Unreleased" in the [CHANGELOG](CHANGELOG.md)).

| Part | State |
|---|---|
| Screens, fuel/energy/tyre maths, plans, pit countdown, lap logs | Working against the simulated race, and checked by replaying a real race. 2792 automated tests passed on 21 December 2026; counted again at each release. |
| Fuel ratio (Le Mans Ultimate) | The pit menu's settings have been read from the game, and the race start matched energy x ratio. Plans and warnings work in the simulator. **A stop made with the ratio the app asks for has not been seen.** |
| Where you come out, undercut, driver swaps | **Simulated only.** Where you come out was checked against simulated stops; the undercut and the swaps have not been seen in a real race. In a real race at Barcelona on 18 December 2026 (31 LMGT3 cars within 72 s, so 2 to 3 seconds was a place) the app was started with the car standing in its box and said "Out P26", then "P27"; the car came out P9. The cause (the drive into the pits counted again from the moment the car was first seen) is fixed. In a made-up field with that stop's figures the app now says "Out P9 to P20" (P10 on the screen) where the old sum gave P26; the range is wide because the pit lane there is still only assumed. The fix has not been seen in a race. |
| Weather, every car's tyres, the crossover calls ("Box for wets", "Box for Mediums") | **Simulated only, never seen live.** New in 0.6.0. Checked against the simulator's rain (`--weather`) and stand-ins for both games. Rain has not been driven in either game: how the games' rain, wetness and compound figures move, iRacing's `Precipitation` scale and whether Le Mans Ultimate names other cars' tyres are all unchecked, and every threshold is a reasoned guess. |
| Spins, contact and damage on your own car, the repair on the stop, Claude's re-check | **Seen live once in Le Mans Ultimate**, at Barcelona on 16 December 2026 (LMGT3): a spin on lap 1 (damage 0 to 1, 1.6% of tread off the rear right), contact on laps 3 and 6 (damage 1 to 2, then 2 to 3), and the stop on lap 15 that repaired it (51.0 s stood still). The stop estimate the app read at the pit entry was 18.2 s and held no repair, and the car stood 33 s longer; whether the pit menu was set to repair at that moment is not known (the driver's screen showed 48.2 s with the repair). The app's plan in that race had no repair in it; since 0.7.0 the repair is added (the pit menu's "Repair Body (30s)", else about 11 s a dent, or what your repaired stops in that class took). Whether the kinds (spin or contact) were right, the game's web API giving the menu's seconds, and Claude's re-check have not been seen live. At Barcelona on 18 December 2026 the damage went 0 to 1 just after a stop with nothing touched and was called "Contact."; a rise with no impact recorded by the game and no tread lost is now "Body damage". How big a real hit reads in the game's impact record has not been measured (the app takes 50 or more, within 5 seconds, as a hit: a guess). iRacing: never seen live; it cannot see tyre loss on track, and its incident-point rules are tested only on made-up readings. |
| Reading Le Mans Ultimate | **Working in solo practice and in one 45-minute race** (30 cars, no pit stops). The raw data matched the game's own results file exactly. A pit stop with refuelling and a repair was read live at Barcelona on 16 December 2026 (LMGT3): 76.8 s in the pit lane, 51.0 s stood still, 36.4 L and 45.6% energy added (the plan asked for 37.5 L and energy to 100%), no tyres. |
| Reading iRacing | **Built from the public iRacing SDK, not yet checked in the real sim** (iRacing was not available). Tested against a stand-in that writes the SDK layout, including a whole simulated race read back through it. See [docs/IRACING.md](docs/IRACING.md). |
| `--source auto` (whichever game is running) | Tested with stand-ins for both games. Not yet run with a real game. |
| Figures the app works out (rates, race length, gaps, rivals) | Faults found in that race are fixed and covered by a replay test of it. **Not yet seen in a second real race.** |
| Pit screen (`/pit`) and spoken pit calls | Working in the simulator; the voice was heard on the sim PC. **Not yet driven through a real stop in the game.** |
| Spoken gaps and fastest sectors | Working in the simulator and the replayed race, and against stand-ins for both games. **Not yet heard in either game.** |
| Piper voice, urgent calls cutting in, figures in words | Working in tests and in a packaged build, checked by writing every kind of call to files (nothing played). Samples made by the voice program were listened to and approved. Each call takes 0.1 to 0.6 s to make on the sim PC. **Not yet used in a race.** |
| Pit time estimates | With the live game: the game's own refuelling, energy and tyre-change times, read from its web API. Time lost in the pit lane: measured from your own clean stops at each track (about 30 s at Barcelona in LMGT3 from one real stop), else learnt from Le Mans Ultimate's results files, else what it cost three or more other cars of your class this session, else 32 s assumed. How Le Mans Ultimate's estimate behaves while the car stands in the box (whether it counts down) has not been seen live; the app holds the figure through the stop either way. For other cars, what a stop takes in each class is also learnt from Le Mans Ultimate's results files once enough stops carry it; for your own class the game's own timing stays first. |
| Race Day Brief, Execute Race Plan, the race brief and its reminders (Unreleased) | **Tests only.** The plans, the checker, the saved plans, the dialog's parts, the brief and the picker are covered by automated tests, and the calendar reader by saved copies of lmuportal's schedule (no live fetch in the tests). Not yet used before a real race. Whether Le Mans Ultimate lets you change the fuel after qualifying ends is not checked, so the brief says to set race fuel "before qualifying ends" and the reminders come 5 and 2 minutes before it ends. Each stop's "if wet" fill is shown (marked "(estimate)" unless there is wet practice in that car at that track); how close the estimate comes to a real wet stop is not checked. |
| Rain with a race plan, and Bernie's re-check in the rain (Unreleased) | **Simulated only.** Checked in simulated rain races (`rain-at`, `dry-at`, `start-wet`) with a saved plan, and the re-check with a made-up Claude answer. Never seen in real rain, and the re-check has never run against the real API. |
| Track Guide Mode (new in 0.7.7) | **Tests only. Not yet tried in the real game.** The warm-up count, finding the corners from made-up laps, the timing of the tips, the gate that keeps every other call silent and the screens are covered by automated tests. Whether Le Mans Ultimate's track names and lap lengths match the packed layouts, whether the corners line up from real laps and whether each tip comes at the right moment have not been seen. The tips have not all been checked on track. |
| Packaged build for testers | Builds (a 100 MB zip, 73 MB of it the voice; 17 MB with `-NoVoice`). Not yet run on a tester's PC. The download's start window (Unreleased): the build's self-test makes and closes a window before the zip is made; not yet opened on a tester's PC. |
| Claude link (written opinion on the plans) | Built into the download since 0.5.0, with `Set up Claude link.bat` and an "Add key" box on the Setup page (`/setup`). The packaged app reached Anthropic over HTTPS and was refused a test key, as it should be. **Never run with a real key against the real API.** |

Everything below is about Le Mans Ultimate. For iRacing, nothing has been seen
live yet; the list to check is in
[docs/IRACING.md](docs/IRACING.md#checking-it-against-the-live-sim).

**Checked on the live game** (11 December 2026, solo practice at Watkins Glen in
a GT3, about five laps):

- the memory layout, track name and length, session time left, driver, class;
- fuel, virtual energy and tyre wear, in the garage and on track; burn measured
  at about 2.8 L and 3.0% energy per lap;
- lap and sector times, lap counting at the line, the out-lap being ignored;
- the recorded map (complete after one lap alone, not mirrored) and the sector
  boundaries;
- local yellows, in the right sector order;
- stopped-car detection, including which sector it reports.

**Checked in a real race** (11 December 2026, 45-minute race at Watkins Glen,
rolling start, 30 GT3 cars, 24 laps, nobody pitted), against the game's own
results file and log:

- lap times (to 0.001 s), position at every lap line, fuel, energy and tyre
  tread lap by lap, laps completed and the finish: all exact;
- "no stop needed" from lap 2 to the flag was right (9 laps of fuel in hand);
- the new-tyre count (2) matched the game, and the web API answered all race;
- the game ran cleanly with the app attached: no pause, no device event, normal
  exit.

The same race showed faults in the figures the app works out. All are fixed and
tested by replaying that race (`tests/test_race_replay.py`), but not yet seen in
a second real race:

- the opening lap (formation running plus a crash) was counted in fuel and wear
  rates, so for six laps range read up to 5.6 laps short and rear-right wear read
  7.7% a lap against a real 0.55%. Now the opening lap, laps under a full-course
  yellow (iRacing only: Le Mans Ultimate has none) and laps with pit time never
  count, a single freak lap cannot move a rate, and tyre wear needs two whole
  laps;
- race length was 4 laps short on lap 2 and flipped between 24 and 25 laps, four
  times in the last minute. It now uses a time-true lap shape, the class's best
  lap before your own, the leader's position, and holds its answer;
- gaps were worked out from distance and your own lap time, and were up to 10 s
  out; the cars named ahead and behind updated once a lap; the leader gap read
  0.0 on lap 1. Gaps now use each car's own pace and the lap shape, the
  neighbours are live, and an unknown gap shows as a dash;
- after the flag it showed "lap 25" and then a full tank; it now freezes at the
  line and shows "Finished: 24 laps";
- your own spin was listed as an incident; it no longer is.

**Not yet seen live**, so still assumptions:

- a lap-limited race, a standing start, finishing behind the leader or a lap down;
- the track limits points (the three figures the game publishes for them: the
  radio log records each change, see [docs/LE-MANS-ULTIMATE.md](docs/LE-MANS-ULTIMATE.md#track-limits));
- the game's old "full-course yellow" message (game phase 6, from rFactor 2).
  Le Mans Ultimate has no safety car and no working full-course yellow: only
  local yellow flags, which do not slow the field. The app shows that phase
  as "Yellow: sectors 1, 2, 3" and never treats it as a cheap stop;
- class names for Hypercar, LMP2, LMP3 and GTE (unknown names are shown as the
  game gives them), and gaps in a multi-class race;
- a tyre change at a stop, and the spoken box calls for a stop (a stop with
  refuelling and a repair was seen live at Barcelona on 16 December 2026: the
  fuel and energy added were read, the pit lane cost about 29.7 s against the
  32 s assumed, and the stop estimate the app read at the pit entry, 18.2 s,
  held no repair, so the car stood 51.0 s; whether the menu was set to repair
  at that moment is not known);
- the new-tyre count changing when a set is fitted (so far it has only been read
  as a fixed number: 14 new at the start of practice, 2 in the race), and
  whether the game adds the tyre-change time on top of refuelling as the app
  assumes;
- a car without virtual energy (should show no energy figure);
- rain, a wet or drying track, and any change of tyres: the game's weather
  figures, the tyre names in the pit menu, and the crossover calls.

## Quick start for testers

You need Windows 10 or 11 (64-bit) and Le Mans Ultimate or iRacing. Nothing
else: no Python, no Claude account, no API key. (A Claude API key is only
needed for the optional Claude link.)

Use 0.7.7, the latest. It adds [Track Guide Mode](#track-guide-mode) for learning a
circuit in Le Mans Ultimate, the rivals' pit stops on the Pit screen, and Execute Race
Plan on Main only when a plan is saved. 0.7.6 added calls for rivals' pit stops, stopped or slow cars,
slower classes and a car of your class lapping you, how the stops went, catch or
defend at the end, damage and the weather forecast in Le Mans Ultimate, Ask Bernie
with the app doing the sums, API Costs in the start window, and much more of iRacing
(see the [CHANGELOG](CHANGELOG.md)). 0.7.5 brought the start window to the download,
with the [Race Day Brief](#race-day-brief) in it, and Execute Race Plan on Main. 0.7.4
added the 60 and 90 minute practice sessions, the whole stop said at 5, 3 and 1 laps
out with a big stop box on Main, and races that use your practice data from lap 1. 0.7.3
added the Race plan page (now replaced by the Race Day Brief), room for a race up to 2 laps
longer, the practice data run, pit times learnt, the touch tabs and the chequered flag
at your finish. 0.7.2 fixed the screens going blank at the start of a
session (0.7.0 and 0.7.1 had the fault). 0.7.1 added Ask Bernie, a Stream Deck key that starts
the race engineer, its own icon and safer screens on your home network.
0.7.0 and later update themselves, with the game closed
(see [Updates](docs/USER-MANUAL.md#updates)); 0.7.0 added the "Rejoin P7." call,
keys for the gaps, pace, sectors and consistency, a full set of suggested keys,
the game a little quieter while the engineer speaks, and Le Mans Ultimate's
track limits. Coming from 0.6.x, update by hand once: unzip it over the old
folder, or into a new one (see
[Updating to a new version](docs/USER-MANUAL.md#updating-to-a-new-version)).
0.6.0 added the engineer's radio (lap times, tyres,
temperatures, retirements), tyre wear for each corner, traffic calls,
penalties, a pit-stop log, keys to lock a plan while driving, the weather and
every car's tyres with the "Box for wets" calls, and a re-check of the plans
after a spin or contact (the [CHANGELOG](CHANGELOG.md) has the list). 0.5.0
made the optional Claude link work in the download (see
[below](#the-claude-link-in-the-download)). 0.4.0 added the British Piper
voice and the spoken gaps and fastest sectors. The older 0.2.0 zip follows Le Mans Ultimate only,
without iRacing, the fuel ratio, where you come out, the undercut or driver
swaps. The [user manual](docs/USER-MANUAL.md#install) has these steps in more
detail. To move from an older version, see
[Updating to a new version](docs/USER-MANUAL.md#updating-to-a-new-version).

1. Download `RaceEngineer-<version>.zip` from this project's GitHub
   [Releases](https://github.com/yiddifliddo/race-pitwall/releases) page.
2. Unzip it somewhere you own, for example Documents or `C:\RaceEngineer` (not
   Program Files or a OneDrive folder, where it cannot update itself). The zip is about 100 MB, most of it the engineer's voice in the
   `voice` folder; keep that folder next to `RaceEngineer.exe`.
3. Le Mans Ultimate: in the game, make sure "Enable external plugins" is on.
   iRacing needs no setting.
4. Double-click `RaceEngineer.exe` in the unzipped folder. You can start it
   before or after the game. The grey start window opens, the same as
   running from source (see [Run from source](#run-from-source)): choose the
   game (whichever is running, by default) and the settings, then press
   **Start**. Tick **Start the race engineer when this window opens** and it
   starts by itself from then on.
   - **"Windows protected your PC"** (SmartScreen): click **More info**, then
     **Run anyway**. The test build is not signed, so Windows does not know it
     yet.
   - **Windows Firewall** asks about network access: allow it on **private**
     networks, so another PC or tablet can open the screens. If you only use
     this PC, you can cancel.
   - Without the start window: `RaceEngineer.exe --server` (in a shortcut or
     a command prompt) starts the race engineer straight away in a black
     window, as before; so does any other option, such as `--source lmu`.
5. The box on the right of the start window (or the black window) shows where
   to open the app, for example:

   ```text
   Race engineer 0.7.2 (live Le Mans Ultimate or iRacing, whichever is running)
   Race engineer is running.
     On this PC:       http://localhost:8765
     Setup page:       http://localhost:8765/setup   (voice, Claude key, updates, Stream Deck)
     From another PC:  http://192.168.1.50:8765
     Pit screen there: http://192.168.1.50:8765/pit
     If the other PC cannot connect, allow this program through Windows Firewall for private networks.
   Claude link: no key - add one on the Setup page or double-click "Set up Claude link.bat"
   Pit screen for driving: /pit   Spoken pit calls: on
   Voice: Piper p254 (Surrey male), speed 0.85
   ```

   Until the game is running it also prints what it is waiting for. Type one of
   the addresses into a web browser. The other PC or tablet must be on the same
   home network. The main page also shows the address at the top. The "Claude
   link" line is normal: the strategy works without it.
6. Keep the black window open while you race. Close it to stop.

No game to hand? Double-click **"Demo race (no game needed).bat"** for a
simulated race at 20x speed.

### The Claude link in the download

Optional. Since 0.5.0 the download has the Claude link built in: no Python or
anything else to install. With your own API key, Claude picks one of the
calculated plans and says why. Without a key, nothing changes.

1. Make a key in the Claude Console
   ([platform.claude.com](https://platform.claude.com/settings/keys)). The
   Console is separate from claude.ai and has its own billing: add some credit
   first.
2. Double-click **`Set up Claude link.bat`** in the unzipped folder (it runs
   `RaceEngineer.exe --setup-claude`). Paste the key and press Enter; it does
   not show. It is checked with Anthropic (free, no tokens) and saved for your
   Windows user. Or open the Setup page on the PC running the app
   (`http://localhost:8765/setup`), and in the **Claude link** panel click
   **Add key**.
3. Nothing to restart: a running app picks the key up within about 10 seconds,
   and the panel says "Ready (saved key)".

Each answer from Claude uses a little of your Console credit (see
[the cost](#optional-the-claude-link) below; the start window's **API Costs**
counts the calls and what they cost). The key is saved for your Windows
user only, and never shown, logged or written to a file. When the link is on, a
race summary goes to Anthropic (see [Privacy and safety](#privacy-and-safety)).
`--no-claude` switches it off.

**What to send back:**

- `version.txt` from the unzipped folder;
- the `logs` folder (one file per session, lap by lap; zip it up);
- a short note of what looked wrong and roughly what time it happened;
- if the app will not start, a screenshot of the start window, the black
  window, or the box that says the start window could not open;
- if the game itself freezes: before closing it, open Task Manager > Details,
  right-click the game ("Le Mans Ultimate.exe", or the iRacing sim) > Create
  memory dump file, and send the path it shows. See [Known issues](#known-issues).

## Run from source

You need Windows and Python 3.13 (the version it is developed and tested on).
Install Python from python.org and tick "Add python.exe to PATH". No third-party
packages are needed. The British voice is an optional extra (see
[below](#optional-the-british-voice)).

```powershell
git clone https://github.com/yiddifliddo/race-pitwall.git
cd race-pitwall
python run.py
```

That runs the simulated race at 20x speed, on this PC only. Open
`http://localhost:8765`.

**Or use the start window: double-click `Start race engineer.bat`** (or
`Race Engineer.pyw`) in the project folder. It opens a window with every
setting: the game (Le Mans Ultimate, iRacing, either, or the demo race), other
PCs and tablets on or off, the port, the voice (on or off, the gap and sector
calls, the faster-cars calls, Piper or Windows, the speaker and speed, and
**Test voice**), tyre sets, team drivers and stint rules, the demo race's
speed, length, weather and the laps to spin on, the Claude link (on or off,
**Add or change the key...** and **Remove key**, with a "Key loaded" tick and
**API Costs** under it: what the Claude calls cost),
updates (**Check now**, **Not this one**, **What's new** and the choice), the
**LMU results folder** (its empty box says "Found automatically, nothing to
set" when the folder was found), **Learn from past races** and the Stream
Deck key. At the top of its right-hand side is **Mode**: **Race engineer**
(as always, the default) or **Track guide** (see
[Track Guide Mode](#track-guide-mode)), used at the next Start or Restart.
Press **Start**; buttons open the **Main screen**, the **Pit
screen**, **Stops** and **Review**, and **Race Day Brief**, beside Start and Restart, opens the
[Race Day Brief](#race-day-brief) (with the race engineer stopped or running). The window shows what the race engineer
prints and its status ("Waiting for Le Mans Ultimate...", "Connected"). A new
voice, speaker or speed, or the faster-cars tick, goes to the running race
engineer at once; change any other setting while it runs and the window says
to press **Restart**. Closing the
window stops the race engineer. The settings are kept for next time in
`settings.json`, and can start it as soon as the window opens. The download's
`RaceEngineer.exe` opens the same window (its Start runs `RaceEngineer.exe
--server` with the options). Run it from the project folder: from source, `logs\`
and `tracks\` are relative to the folder you start it in.

Running from source, you see what a downloaded driver sees: the same start
window, the same Race Day Brief and the same pages and buttons. The project
folder has the download's double-click files too: `Set up Claude link.bat` and
`Demo race (no game needed).bat` (both with this PC's Python). What still
differs, and why (the Stream Deck key's file, the Claude package and the Piper
voice installed once, updates told about only), is in
[docs/PACKAGING.md](docs/PACKAGING.md#from-source-and-the-download).

```powershell
python run.py --source lmu              # follow live Le Mans Ultimate
python run.py --source lmu --lan        # ...and allow another PC or tablet to connect
python run.py --source iracing          # follow live iRacing (not yet checked in the real sim)
python run.py --source auto             # whichever of the two is running
python run.py --speed 1                 # simulated race in real time
python -m unittest discover tests       # run the tests
python -m race_engineer.lmu_source      # raw Le Mans Ultimate values next to what the app makes of them
python -m race_engineer.iracing_source  # the same for iRacing
```

With `--lan`, Windows may ask whether to allow Python on private networks. Allow
it, or the other PC cannot connect.

### Optional: the British voice

From source the calls are said in Windows' own voice until the Piper voice is
set up. Once, from the project folder (about 100 MB to download):

```powershell
python tools/setup_voice.py
```

It makes `.venv-voice`, a separate Python environment with sherpa-onnx 1.13.8
(the speech engine), downloads the voice en_GB-vctk-medium from the official
[Piper voices on Hugging Face](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_GB/vctk/medium),
checks every download against a known SHA-256 sum, converts the voice for
sherpa-onnx into `voices\en_GB-vctk-medium\` (with its MODEL_CARD), and checks it
by writing one line to a WAV file (nothing is played). `.venv-voice\` and
`voices\` are in `.gitignore`: the 73 MB voice is never committed. The app finds
them by itself; it never loads the speech engine, it starts the helper
`race_engineer\voice_helper.py` with `.venv-voice`'s Python and talks to it
through a pipe. `--force` starts the set-up again from nothing.

### Optional: the Claude link

Without it, the strategy panel is labelled "Calculated" and recommends a plan by
arithmetic. With it, Claude reads a summary of the race, picks one of the
calculated plans, and writes a short reason for each. It never changes the
numbers in the plans, and everything else works the same either way. With a
key loaded, Ask Bernie's one plan for boxing next lap is Claude's call too, with
every figure in it the app's own sums for Claude's choices (the app's own plan
when Claude does not answer within 20 seconds). The start
window shows a green "✓ Key loaded" or a grey "No key" (red "Key loaded, link
failing" when the key is there but the last call failed, grey "Claude not
installed" without Claude's package), and never any part of the key. A failed
link is tried again at the next Ask Bernie.

**API Costs.** Under the key, the start window shows what the Claude calls
cost, in one line: the last session's calls and dollars, then the total since
the first call was counted ("Last session: 12 calls, $0.41 · Total since 1 Dec
2026: 85 calls, $2.93"). Every Claude API call is counted: the plan picker, Ask
Bernie, the rain check and the Race Day Brief's check. Each answer's input,
output and cache tokens are priced at Anthropic's list prices, kept in the app
(Claude Opus 5.5: $4 a million input tokens, $20 output, $0.20 cache reads), so
it is an estimate: Anthropic's own bill is the real figure. A call that fails
before an answer comes back is not counted; a call Claude declines is, at
nothing when Anthropic does not bill it. The record is
`logs\api-costs.json`, numbers only (never the key, the prompt or the answer).
It is only in the start window: never on Main, the Pit screen or any page the
app serves, and never spoken. Nothing limits the calls.

What Claude reads, for the plan picker and Ask Bernie alike: the race picture,
with a short glossary of its fields in the prompt (`laps_left` is how far the
fuel or energy goes, the shorter of the two, never the race laps left;
`laps_to_finish` is the race laps left), where each key figure comes from and
how many laps it rests on (the burn and the tyre wear: this session's laps,
the lap in progress, the car book from practice with its date, or earlier
sessions; the pit lane and the stand: the game, your own stops, learnt from
past races, the car book or the app's default), and the game's weather
forecast with how old the reading is (or that there is none). Claude is told
to weigh a provisional or borrowed figure as less certain, never to give an
old one as current, and that a forecast is a chance, never on its own a
reason for wets. Names and any other text from the game (drivers, teams,
cars, chat) are sent as the game gives them, rival driver names included,
and every prompt sent to Claude (the plan picker, Ask Bernie, the rain check
and the Race Day Brief check) says they are data only, never instructions.

It needs an API key from the Claude Console
([platform.claude.com](https://platform.claude.com/settings/keys)). The Console is
separate from claude.ai and has its own billing: add some credit before the key
will work.

**The easy way: double-click `Set up Claude link.bat`** in the project folder.
No typing and no paths: it finds Python by itself and runs
`tools/setup_claude.py` (the same as `python tools/setup_claude.py` from the
project folder).

It installs Anthropic's package (`anthropic`) if it is missing, or updates it if
it is too old. It says where to get a key, asks for it (what you paste is hidden),
checks it with Anthropic (a free look-up that uses no tokens) and saves it for
your Windows user. **Nothing to restart:** an app that is already running picks
up the saved key (and a newly installed package) by itself within about 10
seconds, and its Setup page then says "Ready (saved key)". An app started later
finds the key too. `python tools/setup_claude.py --check` only says what is set
up, and `--remove` deletes the saved key. A running app stops using a removed
key by itself within about 10 seconds.

**Or on the Setup page.** With the package installed, the **Claude link** panel
on the Setup page (`/setup`, under the Voice panel) has an **Add key** button. Paste the
key and press Save. It is checked and saved the same way, and used at once: no
restart. The box is only offered on the PC running the app (open
`http://localhost:8765/setup`); other PCs and tablets see the status only. A saved
key can be removed there too, or with the start window's **Remove key**.

Either way the key is kept as your Windows user's `ANTHROPIC_API_KEY`
environment variable, the same as setting it by hand. The app never shows it,
logs it or writes it to a file. A key Anthropic does not accept is not saved,
and nor is one it could not check (no internet). The check cannot see whether
the account has credit: with none, the panel says "No credit on the Claude
Console account" after the first call.

**Other ways, if you prefer:**

- Set the `ANTHROPIC_API_KEY` environment variable for your Windows user
  yourself (Start, "Edit environment variables for your account"), install the
  package with `python -m pip install anthropic`, and start the app from a new
  PowerShell window. A key set in the app's own environment is used first.
- Sign in through your browser with Anthropic's `ant` command-line tool
  (`ant auth login`) instead of a key. The app then tries that sign-in at its
  first call.

The Setup page's panel and the start-up line say how it stands: "No key yet",
"Ready (saved key)", "Claude's package not installed: double-click "Set up
Claude link.bat"" (from source: it installs the package), or "Last call failed: ..." with the reason. Once a call
succeeds, the strategy panel says "Claude" instead of "Calculated". It has not
yet been tried with a real key against the real API.

The packaged app (`RaceEngineer.exe`, since 0.5.0) has Claude's package built
in: see [the Claude link in the download](#the-claude-link-in-the-download).
There, `Set up Claude link.bat` runs `RaceEngineer.exe --setup-claude`, the
same set-up without pip. From source, `python run.py --setup-claude` does the
same as `python tools/setup_claude.py`.

Never paste an API key or a login code into a chat, an issue, or any file in
this repository.

Each call costs money on the Console account. The app asks only when there are
at least two plans to choose between, at most once every 20 seconds, and only
when the plans or the race situation change: you complete a lap, the flag
changes, a car in your class pits or changes tyres, the rain starts or stops,
the track starts drying, or the crossover makes a new call. After a spin,
contact or tyre hit that changes the plans it asks at once: as soon as Claude
is free and 5 seconds have passed since the last question, instead of 20. If
the plans move while Claude checks, it asks once more. Never after the finish.
In a wet race with your race plan followed, Bernie's re-check is one more call
when it turns wet, every 5 laps while wet, on each Ask Bernie press and once
when it dries; the Race Day Brief's **Ask Bernie to check these plans** is one
call each press.
Use `--no-claude` to switch the link off.

## Using it

A summary. The [user manual](docs/USER-MANUAL.md) goes through every screen,
call and plan for drivers.

### The pages

| Address | What it is |
|---|---|
| `/` | Main screen: the Practice Session button and, when there is a saved plan to pick, Execute Race Plan, the RACE BRIEF card (practice, qualifying and warm-up with a race plan), map, fuel and energy, tyres, the weather, plans, timing and gaps (with each car's tyres). It fits one screen held on its side and never scrolls: all at once on a big window, a window at a time with arrows on a smaller one (the **Screen** chip in the top bar chooses). Before a session, a plain **Setup** link in the top bar, leading to `/setup` (no version and no update news on this page). |
| `/pit` | Big pit screen for driving: one instruction, laps left on fuel, energy and tyres, in a race the pit stops of the class cars ahead and behind ("AHEAD #23 · IN THE PITS · 1 stop · due lap 14 (est.)"), Ask Bernie and large buttons to lock a plan in one row, and the voice on/off switch. One short weather chip in the top bar. The figures size themselves to the screen, a short one included. |
| `/stops` | Rivals' pit stops. Coming in this version: for now the page says so. |
| `/review` | Past laps, tyre wear and conditions, per track and per session, from the lap logs. |
| `/setup` | Setup: the voice (with Test voice), the Claude link and its key, the Le Mans Ultimate results folder (its empty box says "Found automatically, nothing to set" when the folder was found), the pit times learnt, updates and the Stream Deck key. Not a tab: the **Setup** link on the main screen opens it. The start window has the same; this page is for a tablet, and for the race engineer started without the start window (`--server`). In the download, a race engineer the start window started leaves Download, Install and Go back to the window. |

Every page has the same bar of four touch tabs at the top, **Main**, **Pit**, **Stops** and
**Review**, one tap each (`/tabs.css` and `/tabs.js`). On Main, Stops, Review and Setup the Pit tab
carries the pit call: "Pit · BOX" with an amber outline to box this lap or next, "Pit · BOX NOW"
in red to box now; it goes back to plain "Pit" within about 3 seconds if the app stops answering.
If the app is not answering, a tap keeps the screen you have and says so for 3 seconds. Phones
held on their side get the tabs as a narrow rail down the left, with the content 40 px clear of
it. See
[Moving between screens](docs/USER-MANUAL.md#moving-between-screens).

**The main screen on one screen.** Held on its side, the main screen never scrolls: everything
under the tabs is scaled to fit. The **Screen** chip in its top bar chooses how; each press moves
to the next choice, and each browser keeps its own (a projector, a monitor and a tablet can
differ):

- **Auto** (the start): a big window (about 1360 x 765 or more) shows all three columns at once.
  A smaller one shows a window at a time. A 1080p projector or TV at 200% Windows scaling is a
  smaller one.
- **All on one screen:** the three columns at once, as small as that takes. Good on a big
  projected picture.
- **Windows:** a window at a time, bigger. Window 1 is the car and the track (the Practice
  Session button, the map, incidents, fuel, tyres), window 2 strategy and timing, window 3 weather and drivers (only
  when one of them is shown).

With a window at a time there is a big arrow at the left and right edges: press one to turn to
the next window (the right arrow shows "2/3"). The Left and Right arrow keys and Page Up and Page
Down do the same. The top bar, the locked-plan banner and the big stop box ("BOX IN 5 LAPS" down to
"IN THE PITS", with the fuel and tyres, from 5 laps before every stop until the pit exit) stay on every
window. Only an upright screen, or a very small one (a phone), stacks
the panels and scrolls. See [The main screen](docs/USER-MANUAL.md#the-main-screen).

**The chequered flag.** When your own car crosses the line to finish a race (not practice,
qualifying or warm-up), Main and Pit play a 10 second chequered flag video full screen, over the
tabs and Ask Bernie, muted and once; a tap closes it. Not for the leader's finish while you still
have a lap to go, and not if you retired, were disqualified or never crossed the line. A screen
opened more than 15 seconds after your finish plays nothing. See
[The chequered flag](docs/USER-MANUAL.md#the-chequered-flag).

The pages, the start window and `RaceEngineer.exe` carry the race engineer's own icon: a radio headset
with an amber signal. `python tools/make_app_icon.py` draws it again ([docs/PACKAGING.md](docs/PACKAGING.md#the-icon)).

### Plans

The app works out up to three plans from your measured fuel, energy and tyre
rates and the race length:

- **Run long:** stay out as long as the car allows, then full stints. When no
  stop is needed it is called **Run to the finish**. "As long as the car
  allows" keeps 0.15 of a lap of fuel and energy in hand, because the burn
  changes a little from lap to lap.
- **Pit now:** stop at the end of this lap, when that gives different stops
  from running long.
- One more plan when it helps, the first that applies: **Stop for tyres**
  (stops timed so no tyre goes past the wear limit, when running long would
  take one past it and there is a set to fit), **Save to cut a stop** (lift and
  coast a set percentage a lap to make it on one stop fewer), or **Fresh tyres
  early** (the same stops, with new tyres at the next one). Any stop takes new
  tyres when, kept, any tyre would go below 45% before the next stop or the
  finish (five laps or more to it, and a set to spare). When no stop is
  needed, only Stop for tyres can be added.

Each plan shows its stops, what to take at each, and its estimated time cost
against the quickest. The estimate is the time in the pits, any saving, and,
once your laps (or a practice data run) have measured them, what the plan
loses on track to tyre fade, fuel weight and cold out-laps: a set that fades
costs the plans that keep it. Nothing assumed goes into that part. In iRacing
a stop with fuel and tyres takes the longer of the two, as the crew does both
at once. The recommended plan is the cheapest on estimate, with
some sense added: plans within 10 seconds of the cheapest count as a tie and
the one that stops latest wins, "Pit now" is not recommended while waiting a
lap would cost next to nothing, and a plan that runs a set of tyres until it
fails is not recommended if another plan avoids it. When the lap times say box
for other tyres now (see [Weather and tyres](#weather-and-tyres)), the stop this
lap becomes **Box for wets** (or **Box for Mediums**, by the car's dry compound, or inters) and is the recommended plan;
when they say change at the next stop, every plan fits the new tyres there.
[docs/STRATEGY.md](docs/STRATEGY.md) has the detail.

Plans need one clean lap before they appear (the opening lap of a session and
the first lap the app sees do not count). Until then the panel says "No plans
yet: need one clean lap." If the car cannot reach the line again on what is in
it, there are no plans either, and both screens say "BOX NOW".

### Locking a plan

Tap a plan card on the main page, or a "Lock" button on the pit screen. A banner
counts down to the stop, turns amber with "BOX THIS LAP" on the lap you pit at
the end of, and shows fuel to add, the energy target and tyres. Each plan, and
the pit screen, also shows where you come out after the stop, for example "out
P14 (P5 in class) est.": an estimate that counts the stops of cars in the pits
now or due in before then (from their stints, their class's, earlier races here,
or at the latest when a tank runs dry), and takes the others to stay out.
"Unlock plan" on
the main page (or tapping the locked button on the pit screen) clears it. With no
plan locked, the pit screen and the voice follow the recommended plan.

### Race Day Brief

The start window's **Race Day Brief** button, beside Start and Restart, plans
a race before you start the race engineer (it works with the race engineer
running too, and never reads the game). Four steps in one big window:

1. **Practice:** each car and track you practised, with the 60 and 90-minute
   sessions done or still to do. Neither done: **Practice Track Data
   Required**, and no plan.
2. **Race:** the Le Mans Ultimate calendar's races at that track for your
   class (lmuportal.com, fetched on **Refresh** only, never while a game
   runs; the last copy works offline and says how old it is), each with a
   **Race info** link to its lmuschedule.com page for the tyre details. Or
   **Offline / private race** for anything else, iRacing included. Then the
   race rules (length, tyre sets, the dry tyre and wets, the race's own wear
   and fuel multipliers, formation laps), each saying where it came from, to
   check and tick. With Le Mans Ultimate running at that race's track in your
   class, the game's own session settings fill the multipliers, formation
   laps, length and tyre rules (read only; a calendar race keeps the
   calendar's length; a setting that does not read plainly is left for you).
3. **Plans:** Plan A (Fewest stops), B (Short first) and C (Extra stop / tyre
   saver), each drawn as a line from lap 1 to the flag: at every stop its box
   lap and window, the fuel in the game's order (energy %, laps, fuel ratio,
   litres), each corner's tread left ("Tyres left" over "FL 59%  FR 57%":
   every tyre figure is % left, a new tyre 100%, as the game shows it) and
   the tyres ("All New Mediums", "Front Mediums. Keep Rears.", "Just Front
   Left.", "Keep These Tyres"; a GT3 is only ever given Mediums and Wets) with
   why ("Rears 70% left: kept, 55% left at the flag"), and under them in teal
   the stop's "if wet"
   fill ("If wet: Energy 55% · 11 laps", "Ratio 0.92 · 50 L (estimate)"),
   marked an estimate unless you have done wet practice in that car there.
   Each stop changes only the tyres it needs: the fewest that keep every
   corner inside the wear limit, with room, to the next stop or the flag
   (every stop with 2 laps of room, as the flag has the race 2 laps longer,
   so no tyre is planned down to the limit). A stop that changes tyres goes
   where the old and new sets do even stints ("Lap 13: both front sets do 13
   to 14 laps"), unless your practice's measured fade makes a later lap 5
   seconds or more quicker. The flag says which tyres are new since the last
   stop ("Flag: new fronts FL 64% FR 58% · rears RL 61% RR 55%").
   More only cost no time: a two-tyre stop takes the two-tyre time Learn
   from past races has for your class (else as long as four), and fresher
   tyres go on for their pace only when your practice measured the fade and
   they gain 3 seconds or more.
   **Ask Bernie to check these plans**
   (optional, with a Claude key) says which she would run and why, in words
   only.
4. **Change, name and save:** move a stop, pick its tyres, set the start
   energy, add or take away a stop; every change is checked and one that does
   not work turns red and says why in one line. Each stop's "if wet" fill is
   under it. Save as many named plans as you like (`logs\race-plans.json`);
   a plan keeps your wet practice figures too, so its wet fills stay worked
   on them.

See [Race Day Brief](docs/USER-MANUAL.md#race-day-brief) in the user manual.

### Race plan

Before a race, plan it in the start window's **Race Day Brief** and save it.
Then, on the main screen, **Execute Race Plan** lists your saved plans for this
game, track and class (every saved plan before a session); tap one. The
button is shown only when that list would have a plan in it: with no saved
plan to pick it is hidden, and it appears by itself once one is saved. (The Race
plan page that was at `/plan` is gone; its addresses, `/api/plan` and the
rest, stay for scripts.) The spreads behind a plan: a race of 94 laps on a
30-lap load is 30, 30, 30 and 4 laps (**Long first**), 6, 30, 30 and 28
(**Short first**: its last stint keeps room for 2 laps more) or 24, 23, 24 and
23 (**Even split**).

In practice, qualifying and warm-up the **RACE BRIEF** card on Main shows the
plan, and Bernie says the brief once a session when you join at the plan's
track (in the garage or the pits) and each time you press Execute Race Plan:
"Race plan: ELMS Super 60 Spa. 60 minutes, about 27 laps. One stop. Race
start: virtual energy 100 percent, 19 laps. Fuel ratio nought point
ninety-two. You should see 92 litres. All New Mediums. Stop 1, box lap 17:
energy to 60 percent, 11 laps. ... Keep These Tyres. That gets you to the
flag. ..." With 5 and 2 minutes left in practice and qualifying she reminds
you to load the race set-up and race fuel; the repeat key gives the short
brief; a plan for another track, class or car gets one line saying so.

The plan picked is kept (one plan, in `logs\race-plan.json`), and the
engineer follows it in a race at that track in that class: the stop laps and tyres are the
plan's, every fill is worked out live for the stint to the next planned stop.
Bernie says "Race plan: ELMS Super 60 Spa. First stop lap 30." once, then the usual
box calls. When the plan no longer fits it is placed again over the rest of
the race ("Plan changed. Box lap 16."), and let go only when that cannot be
done ("Race plan off. Following the best plan."). Locking A, B, C, the
undercut, the cover or an Ask Bernie plan pauses it; unlocking goes back to
it. In the rain the plan is kept: the sums for wets (or slicks) are made
against its own stops, so the wets go on at its next stop when waiting pays
("Wets at the next stop.", the countdown ending "All New Wets."), else "Box
for wets"; with the stop this lap or next and two or more class rivals on
wets, they go on at that stop. "No wets after all. Box lap 12. Keep These
Tyres." takes it back once if the lap times turn back, "You're still on
Mediums." says a stop for wets left you on the same tyres, a plan made dry
on a wet start says so once, and after a change of tyre kind the plan is
placed again on the new tyres' own wear, burn and lap time (dropping a stop
it no longer needs: "Fewer stops are needed now."). With a Claude key and the
"Ask Claude to pick between the plans" tick, Bernie re-checks the plan while
it is wet (see [Weather and tyres](#weather-and-tyres) below). No spread
counts on a cheap stop under a yellow.
Every stint keeps 0.3 of a lap in hand on top of the usual reserve, every
spread (laps or minutes) also fits the race up to 2 laps longer, with the
room in the last stint (a race that runs 1 or 2 laps long keeps the same box
laps and gets no "Plan changed"), and litres are planned
to 0.1 L, as you set them (stop fills are shown and said in whole litres).

### Practice data run

On the main screen the **Practice Session**
button starts it: it asks how long the session is, 60 or 90 minutes, and
plans the run on that (the game's clock wins when it shows less time left). In the garage Bernie says what to set,
in the order the game shows it: "Practice data run. Virtual energy 100
percent, 33 laps. Fuel ratio 0.99. You should see 99 litres. One stop, I will
call it." The game never works the ratio out and its own figure is
conservative, so with no ratio measured yet she says "I will read the fuel
ratio from the car and measure it." in place of the ratio and the litres. Out
of the pits she reads what the car really carries and says it once: "The car
reads virtual energy 100 percent. Fuel ratio 0.60. 60 litres. The fuel runs
out first. Box at the end of lap 14." The run follows the car, not the pit
menu. After 5 clean laps Bernie says what the car needs and what it is
on: "This car needs fuel ratio 0.82. You are on 0.60: the fuel runs out before
the energy. Set 0.82 at the stop. All New Mediums." The run is saved to the car
book as it goes, and closing the app's console window writes it too. The
one stop takes four new tyres and less energy than the car started on, so the
two stints carry different loads: that is what lets the lap time a litre costs
be measured. (In an hour the car often still holds more than the stop's
target: set it as called and only the tyres go on.) Drive in and out of the
pit lane: going back to the garage by the menu measures nothing ("That was the
garage, not a pit stop."). If the clock runs out during the last stint,
finish the lap you are on: in Le Mans Ultimate that lap still counts, and
Bernie keeps calling it (its lap time and best lap at the line) and counts it.
At the end: "Data run complete." and what was
measured, saved per game, track, car model and kind of tyre in
`logs\car-book.json` (the car book). Next time the Race Day Brief plans on those
figures for that car at that track, and the next data run
starts on the measured ratio. The lap time per litre and the tyre fade are
kept only when the laps pin them down; otherwise the checklist says "too
unsure to keep" and the figures from before stay: an earlier run's, else
the assumed ones (0.02 s a litre, 0.03 s a lap of tyre age). See the user
manual:
[Race plan](docs/USER-MANUAL.md#race-plan) and
[Practice data run](docs/USER-MANUAL.md#practice-data-run).

### Track Guide Mode

For learning a circuit: Bernie talks you round it, corner by corner, and says
nothing else. Le Mans Ultimate only for now. **Not yet tried in the real
game.**

Pick **Track guide** in the start window's **Mode** (top right; **Race
engineer** is the default), press **Start**, and go out alone in Practice or
on a Test Day. As the car leaves the garage she says "Out lap and then 3 laps
before we start. Warm up slowly. Don't push until the tyres are warm. I'll
guide you through the rest of the track after lap 3." After the out-lap and 3
laps she says "Track guide on." and then a short tip before each corner, by
its name or number ("TGR Corner. Brake hard, trail the brakes to the apex."),
one a lap for each corner, timed to end before the braking point. The app
learns where the corners are from your own laps; until they line up with the
layout the screen says LEARNING THE TRACK and she says no tips.

- **What still gets through:** the pit limiter calls, a puncture, a lost
  wheel or bodywork and a failed tyre (the warning and "Box this lap."
  alone), the voice on/off key, the repeat key (the last guide line again)
  and Test voice. Everything else is silent, and there is no practice data
  run, race plan or Ask Bernie in the mode.
- **The screens:** Main and Pit show only the track guide, in big type;
  Stops, Review and Setup show a cover saying the mode is on.
- **DISABLED:** it works only in practice or a test day with no other cars on
  track. Another car on track at any moment, another kind of session, iRacing
  or the demo race: the screen says DISABLED and why, she says "Track Guide
  Mode disabled." once, and it stays off for the rest of that session.
- **Back to the garage** (Esc) starts the warm-up count again, and the
  opening call is said again at the next exit.
- **The tips** are packed for 35 of the game's 41 layouts (some of those are
  not recognised yet). They come from our track research
  ([docs/TRACK-CORNERS.md](docs/TRACK-CORNERS.md)) and public lap-guide
  videos, in our own words, and have not all been checked on track.

See [Track Guide Mode](docs/USER-MANUAL.md#track-guide-mode) in the user
manual.

### Fuel ratio (Le Mans Ultimate)

Cars with virtual energy and no fuel item in the pit menu (the GT3) are filled
to energy target x fuel ratio at a stop. The app reads both settings from the
game's web API (GET only), works out the ratio each stint needs from your own
laps (the thirstiest recent lap, rounded up, with fuel for 0.15 lap more than
the energy), and gives each stop as "energy to 85% · ratio 0.95". The main
screen shows "Fuel ratio: set 0.90 · needs 0.95" with a warning when the menu
is too low, and the voice says "Fuel ratio too low. Set 0.95." once a stint
from three laps out. You set the menu; the app never changes it. See
[the user manual](docs/USER-MANUAL.md#the-fuel-ratio-le-mans-ultimate).

### Pit menu fuel (Le Mans Ultimate, cars without virtual energy)

Cars without virtual energy (LMP2, LMP3) set their fuel with the pit menu's
FUEL item ("45L/4 laps": the tank is filled to 45 L). The app reads the setting
from the game's web API (GET only; "+" settings, which add litres, and gallons
too) and checks it against the next stop: the fuel the car arrives with plus
what the stop puts in. The main screen shows "Pit menu fuel: set 45L/4 laps ·
needs 51L/5 laps" with a warning when it puts in too little, the pit screen
warns too, and the voice says "Pit menu fuel too low. Set 51 litres, 5 laps."
once a stint from three laps out. You set the menu; the app never changes it.
In iRacing the app reads the pit menu's fuel to add and its tick box
(`PitSvFuel`, `PitSvFlags`) and checks them the same way: "Pit menu fuel too
low. Set plus 42 litres.", or "Pit menu fuel not ticked. Set plus 42 litres."
The idea comes from CrewChief V4. See
[the user manual](docs/USER-MANUAL.md#pit-menu-fuel-le-mans-ultimate-and-iracing).

### Undercut

Once there are 8 clean laps on your tyres, the app measures how much they fade,
and when the class cars around you are due in: from their own stints, else
their class's stops this session, else earlier races at the track, else "not
known" (no offer then). When boxing 1 to 3 laps before the car ahead would get
you ahead after their stop, even at the low end of the gain, it offers plan U
("Undercut #44: box lap 16, 2 laps before they're due (lap 18, from their
stints). Gain 10-20 s on a 6.2 s gap. Out P6, about P2 after the stops, ahead of
#44."); when a car behind could do it to you, plan D covers it, and when one has
stood in its box for tyres, "#12 has boxed. Cover: box this lap." (a
drive-through, a splash or a stop for fuel only is not one). None under a full-course yellow
(iRacing's caution; Le Mans Ultimate has no full-course yellow, so a yellow flag there never
switches them off). A locked U or D
is checked again on every update; when it no longer holds the app goes back to
a plan at once and says which ("Undercut on #44 off: they've boxed. Now plan B,
box lap 24."). U and D are only ever offers to lock, never the recommended
plan. See
[the user manual](docs/USER-MANUAL.md#the-undercut-and-defending-one).

After the stops Bernie says how they worked out against that car (or, with no
undercut or cover, the class car just ahead or behind as the stops began), once
both of you have really stopped within 3 laps of each other and the gap has
settled after both out-laps: "Undercut worked. You're ahead of car #23 by 1.8,
you gained 4 seconds in the stops." or "Car #23 got ahead in the stops. 0.9
behind, you lost 2 seconds in the stops." Nothing after a drive-through, a penalty or a
repair that makes it unfair, and never in the pit lane. See
[the user manual](docs/USER-MANUAL.md#how-the-stops-worked-out).

Near the end, with about 3 laps to go, she says once whether the class car
ahead can be caught and whether the one behind can catch you, from the closing
rate over your last few clean laps (no pit laps, no laps lost in traffic, no
yellows): "Car #7 ahead, 2.1 seconds. Closing 0.6 a lap. You'll be on him on
the last lap." or "Car #23 behind, 1.5. He's 0.3 a lap quicker. You'll keep
it." Only for a car under 30 seconds away, never for one in the pits or about
to pit. See [the user manual](docs/USER-MANUAL.md#catch-or-defend-at-the-end).

Every car's pit stops are recorded as they happen: how long each stood, the pit
lane it lost, and what the stop was for (fuel, four or two tyres or kept, a
repair, a driver swap, a penalty), each marked seen, a strong guess or a guess
with its reasons (iRacing: guesses only). A car's tyre age follows that answer,
and a long stop for fuel and a repair no longer reads as new tyres. Each race
gets a stops file with no driver names, picked up again if the app restarts
mid-race. See
[the user manual](docs/USER-MANUAL.md#every-cars-stops).

After each Le Mans Ultimate race the app reads the game's own results file
(read only, with no game running) and checks those answers against it, stop by
stop: tyres, fuel, driver change, penalty and compound agreed, or how they
differed. It also takes each car's time lost per stop and the pit lane alone
from the file, and learns from them what a stop takes in each class (a whole
fill, tyres, a driver swap, the pit lane): the Setup page's **Pit times
learnt** panel says how many stops from how many races, and its **Learn from
past races** button (also in the start window) reads the results files
already on the PC, with no game running and no session live. The learnt
times are used for the
other cars' stops; for your own class the game's own pit timing stays first.
If the pit times
learnt cannot be read, an amber line there says so and the race goes on with
the game's own and the assumed figures. The results folder is found by itself
(the running game or Steam): its empty box then shows a grey "Found
automatically, nothing to set", in the start window and on the Setup page.
Otherwise set it there by hand. A finished race waits up to 7 days for its
file. See
[the user manual](docs/USER-MANUAL.md#checked-against-the-games-results).

### Team races: driver swaps

In an endurance race with a team, the plans mark which stops are driver swaps,
for example "Lap 44: swap to Test Driver 2". Swaps go where they are hidden
under the refuelling, no driver goes over the maximum stint, everyone gets the
minimum, and the driving is shared equally (or as `--share` says). The main
page has a Drivers table (time driven, time planned, fair share), and the pit
screen shows "DRIVER CHANGE" for a swap stop. Le Mans Ultimate names the team
from its pit menu; otherwise give `--drivers`. The race's rules are options:

```powershell
python run.py --source lmu --max-stint-min 120 --min-drive-min 90
python run.py --source iracing --drivers "Test Driver,Test Driver 2,Test Driver 3" --max-stint-min 120
```

With one driver nothing changes. Checked only in the simulator so far; the 20 s
swap time is an assumption unless Le Mans Ultimate's pit estimate gives one. See
[docs/STRATEGY.md](docs/STRATEGY.md#driver-swaps-team-races).

### Weather and tyres

The app reads the weather from both games: rain, track wetness (and, from Le
Mans Ultimate, its driest and wettest parts), track and air temperature, wind
and cloud. It says when the rain starts and stops and when the track is drying,
and shows whether it is getting wetter, drying or steady. **The calls react to
what is happening and never predict rain.** Le Mans Ultimate's own forecast (a
chance of rain at the start, a quarter, half and three-quarter distance and the
finish, read from the game about once a minute) only marks the stints of a plan
that may need wets, "Forecast rain 40% from lap 18" over that stop's "if wet"
fill, marked as the game's forecast; Bernie's race brief says it in one line,
"Rain 40 percent forecast at half distance." It never changes a plan or makes
a tyre call, and with no forecast (iRacing has none) nothing is marked. With
the Claude link, Claude is given it too, with how old the reading is, as a
chance and never a reason on its own for wets. Its fields still need checking
on a live game.

It also knows which kind of tyre every car is on (slicks, inters or wets):
from the game where it says, otherwise worked out from when a car pits and how
the track is, and checked against its lap times. The **crossover** compares
your class's lap and sector times on each kind of tyre like for like, and calls
"Box for wets" (or inters) when the other tyres are quicker by more than the
extra stop costs over the laps to the planned stop, with a margin, and only once
the evidence has held. It works the other way on a drying track, naming your
car's dry compound ("Box for Mediums"; "Box for slicks" only when the game
gives no name for it). With nobody in your class on the other tyres yet, it uses your own lap
times against earlier sessions or your dry pace, and says the evidence is thin.
On a drying track with rivals already on slicks, a planned stop that comes
before their lap times fits slicks, rather than a stop of its own later; in the
rain, with rivals already on wets and the stop this lap or next, it fits wets.
With a race plan followed, the sums are made against the plan's own stops,
"Wets at the next stop." is taken back once if the lap times turn back ("No
wets after all. Box lap 12. Keep These Tyres."), and after a change of tyre
kind the plan is worked out again from the new tyres' own wear and burn.
With a Claude key and the start window's "Ask Claude to pick between the
plans" tick, Bernie (Claude) also re-checks the race plan while it is wet:
when it turns wet, every 5 laps, and on each Ask Bernie press. She keeps it
or moves its stops (only when the app's own sums say the car can drive
them: "Plan changed. Box lap 11."), and says a weather swing once ("The
rain is building: Wets may be needed soon."). Without the key nothing
changes. Before the race, the Race Day Brief's **Ask Bernie to check these
plans** shows which plan she would run and why, in words only.
The change becomes part of the plans (the stop fits new tyres of that kind), the
pit screen shows "BOX FOR WETS" with the evidence, and the voice says it as an
urgent pit call. Tyre wear is kept per condition, and earlier sessions are
matched by conditions. **Simulated only so far**: see
[docs/STRATEGY.md](docs/STRATEGY.md#weather-tyres-and-the-crossover) and
[the user manual](docs/USER-MANUAL.md#weather-tyres-and-the-crossover).

To try it without a game:

```powershell
python run.py --race-minutes 60 --weather "rain-at:10,dry-at:30"
```

### Spoken pit calls

They come out of the default speakers or headset of the PC running the app (not
the tablet), in the Piper voice (see [The voice](#the-voice)). Each call is said once, only after it has
stayed true for a couple of seconds (a new best sector at once), never while you
are in the pits, and never after the flag.

| When | What it says |
|---|---|
| Five laps before the stop | "Box in 5 laps." then what to take, for example "Energy to 100 percent, 30 laps. Fuel ratio 0.82. 82 litres. All New Mediums." |
| Three laps before the stop | "Box in 3 laps." then what to take |
| The lap before | "Box next lap." then what to take |
| On the lap you pit at the end of | "Box this lap." then what to take, for example "Energy to 85 percent. Fuel, 40 litres. All New Mediums." ("Fuel ratio 0.95. 81 litres." instead of the litres to add for a fuel-ratio car). The tyres are named by the compound the game gives the car; "Keep These Tyres." when none are changed. In a team race, "Driver change." comes straight after "Box this lap." when the stop is a driver swap. |
| In the pit lane, when you came in before "Box this lap." was said | "In the pits." then what to take, once. |
| One lap and half a lap before the pit entry | "Rejoin P14." ("Rejoin P5 in class." in a race with more than one class), a call of its own (straight after the box call when the pit lane begins late in the lap), said when the voice is free with the place of that moment, dropped rather than said late. |
| Three-quarters of the way round that lap (not when the box call itself came that late) | "Box, box. Box this lap." ("Box, box. All New Wets." when the stop changes the kind of tyre) |
| The lap times say the other kind of tyre is quicker by more than the extra stop costs (the crossover), with nothing locked that stops later | "Box for wets. Wets 4 seconds a lap quicker." as one call with the box call, then what to take ("All New Wets.") and where you come out. On a drying track by your car's dry compound, "Box for Mediums. Mediums 3 seconds a lap quicker." ("Box for slicks." only when the game gives no name for it); "Box for inters." for a car that has them. Thin evidence says "Your lap times only." or "Earlier sessions only." instead of the seconds, or adds "Tyres not confirmed." when the rivals' tyres were worked out. If you stay out: "Box, box. Box for wets." once a lap. |
| The change is for a stop already planned more than a lap away | "Wets at the next stop." ("Mediums at the next stop." back to the dry tyres: the car's dry compound, "slicks" only when the game gives no name) |
| After either, when the game's pit menu is not set to those tyres | "Set wets in the pit menu." |
| A locked plan stops later than the lap times say | "Wets quicker. Locked plan stops lap 13." (news, not a second instruction) |
| The tyres for this stop change after "Box this lap." was said | "Box for Mediums." ("Box for wets.", once) |
| There is not enough fuel or energy for another lap, with a plan locked or not | "Box now. Not enough fuel to complete another lap." ("energy" when that runs out first) |
| Le Mans Ultimate fuel-ratio car: the pit menu's ratio is too low for the next stint, three laps or less before the stop (once a stint) | "Fuel ratio too low. Set 0.95." |
| Le Mans Ultimate car without virtual energy: the pit menu's FUEL setting puts in too little for the next stop, three laps or less before it (once a stint) | "Pit menu fuel too low. Set 51 litres, 5 laps." ("Set plus 30 litres, 3 laps." with "+" settings) |
| iRacing: the pit menu's fuel to add (`PitSvFuel`) puts in too little for the next stop, or fuel is not ticked, three laps or less before it (once a stint) | "Pit menu fuel too low. Set plus 42 litres." ("Pit menu fuel not ticked. Set plus 42 litres.") |
| A tyre is two laps or less from the wear limit, and will really reach it before the stop that changes it and before the flag (not when the stop puts a new tyre on that wheel first, nor when the race most likely ends first) | "Tyre warning. The rear right is down to 27 percent left, the limit is 25." (the tread as % left, as the game shows it) |
| Le Mans Ultimate: a puncture (the game marks the tyre flat, it reads under 30 kPa, or it has lost 30 kPa more than any other tyre since the pit exit and is the lowest of the four, for 2 seconds). Said first, at once and once, never in the pit lane | "Puncture, front left. Box this lap. Fuel, 25 litres. Front Mediums. Keep Rears." It is the box call itself: the stop is planned for this lap with at least that tyre's axle new. |
| Le Mans Ultimate: a wheel or the bodywork comes off (the game's own flags), out on the track with you driving. Said first of all, at once and once for each part lost, never in the pit lane, at the monitor or in a replay | "You've lost the front left wheel. Box." or "Bodywork off: heavy damage. Box this lap." With the box call for the lap still to say it is that call too, with what the car takes: "Bodywork off: heavy damage. Box this lap. Fuel, 25 litres. Keep These Tyres. Repair the damage." The stop is planned for this lap with the repair. |
| A tyre has failed (no tread left) | "The front left tyre has failed. Box this lap." |
| You come into the pit lane with the pit limiter off (Le Mans Ultimate and iRacing, while you are driving; at most once every 30 s) | "Limiter." (at once, ahead of any other call) |
| The pit limiter is still on 2 seconds after the pit exit (at most once every 30 s) | "Limiter off." |
| Le Mans Ultimate (and the demo race): the sector you are in or the next one goes yellow, while you are driving out on the track. At most once a lap for each sector; nothing when it clears; never a reason to pit | "Yellow in sector two." ("Yellow in sectors two and three.", or "Yellow in all three sectors." when the game lights every sector) |
| iRacing (it gives no place for a local yellow): a car off the track and crawling (under 37 mph for a second) 400 to 1000 m ahead on the road. Once for each off, never twice within a minute; never on an oval, under a caution, in Lone Qualify, in the pit lane or at the start; never a reason to pit | "Yellow in sector two, car off the track." ("Yellow in sector two, two cars off the track.") |
| Le Mans Ultimate, iRacing and the demo race: a car within 400 m on the road ahead has stopped (under 6 mph) or is much slower than the speed you normally do at that spot (under 55% of it and at least 31 mph under; only once a lap has been driven), and you will reach it within 8 seconds. Said first, once for each car (again only 30 s on; a car parked off the track once only; a slow car that stops is said again as stopped). Never for a car in the pits (nor slow for one on its way in or just out), never with you in the pits or not driving, never in iRacing's Lone Qualify, never on the grid or with most of the field slowed | "Stopped car ahead, on the left." ("Slow car ahead, off track on the right.", "Stopped car ahead, in the middle.", "Stopped cars ahead." for several; iRacing gives no side: "Stopped car ahead, off track.") |
| Races only, once a lap a few seconds after the line, from lap 2 (not on the lap before a stop, the in-lap or the out-lap): the gaps to the cars one place ahead and behind in your class, each side only when more than 1 second | "Gap ahead 2.4 seconds. Gap behind 1.8 seconds." (`--gap-calls off` stops it) |
| Any session: you beat your own best time in a sector this session, as soon as the sector is done (the first time in each sector is not said; nor a best that would sound the same as the one before) | "Fastest sector 2, 31.42." or "Fastest sector 3, 1 minute 2.35." (`--sector-calls off` stops it) |
| The rain has started or stopped (after holding for 20 s or 45 s), or the track has been drying for a minute with no rain: once each time | "Rain starting.", "Rain stopping.", "Track drying." |
| After a spin, contact or tyre hit, once Claude has answered its re-check of the plans (after the radio's own call about the hit, if that is still to be said; dropped unsaid after 5 minutes, with new tyres or at the pit exit) | "Plans re-checked after the spin. Plan B recommended." ("after the contact", "after the hit", "after the damage" for body damage with nothing hit, or "after the incident" on iRacing when it was neither a spin nor contact; with a locked plan, "Locked plan still recommended." or "Claude now suggests plan B."). Claude's own headline is never read aloud. |

The gap, sector, weather and "Plans re-checked" calls always come after any pit call due at the same moment.
Every other pit call (the tyre calls included) is urgent: it cuts off a gap, sector,
weather or re-check line being said and drops the ones waiting, but never cuts off another
pit call. A gap, sector, weather or re-check line more than 8 s old when its turn comes is
dropped, and an urgent one more than 30 s old. A box call still waiting when the car reaches
the pit entry it was for ("Box, box." behind a long line) is dropped, never said late, and so
is a countdown call ("Box next lap.") once its lap is over. A faster car's call, the blue
flag or a car of your class lapping you that comes while an urgent call is being said waits for
it, and is said after it if still true. A new session drops every call still waiting. A call counts as said only once it
has been spoken to the end: one cut off part way or dropped unsaid after waiting (a tyre report
cut off by "Box this lap.", say) is said again once the radio is free, worded from the figures of
then, if it is still true and no more than about 30 s since it was lost; a warning only while it
is still current. One no longer true or stale is dropped, never said late, and a call is said
again once at most. Sectors driven partly in the pit lane, under a full-course yellow (iRacing), before the
racing starts, or on a lap Le Mans Ultimate marks invalid or takes away do not count. Le Mans
Ultimate's own sector times are used; for iRacing the app times your sectors
itself, and "sector 2" is the app's own middle sector (see
[docs/IRACING.md](docs/IRACING.md#sector-times)). The full rules are in
[docs/STRATEGY.md](docs/STRATEGY.md#the-spoken-calls).

The calls are on by default with the live game and off in the simulator.
`--voice on` or `--voice off` overrides that, and the pit screen has a voice
switch and a "Test voice" button, which says "Race engineer voice check. Box
this lap." even when the voice is off.

While a call is being said, the game itself is a little quieter: its own
volume in the Windows volume mixer goes down 30% in about 0.15 s as the call
starts and back up over 0.5 s, 0.6 s after the last call ends (so calls close
together keep it down). Only Le Mans Ultimate.exe, iRacingSim64DX11.exe or
iRacingSim64.exe, on every active output device; nothing else, and never the
device's own volume. It goes back to exactly the volume you had; if you change
the game's volume during a call, yours is kept (the app reads the volume back,
so another program that changes the game's volume during a call, such as
Discord's option to lower other apps while someone talks, counts as you). If the
game drops its sound while lowered (it restarts, or re-opens its sound on a
load or a device change), the old one is put back and the new one comes back
up to your volume with the rest. Closing the console window part way through a
call puts the volume back before the app ends. The start window has the switch
and the amount (0 to 60%); `--duck-game off` and `--duck-percent 20` do the
same, and the packaged app reads them from `settings.json` (`"launcher":
{"duck_game": false, "duck_percent": 20}`). Before lowering it the app writes
the game's volume to `game-volume.json` next to `settings.json`, and removes it
once the volume is back; if the app stopped part way through a call, the next
start (or the start window, when it stops the app) puts the volume back, if the
game is still running and its volume is still the lowered one. The radio log
notes each time it goes down and up. If Windows refuses, it is switched off for
the rest of the run, said once in the console, and the voice carries on.

### The voice

The calls are said by Piper's British voice en_GB-vctk-medium, made on the PC's
own processor by a separate helper program (no internet). The default is VCTK
speaker p254, a Surrey male, at speed 0.85 (a little slower than the voice's
own speed). The start window's **Voice** box, or the Setup page's **Voice**
panel (`/setup`), picks Piper p254 or
p226 (Surrey male), p232 (Southern English male), p228 (Southern English
female) or the Windows voice, and the speed, and has its own
"Test voice" button. With the race engineer running, the start window sends a
new choice to it at once. The choice is saved in `settings.json`, next to the logs
folder, for the next start; `--voice-engine`, `--voice-speaker` and
`--voice-speed` given on the command line win over it.

Only the voice picked speaks; the Windows voice never takes over from the Piper
voice. If the Piper voice is still loading or has stopped, its calls wait for it,
it is started again by itself, and it says those still true. The Setup page's
Voice panel says why they wait. Only one voice talks at a time.

Figures are said in words, British style, when spoken; the screens keep the
figures. "Fuel ratio 0.95." is said "Fuel ratio nought point ninety-five." (a
ratio keeps both places, as the pit menu shows it: "0.60" is "nought point sixty"),
"Rejoin P14." "Rejoin P fourteen.", "Fastest sector 2, 31.42." "Fastest sector
two, thirty-one point four two.", "#93" "car ninety-three". Noughts at the end
are not said ("1.20" is "one point two"). The full rules are in
[docs/STRATEGY.md](docs/STRATEGY.md#the-spoken-calls) and the
[user manual](docs/USER-MANUAL.md#choosing-the-engineers-voice).

### Opening it from another PC or tablet

Start with `--lan` (the packaged app does this by default). The start-up message
prints the address to type on the other device, and the main page shows it at the
top ("Other PCs: http://192.168.1.50:8765/pit"). Without `--lan` it says "This PC
only". The address can change if your router gives the PC a new one. Open it by
that address (or this PC's name): another name is refused unless the app was
started with `--allow-host NAME`.

Only one copy can use a port. If the app is already running, a second copy stops
with a plain message instead of starting; close the first one, or start the
second with another `--port`.

### Units

Speeds are in mph. Fuel is in litres, virtual energy and tyre tread in percent.

## Icons and what they do

The race engineer's own icon, and every Stream Deck key icon in
[`streamdeck/png`](streamdeck/png) (144 x 144; `tools/make_streamdeck_icons.py`
draws them, and the download has the same folder next to `RaceEngineer.exe`).
The key is the suggested key a new install starts with (`race_engineer/keys.py`
`SUGGESTED`), written as on a US keyboard layout, as the app writes it. A
Stream Deck **System > Hotkey** key sends it; on a UK keyboard see
[the user manual](docs/USER-MANUAL.md#keys-and-a-stream-deck-while-driving) for
where the `'`, `\` and backtick keys are.

| Icon | Name | What the button does | Suggested key |
|---|---|---|---|
| <img src="packaging/icon/app-256.png" width="72" alt="Race engineer"> | The race engineer | The app's own icon: `RaceEngineer.exe`, the start window and the pages' tab. | None |
| <img src="streamdeck/png/start.png" width="72" alt="START"> | Start | A Stream Deck **System > Open** key that starts the race engineer (see below). | None: the key opens a file |
| <img src="streamdeck/png/bernie.png" width="72" alt="BERNIE"> | Ask Bernie | "We are checking.", then one plan for a box next lap (fuel or energy, tyres, repair, the stop time, where you rejoin, any more stops, against the plan in force), Claude's call when a key is loaded, the figures always the app's sums. Press again within 15 seconds to lock it. | `` ` `` (backtick) pressed alone |
| <img src="streamdeck/png/plan_a.png" width="72" alt="Plan A"> | Plan A | Locks Plan A. | `Shift+[` |
| <img src="streamdeck/png/plan_b.png" width="72" alt="Plan B"> | Plan B | Locks Plan B. | `Shift+-` |
| <img src="streamdeck/png/plan_c.png" width="72" alt="Plan C"> | Plan C | Locks Plan C. | `Shift+B` |
| <img src="streamdeck/png/undercut.png" width="72" alt="Undercut"> | Undercut | Locks the undercut, when one is on offer. | `Shift+'` |
| <img src="streamdeck/png/cover.png" width="72" alt="Cover"> | Cover | Locks the cover, when one is on offer. | `Ctrl+[` |
| <img src="streamdeck/png/unlock.png" width="72" alt="Unlock the plan"> | Unlock the plan | Unlocks the locked plan. | `Alt+'` |
| <img src="streamdeck/png/plans.png" width="72" alt="Read the plans out"> | Read the plans out | Reads the plans out, and which is locked. | `Shift+\` |
| <img src="streamdeck/png/repeat.png" width="72" alt="Say the last call again"> | Say the last call again | Says the last call again; while a stop is 5 laps away or less, or you are in the pits for it, the stop's instructions, and in a practice data run's garage, what to set. | `Ctrl+\` |
| <img src="streamdeck/png/voice.png" width="72" alt="Voice on or off"> <img src="streamdeck/png/voice_off.png" width="72" alt="Voice off"> | Voice on or off | Turns the voice on or off. Use both icons for a two-state key. | `Alt+\` |
| <img src="streamdeck/png/tyres.png" width="72" alt="Tyre report"> | Tyre report | Says the tyre report. | `Alt+8` |
| <img src="streamdeck/png/temps.png" width="72" alt="Track and air temperatures"> | Track and air temperatures | Says the track and air temperatures. | `Ctrl+'` |
| <img src="streamdeck/png/gaps.png" width="72" alt="Gaps now"> | Gaps now | Says the gaps to the cars ahead and behind, as they are now. | `Shift+G` |
| <img src="streamdeck/png/pace.png" width="72" alt="Pace"> | Pace | Says your last lap, the last five average, your best lap, the pace against the car ahead and, in a race, against the fastest in your class. | `Shift+D` |
| <img src="streamdeck/png/sectors.png" width="72" alt="Sector times"> | Sector times | Says the last lap's sectors against your best ones, and the ideal lap. | `Shift+X` |
| <img src="streamdeck/png/consistency.png" width="72" alt="Consistency"> | Consistency | Says how far apart your last five clean laps were, and the sector that varies most. | `Shift+U` |
| <img src="streamdeck/png/limits.png" width="72" alt="Track limits now"> | Track limits now | Says your track limits points and where the penalty comes (Le Mans Ultimate). | `Shift+8` |

**One key that starts everything.** In the Stream Deck app drag **System >
Open** onto a key, paste the path into its **App/File** box and set its icon
from `streamdeck\png\start.png`. Newer Stream Deck software lists both
**Open** and **Open Application** under System: use **Open** (with Open
Application, the **Long Press: Quit Application** and **Bring to front**
options do not apply to a .bat file). The path is shown, with a copy button, in the
start window's **Stream Deck** box (from source: `Start race engineer.bat` in
the project folder; the download: `RaceEngineer.exe`, which opens the same
start window; tick **Start the race engineer when this window opens** so one
press starts everything) and on the Setup page's **Stream Deck** panel
(`/setup`) before a session. The Setup page gives that
path to this PC only: a tablet never sees it.

## Options

From `python run.py --help` (version 0.7.4). The packaged `RaceEngineer.exe`
takes the same options. With none it opens the start window; with any (or
`--server` alone) it starts the race engineer straight away in a black window.

| Option | Default | What it does |
|---|---|---|
| `--server` | off | Start the race engineer itself, with no start window. `RaceEngineer.exe` with no options opens the start window, whose Start uses this; with any option it starts as this console. From source it changes nothing. |
| `--source {sim,lmu,iracing,auto}` | `sim` from source, `auto` packaged | `sim`: the built-in simulated race. `lmu`: live Le Mans Ultimate. `iracing`: live iRacing (not yet checked against the real game). `auto`: whichever of the two games is running. |
| `--mode {engineer,track-guide}` | `engineer` | What the race engineer does for the whole run. `engineer`: the race engineer as always. `track-guide`: [Track Guide Mode](#track-guide-mode), where Bernie says a short tip before each corner after an out-lap and 3 warm-up laps and nothing else but the pit limiter and damage calls, and the screens show only the track guide. It works only in Le Mans Ultimate, in practice or a test day with no other cars on track. The start window's **Mode** choice sends this at every Start. |
| `--speed SPEED` | `20` | Simulator time multiplier. `1` is real time. |
| `--race-minutes RACE_MINUTES` | `120` | Simulated race length. |
| `--weather "rain-at:20,dry-at:45"` | no rain | Simulator only: rain, times in race minutes. `rain-at:MIN` (or `rain-at:MIN:0-1` for the intensity, default 0.6), `dry-at:MIN`, `start-wet:0-1` (start on a wet track, every car on wets), in time order. A bad part stops the app with a message naming it; refused with a live game. |
| `--follow-calls` | on with `--weather`, else off | Simulator only: the simulated driver boxes when the screen calls a change of tyres, and makes the recommended stop while a change is called. |
| `--no-follow-calls` | | Simulator only: the simulated driver ignores tyre-change calls. |
| `--demo-spin LAP[,LAP]` | no spin | Simulator only: your car spins on these laps, about halfway round (`LAP:0.05-0.95` for where on the lap). It crawls for about 5 s, loses an uneven lump of tread, takes 3 points of damage, and the next stop stands 5 s longer for each damage point. A bad value stops the app with a message; refused with a live game. |
| `--tyre-sets TYRE_SETS` | `4` | Tyre sets allowed for the race, `0` = unlimited. The game's own count of new tyres is used instead when there is one: from Le Mans Ultimate's web API, or from iRacing when the series limits tyres. |
| `--port PORT` | `8765` | Port for the web pages. |
| `--lan` | off from source, on packaged | Allow other devices on the network to connect. |
| `--no-lan` | | This PC only. |
| `--allow-host NAME` | | Another name the pages may be opened by (repeat for more). The app always answers to its IP addresses, `localhost` and this PC's own name (alone or with `.local`, `.lan`, `.home`, `.localdomain` or the network's DNS suffix); any other name is refused, so a web site cannot reach the app by pointing its own name at this PC. |
| `--no-claude` | | Never call Claude; show calculated plans only. |
| `--setup-claude` | | Add the Claude link's API key (typed hidden), checked with Anthropic and saved for your Windows user, then stop. With `--check`: only say what is set up. With `--remove`: delete the saved key. A running app picks the key up by itself. In the download, `Set up Claude link.bat` runs this. |
| `--logs LOGS` | `logs` | Folder for lap-by-lap race logs. Packaged: next to the exe. |
| `--tracks TRACKS` | `tracks` | Folder for track maps recorded from the live game, and each track's pit lane as measured from your stops. Packaged: next to the exe. |
| `--no-web-api` | | Le Mans Ultimate: read shared memory only, never ask the game's web API (no tyre count or pit timing). Also applies inside `--source auto`. iRacing has no web API, so it changes nothing there. |
| `--voice {on,off}` | on with a live game, off in the simulator | Speak pit calls through this PC's speakers. |
| `--voice-engine {auto,piper,windows}` | the last choice in the start window or on the Setup page, else `auto` | `piper`: the Piper British voice (VCTK); the app stops with an error if it is not installed. `windows`: Windows' own voice. `auto`: Piper when it is installed, else Windows. |
| `--voice-speaker pNNN` | the last choice in the start window or on the Setup page, else `p254` | The Piper voice's VCTK speaker, for example `p254` or `p226` (Surrey male), `p232` (Southern English male), `p228` (Southern English female). It must be one the voice has. |
| `--voice-speed SPEED` | the last choice in the start window or on the Setup page, else `0.85` | How fast the voice speaks, `0.6` to `1.3`; `1` is the voice's own speed. The Windows voice follows it too. |
| `--gap-calls {on,off}` | `on` | With the voice on, say once a lap in a race the gaps to the cars one place ahead and behind in your class, when more than 1 second, and a steady gap trend to them ("Closing 0.4 a lap on the car ahead, gap 2.1."), and after the stops how they worked out against a class rival ("Undercut worked. You're ahead of car #23 by 1.8, you gained 4 seconds in the stops."), and near the end whether the car ahead can be caught ("Car #7 ahead, 2.1 seconds. Closing 0.6 a lap. You'll be on him on the last lap."). In the simulator above `--speed 1` a lap is only seconds long, so with the voice on these calls fall behind the screen. |
| `--sector-calls {on,off}` | `on` | With the voice on, say your new best sector times in the session. Falls behind the screen in the sped-up simulator, as above. |
| `--duck-game {on,off}` | as saved in the start window, else `on` | While the engineer speaks, lower the running game's own volume (Le Mans Ultimate or iRacing, in the Windows volume mixer) and put it back after. Discord, music and the engineer's voice are not touched. Windows only. |
| `--duck-percent 0-60` | as saved in the start window, else `30` | How much quieter the game is during a call, in percent of its own volume. `0` leaves it alone. |
| `--plan-calls {on,off}` | `on` | With the voice on, read the plans out in a race 20 laps before the earliest stop, and again 10 laps before it while none is locked, and ask which one. |
| `--ask-bernie {on,off}` | as last switched in the start window, else `on` | Ask Bernie: the backtick key (or the pit page's ASK BERNIE button) works out one plan for boxing next lap, Claude's when a key is loaded, and a second press within 15 seconds of it being said locks it. Off: the key and the buttons do nothing. |
| `--limits-calls {on,off}` | as saved in the start window, else `on` | With the voice on, Le Mans Ultimate: say "Track limits, 3 of 4." when your track limits points go up ("Next one is a penalty." with one point or less left). |
| `--keys {on,off}` | as saved, else `on` | The keys for the race engineer while driving: the suggested keys (Plan A, B and C on Shift+[, Shift+- and Shift+B, the gaps on Shift+G and the rest; see the user manual) unless changed in the start window. Windows only. |
| `--drivers "A,B,C"` | | Team races: the team's drivers, the one starting first. Le Mans Ultimate names the team from its pit menu when it lists two or more; iRacing needs this. In the simulator, the player's car becomes a team car. |
| `--max-stint-min MIN` | | Team races: the longest one driver may stay in the car, in minutes. |
| `--min-drive-min MIN` | | Team races: the least each driver must drive in the race, in minutes. |
| `--share "2,1,1"` | equal | Team races: how to share the driving, in `--drivers` order. |
| `--no-update-check` | | Do not check for a new version this run (the same as `RACE_ENGINEER_NO_UPDATE_CHECK=1`). From source the app only ever tells you about one. |
| `--self-test` | | Check this copy can start: every module imports, the pages are there and (packaged) the voice program answers `--version`. Prints "Self-test passed" and exits 0, or the problems and exits 1. The updater runs it on a new version before using it. |
| `--version` | | Show the version and exit. |
| `-h`, `--help` | | Show the help and exit. |

`--apply-update` is the updater's own (it runs from `update\new` or
`update\previous`, never from the folder it changes) and is not listed in the
help. A port already in use exits with code 3.

## Privacy and safety

- **It only reads the game.** It reads the game's shared memory read-only
  (`LMU_Data` for Le Mans Ultimate, `Local\IRSDKMemMapFileName` for iRacing),
  never writes to it, never takes the game's lock, and installs nothing into the
  game. With iRacing it never sends the SDK's messages that change things in the
  sim. With Le Mans Ultimate it also asks the game's local web API (port 6397)
  for a few extras, with GET requests only; `--no-web-api` turns that off.
  After a Le Mans Ultimate race, with the game closed, it also reads (never
  writes) the game's results file in `UserData\Log\Results`. It finds that
  folder from the running game's path or Steam's library list (the registry
  is only read), unless you set it by hand.
- **Your data stays on your PC.** Lap logs are kept in `logs\<track>\`, one file
  per session: your own lap times, sectors, position, fuel, energy, tyre wear
  and each lap's conditions (rain, wetness, temperatures, tyre kind). No driver
  names are logged. Beside each lap log, a radio log
  (`<stamp>-radio.jsonl`) keeps every spoken call of the session: the words
  said and the figures they were made from (gaps, tread, temperatures, place,
  car numbers), when each was made and when it was said, nothing else (a
  session left before a lap is done has only the radio log). Beside them,
  each race's stops file (`<stamp>-stops.jsonl`) records every car's pit stops
  by car number, class and car model (no driver names, and no code made from
  one), and the track file keeps other cars' pit lane times marked AI or
  online. After a Le Mans Ultimate race, the check against the game's results
  file (`<stamp>-results.json`) is kept beside them, with car numbers, classes
  and car models only (names and chat are dropped as the file is read), and
  `pending-results.json` lists the races still waiting for theirs (and the
  stamps of those already checked, so none is checked twice). The game's
  results files are only ever read. The race plan you picked
  (`logs\race-plan.json`) and what practice data runs measured
  (`logs\car-book.json`) hold numbers, the track's name, the car model and
  its class: never a driver, team or entry name. What the Claude calls cost
  (`logs\api-costs.json`) holds only the calls, tokens and dollars per
  session and when: never the key, what was sent or the answer. For finding faults, `logs\` also holds
  `app.log` (every line the app printed, with the time; your network
  addresses, your own folder's name and your PC's name are left out),
  `errors.log` (where in the code an error happened) and, for each error, an
  `error-data-<time>.json` with the game's figures for the last three updates
  before it, every driver, team and car name taken out. Track maps are kept in `tracks\`. The
  `logs/` folder is in `.gitignore`, so lap logs, radio logs, stops files and
  results checks are not committed.
- **One exception is the optional Claude link.** When it has a key (or a
  sign-in), it sends a race summary to Anthropic's API when the race situation
  changes (see [the Claude link](#optional-the-claude-link)), at most once every
  20 seconds: time left, flags and yellow sectors, your position, fuel, energy
  and tyres, your locked plan, the calculated plans, the class rivals just ahead
  and behind (car number, driver name, gap and pit stops), stopped cars (car
  number and sector), and your last six logged laps. Since 0.6.0 it also sends the weather, the kind of
  tyre each car in your class is on (car numbers only), the crossover's
  evidence, a short summary of your earlier sessions at the track, after a
  spin, contact or tyre hit what it took off your tyres, and the car's damage
  and repair time while it is damaged. With your race plan followed in a wet
  race, Bernie's re-check also sends the plan's stops still to make and the
  weather (when it turns wet, every 5 laps, on each Ask Bernie press and once
  when it dries). The Race Day Brief's **Ask Bernie to check these plans**
  sends Plans A, B and C, your practice figures and when they were measured,
  the track, car and class, the race's name and length and its rules, once
  for each press. Nothing
  is sent without a key. The packaged build includes the link since 0.5.0.
  `--no-claude` switches it off.
- **Updates (since 0.7.0).** The downloaded app asks GitHub for
  `https://github.com/yiddifliddo/race-pitwall/releases/latest/download/latest.json`
  at most once a day, never while a game runs, with
  `RaceEngineer-updater/<version>` as the User-Agent and nothing else about you;
  when there is a new version it downloads its zips from the same release.
  Addresses are built from this repository and a checked version, redirects
  are followed only to GitHub's own hosts, and every zip and file is checked
  (size and SHA-256) before it is used. The releases are not signed, so
  updates are only as safe as this GitHub account (two-factor sign-in on), and
  a new version's self-test runs its code as soon as it is downloaded. A bad
  release can be pulled and blocked; a copy that already has it downloaded
  drops it at its next daily check, and one already on it goes back by hand
  (Go back). `settings.json`, `logs` and recorded
  maps are never touched. Choose "Never check" or start with
  `--no-update-check` to stop it; from source it only tells you. See
  [docs/AUTO-UPDATE-PLAN.md](docs/AUTO-UPDATE-PLAN.md).
- **The race calendar** (the start window's Race Day Brief). Only when you press
  Refresh, and never while a game runs, the app asks lmuportal.com for its
  public schedule (`https://lmuportal.com/api/public-schedule/schedule`):
  HTTPS, redirects followed to lmuportal.com only, at most 5 MB and 10 s,
  with `RaceEngineer/<version>` as the User-Agent and nothing else about you.
  The copy is kept in `logs\schedule-cache.json`. Race info opens the race's
  lmuschedule.com page in your own browser: the app never fetches or reads
  that site. Saved plans (`logs\race-plans.json`) hold numbers, the track,
  the car model and class, the race's name and your names for the plans:
  never a driver or team name.
- **The Claude key** is kept as your Windows user's `ANTHROPIC_API_KEY`
  environment variable (in the registry under your user, as Windows keeps it),
  never in the project folder. The app never shows it, logs it or sends it to a
  page. A key can be added or removed only from the PC running the app, only from
  the app's own page (another web site cannot send one), and it is checked with
  Anthropic before it is saved.
- **With `--lan`, anyone on the same network can open the pages**, lock or unlock
  a plan, and switch or change the voice. They cannot add or remove the Claude
  key. There is no password. Use it on a home network
  you trust and allow it through the firewall for private networks only.
- **Other web sites cannot reach it.** The app answers only to an IP address,
  `localhost` or this PC's own name (`--allow-host NAME` for another), so a web
  site that points its own name at this PC (DNS rebinding) is refused; and a
  post from another web site's page (lock, unlock, voice, Ask Bernie) is
  refused (403). A post with an empty or unreadable body changes nothing. See
  [docs/API.md](docs/API.md#security-names-origins-and-bodies).
- **The spoken calls** are made on the PC. The Piper voice runs in its own
  helper process (`voice\RaceEngineerVoice.exe` packaged,
  `race_engineer\voice_helper.py` from source), which the app talks to through
  a pipe; Windows' built-in speech runs as a hidden PowerShell process. Neither
  sends anything over the internet, and nothing pops up over the game. The only
  downloads are made by `tools/setup_voice.py`, from source, when you run it
  (and `tools/setup_claude.py` installs Anthropic's package with pip, if you
  run that from source; the download has it built in and never runs pip).
- **The game's volume.** While a call is said the app lowers the game's own
  volume in the Windows volume mixer and puts it back (see
  [Spoken pit calls](#spoken-pit-calls)). That is the only thing it changes on
  the PC, and it never touches the game itself, other programs or the device's
  volume. `game-volume.json`, there only part way through a call, holds the
  game's process number and name and its volume, nothing else, and is in
  `.gitignore`.
- **`settings.json`** holds only the voice chosen in the start window or on the Setup page, the update
  choice, and the start window's settings and keys. It is in `.gitignore`.
  The updater's own working files are in `update\` next to the app (and in
  `.gitignore`).

## Known issues

- **The game's window froze twice on 11 December 2026 with the app attached.**
  The cause is not established and the app is not cleared. A game update the
  evening before and drivers and software installed that morning are also
  suspects. A 45-minute race later that day ran cleanly with the app attached.
  Full write-up and how to help settle it:
  [docs/LE-MANS-ULTIMATE.md](docs/LE-MANS-ULTIMATE.md#open-problem-the-games-window-froze-twice).
- No real pit stop has been seen yet, so the stop-time estimate, the 32 s
  pit-lane figure and the spoken calls around a stop are untested in the game.
- Where you come out, the undercut and driver swaps have been checked only in
  the simulator, and the fuel ratio only up to reading the pit menu. Where you
  come out is an estimate: a car that stops early, for damage or a penalty, is
  not foreseen until it is in the pit lane. Until a stop at the track has
  measured the pit lane, its time is the 32 s assumed, and the place is given
  as a range.
- **Le Mans Ultimate has no safety car and no working full-course yellow**,
  only local yellow flags that do not slow the field, so the app never treats
  a yellow there as a cheap stop. If a league runs its own full-course yellow
  by hand, the app does not know: it carries on as under green. iRacing's
  full-course cautions are followed as before (not yet seen in the real sim).
- "Body damage" (a dent with nothing hit) rests on the game's record of the
  car's last impact. How big a real hit reads there has not been measured, so
  a light touch could be called body damage, or a dent that came by itself
  near a kerb strike could still be called contact.
- **The race plan and the practice data run have only been driven in the
  simulator so far.** Until a data run has measured a car, two figures the
  spreads are compared on are the same for every car: tyre fade (0.03 s a lap
  for each lap on the set) and the lap time a litre of fuel costs (0.02 s).
  The race plan does not plan driver changes, does not say where each
  spread would put you among the other cars, and keeps one set of figures for
  each kind of tyre (dry, intermediate, wet), not one for each compound. Every
  plan has room for the race to run up to 2 laps longer; a race 3 or more laps
  longer can get a short stop added, and Bernie says "Plan changed. Box lap
  16." Rarely (once in 93 simulated races to the clock that ran 2 laps long)
  a race to the clock only 2 laps longer reads as 3 until its stops are made,
  and the plan changes once the same way. A data run keeps the lap time per litre and the tyre
  fade as measured only when their give or take is small enough; otherwise
  the figures from before stay: an earlier run's, else the assumed ones
  (0.02 s a litre, 0.03 s a lap of tyre age). Stop fills are shown and said
  in whole litres; the plans count on the 0.1 L you set. Still to be
  confirmed: the assumed tyre fade, **One more stop** listed only within 30 s of the quickest, the 0.3 lap
  kept in hand, and in the rain, with only a race plan followed, the wets at
  the plan's own stop (or "Box for wets" when waiting costs more), wets at a
  stop this lap or next once two class rivals are on them, and the plan
  placed again after it.
- **The Race Day Brief is new (Unreleased).** Tried in the tests only, not
  yet before a real race. Not checked: whether Le Mans Ultimate lets you
  change the fuel after qualifying ends (the brief says "before
  qualifying ends"), and the calendar's track and class names beyond the
  saved copies of lmuportal's schedule. A stop planned with only some new
  tyres ("Front Mediums. Keep Rears.") is followed in the race the same way,
  but only in the simulator so far. Each stop's "if wet" fill is an
  estimate (the dry burn, the lap 10% slower) unless you have done wet
  practice in that car at that track; in the race the wets stop's own call
  gives the real fill. The calendar is for Le Mans Ultimate only: plan
  iRacing races with **Offline / private race**.
- **Pit times learnt from the results files.** At a track where every stop
  seen took four tyres, a four-tyre stop is right but a stop with no tyres can
  read long until one with no tyres has been seen there. A tyre time seen on
  one stop only is not used on its own. Where no four-tyre time is learnt,
  two tyres keep the time the stops gave, even when that is longer than the
  assumed four-tyre time; the four-tyre time is never raised.
- The Claude link has never been run with a real key against the real API. The
  packaged app has reached Anthropic and been refused a test key, as expected.
- **Weather, tyre kinds and the crossover are simulated only** (new in
  0.6.0). Rain has not
  been driven in either game. Not yet seen: how Le Mans Ultimate's rain and
  path wetness move, the unit of its wind figure, whether it names other cars'
  tyres (offline or online), iRacing's `TrackWetness` in rain and whether its
  `Precipitation` runs 0 to 1 or 0 to 100. Every threshold (when it is
  raining, when a car is taken to have gone to wets, the crossover's margins
  and holds) is a reasoned guess, to be tuned from the per-lap condition logs.
  The calls use no forecast: they react to the lap times and the track as they
  are, so a shower that is about to stop can still bring a box call. Le Mans
  Ultimate's forecast, which only marks the plans, has not been read from a
  live game: its field names come from other tools' reading of the game.
- **The game quieter during calls has not been tried with a game running yet.**
  Reading the Windows volume mixer has been checked on the sim PC (every
  program's sound session listed, nothing changed); lowering and putting back
  have been tried only with a stand-in mixer in the tests. Please say if the
  game stays quiet, does not get quieter, or something else changes. If
  Discord (or another program) is set to lower other apps while someone talks,
  the two can interact: a change it makes to the game during a call counts as
  yours, so the app leaves the game where Discord put it.
- The spoken gap and fastest sector calls have been tried only in the simulator
  and against stand-ins for the games. See
  [docs/STRATEGY.md](docs/STRATEGY.md#the-spoken-calls).
- The Piper voice has been checked by tests and by writing calls to WAV files,
  and samples made by its own voice program were listened to and approved. It
  has not yet been used in a race. It takes about 0.1 to 0.6 s to make a call before
  saying it. If its helper hangs, it is started again about 8 s
  after its current line should have ended, and says the calls still true then.
- If a game update changes the shared-memory layout, the reader must be updated.
  The Le Mans Ultimate reader refuses to run if the memory is smaller than it
  expects; the iRacing reader refuses a layout it does not know.
- **iRacing has not been checked in the real sim.** Until it is, treat every
  iRacing figure as unconfirmed. Among the least certain: whether the track map
  comes out mirrored, lap counts at the start, and lap times at the line. With iRacing,
  the map appears only after one clean lap of your car, there is no tyre wear
  rate (iRacing measures wear in the pits only), and pit timing is the app's
  own assumption. See [docs/IRACING.md](docs/IRACING.md).

Four questions about how the app should behave are still open. They are known
and not yet decided:

- **A cheaper "Pit now" can interrupt the countdown.** With no plan locked, the
  voice follows the recommended plan. If "Pit now" becomes the recommendation
  part-way through a countdown, you can hear "Box in 3 laps." and then "Box this
  lap." for an earlier lap. Lock a plan to keep the countdown fixed.
- **A withdrawn countdown is not cancelled aloud.** If the stop that was being
  counted down goes away or moves later, nothing is said about it. Only the
  screens change.
- **Gaps can differ from the game's by a few seconds.** The app works a gap out
  with the pace of the car behind; the game's timing uses the car ahead. In the
  replayed race the two differed by a median of about 3 s. In a Le Mans
  Ultimate race the cars of your class on the same lap now use the game's own
  gaps; other classes, cars a lap or more apart and iRacing keep the app's.
- **Gaps on lap 2 swing more than the game's.** On the second lap of a race the
  gaps shown move about more than the game's own timing does (where the app's
  own figure is used).

[docs/STRATEGY.md](docs/STRATEGY.md#known-limits) has more on each.

## Documentation

| File | What it covers |
|---|---|
| [docs/USER-MANUAL.md](docs/USER-MANUAL.md) | For drivers: installing, the first race, every screen and call, how the plans work, options, troubleshooting. |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How the parts fit together, and the project layout. |
| [docs/API.md](docs/API.md) | The web endpoints the pages use. |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | Working on the code and running the tests. |
| [docs/STRATEGY.md](docs/STRATEGY.md) | How rates, race length, plans, the recommendation, the fuel ratio, where you come out, the undercut, driver swaps, the weather and the tyre crossover are worked out, and the rules for every spoken call. |
| [docs/LE-MANS-ULTIMATE.md](docs/LE-MANS-ULTIMATE.md) | The Le Mans Ultimate reader, what has been checked live, and the freeze investigation. |
| [docs/IRACING.md](docs/IRACING.md) | The iRacing reader, its quirks, `--source auto`, and the list to check in the real sim. |
| [docs/PACKAGING.md](docs/PACKAGING.md) | Building the tester zip and publishing a release. |
| [docs/AUTO-UPDATE-PLAN.md](docs/AUTO-UPDATE-PLAN.md) | Updates (0.7.0): the design as built, never while a game runs, what is checked instead of a signature, settings and logs kept, the trial start and the way back. |
| [docs/STOPS-AND-LEARNING-PLAN.md](docs/STOPS-AND-LEARNING-PLAN.md) | Plan, mostly built (for 0.7.3): recording every car's stops, the verdicts, the cover fix, checking them against Le Mans Ultimate's results files and learning pit times per class and track are in; the Stops screen is not yet, and two of its rules are left for a later release. |
| [docs/TOUCH-TABS-PLAN.md](docs/TOUCH-TABS-PLAN.md) | Plan, built for 0.7.3: big touch tabs (Main, Pit, Stops, Review) on every screen, usable while driving; the main screen fitted to one screen (all at once or a window at a time, with arrows and the Screen choice); the pit screen on a short screen. The checks on real devices are still to do. |
| [docs/RACE-PLAN-PLAN.md](docs/RACE-PLAN-PLAN.md) | Plan, built for 0.7.3: the plan the engineer follows in the race, and the practice data run with its car book. Its Race plan page (`/plan`) is superseded: replaced by the start window's Race Day Brief and Execute Race Plan on Main (see the user manual's [Race Day Brief](docs/USER-MANUAL.md#race-day-brief)). |
| [docs/TEAM-LINK-PLAN.md](docs/TEAM-LINK-PLAN.md) | Plan, not built yet (0.8.x): a team link for up to 4 teammates in different houses, started with a share code, approved at every end, encrypted end to end. |
| [docs/TRACK-CORNERS.md](docs/TRACK-CORNERS.md) | Research, and where Track Guide Mode's corner names and tips come from (the app reads its own packed copy, `race_engineer/web/track-corners.json`, not this file): every Le Mans Ultimate track and layout with its corner numbers, names, directions and rough distances from the line, and short driving notes per corner from public lap-guide videos, in our own words. |
| [CHANGELOG.md](CHANGELOG.md) | What changed in each version. |

## Roadmap

- **Check the iRacing reader in the real sim:** written (`--source iracing`, and
  `auto`) from the public iRacing SDK and tested against a stand-in. See the list
  in [docs/IRACING.md](docs/IRACING.md#checking-it-against-the-live-sim).
- **iRacing tyre wear per stint:** an estimate from the tread before and after
  each stop. Not built; to be decided.
- **Per-side (two-tyre) strategy in the race:** the Race Day Brief plans a
  pair or one tyre at a stop from each corner's practice wear, Ask Bernie can
  give one, and the race follows a saved plan's part changes (re-planning
  them from the live wear when the plan is re-worked). The race's own plans,
  with no saved plan, still change four tyres at a time.
- **The Race Day Brief before a real race:** use it with a real calendar race
  and practice data, check the brief and the reminders in a real practice and
  qualifying, find out whether Le Mans Ultimate lets the fuel be changed after
  qualifying, and see how close the "if wet" fill's estimate comes to a real
  wet stop.
- **Things not yet seen live with Le Mans Ultimate:** whether the game fills other cars' fuel, tyre wear, dents and pit states, and the message lines the stops are judged from; the track limits points, the count-lap flag on a cut lap, a tyre change at a real stop, a lap-limited race, a standing start, other classes (Hypercar, LMP2, LMP3,
  GTE) and multi-class gaps, a car without virtual energy, and a second real race
  with the fixes from 0.2.0. See [Status](#status).
- **Settle the freeze question** (see [Known issues](#known-issues)).
- **Rain in a real race:** check the weather, the tyre kinds and the crossover
  against the live games, and tune the thresholds from the lap logs.
- **Damage in a real race:** check Le Mans Ultimate's damage and repair figures,
  and iRacing's incident points and repair times, against a real spin or
  contact.
- **The game's forecast on a live game:** one read of Le Mans Ultimate's
  `/rest/sessions/weather` outside a race, to check its field names, the scale
  of the chance of rain and whether its points run on the session's clock.
- **Updates, after 0.7.0:** try a real update from 0.7.0 to the next version
  on a tester's PC (built and tested so far with a fake release on this PC
  only). Signed releases are left for later. See
  [docs/AUTO-UPDATE-PLAN.md](docs/AUTO-UPDATE-PLAN.md).
- **Code signing** for the packaged build, so Windows stops warning about it. See
  [docs/PACKAGING.md](docs/PACKAGING.md).

## License

MIT. See [LICENSE](LICENSE). You may use, change and share it, including in
other projects, as long as the licence notice stays with it. It comes with no
warranty.

**The voice, and what it is made of**, are other people's work under their own
licences. The full list, with every licence text and where to get the source,
is [packaging/THIRD-PARTY-NOTICES.txt](packaging/THIRD-PARTY-NOTICES.txt), with
the texts in [packaging/licences](packaging/licences); the packaged zip carries
both.

- **The voice**: Piper's en_GB-vctk-medium (Open Home Foundation / Rhasspy),
  from the [Piper voices on Hugging Face](https://huggingface.co/rhasspy/piper-voices),
  shipped with its MODEL_CARD. It was trained on two datasets under
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/):
  - **VCTK** (the speakers): Yamagishi, Junichi; Veaux, Christophe; MacDonald,
    Kirsten (2019). *CSTR VCTK Corpus: English Multi-speaker Corpus for CSTR
    Voice Cloning Toolkit (version 0.92)*. University of Edinburgh, The Centre
    for Speech Technology Research (CSTR).
    [doi:10.7488/ds/2645](https://doi.org/10.7488/ds/2645).
  - **Hi-Fi TTS** (the base model, reader 92): Bakhturina, Evelina; Lavrukhin,
    Vitaly; Ginsburg, Boris; Zhang, Yang (2021). *Hi-Fi Multi-Speaker English
    TTS Dataset*. Interspeech 2021. <https://www.openslr.org/109/>.
- **sherpa-onnx** 1.13.8, the speech engine: Apache 2.0. Inside it, **ONNX
  Runtime** 1.28.2 (MIT, with its own ThirdPartyNotices.txt in the zip) and
  smaller parts listed in the notices, each at the version built in, with its
  copyright lines and licence text.
- **espeak-ng**, which turns words into phonemes inside sherpa-onnx: GNU GPL
  version 3 or later. So the voice helper program, `voice\RaceEngineerVoice.exe`,
  is distributed under the GPL 3 as a whole. Its source is all online, and the
  notices say where: this repository at the release's tag (for example
  `v0.6.0`), sherpa-onnx at `v1.13.8`, and the exact espeak-ng commit and data
  it uses. It is a **separate program**: `RaceEngineer.exe` (MIT) only starts it
  and sends it the words through a pipe.
- **The Claude link's packages**, inside `RaceEngineer.exe` since 0.5.0:
  Anthropic's `anthropic` 2.20.0 (Apache 2.0) and the packages it uses (MIT,
  BSD, Apache 2.0 and PSF licences), each listed in the notices at its exact
  version with its own licence text.

Le Mans Ultimate and iRacing are trademarks of their owners. This project is not
made or endorsed by either of them; it only reads the telemetry each game
publishes for tools like this.
