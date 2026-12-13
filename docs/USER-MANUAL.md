# Race engineer: user manual

This manual is for drivers. It says how to install the race engineer, start it,
read its screens and use its plans in a race. You do not need to know any code.

Developers: see [ARCHITECTURE.md](ARCHITECTURE.md),
[DEVELOPMENT.md](DEVELOPMENT.md) and [API.md](API.md). The exact rules behind
every number are in [STRATEGY.md](STRATEGY.md).

## Contents

- [What it is](#what-it-is)
- [What it never does](#what-it-never-does)
- [Install](#install)
- [Your first race](#your-first-race)
- [The main screen](#the-main-screen)
- [The pit screen](#the-pit-screen)
- [The review page](#the-review-page)
- [Spoken pit calls](#spoken-pit-calls)
- [Choosing the engineer's voice](#choosing-the-engineers-voice)
- [How the plans work](#how-the-plans-work)
- [Adding your Claude key](#adding-your-claude-key)
- [Options](#options)
- [iRacing notes](#iracing-notes)
- [Troubleshooting](#troubleshooting)
- [Privacy and safety](#privacy-and-safety)
- [Known limits](#known-limits)
- [Credits](#credits)

## What it is

A second screen for the sim racing games Le Mans Ultimate and iRacing. It runs
on the PC that runs the game and reads the game's live data. You open its
screens in a web browser: on the same PC, on a tablet, or on another PC on your
home network. Nothing is installed on the tablet or the other PC.

It shows:

- fuel and virtual energy: what you use a lap, laps left, and which runs out
  first;
- tyre wear per lap, laps to the wear limit and new sets left;
- up to three pit plans (A, B, C), one marked as recommended, and a countdown
  to the stop once you lock one;
- for Le Mans Ultimate cars with a fuel ratio (the GT3): the fuel ratio to set;
- where you come out after each stop ("out P14 est.");
- an undercut on the car ahead, or the risk of one from the car behind;
- driver swaps in team races;
- timing and gaps, a track map with stopped cars marked, and a page of past
  laps.

It also says the pit calls out loud through the PC's speakers or headset, in a
natural British voice that runs on your PC, always with "box" wording: "Box
next lap.", "Box this lap." In a race it also says the
gaps to the cars just ahead and behind in your class once a lap, when more than
1 second, and in any session your new best sector times ("Fastest sector 2,
31.42.").

All the working-out is done on your PC. You do not need an account, an API key
or an internet connection. (There is an optional link to Claude that only adds a
written opinion on which plan to pick. It is built into the download since
0.5.0 but does nothing until you add your own key, and nothing else in this
manual needs it: see [Adding your Claude key](#adding-your-claude-key).)

Le Mans Ultimate support has been checked in the real game. **iRacing support
is a beta**: it has not been checked in the real sim yet (see
[iRacing notes](#iracing-notes)).

## What it never does

- **It only reads the game.** It reads the data each game publishes for tools
  like this, read-only. It never writes to the game, never changes the game's
  pit menu, and installs nothing into the game.
- With Le Mans Ultimate it also asks the game's own local web page (port 6397)
  for a few extras, such as the pit menu settings. It only ever asks; it never
  sends anything that changes the game. `--no-web-api` turns this off.
- With iRacing it never sends the SDK messages that change things in the sim.
- It never needs an account or an API key, and sends nothing over the internet
  (the optional Claude link aside, and only once you have added a key).
- It never changes your pit menu. When the app wants a setting changed (a fuel
  ratio, the next driver), it tells you, and you set it in the game.

## Install

You need Windows 10 or 11 (64-bit) and Le Mans Ultimate or iRacing.

### Download the app

1. Go to the Releases page of the project on GitHub:
   <https://github.com/yiddifliddo/race-pitwall/releases>
2. Under the newest release, open **Assets** and download
   `RaceEngineer-<version>.zip`.
3. Right-click the zip, choose **Extract All**, and unzip it somewhere you own,
   for example your Desktop or Documents. **Not Program Files**: the app keeps
   its lap logs and track maps next to itself, and Windows does not let it
   write there.
4. In the unzipped folder, double-click `RaceEngineer.exe`.

The zip is about 100 MB. Most of that is the engineer's voice, in the `voice`
folder: keep it next to `RaceEngineer.exe`, or the calls are said in Windows'
own voice instead (see
[Choosing the engineer's voice](#choosing-the-engineers-voice)).

Two Windows messages can come up the first time:

- **"Windows protected your PC"** (SmartScreen): click **More info**, then
  **Run anyway**. The test build is not signed, so Windows does not know it
  yet.
- **Windows Firewall** asks about network access: tick **Private networks** and
  allow it. That lets a tablet or another PC open the screens. If you only use
  this PC, you can cancel; the screens still work on this PC.

**Which version has what.** Use 0.5.0, the latest: the optional Claude link
works in the download, with `Set up Claude link.bat` to add your key. 0.4.0
added the British Piper voice and the spoken gaps and fastest sectors. 0.3.0
brought iRacing support
(beta), the fuel ratio, where you come out, the undercut and driver swaps. The
older 0.2.0 zip follows Le Mans Ultimate only and has none of those. The
[CHANGELOG](../CHANGELOG.md) lists what each version has.

### Le Mans Ultimate: one setting

In the game's settings, switch on **"Enable external plugins"**. Without it the
game does not publish its data, and the app keeps saying it is waiting for Le
Mans Ultimate. iRacing needs no setting.

### Running from source instead

If you would rather not run a downloaded program, run the app from its source
code. It needs Python and nothing else.

1. Install Python 3.13 from python.org. Tick **"Add python.exe to PATH"** in the
   installer.
2. On the GitHub page (<https://github.com/yiddifliddo/race-pitwall>), choose
   **Code > Download ZIP** and unzip it, or with git:

   ```powershell
   git clone https://github.com/yiddifliddo/race-pitwall.git
   ```

3. Open PowerShell in that folder and start it:

   ```powershell
   python run.py --source auto --lan
   ```

From source, the app starts the demo race unless you give `--source`, and allows
only this PC unless you give `--lan`. Run it from the project folder: its logs
and maps are kept in the folder you start it from. Windows may ask whether to
allow Python on private networks; allow it, as above.

**The British voice, from source (optional).** The app itself needs nothing but
Python. Without this step the calls are said in Windows' own voice. To get the
Piper voice the downloaded app has, run this once in the project folder (it
needs the internet once, about 100 MB):

```powershell
python tools/setup_voice.py
```

It makes a separate Python environment for the voice (`.venv-voice`) with the
speech engine, downloads the voice from the official Piper voices on Hugging
Face, checks the files, gets the voice ready in `voices\en_GB-vctk-medium`, and
checks it works by writing one line to a file (nothing is played). Both folders
stay in the project folder and are never added to git. Start the app as usual:
it finds the voice by itself. Run the command again to repair a broken set-up,
or with `--force` to start it again from nothing.

### Updating to a new version

New versions are listed on the
[Releases page](https://github.com/yiddifliddo/race-pitwall/releases). The
[CHANGELOG](../CHANGELOG.md) says what each one changes. Update between
sessions, not during a race: the app starts its working-out again from nothing
when it restarts.

**The downloaded app:**

1. Close the old app's black window. Only one copy can use port 8765 at a time.
2. Download the new `RaceEngineer-<version>.zip` and unzip it into a **new**
   folder. Do not unzip it over the old one.
3. To keep what the old copy recorded, copy its `tracks` folder (the track maps)
   and, if you want your past laps on the review page, its `logs` folder into
   the new folder, next to `RaceEngineer.exe`. Without `tracks` the app records
   each map again from your first clean lap. To keep the voice you picked on
   the main page, copy `settings.json` across too.
4. Start the new `RaceEngineer.exe`. Its first line shows the new version, for
   example `Race engineer 0.5.0 (...)`. SmartScreen and the firewall may ask
   again, because Windows sees a new program; answer as the first time. A
   Claude key you added before is kept: it is saved for your Windows user, not
   in the app's folder.
5. On the tablet or other PC, reload the screens. The addresses stay the same.

When the new copy works, you can delete the old folder.

**From source:** stop the app (press Ctrl+C in its window, or close it), get the
new code, and start it again:

```powershell
git pull
```

```powershell
python run.py --source auto --lan
```

If you downloaded the source as a zip instead, download the new zip, unzip it
to a new folder, and copy `tracks` and `logs` across as above.

If the new copy says the port is busy, the old one is still running: see
[The port is busy](#the-port-is-busy).

## Your first race

### 1. Start the game and the app

Start them in either order. With the downloaded app (or `--source auto`), the
app finds Le Mans Ultimate or iRacing by itself, whichever is running. If both
are running, it uses Le Mans Ultimate, unless only iRacing has a session loaded.

Keep the black window open while you race. Close it to stop the app.

### 2. The addresses it prints

The black window says where to open the screens, for example:

```text
Race engineer 0.5.0 (live Le Mans Ultimate or iRacing, whichever is running)
Race engineer is running.
  On this PC:       http://localhost:8765
  From another PC:  http://192.168.1.50:8765
  Pit screen there: http://192.168.1.50:8765/pit
  If the other PC cannot connect, allow this program through Windows Firewall for private networks.
Claude link: no key - add one on the main page or double-click "Set up Claude link.bat"
Pit screen for driving: /pit   Spoken pit calls: on
Voice: Piper p254 (Surrey male), speed 0.85
```

Your PC's address will be different from 192.168.1.50. Until a game is running it also prints what it is waiting for, for example
"Waiting for Le Mans Ultimate or iRacing. Start one, then join a session." The
"Claude link" line is normal: the strategy works without it. Once you have
added a key it says "ready (saved key)" (from source it may say "package not
installed" instead; see [Adding your Claude key](#adding-your-claude-key)).
The "Voice" line says "Windows voice" instead when the Piper voice is not
there, with the reason.

### 3. Open the screens

| Where | Type into the browser |
|---|---|
| This PC | `http://localhost:8765` |
| A tablet, phone or another PC | The "From another PC" address, for example `http://192.168.1.50:8765` |
| The pit screen there | The same with `/pit` on the end, for example `http://192.168.1.50:8765/pit` |

The other device must be on the same home network. The main screen also shows
the address at the top right ("Other PCs: http://192.168.1.50:8765/pit"), so you
can read it off later. The address can change if your router gives the PC a new
one.

There are three pages:

| Address | What it is |
|---|---|
| `/` | The main screen: map, fuel, tyres, plans, timing. |
| `/pit` | The pit screen: one big instruction for driving, and big buttons. |
| `/review` | Past laps and tyre wear. |

A good set-up is the pit screen on a tablet or spare monitor you can see while
driving, and the main screen wherever you like.

### 4. Drive one clean lap

Until there is data the screens show what the app is waiting for. Once you are
in the car, fuel and energy show at once, with an early estimate of what you use
a lap. **The plans need one clean lap**: the opening lap of a session and the
first lap the app sees do not count, nor do laps through the pits or under a
full-course yellow. Until then the strategy panel says "No plans yet: need one
clean lap."

### The demo race (no game needed)

To try the screens without a game, double-click **"Demo race (no game
needed).bat"** in the app folder. It runs a made-up two-hour race with three
classes at 20 times real speed, with the spoken calls off, and lets a tablet
connect. From source, `python run.py` runs the same demo race on this PC only
(add `--lan` for a tablet). About 20 seconds after the demo race finishes, a new
one starts.

## The main screen

Address `/`. It updates four times a second.

### The top bar

- **Track**, **Time left** on the session clock, **Lap** (the lap you are on),
  **Position** (overall, then your place in your class).
- The flag: "Green", "Yellow: sector 2" (a local yellow), "Full course yellow",
  or "Finished".
- Messages: what the app is waiting for (amber), "Data stopped: ..." or "No data
  from the app" (red; see [Troubleshooting](#troubleshooting)).
- "Other PCs: ..." the address to use on another device, or "This PC only".
- Links to the pit screen and the review page.

### The locked-plan banner

When you lock a plan, a banner appears across the top:

- "Locked plan: Run long" and the countdown: "Box in 4 laps", "Box next lap",
  "BOX THIS LAP" (the banner turns amber), "BOX NOW", "In the pits", or "No more
  stops".
- What to take at the stop: "Fuel +40 L · Energy to 85% · Keep tyres · about
  67 s · out P14 est.", with "Driver change: Test Driver 2" first at a swap
  stop. For a fuel-ratio car: "Energy to 85% · Fuel ratio 0.95 (81 L)".
- The later stops ("Then stops on lap 44, 66" or "Then to the finish"), and the
  saving target on a saving plan.
- A red warning when something is wrong, for example "Cannot reach lap 13 on the
  fuel you have. Box by the end of lap 12."
- "Plan B (Pit now) is now about 15 s quicker on estimate.", with a button to
  switch, when another plan has become clearly quicker.
- **Unlock plan** clears the lock.

### Track map and incidents (left)

- The map is drawn from where the cars have been (see [The map](#the-map)).
  Cars are dots in their class colour; your car is the larger white dot. Cars in
  the pits are faded. Hover over a car for its number, driver, class, place and
  speed in mph.
- A sector under a local yellow is lit amber.
- A car stopped on track is marked with a numbered amber circle (filled while it
  is still stopped). The **Incidents** panel lists the last four, and names a
  "hot spot" where two or more have happened.

### Fuel and energy (middle)

- A chip: **OK** (half a lap or more in hand at the finish), **Tight** (less
  than half a lap in hand), **Stop needed**, **No data**, or **Finished**.
- Big: laps left, and "limited by fuel" or "limited by energy" (whichever runs
  out first).
- One line of advice, for example "No stop needed. 9.1 laps in hand on fuel." or
  "Pit within 5 laps (energy limited)."
- **Fuel ratio** (Le Mans Ultimate fuel-ratio cars only): "Fuel ratio: set 0.90 ·
  needs 0.95", with a warning in red when the setting is too low (see
  [The fuel ratio](#the-fuel-ratio-le-mans-ultimate)).
- Six tiles: **Burn rate** in litres a lap ("provisional" before a whole lap,
  "from 2 laps" until there are three, and last lap's figure); **Fuel in tank**;
  **Virtual energy** (% left, % a lap and laps left; "n/a" for a car without
  it); **Laps to finish** and the lap time the race is planned on (with "from
  earlier sessions", "class best so far" or "your only lap" when it is not yet
  your own laps); **Fuel to finish** (litres spare, or short); **Pit window**
  ("None", "Now", or "≤ 5 laps", and stops to go).

### Tyres (middle)

- Each wheel's tread left in percent (100 = new), with its wear a lap, or "wear
  rate: measuring" until two clean laps have been driven on it. The bar turns
  amber under 50% and red near the limit.
- "Set 1 · 8 laps on this set · FL reaches the 25% limit in 31 laps".
- New sets left: "New tyres left: 8 (2 full sets) · from the game" when Le Mans
  Ultimate says, else "Sets left: 3 of 4" counted against `--tyre-sets`.
- A tyre with no tread left shows as failed: "FL has no tread left: punctured or
  destroyed. Pit for tyres."

### Voice (middle)

Under Tyres. It is there from the moment the app starts, also while it is still
waiting for a game, so you can pick and test the voice before you drive:

- **On** or **Off**: whether the calls are spoken. It is switched on the pit
  screen, not here.
- Whether the Piper voice is ready: "Piper loaded", "Piper loading…", "Piper
  stopped", or "Piper loads when the voice is on".
- **Voice**: Piper p254, p226, p232 or p228, or the Windows voice. **Speed**:
  0.75, 0.85 or 1.0. **Test voice** says "Race engineer voice check. Box this
  lap." in the voice chosen.
- A note when something is not right, for example "Using the Windows voice for
  now: the voice helper is loading."

See [Choosing the engineer's voice](#choosing-the-engineers-voice).

### Claude link (middle)

Under Voice. A small panel for the optional Claude link (in the download since
0.5.0, and from source). The panel is hidden when the app was started with
`--no-claude`, since there is nothing to set up then. Otherwise it says how the
link stands, in plain words:

- "Claude's package not installed: run python tools/setup_claude.py" (from
  source only: the download has it built in).
- "No key yet".
- "Ready (saved key)", or "Ready (key in this app's environment)" or "Ready
  (Claude sign-in)".
- "Last call failed: ..." with the reason, for example "Claude unreachable (no
  internet?)", "No credit on the Claude Console account - add some at
  platform.claude.com" or "Claude's package is too old: run python -m pip
  install -U anthropic". The strategy panel shows the calculated plans
  meanwhile.

On the PC running the app it also has **Add key** (or **Change key**),
**Remove saved key** and a link to get a key. See
[Adding your Claude key](#adding-your-claude-key). On another PC or tablet it
shows the status only.

### Drivers (middle, team races only)

Shown only when there are two or more drivers (see
[Driver swaps](#driver-swaps-and-the-options-for-race-rules)):

- "Driving: Test Driver · in the car 1:12 of 2:00 max".
- A table: each driver's time **Driven**, **Planned** by the finish on the plan
  being followed, and their **Fair share**. Times are hours:minutes.
- Which plan the planned times are on, any rule a plan breaks (in red, for
  example "Test Driver 3 is 12 min short of the minimum."), and the pit-menu
  advice ("Set DRIVER to Test Driver 2 in the pit menu.").
- The rules in force: the minimum, how the driving is shared, the swap time
  (assumed or from the game) and where the team list came from.

### Strategy (right)

- A chip, **Calculated** (the app's own pick) or **Claude** (only with the
  optional link), and the headline: the recommended plan, or "BOX NOW", "In the
  pits", "Finished: 24 laps." and so on.
- **The plan cards**, A, B and C, and the undercut and cover plans U and D when
  they are on offer (purple border). Each card has:
  - its letter and name, and chips: **Recommended**, **Locked**, **Undercut** or
    **Cover**, **Tyre risk** (a set goes past the wear limit on this plan);
  - how it compares on estimate: "quickest est.", "+33 s est.", or for U and D
    sometimes "4 s quicker est.";
  - the next stop: "Next stop: end of lap 13 · energy to 92% · +4 L · keep tyres
    · about 67 s · out P7 (P7 in class) est." (a fuel-ratio car shows "ratio
    0.95" instead of litres);
  - the stops after it and the total: "Then L22 · 2 stops in all", and "save
    5.5% a lap" on a saving plan;
  - who you come out between: "Comes out 68.0 s behind #42 · 18.4 s ahead of
    #40";
  - in a team race, the swaps: "Lap 44: swap to Test Driver 2" (the first four);
  - the reason it is or is not recommended.
- **Tap a card to lock that plan.** Tap again on another card to change.
- Under the cards: the undercut risk from the car behind (amber), why there is
  no undercut on the car ahead, and the tyre fade line ("Tyre fade 0.40 s a lap
  ± 0.08 · fuel 0.020 s a lap per L (assumed) · cold tyres 1.5 s (assumed) · #93
  due lap 18, fade 0.38").
- Where the pit timing comes from: "Pit timing from the game: fuel 2.2 L/s · four
  tyres 18 s · pit lane 32 s (assumed)", or "Pit timing: assumed".

### Timing (right)

- "Class ahead #5 Test Driver 4 0.9 s, closing 0.48 s/lap · Class behind #28 ..."
  The closing rate shows once the same car has been there for two crossings of
  the line.
- The table: place, class, car number, driver, gap to the leader ("Leader",
  "+1 lap", or a dash while it is not known), last lap ("In pit" while in the
  pits), the three sector times (purple: class best, green: the car's own best)
  and pit stops. It shows the leader and the cars around you.
- At the end of the "Class ahead ... Class behind" line: "Your best sectors
  31.42 / 34.66 / 36.80", your best valid time in each sector this session (a
  dash for one not set yet). These are the times the "Fastest sector" call
  speaks about.

## The pit screen

Address `/pit`. Built to be read at a glance while driving: one big call in the
middle, three gauges and big buttons. It works on a tablet held in landscape or
portrait.

### The top bar

Lap, time left, your class place and class ("P5 Hypercar"), the flag, any message
("Waiting ...", "Data stopped ...", "No data from the app"), and a link back to
the full screen.

### The big call

Above it, small: "Locked plan: Run long", or "Recommended: plan A, Run long (not
locked)". With nothing locked, the pit screen follows the recommended plan.

| Call | When | Colour |
|---|---|---|
| "Box in 5 laps" | The stop is two or more laps away | Plain; amber border from 3 laps |
| "Box next lap" | The stop is at the end of the next lap | Amber border |
| "BOX THIS LAP" | Pit at the end of this lap | Amber |
| "BOX NOW" | The car cannot do another lap on its fuel or energy | Red |
| "BOX THIS LAP" with "The front left tyre has failed." | A tyre has failed | Red |
| "In the pits" | You are in the pit lane | White border |
| "No stop needed" | The plan has no more stops | Green border |
| "Save fuel" | No stop, but only if you use less: "No stop if you use 2.70 L a lap or less: 5% less than now." | Amber border |
| "Tyre warning" | The fuel lasts but the tyres do not, and which plan stops for tyres | Amber border |
| "No plan yet" | Still waiting for a clean lap | Plain |
| "Chequered flag", then "Finished" (or "Stopped") | The race is over | |

Under the call, when they apply:

- **"DRIVER CHANGE"** and the name of the driver who gets in (team races).
- What to take: "Energy to 85% · Fuel +40 L · NEW TYRES". For a fuel-ratio car:
  "Energy to 85% · ratio 0.95".
- Where you come out: "Out P14 (P5 in class)" with a small "est." ("Out P14"
  with one class in the race).
- A small line: "End of lap 13 · stop about 67 s · then lap 44".

Below the call is a warning row, used only when needed:

- red: every warning that applies, joined by " · ", for example "Cannot reach
  lap 13 on the fuel you have. Box by the end of lap 12.", "Fuel ratio too low:
  set 0.95", "Set DRIVER to Test Driver 2 in the pit menu.";
- amber: an undercut on offer ("Undercut #44: box lap 16, 2 laps before they're
  due. Gain about 1.8 s. Out P6, ahead of #44 after their stop."), or the risk
  of one ("Undercut risk: #12 could get ahead by boxing lap 17. Cover it: box
  lap 17.").

### The gauges

- **Fuel**: laps left on fuel, litres in the tank and litres a lap.
- **Virtual energy**: laps left on energy, % left and % a lap ("This car has no
  virtual energy" otherwise).
- **Tyres**: the worst tyre's tread, which tyre reaches the limit and when, and
  new tyres or sets left.

Each has a coloured edge: red under 2 laps, amber under 4, green otherwise.

### The buttons

- **"Lock A · Run long"** and so on, one per plan, with its pit lap, number of
  stops and how it compares ("+33 s" or "quickest"). Lock and unlock U and D the
  same way while they are on offer.
- The locked plan's button is white: "Locked: A · Run long ... tap to unlock".
- **Voice: on / off** switches the spoken calls. **Test voice** says "Race
  engineer voice check. Box this lap." even when the voice is off.
- Under the buttons: "Last call: ..." the last thing the voice said.

## The review page

Address `/review`. Every lap you drive is logged on your PC, per track and per
session, the demo race included.

- Buttons for each track you have driven.
- Averages for the track over clean laps: laps logged, best lap, fuel and energy
  a lap, and wear a lap per tyre.
- A list of sessions (start time, class, laps, best and average lap, fuel and
  energy a lap, wear per tyre, tyre sets). Tap one to see it.
- A chart of tread left per tyre, lap by lap, with pit stops as dashed lines.
- Lap by lap: lap time, place, fuel and energy used, tread and wear per tyre,
  the set, and notes ("pit stop", "yellow").

The logs are in the `logs` folder next to `RaceEngineer.exe` (from source: in
the folder you started it from). They hold your own lap data only, no driver
names.

## Spoken pit calls

The calls come out of the default speakers or headset of **the PC running the
app** (not the tablet), in the engineer's British voice (see
[Choosing the engineer's voice](#choosing-the-engineers-voice)). They follow the
locked plan, or the recommended plan when nothing is locked. The table shows
each call as it is written on screen; the figures in it are said in words
("Box in three laps.").

Two more calls are not about the stop: in a race, the gaps to the cars just
ahead and behind in your class, once a lap; and in any session, your new best
sector times. They work the same with Le Mans Ultimate, iRacing and the demo
race, and they always come after the pit calls, never in front of them.

### Every call

| Call | When it is said |
|---|---|
| "Box in 3 laps." | The stop is three laps away. Once a stint. |
| "Box next lap." | The stop is at the end of the next lap. Once a stint. |
| "Box this lap." then what to take and where you come out, for example "Energy to 85 percent. Fuel, 40 litres. New tyres. Rejoin P14." | On the lap you pit at the end of. Once a lap. |
| "Driver change." | Team races: straight after "Box this lap." at a swap stop. |
| "Box, box. Box this lap." | Three-quarters of the way round that lap. Once a lap. |
| "Box now. Not enough fuel to complete another lap." ("energy" when that runs out first) | The car cannot do another lap, with a plan locked or not. Once a lap. |
| "Fuel ratio too low. Set 0.95." | Le Mans Ultimate fuel-ratio cars: the pit menu's ratio is too low for the next stint, and the stop is three laps away or less. Once a stint. |
| "Tyre warning. The rear right is nearly at the wear limit." | The worst tyre is two laps or less from the limit (not when this lap's stop takes new tyres, nor when the race ends first). Once a set. |
| "The front left tyre has failed. Box this lap." | A tyre has failed. Once a set. |
| "Gap ahead 2.4 seconds. Gap behind 1.8 seconds." | Races only, a few seconds after you cross the line, from lap 2. The gaps to the cars one place ahead and behind in your class (the ones in the Timing panel). Each side is said only when it is more than 1 second, to a tenth: 1.0 or 1.04 is not said, 1.05 is said as 1.1. A side is left out when that car is a lap or more away, is in the pit lane, or there is none (you lead the class, or are last in it). Nothing at all when neither side is said. Not on the lap before a stop, the in-lap, the out-lap, a lap with "Box now" or a failed tyre. Once a lap. |
| "Fastest sector 2, 31.42." ("Fastest sector 3, 1 minute 2.35." from a minute) | Any session (practice, qualifying, race): you finish a sector quicker than your own best in that sector this session. Said as soon as the sector is done: sectors 1 and 2 during the lap, sector 3 at the line. Once for each new best. |

What to take is said in this order: "Energy to N percent." (if the car has
energy), then "Fuel, N litres." or "No fuel." (or "Fuel ratio 0.95." for a
fuel-ratio car, said "Fuel ratio nought point nine five."), then "New tyres."
or "Keep these tyres." once the wear rate is known. Then "Rejoin P14." with one
class in the race, or "Rejoin P5 in class." with more than one; it is left out
while it is not known.

Rules:

- A call is said only once it has stayed true for 2.5 seconds, so a plan that
  flickers for a moment says nothing.
- Each call is said once. The countdown starts again for the next stint when you
  leave the pits.
- Nothing is said in the pits, or once the chequered flag is out.
- "Box in 3 laps." needs exactly three laps: if the stop jumps from 4 laps away
  to 2, it is skipped.
- A locked undercut (U) or cover (D) gets the same countdown as any plan, and
  nothing else.
- **Pit calls first.** While a pit call is waiting its 2.5 seconds, the gap and
  sector calls wait too, and when both are due the pit call is said first.
- **Pit calls cut in.** Every pit call (the box calls, "Box now", the fuel ratio
  and tyre warnings, a failed tyre) is urgent; the gap and sector calls are
  not. An urgent call cuts off a gap or sector line that is being said, and the
  gap or sector lines still waiting are dropped. An urgent call never cuts off
  another urgent call: it waits for it to finish. A gap or sector line more than
  8 seconds old by the time it could be said is dropped.
- The gap call must be due within 12 seconds of the line, or that lap has none.
- A new best sector is said at once (no 2.5 second wait), but not if it is
  more than 10 seconds old by the time it could be said.
- The sector times are said to a hundredth. A best that would sound the same as
  the one before (35.328 after 35.329, both "35.33") is kept as your best, but
  not said.

Which sector times count, for your best and for the call:

- The first time you set in each sector in a session is not said: there is no
  best to beat yet. The calls start from the second.
- Not counted: a sector with any of it in the pit lane (the in-lap's last
  sector, the out-lap's first, a whole lap through the pits), under a
  full-course yellow, before the racing starts (the grid, the formation lap and
  the first seconds after the green), or on a lap Le Mans Ultimate marks
  invalid. Nor a reading that cannot be right (0 or less, or under 30% of your
  usual time for that sector).
- iRacing gives no "lap invalid" signal, so there a sector driven off track can
  still be called (see [iRacing notes](#iracing-notes)).
- Your bests start again with each new session.

### An example stop

Plan A locked, a stop at the end of lap 13, in a race with three classes:

| Where you are | What you hear |
|---|---|
| Start of lap 10 | "Box in 3 laps." then "Gap ahead 2.4 seconds. Gap behind 1.8 seconds." |
| Start of lap 11 | "Gap ahead 2.1 seconds." (the car behind is within 1 second, so only the car ahead) |
| Lap 11, at the end of sector 2 | "Fastest sector 2, 34.66." (if it beats your best sector 2 so far) |
| Start of lap 12 | "Box next lap." (no gaps on this lap) |
| Start of lap 13 | "Box this lap. Energy to 92 percent. Fuel, 4 litres. Keep these tyres. Rejoin P7 in class." (no gaps) |
| Three-quarters round lap 13 | "Box, box. Box this lap." |
| In the pits | Nothing |
| The out-lap (lap 14) | No gaps. The countdown starts again for the next stop. |
| Start of lap 15 | The gaps again, if more than 1 second. |

A Le Mans Ultimate GT3 with its fuel ratio set too low would also hear "Fuel
ratio too low. Set 0.95." from lap 10, and on lap 13 "Box this lap. Energy to 85
percent. Fuel ratio 0.95. Keep these tyres. Rejoin P14." In a team race, at a
swap stop: "Box this lap. Driver change. Energy to 100 percent. ..."

### Voice on and off

- On by default with a live game; off in the demo race.
- `--voice on` or `--voice off` when you start the app (see [Options](#options)).
- `--gap-calls off` stops the gap call, and `--sector-calls off` the fastest
  sector call; the pit calls stay. Both are on by default, and say nothing while
  the voice is off.
- In the demo race at its normal 20 times speed a lap lasts a few seconds, so
  with `--voice on` the gap and sector calls fall behind the screen. Use
  `--speed 1`, or switch them off, to hear the calls in step.
- The **Voice** button on the pit screen switches it until the app is closed.
  The main screen's Voice panel shows whether it is on.
- **Test voice** on the pit screen, or on the main screen's Voice panel, checks
  your sound.

## Choosing the engineer's voice

The calls are said by **Piper**, a natural-sounding British voice that runs on
your PC: no internet, no account. It is built into the downloaded app (the
`voice` folder). From source it needs one set-up command (see
[Running from source instead](#running-from-source-instead)).

**The default** is the Piper voice, speaker **p254** (a Surrey male), at speed
**0.85**, a little slower than the voice's own speed, so the calls are easy to
follow while driving.

### Picking the voice and speed

On the main screen's **Voice** panel (under Tyres):

| Voice | What it is |
|---|---|
| Piper p254 · Surrey male | The default. |
| Piper p226 · Surrey male | Another Surrey male voice. |
| Piper p232 · Southern English male | |
| Piper p228 · Southern English female | |
| Windows voice | Windows' own voice, the one the app used before. |

**Speed**: 0.75 (slower), 0.85 (the default) or 1.0 (the voice's own speed).
The speed works for the Windows voice too.

A choice takes effect at once. Press **Test voice** to hear it ("Race engineer
voice check. Box this lap."). The choice is kept for the next start in
`settings.json`, next to the `logs` folder (next to `RaceEngineer.exe`; from
source, in the folder you start it from).

The Piper voices are only offered when the Piper voice is there. The panel
shows as soon as the app starts, also while it waits for a game. To fix the
voice for one start, use the options: `--voice-engine`,
`--voice-speaker` and `--voice-speed` (see [Options](#options)). An option
given when you start the app wins over the choice saved from the page.

### When the Windows voice says the calls instead

The Piper voice runs as a separate program next to the app. If it cannot say a
call, that call is said in the Windows voice instead, so **a box call is never
lost**. The Voice panel then says why, for example "Using the Windows voice for
now: the voice helper is loading." This happens when:

- the Piper voice is not there: the `voice` folder is missing from the
  downloaded app, or from source `python tools/setup_voice.py` has not been
  run;
- it is still loading: it takes about a second when the app starts with the
  voice on, or when you pick Piper on the page;
- it did not get ready within 10 seconds, stopped, stopped answering, or
  stopped saying the calls it was given;
- it could not say one call.

The note goes as soon as Piper is ready again and the Windows voice has
finished its calls. The app starts the Piper voice again by itself, at most once a minute. Only one
voice talks at a time, and the calls keep their order: while the Windows voice
still has calls to say, new calls wait behind them, and it waits while Piper
finishes its own.

### How figures are said

The calls are said with figures in words, the British race-radio way. The
screens, and "Last call:" on the pit screen, keep the figures.

| On screen | Said |
|---|---|
| "Box in 3 laps." | "Box in three laps." |
| "Fuel, 64 litres." | "Fuel, sixty-four litres." |
| "Fuel, 120 litres." | "Fuel, one hundred and twenty litres." |
| "Energy to 85 percent." | "Energy to eighty-five percent." |
| "Fuel ratio 0.95." | "Fuel ratio nought point nine five." |
| "Rejoin P14." | "Rejoin P fourteen." |
| "Gap ahead 2.4 seconds." | "Gap ahead two point four seconds." |
| "Fastest sector 2, 31.42." | "Fastest sector two, thirty-one point four two." |
| "Fastest sector 3, 1 minute 2.35." | "Fastest sector three, one minute two point three five." |
| "#93" | "car ninety-three" |

Zero is "nought". After the point each figure is said on its own, a nought
among them too ("1.05" is "one point nought five"), but noughts at the end are
not said ("1.20" is "one point two", "8.0" is "eight").

## How the plans work

This is the short version. [STRATEGY.md](STRATEGY.md) has every rule and number.

### Fuel and energy per lap, from your own laps

The app watches what you use on each clean lap: not the opening lap, not a lap
through the pits, not a lap under a full-course yellow. The figure it plans on
is the middle value of your last five clean laps, so one odd lap (a spin,
traffic) does not move it. Before your first clean lap it makes an early
estimate from the lap in progress, marked "provisional".

Laps left = what is in the car ÷ what you use a lap, for fuel and for energy.
The lower one limits you.

### Tyres

Wear per lap needs two clean laps on a set. A tyre is taken as finished at 25%
tread (fixed). A tyre under 2% has failed. The plans always change all four
tyres together. A stop takes new tyres when the set would go past 25% before the
next stop and a set is left, or when the plan is about tyres ("Stop for tyres",
"Fresh tyres early", an undercut).

### Race length

A timed race ends when the leader first crosses the line after the clock runs
out; you finish the next time you cross the line. So the app forecasts where the
leader will be, not just you. Close to a lap boundary it holds the higher count:
a lap of fuel too many costs a little; a lap too few ends your race. A lap limit
works the same way.

### Plans A, B and C

Each plan walks the rest of the race lap by lap on your real numbers.

- **A: Run long.** Stay out as long as the car allows, then full stints. "Run to
  the finish" when no stop is needed.
- **B: Pit now.** Stop at the end of this lap, when that gives different stops.
- **C:** the first that applies: **Stop for tyres** (when the tyres will not
  last and a set is left), **Save to cut a stop** (lift and coast a set % a lap
  to make it on one stop fewer, up to 12%), or **Fresh tyres early** (the same
  stops, with new tyres at the next one).

Every stop keeps 0.15 of a lap of fuel and energy in hand, because the burn
changes a little from lap to lap. Each stop fills only what the rest of the race
needs plus a lap and a half spare, up to a full tank or battery.

Each stop's time is an estimate: 32 s for the pit lane (assumed), plus the time
standing for fuel and energy (whichever takes longer) and 18 s for four tyres.
With Le Mans Ultimate the app uses the game's own refuelling and tyre times.

**The recommended plan** is the cheapest on estimate, with some sense added:
plans within 10 s count as a tie and the one that stops latest wins; "Pit now"
is not recommended while waiting a lap costs next to nothing; a plan that runs
tyres until they fail is not recommended if another avoids it.

### Locking a plan

Tap a plan card on the main screen, or a "Lock" button on the pit screen. The
locked plan is worked out again on every update from your live numbers, and the
pit screen and voice count down to its stop. If you can no longer reach the
planned lap, it warns you and moves the stop earlier. If you miss the stop, it
says so and moves it to this lap. After the stop, the rest of the race is
planned as full stints. With nothing locked, the screens and the voice follow
the recommended plan, which can change.

**Lock a plan in a race.** It keeps the countdown steady.

### The fuel ratio (Le Mans Ultimate)

**What it is.** Le Mans Ultimate cars with virtual energy, such as the GT3, have
no fuel item in the pit menu. You set **VIRTUAL ENERGY** (the energy target)
and **FUEL RATIO**. At the stop the game fills the tank to energy target × fuel
ratio, in litres. It never fills past the tank and never takes fuel out. For
example 100% at ratio 0.96 is 96 L.

If the ratio is too low, the fuel runs out before the energy. If it is too high,
you carry fuel you do not need.

**How the app works it out from your driving.** On each clean lap it divides the
litres you used by the energy you used: litres per 1% of energy. "Measured" is
the middle of your last five laps. The ratio a stint **needs** is your
thirstiest of those five laps (so your own driving style counts), rounded up to
the menu's 0.01 steps, and raised if need be so the fuel lasts 0.15 of a lap
longer than the energy. It is never above the top of the menu (1.20) or above
the ratio that already fills the tank.

Example at Watkins Glen: 2.84 L and 3.02% a lap is 0.94 L per 1%. With the
margin, the app asks for **0.95**.

**What to set.** Before each stop, in the game's pit menu, set VIRTUAL ENERGY to
the energy target and FUEL RATIO to the ratio the app gives for that stop:

- the plan card's "energy to 85% · ratio 0.95";
- the pit screen's "Energy to 85% · ratio 0.95";
- the voice: "Energy to 85 percent. Fuel ratio 0.95."

The main screen shows "Fuel ratio: set 0.90 · needs 0.95". When the setting is
too low it says so in red, for example "Fuel runs out 1.6 laps before energy. Set
the fuel ratio to 0.95.", the pit screen shows "Fuel ratio too low: set 0.95",
and the voice says "Fuel ratio too low. Set 0.95." once, from three laps before
the stop. When it is set 2 L or more higher than needed, it says "About 5 L more
fuel than needed. A fuel ratio of 0.90 is enough." If even the top ratio is too
low for a stint, the plan raises the energy target instead, and says so.

The app reads the pit menu through the game's web page, so this needs the web
API: with `--no-web-api`, or before the menu has been read, such a car is
planned in litres. Other cars, and iRacing, are planned in litres as usual.

### Where you come out (rejoin)

Every stop on every plan says where you come out: "out P14 (P5 in class) est.",
and "Comes out 2.1 s behind #7 · 1.4 s ahead of #33". With one class in the race
it shows the overall place only.

How: the app works out when you reach the stop, adds the stop's time, and moves
every other car on by the same time at its own recent pace. Your place is one
more than the number of cars further on. "Ahead" and "behind" are the next
places in the race, not the nearest cars on the road: a lapped car you come out
next to is behind you.

**Why it is an estimate ("est.").** The app cannot know when other cars will
stop.

- A car in the pit lane now is counted with its stop.
- A car due in before you come out (from the length of its stints so far, or
  yours for a car in your class that has not stopped yet) is taken to stop at
  the end of that lap.
- Every other car is taken to stay out.
- Other cars' stops are taken to cost the pit lane plus 30 s, and the pit lane
  time itself (32 s) is an assumption.

So far from the stop it is a rough guide; it firms up as the stop comes closer.
It is shown and said, but it does not change which plan is recommended.

### The undercut, and defending one

An **undercut** is boxing a few laps before the car ahead. You get new tyres
first, so your laps are quicker while they run on worn tyres, and you can come
out ahead after their stop.

The app measures **tyre fade**: how much slower your laps get for each lap on
the same tyres, with the effect of burning fuel taken out. It needs 5 clean laps
on the set ("Need 5 clean laps on this set (3 so far).") and shows a "±". It
also counts the slow first lap on cold new tyres (1.5 s until a stop has
measured it), and works out when the class cars around you are due in from
their own stints.

When boxing 1 to 3 laps before the class car ahead is due would gain more than
the gap at their stop plus 1 s, even at the careful end of both estimates, and
the earlier stop still reaches the finish without an extra stop, it offers
**plan U**:

"Undercut #44: box lap 16, 2 laps before they're due. Gain about 1.8 s. Out P6,
ahead of #44 after their stop."

Otherwise the main screen says why not, for example "No undercut: tyres not
changed." or "No undercut: #44 will be 6.2 s ahead at their stop on lap 18.
Boxing 2 laps early gains about 3.1 s, give or take 0.8 s."

**Defending.** When the class car behind could get ahead of you by boxing
before your stop, both screens show "Undercut risk: #12 could get ahead by
boxing lap 17. Cover it: box lap 17." **Plan D** (the cover) boxes on that same
lap.

U and D are **only ever offers**: they are never the recommended plan, so with
nothing locked they do not change the countdown or the voice. Lock one (its card
or its button) to follow it. After its stop it becomes Run long.

### Driver swaps, and the options for race rules

In an endurance race with a team, the plans mark which stops are driver swaps,
for example "Lap 44: swap to Test Driver 2".

**The team.** Le Mans Ultimate lists the team in its pit menu's DRIVER item; if
it lists two or more, that is the team. Otherwise give the team when you start
the app, the driver starting first first:

```powershell
RaceEngineer.exe --drivers "Test Driver,Test Driver 2,Test Driver 3"
```

**The race rules.** The games do not give them, so set them:

| Option | Meaning |
|---|---|
| `--max-stint-min 120` | Nobody stays in the car longer than 120 minutes in one go. |
| `--min-drive-min 90` | Each driver must drive at least 90 minutes in the race. |
| `--share "2,1,1"` | Share the driving 2:1:1, in `--drivers` order. Without it, the driving is shared equally. |

The swaps are chosen so that, in this order: no stint is over the maximum (a
stop comes earlier if it must); every driver gets the minimum; the driving is
shared as asked; each swap is where it costs least (hidden while the car
refuels, at a full fill, at a tyre change); and there are as few swaps as
possible. A swap is assumed to take 20 s while the car refuels, unless Le Mans
Ultimate's pit estimate gives its own time.

On screen: the plan cards list the swaps, the Drivers panel shows each driver's
time, the pit screen shows "DRIVER CHANGE" and the name, and the voice says
"Driver change." after "Box this lap.". The app never sets the driver in the pit
menu: within 3 laps of the stop, if the menu's DRIVER does not match the plan, it
says "Set DRIVER to Test Driver 2 in the pit menu."

With one driver none of this shows, and nothing else changes.

## Adding your Claude key

The Claude link is optional. It is built into the download (since 0.5.0, no
Python needed) and works from source too. With it, Claude picks one of the
calculated plans and writes a short reason for each. Without it you get the
same plans, picked by the app's own arithmetic.

**1. Get a key.** Make one in the Claude Console at
[platform.claude.com/settings/keys](https://platform.claude.com/settings/keys).
The Console is separate from claude.ai and has its own billing: add some credit
first.

**What it costs.** Each answer from Claude uses a little of your Console
credit. The app asks at most once every 20 seconds, and only when the plans or
the race change: you complete a lap, the flag changes, or a car in your class
pits. Start the app with `--no-claude` to stop it asking.

**2. Add it.** Either way works:

- **Double-click `Set up Claude link.bat`.** In the download it is in the
  unzipped folder, next to `RaceEngineer.exe` (it runs
  `RaceEngineer.exe --setup-claude`; Claude's package is built in, so nothing
  is installed). From source it is in the project folder (the folder with
  `run.py` in it); there it installs Anthropic's package first if it is missing
  (or updates it if it is too old). A black window opens and asks for the key.
  Paste it and press Enter: what you paste does not show. It checks the key with
  Anthropic (free, no tokens) and saves it. **You do not need to restart
  anything:** a race engineer that is already running picks the key up by itself
  within about 10 seconds, and the Claude link panel then says "Ready (saved
  key)". (The same from PowerShell in the project folder:
  `python tools/setup_claude.py`.)
- **The main screen.** Open the main screen **on the PC running the app**
  (`http://localhost:8765`). In the Claude link panel, press **Add key**, paste
  the key and press **Save**. It is checked and used straight away: "Key
  accepted and saved". Another PC or tablet cannot add a key. (From source, the
  package must be installed first: the set-up file does that, or
  `python -m pip install anthropic`.)

A key Anthropic does not accept is not saved ("Anthropic did not accept that
key"), and nor is one it could not check ("Could not reach Anthropic to check the
key - try again").

The check does not show whether the account has credit. With none, the first
call fails and the panel says "No credit on the Claude Console account - add
some at platform.claude.com". Once you add credit, the next call works; the app
keeps trying.

**Instead of a key**, you can sign in through your browser with Anthropic's
`ant` command-line tool (`ant auth login`). The app tries that sign-in at its
first call.

**Where the key is kept.** As your Windows user's `ANTHROPIC_API_KEY`
environment variable, the same as setting it by hand under "Edit environment
variables for your account". It is saved for your Windows user only: another
Windows user on the PC does not get it, and it stays when you update to a new
version. The app never shows it or writes it to a file. Never paste a key into
a chat, an issue or a file.

**What is sent.** With a key, the app sends a short summary of the race to
Anthropic when it asks: time left, flags, your position, fuel, energy and
tyres, the plans, the class rivals just ahead and behind, and your last six
laps. Nothing is sent without a key.

**Removing it.** Press **Remove saved key** on the main screen. Or, from a
command prompt in the download's folder, run
`RaceEngineer.exe --setup-claude --remove` (from source:
`python tools/setup_claude.py --remove`). A race engineer that is running
stops using the removed key by itself within about 10 seconds, unless
`ANTHROPIC_API_KEY` is set in its own window. `--check` instead of `--remove`
says what is set up without changing anything.

## Options

Add options after `RaceEngineer.exe`, or after `python run.py` from source. For
the downloaded app, the easiest way is a shortcut: right-click
`RaceEngineer.exe`, **Create shortcut**, then right-click the shortcut,
**Properties**, and add the options at the end of **Target**, for example:

```text
"C:\Users\<you>\Desktop\RaceEngineer\RaceEngineer.exe" --source lmu --voice off
```

| Option | Default | What it does | Example |
|---|---|---|---|
| `--source {sim,lmu,iracing,auto}` | `auto` downloaded, `sim` from source | `auto`: whichever game is running. `lmu`: Le Mans Ultimate only. `iracing`: iRacing only (beta). `sim`: the demo race. | `--source lmu` |
| `--lan` | on downloaded, off from source | Let a tablet or another PC open the screens. | `--lan` |
| `--no-lan` | | This PC only. | `--no-lan` |
| `--port PORT` | `8765` | The port in the address. Use another if 8765 is busy. | `--port 8767` |
| `--voice {on,off}` | on with a game, off in the demo | Spoken pit calls on this PC. | `--voice off` |
| `--voice-engine {auto,piper,windows}` | the page's last choice, else `auto` | Which voice says the calls. `piper`: the British Piper voice (the app stops with an error if it is not there). `windows`: Windows' own voice. `auto`: Piper when it is there, else Windows. | `--voice-engine windows` |
| `--voice-speaker pNNN` | the page's last choice, else `p254` | The Piper speaker: `p254` or `p226` (Surrey male), `p232` (Southern English male), `p228` (Southern English female). The voice's other VCTK speakers work here too. | `--voice-speaker p228` |
| `--voice-speed SPEED` | the page's last choice, else `0.85` | How fast the voice speaks, from 0.6 to 1.3; 1 is the voice's own speed. | `--voice-speed 1` |
| `--gap-calls {on,off}` | `on` | With the voice on: once a lap in a race, the gaps to the cars just ahead and behind in your class, when more than 1 second. In the sped-up demo these fall behind the screen. | `--gap-calls off` |
| `--sector-calls {on,off}` | `on` | With the voice on: your new best sector times this session. In the sped-up demo these fall behind the screen. | `--sector-calls off` |
| `--tyre-sets N` | `4` | Tyre sets allowed for the race, `0` = unlimited. The game's own count is used instead when it gives one. | `--tyre-sets 6` |
| `--no-web-api` | | Le Mans Ultimate: never ask the game's web page. No tyre count, no game pit timing, no fuel ratio, no team from the pit menu. | `--no-web-api` |
| `--drivers "A,B,C"` | | Team races: the drivers, the one starting first first. In the demo race, your car becomes a team car. | `--drivers "Test Driver,Test Driver 2"` |
| `--max-stint-min MIN` | | Team races: the longest one driver may stay in the car, in minutes. | `--max-stint-min 120` |
| `--min-drive-min MIN` | | Team races: the least each driver must drive, in minutes. | `--min-drive-min 90` |
| `--share "2,1,1"` | equal | Team races: how to share the driving, in `--drivers` order. | `--share "2,1,1"` |
| `--logs FOLDER` | `logs` | Where lap logs are kept: next to `RaceEngineer.exe`, or from source in the folder you start it from. | `--logs D:\racelogs` |
| `--tracks FOLDER` | `tracks` | Where track maps are kept, in the same place. | `--tracks D:\racemaps` |
| `--speed N` | `20` | Demo race only: how many times real speed. | `--source sim --speed 1` |
| `--race-minutes N` | `120` | Demo race only: race length in minutes. | `--source sim --race-minutes 360` |
| `--no-claude` | | Never use the optional Claude link. To set it up instead, see [Adding your Claude key](#adding-your-claude-key). | `--no-claude` |
| `--setup-claude` | | Add the Claude link's key, then stop (what `Set up Claude link.bat` runs). With `--check`: say what is set up. With `--remove`: delete the saved key. | `--setup-claude --check` |
| `--version` | | Show the version and stop. | `--version` |
| `-h`, `--help` | | List the options and stop. | `--help` |

A 6-hour team race in the demo, to see swaps without a game:

```powershell
python run.py --race-minutes 360 --drivers "Test Driver,Test Driver 2,Test Driver 3" --max-stint-min 120
```

## iRacing notes

**iRacing support is a beta. It has not been checked in the real sim yet.** It
was built from iRacing's public SDK and tested against a stand-in. Please treat
every iRacing figure as unconfirmed, and tell us what looks wrong.

- No setting is needed in iRacing.
- **Tyre wear is measured only in the pits.** iRacing updates the tread only
  when the car is in its pit stall. So with iRacing the app shows the last
  measured tread, but never a wear rate: "wear rate: measuring" stays, there are
  no tyre warnings, no "Stop for tyres" plan, and no tyre words in the box call.
  A tyre that fails on track is not seen until it is measured in the pits.
- **No virtual energy**: fuel alone decides the stops.
- **No fuel ratio**: fuel is given in litres.
- **The map** appears after your first clean lap, recorded from your own car,
  and is saved as `tracks\iracing-<track>.json`. If it looks mirrored, please say
  so.
- **Pit timing** is always the app's assumption (iRacing does not give it).
- **Team races**: iRacing does not list the team, so give `--drivers`.
- Only your own sector times are shown; other cars have none. The app times
  them itself, as you cross each split point, because iRacing does not give
  them. They are the app's own three sectors, timed at the split points nearest a third and two
  thirds of the lap: on a track with more splits, "Fastest sector 2" may not be
  iRacing's sector 2. A track with fewer than two split points gives no sector
  times and no sector calls. iRacing gives no "lap invalid" signal, so a sector
  driven off track can still be called as your fastest.
- Replays show "Replay playing. Waiting for live driving."

More detail, and the list of what still has to be checked, is in
[IRACING.md](IRACING.md).

## Troubleshooting

### "Waiting for ..."

The screens and the black window say what the app is waiting for.

| Message | What to do |
|---|---|
| Waiting for Le Mans Ultimate or iRacing. Start one, then join a session. | Start a game. |
| Waiting for Le Mans Ultimate. Start the game (with "Enable external plugins" on in its settings). | Start the game, and check [the setting](#le-mans-ultimate-one-setting). |
| Waiting for iRacing. Start it, then join a session. | Start iRacing. |
| ... is running. Waiting for a session to load. | Load a session. |
| Session found. Waiting for your car to join it. | Join the session with a car. |
| Session found. Waiting for telemetry from your car: it starts when you are in the car. | Get in the car (the garage is enough). |
| Waiting for your car's data | Usually nothing: it clears by itself. If it stays, check you are still in the session. |
| iRacing has stopped sending data. Waiting for it to start again. | Check iRacing is still running. |
| A message about the shared memory's size or layout | A game update has probably changed it. The app needs an update; please report it. |

The full lists are in
[LE-MANS-ULTIMATE.md](LE-MANS-ULTIMATE.md#waiting-messages) and
[IRACING.md](IRACING.md#waiting-messages).

### "Data stopped: ..."

The app hit an error while working things out. The last picture stays on screen
but stops moving, and the app keeps trying. The black window prints the error
once. Please send the error text and roughly when it happened.

"No data from the app" means the page cannot reach the app at all: the black
window was closed, or the PC went to sleep. Start the app again.

### Another PC or tablet cannot connect

- The app must allow other devices: the downloaded app does by default; from
  source, add `--lan`. Without it the black window says "Other PCs: not
  allowed."
- Use the "From another PC" address from the black window (or the top right of
  the main screen), not `localhost`.
- Both devices must be on the same home network.
- Allow `RaceEngineer.exe` (or Python, from source) through Windows Firewall for
  **private** networks. If Windows has your network set as **public**, the
  firewall may still block it: set the network to private in Windows' network
  settings.
- The address can change when the router gives the PC a new one. Read it again
  from the black window.

### The port is busy

```text
Cannot open port 8765: ...
Is the race engineer already running? Close it, or start this one with --port 8767.
```

Usually the app is already running in another window: use that one, or close
it. Or start this one with another port, for example `--port 8767`, and put
that port in the address (`http://localhost:8767`).

### The map

- **Le Mans Ultimate**: the map is drawn from where the cars have been. With a
  full grid it fills in within a lap; alone it takes one lap. Until then you
  see part of it.
- **iRacing**: the map is empty until your first clean lap, then appears whole.
- Maps are saved in the `tracks` folder and reused next time. To record one
  again, close the app and delete that track's file from `tracks`.
- A map that looks mirrored, or wrong, is worth reporting (iRacing especially).

### No voice

- The voice plays on the PC running the app, not on the tablet, through the
  Windows default sound device. A headset that is not the default will not get
  it.
- Check the pit screen's Voice button says "on", and try **Test voice**.
- It is off by default in the demo race; start it with `--voice on`.
- It works on Windows only.
- The Voice panel on the main screen says which voice is in use, and why when it
  is not the one picked.

### A robot voice instead of the British one

That is the Windows voice. It says the calls whenever the Piper voice cannot
(see [When the Windows voice says the calls instead](#when-the-windows-voice-says-the-calls-instead)).
Look at the main screen's Voice panel: the note under the pickers says why.

- **"Windows voice" is picked** in the Voice panel, or the app was started with
  `--voice-engine windows`. Pick a Piper voice.
- **No Piper voices in the picker**, with "Piper voice: the Piper voice is not
  in this build" or "... files are missing": the `voice` folder is not next to
  `RaceEngineer.exe`. Unzip the whole zip again into a new folder.
- **From source**, "the Piper voice is not set up": run
  `python tools/setup_voice.py` in the project folder, then start the app
  again.
- **"the voice helper is loading"** just after the app starts: wait a second.
  Calls said before then come in the Windows voice.
- **"Piper stopped"**, or "the voice helper stopped ...": it is started again
  by itself within a minute. If it keeps stopping, restart the app, and send us
  the note.
- The note goes as soon as Piper is ready and the Windows voice has finished
  its calls.
- Antivirus software can block `voice\RaceEngineerVoice.exe`, a second program
  the app starts. If it does, the calls stay in the Windows voice.

## Privacy and safety

- **It only reads the game**, as described in
  [What it never does](#what-it-never-does).
- **Your data stays on your PC.** Lap logs (your lap times, sectors, place,
  fuel, energy and tyre wear, no driver names) are kept in `logs`, and track
  maps in `tracks`. Nothing is sent anywhere.
- **On your network, anyone can open the screens** while other devices are
  allowed: they can lock or unlock a plan, and switch or change the voice. There is no
  password. Use it on a home network you trust, allowed through the firewall for
  private networks only. `--no-lan` keeps it to this PC.
- **The spoken calls** are made on your PC: the Piper voice is a second program
  (`voice\RaceEngineerVoice.exe`) that the app starts and talks to directly, and
  Windows' own speech runs in a hidden window. Neither sends anything over the
  internet, and nothing pops up over the game.
- **settings.json** keeps only the voice and speed picked on the main screen.
- **The optional Claude link** (in the download and from source) sends a race
  summary to Anthropic once you have added a key; nothing without one. See
  [Adding your Claude key](#adding-your-claude-key). Its key is saved for your
  Windows user only, never shown, and can only be added or removed on the PC
  running the app: on the app's own page, or with `Set up Claude link.bat`.

## Known limits

- **No real pit stop has been seen yet** with either game. The stop-time
  estimate, the 32 s pit-lane time and the calls through a real stop are
  untested in a game.
- **iRacing has not been checked in the real sim** (see
  [iRacing notes](#iracing-notes)).
- **Simulated only so far**: where you come out, the undercut and cover, and
  driver swaps. The fuel ratio's menu reading has been seen in the game, but not
  a stop made with the ratio the app asks for.
- **Estimates are rough.** The pit lane time, the cost of saving fuel and other
  cars' stops are assumptions. Where you come out does not foresee a car that
  stops early, for damage or a penalty.
- The plans change all four tyres at once and assume today's pace and burn hold
  to the finish: no weather, no change of pace with fuel or tyres.
- Not yet seen in Le Mans Ultimate: a full-course yellow, a lap-limited race, a
  standing start, classes other than GT3 (Hypercar, LMP2, LMP3, GTE), a car
  without virtual energy, and a team race.
- **The gap and fastest sector calls are tried in the demo race and against
  stand-ins only**, not yet in either game. In Le Mans Ultimate it is not yet
  known when the game clears this lap's sector times, or how its "lap invalid"
  flag behaves at the line. In iRacing the sectors are the app's own (see
  [iRacing notes](#iracing-notes)).
- **The Piper voice takes a moment to make each call**: about 0.1 to 0.3
  seconds for a short call, up to about 0.6 seconds for the longest "Box this
  lap." with everything in it (measured on a fast desktop PC). It has been
  checked in tests and by writing calls to files, and samples made by its own
  voice program were listened to and approved. It has not yet been used in a
  real race.
- **If the Piper voice hangs** part-way through its calls, the calls it still
  had are said in the Windows voice about 5 seconds after the call it was
  saying should have ended. A call that was being said when it hung can be
  heard twice: better than losing a box call.
- Le Mans Ultimate's window froze twice on one day with the app attached; the
  cause is not known, and a race later that day ran cleanly. See
  [LE-MANS-ULTIMATE.md](LE-MANS-ULTIMATE.md#open-problem-the-games-window-froze-twice).

**Four open questions.** These are known, and how the app should behave is not
decided yet:

1. **With nothing locked, a cheaper "Pit now" can cut into a countdown.** The
   voice follows the recommended plan, so if "Pit now" becomes the
   recommendation part-way through a countdown you can hear "Box in 3 laps." and
   then "Box this lap." for an earlier lap. Lock a plan to keep the countdown
   fixed.
2. **A countdown that is dropped is not cancelled out loud.** If the stop being
   counted down goes away or moves later, the screens change but the voice says
   nothing.
3. **Gaps can differ from the game's by a few seconds.** The app works a gap out
   with the pace of the car behind; the game uses the car ahead. The spoken gap
   call says the app's figure, as the Timing panel shows it.
4. **Gaps on lap 2 move about more** than the game's own timing does.

[STRATEGY.md](STRATEGY.md#known-limits) has more on each.

## Credits

The race engineer itself is under the MIT licence (`LICENSE.txt` in the
download). The engineer's voice and the Claude link are made from the work of
others:

- **The voice**: Piper's en_GB-vctk-medium, from the Piper voices on Hugging
  Face (Open Home Foundation / Rhasspy). Its model card is in
  `voice\en_GB-vctk-medium\MODEL_CARD`.
- **VCTK**, the recordings of the voice's speakers (p254, p226, p232 and p228
  are VCTK's own speaker names): CSTR VCTK Corpus, version 0.92, University of
  Edinburgh, Centre for Speech Technology Research, by Junichi Yamagishi,
  Christophe Veaux and Kirsten MacDonald (2019). Creative Commons Attribution
  4.0 (CC BY 4.0).
- **Hi-Fi TTS**, the recordings the voice was first trained on (reader 92), by
  Evelina Bakhturina, Vitaly Lavrukhin, Boris Ginsburg and Yang Zhang (2021).
  CC BY 4.0.
- **sherpa-onnx**, the speech engine (Apache 2.0), with **ONNX Runtime**
  (MIT) inside it.
- **espeak-ng**, which turns the words into sounds for the voice (GNU GPL
  version 3 or later). Because of it, the voice program
  `voice\RaceEngineerVoice.exe` is under the GPL as a whole. It is a separate
  program: the race engineer only starts it and sends it the words to say.
- **The Claude link**: Anthropic's Python package (`anthropic`, Apache 2.0) and
  the packages it uses (MIT, BSD, Apache 2.0 and PSF licences), inside
  `RaceEngineer.exe`. Each is listed at its exact version.

The full credits and every licence text are in `THIRD-PARTY-NOTICES.txt` and
the `licences` folder, next to `RaceEngineer.exe` (ONNX Runtime's own list of
its parts is `licences\onnxruntime-ThirdPartyNotices.txt`). From source, they
are in the project's `packaging` folder.

The voice program's source is all free to download. `THIRD-PARTY-NOTICES.txt`
says where: the project's code at the tag matching your `version.txt` (for
example `v0.5.0`) on the project's GitHub page, and sherpa-onnx and espeak-ng
at the exact versions used.
