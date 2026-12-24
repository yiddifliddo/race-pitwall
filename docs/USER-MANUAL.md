# Race engineer: user manual

This manual is for drivers. It says how to install the race engineer, start it,
read its screens and use its plans in a race. You do not need to know any code.

Developers: see [ARCHITECTURE.md](ARCHITECTURE.md),
[DEVELOPMENT.md](DEVELOPMENT.md) and [API.md](API.md). The exact rules behind
every number are in [STRATEGY.md](STRATEGY.md).

## Contents

- [What it is](#what-it-is)
- [What it never does](#what-it-never-does)
- [Install](#install) (with [The start window](#the-start-window))
- [Your first race](#your-first-race)
- [Moving between screens](#moving-between-screens)
- [The main screen](#the-main-screen)
- [The pit screen](#the-pit-screen)
- [The chequered flag](#the-chequered-flag)
- [The last lap after the clock](#the-last-lap-after-the-clock)
- [The stops page](#the-stops-page)
- [The review page](#the-review-page)
- [Race plan](#race-plan)
- [Race Day Brief](#race-day-brief)
- [Practice data run](#practice-data-run)
- [Track Guide Mode](#track-guide-mode)
- [The Setup page](#the-setup-page)
- [Spoken pit calls](#spoken-pit-calls)
- [Choosing the engineer's voice](#choosing-the-engineers-voice)
- [How the plans work](#how-the-plans-work)
- [Ask Bernie](#ask-bernie)
- [Weather, tyres and the crossover](#weather-tyres-and-the-crossover)
- [Adding your Claude key](#adding-your-claude-key)
- [Updates](#updates)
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
- the weather: rain, how wet the track is and whether it is getting wetter or
  drying, temperatures and wind; which tyres every car is on; and when to box
  for wets or back to slicks, from the lap times (see
  [Weather, tyres and the crossover](#weather-tyres-and-the-crossover); new
  in 0.6.0);
- up to three pit plans (A, B, C), one marked as recommended, and a countdown
  to the stop once you lock one;
- before a race, the start window's Race Day Brief: Plan A, B and C for the
  race, drawn lap 1 to the flag with the fuel, the tyre wear and the tyres at
  every stop, to change, name and save; **Execute Race Plan** on the main
  screen picks one for the engineer to follow, and Bernie says its brief in
  practice and qualifying. The practice sessions measure your car's figures
  for it (see [Race Day Brief](#race-day-brief), [Race plan](#race-plan) and
  [Practice data run](#practice-data-run));
- for Le Mans Ultimate cars with a fuel ratio (the GT3): the fuel ratio to set;
- where you come out after each stop ("out P14 est.");
- an undercut on the car ahead, or the risk of one from the car behind;
- driver swaps in team races;
- after a spin, contact or a sudden loss of tread: what it took off each tyre,
  what the repair adds to the next stop, and the plans worked out again (see
  [After a spin, contact or tyre hit](#after-a-spin-contact-or-tyre-hit); new
  in 0.6.0);
- timing and gaps, a track map with stopped cars marked, and a page of past
  laps.

It also says the pit calls out loud through the PC's speakers or headset, in a
natural British voice that runs on your PC, always with "box" wording: "Box
next lap.", "Box this lap.", "Box for wets." It says when the rain starts and
stops and when the track is drying. In a race it also says the
gaps to the cars just ahead and behind in your class once a lap, when more than
1 second, and in any session your new best sector times ("Fastest sector 2,
31.42.").

All the working-out is done on your PC. You do not need an account, an API key
or an internet connection (it uses one, with the game closed, to look for new
versions: see [Updates](#updates)). (There is an optional link to Claude that only adds a
written opinion on which plan to pick, Claude's call for Ask Bernie (the app still does the sums), and
Bernie's checks of your race plan: before the race and in the rain. It is built into the download since
0.5.0 but does nothing until you add your own key, and nothing else in this
manual needs it: see [Adding your Claude key](#adding-your-claude-key).)

Le Mans Ultimate support has been checked in the real game. **iRacing support
is a beta**: it has not been checked in the real sim yet (see
[iRacing notes](#iracing-notes)).

## What it never does

- **It only reads the game.** It reads the data each game publishes for tools
  like this, read-only. It never writes to the game, never changes the game's
  pit menu, and installs nothing into the game. After a Le Mans Ultimate
  race, with the game closed, it also reads (never writes) the game's results
  file in `UserData\Log\Results`. It finds that folder from the running game's
  path or Steam's library list (the registry is only read), unless you set it
  by hand.
- With Le Mans Ultimate it also asks the game's own local web page (port 6397)
  for a few extras, such as the pit menu settings. It only ever asks; it never
  sends anything that changes the game. `--no-web-api` turns this off.
- With iRacing it never sends the SDK messages that change things in the sim.
- It never needs an account or an API key, and sends nothing over the internet
  (the optional Claude link aside, and only once you have added a key). Since
  0.7.0 the downloaded app asks GitHub for new versions, with the game closed
  (see [Updates](#updates)); that sends nothing about you or your races, and
  **Never check** stops it. The Race Day Brief reads Le Mans
  Ultimate's race calendar from lmuportal.com when you press Refresh, with the
  game closed: that sends nothing about you either.
- It never changes your pit menu. When the app wants a setting changed (a fuel
  ratio, the next driver), it tells you, and you set it in the game.
- The one thing it changes on your PC is the game's own volume in the Windows
  volume mixer, a little, while the engineer speaks, and it puts it back (see
  [The game quieter during calls](#the-game-quieter-during-calls)). You can
  switch that off.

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
4. In the unzipped folder, double-click `RaceEngineer.exe`. The grey start
   window opens (a black window may flash up and close first). Choose the game
   and the settings, then press **Start**: see [The start window](#the-start-window).
   Tick **Start the race engineer when this window opens** and from then on it
   starts by itself.

**Without the start window.** `RaceEngineer.exe --server`, in a shortcut or a
command prompt, starts the race engineer straight away in a black window, as
a double-click did before the start window came to the download: it follows
whichever game is running and lets other PCs connect. Any other option (see
[Options](#options)) does the same, and so does
`Demo race (no game needed).bat`. Keep that black window open while you race;
close it to stop.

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

**Which version has what.** Use 0.7.7, the latest. It adds Track Guide Mode
for learning a circuit in Le Mans Ultimate, the rivals' pit stops on the Pit
screen, and Execute Race Plan on Main only when a plan is saved. 0.7.6 added
calls for rivals' pit stops, stopped or slow cars, slower classes, how the
stops went, damage and the weather forecast in Le Mans Ultimate, and API
Costs in the start window. 0.7.5 brought the start window to the download,
with the [Race Day Brief](#race-day-brief) in it, and
[Execute Race Plan](#execute-race-plan) on Main. 0.7.4 added the 60 and
90-minute practice sessions, the whole stop said at 5, 3 and 1 laps out with
a big stop box on Main, and races that use your practice data from lap 1
(see the [CHANGELOG](../CHANGELOG.md)). 0.7.3 added the Race plan
page (now replaced by the Race Day Brief), room for a race up to 2 laps
longer, the practice data run, pit times learnt, the touch tabs and the
chequered flag at your finish. 0.7.2 fixed the
screens going blank at the start of a session (0.7.0 and 0.7.1 had the fault). 0.7.1 added Ask Bernie, a
Stream Deck key that starts the race engineer, its own icon and safer screens
on your home network. 0.7.0 and later update themselves, with the game closed
(see [Updates](#updates)); 0.7.0 added the "Rejoin P7."
call, keys for the gaps, pace, sectors and consistency, a full set of
suggested keys, the game a little quieter while the engineer speaks, and Le
Mans Ultimate's track limits. 0.6.0 added the engineer's
radio, tyre wear for each corner, traffic calls, penalties, a pit-stop log,
keys to lock a plan while driving, the weather and every car's tyres with the
"Box for wets" calls, and a re-check of the plans after a spin or contact.
0.5.0 made the optional Claude link work in the download, with
`Set up Claude link.bat` to add your key. 0.4.0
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

   Or double-click **`Start race engineer.bat`** in that folder for the start
   window.

From source you see what a downloaded driver sees: the same start window, the
same Race Day Brief, and the same screens and buttons. The folder has the
download's double-click files too: **`Set up Claude link.bat`** and **`Demo
race (no game needed).bat`**. Only a few things differ, because the download
has them built in: the Claude link's package and the British voice are set up
once from source (the `.bat` above, and `python tools/setup_voice.py`), the
Stream Deck key opens `Start race engineer.bat` instead of `RaceEngineer.exe`,
and a new version is only told about (you fetch it with git or the source
zip).

### The start window

In the download, double-click **`RaceEngineer.exe`**. From source, instead of
typing a command, double-click **`Start race engineer.bat`** in the project
folder (or `Race Engineer.pyw`). The same window opens either way, with all
the settings in plain words. It is also where the
set-up lives (the voice, the Claude key, updates and the Stream Deck key):
the main screen keeps its room for the race.

- **Mode** (at the top of the right-hand side, above the status line):
  **Race engineer**, the race engineer as always and the default, or **Track
  guide**, which starts it in [Track Guide Mode](#track-guide-mode): a short
  tip before each corner and nothing else. While Track guide is picked a red
  line under it says "Track Guide Mode works only in practice or a test day
  with no other cars on track." The choice is used at the next **Start** or
  **Restart**, and kept for next time.
- **Game:** Le Mans Ultimate or iRacing (whichever is running), one of them, or
  the demo race; whether other PCs and tablets can connect (for the pit screen
  on a tablet); the port; whether to read Le Mans Ultimate's web API; and
  **LMU results folder**: leave it empty and the app finds the game's results
  folder itself (the words under it say "Found (from Steam)" or "Found (from
  the running game)", and the empty box shows a grey hint, "Found
  automatically, nothing to set"), or type the folder there if it says "Not
  found" (see
  [Checked against the game's results](#checked-against-the-games-results)).
- **Voice:** speak the calls or not, the gap calls, the best-sector calls, the
  faster-cars-behind and blue-flag calls, which voice, the speaker and the
  speed, and **Test voice** on the Speed row: it says "Race engineer voice
  check. Box this lap." in the voice you picked (through the running race
  engineer while it runs, else from the window). These are the same choices
  as the Setup page's Voice panel (`/setup`), and the two always agree. With
  the race engineer running, a new voice, speaker or speed, or the faster-cars
  tick, is used at once; no Restart. Under them, **Game quieter while the
  engineer speaks, by 30%** (0 to 60; see [The game quieter during
  calls](#the-game-quieter-during-calls)).
- **Engineer calls:** a tick for each part of the engineer's radio (see [The
  engineer's radio](#the-engineers-radio)): over the line, tyres, track
  temperature, cars out, stint pace, quiet while a car is close, and track
  limits points going up (Le Mans Ultimate; see [Track limits](#track-limits)).
- **Race:** tyre sets, and for team races the drivers, the longest stint, the
  least each must drive and how to share the driving.
- **Demo race:** its speed, length and weather, and **Spin on lap**: the laps
  your car spins on, for example `12` or `12,30` (see
  [The demo race](#the-demo-race-no-game-needed)). Leave it empty for no spin.
  A value that is not lap numbers is reported before the app starts: "Spin on
  lap must be lap numbers from 1, such as 12 or 12,30, or empty."
- **Claude link:** on or off, **Ask Bernie** on or off (see
  [Ask Bernie](#ask-bernie)), **Add or change the key...**, which opens the
  same set-up as `Set up Claude link.bat`, and **Remove key**, which asks
  first, then removes the key saved for your Windows user (through the running
  race engineer when it runs, so it stops using it at once). Beside them a
  green "✓ Key loaded" or a grey "No key" (red "Key loaded, link failing"
  while the race engineer runs and the key is not working, grey "Claude not
  installed" while it runs without Claude's package); never the key itself.
  While it runs, the status line also says "Claude link: ..." in words.
  Under the key, **API Costs**: what the Claude calls have cost (see "What the
  Claude calls cost" in [Adding your Claude key](#adding-your-claude-key)).
- **Keys and Stream Deck:** the keys while driving, and the **Suggested keys**
  button (see [Keys and a Stream Deck while driving](#keys-and-a-stream-deck-while-driving)).
- **Stream Deck: one key to start the race engineer:** the path a Stream Deck
  **System > Open** key should run on your PC (`Start race engineer.bat` in the
  project folder; `RaceEngineer.exe` in the download), **Copy path**,
  **Open icons folder** (`streamdeck\png` in
  Explorer) and the four steps (see
  [A key that starts the race engineer](#a-key-that-starts-the-race-engineer)).

The window is about 1,165 pixels tall at 100% display scale, so on a screen
1,080 pixels high its bottom edge (the Stream Deck box, the key status and
what the app prints) can be cut off; use a taller screen or a smaller Windows
display scale.

Press **Start**. The status line says what the race engineer is doing, for
example "Waiting for Le Mans Ultimate" or "Connected: reading the game" (with
"Track Guide Mode" in front of it when it was started in that mode), and the
box below shows what it prints (including the address to type on a tablet). The
**Main screen**, **Pit screen**, **Stops** and **Review** buttons open the
screens, the same four as the tabs at the top of every page. The **Race
Day Brief** button beside Start and Restart opens the
[Race Day Brief](#race-day-brief), with the race engineer stopped or
running. If
you change a setting while it runs (other than the voice, speaker, speed and
faster-cars tick, which it uses at once), the window says "Settings changed:
press Restart to use them". Closing the window stops the race engineer. Your
settings are kept for next time, and you can tick **Start the race engineer
when this window opens**.

**Updates, in the start window.** Under the screen buttons: **Updates** with
the choice, then only the buttons that can be used now. In the download:
**Fetch new versions for me**, **Just tell me** or **Never check**, and
**Check now**, **Not this one** (that version is not offered again),
**What's new** (the release page), **Download**, **Install and restart now**
(it stops the race engineer, the window closes, and the new version's start
window opens by itself a few seconds later) and **Go back**: see
[Updates](#updates). The start window fetches and puts in the updates; the
race engineer it starts leaves that to it (its Setup page shows where an
update is, and can check). Run from source, a new version
is only told about ("Race engineer 0.7.2 is out. Stop the race engineer, then
git pull, or download the new source zip."); nothing is ever downloaded into
the project folder. The line under the row says where things stand. Nothing is
checked while a game is running, and the buttons go while one is: "A game is
running: nothing is checked or put in until it is closed." They go while a
session is live too: "A session is live: nothing is checked or put in until it
ends." With the race engineer running, **Check now** and **Not this one**
reach it too, so the main screen's note and the Setup page agree.

### From the command line (source)

From the command line instead, the app starts the demo race unless you give
`--source`, and allows only this PC unless you give `--lan`. Run it from the project folder: its logs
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
[CHANGELOG](../CHANGELOG.md) says what each one changes.

**The downloaded app, 0.7.0 and later:** it updates itself, with the game
closed. See [Updates](#updates).

**From 0.6.x to 0.7.0, once, by hand** (0.6.0 cannot update itself): close the
old app's black window, then either unzip `RaceEngineer-0.7.0.zip` to the same
place as before, so its `RaceEngineer` folder lands on the old one, and say Yes
to Replace the files (the zip has no `settings.json` and no `logs` folder, so
yours stay as they are), or follow the steps below into a new folder. If you
never saved keys, Plan A, B and C move to the suggested set (Shift+[, Shift+-
and Shift+B); keys you saved stay as they are.

**The downloaded app, into a new folder:**

1. Close the old app's start window (or its black window). Only one copy can
   use port 8765 at a time.
2. Download the new `RaceEngineer-<version>.zip` and unzip it into a **new**
   folder. Do not unzip it over the old one.
3. To keep what the old copy recorded, copy its `tracks` folder (the track maps)
   and, if you want your past laps on the review page, its `logs` folder into
   the new folder, next to `RaceEngineer.exe`. Without `tracks` the app records
   each map again from your first clean lap. To keep the voice you picked on
   the Setup page or in the start window, and the start window's settings,
   copy `settings.json` across too.
4. Start the new `RaceEngineer.exe`. Its start window's title shows the new
   version, for example `Race engineer 0.7.2` (with `--server`, the black
   window's first line: `Race engineer 0.7.2 (...)`). SmartScreen and the firewall may ask
   again, because Windows sees a new program; answer as the first time. A
   Claude key you added before is kept: it is saved for your Windows user, not
   in the app's folder.
5. On the tablet or other PC, reload the screens. The addresses stay the same.

When the new copy works, you can delete the old folder.

**From source:** the app never changes its own files. When a new version is
out, its window and the start window say so: "Race engineer 0.7.2 is out. Stop
the race engineer, then git pull, or download the new source zip. Your
settings.json and logs stay in this folder." Stop the app (press Ctrl+C in its
window, or close it), get the new code, and start it again:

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

Keep the start window open while you race (minimise it if you like). Press
**Stop**, or close it, to stop the app. (Started with `--server` or another
option: keep the black window open, and close it to stop.)

### 2. The addresses it prints

The box on the right of the start window (or the black window) says where to
open the screens, for example:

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

There are four screens, each one tap away from the others with the tabs at the
top (see [Moving between screens](#moving-between-screens)):

| Address | Tab | What it is |
|---|---|---|
| `/` | Main | The main screen: map, fuel, tyres, plans, timing. |
| `/pit` | Pit | The pit screen: one big instruction for driving, and big buttons. |
| `/stops` | Stops | Rivals' pit stops. Coming in this version: for now the page says so. |
| `/review` | Review | Past laps and tyre wear. |

A good set-up is the pit screen on a tablet or spare monitor you can see while
driving, and the main screen wherever you like.

The voice, the Claude key, updates and the Stream Deck key are set up in the
start window (from source) or on the Setup page, `/setup`, which is not a tab
(see [The Setup page](#the-setup-page)).

Before a race, plan it in the start window's **Race Day Brief** (see
[Race Day Brief](#race-day-brief)), then pick the plan on the main screen with
**Execute Race Plan** for the engineer to follow (see
[Execute Race Plan](#execute-race-plan)).

### 4. Drive one clean lap

Until there is data the screens show what the app is waiting for. Once you are
in the car, fuel and energy show at once, with an early estimate of what you use
a lap. **The plans need one clean lap**: the opening lap of a session and the
first lap the app sees do not count, nor do laps through the pits, laps Le
Mans Ultimate does not count (track limits, a cut) or, in iRacing, laps
under a full-course yellow or with the car off the track. Until then the strategy panel says "No
plans yet: need one clean lap."

### The demo race (no game needed)

To try the screens without a game, double-click **"Demo race (no game
needed).bat"** in the app folder. It runs a made-up two-hour race with three
classes at 20 times real speed, with the spoken calls off, and lets a tablet
connect. From source, the project folder has the same file, or `python run.py`
runs the same demo race on this PC only (add `--lan` for a tablet). About 20 seconds after the demo race finishes, a new
one starts.

To see what the app does after a spin, give the demo race a lap to spin on:
`python run.py --demo-spin 12`, or **Spin on lap** in the start window. About
halfway round lap 12 your car crawls at about 7 mph for about 5 seconds, loses
an uneven lump of tread (front left 8%, rear left 5%, front right 2%, rear right
1%) and takes 3 points of damage. The front left then wears 20% faster until
new tyres. The next stop repairs the damage and stands 5 seconds longer for each point
of damage: 15 seconds for one spin. The spin examples in this manual are made
up: in the demo race the repair is the game's own figure, so it reads "repair
adds 15 s" (no "about"), and the front right's 2% is listed too. See
[After a spin, contact or tyre hit](#after-a-spin-contact-or-tyre-hit).

## Moving between screens

Every screen has the same bar of four big tabs at the top: **Main**, **Pit**,
**Stops** and **Review**, in that order. One tap moves to that screen. There are
no menus, no swipes and nothing to hover over.

- The screen you are on is filled in, with a white border and a white line
  along its foot. The others are dark grey with light grey writing.
- Each tab is at least 64 px tall (more on a tall screen, up to 80 px), with
  at least 12 px between tabs and 16 px clear under the bar, so a gloved finger
  at speed hits the one you meant. The bar stays at the top when a page
  scrolls.
- Tapping the tab you are on does nothing. A quick second tap while the screen
  is changing is ignored.
- **The pit call on the Pit tab.** On Main, Stops, Review and Setup, the Pit tab shows
  the pit call, so tapping away from the pit screen never loses it:
  - "Pit · BOX" with an amber outline: box this lap or next lap;
  - "Pit · BOX NOW" in red: box now (a lost wheel or bodywork, a puncture, a failed tyre, a penalty to serve, the
    car cannot do another lap, or the other tyres are quicker by more than the
    stop costs);
  - plain "Pit" otherwise. On a narrow screen it shows just "BOX" or "BOX NOW".

  It is on all the time; the pit screen itself never shows it in its tab,
  because its big call already says it. If the app stops answering (or its
  data stops), the cue goes back to plain "Pit" within about 3 seconds, so an
  old call never stays on the tab.
- **When the app is not answering** (it has stopped or is restarting), a tab
  tap keeps the screen you have instead of the browser's error page, and a red
  line under the bar says "App not answering: staying on this screen" for 3
  seconds. Tap again once the app is back.
- **Phones held on their side** get the tabs as a narrow rail down the left
  instead, so the short screen keeps its height for the call. The tabs sit at
  the top of the rail. On a taller phone that leaves an empty strip at its
  foot; on most phones the lower tabs sit level with the pit screen's Ask
  Bernie and Lock buttons, so the screen's content starts 40 px clear of the
  rail, about a finger's width: a tap that misses a tab lands on nothing.
  Tablets, desktop windows and monitors always get the bar along the top.
- With a keyboard, Tab moves between the tabs (a dashed white outline shows
  which) and Enter opens one.
- **On the main screen**, a smaller screen shows a window at a time, with a big
  arrow at each edge to turn to the next. That is the main screen's own, not
  the tabs': see
  [One screen: all at once, or a window at a time](#one-screen-all-at-once-or-a-window-at-a-time).

**Check the size on your own screen.** 64 px is about 12 mm on a full-size
iPad, 10 to 11 mm on a phone and about 17 mm on a 24-inch 1080p monitor. Open
the pit screen on the device that sits in your cockpit and measure a tab's
height with a ruler: about 15 mm or more is comfortable with gloves on. If it is
less, tell us on the project's GitHub page what the device is, and the minimum
can go up (about 78 px on an iPad), at the cost of a little height for the big
call.

## The main screen

Address `/`. It updates four times a second.

### One screen: all at once, or a window at a time

Held on its side (wider than it is tall), the main screen always fits the
screen. It never scrolls. Everything under the tabs is drawn to fit the window,
and made a little smaller when a panel has more to show (never below half
size: then that one column scrolls).

- **A big window** shows everything at once, in three columns. That is a
  window of about 1360 x 765 or more: a 1080p monitor, or a 1080p projector or
  TV at 100% Windows scaling.
- **A smaller window** shows **a window at a time**, at a size you can read
  from the seat. A 1080p projector or TV at 200% Windows scaling is one of
  these (it is 960 x 540 to the browser), and so is a small tablet.
  - **Window 1, the car and the track:** the Practice Session button, the
    track map, incidents, fuel and energy, and tyres.
  - **Window 2, strategy and timing:** the plans on the left, and the timing
    table on the right, the full height of the screen.
  - **Window 3, weather and drivers:** only there when the game gives weather,
    or in a team race.
- **The arrows.** With a window at a time, a big arrow runs down the left edge
  of the screen and another down the right. Press the right one for the next
  window and the left one for the one before; after the last window comes the
  first again. The right arrow also says where you are: "2/3". Each arrow is
  64 px wide whatever the size of the screen, and kept clear of everything
  that changes the plan: the Practice Session button, Unlock plan, and the
  plan cards in window 2, which lock a plan when you tap one.
- **The buttons keep their size.** On a smaller window everything is drawn
  smaller to fit, but not the things you press: the Practice Session button
  stays at least 64 px tall, Unlock plan 48 px, and the Screen chip stays big
  enough to hit.
- **The keys.** On a keyboard, **Right arrow** or **Page Down** is the next
  window, **Left arrow** or **Page Up** the one before: one window a press.
  They work only while a window at a time is shown, and not while you are
  typing in a box.
- **What stays put.** The tabs, the top bar and the locked-plan banner (the
  countdown to your stop) are above the windows: they are on screen whichever
  window you are on.
- The window you chose is remembered until you close the browser tab.

**The Screen chip: three choices.** The **Screen** chip in the top bar says how
this screen shows Main. Press it to move to the next choice:

- **Screen: Auto** (how it starts). The app picks by the size of the window:
  all at once on a big one, a window at a time on a smaller one.
- **Screen: All on one screen.** Everything at once, as small as that takes.
  Choose it when the picture is big enough to read small type, such as a
  projector filling a wall.
- **Screen: Windows.** A window at a time, bigger, with the arrows. Choose it
  when you would rather read less at a time, even on a big screen.

Each browser keeps its own choice, so the projector, a monitor and a tablet can
each show Main their own way. Try all three once, sitting where you drive.

**Upright and very small screens.** A screen held upright (a phone or tablet in
portrait) stacks the panels one under another and scrolls; it has no Screen
chip. A very small screen on its side (under about 800 x 450, a phone) does the
same on Auto: choose **All on one screen** or **Windows** there if you would
rather not scroll.

**A Stream Deck button for the windows.** A Stream Deck **Hotkey** button set
to Right arrow (or Left arrow, Page Up or Page Down) turns the window too, but
only while the browser showing Main is the window in front on that PC. Windows
gives a key to the window in front, so with the game in front the key goes to
the game. This is unlike the race engineer's own keys, which are heard with
the game in front (see
[Keys and a Stream Deck while driving](#keys-and-a-stream-deck-while-driving)).

### The top bar

- **Track**, **Time left** on the session clock, **Lap** (the lap you are on),
  **Position** (overall, then your place in your class).
- The flag: "Green", "Yellow: sector 2" or "Yellow: sectors 1, 2" (local
  yellows, naming every sector that is yellow), "Full course yellow", or
  "Finished". "Full course yellow" is only ever shown with iRacing, while its
  caution is out; while iRacing has the pits closed under it the chip turns
  red, "Full course yellow · Pits closed". Le Mans Ultimate has no full-course yellow: a yellow in all
  three sectors there reads "Yellow: sectors 1, 2, 3" and changes nothing in
  the plans (see [Yellow flags](#yellow-flags)).
- **Limiter on** (green) or **LIMITER OFF** (red) beside the flag, only while
  the car is in the pit lane, in a car with a pit limiter that you are driving
  (see [The pit limiter](#the-pit-limiter)). Hidden on the track.
- **Replay playing**, **Team-mate driving** or **Not in the car** (amber)
  beside the flag, with iRacing, while you are not driving your car: nothing is
  measured from it and nothing is said then, while the standings go on (see
  [iRacing notes](#iracing-notes)). Hidden while you drive.
- The session: "Practice", "Qualifying", "Warm-up", "Race" or "Test day", as the
  game names it, beside the track. Hidden between sessions. The app works the
  same if you sit a practice or a qualifying out in the garage.
- The weather chip: "Dry", "Light rain", "Rain ↑" (getting wetter), "Drying
  25%" or the track's wetness in words ("Lightly wet"). Blue while it rains,
  amber while the track is wet. Hidden when the game gives no weather.
- **2.5 / 4** beside a black-and-white flag (Le Mans Ultimate): your track
  limits points and where the penalty comes. No words beside it, so the top
  bar stays on one row; hover over it for "Track limits: 1.5 points to the
  penalty". Grey, amber one point before the penalty, red at the last step
  before it (see [Track limits](#track-limits)). Hidden when the game does not
  say.
- Messages: what the app is waiting for (amber), "Data stopped: ..." or "No data
  from the app" (red; see [Troubleshooting](#troubleshooting)).
- **Setup**, before a session starts: a tap opens the
  [Setup page](#the-setup-page) (`/setup`), with the voice, the Claude key,
  updates and the Stream Deck key. It hides while a session is live. The main
  screen shows no version and no update news: see [Updates](#updates).
- **Screen: Auto** (or **All on one screen**, or **Windows**): how this screen
  shows Main. Press it to change (see
  [One screen: all at once, or a window at a time](#one-screen-all-at-once-or-a-window-at-a-time)).
  Not shown on an upright screen.
- "Other PCs: ..." the address to use on another device, or "This PC only".

The main screen has no set-up panels: the voice, the Claude key, updates and
the Stream Deck key are in the start window (see
[Running from source instead](#running-from-source-instead)) and on the
[Setup page](#the-setup-page), which the **Setup** link in the top bar opens.

The tabs to the other screens are in the bar above the top bar (see
[Moving between screens](#moving-between-screens)).

### The locked-plan banner

When you lock a plan, a banner appears across the top, under the top bar. It
stays there whichever window is shown:

- "Locked plan: Run long" and the countdown: "Box in 4 laps", "Box next lap",
  "BOX THIS LAP" (the banner turns amber), "BOX NOW", "In the pits", or "No more
  stops".
- What to take at the stop: "Fuel +40 L · Energy to 85% · Keep These Tyres ·
  about 67 s · out P14 est.", with "Driver change: Test Driver 2" first at a swap
  stop. For a fuel-ratio car: "Energy to 85% · Fuel ratio 0.95 (81 L)".
- The later stops ("Then stops on lap 44, 66" or "Then to the finish"), and the
  saving target on a saving plan.
- A red warning when something is wrong, for example "Cannot reach lap 13 on the
  fuel you have. Box by the end of lap 12."
- "Plan B (Pit now) is now about 15 s quicker on estimate.", with a button to
  switch, when another plan has become clearly quicker.
- **Unlock plan** clears the lock.

A plan picked with **Execute Race Plan** shows in the same banner without being
locked: "Race plan: ELMS Super 60 Spa", with no Unlock plan button (pick
another plan to change it), and "Plan changed. ..." with the new stop lap
when it has been placed again. With a plan of your own locked over it the
banner reads "Locked plan: Pit now · Race plan paused". A practice data run
shows as "Practice data run". See [Race plan](#race-plan) and
[Practice data run](#practice-data-run).

### The stop box

From 5 laps before every stop until the car leaves the pits after it, a big
box across Main, under the top bar, says the stop in letters you can read
from across the room. It is there for a practice data run's stop and for
every stop in a race, locked plan or not, and it stays on whichever window
Main is showing (it never hides the timing: the rest of Main is drawn
smaller to make room).

- **The headline:** "BOX IN 5 LAPS", "BOX IN 4 LAPS", "BOX IN 3 LAPS", "BOX
  IN 2 LAPS", "BOX NEXT LAP", "BOX THIS LAP" (amber all over), then "IN THE
  PITS" (a white border) once you are in the pit lane.
- **The fuel,** in the order the game's pit menu has it, leaving out what
  the car does not have: "Energy 100% · Ratio 0.82 · 82 L" for a fuel-ratio
  car (the litres are what the cockpit will show after the stop), "Energy
  85% · Fuel +45 L", "Fuel +45 L" for a car on litres alone, "Fuel: full
  tank" or "No fuel".
- **The tyres,** as Bernie says them: "All New Mediums" (the compound the
  game gives the car, never one it does not have), "All New Tyres" when the
  game gives no name, "All New Wets" for a change to wets, "Keep These
  Tyres", and for Ask Bernie's plans that change only some tyres "Front
  Mediums. Keep Rears.", "Just Front Left." and so on.

It goes as soon as the car leaves the pit lane, and is not shown after the
chequered flag.

### Practice Session (top left, above the map)

At the top of the first column, above the track map (in window 1 when a
window at a time is shown): the big **Practice Session** button. It starts the
[practice data run](#practice-data-run) from the main screen, so you need not
leave the game. When there is a saved plan to pick, **Execute Race Plan** is
beside it, the same size (see [Execute Race Plan](#execute-race-plan)).

- **Press it** and a box opens over the screen, **Practice Session**, asking
  "How long is the practice session?" with two big buttons, **60 minutes** and
  **90 minutes**, and **Cancel**. Press the length of the session you have
  joined: the data run starts, planned on that length, and the box closes.
  The two are different runs and both are needed (see
  [Two sessions](#two-sessions-60-and-90-minutes)). Under each button it says
  whether that session is done for this car, track and tyre, with a tick and
  the date ("✓ done 2026-12-21"), or "still to do". Either can be pressed,
  done or not.
- If the app says no, the box stays open and shows why, in the app's own
  words: "A data run is for a practice session: it cannot be started in a race
  or qualifying." or "No session yet: join a practice session in the game, then
  start the data run."
- **Cancel**, the **Esc** key or a tap outside the box closes it and changes
  nothing.
- **While a data run is on** the button says so, with where the run is:
  "Practice Session: garage", "stint 1", "box", "stint 2" or "done". Press it
  and the box offers **Stop the data run** and **Cancel** instead; stopping
  keeps what the run has measured.
- **Once the run is done** ("Practice Session: done") a press offers **60
  minutes** and **90 minutes** again, for the next run, and **Cancel**: "Data
  run done. How long is the next practice session?"

**Ask Bernie is on the pit screen, not here.** The big **ASK BERNIE** button,
its plan and **Lock this plan** are on the [pit screen](#the-buttons), and the
backtick key works as ever (see [Ask Bernie](#ask-bernie)). A plan you lock
there shows in the main screen's locked-plan banner as any locked plan does.

### Execute Race Plan

Beside Practice Session, the same size and amber: **Execute Race Plan**. It
picks the plan the race follows from the plans you saved in the start
window's [Race Day Brief](#race-day-brief).

**The button is shown only when a plan is available.** In a session that
means at least one saved plan for this game, track and class (what its box
would list); before a session, at least one saved plan of any kind. With none
the button is not there, and Practice Session has the row to itself. Save a
plan in the start window's Race Day Brief and the button appears by itself
within a second or two; nothing needs restarting.

- **Press it** and a big box opens: **Which plan for this race?** In a
  session it lists your saved plans for this game, track and class ("Saved
  plans for Spa, LMGT3."); before a session, every saved plan. Each shows its
  name, its stops and start ("1 stop: box lap 17. Start 100%, ratio 0.92"),
  and the track, car and class it was made for. The plan in use has a tick.
- **Press a plan** and it becomes the race plan: the box closes and, in
  practice, qualifying or warm-up, Bernie says its brief (below) at once.
  Press it again later and she says it again.
- If the app says no, the box stays open and shows why: "This plan is for
  LMP2, not this session." If no saved plan is left to list by then, it says
  to make one in the start window's Race Day Brief.
- **Cancel**, the **Esc** key or a tap outside the box closes it and changes
  nothing.

The plan is kept in `race-plan.json` in the `logs` folder, so it is still there
after a restart. It is followed in a race in that game, at that track, in that
class (see [Race plan](#race-plan)).

### The RACE BRIEF card

In practice, qualifying and warm-up, with a race plan for this track and
class, a big card with an amber border sits under the top bar: **RACE BRIEF**,
the plan's name, the race length ("60 minutes, about 27 laps"), the car and
the class. Under it the plan as one line from lap 1 to the flag:

- **On the left, START:** the load to start on, in the game's order ("Energy
  100% · 19 laps", "Ratio 0.92 · 92 L"), then the tyres ("All New Mediums").
- **At each box lap,** a circle with a little car seen from above, its new
  tyres in white. Above it "BOX L17" and its window when it has one ("window
  L15-19"). Under it the fuel in the game's order ("Energy 60% · 11 laps",
  "Ratio 0.92 · 55 L"; "Fuel +20 L" and "23 L · 8 laps" for a car on litres),
  each corner's tread left when you box ("Tyres left" over "FL 57%  FR 54%",
  "RL 68%  RR 68%"; "Tyres 58% left (worst tyre)" when only the worst tyre's
  wear is known), the tyre call in white ("Keep These Tyres", "Front
  Mediums." over "Keep Rears."), and in grey why those tyres ("Rears 70%
  left: kept" over "55% left at the flag"). Every tyre figure is **% left**,
  the way the game shows tread: a new tyre is 100%. New fronts three laps
  from the flag read about 92% left, never "9%".
  Last, in teal, the stop's **"if wet" fill**: what to set if that stop
  takes All New Wets ("If wet: Energy 55% · 11 laps", "Ratio 0.92 · 50 L
  (estimate)"; "If wet: 50 L · 14 laps (estimate)" for a car on litres). It
  says "(estimate)" unless the plan was made with wet practice for that car
  at that track (see [The "if wet" fill](#the-if-wet-fill)). None for a car
  without wets or a race without them. When Le Mans Ultimate's forecast for
  the race gives that stop's stint a chance of rain, the line above it says so
  in teal, "Forecast rain 40% from lap 18", and the card's note says "Game's
  forecast: rain 40% at half distance." (see
  [The game's forecast](#the-games-forecast)).
- **At the flag,** the lap and the tread left there, saying which tyres are
  new since the last stop ("Flag: new fronts FL 92% FR 91%" over "rears RL 61%
  RR 55%": % left, a new tyre 100%).
- **On the right,** PLAN A (B or C) and its name ("Fewest stops"), and how
  many stops.
- **Under the line,** "Load your race set-up and race fuel before the race.",
  and when the plan was made in another car of the class, a line saying so.

A plan for another track or class shows only one line: "Race plan ELMS Super
60 Spa is for Circuit de Spa-Francorchamps, not this track." The card is not
shown in a race (the banner and the stop box take over) or on a test day.

### Track map and incidents (left)

- The map is drawn from the cars' whole clean laps, never the pit roads (see
  [The map](#the-map)).
  Cars are dots in their class colour; your car is the larger white dot. Cars in
  the pits are faded. Hover over a car for its number, driver, class, place and
  speed in mph.
- A sector under a local yellow is lit amber.
- A car stopped on track is marked with a numbered amber circle (filled while it
  is still stopped). The **Incidents** panel lists the last four, and names a
  "hot spot" where two or more have happened. Bernie says a stopped or slow
  car on the road just ahead of you (see
  [Stopped or slow car ahead](#stopped-or-slow-car-ahead)).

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
- **Practice Track Data Required** (amber, large) under the fuel figures when
  no practice data is stored for this car at this track: no practice data run
  and no practice session here in this class with 3 clean laps. The plans then
  start from earlier sessions and assumed figures. It goes once there is
  practice data (in a practice session, once you have 3 clean laps). See
  [Practice data in the race](#practice-data-in-the-race).
- Under it, the two practice sessions (60 and 90 minutes, see
  [Two sessions: 60 and 90 minutes](#two-sessions-60-and-90-minutes)) for
  this car at this track on the tyres fitted. What is done is in large green
  type: "60 minute session done" (or "60 and 90 minute sessions done"). Below
  it, in smaller amber type, only what is still to do: "90 minute session
  still to do", or "60 and 90 minute sessions still to do". The amber line
  shows even when other practice data is stored, and goes once both sessions
  are done. A session shows done as soon as the data run that completed it
  ends ("Data run complete."), and the **Practice Session** button then
  reads "Practice Session: 60 done" in green.
- Six tiles: **Burn rate** in litres a lap ("practice data run (20 Dec)" until
  your first whole lap when a practice data run measured this car here, see
  [Practice data in the race](#practice-data-in-the-race); "from earlier
  sessions" until your first whole lap when earlier sessions here match the
  conditions, see [Earlier sessions](#earlier-sessions); else "provisional" before a whole lap,
  "from 2 laps" until there are three; and last lap's figure); **Fuel in tank**;
  **Virtual energy** (% left, % a lap and laps left; "n/a" for a car without
  it); **Laps to finish** and the lap time the race is planned on (with "from
  earlier sessions", "class best so far" or "your only lap" when it is not yet
  your own laps, or "practice data run (20 Dec)"); **Fuel to finish** (litres spare, or short); **Pit window**
  ("None", "Now", or "≤ 5 laps", and stops to go).

### Tyres (middle)

- In the header: the compound name ("Medium"); when the game gives weather but no
  name, the kind of tyre ("slicks"). "wear from the practice data run", "wear from
  earlier sessions" or "wear from other conditions" when the wear rate is not yet from your own laps in these
  conditions (see [Tyre wear in the wet](#tyre-wear-in-the-wet)).
- Each wheel's tread left in percent (100 = new: "62% left"), with its wear a lap, or "wear
  rate: measuring" until two clean laps have been driven on it. The bar turns
  amber under 50% and red near the limit.
- "Set 1 · 8 laps on this set · FL reaches the 25% left limit in 31 laps".
- New sets left: "New tyres left: 8 (2 full sets) · from the game" when Le Mans
  Ultimate says, else "Sets left: 3 of 4" counted against `--tyre-sets`.
- Le Mans Ultimate: a puncture (see [Punctures](#punctures)) marks that wheel and
  says "Puncture: FL is down. Box this lap."
- Le Mans Ultimate: a wheel that has come off (see
  [Lost wheel and bodywork](#lost-wheel-and-bodywork)) is marked "WHEEL LOST",
  and the line says "Front left wheel lost. Box this lap: the stop repairs it."
  ("Bodywork off: heavy damage. ..." for the bodywork); the damage line under
  the heading starts with it too.
- A tyre with no tread left shows as failed: "FL has no tread left: punctured or
  destroyed. Pit for tyres."
- Le Mans Ultimate: the brake temperatures, under the tyre temperatures:
  "Brakes FL 520° · FR 540° · RL 410° · RR 420° (cold under 150°C, very hot from
  1000°C)". After a lap judged whole, " very hot" or " cold" follows a brake
  that lap found so, and the line ends with that lap's number (see
  [Brake temperatures](#brake-temperatures)). Not shown with iRacing, which
  gives none.
- **After a spin, contact or tyre hit** (see
  [After a spin, contact or tyre hit](#after-a-spin-contact-or-tyre-hit)), an
  amber line under the wheels:
  - "Spin on lap 12 · still measuring" while the app waits for things to
    settle (about 8 seconds after it stops changing; never more than about
    40 seconds).
  - Then what it took: "Spin on lap 12: lost FL 8%, RL 5% · uneven 61–70% left ·
    repair adds about 25 s at the next stop". "Contact" when the damage went
    up, "Tyre hit" for a lump of tread alone, and ": no tread lost" when no
    tyre lost 1% or more. In Le Mans Ultimate, "Body damage" when the damage
    went up with nothing hit: "Body damage on lap 9: no tread lost · repair
    adds about 12 s at the next stop". "uneven" shows when the most and least worn tyres
    are 5% or more apart. "about" means the repair time is the app's estimate,
    not the game's own figure.
  - "the pit menu is set not to repair the damage" in place of the repair,
    when that is how the game's pit menu is set (iRacing; in Le Mans Ultimate
    the dents are still counted: see
    [After a spin, contact or tyre hit](#after-a-spin-contact-or-tyre-hit)).
  - On iRacing: "Incident on lap 12: tyre wear is measured at the stop", with
    the repair. iRacing measures the tread only in the pit stall.
  - "Damage · repair adds ... at the next stop" when the car is damaged with no
    hit on show.
  - Each wheel that lost 1% or more gets a red edge, and its small line ends
    "· −8% in the spin" (or "in the contact", "in the hit").
  - In the header, "re-measuring since the hit" in place of the wear-from words,
    while the wear rate after the hit rests on fewer than 2 laps.

### Weather (middle)

Under Tyres, only when the game gives weather (both games do; the demo race
only with `--weather`). See
[Weather, tyres and the crossover](#weather-tyres-and-the-crossover).

- The same chip as the top bar, and "declared wet" when iRacing has declared the
  session wet.
- **Rain**: how hard it is raining, in percent, and "for 6 min", "stopped" or
  "none".
- **Track**: how wet the track is on average, in percent, with the words
  ("Lightly wet", "Very wet"), the trend ("getting wetter", "drying",
  "steady") and "dry line" when part of the track is nearly dry while the rest
  is still wet.
- **Track / air**: the temperatures in °C, and the wind in mph.
- A small chart of the last ten minutes: the track's wetness (filled) and the
  rain (dashed line).
- How many cars in your class are on each kind of tyre: "LMGT3: 5 on slicks · 3
  on wets".
- The compounds your car has, and what the game's pit menu is set to:
  "Compounds: Medium, Wet · pit menu set to Wet".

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
  optional link), and the headline: the recommended plan, or "BOX NOW", "BOX
  FOR WETS", "In the pits", "Finished: 24 laps." and so on.
- **After a spin, contact or tyre hit**, a line under the headline: "After the
  spin: Claude is re-checking the plans…" while Claude is asked, then
  "Re-checked after the spin, 12 s ago" (the "s ago" part only while Claude's
  answer is the one on show; "after the contact", "after the hit" or "after
  the damage" for the other kinds). When Claude has not re-checked it (no Claude
  link, a hit that changes nothing the plans rest on, fewer than two plans, or
  a re-check that failed): "After the spin: plans re-estimated from the tyres
  and damage now". Blank while the hit is still being measured, and once you
  or the session have finished.
- **The crossover line**, when the weather is changing or a car in your class is
  on other tyres: "Watching", "Wets at the next stop" (amber) or "BOX FOR WETS"
  (red), with the evidence, for example "Wets 4.2 s a lap quicker (cars #7, #12,
  2 laps)", and under it the sum behind it: "Worth 38 s over 9 laps against
  25 s for stopping now + 7 s margin." A chip says "Pit menu: set New Wet" when
  the game's pit menu is not set to those tyres. With a locked plan that stops
  later it says "Wets quicker: locked plan stops lap 13" instead (see
  [Weather, tyres and the crossover](#weather-tyres-and-the-crossover)).
- **The plan cards**, A, B and C, and the undercut and cover plans U and D when
  they are on offer (purple border). Each card has:
  - its letter and name, and chips: **Recommended**, **Locked**, **Undercut** or
    **Cover**, **Tyre risk** (a set goes past the wear limit on this plan);
  - how it compares on estimate: "quickest est.", "+33 s est.", or for U and D
    sometimes "4 s quicker est.". The estimate is the time in the pits and any
    saving, and once they are measured (your own laps, else a practice data run)
    what the plan loses on track to tyre fade, fuel weight and cold out-laps,
    so a set that fades makes the plans that keep it slower on estimate. In
    iRacing a stop with fuel and tyres takes the longer of the two, not both
    added up: the crew does them at once;
  - the next stop: "Next stop: end of lap 13 · energy to 92% · +4 L · keep tyres
    · about 67 s · out P7 (P7 in class) est." (a fuel-ratio car shows "ratio
    0.95" instead of litres; a stop that changes the kind of tyre says "new
    tyres (wets)"; a car with damage to repair shows "repair +25 s" before
    "about N s", and the repair is already in that time);
  - the stops after it and the total: "Then L22 · 2 stops in all", and "save
    5.5% a lap" on a saving plan;
  - who you come out between: "Comes out 68.0 s behind #42 · 18.4 s ahead of
    #40";
  - in a team race, the swaps: "Lap 44: swap to Test Driver 2" (the first four);
  - in a Le Mans Ultimate race with a forecast chance of rain, in teal, the
    stint of that plan it is most likely in: "Forecast rain 40% from lap 26,
    after the lap 20 stop (game's forecast)" (see
    [The game's forecast](#the-games-forecast)). A mark only: the plan does not
    change for it;
  - the reason it is or is not recommended.
- **Tap a card to lock that plan.** Tap again on another card to change.
- Under the cards: the undercut risk from the car behind (amber), why there is
  no undercut on the car ahead, and the tyre fade line ("Tyre fade 0.40 s a lap
  ± 0.08 · fuel 0.020 s a lap per L (assumed) · cold tyres 1.5 s (assumed) · #93
  due lap 18, fade 0.38").
- Where the pit timing comes from: "Pit timing from the game: fuel 2.2 L/s · four
  tyres 18 s · pit lane 30 s (measured from your stops)", "Pit timing from the
  practice data run: ..." (the figures your data run measured or read from the
  game, when the game does not give its own now), or "Pit timing:
  assumed". The pit lane says "measured from your stops" (two stops or more
  that agree), "measured from one stop", "from the practice data run" (until
  a stop of your own here has timed it), "from the game", "from the other cars'
  stops" (before a stop of your own here: what the lane cost three or more cars
  of your class this session) or "assumed" (32 s, until then). With Le Mans
  Ultimate it adds the time the next stop stands still, from the game's own
  estimate with the repair: "stand still 48.2 s (the game's estimate, repair
  30 s from the game)".

### Timing (right)

- "Class ahead #5 Test Driver 4 0.9 s, closing 0.48 s/lap, pace 1:49.812 · Class behind #28 ...
  · Class pace 0.3 s off #12"
  The closing rate shows once the same car has been there for two crossings of
  the line. A stop is not pace: over a lap with a stop in it (that car's or
  yours) there is no closing rate, and "boxed" shows when that car stopped
  ("Class ahead #5 Test Driver 4 32.4 s, boxed"). "trend closing 0.4 s/lap"
  shows while the gap trend the radio says (above) is steady. "pace" is the
  car's race pace: the middle of its last five laps that count (from three).
  "Class pace" (a race) is how far your race pace is off the fastest among the
  other cars of your class ("yours, 0.2 s up" when you set it).
- The table: place, class, car number, driver, gap to the leader ("Leader",
  "+1 lap", or a dash while it is not known), last lap ("In pit" while in the
  pits), **Pace** (the car's race pace, as above; a dash before it has three
  laps that count), the three sector times (purple: class best, green: the car's own best;
  in Le Mans Ultimate never from a lap the game did not count, which shows its
  times without colours),
  pit stops and **Tyre**: S (slicks), I (inters), W (wets) or ? (not known). A
  letter in grey italics was worked out by the app, not reported by the game;
  hover over it to see how it is known and since which lap. It shows the leader
  and the cars around you.
- In a race the gaps to the leader always run in the order of the places: a
  car's gap is never shown smaller than that of the car one place ahead of it.
  Each gap is worked out at that car's own pace, so a car just out of the pits
  on new tyres could read closer to the leader than the car in front of it (at
  Barcelona: P6 +42.0, P7 +40.9). It now shows level with that car (+42.0).
- In a Le Mans Ultimate race, the gaps between cars of your class on the same
  lap are the game's own timing gaps where the game gives a valid one (as on
  its own timing screen), and the app's own figure otherwise: for cars of other
  classes, cars a lap or more apart, and in iRacing.
- In an iRacing race, until the app has a lap of its own to tell how the lap's
  time is spread round the track (the first lap, after a reset), the gaps in
  seconds use iRacing's own estimate of where each car is in the lap's time
  (`CarIdxEstTime`), where it fits the car's place on the lap.
- In practice, qualifying and warm-up the places go by best lap, and so do the
  gaps: the column is headed **Best gap**, the fastest car shows "Fastest",
  and every other car the difference between its best lap and the fastest
  car's, to a thousandth ("+0.312"), never "+2 laps" from where it is on the
  road. The line above reads "Class ahead #5 Test Driver 4 0.438 s on best
  lap", with no closing rate. A car with no lap time yet shows a dash.
- At the end of the "Class ahead ... Class behind" line: "Your best sectors
  31.42 / 34.66 / 36.80", your best valid time in each sector this session (a
  dash for one not set yet). These are the times the "Fastest sector" call
  speaks about.

## The pit screen

Address `/pit`. Built to be read at a glance while driving: one big call in the
middle, three gauges (four with the track limits), in a race two lines for the
rivals' pit stops, and big buttons. It works on a tablet held in landscape or
portrait, and on a short, wide screen too (a 1080p projector or TV at 200%
Windows scaling): each gauge's figure is sized from the height the gauge has,
so it always fits its box.

### The top bar

The session ("Practice", "Qualifying", "Warm-up", "Race" or "Test day"), lap,
time left, your class place and class ("P5 Hypercar"), the flag (worded as
on the main screen: "Yellow: sectors 1, 2", and "Full course yellow" only with
iRacing), one short
weather chip, and any message ("Waiting ...", "Data stopped ...", "No data from
the app"). The tabs to the other screens are in the bar above it; the Pit tab is
the one filled in.

The weather chip is the only weather on the pit screen: "Dry", "Light rain ·
track 40% ↑" (the percentage is always how wet the track is, the arrow means
getting wetter), "Drying 25%" or "Wet 30%". It is amber while it rains or the
track is wet, and hidden when the game gives no weather.

### The big call

Above it, small: "Locked plan: Run long", or "Recommended: plan A, Run long (not
locked)". With nothing locked, the pit screen follows the recommended plan.
While a plan picked with Execute Race Plan is followed the line reads "Race
plan: ELMS Super 60 Spa" (see [Race plan](#race-plan)), and during a practice data run
"Data run: set this in the garage", then "Data run: 3 of 12 measured" (see
[Practice data run](#practice-data-run)).

| Call | When | Colour |
|---|---|---|
| "Box in 5 laps" | The stop is two or more laps away | Plain; amber border from 3 laps |
| "Box next lap" | The stop is at the end of the next lap | Amber border |
| "BOX THIS LAP" | Pit at the end of this lap | Amber |
| "BOX NOW" | The car cannot do another lap on its fuel or energy | Red |
| "BOX FOR WETS" (or "BOX FOR INTERS"; back to the dry kind by your car's dry compound, "BOX FOR MEDIUMS" in a GT3, and "BOX FOR SLICKS" only when the car's dry compound is not known) with the evidence under it, for example "Wets 4.2 s a lap quicker (cars #7, #12, 2 laps)" | The lap times say the other tyres are quicker by more than the extra stop costs, and no locked plan stops later (see [Weather, tyres and the crossover](#weather-tyres-and-the-crossover)) | Red |
| "BOX THIS LAP" with "Front left wheel lost." or "Bodywork off: heavy damage." and what the stop takes, with "Repair" | Le Mans Ultimate: a wheel or the bodywork is off (see [Lost wheel and bodywork](#lost-wheel-and-bodywork)). Not in the pit lane. | Red |
| "BOX THIS LAP" with "Puncture, front left." and what the stop takes ("Front Mediums. Keep Rears.") | Le Mans Ultimate: a tyre is punctured (see [Punctures](#punctures)). The tyre gauge says "Puncture, front left: box this lap". | Red |
| "BOX THIS LAP" with "The front left tyre has failed." | A tyre has failed | Red |
| "In the pits" | You are in the pit lane | White border |
| "No stop needed" | The plan has no more stops | Green border |
| "Save fuel" | No stop, but only if you use less: "No stop if you use 2.70 L a lap or less: 5% less than now." | Amber border |
| "Tyre warning" | The fuel lasts but the tyres do not, and which plan stops for tyres | Amber border |
| "No plan yet" | Still waiting for a clean lap | Plain |
| "Chequered flag", then "Finished" (or "Stopped") | The race is over | |

Under the call, when they apply:

- **"DRIVER CHANGE"** and the name of the driver who gets in (team races).
- What to take: "Energy to 85% · Fuel +40 L · All New Mediums" (the tyres in
  the words the voice uses). For a fuel-ratio car: "Energy to 85% · ratio
  0.95 · All New Mediums". A stop that changes the kind of tyre says "All New
  Wets", or the slicks by their compound ("All New Mediums"): never "Slicks".
- Where you come out: "Out P14 (P5 in class)" with a small "est." ("Out P14"
  with one class in the race).
- A small line: "End of lap 13 · stop about 67 s · then lap 44", with "· wets
  at this stop" when the change of tyres is at the stop already planned, or "·
  wets quicker now" when a locked plan stops later than the lap times say.

Below the call is a warning row, used only when needed:

- red: every warning that applies, joined by " · ", for example "Cannot reach
  lap 13 on the fuel you have. Box by the end of lap 12.", "Fuel ratio too low:
  set 0.95", "Pit menu fuel too low: set 51L/5 laps" (a car without virtual
  energy: see [Pit menu fuel](#pit-menu-fuel-le-mans-ultimate-and-iracing)), "Set DRIVER to Test Driver 2 in the pit menu.", "Pit menu: set New
  Wet" (the game's pit menu is not set to the tyres the app calls for);
- amber: an undercut on offer ("Undercut #44: box lap 16, 2 laps before they're
  due (lap 18, from their stints). Gain 10-20 s on a 6.2 s gap. Out P6, about P2
  after the stops, ahead of #44."), or the risk of one ("Undercut
  risk: #12 could get ahead by boxing lap 17 (from their stints). Cover it: box
  lap 17." or "#12 has boxed. Cover: box this lap."). It stays while a U or D
  is locked;
- amber box: after a spin, contact or tyre hit, "SPIN: FL −8 · RL −5 · uneven ·
  repair +25 s · plans re-checked" ("CONTACT" or "TYRE HIT" for the others,
  and in Le Mans Ultimate "BODY DAMAGE: repair +12 s · plans re-estimated"
  when the damage went up with nothing hit).
  While it settles it reads "SPIN: measuring". The last part is "measuring",
  "re-checking" (Claude is being asked), "plans re-checked" (Claude has
  answered) or "plans re-estimated" (Claude has not re-checked it: no Claude
  link, a hit that changes nothing the plans rest on, fewer than two plans, or
  a re-check that failed). On iRacing: "INCIDENT: wear measured at the stop", with the repair.
  It clears by itself: it shows while the hit settles, until 90 seconds after
  the hit began, while Claude re-checks, and while a repair of 1 second or
  more is still to come. One point of body damage with nothing hit, on a car
  that had no damage before it, is shown for a minute only (until 60 seconds
  after it began, and while Claude re-checks), repair or not: the repair is
  still in the plans and in the stop's time. On a car that already has damage
  it stays until the repair, like any other. Hidden once you have finished.

### The gauges

- **Fuel**: laps left on fuel, litres in the tank and litres a lap.
- **Virtual energy**: laps left on energy, % left and % a lap ("This car has no
  virtual energy" otherwise).
- **Tyres**: the worst tyre's tread as % left ("% left, worst"), which tyre reaches the limit and when, and
  new tyres or sets left. After a hit that took 1% or more off a tyre, it shows
  all four corners instead (front left and right on top), the hit ones in red,
  until new tyres (or the stop that repairs the damage from that hit).

Each has a coloured edge: red under 2 laps, amber under 4, green otherwise.
The big figure in each gauge is as large as its box allows, and is never drawn
outside it: on a short screen it is smaller, not cut off.

- **Track limits** (Le Mans Ultimate only, and only when the game says): a
  black-and-white flag and "2.5 / 4", your points and the penalty, with
  "1.5 points to the penalty", "Next one is a penalty" or "Penalty reached"
  under it. Grey normally, amber one point before the penalty, red at the last
  step before it (see [Track limits](#track-limits)). It takes a fourth column
  beside the other three; with iRacing, the demo race, or track limits off in
  the game it is not there at all.

Under the gauges, Le Mans Ultimate only, one small line when there is something
to say: what the damage costs and whether to repair it, and the car's
condition as the game gives it (see [Damage: repair or carry on](#damage-repair-or-carry-on)).
It sits above the buttons, so they never move for it.

### The rivals' stops

In a race, two lines under the gauges: one for the car of your class just
ahead and one for the car just behind, the same two cars as the main
screen's "Class ahead" and "Class behind". Car numbers only, no names:

- "AHEAD #23 · IN THE PITS · 1 stop · due lap 14 (est.)"
- "BEHIND #51 · BOXED THIS LAP · 2 stops · due lap 15"

Each line, in this order:

- **"IN THE PITS"**, on amber, while that car is in the pit lane; **"BOXED
  THIS LAP"**, in amber letters, when it was in the pit lane during the lap
  you have just finished (where the main screen's line says "boxed"); nothing
  otherwise. It is only shown for a car that was already next to you a lap
  earlier: when a stop changes which car is next to you, the new car's line
  does not say it.
- How many stops it has made: "no stops", "1 stop", "2 stops" (the game's
  count; with iRacing a drive-through counts as one). The game decides when
  the count goes up, as the car comes in or during the stop, so "IN THE
  PITS · 1 stop" can be a car making its first stop.
- Its next stop: **"due lap 14"**, the lap the app expects its next stop
  on. "(est.)" after it means the lap is taken from its class's stops or
  from earlier races at this track, not from the car's own stints. **"past
  its stop lap"** means it has run past the latest lap it could have been
  due, so when it stops is not known. **"next stop not known"** means there
  is nothing to go on yet.

The next stop is left out, with the rest of the line still shown, when the
app has no figure for that car at that moment. For either car: while you are
in the pits, and before there is a plan (the first clean lap). For the car
behind only: once you have no stop left to make (after your last stop, or in
a race you run without one), and while it is too far back to matter to your
stop. So in the last stint the line for the car behind is just "BEHIND #51 ·
2 stops", while the line for the car ahead keeps its next-stop part. Pace and
gaps are not here: they are on the main screen's timing panel.

A line is hidden when there is no car on that side (you lead the class, or
are last in it). Both are hidden outside a race, once the race is over, and
in [Track Guide Mode](#track-guide-mode). Nothing here is spoken: Bernie's
own calls about rivals' stops are as they were.

The big call comes first. The lines take their height from the call and the
gauges, so they give way whenever they would leave the call less than about a
sixth of the screen's height, and come back when there is room again:

- On a short screen (a 1080p projector at 200% Windows scaling, 540 points
  tall) with three plan buttons: as soon as a row of warnings is showing (the
  red warning, your own incident or the traffic row). The amber undercut
  line on its own, when it fits one row, still leaves them, and so does one
  row of warnings with only one or two plan buttons.
- On a 720-point screen (1280 by 720): with two rows of warnings or more.
- On a full 1080-point screen (1920 by 1080) they stay, three rows of
  warnings included.
- A phone held on its side has no room for them at all.

The buttons never move when they come and go. Le Mans Ultimate and iRacing
alike.

### The buttons

- **"Lock A · Run long"** and so on, one per plan, with its pit lap, number of
  stops and how it compares ("+33 s" or "quickest"). Lock and unlock U and D the
  same way while they are on offer.
- The locked plan's button is white: "Locked: A · Run long ... tap to unlock".
- **Voice: on / off** switches the spoken calls. **Test voice** says "Race
  engineer voice check. Box this lap." even when the voice is off.
- **ASK BERNIE**, at the left of the same row as the plan buttons, with the
  BERNIE icon: asks for one
  plan for boxing next lap, as the backtick key does (see
  [Ask Bernie](#ask-bernie)). It shows "checking…" while the plan is worked
  out, then the plan, and **Lock this plan (12 s)** counting down; "✓ API"
  beside its name when Claude will work it out. The plan and Lock this plan
  show in a row of their own just above the buttons, only while there is an
  offer: the buttons keep their places when it comes and goes, so a press
  never lands on a different button. On a phone held upright Lock this plan
  is the full width of the screen. Greyed out, and doing nothing, when Ask
  Bernie is switched off.
- A press on a plan or voice button in the instant after the buttons have
  moved (the "Last call" line under them growing as the voice speaks) is not
  taken: press again.
- Under the buttons: "Last call: ..." the last thing the voice said.

## The chequered flag

When your own car crosses the line to finish a race, the main screen and the
pit screen play a chequered flag video, about 10 seconds long, over the whole
screen (the tabs and, on the pit screen, Ask Bernie too). It is muted: Bernie still speaks
through the PC as usual. It goes away by itself at its end; tap or click
anywhere on it to close it at once.

- Le Mans Ultimate and iRacing alike, and at the end of the demo race.
- A race only: never in practice, qualifying, warm-up or a test day.
- Your finish, not the leader's: when the leader takes the flag and you still
  have a lap to drive, it waits for your own crossing of the line.
- Not if you retired, were disqualified or stopped before the line (in
  iRacing every car is called "finished" when the session ends; a car that
  never crossed the line gets no flag).
- Once for each finish, on each screen. A screen opened more than about 15
  seconds after your finish plays nothing, so an old finish never plays
  later. Changing tabs in that time does not play it again.
- The app must have seen your finish happen: started after you crossed the
  line, however soon after, it plays nothing.
- If the browser cannot play the video, nothing is shown and the screen is as
  it was.

## The last lap after the clock

In Le Mans Ultimate's practice, qualifying and warm-up, the lap you are on
when the clock runs out still counts once you finish it, though the game
already says the session is over. So Bernie keeps going until you cross the
line: the lap time, sector and best lap calls are made as on any lap ("Lap
1:39.2, best lap." at the line). Then she goes quiet, as at the end of any
session. She goes quiet at once if you drive into the pits or go back to the
garage instead (or to the monitor), and 10 minutes after the clock ran out if
you never finish the lap. That last lap counts for the fuel, energy and tyre
wear figures, and for a practice data run (see
[Practice data run](#practice-data-run)).

In iRacing it is the same in practice, qualifying (Lone Qualify too) and
warm-up: iRacing shows the chequered flag as the clock runs out, and the lap
you are on still counts. Bernie keeps going until you cross the line, then
goes quiet; at once if you drive into the pits, and at the cool-down (the idea
from CrewChief). Not yet seen live.

A race is as it was: the leader's chequered flag ends it, and you finish at
your own next crossing of the line.

## The stops page

Address `/stops`, the **Stops** tab. It will show rivals' pit stops once the
app has recorded some. In this version so far it says the Stops screen is
coming; the tabs work there as everywhere, and the Pit tab still shows the pit
call.

## The review page

Address `/review`. Every lap you drive is logged on your PC, per track and per
session, the demo race included. The tabs are at the top as on every screen,
and the Pit tab shows the pit call while a race runs, so you can look back at a
lap without missing a box call.

- Buttons for each track you have driven.
- Averages for the track over clean laps: laps logged, best lap, fuel and energy
  a lap, and wear a lap per tyre.
- A list of sessions (start time, the session: "Practice", "Qualifying",
  "Warm-up", "Race" or "Test day", and for a log from before 0.7.3 just "Race"
  or "Not a race"; class, laps, best and average lap, fuel and
  energy a lap, wear a lap per tyre ("FL wear / lap"), tyre sets, and **Conditions**: "Dry", "Wet", or
  "Mixed (5 wet)" with the number of wet laps). Tap one to see it.
- A chart of tread left per tyre, lap by lap (% left, a new tyre 100%), with pit
  stops as dashed lines. The lap list gives each tyre's "% left" and its "wear / lap".
- **Pit stops:** each stop with the time it lost (the in-lap and out-lap against
  an ordinary lap of that session), the time in the pit lane and stood still,
  what the plan expected, **Rejoin: said / came out** (the place predicted one
  lap and half a lap before the pit entry, at it, stopped and leaving, against
  the place you came out in: "1 lap P7, ½ lap P7, entry P7, stopped P8,
  leaving P8, out P8"), the fuel and energy that went in, which tyres were
  changed, and **why it took that long**: "penalty served", "contact in the pit
  lane", "damage repaired", "driver change", "stood 12 s longer than the pit
  menu's estimate", "lost 15 s more than planned", or "lost 27 s more than stop
  2, which did as much or more". Stops from races before the log was kept are
  worked out from the laps: what went in from the fuel, energy and tread either
  side; a stop where nothing went in is marked "a drive-through?"; a slow pit box
  shows as "the out-lap's first sector (the pit box) took 27 s longer than at
  the other stops".
- Lap by lap: lap time, place, fuel and energy used, tread and wear per tyre,
  the set, **Rain %** and **Wet %** (the lap's average), **Track °C** (as the lap
  began), **Tyre** (the compound the lap began on, with "(wets)" or "(inters)"
  when not slicks), and notes ("pit stop", "yellow"). Laps on a wet track (10%
  or more) are tinted blue. A lap with a spin, contact or tyre hit has it first
  in the notes, with what each tyre lost (1% or more) and the damage it added,
  if any: "spin −8% FL, −5% RL, damage +3". Damage that went up with nothing
  hit (Le Mans Ultimate) reads "no contact seen, damage +1".

A lap counts as wet when the track was 10% wet or more on average over it. Logs
from before the app recorded the weather show dashes in the weather columns and
count as dry.

The logs are in the `logs` folder next to `RaceEngineer.exe` (from source: in
the folder you started it from). They hold your own lap data only, no driver
names.

## Race plan

A race plan is the plan the engineer follows in a race: the laps you stop on
and the tyres at each stop. Make it in the start window's
[Race Day Brief](#race-day-brief), save it, then pick it on the main screen
with [Execute Race Plan](#execute-race-plan). In practice, qualifying and
warm-up the main screen shows it on the
[RACE BRIEF card](#the-race-brief-card) and Bernie says it (see
[The race brief](#the-race-brief)); in the race she calls it stop by stop, and
plans again if the race drifts away from it.

(The Race plan web page that was at `/plan` is gone, with its links on Main,
the pit screen and Setup. Its addresses, `/api/plan` and the rest, are still
there for scripts: see API.md.)

The app only reads the game. Every number in a plan is advice: you set the
energy, the fuel ratio and the tyres in the car yourself.

### What a pit spread is

A pit spread is one way of placing the stops in a race. Take a race of 94
laps in a car whose full load lasts 30 laps. It needs three stops, and there
are three plain ways to place them:

| Spread | The stints | Stops at the end of lap |
|---|---|---|
| **Long first** | 30, 30, 30, then 4 laps | 30, 60, 90 |
| **Short first** | 6 laps, then 30, 30, 28 | 6, 36, 66 |
| **Even split** | 24, 23, 24, 23 | 24, 47, 71 |

Short first's last stint is 28 laps, not 30: every plan keeps room in its last
stint for the race to run 2 laps longer (see
[Room for a race that runs long](#room-for-a-race-that-runs-long)).

All three finish the race on three stops. They differ in the fuel you carry,
the age of your tyres and the tyre sets you use, so they do not take the same
time. For a car filled in litres (3.24 L a lap, a 100 L tank) on the app's
assumed figures, the even split is the quickest, long first is about 4 seconds
slower over the race, and short first about 40 seconds slower: it starts light
and has to put in at its stops what it did not start with.

There are six spreads (`/api/plan/spreads` lists them for a script). Only those
that fit the race are listed, leaving out one whose stops are on the same laps
as one already listed:

| Spread | What it is |
|---|---|
| **Long first** | Full stints from the start, then one short stint to the finish. |
| **Short first** | One short stint first, then full stints to the finish. |
| **Even split** | Every stint about the same length. |
| **Tyre life** | Shorter stints, so no set of tyres is run for long. |
| **One more stop** | One more stop than the car needs, with every stint about the same length. Listed only when it comes within 30 seconds of the quickest. |
| **No stop** | The load the car starts on reaches the finish. |

No spread plans a stint to the very edge of a load: each keeps 0.3 of a lap
in hand on top of the usual reserve, so a lap that uses a little more
does not knock the plan over. No spread counts on a cheap stop under a yellow
flag either: Le Mans Ultimate has no safety car and no working full-course
yellow, so every stop is planned at racing speed.

### Room for a race that runs long

A race seldom runs exactly the laps you planned. A race to the clock moves
with the pace, the stops and when the leader crosses the line. So every plan,
for a race in laps or in minutes, has room for the race to run up to 2 laps
longer.

- The room is in the last stint only: it is never planned longer than a full
  load less 2 laps. The stints that end at a stop are not cut short for it.
  (Long first's last stint of 4 laps already has the room. Short first moves
  a lap or two from its last stint to its first, so 4, 30, 30, 30 is now 6,
  30, 30, 28.)
- A race that runs 1 or 2 laps longer keeps the same box laps. There is no
  "Plan changed" and no extra stop. The last fill is worked out live, so it
  reaches the real finish.
- What it costs: Short first starts a little heavier (its first stint is a
  lap or two longer), a plan with no stop starts with 2 laps more fuel, and a
  race within 2 laps of needing one more stop gets that stop in its plans.
- In a race to the clock Bernie also allows for the time of the stops still
  to come when she checks the plan still fits, so the plan is not changed
  early for laps the stops will take away.
- A race 3 or more laps longer can still need a stop the plan does not have
  (see [Known limits](#known-limits)).

### The race plan kept

- One race plan is kept at a time, in `race-plan.json` in the `logs` folder:
  the plan you picked with Execute Race Plan, with its name, its race, its
  stop laps, its tyres and its figures. It is still there after the app is
  restarted.
- It is followed in a **race** in that game, at that track, in that class.
  It is not followed in practice or qualifying. A plan for another class at
  the same track (a GT3 plan in a Hypercar) is not followed.
- The plan fixes the **laps you stop on** and the **tyres at each stop**. How
  much goes in at each stop is worked out live in the race, for the stint to
  the next planned stop. A stop that changes only some tyres is called in
  the race as planned: the countdown, the box lap, the repeat key and Main's
  stop box say "Front Mediums. Keep Rears." (or the side, or the one tyre),
  as Bernie's brief and the RACE BRIEF card do. The tyres are counted four
  to a set, so a stop for the fronts uses half a set. If the plan is
  re-worked in the race (a missed stop, a stop fewer, the weather), each
  stop keeps the plan's tyres while every corner still lasts to the next
  stop; if not, the tyres are planned again from each corner's wear now, by
  the brief's own rule. A stop for wets is always "All New Wets".
- Pick another plan with Execute Race Plan to change it.
- With logs switched off there are no saved plans and no race plan is kept.

### The race brief

In practice, qualifying and warm-up, with a race plan for this track and
class, Bernie says the plan through, in the game's order:

> "Race plan: ELMS Super 60 Spa. 60 minutes, about 27 laps. One stop. Race
> start: virtual energy 100 percent, 19 laps. Fuel ratio nought point
> ninety-two. You should see 92 litres. All New Mediums. Stop 1, box lap 17:
> energy to 60 percent, 11 laps. Fuel ratio nought point ninety-two. You
> should see 55 litres. Tyres about 54 percent left, front right the lowest.
> Keep These Tyres. That gets you to the flag. Load your race set-up and set
> race fuel before qualifying ends. I'll call each stop in the race. If it
> rains, the first wet stop is about 55 percent."

The last line is the first stop's "if wet" fill, said once at the end and kept
short so the brief does not get longer than it needs to: the laps, the ratio
and the litres of every stop's wet fill are on the RACE BRIEF card, and in the
race the wets stop's own call gives the real fill. It is left out for a car
without wets, a race without them or a plan with no stop.

With Le Mans Ultimate's forecast for the race (read in this practice or
qualifying), Bernie adds one line before it, "Rain 40 percent forecast at half
distance.", and the "if it rains" line is for the first stop the forecast
marks, not always the first stop. A later stop is named by its lap, so its
fill is never taken for the first stop's: "If it rains, the wet stop on box
lap 18 is about 55 percent." A forecast with no rain in it, or none at all,
adds nothing.

A car on litres: "Race start: fuel 60 litres, 22 laps. All New Mediums. Stop 1,
box lap 20: fuel, 20 litres. Tyres about 58 percent left. All New Mediums."
and at the end "If it rains, the first wet stop is about 23 litres in the
tank."
When only the worst tyre's wear is known she says "Tyres about 58 percent
left" with no corner. The tyres are always said as percent left, as the game
shows tread.

| When | What she says |
|---|---|
| You press Execute Race Plan in practice, qualifying or warm-up | The full brief, at once (when the radio is free), wherever the car is. Each press says it again. |
| You join a practice, qualifying or warm-up at the plan's track | The full brief once a session, in the garage or the pits, after any practice data run lines. |
| 5 and 2 minutes left in practice and qualifying | "Five minutes left in qualifying. Load your race set-up. Race fuel: virtual energy 100 percent, 19 laps. Fuel ratio nought point ninety-two. You should see 92 litres." Once each, after anything urgent. |
| The repeat key in practice, qualifying or warm-up | The short brief: "Race plan: ELMS Super 60 Spa. Race start: virtual energy 100 percent, 19 laps. Fuel ratio nought point ninety-two. You should see 92 litres. Box lap 17." |
| A race | No brief: only "Race plan: ELMS Super 60 Spa. First stop lap 17." when the plan is first followed. |
| A test day | Nothing. |

One line each, once, when the plan does not fit the session:

- another track: "Race plan ELMS Super 60 Spa is for Circuit de
  Spa-Francorchamps, not this track.";
- another class: "Race plan ELMS Super 60 Spa is for LMGT3, not this class."
  (it is not followed in the race either);
- the same class in another car: "Plan made in the McLaren 720S GT3; you're
  in the Ferrari 296 GT3: fuel figures may differ." (the brief is still said).

The brief is worked out again from the figures the plan was saved with, so it
says what the race will call. A plan whose saved copy has been deleted from
the Race Day Brief still gets a brief, with all four tyres or none at each
stop and the worst tyre's wear.

### In the race

The plan waits for your first clean lap: until then the pit screen's line
over the big call ends "Race plan: waiting for a lap". Then:

- Bernie says, once: "Race plan: ELMS Super 60 Spa. First stop lap 30." (the
  plan's own name; "Race plan: no stop." for a race on one load).
- The main screen's banner reads "Race plan: ELMS Super 60 Spa" with the same
  countdown a locked plan gets ("Box in 4 laps", "Box next lap", "BOX THIS
  LAP"), what to take, and the later stops. The pit screen shows the same line
  over the big call. There is no Unlock button for it: pick another plan with
  Execute Race Plan to change it.
- The box calls are the ones you know: "Box in 5 laps.", "Box in 3 laps.",
  "Box next lap." and "Box this lap.", each with the whole stop: "Box in 3
  laps. Energy to 85 percent, 14 laps. Fuel ratio 0.84. 80 litres. All New
  Mediums." After each stop the countdown goes on to the next planned lap.
- If what the stop takes moves after "Box this lap." was said, the box call is
  said again with the new figures: what you heard last is what to set. From
  three quarters of the way round the lap it no longer moves.
- The plans read-out begins "Race plan followed.", and the plan picker is not
  asked while the plan is followed: the Strategy panel says "Not asked while
  the race plan is followed". A re-check after a spin or contact ends "Race
  plan still followed."

**When the plan changes.** A lap or two of drift in what the car uses changes
nothing: the fills take it up. When the plan no longer fits the race (you
cannot reach the planned lap, a stint is now longer than a full load, the race
turned out shorter or more than 2 laps longer, or you drove past a stop), the
same spread is placed again over what is left of the race, with your tyre
choices kept. A
**Short first** plan stays short first: when a race turns out 3 or more laps
longer than the plan was made for and a stop has to be added, the stop added
is a short one early in what is left, not one at the end. (1 or 2 laps longer
is not a change: the plan has room for it.) Then:

- Bernie says at once "Plan changed. Box lap 16." When that stop is this lap,
  the next, or 3 or 5 laps away she adds what to take (and it takes the place
  of that lap's countdown call): "Plan changed. Box lap 16. Energy to 85
  percent. Fuel ratio 0.84. All New Mediums." With no stop left: "Plan changed. No
  more stops." Never more than one of these a lap.
- The screens show why, on that lap and the next: "Plan changed. Cannot reach
  lap 22 on the fuel you have. Next stop lap 16." The other reasons read "Not
  enough fuel to reach the finish without another stop.", "The race is
  shorter than planned.", "A stint is now longer than the car can go on a full
  load.", "Fewer stops are needed now." and "The stop that was added is not
  needed after all."
- A change that can wait is made as you cross the line, not in the middle of
  a lap, and one wrong reading for a few seconds changes nothing. On a lap
  whose stop has been called, the plan is not changed: you make the stop as
  called.

**When the plan is let go.** If the spread cannot be placed again at all,
Bernie says "Race plan off. Following the best plan." and the engineer goes
back to its own plans for the rest of the race.

**Locking another plan pauses it.** You stay in charge. Lock A, B or C, the
undercut, the cover or an Ask Bernie plan and that plan comes first: the
banner reads "Locked plan: Pit now · Race plan paused". Unlock it and the
engineer goes back to the race plan, from where the race is now.

**A quicker plan.** When one of the engineer's own plans has stayed 10
seconds or more quicker, the banner still points it out with its button to
switch. It is shown, never said.

**Rain.** The race plan does not hold you out on the wrong tyres, and it is
not dropped when the weather turns. While nothing is locked, the wets (or
slicks) go on at the plan's own next stop when waiting for it pays ("Wets at
the next stop.", then the countdown ends "... All New Wets."); when waiting
costs more, the call is "Box for wets. Wets 9 seconds a lap quicker." with
what to take, on the lap the engineer would call it. That stop counts as the plan's next
stop, and the plan is placed again from there, with one "Plan changed. Box lap
21." (on the screens: "Stopped for wets on lap 10."). A plan you locked
yourself keeps its own lap, as before: "Wets quicker. Locked plan stops lap
13."

While the race plan is followed, the sums for wets (or slicks), now or at the
next stop, are made against the race plan's own stops, not the engineer's own
plans. If your planned stop is this lap or next, it is raining on a track 30%
wet or more and two or more cars in your class are already on wets, the wets
go on at that stop even before their lap times are in: the stop does not go by
on slicks with "Box for wets." a lap later. Their lap times can still call it
off.

If "Wets at the next stop." was said and the lap times turn back before that
stop (the rain stops), Bernie takes it back once with the stop as it now
stands: "No wets after all. Box lap 12. Keep These Tyres." Main's stop box
shows "No wets after all" through the next lap. Wets due again in the same
shower are called again. If a stop called for wets leaves you on your
Mediums, she says "You're still on Mediums." at the pit exit.

Back to the dry tyres every one of these calls names your car's dry compound,
as the pit menu does: "Box for Mediums. Mediums 3 seconds a lap quicker.",
"Mediums at the next stop.", "No Mediums after all." and "BOX FOR MEDIUMS" on
the screens (a GT3 in Le Mans Ultimate has Mediums and Wets only). "Slicks" is
said only when the game gives no name for the car's dry tyres.

**Tyres that will not last.** When the tyres on the car will not reach the
plan's next stop for tyres, or the flag, inside the wear limit, Bernie changes
the plan so they do, rather than only warning. She goes by the wear this set of
tyres has measured as the laps come in (from its second lap on the kind of tyre
on the car), so wets kept on a drying track, which wear fast, are caught as
soon as their laps show it. The latest planned stop by then takes new tyres;
else the next stop comes forward to the last lap they reach; else a stop for new
tyres is added there: "Plan changed. Box lap 31." on the radio and "Plan
changed. The tyres will not last to the finish." on Main. A plan from the Race
Day Brief that changes some tyres only has its corners worked again by the
brief's own rule (for example "Front Mediums. Keep Rears." when the fronts wear
faster than planned). This is for the race plan only, not the practice data
run. When the dry tyres are quicker on a drying track, the stop is for them,
and if boxing for them now pays against that stop she says so at once: "Box for
Mediums. Mediums 5 seconds a lap quicker." Then the plan is not first changed
to new wets, so you never hear "All New Wets." and "Box for Mediums." in the
same lap. In the simulator's race with rain from minute 10 to 30 and the even
split, the wets kept at the lap 22 stop would have gone below the limit before
the flag; now she says "Box for Mediums." on lap 26, and the Mediums go on that
lap and last to the flag.

Once the weather has changed (a shower has begun, or you are on the other
kind of tyre), a stop the race plan no longer needs is dropped: slower wet laps
make a race run to the clock shorter. "Plan changed." says the new first stop,
and the screens say "Fewer stops are needed now." On wets, the stops are worked
out from the wets' own wear, burn and lap time (your laps on them, else a
practice data run on wets, else earlier sessions) until the new set has laps
of its own, never from the plan's dry wear.

A plan made in the dry (the Race Day Brief keeps the conditions it was made
in) on a race that starts wet says so once: "Race plan was made dry. Stops
will be re-worked as it goes." It is followed all the same.

**Bernie re-checks the plan in the rain** (with your Claude key and the start
window's "Ask Claude to pick between the plans" tick). While it is wet
(raining, or the track 10% wet or more) and your race plan is followed,
Bernie (Claude) looks at the plan again when it turns wet, every 5 laps after
that, every time you press Ask Bernie, and once more when it has dried. She
keeps the plan or moves its stops; the app's own sums check her stops first,
and a change the car cannot drive (the fuel, the tyres, the tyre sets) is not
made: "Bernie's change did not work out: plan kept." A change she makes is
said like any other, "Plan changed. Box lap 11.", and Main shows "Plan
changed. Bernie re-checked the plan in the rain." Under the plan Main says
each check for a lap, with "(API)" after it: "Bernie re-checked the plan:
keep it. Watch: the rain on sector 2." When the weather swings she says so
once, by the tyre's own name: "The rain is building: Wets may be needed
soon." or "The track is drying: Mediums may be needed soon." When to box for
wets or back onto Mediums still comes from the lap times (above). She never
names a tyre the car does not have and never counts on a yellow in Le Mans
Ultimate. Without a key or the tick nothing is asked: the app's own sums do it
all, as before. Each check is an API call (one each 5 laps in the wet, and one
for each Ask Bernie press in the wet), and each is in the radio log.

## Race Day Brief

The Race Day Brief plans a race before you start the race engineer. Open it
with the **Race Day Brief** button in the start window, beside Start and
Restart. It works with the race engineer stopped or running, and never reads
the game. It is one big grey window in four steps; **Next >** and **< Back**
at the bottom move between them, and the line beside them says what is
missing ("Pick a race from the list, or press Offline / private race.").

1. **Practice.** Each car and track you have practised, with the 60 and
   90-minute sessions: "DONE 21 Dec" or "not done", the track temperature
   and what is still to do ("90 minute session still to do"). A row with
   neither session done says **Practice Track Data Required** in red; one
   with only one done is in amber. Under the list, the chosen row's sessions
   done are shown in large green type, as on the main screen ("60 minute
   session done"), then the chosen row's tyres and whether the tyre wear
   is kept for each corner or for the worst tyre only (older practice: the
   plans then change all four tyres or none). Below it, your saved plans.
2. **Race.** The calendar races at that track for your car's class (Le Mans
   Ultimate), with **Refresh** and how old the list is, and **Race info**
   for the race's own page. Or **Offline / private race**: a name, a track
   and car you have practised and a start time if you like. Then the
   **race rules**: the length in minutes or laps, the tyre sets, the dry
   tyre and wets, the wear and fuel multipliers and the formation laps, each
   with where it came from: "calendar", "start window" (the Tyre sets
   box), "your practice data", "the game's session", "not in any feed: check
   it" or "you" (a rule you typed or changed). An offline race is prefilled
   the same way.
   Check them against the race's own info and tick "I have checked these
   rules against the race's own info".
3. **Plans.** Plan A, B and C drawn as strategy lines from lap 1 to the
   chequered flag, with the tread left at the flag on the right, saying which
   tyres are new since the last stop ("Flag: new fronts FL 92% FR 91%" over
   "rears RL 61% RR 55%"; "Flag: all four new" over the four). Above each stop its box lap and window; below it, in
   the game's order, the energy and laps, the fuel ratio and litres, then
   each corner's tread left ("Tyres left" over "FL 57%  FR 54%": every tyre
   figure is % left, a new tyre 100%, red past the limit), then the tyres changed and why
   (see [Which tyres at each stop](#which-tyres-at-each-stop)), and a
   little car seen from above with the new tyres in white. Under each stop,
   in teal, its "if wet" fill ("If wet: Energy 55% · 11 laps", "Ratio 0.92 ·
   50 L (estimate)"; see [The "if wet" fill](#the-if-wet-fill)). The lines
   scroll when they are taller than the window. The start shows its load
   the same way, then its tyres. Pick one with **Use Plan A**,
   **B** or **C**. **Ask Bernie to check these plans** (optional) sends the
   three plans, your practice figures, each corner's tread left, the track
   temperature and the race length to Claude, and shows which plan Bernie
   would run and why in a few lines, with what to watch: "Bernie (API) would
   run Plan C. The front right wears fastest; C keeps it under 50%." She
   never changes a number; anything else she suggests is shown in words only.
   It needs your Claude key and the start window's "Ask Claude to pick
   between the plans" tick ("Calculated plan (no API)" says what to do
   without them). If she cannot answer: "Bernie could not answer: calculated
   plan shown."
4. **Change, name and save.** Each stop's box lap with **-** and **+**, the
   tyres for that stop (All New Mediums, Front Mediums. Keep Rears., Left
   Mediums. Keep Rights., Just Front Left., Keep These Tyres and the rest;
   a GT3 only ever Mediums), the start energy (or litres), and **+ Add a
   stop** or **- Remove a stop**. Under each stop its fill and wear, why its
   tyres ("All four kept, front right 43% left at lap 18"), and under them in teal
   its "if wet" fill in one line ("If wet: Energy 55% · 11 laps
   · Ratio 0.92 · 50 L (estimate)"), worked out again with every change.
   Every change is checked at once. One that
   does not work turns red with one line saying why, for example "Lap 14 is
   too far on 30% energy: latest lap is 7.", and **Save** stays greyed until
   it works again. Give it a name and **Save** (a name another plan has asks
   first), or **Save as new** to keep both. The saved plans list on the right
   opens a plan again at this step, or deletes one (it asks first).

### Which tyres at each stop

The practice data is there so Bernie plans the whole race before it starts,
the tyres at every stop included. From each corner's wear in your practice,
each stop changes only the tyres it needs: the fewest new tyres that keep
every corner inside the wear limit (25% left) to the next stop or the flag,
with room. "Front Mediums. Keep Rears." where the rears last, "Just Front
Right." where only that one wears fast, "Keep These Tyres" where all four
last, "All New Mediums" where they do not. The room: every tyre must last to
the flag with the race 2 laps longer, and 2 laps past every stop (a stop 2
laps late), so no tyre is planned down to the limit at a stop. When the tyre
sets cannot give that room the plan says so in red.

More tyres go on only when they cost no time:

- **The time in the box.** Where **Learn from past races** has learnt how
  long two tyres take for your class, a stop for one or two tyres takes that
  time in the plan's sums, and the plan's notes say it once ("Box time learnt
  from past stops: one or two tyres 8 s, four 18 s."). Without it, two tyres
  are taken to cost as long as four, and fewer tyres only save tyre sets.
- **The pace.** Where your practice measured the tyre fade, fresher tyres go
  on when they are at least 3 seconds quicker to the next stop or the flag.
  The assumed fade (no practice figure) never puts a tyre on.
- **The tyre sets.** With few sets, part changes are what fit the race inside
  them (a stop for the fronts is half a set).

Each stop says why, under the tyre call. Every figure is % left, a new tyre
100%, as the game shows tread:

| Line | What it means |
|---|---|
| "Rears 70% left: kept, 55% left at the flag" | The rears have 70% left when you box and 55% left at the flag: they last, so only the fronts are changed. |
| "All four kept, front right 43% left at lap 18" | No tyre needs changing: the lowest, the front right, has 43% left at the next stop. |
| "Rears 50% left: new, 19% left at the flag if kept" | All four: even the rears, the pair nearest lasting, would be past the limit (25% left). |
| "Rears 52% left: new, 27% left at the flag if kept, too near the limit" | All four: the rears would be inside the limit, but not with the room. |
| "Rears 70% left: new as well" | All four although the rears would last: fitted for their pace, for a later stop, or because you picked it. |
| "..., new 7 s quicker" | Your practice says fresh tyres there would be 7 s quicker to the next stop or the flag. |

A plan you change in step 4 says why for the tyres you pick, the same way.

**Where a tyre stop goes.** The fuel gives the laps a stop can be on; the
tyres then pick the lap. No tyre is planned down to the limit at a stop: at
every stop each tyre must still be inside the limit if you box 2 laps late,
the same room the flag has with the race 2 laps longer. A stop that changes
tyres goes where the old and the new sets do even stints, near half distance
for one stop, not as late as the fuel allows with a new set for the last few
laps. A later lap is taken only when your practice measured the tyre fade and
it is at least 5 seconds quicker counting that fade. Plan B keeps its short
first stop and Plan C its even stints. A stop the tyres placed says so under
its tyre call, in grey:

| Line | What it means |
|---|---|
| "Lap 13: both front sets do 13 to 14 laps" | The fronts come off after 13 laps and the new ones do 14 to the flag: the stop is where the two sets are worn most alike. ("the sets" when all four are changed, "both front right tyres" for one.) |
| "Lap 42: front sets do 21 laps, rear sets do 42 to 43 laps" | All four are changed, but the rears were kept at the stop before: each pair's laps are said on its own line. |
| "Lap 20: 6 s quicker than lap 13, counting the tyre fade" | Your practice measured the fade, and boxing on lap 20 is 6 s quicker than the even stints at lap 13. |

The window over the stop still shows every lap the plan works on. A plan that
puts a tyre down to the limit says so in red: "Front right 19% left at box lap
24 if you box 2 laps late: limit 25% left."

In a long race the room can need more stops than the fuel does: at Spa a GT3
set lasts about 23 laps with the room, so a 12-hour race (314 laps) needs 13
stops though the fuel needs 10. Plan A then has the stops the tyres need, and
you can add up to 2 more.

### The race and your saved plans

What is behind the steps:

- **The race calendar** (Le Mans Ultimate). The races come from
  lmuportal.com's public schedule: daily, weekly and special races for this
  week and the next two. Only the races at the track you practised that have
  your car's class are listed, with their start times in your own time, for
  example "Wed 23 Dec 18:50 (+3 more today)". Races in the weeks to come are
  marked **expected** ("expected: Tue 22 Dec 05:30, daily, every 2 hours")
  until their times are out; a weekly or special race with no times yet says
  "expected: times not out yet", and a race with no start left this week says
  "No starts left this week". A race whose classes are not listed yet is
  shown with "Classes not listed yet: check the race's own info."
- **Refresh.** The calendar is fetched only when you press Refresh, and never
  while a game is running ("Not fetched: a game is running. The calendar is
  only fetched with the game closed."). The last copy is kept, so the list
  works offline and says where it came from and how old it is: "Schedule:
  lmuportal.com - fetched Tue 22 Dec 09:11 (your time)", with "- 3 days old"
  once it is a day old.
- **Race info.** The calendar gives no tyre rules. Each race has a **Race
  info** link ("Race info: Daily · Beginner") that opens that race's page on
  lmuschedule.com in your browser: press ▶ on the race there for its tyre
  details. The app never reads that page itself.
- **The race rules**, filled in for you to check, each saying where it came
  from: the race length from the calendar; the tyre sets from the start
  window's Tyre sets (blank for no limit); the dry tyre and whether wets are
  allowed from your practice data (a GT3 is Medium); the wear and fuel
  multipliers the practice was driven at (else 1x) and one formation lap,
  which no calendar gives. The multipliers are the race's own (1x is
  normal): the app keeps your practice at 1x (a 60-minute practice at 2x
  tyre wear is kept as half the wear it measured) and works the plan at the
  race's multipliers.
- **From the game.** When Le Mans Ultimate is running at that race's track
  in your class (in the session you will race, or one set up the same), the
  game's own session settings fill the wear and fuel multipliers, the
  formation laps, the length, and the tyre rules (limited tyres off: no limit
  on sets), each saying "the game's session", and the notes say what the
  game said ("From the game's session settings (check them): fuel use 2x,
  tyre wear 3x, 1 formation lap, 45 min."). A calendar race keeps the
  calendar's length; if the game's session says another, the notes say so
  ("The game's session is 45 min, the calendar's race 60 min: the
  calendar's kept. The game may not be in this race's session: check the
  rules it gave."). Rules you have typed, ticked or gone on from are never
  changed by the game. A setting that does not read
  plainly is never guessed: "The game's tyre wear setting reads "Normal":
  not used, set it yourself." You can still change every one. With no game
  the brief is as before. The app only reads the game's settings, never
  changes them.
- **Offline / private race**, for offline races, private lobbies, leagues,
  iRacing, or any race not on the calendar. You give a name, a track and a car
  you have practised, the length in minutes or in laps, the tyre sets, the
  dry tyre and wets, the multipliers, the formation laps and, if you like, a
  start time ("2026-12-26 14:00", your time). A track or car with no 60 or
  90-minute session says "Practice Track Data Required: do the 60 and
  90-minute practice sessions at Spa in the McLaren 720S GT3 first." Every
  wrong box says why in one line, for example "Give the race length in
  minutes or in laps (one of them)." or "The McLaren 720S GT3 has no Soft
  tyre: pick Medium."
- **Saved plans.** You can keep as many named plans as you like
  (`race-plans.json` in `logs`). Each keeps its own copy of the race and the
  race rules and where each came from, so it still works if the calendar
  changes later. It keeps your wet practice figures for that car and track
  too, when there are some, so its "if wet" fills on Main are worked on them. Saving under a name another plan has asks for another name.
  The start window and the race engineer share the file safely. If the file
  is damaged, or is from a newer version of the app, it is never written over:
  saving says so, and a damaged one can be put aside (as
  `race-plans.bad.json`) to start a new one.

### The "if wet" fill

Each stop of every plan also shows what to set if that stop turns out to be
the one for wets: All New Wets and the fill for the stint to the next stop
(or to the flag), with the same room as the plan's own fill there, in the game's
order: energy %, laps, fuel ratio, litres ("If wet: Energy 55% · 11 laps ·
Ratio 0.92 · 50 L"). It is shown in teal in steps 3 and 4, on Main's RACE
BRIEF card, and Bernie says the first stop's once at the end of the brief.

- **"(estimate)"** is on it unless you have done the 60 or 90-minute practice
  in the wet in that car at that track. Without wet practice it is worked on
  your dry fuel use, with the lap 10% slower; with it, on the wet figures. A
  plan made from wet practice uses its own figures and is not marked.
- In a race in minutes, slower wet laps mean fewer laps to the flag, never
  more.
- None for a car without wets, or with the race rules' "Wets allowed" off.
- It does not change the plan: the plan's stops stay on the dry tyre. In the
  race, if it rains, Bernie puts wets on at the plan's next stop and works
  out the real fill live (Le Mans Ultimate has no safety car and no working
  full-course yellow, so no stop is planned around one).

### The game's forecast

Le Mans Ultimate's own weather forecast gives a chance of rain at five points
through the race: the start, a quarter, half and three-quarter distance, and
the finish. The app reads it from the game about once a minute, and in the
start window's Race Day Brief when the game is running in that race's own
session. It uses it only to say which stints may need wets:

- **On the plans.** A stop whose next stint has a 20% or higher chance of rain
  reads "Forecast rain 40% from lap 18" in teal over its "if wet" fill, so not
  every stop says the same "if wet". A first stint with a chance shows it under
  the start. The notes say "Game's forecast: rain 40% at half distance." and
  that it is a chance, not a promise. In the race, each plan on Main has one
  teal line, "Forecast rain 40% from lap 26, after the lap 20 stop (game's
  forecast)".
- **In Bernie's race brief**, one line: "Rain 40 percent forecast at half
  distance."
- **To Claude** (with the Claude link): the plan picker and Ask Bernie are
  given the forecast, the race lap each point falls on and how old the reading
  is, and told it is a chance, never on its own a reason for wets; with none,
  they are told there is none. The Race Day Brief's check before the race is
  not given it. Nothing on screen changes for it.
- **Never a tyre call.** The plans' fills, stops and tyres are the same with or
  without it. Bernie calls wets from the rain, the track and the lap times on
  the day, as before; the forecast never brings a box call and never holds one
  back.
- **Quiet without one.** No game, iRacing (it has no forecast) or an answer the
  app cannot read: nothing is marked and nothing is said.
- **Not yet checked in the game.** The forecast's fields are other tools'
  reading of Le Mans Ultimate and have not been checked against the game itself
  yet, so take it as a guide.

## Practice data run

Practice sessions with one pit stop each that measure the figures the
[race plan](#race-plan) is worked out from, for this car at this track. Above
all they measure the **fuel ratio**: the game never works it out for you, each
car is different, and the ratio the game starts you on is conservative (more
fuel than the energy needs).

### Two sessions: 60 and 90 minutes

There are two kinds of run, and **both are needed** for each car, track and
kind of tyre:

- **60 minutes: start light, fill to 100%.** The car leaves the garage with
  only the first stint's laps and a margin. The stop fills it to 100% with
  four new tyres. Two stints on very different loads are what measure the
  **lap time per litre** (what a litre of fuel costs in lap time).
- **90 minutes: start full, top up to 100%.** The car leaves full and the stop
  tops it up to 100% with four new tyres: two long stints at race weight, for
  the fuel use, the tyre wear and fade over a long stint, and the pit stop.

Which sessions are done shows under the **60 minutes** and **90 minutes**
buttons on the main screen (and in step 1 of the start window's Race Day Brief): "60 minutes:
start light, fill to 100% at the stop · ✓ done 2026-12-21", "90 minutes:
start full, top up to 100% at the stop · still to do". A session counts as
done when its run was driven to the end of its plan (the stop made, the
second stint driven). A run stopped early, or cut short by the session's end,
keeps what it measured but does not count. If the clock runs out during the
second stint, finish the lap you are on: in Le Mans Ultimate that lap still
counts, Bernie counts its fuel, energy and tyre wear, and the run ends after
it with "Data run complete." when the plan is done. If the clock left the
second stint only that one lap short of its plan, it still counts as the
session: you drove every lap there was. A 60 minute run that started full
because Bernie said so (she knew too little for a light start, or the car is
too thirsty for one: see below) counts as the 60 minute session. Only a full
start you chose against her light call does not, unless it measured the lap
time per litre all the same: she ends that run with "A full start against my
light call is not the 60 minute session." The car book keeps why each
session's start was full. Bernie says where you stand at the end of each
run: "60 minute session done. 90 minute session still to do." or "Both
practice sessions done."

### Starting it

Join a practice session of 60 or 90 minutes and stay in the garage. Then
press the **Practice Session** button at the top left of the
[main screen](#practice-session-top-left-above-the-map) and choose **60
minutes** or **90 minutes**, the length of the session you joined. The run
is planned on that length. **The clock starts when you first drive out of
the pits**: time in the garage before that does not count against the run;
if the game's clock shows less time left, the clock wins. The button then
reads "Practice Session" with where the run is, and pressing it again
offers **Stop the data run**. Once the run is done, pressing it offers 60
and 90 again for the next run. (A script that starts a run with no length,
`POST /api/datarun {"on": true}`, gets a run planned on the game's clock:
with 75 minutes or more on it the 90 minute kind, with less the 60 minute
kind. The Race plan page and Setup's Race plan panel that had that button
are gone.)

Stop the data run ends the run early (what it has measured is kept).

- It is for practice only: "A data run is for a practice session: it cannot
  be started in a race or qualifying."
- With no session joined: "No session yet: join a practice session in the
  game, then start the data run."
- Pressed while out on the track, it waits: Bernie says "Data run: box to
  start it." and the page reads "Go to the pits or the garage to start the
  data run."
- A session with no clock is planned as 60 minutes, or as the 60 or 90
  chosen on the main screen's Practice Session button. With less than about 13
  laps of session left there is no room for a stop: "Not enough time for a
  stop: the run measures what it can."

### What to set in the garage

Bernie says what to put in the car, once, in the order the game's garage
screen shows it (virtual energy and its laps, the fuel ratio, the litres
carried). A 60 minute run, a light start:

"Practice data run, 60 minutes. Virtual energy 50 percent, 16 laps. Fuel
ratio 0.99. You should see 50 litres. One stop, I will call it."

The fuel ratio and the litres are said only when a data run before measured
this car's ratio. With only the pit menu's ratio to go on, Bernie never says
it as what is in the car, nor litres worked from it. She says what to set and
that she will read the ratio from the car. A 90 minute run, a full start, with
nothing measured yet:

"Practice data run, 90 minutes. Virtual energy 100 percent, 33 laps. I will
read the fuel ratio from the car and measure it. One stop, I will call it."

The pit screen shows the same, a line each, so you can read them against the
game (its call reads "Data run · 60 min"):

- "Virtual Energy 100% (33.3 laps)"
- "Fuel Ratio 0.99" (or "Fuel Ratio: read from the car" when only the pit
  menu's ratio is known)
- "99.0 L Fuel Carried" (only with a measured ratio)

You set the energy and the ratio. The game shows the laps and the litres
(litres = energy % × ratio): if your garage screen shows the same litres, the
car is set right. In the car, the pit menu shows the energy and its laps and
the ratio but no litres; by the speedo the game shows the fuel and the energy,
each with its laps ("73.8L (28.5 laps)", "NRG 88.0% (28.9 laps)"). When the
two lap figures match, the ratio is right; fuel laps below energy laps means
the fuel runs out first. More on what each of the game's screens shows:
[LE-MANS-ULTIMATE.md](LE-MANS-ULTIMATE.md#what-the-game-shows-of-the-fuel).

- **The 90 minute run starts on 100%.**
- **The 60 minute run starts light:** the first stint's laps and a margin,
  never more than full. The margin is 1.5 laps when the app knows what the
  car uses: from a data run before (the car book; until your first lap of
  this session that figure is used, not earlier sessions' rougher one), or
  from laps you have already driven in this session. On a first run, when it
  only has earlier sessions' figures, the margin is **4.5 laps**.
- **The light start is really light:** at least a quarter lighter than a full
  load (and 15 litres or more), or the lap time per litre cannot be measured.
  For a car that uses its energy fast, the first stint is made shorter than
  half the session for that (the stop comes earlier, and the second stint is
  a full load). When even that would leave a first stint under 7 laps,
  Bernie says "A light start would leave too short a first stint here: start
  full." and the run starts full.
- When it knows nothing yet (no lap time or no fuel use at all) it does not
  guess: "Practice data run, 60 minutes. Not enough known yet for a light
  start: start full. Virtual energy 100 percent. I will read the fuel ratio
  from the car and measure it. One stop, I will call it." and the run starts
  full.
- A 60 minute run that starts full shows the reason in the pit screen's
  garage note. Because Bernie called the full start, it counts as the 60
  minute session.
- **A light start never runs dry.** Once your laps show what the car really
  uses, if the load will not reach the planned stop the stop is brought
  earlier and Bernie says so: "Box earlier, at the end of lap 11: the energy
  will not last to lap 14."
- **The ratio** is the one a data run measured for this car before, with its
  margin, when there is one. Otherwise set any ratio you like: the run never
  takes the pit menu's ratio to be what is in the car. Out of the pits it
  reads what the car really carries and works from that. Finding the real
  ratio is what the run is for.
- A car without virtual energy is given litres: "Practice data run, 60
  minutes. Fuel 50 litres, 18 laps. One stop, I will call it." (a 90 minute
  run starts on a full tank).
- What is not known yet is left out (the laps, before the app has a figure
  for what the car uses).

Once you drive out, the page shows what the car left with ("The car left the
pits with: Virtual Energy 100% · 99 L"), to check against what was to be set.

**What the car reads, out of the pits.** Bernie reads the tank and the energy
from the car once you are moving out of the pits, and again on the out-lap if
the fuel goes up by more than a litre (the game's load can come in late). She
says it once, in the game's order: "The car reads virtual energy 100 percent.
Fuel ratio 0.60. 60 litres. The fuel runs out first. Box at the end of lap
14." If that is not the ratio she gave you, or not the one in the pit menu,
she says so: "Not the 0.60 in the pit menu: the run follows the car." The
run then follows the car. Its stop is planned on what the car really
carries, on whichever of the fuel and the energy runs out first, with the
burn measured. A ratio lower than the car needs is fine: the fuel runs out
first and the stop comes earlier. Each stint keeps its own load: the first
stint the ratio the car left the garage with, the second the ratio it left
the stop with.

### The run

1. **First stint.** About half the laps the session allows, at least 8, and
   never more than the load reaches. Drive clean laps. After 5 of them Bernie
   says what the car needs, what it is on and what to set at the stop: "This
   car needs fuel ratio 0.82. You are on 0.60: the fuel runs out before the
   energy. Set 0.82 at the stop. All New Mediums." On more than it needs: "You
   are on 0.95: the energy runs out before the fuel."; within 0.02 of it: "You
   are on 0.82: right." "You are on" is the ratio the car read out of the pits
   (the litres over the energy); it is left out when that is not known. When
   that is not the ratio she gave you or the pit menu shows, she never says
   you are on it: "The car reads 0.85, not the 0.60 in the pit menu: the
   energy runs out before the fuel." Until the stop's countdown begins (5
   laps before the stop) the repeat key says the out-lap check, then this
   line once it is said.
2. **The one stop.** It is called like any stop, and every call says the
   whole stop: "Box in 5 laps. Energy to 100 percent, 33 laps. Fuel ratio
   0.88. 88 litres. All New Mediums.", then the same after "Box in 3 laps.",
   "Box next lap." and "Box this lap." If you come in before the box call on
   the stop's own lap was made (at the pit entry after "Box next lap."),
   Bernie says it once more as you come in: "In the pits. Energy to 100
   percent, 33 laps. Fuel ratio 0.88. 88 litres. All New Mediums." Main's
   stop box shows it from 5 laps out until you leave the pits, and the repeat
   key says it again whenever you want it.
   In both runs the stop takes **four new tyres** and **fills to 100%**, so
   fuel always goes in. A car filled in litres hears "Box this lap. Fuel,
   full tank. All New Mediums." (the pit screen and main screen show "Fuel: full
   tank"). The second stint is planned no longer than the full load reaches.
3. **Drive in and out of the pit lane.** Do not go back to the garage with
   the game's menu: that measures nothing. If you do, Bernie says "That was
   the garage, not a pit stop.", and the stop is planned again from where the
   session is (or the run ends with what it has, when there is no time left).
   A drive down the pit lane with nothing taken does not count either:
   "Nothing went on or in: that was not the stop."
4. **Second stint.** At least 3 clean laps after the out-lap, for the pit
   lane, then on to the end of the plan ("Stint 2 of 2. 9 laps to go."). Coming
   into the pits again ends the run.
5. **Done.** "Data run complete. Measured fuel ratio 0.88, fuel use, tyre
   wear, tyre fade, lap time per litre and the pit lane. 60 minute session
   done. 90 minute session still to do." A run ended early says "Data run
   ended." and what it did measure, "Kept in the car book." (left out if the
   car book could not be written), then which sessions are still to do. You
   can carry on driving: the ordinary practice calls come back.

A run also ends, with what it has, when you leave the session for the game's
menus, when the game is closed, when you stop the app with Ctrl+C, and when you
close the app's console window: it is written to the car book on the way out
(the game's volume is put back first). A short wait after which the same
session comes back (watching a replay, iRacing's data stalling for a moment)
leaves the run on, and nothing from the replay is counted in it. Stopping the
app from the start window ends it at once: what was written up to the last lap
is kept, but the run is not ended. And it
never waits for its end to be kept: see
[Where it shows next time](#where-it-shows-next-time).

While the run is on, the practice box-for-fuel calls are quiet and the plan
picker is not asked (the run's own stop is the plan); the gaps, tyre and flag
calls are as normal. Locking a plan of your own pauses the run's stop ("Data
run paused"), as it pauses a race plan.

On the pit screen the garage load shows in the big call under "Data run", and
the line over the call then counts the checklist: "Data run: 3 of 12
measured".

### What gets measured

The checklist fills in as you drive (the pit screen counts it, "Data run: 3 of
12 measured"; a script reads it from `/api/state`'s `data_run`). Each row is
**waiting**, **measured**, **game** (read from the game) or, at the end,
**assumed** (the run could not measure it):

| Figure | What it needs |
|---|---|
| Fuel ratio | 5 clean laps. The row shows the ratio to set: your thirstiest recent lap, with the usual margin. |
| Fuel per lap, energy per lap, lap time | 5 clean laps |
| Tyre wear per lap | 2 counted laps |
| Tyre fade per lap | 5 clean laps on a set |
| Lap time per litre | Both stints, 5 clean laps each, with loads 10 litres or more apart (the 60 minute run's light start gives that; the 90 minute run's two full stints do not) |
| Cold tyre out-lap | New tyres at the stop |
| Pit lane time | Clean laps both sides of the stop |
| Time stood still | The stop, checked against the game's own estimate: "The game said 30.0 s: it agrees." When they differ by more than 3 seconds the time measured is used for this car, and the row says so. |
| Tank size, top of the fuel ratio menu | Read from the game |

The lap time per litre and the tyre fade are kept as **measured** only when
the laps pin them down: each comes with a give or take, and when that is too
big the figure from before stays: an earlier run's, else the assumed one
(0.02 s a litre, 0.03 s a lap of tyre age), and
the row says why, for example "The laps gave 0.041 seconds a litre, give or
take 0.030: too unsure to keep."

### Where it shows next time

The run's figures are saved in the car book (`car-book.json` in the `logs`
folder) as it goes: as soon as the first are measured (the tyre wear, after 2
clean laps), then after every lap and at the stop, and once more when the run
is done, when the note says "Saved in the car book." If the app is closed or
stops part way, what was measured up to the last lap is in the book. However
often it is written, a run counts as one run, and only a run completed by its
plan counts as its 60 or 90 minute session. There is one entry for each game,
track, car model and kind of tyre (dry, intermediate, wet).

- In the start window's Race Day Brief the car is in step 1's list with the
  session done ("DONE 20 Dec"), and its plans are worked out on the measured
  figures instead of the assumed ones.
- The next data run in that car at that track starts on the measured ratio
  (and a 60 minute run on the usual 1.5 lap margin). What it measures again
  replaces the old figure; what it does not measure stays.
- The entry keeps which of the two sessions were completed and on what day.
- It also keeps the tyre wear of each corner (front left, front right, rear
  left, rear right) beside the worst tyre's, and the names of the tyres: the
  one you drove on ("Medium") and the ones the car has ("Medium", "Wet").
  These are for the Race Day Brief's plans: which tyres to change at each
  stop. Practice from before this version has the worst tyre only: run the 60 or 90
  again to get each corner. The race itself uses the figures as before.
- For the rest of the session the engineer's ordinary fuel ratio calls use
  the ratio the run measured.
- In every later session in that car at that track, the race included, the
  engineer uses the run's figures by itself from lap 1: see
  [Practice data in the race](#practice-data-in-the-race).
- Every entry is kept for good, with the day and the mean track and air
  temperature over the run's counted laps. Nothing deletes one; a later run on
  the same car, track and kind of tyre updates the figures it measured again.
- The car is kept by its model, never by a team or driver name. When the
  game does not give the model it is kept under its class, and the page says
  "car model not known: kept under its class".
- If it could not be saved the note says why: "Not saved: the app has no logs
  folder to keep a car book in." or "The car book could not be written: these
  figures are not saved."

### Practice data in the race

Do the data run in practice, then go to the race: the strategy builds itself
as it does from your own laps, from the first lap. Nothing has to be set and
the game does not have to be running when you look at the
[Race plan](#race-plan) page: the car book is on disk.

In each session the engineer finds this car at this track in the car book (the
car model, else its class, and the kind of tyre on the car) and uses what the
run measured until your laps in this session have measured it again:

- fuel and virtual energy a lap, and the fuel ratio, until your first counted
  lap. The plans, the pit window and the box calls are there from the first
  update, and the box call gives the ratio from the run: "Box this lap. Energy
  to 100 percent. Fuel ratio 0.88." A ratio set lower in the game's pit menu
  is warned from lap 1: "Fuel ratio too low. Set 0.88.";
- the lap time, until your first clean lap;
- the tyre wear a lap on that kind of tyre, the fade and the lap time a litre
  of fuel costs, until your laps have measured them;
- the cold-tyre out-lap and the pit lane, until a stop of your own;
- the time stood still, the refuelling and energy rates and the four-tyre
  change when the game does not give its own.

The lap time, the fuel and energy a lap, the ratio, the wear, the fade and the
out-lap are taken from a run on slicks only while the track is dry, and from a
run on inters or wets only while it is wet. On a damp track on slicks they come
from earlier sessions in that wetness instead, as before.

The screens say "practice data run (20 Dec)" beside each figure taken from it.
With no entry for the car the session runs as it always has (earlier sessions,
then the assumed figures), and with no practice data at all the main screen
and the Race Day Brief say **Practice Track Data Required**.

## Track Guide Mode

For learning a circuit. In this mode Bernie does not engineer a race: she
talks you round the track, corner by corner, and says nothing else. It is for
Le Mans Ultimate only for now.

**Not yet tried in the real game.** It was built and tested against made-up
laps and stand-in sessions, so please tell us what you hear.

### Starting Track Guide Mode

1. In the [start window](#the-start-window), at the top of the right-hand
   side, **Mode** has two choices: **Race engineer** (as always, and the
   default) and **Track guide**. Pick **Track guide**. A red line appears
   under it: "Track Guide Mode works only in practice or a test day with no
   other cars on track."
2. Press **Start** (or **Restart** if the race engineer is already running:
   the mode is set when it starts and does not change while it runs). The
   status line then starts with "Track Guide Mode".
3. In Le Mans Ultimate, go to **Practice** or a **Test Day** alone, with no
   other cars, and drive out of the garage.

The choice is kept with your other settings, so the window opens with the
mode you last used. To get the race engineer back, pick **Race engineer** and
press **Restart**. From the command line it is `--mode track-guide` (see
[Options](#options)).

### What Bernie says, and when

- **The opening call.** As the car starts to move away from the garage or
  its pit box (at once, if the app is started with the car already on track)
  she says, word for word:

  "Out lap and then 3 laps before we start. Warm up slowly. Don't push until
  the tyres are warm. I'll guide you through the rest of the track after lap
  3."

- **The warm-up: the out-lap plus 3 laps.** The app counts your own
  crossings of the start line on track, never the game's lap number. The
  first crossing ends the out-lap; the next three end laps 1, 2 and 3. The
  line crossed in the pit lane does not count. No tips are said during the
  warm-up.
- **"Track guide on."** She says this once as you cross the line at the end
  of lap 3, and the guide starts (a little later if the app is still
  [learning the track](#learning-the-track)).
- **The tips.** Before each corner she says its name, or "Turn" and its
  number, and one short tip: "TGR Corner. Brake hard, trail the brakes to
  the apex." A corner with no tip is only named, with which way it goes:
  "Turn 6, left." Each corner gets one line a lap and goes through its tips
  lap by lap, so over a few laps you hear them all, and then they come round
  again. The tips for your car's class come first (LMGT3 and GTE have their
  own, and so do Hypercar, LMP2 and LMP3), then the ones for any car.
- **The timing.** A tip is said early enough to end at least 1.5 seconds
  before the braking point. One that can no longer end in time is dropped:
  she never talks into a braking zone late. Where two corners are too close
  for both lines, the main braking corner's is said, else the earlier one's.
  There are no tips in the pit lane, with the car under about 19 mph (a
  spin, a stop), or while you are not driving the car.

Nothing else is said: no lap times, sectors, gaps or pace, no fuel or tyres,
no yellow or blue flags, no faster cars, no "Clear.", no penalties or track
limits, no plans or box countdown, no data run or race brief lines, no
weather, and no Ask Bernie.

### Learning the track

The game's start line is not the real timing line, and distances taken from
maps are rough, so the app finds the corners from your own driving. It keeps
your speed all the way round each full lap, finds where you slow down (by
about 7 mph or more, and at least 6% of your speed), and lines those places
up with the layout's corners in lap order. Your braking point for a corner is
where your own slowing starts, and that is the point each tip is timed to.

- It uses your last three full clean laps (the middle value of them, so one
  slow lap changes nothing). A lap is not used if the car nearly stops on it,
  goes back the wrong way, or is not driven on track nearly all the way round
  (it needs 95% of the lap, so not an in-lap).
- The corners count as found only when at least 60% of the layout's main
  braking corners match a place you slow down. Until then the screen says
  **LEARNING THE TRACK**, "No tips yet. Trying again after each lap.", and
  she says no tips. "Track guide on." then comes at the first crossing of the
  line with the corners found.
- A corner you roll through without slowing (a flat kink) keeps its place
  from the research, and is spoken only if it has a tip.
- It learns again in every session: nothing learnt is kept from one session
  to the next.

### What still gets through

In the mode (warming up, guiding or disabled) only these are said besides the
guide's own lines:

- the pit limiter calls, "Limiter." and "Limiter off." (see
  [The pit limiter](#the-pit-limiter));
- damage that needs the pits, as the warning and "Box this lap." alone, with
  no fuel or tyre details: a puncture ("Puncture, front left. Box this
  lap."), a lost wheel ("You've lost the front left wheel. Box this lap."),
  lost bodywork ("Bodywork off: heavy damage. Box this lap.") and a failed
  tyre ("The front left tyre has failed. Box this lap.");
- the voice on/off key, and **Test voice** in the start window;
- the repeat key, which says the guide's last line again (nothing before she
  has said one).

The limiter and damage calls go first: a tip that would be late behind one of
them is dropped. Every other key does nothing in the mode: no plan is locked,
nothing is read out, and the Ask Bernie key says nothing. While it runs in
Track Guide Mode the race engineer never asks Claude anything, so the mode
costs nothing. There is no practice data run and no race plan in the mode
either; for those, pick **Race engineer**.

### The track guide screens

While the mode is on, **Main** and **Pit** show only the track guide, in type
big enough to read at a glance. Every other panel and button, and the bar of
tabs, is gone from them. From top to bottom:

- **TRACK GUIDE MODE**;
- what it is doing, very big:
  - **WAITING**: "Leave the pits to start the warm-up." (or the app's waiting
    message, such as "Waiting for Le Mans Ultimate");
  - **WARM-UP**, with "Out lap", "Lap 1 of 3", "Lap 2 of 3" or "Lap 3 of 3";
  - **LEARNING THE TRACK**: "No tips yet. Trying again after each lap.";
  - **GUIDING**, in green, with the next corner ("Turn 1 · TGR Corner ·
    right") and its tip under it;
  - **DISABLED**, in red, with the reason;
  - **NO GUIDE FOR THIS LAYOUT**, in red;
- "Last call:" and the last guide line she said (with the voice off, the
  line she would have said);
- the circuit and layout ("Fuji Speedway - Grand Prix Circuit").

If the app stops answering, a red note at the foot says so. **Stops**,
**Review** and **Setup**, if you open them, show a cover in place of the
page: "Track Guide Mode is on", and under it "This screen is off while Track
Guide Mode is on. The track guide is on Main and Pit.", with the Main and Pit
tabs above it to go back. No speeds are shown on these screens, except
where a tip itself gives one, always in mph ("Slow to just under 31 mph.").

### DISABLED, and why

Track Guide Mode works only in Le Mans Ultimate, in practice or a test day,
with no other cars on track. In the mode the yellow flag, blue flag and
faster-car calls are silent with everything else, so it is for a track you
have to yourself. When that is not so, the screen says **DISABLED** with the
reason, Bernie says "Track Guide Mode disabled." once, and it stays disabled
for the rest of that session (the next session starts afresh):

| The screen says | When |
|---|---|
| "Another car is on track." | Any car but yours is out of the pits and its garage, at any moment of the session (seen for about a third of a second, so one bad reading does not switch the mode off) |
| "It works only in practice or a test day." | The session is qualifying, a warm-up or a race |
| "It works in Le Mans Ultimate only for now." | The game is iRacing, or it is the demo race |

While it is disabled nothing else is said either, except what
[still gets through](#what-still-gets-through), and Main and Pit keep showing
the track guide screen. For a race, qualifying, or practice with other cars,
pick **Race engineer** in the start window and press **Restart**.

### Back to the garage

Going back to the garage with Esc starts it again: the count goes back to
zero, and the opening call is said again the next time you drive out, with
the out-lap and 3 laps before the tips. What the app has learnt of the
corners is kept for the session. A pit stop, or a drive through the pit lane,
that you drive into resets nothing: the count and the guide carry on when you
are back on track.

### Which layouts have tips

The corner names and tips are packed with the app, for Le Mans Ultimate's 20
circuits. Of the game's 41 layouts:

- **21 have tips and are known by the game's own name:** Bahrain (Grand Prix
  and Outer), Barcelona, COTA (Grand Prix), Daytona, Fuji (Grand Prix),
  Imola, Interlagos, Laguna Seca, Le Mans (the 24 Hours layout), Lusail
  (Grand Prix), Monza (Grand Prix and Curva Grande), Paul Ricard (1A and
  ELMS), Portimao, Road Atlanta, Sebring (the 12 Hours course), Silverstone
  (Grand Prix, ELMS), Spa and Watkins Glen (with the Boot).
- **10 have tips, but the game's own name for them has not been seen yet.**
  They are found by the circuit's name and the lap length, and may not be
  recognised: COTA National, Imola and Portimao with the ELMS pits,
  Indianapolis, Long Beach, Lusail Short, Silverstone National, Spa with the
  ELMS or the Endurance pits, and Watkins Glen Short.
- **4 have tips but are not recognised until the game's own name for them is
  added,** because the lap length alone cannot safely tell them from another
  layout of the same circuit: Le Mans without the chicanes (Mulsanne), Paul
  Ricard 1A-V2 and 3A, and Silverstone Grand Prix with the Wing pits.
- **6 have no guide yet:** Bahrain Endurance and Paddock, Fuji Classic, Paul
  Ricard 1A-V2 Short, Sebring School and Silverstone International.

On a layout with no guide, or one the app does not recognise, she says the
warm-up words with "No track guide for this layout yet." in place of the last
sentence, the screen says **NO GUIDE FOR THIS LAYOUT**, and no tips are said.
When the app does not recognise a track it prints one line with the game's
name for it and its lap length ("Track guide: no corner data for ..."), which
is also in `app.log` in the `logs` folder. Send us that line and the layout
can be added.

**Where the tips come from.** The corner names, numbers and directions come
from our track research ([TRACK-CORNERS.md](TRACK-CORNERS.md)), and the tips
from that research and from public Le Mans Ultimate lap-guide videos, written
in our own words. They have not all been checked on track, so a tip may be
wrong. Please tell us about any that is.

## The Setup page

Address `/setup`. It is not a tab: the **Setup** link in the main screen's top
bar opens it (before a session starts), and the start window's box (or the
black window) gives its address when the race engineer starts
("Setup page: http://localhost:8765/setup"). It has what used to be on the
main screen for setting up (the voice, the Claude link, updates and the Stream
Deck key), the Le Mans Ultimate results folder and the pit times learnt. (Its
Race plan panel is gone: the plan is picked on the main screen with
[Execute Race Plan](#execute-race-plan).) The start window has
all of it too (see [The start window](#the-start-window)), and the two always
agree: the Setup page is there for a tablet, and for the race engineer started
without the start window (`RaceEngineer.exe --server`). Updates and the Stream Deck key show only before a session
starts: "Updates and the Stream Deck key show in the garage only: they come
back once no session is live."

### Voice

It is there from the moment the app starts, also while it is still waiting for a
game, so you can pick and test the voice before you drive:

- **On** or **Off**: whether the calls are spoken. It is switched on the pit
  screen, not here.
- Whether the Piper voice is ready: "Piper loaded", "Piper loading…", "Piper
  stopped", or "Piper loads when the voice is on".
- **Voice**: Piper p254, p226, p232 or p228, or the Windows voice. **Speed**:
  0.75, 0.85 or 1.0. **Test voice** says "Race engineer voice check. Box this
  lap." in the voice chosen.
- **Faster cars behind (5, 3, 1 seconds), slower classes ahead and blue
  flags**: the traffic calls on or off (see [Faster cars behind, and blue flags](#faster-cars-behind-and-blue-flags),
  [A car of your class lapping you](#a-car-of-your-class-lapping-you)
  and [Slower classes ahead](#slower-classes-ahead)).
- A note when something is not right, for example "Using the Windows voice for
  now: the voice helper is loading."

See [Choosing the engineer's voice](#choosing-the-engineers-voice).

### Le Mans Ultimate results folder

After each Le Mans Ultimate race the app reads the game's own results file to
check its pit stop answers (see
[Checked against the game's results](#checked-against-the-games-results)). This
panel says **Found** (set by hand, from the running game, or from Steam) or
**Not found**, how many races are waiting for their file, and how the last
check went, for example "Checked against the game's results: 5 of 6 stops
agreed". It never shows the folder itself.

On the PC running the app there is a box to set the folder by hand, if it says
"Not found": type the game's folder (for example `D:\Steam\steamapps\common\Le
Mans Ultimate`) or its `UserData\Log\Results` folder and press **Set**. A
folder that is not there is refused and nothing changes. **Find it
automatically** clears it again. On a tablet the panel shows the status only.
The start window's **LMU results folder** box is the same setting.

When the folder was found without you setting one, the empty box shows a grey
hint, "Found automatically, nothing to set": there is nothing to do. The
start window's box shows the same hint. It is only a hint laid over the box,
never text in it, so it is never saved as a folder, and it goes out of the
way when you click in the box to type.

### Pit times learnt

What a stop takes (fuel, tyres, a driver swap, the pit lane) is learnt from
the game's results files, which are read and never changed. The panel says
how many stops from how many races have been learnt, or "Nothing learnt yet:
the figures in use are the game's own and the assumed ones."

On the PC running the app, **Learn from past races** reads the results files
already on this PC, in the background, only with no game running and no
session live ("Reading
past races: 12 of 40, 85 stops learnt so far."). The start window has the same
button. On a tablet the panel shows the status only.

If the learnt pit times cannot be used, an amber line under the panel says
so, for example "The pit times learnt could not be read (ValueError): today's
figures are used". The race goes on: the engineer carries on with the game's
own figures and the assumed ones, as it did before anything was learnt, and
tries the learnt times again when their file has changed. The line goes when
they read again.

### Claude link

A small panel for the optional Claude link (in the download since
0.5.0, and from source). The panel is hidden when the app was started with
`--no-claude`, since there is nothing to set up then. Otherwise it says how the
link stands, in plain words:

- "Claude's package not installed: double-click "Set up Claude link.bat""
  (from source only: the download has it built in; the project folder's
  `.bat` installs it, then asks for the key).
- "No key yet".
- "Ready (saved key)", or "Ready (key in this app's environment)" or "Ready
  (Claude sign-in)".
- "Last call failed: ..." with the reason, for example "Claude unreachable (no
  internet?)", "No credit on the Claude Console account - add some at
  platform.claude.com" or "Claude's package is too old: run python -m pip
  install -U anthropic". The strategy panel shows the calculated plans
  meanwhile.

Beside its title it shows whether a key is there: a green "✓ Key loaded", a
red "Key loaded, link failing" when the key is there but the last call failed,
"Claude not installed" (or "Claude not in this build") without Claude's
package, or "No key". It never shows any part of the key.

On the PC running the app it also has **Add key** (or **Change key**),
**Remove saved key** and a link to get a key. See
[Adding your Claude key](#adding-your-claude-key). On another PC or tablet it
shows the status only.

### Updates

The Updates panel and the one-time cards (the first time, and after an update):
see [Updates](#updates).

### Stream Deck (this PC only)

Before a session starts, and only on the PC running the app: a
tablet or another PC never sees it, as the path can carry your Windows user
name. It shows what a Stream Deck **System > Open** key should run to start
the race engineer (`RaceEngineer.exe` in the download, `Start race
engineer.bat` from source), a **Copy** button and the steps (use **Open**, not
**Open Application**, when Stream Deck lists both). It hides while a
session is on the screens. See
[A key that starts the race engineer](#a-key-that-starts-the-race-engineer).

## Spoken pit calls

The calls come out of the default speakers or headset of **the PC running the
app** (not the tablet), in the engineer's British voice (see
[Choosing the engineer's voice](#choosing-the-engineers-voice)). They follow the
locked plan, or the recommended plan when nothing is locked. The table shows
each call as it is written on screen; the figures in it are said in words
("Box in three laps.").

Three more kinds of call are not about the stop: in a race, the gaps to the
cars just ahead and behind in your class, once a lap; in any session, your new
best sector times; and the weather ("Rain starting."). They work the same with
Le Mans Ultimate, iRacing and the demo race, and they always come after the pit
calls, never in front of them. The tyre calls ("Box for wets.") are pit calls.

### Every call

| Call | When it is said |
|---|---|
| "Drive-through penalty for speeding. Box this lap to serve it." ("Stop-and-go penalty, 10 seconds for track limits.", "Black flag." in iRacing, or just "Penalty." when the game does not say which) | A penalty is given. Said first, before any other call. |
| "Drive-through. Box this lap." | Each later lap while the penalty is still to serve. |
| "Penalty served." ("Penalty cleared." if it went without a trip down the pit lane) | Once it is served. |
| "Slow down. Give the place back or lose the time." | iRacing: a furled black flag (a warning for a cut or a blocking move, no stop) has been out 2.5 s. Once a warning, never in qualifying. Never "box". |
| "Slow-down cleared." | iRacing: that warning has gone (2 s). |
| "Pits closed. Fuel won't last: box as soon as they open." ("Energy won't last") | iRacing: the pits are closed under a caution and the fuel or energy will not last until one lap past the next pit entry. Once a closing. With the pits closed nothing else says "box" (see [Yellow flags](#yellow-flags)). |
| "Pits open." | iRacing: the pits open again with a box call (or a penalty, puncture or emergency) held for them. Once, before the box call that is due. |
| "Plans ready. Plan A, run long: 2 stops, box lap 33. ... Which plan? Shift left bracket, minus or B." | In a race, 20 laps before the earliest stop, and again 10 laps before it while no plan is locked. |
| "Pit window open. Box between lap 25 and 33." | The pit window for the next stop opens. Once a stop. |
| "Plans re-checked after the spin. Plan B recommended." ("after the contact", "after the hit", or "after the damage" for body damage with nothing hit; "after the incident" for an iRacing hit that was neither a spin nor contact, or when a newer hit has come since) | With the Claude link: Claude has answered its re-check after a spin, contact or tyre hit (see [After a spin, contact or tyre hit](#after-a-spin-contact-or-tyre-hit)). Only the plan letter is said, never Claude's own words. With a locked plan: "Plans re-checked after the spin. Locked plan still recommended." or "Plans re-checked after the spin. Claude now suggests plan B." Once per incident, after the engineer's incident call when one is waiting (it is still said with `--tyre-calls off`), and not while Claude is re-checking that incident again (or a newer one). Not urgent: it waits like the plans read-out. Dropped unsaid after 5 minutes, with new tyres or at the pit exit: an answer that came during the stop is not said after it. |
| "Box in 5 laps." then what to take, for example "Energy to 100 percent, 30 laps. Fuel ratio 0.82. 82 litres. All New Mediums." | The stop is five laps away. Once for each stop lap. |
| "Box in 3 laps." then what to take | The stop is three laps away. Once for each stop lap. |
| "Box next lap." then what to take | The stop is at the end of the next lap. Once for each stop lap. |
| "Box this lap." then what to take, for example "Energy to 85 percent. Fuel, 40 litres. All New Mediums." | On the lap you pit at the end of. Once a lap. |
| "In the pits." then what to take | You came into the pit lane for a stop before "Box this lap." was said for it (at the pit entry after "Box next lap."). Once, as you come in. |
| "Driver change." | Team races: straight after "Box this lap." at a swap stop. |
| "Rejoin P7." ("Rejoin P5 in class." with more than one class) | A call of its own, one lap before the pit entry (straight after "Box this lap." when the pit lane begins late in the lap, as at most tracks) and again half a lap before it. It waits until the voice is free, then is said at once with the place of that moment: a car that passed you in between changes it. If the voice stays busy past its point it is dropped, never said late. When the cars ahead that are due in would put you higher once they have stopped: "Rejoin P14, about P4 after the stops." (an estimate: their stops are the app's estimate; "P3 to P6 after the stops" when it could be two places or more either way). When cars stop about the same time as you: "Rejoin P6 to P9." ("Rejoin about P7." for one car either side). The same when the pit lane at this track is only assumed (no stop has measured it yet) and a car is within about 6 seconds of where you come out: a range or "about", never one flat place. When cars of your class ahead have no stop known yet: "Rejoin P7 if the cars ahead stay out." |
| "#12 has boxed. Cover: box this lap." | A class car behind has stood in its box for tyres and boxing now keeps you ahead (plan D). Once, as soon as the voice is free; dropped rather than said late; one a lap at most. "Cover on #12 off: it no longer keeps you ahead." once if the sums stop holding after it was said. |
| "Undercut on #44 off: they've boxed. Now plan B, box lap 24." | A locked undercut or cover no longer holds. Said once, at once; the app has gone back to that plan already. |
| "Out P14." ("Out P5 in class.") | In the pit lane, once you have stopped and again as you leave the box, when the place you come out in has moved 2 or more from the last "Rejoin" you heard (a long repair, a slow stop, cars coming in behind you). A "Rejoin" dropped unsaid does not count. Said when the voice is free. A range when it is not sure ("Out P9 to P12."). If the app was started with the car already in its box, see [Where you come out](#where-you-come-out-rejoin). |
| "Box, box. Box this lap." ("Box, box. All New Wets." when the stop changes the kind of tyre) | Three-quarters of the way round that lap. Once a lap, and not when "Box this lap." itself was said that late in the lap. |
| "Box for wets. Wets 4 seconds a lap quicker." then what to take ("All New Wets.") and where you come out | The lap times say wets are quicker by more than the extra stop costs, and no locked plan stops later. Said as one call with the box call. On a drying track by your car's dry compound, "Box for Mediums. Mediums 3 seconds a lap quicker." ("Box for slicks." only when the game gives no name for it); "Box for inters." for a car that has them. With thin evidence, "Your lap times only." or "Earlier sessions only." instead of the seconds, or "Tyres not confirmed." after them when the rivals' tyres were worked out. Once; if you stay out, "Box, box. Box for wets." once a lap after. |
| "Wets at the next stop." ("Mediums at the next stop." back to the dry tyres) | The change is worth making at the stop already planned, more than a lap away. Once. |
| "Set wets in the pit menu." ("Set Mediums in the pit menu." for slicks) | After either call above, while the game's pit menu is not set to those tyres. Once. |
| "No wets after all. Box lap 12. Keep These Tyres." ("No Mediums after all." back to the dry tyres) | "Wets at the next stop." was said and the lap times turned back before that stop: the stop as it now stands, with "Set Mediums in the pit menu." on the end when you had been asked to set wets. Once; if wets come back in the same shower, "Wets at the next stop." is said again. |
| "You're still on Mediums." | The stop was called for wets (or for slicks) and the car left the pits on the same tyres as before. Once, at the pit exit. |
| "Wets quicker. Locked plan stops lap 13." | A locked plan stops later than the lap times say: news, not an instruction. Your countdown stays as it is. Once. |
| "Box for Mediums." ("Box for wets.") | The tyres for this stop changed after "Box this lap." was said. Once. |
| "Box now. Not enough fuel to complete another lap." ("energy" when that runs out first) | The car cannot do another lap, with a plan locked or not. Once a lap. |
| "Fuel ratio too low. Set 0.95." | Le Mans Ultimate fuel-ratio cars: the pit menu's ratio is too low for the next stint, and the stop is three laps away or less. Once a stint. |
| "Pit menu fuel too low. Set 51 litres, 5 laps." (iRacing: "Set plus 42 litres.", or "Pit menu fuel not ticked. Set plus 42 litres.") | Le Mans Ultimate cars without virtual energy, and iRacing: the pit menu's fuel setting puts in too little for the next stop, and the stop is three laps away or less (see [Pit menu fuel](#pit-menu-fuel-le-mans-ultimate-and-iracing)). Straight after the countdown. Once a stint. |
| "Tyre warning. The rear right is down to 27 percent left, the limit is 25." | The worst tyre is two laps or less from the limit and will really reach it before the stop and the flag: not when the next stop puts a new tyre on that wheel before it gets there (or this lap is the stop), nor when the race most likely ends first. In a race to the clock the lap count the fuel is planned on is held a lap long while the extra lap could still come; the warning goes by the likely count, so it is not said for a lap that probably will not be run. Once a set. |
| "Puncture, front left. Box this lap. Fuel, 25 litres. Front Mediums. Keep Rears." | Le Mans Ultimate: a tyre is punctured (see [Punctures](#punctures)). Said first, at once, once for the tyres down on a set, and never in the pit lane. It is the box call for the lap, with what the car takes; when the box call was said already, just "Puncture, front left. Box this lap." If you stay out, the next lap's box call is said as for any stop ("Box this lap. Fuel, 25 litres. Front Mediums. Keep Rears."), without the puncture again. |
| "You've lost the front left wheel. Box." or "Bodywork off: heavy damage. Box this lap." | Le Mans Ultimate: a wheel or the bodywork has come off (see [Lost wheel and bodywork](#lost-wheel-and-bodywork)). Said first of all, at once, once for each part lost, only while you are driving out on the track. With the box call for the lap still to say, it is that call too: "Bodywork off: heavy damage. Box this lap. Fuel, 25 litres. Keep These Tyres. Repair the damage." |
| "Damage costs 0.8 a lap. 20 laps after the stop: repair at the stop." ("... not worth repairing.") | Le Mans Ultimate, in a race: the car took damage and the two clean laps after it have been measured against your pace before it (see [Damage: repair or carry on](#damage-repair-or-carry-on)). Once for each time the damage changes; not urgent, after any pit call. The box calls then end "Repair the damage." or "No repair." |
| "The front left tyre has failed. Box this lap." | A tyre has failed. Once a set. |
| "Limiter." | You came into the pit lane with the pit limiter off. Said at once, ahead of any other call. At most once every 30 seconds (see [The pit limiter](#the-pit-limiter)). |
| "Limiter off." | The pit limiter is still on 2 seconds after the pit exit. At most once every 30 seconds. |
| "Stopped car ahead, on the left." ("Slow car ahead, off track on the right.", "Stopped car ahead, in the middle.", "Stopped cars ahead.") | Le Mans Ultimate, iRacing and the demo race: a car on the road ahead, within 400 m, has stopped or is much slower than you normally go at that spot, and you will reach it within 8 seconds. Said once, at once, ahead of any other call (see [Stopped or slow car ahead](#stopped-or-slow-car-ahead)). iRacing gives no side: "Stopped car ahead, off track." |
| "Yellow in sector two." | Le Mans Ultimate and the demo race: the sector you are in, or the next one, has gone yellow. Said once, at once; "Yellow in sectors two and three." for two at once, "Yellow in all three sectors." when every sector is lit. At most once a lap for each sector (see [Yellow flags](#yellow-flags)). Nothing when it clears. Never a reason to pit. |
| "Yellow in sector two, car off the track." ("Yellow in sector two, two cars off the track."; "Yellow ahead, car off the track." without sectors) | iRacing: a car off the track and crawling (under 37 mph for a second) 400 to 1000 m ahead on the road; iRacing gives no place for a local yellow, so this is the yellow ahead (see [Yellow flags](#yellow-flags)). Once for each off, never twice within a minute; never on an oval, under a caution, in Lone Qualify, in the pit lane or at the start. Never a reason to pit. |
| "Gap ahead 2.4 seconds. Gap behind 1.8 seconds." | Only with the over-the-line call switched off (`--lap-calls off`): with it on, the gaps are part of that call (see [The engineer's radio](#the-engineers-radio)). Races only, a few seconds after you cross the line (or on the next long straight, within 45 seconds), from lap 2. The gaps to the cars one place ahead and behind in your class (the ones in the Timing panel). Each side is said only when it is more than 1 second, to a tenth: 1.0 or 1.04 is not said, 1.05 is said as 1.1. A side is left out when that car is a lap or more away, is in the pit lane, or there is none (you lead the class, or are last in it). Nothing at all when neither side is said. Not on the lap before a stop, the in-lap, the out-lap, a lap with "Box now" or a failed tyre. Once a lap. |
| "Fastest sector 2, 31.42." ("Fastest sector 3, 1 minute 2.35." from a minute) | Any session (practice, qualifying, race): you finish a sector quicker than your own best in that sector this session. Said as the sector ends (sectors 1 and 2 during the lap, sector 3 at the line), straight or not; skipped when a car is within 1.5 seconds of you then (not held for later). Once for each new best. |
| "Rain starting." | Any session: the rain has stayed on for 20 seconds. Once each time it starts (not when it was already raining as the app started). |
| "Rain stopping." | The rain has stayed off for 45 seconds. Once each time. |
| "Track drying." | The track has been drying for a minute with no rain. Once each time. |
| "Race plan was made dry. Stops will be re-worked as it goes." | A race plan made in the dry, on a race that starts on a wet track (10% wet or more on lap 1). Once, at the start; the plan is followed all the same. |
| "Race plan: ELMS Super 60 Spa. First stop lap 30." ("Race plan: no stop." for a race on one load) | In a race, when the plan picked with Execute Race Plan is first followed (see [Race plan](#race-plan)). Once, when the voice is free. |
| The race brief: "Race plan: ELMS Super 60 Spa. 60 minutes, about 27 laps. One stop. Race start: ... Stop 1, box lap 17: ... That gets you to the flag. ... If it rains, the first wet stop is about 55 percent." | In practice, qualifying and warm-up with a race plan for this track and class: once a session on joining (in the garage or the pits), and at each press of Execute Race Plan. See [The race brief](#the-race-brief). |
| "Five minutes left in qualifying. Load your race set-up. Race fuel: ..." | With 5 and 2 minutes left in practice and qualifying, with a race plan for this track and class. Once each. |
| "Race plan ELMS Super 60 Spa is for Circuit de Spa-Francorchamps, not this track." ("... is for LMGT3, not this class."; "Plan made in the McLaren 720S GT3; you're in the Ferrari 296 GT3: fuel figures may differ.") | In practice, qualifying and warm-up when the race plan is for another track, class or car. Once. |
| "Plan changed. Box lap 16." ("Plan changed. Box lap 16. Energy to 85 percent. Fuel ratio 0.84. All New Mediums." when that stop is this lap, the next, or 3 or 5 laps away: it then takes the place of that countdown call; "Plan changed. No more stops." with none left) | The race plan no longer fits the race and has been placed again over what is left of it. At once, and never more than one a lap. |
| "Race plan off. Following the best plan." | The race plan cannot be placed again and has been let go. Once, at once. |
| "Box this lap." with what to take, said a second time | A race plan is followed and what the stop takes moved after "Box this lap." was said: what you heard last is what to set. |
| "Practice data run, 60 minutes. Virtual energy 50 percent, 16 laps. Fuel ratio 0.99. You should see 50 litres. One stop, I will call it." ("Practice data run, 90 minutes. Virtual energy 100 percent, 33 laps. ..." for the 90 minute run; "Practice data run, 60 minutes. Fuel 50 litres, 18 laps. One stop, I will call it." for a car without virtual energy; "I will read the fuel ratio from the car and measure it." in place of the ratio and the litres when no ratio has been measured for the car) | A practice data run has been started and the car is in the garage or the pits (see [Practice data run](#practice-data-run)). Once a run, and only in the pits. |
| "The car reads virtual energy 100 percent. Fuel ratio 0.60. 60 litres. The fuel runs out first. Box at the end of lap 14." ("Not the 0.60 in the pit menu: the run follows the car." or "Not the 0.82 I gave: ..." when the car reads another ratio; "The car reads 45 litres." for a car without virtual energy) | Data run: out of the pits, once you are moving on the out-lap, what the car really carries. Once a stint start; after the stop only when the car does not read the ratio the stop asked for. |
| "The fuel runs out first. Box at the end of lap 14." ("The energy runs out first. ..."; "Box at the end of lap 14." alone when the burn is not known yet) | Data run: no lap time or burn was known as the car left the pits, so the out-lap check could not say the lap to box on; said once the stop is first planned, on what the car really carries. Once a stint start. |
| "This car needs fuel ratio 0.82. You are on 0.60: the fuel runs out before the energy. Set 0.82 at the stop. All New Mediums." ("the energy runs out before the fuel" when the car is on more than it needs, "You are on 0.82: right." within 0.02; "You are on" left out when not known; "The car reads 0.85, not the 0.60 in the pit menu" (or "not the 0.82 I gave") in place of "You are on" when the car's figure is not the ratio set; "Set" and the tyres left out once the stop is made) | Data run: 5 clean laps have measured the ratio. Once a run; the repeat key says it again until the stop's countdown begins. |
| "Box earlier, at the end of lap 11: the energy will not last to lap 14." ("the fuel" for a car without virtual energy) | Data run: the laps show the load will not reach the planned stop, so the stop is brought earlier. Each time it moves. |
| "That was the garage, not a pit stop." | Data run: the car went back to the garage by the game's menu instead of making the stop. Once a run, in the pits. |
| "Data run complete. Measured fuel ratio 0.88, fuel use, tyre wear, tyre fade, lap time per litre and the pit lane. 60 minute session done. 90 minute session still to do." ("Data run ended. ... Kept in the car book." when it was stopped early; "Both practice sessions done." once both are) | The data run is done. Once, also in the pits and after the chequered flag. |

What to take is said in the order the game's pit menu has it: "Energy to N
percent." (if the car has energy; "Energy to 100 percent, 33 laps." when the
laps that energy lasts are known), then for a fuel-ratio car "Fuel ratio
0.95." (said "Fuel ratio nought point ninety-five.") and the litres the
cockpit will show after the stop ("82 litres."), or for any other car "Fuel,
N litres." or "No fuel."; then the tyres. The tyres are named by the
compound the game gives the car, in the plural: "All New Mediums." ("All New
Tyres." when the game gives no name, never a compound the car does not
have), "All New Wets." or, back onto slicks, the compound again ("All New
Mediums.", never "Slicks") when the stop changes the kind of tyre, and "Keep These Tyres." for none. Ask Bernie's plans can change only
some tyres: "Front Mediums. Keep Rears.", "Rear Mediums. Keep Fronts.",
"Left Mediums. Keep Rights.", "Right Mediums. Keep Lefts.", one tyre "Just
Front Left.", three "Front Left, Front Right and Rear Left Mediums. Keep Rear
Right." Where you come out is not in
the box call: "Rejoin P14." (or "Rejoin P5 in class." with more than one
class) follows as a call of its own, and is left out while it is not known.

Rules:

- A call is said only once it has stayed true for 2.5 seconds, so a plan that
  flickers for a moment says nothing.
- Each call is said once. The countdown starts again for the next stint when you
  leave the pits, and again for a stop that moves to another lap.
- Nothing is said in the pits, except "Out P14." and "In the pits." with the
  stop, or once the chequered flag is out.
  A practice data run's own lines are the other exception: they are never
  urgent, and one that could not be said within 2 minutes is dropped (the two
  for the garage wait for as long as the car is in the pits).
- "Box in 5 laps." and "Box in 3 laps." need exactly five and three laps: if
  the stop jumps from 4 laps away to 2, "Box in 3 laps." is skipped.
- A locked undercut (U) or cover (D) gets the same countdown as any plan, and
  nothing else.
- **Pit calls first.** While a pit call is waiting its 2.5 seconds, the gap,
  sector and weather calls wait too, and when both are due the pit call is said
  first.
- **Pit calls cut in.** Every pit call (the box calls, "Box now", the tyre
  calls such as "Box for wets.", the fuel ratio and tyre warnings, a failed
  tyre) is urgent; the gap, sector and weather calls are not. An urgent call
  cuts off a gap, sector or weather line that is being said, and those still
  waiting are dropped. An urgent call never cuts off another urgent call: it
  waits for it to finish. A gap, sector or weather line more than 8 seconds old
  by the time it could be said is dropped, and an urgent one more than 30
  seconds old.
- **Never a box call late.** A box call that has to wait (behind Bernie's plan
  read out, say) is dropped, not said, once you reach the pit entry it was for
  or are in the pit lane: you never hear "Box, box." after the pit entry has
  gone by, nor "Box next lap." after the line. A stop you miss is called again
  on the next lap. A call already being said is never cut off.
- A new session (practice to qualifying, a restart) drops every call still
  waiting: nothing from the last session is said in the new one.
- **A call cut off is said again.** A call counts as said only once Bernie
  has said it to the end. If one is cut off part way (a tyre report cut off by
  "Box this lap.", say) or dropped unsaid after waiting behind another call,
  she says it again once the radio is free, worded with the figures of then
  ("Tyre report." with the tread as it is now), as long as it is still true and
  no more than about 30 seconds have gone since it was lost (the lap time only
  within 15 seconds of the line). A warning (the tyre temperatures, the brakes,
  the tyre warning, a failed tyre, the fuel ratio) is said again only while it
  is still true. A call that is no longer true or too old is dropped, never
  said late, and a call is said again once at most: cut off a second time, it
  is dropped. A box call is never said again (its moment has gone: a stop you
  miss is called on the next lap), and the track limits call is as it was.
- The weather calls are said at once (no 2.5 second wait: the app has already
  held each one before it calls it). A weather change while you are in the pits
  is said once you are out.
- The gap call must be due within 12 seconds of the line, or that lap has none.
- **Quiet when close.** While a car is within about 0.6 seconds of you on the
  road, the gap, sector, weather and plans calls wait, and are said once it is
  clear (or dropped if too old). Pit calls and traffic calls are not held.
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
  full-course yellow (iRacing), before the racing starts (the grid, the formation lap and
  the first seconds after the green), or on a lap Le Mans Ultimate marks
  invalid or does not count. Nor a reading that cannot be right (0 or less, or under 30% of your
  usual time for that sector).
- iRacing gives no "lap invalid" signal. The app takes a lap on which you leave
  the track (iRacing's own track surface reading) as one that does not count,
  so from the off to the line no sector of it is a best; a cut that stays on
  the track can still be called (see [iRacing notes](#iracing-notes)).
- Your bests start again with each new session.

### Faster cars behind, and blue flags

In a race with more than one class, the engineer tells you when a faster class
is catching you from behind:

| Call | When |
|---|---|
| "Hypercar behind, 5 seconds." | A car of a faster class is 5 seconds behind you on the road and closing. |
| "Hypercar, 3 seconds." | 3 seconds behind. |
| "Hypercar, 1 second." | 1 second behind. |
| "Two Hypercars, 3 seconds." / "Hypercar and LMP2, 3 seconds." | Cars within 1.5 seconds of each other are called together. |
| "Blue flag." | The game shows you a blue flag. Once each time it comes out. |

- Each step is said once per car's approach, a moment early so the words are
  out in time. A call that cannot start in time is dropped, never said late.
  A car first seen close gets only the steps it has yet to reach, and a car
  that is not gaining on you is not called.
- While a pit call or Bernie's plan is being said, a traffic call waits for it
  (it is never cut off) and is said straight after, at the step the car is at
  then ("Hypercar, 1 second."), if it is still closing; the blue flag too, if
  it is still out. One that is no longer true is not said.
- Which classes are faster: the game's own class speed (iRacing), else this
  session's lap times, else the game's estimate of each class's lap, else the
  usual order (Hypercar and GTP, LMP2, LMP3, GTE, GT3, GT4, TCR). Your own class
  is not called by these steps (only a car of it about to lap you: see
  [A car of your class lapping you](#a-car-of-your-class-lapping-you)), and
  slower ones are never called from behind (see
  [Slower classes ahead](#slower-classes-ahead) for those you catch).
- Nothing is said in the pit lane, before the start, under a full-course yellow
  (iRacing; a yellow flag in Le Mans Ultimate does not quieten them) or after
  your finish, and nothing at all in iRacing's Lone Qualify (the other cars are
  on their own track: none is shown or called, and no blue flag).
- These calls go ahead of the gaps and sector times and cut them off, but never
  cut off a pit call.
- The pit screen shows the nearest car closing ("Hypercar #7 3.1 s behind") and
  **BLUE FLAG** in a blue box under the big call, whether or not the calls are
  spoken.
- Switch them with the start window's "Faster cars behind" tick (used at once
  while the race engineer runs), the tick on the Setup page's Voice panel, or
  `--traffic-calls on/off`. The choice is kept.

### A car of your class lapping you

In a race, when a car of your own class that is a lap or more up on you comes
up behind you to lap you, Bernie tells you once, so you can let it by without
losing time:

| Call | When |
|---|---|
| "Class leader behind, car #7, 2 seconds. He's lapping you." | The leader of your class, a lap up, is 4 to 0.6 seconds behind you on the road. |
| "Car #7 behind, a lap up, 2 seconds. He's lapping you." | Any other car of your class a lap (or more) up, 4 to 0.6 seconds behind you. |

- "A lap up" counts laps and how far round the lap each car is: a car of your
  class on your own lap, fighting you for a place, is never called this way.
- Once each time it comes up behind you (again only after it has gone past,
  dropped back more than 6.5 seconds or been into the pits), and at most once
  for the same car every 4 minutes.
- Never while you or that car is in the pit lane, never for a car stopped or
  out of the race, and never in practice, qualifying, warm-up or Lone Qualify.
  Nothing before the start, under a full-course yellow (iRacing; Le Mans
  Ultimate has none) or after your finish; a car still there a lap up when
  the yellow ends is called then, once.
- A faster class closing from behind is still called as before, and first: the
  lapping call is said in the next moment after a faster car's call or the
  blue flag. Like them it waits for a pit call or Bernie's plan being said, is
  said after it if still true, and is dropped rather than said late.
- Le Mans Ultimate and iRacing. The same switch as the faster cars behind: the
  start window's tick, the Setup page's tick or `--traffic-calls on/off`.

### Slower classes ahead

Driving a faster class (a Hypercar, an LMP2), Bernie tells you when you are
catching cars of a slower class, once for each group:

| Call | When |
|---|---|
| "GT3 ahead, 3 seconds." | A car of a slower class is 3 seconds ahead of you on the road and you are catching it. |
| "GT3s ahead, two cars, 3 seconds." | The slower cars within 2 seconds beyond the nearest one are one group. Mixed classes: "LMP2 and GT3 ahead, three cars, 3 seconds." |
| "..., they're fighting." | In a race: two of them within 1 second of each other on the road, on the same lap and next to each other in their class. |
| "..., their class leader." / "..., one is their class leader." | In a race: P1 in its class is in the group. |

- Each group once. A call needs a car not already called; hovering behind a
  group, or dropping back and catching it again, says nothing more (unless it
  got more than 8 seconds away, or you passed it).
- Never for a car that is stopped, in the pit lane or out of the race, and
  never once the nearest car is within 1.5 seconds (you can see it by then).
- Not too often: at least 45 seconds between two of these calls, or 15
  seconds when the new group has its class leader or a fight in it.
- It is the quietest of the traffic calls. It is said only when the voice is
  free and cuts nothing off; a faster car behind, a blue flag or a pit call
  goes first. It waits while another car is alongside you or you are in a
  pack, and for the short pause after the radio's last call (as the radio's
  own calls wait), worded again with the gap of the moment it goes, and is
  dropped once the nearest car is within 1.5 seconds.
- Not on a race's first lap, in the pit lane, before the start, under a
  full-course yellow (iRacing) or after your finish. In practice and
  qualifying too, without the class leader or fight; never in iRacing's Lone
  Qualify.
- A GT3 hears nothing of this (it has no slower class in Le Mans Ultimate).
- The pit screen shows the nearest slower car you are catching within 4
  seconds ("LMGT3 #91 2.4 s ahead").
- The same switch as the faster cars behind: the start window's tick, the
  Setup page's tick or `--traffic-calls on/off`.

### The engineer's radio

With the voice on, the engineer also talks to you about the lap, the tyres, the
track and the cars around you:

| Call | When |
|---|---|
| "Lap 1:49.3." ("Lap 1:49.3, best lap.") | Each time you cross the line (said "Lap one forty-nine point three"), at once, whatever the traffic and wherever the line is: the lap time is never held back. Then one of three details in turn, below. |
| "Lap 1:49.3, fastest lap in class." | In a race, in place of ", best lap": your lap (a clean one that counts, from lap 2) is quicker than every other car of your class has gone this session (their best laps) and than your own laps before it. Nothing extra is said. |
| "4 tenths quicker than last lap." | A few seconds later, when you are on a long straight or no car is within 3 seconds of you: the lap against your lap before, "4 tenths quicker", "2 tenths slower" or "The same as last lap." (both laps clean). Dropped if no such moment comes within 45 seconds. |
| "Gap ahead 2.4 seconds, gained 3 tenths. Gap behind 1.8 seconds, lost 2 tenths." | The next lap's detail, at the same kind of moment: in a race, the gaps to the cars one place ahead and behind in your class, with what you gained or lost to each over the lap ("no change" when it is under a twentieth). Never over a lap with a stop in it, that car's or yours: "Gap ahead 32.4 seconds, they boxed." when that car stopped, the gap alone when you did. A side is left out as the gap call leaves it out: 1 second or less, a lap or more apart, or in the pits. |
| "Last five average 1:49.8." | The lap after's detail: the average of your last five clean laps ("Last three average" from three laps). |
| "Class pace: you're 0.3 off the fastest." ("Class pace: you're the fastest, by 0.2.", "Class pace: level with the fastest.") | Races only, in place of that lap's detail, every 5 laps at most from lap 4: your race pace against the fastest race pace among the other cars of your class. Each pace is the middle of the car's last five laps that count (from three), by the same rule as the stint pace below, so one slow lap in traffic or a best lap on new tyres does not decide it. The same words again only after 10 laps, and never on a lap the stint pace call is made. Not said with `--pace-calls off`. |
| "Tyres are cold. Rear left 38 degrees. Take care." | You leave the pits (or the garage) and a tyre really is cold: under 55 degrees. Said only once you are out of the pit lane, never in it, and once a stint at most. The coldest tyre is named. Said ahead of the other information calls. Never said on tyres at race temperature. Not with iRacing, which measures the temperatures only in the pit stall ("Tyres at the stop" below). |
| "Tyres are in the window. Tread: fronts 98 and 97, rears 96 and 96 percent. Temperatures: fronts 84 and 86, rears 80 and 81." | All four have reached their window, after "Tyres are cold". If they are still not all in it after two laps, the tyre report instead (it names the cold ones). |
| "Rear left tread down to 69 percent. Front left 82, front right 85, rear right 78." | At the line, each time any tyre goes below 80, 70, 60 percent and so on: every corner has its own steps, so a second tyre going under 70 is said even when another is already under 60. Two at the same line make one call ("Rear left tread down to 69 percent. Rear right down to 79. Front left 83, front right 86."). A tyre just under a step is never rounded up to it: 69.8 is "69". If it could not be said in time (a long fight, a yellow), it comes again at the next line. New tyres start again from 80 (only the ones changed), and calls about the old set are dropped at the pit exit. On a 12-lap report line the report says the tread instead, and no second call is made. |
| "Front left tread down to 44 percent. Front right 58, rear left 58, rear right 58. New tyres at the stop on lap 20." | At the line, when a tyre goes below 45 percent, with what the plan does about it: "New tyres at the stop on lap 20." (the plans change tyres that would go below 45 before the next stop), "The stop on lap 20 keeps these tyres." (only a few laps after it, or the set is needed later), "No new set left for the stop on lap 20.", "Plan new tyres for the stop on lap 20." (no wear rate measured yet), "No stop planned: they should last to the finish, at about 31 percent left." (that tyre at its own wear, as tread left; no stop is added only for the tyres), "They will not last to the finish: plan a stop for tyres." (they go past the wear limit, 25 percent left: the plans offer a tyre stop), or "Change them at the next stop." (no plan yet). Once a set. |
| "Rear left tread 78 percent, lost 10 that lap. Front left 89, front right 91, rear right 85." | At the line, after a lap that took much more tread from one tyre than from the others (3 percent or more, and at least twice what the others took and what that tyre usually loses): a lock-up or a slide. A car that always wears one tyre faster does not hear it. Only between two laps in a row, neither through the pits, and not for a lap with a spin, contact or tyre hit in it (the incident call below says what that took). |
| "Spin. Front left lost 8 percent, now 61. Rear left lost 5, now 64. Front right 69, rear right 70. Repair adds about 25 seconds. Plans re-estimated, Claude is checking them." | Once after each spin, contact or tyre hit, when it has settled (see [After a spin, contact or tyre hit](#after-a-spin-contact-or-tyre-hit)). It starts "Spin." (the car stopped on track), "Contact." (the damage went up), "Tyres took a hit." (a lump of tread alone) or, in Le Mans Ultimate, "Body damage, 1 point." (the damage went up with nothing hit: no impact recorded by the game and no tread lost; "2 points" and so on). Then each tyre that lost 1 percent or more, the biggest loss first, with its tread now, then the other tyres' tread. If a tyre has just gone below 45 percent, what the plan does about it ("New tyres at the stop on lap 31."). Then the repair, when it adds 1 second or more: "Repair adds 24 seconds." (the game's figure) or "Repair adds about 25 seconds." (the app's estimate); nothing when the pit menu is set not to repair (iRacing: in Le Mans Ultimate the dents are still counted). Last, when there are plans: "Plans re-estimated, Claude is checking them." while Claude re-checks them, "Plans re-estimated, Claude has re-checked them." once it has answered, or just "Plans re-estimated." On iRacing: "Incident. Tyre wear is measured at the stop." ("Spin." or "Contact." when it was one), with the repair: no tyre loss is claimed. It goes ahead of every other radio call that is waiting. Dropped unsaid at the pit exit, with new tyres, or after 5 minutes. Not said with `--tyre-calls off`, or after the finish. |
| "Tyre report. Tread: fronts 72 and 70, rears 80 and 78 percent. Temperatures: fronts 88 and 91, rears 85 and 86. All in the window." | Every 12 laps, and on the **Tyre report** key. A tyre out of its window over the lap is named instead: "Front right hot, 97.", "Rear left cold, 50." or "Front left very hot, 142." (the word from the tyre's peak over the lap, the figure the temperature now). When the 12th lap is through the pits or under a yellow, or the report could not be said in time, it comes at the next line instead. |
| "Tyres at the stop: front right 70, rear left 78 percent left. Temperatures all in the window." (iRacing) | Once after a stop, as CrewChief gives it. iRacing measures the tread and the tyre temperatures only with the car in its pit stall, so Bernie says what was measured there once you are out of the pit lane, within 2 minutes of it (after a long repair, nothing). The worst front and the worst rear, as % left; "Front right hot, 97." (or "Rear left cold, 50.") for a tyre kept on that is out of its window, the hottest of its three carcass readings; "New tyres are cold. Take care." when tyres were changed. On an oval the two fronts, front right first (their temperatures while both are still 95% or more left: "Tyres at the stop: front right 85, front left 80 degrees."), and never a cold tyre: cold tyres are good there. Only after a lap or more, never after the finish. The **Tyre calls** tick covers it. **Not yet seen live.** |
| "Front brakes very hot, peak 1050, 1080." ("All four brakes cold, peak 120 to 135.") | Le Mans Ultimate: at the line, when a brake was cooking or stone cold over the lap you just drove (see [Brake temperatures](#brake-temperatures)). The figures are the lap's peaks. From the third lap of the session, once a lap at most, never in the pit lane or for a lap through the pits, and not again while the same brakes stay the same. Not said with `--tyre-calls off`. |
| "Tyre temperatures. Front right hot, 97." | At the line, when a tyre was cold, hot or very hot over the lap you just drove (its peak). From the third lap of the session (two laps done), never in the pit lane, once a lap at most, and not again while the same tyres stay the same (all back in the window, the next one out is said again). Not on the out-lap's cold tyres (the calls above say them), nor on a tyre report's lap (the report says them). Not with iRacing (no live temperatures). |
| "Track temperature down 6 degrees, now 24. Air 18, down 3." | The track has warmed or cooled by more than 5 degrees since it was last said (or the session began). |
| "Car #7 is out, from P3 in class." ("Car #7 disqualified.") | Races only: a car of your class has retired (the game says so, or it has left the session). Cars of other classes are listed on the main page, not said, and so are cars already out when the app starts. |
| "Car #7 ahead is 4 tenths a lap quicker this stint, most in sector 2, 3 tenths." | Races only, every 5 laps of a stint, from 4 clean laps: the car one place ahead in your class over the same laps. Its laps are taken by the same rule as its gaps: no opening lap, no lap through the pits, under a full-course yellow (iRacing) or nearly stopped on, none the game did not count, none far off its pace, and a driver change in that car starts them again. "You are 3 tenths a lap quicker than car #7 ahead this stint." when you are quicker. Only a difference of 2 tenths or more. |
| "Sector 2 is inconsistent, 6 tenths between laps. Best 31.2, average 31.6." | With the pace call: the sector whose times spread the most over your last 6 clean laps, when the spread is worth saying. That is the sector to work on. |
| "Undercut worked. You're ahead of car #23 by 1.8, you gained 4 seconds in the stops." ("Overcut worked.", "Place won in the stops.", "Place kept. ...", "Car #23 got ahead in the stops. 0.9 behind, you lost 2 seconds in the stops.", "Car #23 stayed ahead. ...") | Races only, once a stop of yours: how the stops worked out against a class rival (the undercut's or cover's car, else the car just ahead or behind as the stops began), once you have both really stopped within 3 laps of each other and the gap has settled over a lap after both out-laps. Nothing after a drive-through, a penalty or a repair that makes it unfair; never in the pit lane. It waits for a quiet moment like the other calls here, worded from the gap then. Not said with `--gap-calls off`. See [How the stops worked out](#how-the-stops-worked-out). |
| "Car #7 ahead, 2.1 seconds. Closing 0.6 a lap. You'll be on him on the last lap." ("Car #23 behind, 1.5. He's 0.3 a lap quicker. You'll keep it.", "Car #7 ahead, 6 seconds. Not catchable.") | Races only, once a race, with about 3 laps to go: whether the class car ahead can be caught and whether the one behind can catch you, by the flag, from how fast the gap has closed over your last few clean laps. Only for a car under 30 seconds away; never for a car in the pits or about to pit. Not said with `--gap-calls off`. See [Catch or defend at the end](#catch-or-defend-at-the-end). |
| "Closing 0.4 a lap on the car ahead, gap 2.1." ("The car ahead is pulling away, 0.4 a lap, gap 2.1.", "The car behind is closing, 0.4 a lap, gap 1.8.", "Pulling away from the car behind, 0.4 a lap, gap 1.8.") | Races only, anywhere on the lap: the gap to the car one place ahead (within 10 seconds) or behind (within 5 seconds) in your class, over 1 second, has closed or opened by 0.3 seconds a lap or more, steadily. The app compares the gap now with the gap a lap of driving ago at the same place on the track, so a gap that only breathes round the lap (one car quicker in the slow corners, the other on the straights) is not called. It must have gone the same way over the last 20 seconds of driving, so the first call about a car comes a lap and 24 seconds after it is there. Not every lap: the same car the same way not again within 3 minutes (the other way, 1 minute), nor within 30 seconds of the lap call's gaps. Never on a race's first two laps, the laps the pit calls need, or with either car in the pit lane. It waits for a quiet moment like the other calls here, and is dropped if another car takes that place meanwhile. Not said with `--gap-calls off`. |
| "Clear." | A car you were alongside is now clear: after a pass with a car of your class, either way, or a faster class getting by. Not when you pass a slower class (a Hypercar in the GT3s would hear it all the time). |
| "Clear. Nice move, that's P5." | Races only. You followed a car of your class (within 1.5 seconds) for a while and passed it, and the place is yours. Your class place in a race with more than one class ("P5 in class"). Lapping a car is only "Clear.". At most once every 30 seconds, and the same place not again within two minutes (a place lost and taken back is only "Clear."). |
| "Track 24 degrees. Air 18. Since the start: track down 6, air unchanged." | On the **Track and air temperatures** key. |
| "Track limits, 3 of 4." ("Track limits, 2.5 of 4.") | Le Mans Ultimate: your track limits points went up. Only when the count goes up, said once, with the figures of the moment it is said. Never when the count reaches the penalty: the penalty call says that. See [Track limits](#track-limits). |
| "Track limits, 3 of 4. Next one is a penalty." | The same, with one point or less left before the penalty. |

- **"Best lap"** goes with any of the three lap calls when the lap beats every
  clean lap before it this session: "Lap 1:48.9, best lap, 4 tenths quicker
  than last lap." A lap call with nothing to add (no gaps yet) gives way to the
  next one. No lap call on the lap before a stop, at "Box this lap", "Box now"
  or a failed tyre, nor at the end of a lap through the pits.
- **When it talks.** These calls (and the gap, sector, weather and plans
  calls) are said one at a time, with a pause of about 6 seconds after each.
  The lap time is the exception: it is said as you cross the line, every time.
  Its detail goes on a long straight or when no car is within 3 seconds of
  you, and a new best sector as the sector ends unless a car is within 1.5
  seconds (then it is skipped). The others wait for a long straight: the app
  learns where the straights are from your own laps (on your first lap, before
  it knows, anywhere). On a track whose
  straights are all short, a call starts on one with most of it still ahead. They wait while a car is
  within about 0.6 seconds of you on the road, and in a pack (two or more cars
  within 1.5 seconds), so you can drive; a tyre call (or the incident call)
  that has waited 90 seconds goes on the next straight even in a pack. A call
  that would be too old is dropped (the rest of a lap call after 45 seconds). Pit calls,
  traffic calls, "Tyres are cold" and "Clear." are not held, but for a car
  right alongside (below).
- **Must-hear warnings in a fight.** In a long close fight (a car within
  about 0.6 seconds, or a pack) the routine calls above wait for as long as it
  lasts. The must-hear warnings do not: fuel or energy running short ("Box
  now. Not enough fuel ...", "Fuel ratio too low.", the pit menu's fuel), damage
  (the incident call and "Damage costs 0.8 a lap ..."), a lost wheel or
  bodywork, a puncture or a failed tyre, a penalty to serve, the box countdown
  and the box calls, and the pit limiter. The incident call and what the
  damage costs wait 10 seconds at most in a fight, then are said, on a
  straight or not; the others go at once as ever. None of them is said while
  a car is right alongside you (within about 10 metres): it waits, and is said
  as soon as the car is not, if it is still true then. While one waits for
  the fight it is never dropped as too old; only once it is no longer true
  (the stop made, the ratio set, the limiter switched off). The track limits
  call is as it was.
- **Quiet end of the race.** In the last 3 laps of a race Bernie drops the
  calls that no longer matter: the tyre report, "Tyres are cold" and "Tyres
  are in the window", the tyre temperatures and the wear, the tyre warning
  near the wear limit, the brake and track temperatures, the stint pace and
  the class pace, the lap call's comparison with the last lap and its
  average, a new best sector, and the damage reports (the incident call,
  "Damage costs ...", "Plans re-checked after the spin", "Bodywork off" with
  no wheel lost). A puncture, a failed tyre and a lost wheel are still
  called: they can stop you finishing. In those laps a gap call leaves out a
  car more than 30 seconds away: the car ahead 35 seconds up the road and the
  car behind 4 seconds back is "Gap behind 4.0 seconds." alone, and with both
  over 30 seconds there is no gap call at all. Still said: the lap time at
  the line, gaps of 30 seconds or less, traffic, the yellows, penalties, the
  box calls, and fuel or energy that will not reach the flag. In a race to a
  number of laps the last 3 are counted from the lap limit; in a race to time
  they begin only once the app is sure the race is within its last 3 laps
  (while one more lap is still possible, nothing changes). The keys still
  answer as ever. As those last 3 laps begin Bernie says once whether you can
  catch the car ahead or keep the car behind (see
  [Catch or defend at the end](#catch-or-defend-at-the-end)).
- **Said with the figures of the moment.** A call that waits is worded again
  as it is said: the gaps, the tread, the tyre and track temperatures are the
  ones of that moment, not of the line. What happened on the lap stays as it
  was (the lap time and how it compared, the average, what a slide or a spin
  took). A call that is no longer true by then is not said: a gap now a second
  or less, another car on that side, new tyres, a tyre out of the window
  again, the track back within 5 degrees. And the information calls go to the
  voice only when it has nothing to say and nothing waiting, so they are said
  at once. One made at the same moment as a box call or a traffic call waits
  for the next quiet moment and is worded again then; one kept waiting more
  than 3 seconds after all is dropped rather than said late. "Plans re-checked
  after the spin" names the plan locked when it is said. The lap time at the
  line and a new best sector are facts of their moment: they go then, without
  waiting.
- **After a spin, contact or tyre hit.** While a hit is still settling, the
  tread call and the tyre report wait. While the incident call waits for its straight,
  the tread call, the tyre report and the lap call's detail (the lap against
  the last, the gaps, the average) wait behind it. The lap time itself is still
  said at the line, and a new best sector as the sector ends. Once the incident
  call is said, the tread steps it covered are not said again.
- **Overtakes.** Nothing about passes on the first two laps of a race, while
  the field is still bunched, and no "Clear." while another car is still near
  you.
- **The tyre temperature** is read the way CrewChief reads it. In Le Mans
  Ultimate, at each of a tyre's three points the inner layer averaged with the
  carcass (the surface where the game does not give both), and the three averaged.
  The surface alone reads 20 to 30 degrees lower at race pace, and on it hot
  tyres were called cold. In iRacing it is the carcass, the hottest of its three
  readings as CrewChief takes it, and only from the pit stall (below).
  The main page, the Pit page and every call use the same figure.
- **iRacing measures the tyre temperatures only in the pit stall.** On track
  its figures stay at the last stall reading, so Bernie never uses them for a
  live call: no "Tyres are cold", no window call, no tyre temperature warning
  and no temperatures in the tyre report on track with iRacing. Instead the
  stall reading is said once after the stop ("Tyres at the stop: ...", in the
  table above), the main page shows it in the stall and for 2 minutes after
  with its age ("Temps at the stop, 40 s ago FL 85° · FR 97° hot · RL new ·
  RR new"), then nothing, and the **Tyre report** key adds it while it is
  shown ("Temperatures at the stop, 40 seconds ago: Front left 85. Front right
  97 hot. ..."). A tyre changed at the stop is "new". On an oval a cold tyre is
  never called cold. The idea comes from CrewChief V4. **Not yet seen live.**
- **Cold or hot** is judged as CrewChief judges it: on each tyre's highest
  temperature over the lap (started again at each line and as you leave the
  pit lane; over the first half of a lap the lap before's highest still
  counts, so a report at the line judges a whole lap), never on the game's
  best temperature. For GT3, GTE, LMP2 and
  Hypercar (GTP in iRacing): cold under 55 degrees, in the window from 55,
  hot from 95, very hot from 140. Another class uses the same on dry tyres;
  on wets cold under 40 and hot from 80, on inters cold under 60 and hot
  from 95. Tyres the game's own Tyres screen shows green at race pace (84,
  89, 73 and 76, say) are "All in the window." with no warning. The figure
  said is the temperature now; the word is from the lap's peak.
- Nothing is said in the pit lane (the cold tyres only once out of it), under a
  full-course yellow (iRacing), or after the finish.
- The main page shows each tyre's temperature (cold, hot or very hot, from
  the lap's peak, with the window), the track and air
  against the start, the last lap call, the stint pace, the cars out, and how
  many calls are waiting and why ("2 calls waiting (in a pack)", "car close",
  "for a straight"). The pit screen adds **COLD TYRES** (or
  **HOT TYRES**) to the tyre gauge.
- Switch each part with its tick in the start window's **Engineer calls** box,
  or `--lap-calls`, `--tyre-calls`, `--temp-calls`, `--out-calls`,
  `--pace-calls`, `--close-calls` and `--limits-calls` `on` or `off`. All are on
  by default. With
  `--lap-calls off` the gap call comes back on its own.

### An example stop

Plan A locked, a stop at the end of lap 13, in a race with three classes:

| Where you are | What you hear |
|---|---|
| Start of lap 8 | "Box in 5 laps. Energy to 92 percent. Fuel, 4 litres. Keep These Tyres." |
| Start of lap 10 | "Box in 3 laps. Energy to 92 percent. Fuel, 4 litres. Keep These Tyres." "Lap 1:49.3." then, on the straight, "2 tenths quicker than last lap." |
| Start of lap 11 | "Lap 1:49.5." then, on the straight, "Gap ahead 2.1 seconds, gained 3 tenths." (the car behind is within 1 second, so only the car ahead) |
| Lap 11, at the end of sector 2 | "Fastest sector 2, 34.66." (if it beats your best sector 2 so far) |
| Start of lap 12 | "Box next lap. Energy to 92 percent. Fuel, 4 litres. Keep These Tyres." (no lap call on this lap) |
| Start of lap 13 | "Box this lap. Energy to 92 percent. Fuel, 4 litres. Keep These Tyres." then "Rejoin P7 in class." (no lap call) |
| Half-way round lap 13 | "Rejoin P7 in class." again, with the place of that moment |
| Three-quarters round lap 13 | "Box, box. Box this lap." |
| In the pits | Nothing, unless the place you come out in has moved 2 or more: "Out P9 in class." |
| The out-lap (lap 14) | "Tyres are cold. Front left 52 degrees. Take care." as you leave, then "Tyres are in the window." with the tread and temperatures. No lap call at the line. The countdown starts again for the next stop. |
| Start of lap 15 | The lap call again. |

A Le Mans Ultimate GT3 with its fuel ratio set too low would also hear "Fuel
ratio too low. Set 0.95." from lap 10, and on lap 13 "Box this lap. Energy to 85
percent. Fuel ratio 0.95. 81 litres. Keep These Tyres." then "Rejoin P14." In a team race, at a
swap stop: "Box this lap. Driver change. Energy to 100 percent. ..."

### Voice on and off

- On by default with a live game; off in the demo race.
- `--voice on` or `--voice off` when you start the app (see [Options](#options)).
- `--gap-calls off` stops the gap call (and the gaps in the over-the-line
  call, the gap trend calls, how the stops worked out and the catch or defend
  call near the end), `--sector-calls off` the fastest sector call, and `--traffic-calls off`
  the faster-cars-behind, slower-classes-ahead, lapping-you and blue flag calls; the pit calls stay. The engineer's
  radio has its own options (see [The engineer's radio](#the-engineers-radio)). Both are on by default, and say nothing while
  the voice is off.
- In the demo race at its normal 20 times speed a lap lasts a few seconds, so
  with `--voice on` the gap and sector calls fall behind the screen. Use
  `--speed 1`, or switch them off, to hear the calls in step.
- The **Voice** button on the pit screen switches it until the app is closed.
  The Setup page's Voice panel shows whether it is on.
- **Test voice** on the pit screen, in the start window or on the Setup page's
  Voice panel checks your sound.

### The game quieter during calls

So you hear the engineer over the engine, the game goes a little quieter while
a call is being said, and comes back after:

- **How much:** 30% quieter by default (the game's volume times 0.7). From 0
  (left alone) to 60%.
- **When:** it goes down in about 0.15 s as a call starts, and comes back up
  over half a second, 0.6 s after the call ends. When calls follow each other
  it stays down until the last one ends, so it never pumps up and down.
- **Only the game:** Le Mans Ultimate or iRacing, as it shows in the Windows
  volume mixer (right-click the speaker icon, **Volume mixer**), on every
  output device, so on a headset too. Discord, music, the engineer's own voice
  and your speakers' or headset's volume are never touched.
- **Your volume comes back exactly.** If you change the game's volume yourself
  during a call, the app keeps yours and does not put its own back over it.
  It tells by reading the volume back, so another program that changes the
  game's volume during a call counts as you too: if Discord is set to lower
  other apps while someone talks, the game is left where Discord put it.
- **If the game restarts, or re-opens its sound while it is lowered** (on a
  load, or when you change output device), the app puts the old sound back and
  brings the new one up to your volume with the rest.
- **If the app closes part way through a call**, the game is put back to your
  volume. Closing its console window, logging off or shutting down Windows
  puts it back before the app ends (first, before a practice data run still on
  is written to the car book); the start window puts it back as it stops
  the app. After a crash the next start puts it back, as long as the game is
  still running and its volume is still the lowered one. For that the app
  keeps a small file, `game-volume.json`, next to `settings.json` while the
  game is lowered (only the game's process number, name and volume).
- **To switch it off,** untick **Game quieter while the engineer speaks** in
  the start window, or set the amount beside it to 0, then **Restart**. From a
  command prompt: `--duck-game off`, or `--duck-percent 20` for less. By
  hand: `"launcher": {"duck_game": false}` (or `"duck_percent": 20`) in
  `settings.json` next to `RaceEngineer.exe`.
- The console says at the start what it will do ("Game volume during calls:
  30% quieter"). If Windows refuses the change, it is switched off until the
  next start, said once in the console, and the voice carries on as normal.
  The radio log notes each time the game went down and came back up.

### The radio log

While a race (or any session) is running, the app writes down every call, next
to that session's lap log and with the same name:
`logs\<track>\20261216-210304-radio.jsonl` beside
`logs\<track>\20261216-210304.jsonl` (in the folder `--logs` names, next to
`RaceEngineer.exe` in the download). For each call it keeps when it was made
and the figures it was made from (gaps, tread, temperatures, place), why it
waited (no straight, a car close, a pack, a car alongside, the voice busy), and
for a must-hear warning that waited for a fight how long it waited and what
let it go ("10 s up in a fight", "no longer alongside"), when the quiet end of
the race began and each call it left unsaid ("the last laps: not needed now"), the words as said if
they changed, when the voice began and finished it (or cut or dropped it, and
why), and how old its figures were when you heard it. It holds the words said
and those figures, nothing else. Nothing is written while the app waits for a
game: the log ends when the game closes, when the session changes and when the
app stops. A session you leave before finishing a lap has a radio log but no
lap log. With the voice off the calls are still written down, as not said.
Each pit stop is written down too: the game's estimate of the stop at the pit
entry and each time it changed in the pit lane, where you were predicted to
come out at each point, and where you did come out.

To see the calls of a race, from the project folder:

```
python tools/radio_log.py logs\le-mans\20261216-210304-radio.jsonl --all
```

One line per call: the lap, when it was made, when it was said, the data age
(how old its figures were when the voice began it), how long it was held, what
became of it, and the words. Without `--all` it lists only the calls said with
figures more than 2 seconds old (`--late 5` for 5 seconds), and it always ends
with how many were said and dropped and why, then the pit stops ("rejoin
predicted at half a lap: P7 ... came out P8"), then each Ask Bernie: the
press, where the plan came from (`claude`, `calculated`, or `fallback` when
Claude did not answer in time), its figures, and whether it was locked or
lapsed. If a call sounded wrong or late,
send the radio log with the lap log of that race when you report it, and say
roughly when (the lap) it was.

## Choosing the engineer's voice

The calls are said by **Piper**, a natural-sounding British voice that runs on
your PC: no internet, no account. It is built into the downloaded app (the
`voice` folder). From source it needs one set-up command (see
[Running from source instead](#running-from-source-instead)).

**The default** is the Piper voice, speaker **p254** (a Surrey male), at speed
**0.85**, a little slower than the voice's own speed, so the calls are easy to
follow while driving.

### Picking the voice and speed

In the start window's **Voice** box, or on the Setup page's **Voice** panel
(`/setup`):

| Voice | What it is |
|---|---|
| Piper p254 · Surrey male | The default. |
| Piper p226 · Surrey male | Another Surrey male voice. |
| Piper p232 · Southern English male | |
| Piper p228 · Southern English female | |
| Windows voice | Windows' own voice, the one the app used before. |

**Speed**: 0.75 (slower), 0.85 (the default) or 1.0 (the voice's own speed) on
the Setup page; the start window has a slider from 0.6 to 1.3. The speed works
for the Windows voice too.

A choice takes effect at once, also in a race engineer that is already running
(the start window sends it there). Press **Test voice** to hear it ("Race
engineer voice check. Box this lap."): with the race engineer stopped, the
start window says it itself, waiting for the Piper voice to load first. The
choice is kept for the next start in `settings.json`, next to the `logs`
folder (next to `RaceEngineer.exe`; from source, in the folder you start it
from).

The Piper voices are only offered when the Piper voice is there. The panel
shows as soon as the app starts, also while it waits for a game. To fix the
voice for one start, use the options: `--voice-engine`,
`--voice-speaker` and `--voice-speed` (see [Options](#options)). An option
given when you start the app wins over the choice saved from the page.

### When the Windows voice says the calls instead

The Piper voice runs as a separate program next to the app. If it cannot say a
call, that call is said in the Windows voice instead, so **a box call is never
lost**. The Setup page's Voice panel then says why, for example "Using the Windows voice for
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
| "Fuel ratio 0.95." | "Fuel ratio nought point ninety-five." |
| "Fuel ratio 0.60." | "Fuel ratio nought point sixty." |
| "Rejoin P14." | "Rejoin P fourteen." |
| "Gap ahead 2.4 seconds." | "Gap ahead two point four seconds." |
| "Lap 1:49.3." | "Lap one forty-nine point three." |
| "Lap 1:05.2." | "Lap one oh five point two." |
| "Fastest sector 2, 31.42." | "Fastest sector two, thirty-one point four two." |
| "Fastest sector 3, 1 minute 2.35." | "Fastest sector three, one minute two point three five." |
| "#93" | "car ninety-three" |

Zero is "nought". After the point each figure is said on its own, a nought
among them too ("1.05" is "one point nought five"), but noughts at the end are
not said ("1.20" is "one point two", "8.0" is "eight"). A fuel ratio is the
one exception: in a line about the ratio it is said to both places, as the pit
menu shows it: "0.60" is "nought point sixty", "0.95" "nought point
ninety-five", "1.05" "one point nought five".

## How the plans work

This is the short version. [STRATEGY.md](STRATEGY.md) has every rule and number.

### Fuel and energy per lap, from your own laps

The app watches what you use on each clean lap: not the opening lap, not a lap
through the pits, not a lap under a full-course yellow (iRacing: see
[Yellow flags](#yellow-flags)). The figure it plans on
is the middle value of your last five clean laps, so one odd lap (a spin,
traffic) does not move it. Before your first clean lap it makes an early
estimate from the lap in progress, marked "provisional".

Laps left = what is in the car ÷ what you use a lap, for fuel and for energy.
The lower one limits you.

### Tyres

Wear per lap needs two clean laps on a set. A lap with a spin, contact or tyre
hit in it never counts (see
[After a spin, contact or tyre hit](#after-a-spin-contact-or-tyre-hit)). A tyre is taken as finished at 25%
tread (fixed). A tyre under 2% has failed. A punctured tyre changes the next stop
(see [Punctures](#punctures)). Otherwise the plans always change all four
tyres together. A stop takes new tyres when the set would go past 25% before the
next stop and a set is left; when, kept, any tyre would go below 45% before the
next stop or the finish, with 5 laps or more to it (a splash near the end keeps
them) and a set to spare (one not needed later to keep the race above 25%; no
stop is added for 45% alone); or when the plan is about tyres ("Stop for tyres",
"Fresh tyres early", an undercut), or when it changes the kind of tyre (see
[Weather, tyres and the crossover](#weather-tyres-and-the-crossover)). Wear is
measured separately for each condition (slicks or wets, dry or wet track), and
the plans use the rate for the conditions now.

### Punctures

Le Mans Ultimate only. The app reads each wheel's flat flag and tyre pressure
(the idea, and the 30 kPa line, come from CrewChief). A tyre is punctured when:

- the game marks it flat (at once);
- it reads under 30 kPa (about 4 psi), for 2 seconds; or
- it has lost 30 kPa more from its own highest since you left the pits than any
  other tyre has from theirs, and is the lowest of the four, for 2 seconds.

Tyres warming up all rise; a slow lap or rain cools all four together; a
lock-up heats one tyre a little and it falls back. None of these is a puncture.
Nothing is looked for in the pit lane or the garage, nor before you have left
the pits.

Bernie says it once, at once, before any other call: "Puncture, front left. Box
this lap.", with what the car takes when it is the box call ("Fuel, 25 litres.
Front Mediums. Keep Rears."). The next stop moves to this lap, with new tyres on
the punctured tyre's axle at least: "Front Mediums. Keep Rears." for the front
left, all four when tyres are down on both axles, and a stop this lap that
already changes them stays as it was. A plan you locked counts down to that
stop too, and in the pits "This stop" still shows the new tyres. The rest of
the race is planned from that stop. Main's headline says "Box this lap:
puncture, front left.", the tyre panel marks the wheel, and the Pit screen says
BOX THIS LAP. If you stay out, the next lap's box call is said as for any stop.
The puncture clears once the tyre is changed. iRacing gives no live tyre pressure or flat flag, so there
is no puncture call there.

### Lost wheel and bodywork

Le Mans Ultimate only. The game flags a wheel that has come off the car, and a
part of the car (the bodywork) that has come off it; the app reads both flags
(the idea comes from CrewChief). Either one is major damage, however few dents
the car shows.

Bernie says it once, at once, before any other call: "You've lost the front
left wheel. Box." or "Bodywork off: heavy damage. Box this lap." When the box
call for the lap is still to say, it is the same call, with what the car takes
and "Repair the damage." A puncture found at the same moment is named in it;
a puncture on the wheel that is off is not called as well. The next stop moves
to this lap with the repair in it, and the rest of the race is planned from
there. When the game gives no repair time, a lost part counts as at least 4
damage points of repair (about 44 seconds, or what your repaired stops in that
class took). Set the pit menu's DAMAGE item to repair: the app only reads the
game, it never sets the menu.

Main's headline says "Box this lap: front left wheel lost." (or "Box this lap:
bodywork off, heavy damage."), the tyre panel marks the wheel "WHEEL LOST", and
the stop box adds "Repair"; the Pit screen says BOX THIS LAP with what is off.
A plan you locked counts down to that stop too.

It is looked for only out on the track with you driving: never in the pit lane
or the garage, at the monitor, with the AI driving your car, or in a replay. A
part still off when you are back in the car is called then. It clears with the
repair in the pits. If you stay out, the next lap's box call is said as for any
stop. iRacing gives no such flag, so there is no call there.

### Damage: repair or carry on

Le Mans Ultimate only. The pit menu's DAMAGE item can be set to "Do Not
Repair", and repairing is not always worth it: one dent that costs a tenth of a
second a lap with 20 laps to go loses 2 seconds, against 30 seconds or more
stood still for the repair. So after damage the app measures what it costs.

- **The pace before the hit** is the middle one of your last clean laps with no
  damage on the car, on the tyres you are on (at least 2 laps, up to 5). A stop
  starts them again: new tyres and a full tank are another pace.
- **The cost** is the middle of the next 2 clean laps after the damage, less
  that pace (never below 0). The lap the damage came in never counts, nor a
  lap more than a quarter slower than your pace.
- **The advice**, in a race: the repair pays when the cost times the laps after
  the next stop is more than the repair's seconds (the game's figure, or about
  11 s a damage point, or what your repaired stops took). The laps before the
  stop are lost either way. Bernie says it once: "Damage costs 0.8 a lap. 20
  laps after the stop: repair at the stop." or "Damage costs 0.8 a lap. 8 laps
  after the stop: not worth repairing."
- **The plans follow it.** Not worth it: the next stop carries no repair, so
  its time and where you rejoin are without it, and its box calls end "No
  repair." Worth it: the repair stays on the stop and the calls end "Repair the
  damage." Set the pit menu's DAMAGE item to match: the app only reads the
  game, it never sets the menu. Once the menu reads "Do Not Repair" as advised,
  the time to stand in the box and where you come out leave the repair out
  too; if you set it to repair anyway, they count it.
- More damage starts the measuring again, and Bernie says the new advice once
  it is measured. The repair ends it.
- The Pit screen shows it on one line above the buttons: "Damage: measuring
  what it costs, 1 of 2 clean laps", then "Damage costs 0.8 s a lap · 8 laps
  after the stop: not worth repairing (repair 33 s)".

It is not measured when there were no clean laps before the damage on these
tyres, or when you stop before the 2 laps are done: then the plans repair the
car at the next stop, as before. A wheel or the bodywork off is always repaired
at once (see [Lost wheel and bodywork](#lost-wheel-and-bodywork)). Outside a
race the cost is measured and shown, with no advice. iRacing is not changed:
its required repair is made at any stop. Not yet seen live.

**The car's condition.** Le Mans Ultimate's Repair and Refuel screen gives
figures for the aero, and for the suspension and the brakes at each corner. The
app reads them every 10 seconds and the Pit screen shows them on the same line,
as the game gives them: "Car condition (the game's figures, scale not known):
aero 0 · suspension FL 0 FR 0 RL 0.3 RR 0 · brakes FL 0.91 ...". What the
numbers mean (which way is worse, and how far) has not been measured yet, so
they are never shown as a percentage or a verdict. Nothing is shown when the
game does not give them.

### The pit limiter

Le Mans Ultimate and iRacing. The app reads whether the pit limiter is on (the
idea comes from CrewChief). It never switches it for you: it only reminds you.

- "Limiter." at once, as you come into the pit lane with the limiter off. Not
  when you are put back in the garage or towed.
- "Limiter off." 2 seconds after the pit exit, if it is still on. Nothing if you
  switched it off in time. With iRacing it waits until you are past the
  approach to the pits, as at some tracks the pit exit runs straight into it.

Each is said at most once every 30 seconds. Nothing is said when you are not
driving the car yourself (Le Mans Ultimate at the monitor or with the AI
driving; iRacing out of the car), for a car without a limiter (with iRacing:
on an oval), or after the flag. While you are in the pit lane, the top bar on
Main shows **Limiter on** or **LIMITER OFF**. The demo race shows it too: the
simulated driver always uses the limiter, so nothing is said.

### Brake temperatures

Le Mans Ultimate only: iRacing gives no brake temperatures, so nothing is
shown or said there. The app reads each brake's temperature (the game gives
it in kelvin; the app shows it in C) and judges each lap whole, the way
CrewChief does it, against your class's lines:

| Class | Stone cold | Cooking |
|---|---|---|
| LMGT3, and any class the app does not know | under 150 C | from 1000 C |
| GTE, LMP2, LMP3, Hypercar | under 150 C | from 1200 C |

- **Cooking:** at or over the line for a second or more of the lap. One
  reading over it is not enough. Hot but under the line is not called.
- **Stone cold:** the brake never reached 150 C all lap, while you were above
  75 mph for 30 seconds or more of it. A slow lap is not called cold.

Only a lap seen from line to line, out of the pit lane all the way and driven
by you is judged: not the lap the app started on, not a lap through the pits,
not at the monitor, not one the AI drove for you. Bernie says it at the line: "Front brakes very hot, peak
1050, 1080." or "All four brakes cold, peak 120 to 135." From the third lap of
the session (two laps done), once a lap at most, and not again for the same
brakes in the same state until all are back in the window. It waits for a
quiet moment like the other information calls, and `--tyre-calls off` stops
it. Main's tyre panel shows the four brakes now; the demo race shows made-up
ones, always in the window, so nothing is said.

### Replays and the monitor (Le Mans Ultimate)

The app takes figures only from laps you drive yourself, live (the idea
comes from CrewChief). It only reads the game: it never drives the car or
sets the pit menu.

- **Watching a replay** (the start, say): the app pauses. Main and the Pit
  screen say "Replay playing. Paused until you are back in the live
  session." Nothing from the replay is counted, logged, learnt or said: no
  fuel, tyre wear, lap times, practice data run figures, car book figures or
  map points. When you leave the replay, the same session goes on, and a
  practice data run carries on with it.
- **At the monitor or in the garage screen**: no lap counts for fuel, energy,
  tyre wear, lap times, sectors, the practice data run or the map, and Bernie
  makes no driving calls (no lap times, gaps, traffic, "Clear.", box
  countdown or tyre calls). What you need in the garage before you go out
  goes on as before: the practice data run's lines and the race brief are
  said, the pit menu is read, the repeat key answers, and the race plan and
  the brief are worked out.
- **The AI driving your car**: its laps are not counted as yours (no fuel,
  wear or pace figure, nothing on the map). Nothing is said about it.

Not yet seen live: what the game gives in a replay and at the monitor.

In iRacing, a replay you open mid-session is the same short wait. Watching
the race live from outside the car, or a team-mate driving your car, is
handled like the monitor, with no call in the pits either, and Main says why
beside the flag ("Replay playing", "Team-mate driving"): see
[iRacing notes](#iracing-notes).

### Race length

A timed race ends when the leader first crosses the line after the clock runs
out; you finish the next time you cross the line. So the app forecasts where the
leader will be, not just you. Close to a lap boundary it holds the higher count:
a lap of fuel too many costs a little; a lap too few ends your race. A lap limit
works the same way.

### Stopped or slow car ahead

A car stopped just over a crest or round a blind corner is the biggest danger
on the track, so Bernie warns you as you come up to one. She says it once,
about 8 seconds before you reach the car (never more than 400 m ahead on the
road, never once it is closer than 40 m and you can see it):

- "Stopped car ahead, on the left." The car has stopped (under 6 mph).
- "Slow car ahead, off track on the right." The car is crawling: under 55%
  of the speed you normally do at that spot, and at least 31 mph under it.
  That speed is your own car's at that point of the lap, learnt from your
  laps (your lap profile until then), never your speed now. So a car braking
  for a hairpin is not called while you are still flat out on the straight
  behind it. Until you have driven a lap, no car is called slow; a stopped
  car still is.
- Where the car is: "on the left", "on the right", "in the middle", or
  "off track on the left". Le Mans Ultimate gives the side and whether the
  car is off the track. iRacing says only whether it is off the track, so
  there it is "Stopped car ahead, off track." or "Stopped car ahead.".
- Several cars at once are one call: "Stopped cars ahead, on the left."

A car said slow that then stops is said again at once: "Stopped car ahead,
...". Otherwise the same car is not said again within 30 seconds. A car
stopped on the track is said again each time you come round to it; one
parked off the track is said once only.

Nothing is said for a car in the pit lane or its garage, or a car out of the
race. A car on its way into the pits (it has asked for a stop, or is on the
pit approach) or just out of the pit lane (getting up to speed) is never
called slow, only stopped. Nothing with you in the pit lane, at the monitor or with the AI driving, or
below 31 mph yourself; nothing on the grid, on the formation lap, in the
first seconds of a race, or when most of the field is slow at once; nothing
in iRacing's Lone Qualify (you are alone on the track); and nothing after the
flag. Le Mans Ultimate has no safety car and no working full-course yellow.
Under iRacing's caution only a stopped car is said, never a slow one. The call
is said before any other and dropped rather than said late. The app only reads
the game for it. **Not yet seen live:** the call, and the side in Le Mans
Ultimate.

### Yellow flags

The two games are not alike here, and the app treats them differently.

- **Le Mans Ultimate has no safety car and no working full-course yellow.** It
  has local yellow flags only, sector by sector, and they do not slow the
  field: away from the incident every car is still racing. So in Le Mans
  Ultimate a yellow never makes a stop cheap. The plans, the undercut and the
  cover carry on as under green, your laps still count, and the engineer keeps
  talking. The flag chip names the yellow sectors, "Yellow: sector 2" or
  "Yellow: sectors 1, 2, 3", and never says "Full course yellow". (Up to 0.7.1
  a yellow in all three sectors at once was taken for a full-course yellow:
  stops were called cheap and the undercut was switched off with the field at
  racing speed.)
- **iRacing has a pace car and real full-course cautions.** While one is out
  the chip says "Full course yellow", a stop made this lap costs 45% of its
  usual time ("Pit now" says so), no undercut or cover is offered (every car's
  stop is cheap), the laps do not count for fuel, wear or pace, sector times
  do not count as bests, and the faster-cars calls and the engineer's radio
  are quiet.
- **iRacing closes the pits as a caution comes out**, until the field is
  behind the pace car, and a stop then is penalised. While they are closed
  the chip turns red, "Full course yellow · Pits closed", the big call that
  would say box this lap or box now on Main and the Pit screen reads **PITS
  CLOSED** ("Stop when they open."), and so does the strategy headline
  that says box ("Pits closed. Stop when they open."), no stop is cheap (the plans are worked
  out as under green), and Bernie never says "box": the box calls, the
  countdown, the plans read out, the pit window and where you would rejoin
  wait for the pits to open,
  and are said then if still true. A puncture, a failed tyre, a lost wheel or
  a new penalty is still said, with "Pits closed." in place of the box words
  ("Puncture, front left. Pits closed."). Only an emergency, fuel or energy
  that will not last until the pits can open again (one lap past the next pit
  entry), gets "Pits closed. Fuel won't last: box as soon as they open." When
  they open, "Pits open." once (when something was waiting), then the box call
  that is due; from then a stop under the caution is cheap as above. Ask
  Bernie's answer and the repeat key say "Pits closed. Stop when they open."
  in place of "Box this lap". The idea comes from CrewChief. **Not yet seen
  live.**
- **The demo race** has local yellows only, like Le Mans Ultimate.
- **Bernie says a yellow ahead** in Le Mans Ultimate and the demo race (the
  idea comes from CrewChief). When the sector you are in, or the next one,
  goes yellow, she says it once: "Yellow in sector two." Two sectors at once
  are one call, "Yellow in sectors two and three."; every sector lit at once
  is "Yellow in all three sectors." (never "full course yellow": there is
  none). A sector behind you is not said until you come up to it. A yellow
  still out when you come round again is said once more on that lap, so at
  most once a lap for each sector. Nothing is said when it clears. Nothing in
  the pit lane, at the monitor or with the AI driving, in the first seconds
  of a race, or after the flag; a yellow your own spin lit is not said to
  you. It is news only: it never brings a box call and never moves a stop.
  iRacing gets no such call from its flags (it gives no place for a local
  yellow; it has the pace car and the caution calls).
- **Bernie says a car off the track ahead** in iRacing, as its yellow ahead
  (the idea comes from CrewChief): a car off the track and crawling (under 37
  mph for a second) as it comes within 1000 m ahead on the road is "Yellow in
  sector two, car off the track." ("two cars off the track." for two). Nearer
  than 400 m the stopped or slow car call says it instead. A car running wide
  at speed is nothing, and a car parked off the track is said once. Again only
  after the car has been back on the track for 5 seconds and goes off again,
  and never within a minute. Never on an oval, under a caution, in Lone
  Qualify, in the pit lane, at the start, with you not driving, or for a car
  in the pits, on its way in or just out. News only, like the sector call.
  **Not yet seen live.**
- **In every game**, beyond that call, a local yellow matters in small ways only: its sector is
  lit amber on the map, a lap through it is not used to measure the pit lane,
  and its sector times are left out when the wet and dry tyres are compared.

Wherever this manual says "under a full-course yellow", it means iRacing's.
The optional Claude link and Ask Bernie are told the same: in Le Mans Ultimate
they never plan for a yellow, and a line of Claude's that does is not shown or
said. That goes for any yellow, a safety car, a pace car, a caution, a slow
zone or Code 60. If the plan Claude picked rests on one (its headline, or its
reason for that plan), the whole answer is set aside and the app's own
calculated pick is shown instead, so "Box this lap" is never on the screen or
in your ear for a yellow that makes nothing cheap. A yellow coming out there
does not make the app ask Claude again either.

If a league runs its own full-course yellow by hand in Le Mans Ultimate, the
app cannot know: it carries on as under green. Lock the plan you want.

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

Each stop's time is an estimate: the pit lane, plus the time standing for fuel
and energy (whichever takes longer) and 18 s for four tyres. With Le Mans
Ultimate the app uses the game's own refuelling and tyre times.

- **The pit lane** is measured from your own stops at each track, in your
  class: the in-lap and the out-lap against ordinary laps either side, less the
  time stood still. It is kept with the track map (`tracks` folder), so the
  next race there starts with it. Until then it is 32 s, "assumed". A stop is
  not measured when its in-lap or out-lap had a full-course yellow, a hit, a
  spin or an off, or a yellow where you were, nor when the app first saw the
  car already standing in its box. Until two stops agree it says
  "measured from one stop"; once two agree, a stop more than 4 s away from them
  (traffic on the out-lap, say) is not kept.
- **The time stood still at the next stop**, from a lap before it, is Le Mans
  Ultimate's own estimate for the pit menu as you have set it, with the repair.
  The game's total is refuel + tyres + repair; the repair comes from its
  estimate, or from the pit menu's DAMAGE text ("Repair Body (30s)"). When the
  game's estimate holds no repair, the app adds it, to the plans, the
  stop, where you rejoin and the undercut and cover sums: at Barcelona on 16
  December 2026 the estimate the app read at the pit entry was 18.2 s with no
  repair in it, and the car stood 51.0 s with the repair. A total that already
  holds the repair is not given it twice: with no repair seconds from the game,
  a total a second or more above its refuel and tyre parts, with dents on the
  car, is taken to hold that much repair. The estimate is read
  again all the time, in the pit lane and in the box too, so a repair or tyres
  you choose in the box change the figures at once. From the pit entry the time
  to stand is held: a figure that counts down while the crew works (iRacing's
  repair still to do) is not taken as a shorter stop, and the repair stays
  counted once the dents are gone.
- **When the game says the repair is 0 but the car has dents**, the 0 is not
  trusted (in the Barcelona race of 16 December 2026 it said 0 with 3 dents,
  and the stop stood about 33 seconds longer). The app counts the dents: about
  11 seconds each, or what your own repaired stops in that class have shown
  (about 10.9 seconds each in that race). The screens say "about" for it.
  iRacing's figures are used as they are.

**The recommended plan** is the cheapest on estimate, with some sense added:
plans within 10 s count as a tie and the one that stops latest wins; "Pit now"
is not recommended while waiting a lap costs next to nothing; a plan that runs
tyres until they fail is not recommended if another avoids it. When the lap
times call a change of tyres now, the stop this lap is renamed **Box for wets**
(or **Box for Mediums**, by your car's dry compound, or inters); it is the calculated pick, and with nothing locked the
pit screen and the voice follow it.

### After a spin, contact or tyre hit

**New in 0.6.0.**

A spin or a crash can take a lump of tread off one tyre more than the others,
and can damage the car. The app watches your own car for this. It shows what
the hit took, adds the repair to the next stop, works the plans out again, and
asks Claude to re-check them.

**What it sees (Le Mans Ultimate).** A tyre losing 2% or more beyond its usual
wear, with most of that loss inside about 5 seconds, or the game's damage level
going up. A lock-up that flat-spots a tyre by a percent or so is ordinary
racing and counts for nothing. A tyre that simply wears fast (wets on a drying
track) does not count either: the loss has to come at once. Nothing counts in
the pit lane, before the start, under a full-course yellow (iRacing), or when
new tyres go on.

**What kind.** "Spin" when the car was nearly stopped on track (below about 15
mph) during the hit or in the 10 seconds before it. Else "Contact" when the
damage went up. Else "Tyre hit".

**Body damage with nothing hit (Le Mans Ultimate).** The game keeps a record of
your car's last impact. When the damage goes up and that record shows no
impact, of any size, in the 5 seconds before it or since, and no tyre lost 1%
of tread, the app does not call it contact. The engineer says "Body damage, 1 point. Repair
adds about 12 seconds.", the main screen "Body damage on lap 9: no tread lost",
the pit screen "BODY DAMAGE", and the review page notes "no contact seen,
damage +1". Everything else is the same: the repair goes onto the next stop,
the plans are worked out again and Claude is asked to re-check them. For one
point of it on a car with no damage before, the pit screen's amber line goes
after a minute and does not wait for the repair; on a car already damaged it
stays until the repair. A dent that comes with tread lost is still called contact, and
a spin is still a spin. This came from Barcelona on 18 December 2026: the
damage went from 0 to 1 just after a pit stop, with nothing touched, and the
app said "Contact." and kept its amber CONTACT line up for the stint.

**When it is ready.** The app waits for things to settle: until the tread loss
has stopped growing faster than ordinary wear for about 8 seconds, and nothing
else has changed. So a spin across a gravel trap is one hit, not three. It is
always settled about 40 seconds after it began, or at the line once it has
been going 8 seconds. Until then the screens say "still measuring" (main
screen) or "measuring" (pit screen). Then the engineer's incident call is
said (see [The engineer's radio](#the-engineers-radio)).

**What changes.**

- **The wear rate.** The lap with the hit never counts towards the wear rate.
  After a hit that took 2% or more off a tyre, the rate is measured again from
  the laps after it, because a damaged or flat-spotted tyre can wear faster.
  After one lap it takes the higher of the rate before and that lap; from two
  laps, those laps alone. The Tyres header says "re-measuring since the hit"
  until every tyre has those 2 laps. New tyres end it.
- **New sets in the plans** wear at the rate from before the hit (the fastest
  tyre's), not at the raised rate of the hit tyre. Only when the pit menu is
  set not to repair, so the car stays damaged on the new set, do they use the
  raised rate.
- **Uneven wear.** The most worn tyre decides how long the set lasts, as
  always.
- **The repair** is added to the next stop's time in every plan ("repair +25
  s" on the card, already in "about N s"). Later stops are as usual. The repair
  time is the game's own figure when it gives one (with Le Mans Ultimate, only
  above 0; the pit menu's "Repair Body (30s)" counts). When the game gives a
  damage level but no time, or 0 with dents on the car, the app reckons about 11
  seconds a damage point (or what your repaired stops have shown), and says
  "about". In iRacing, when the pit menu is set not to repair, nothing is
  added, and the Tyres panel says "the pit menu is set not to repair the
  damage". **In Le Mans Ultimate the dents are still counted when the menu
  reads "Do Not Repair"**: in the one race seen with damage the app read no
  repair at the pit entry and the stop then stood 33 s longer, and the app
  cannot yet tell a menu you set not to repair from one it read wrongly. So with
  dents on the car every plan, the stop time, where you rejoin and the undercut
  and cover sums include the repair (about 11 s a dent, or what your repaired
  stops took), and the Tyres panel says "repair adds about 33 s".
- **Repair or carry on** (Le Mans Ultimate, in a race): once the 2 clean laps
  after the damage are measured, the plans keep the repair only when it pays
  back over the laps after the next stop, and Bernie says which (see
  [Damage: repair or carry on](#damage-repair-or-carry-on)).
- **How long it shows.** The hit stays on screen while you are on the same
  tyres and, if it did damage, until the repair is made.
- **The lap log** keeps the hit on its lap (see [The review page](#the-review-page)).

**Claude re-checks at once.** With the Claude link, after a hit that changes
what the plans rest on (2% or more off a tyre, more damage, a repair of 1
second or more, or a spin or contact), the app asks Claude to re-check the
plans straight away: about 5 seconds after its last question at most, instead
of the usual 20. It asks even if the plans look the same, and waits if Claude
is still answering an earlier question. If the plans move while Claude is
re-checking, it asks once more. It asks only with two or more plans to choose
between, and not once you have finished; a re-check still waiting when the
session ends is dropped. A few incident points and nothing else do not count.
The screens say "Claude is re-checking the plans…", then "Re-checked after the
spin", and the voice says "Plans re-checked after the spin. Plan B
recommended." Without the Claude link nothing is asked: the calculated plans
still update, and the screens say "plans re-estimated". If the re-check fails,
the app goes back to asking every 20 seconds as usual.

**On iRacing.** iRacing measures the tread only in the pit stall, so the app
cannot see tyre loss on track. There a hit comes only from iRacing's incident
points and the car's speed (the repair time iRacing gives goes on the next stop):

- 2 or more incident points within about 3 seconds is a hit; 4 or more within
  3 seconds is contact. Two separate 1x off-tracks are not a hit.
- 1 point with the car stopped on track within 5 seconds of it is a spin.
- The screens say "tyre wear is measured at the stop", and the voice says
  "Incident. Tyre wear is measured at the stop." ("Spin." or "Contact." when it
  was one). No tyre loss is claimed, and the wear rate is not re-measured.
- A hit with a repair stops showing once iRacing says the repair left is 0, or
  once the car has been in the pits since and iRacing gives no repair time.

**What this cannot do yet.**

- Le Mans Ultimate's damage level **was seen live** at Barcelona on 16
  December 2026 (LMGT3): it went 0 to 1 in a spin on lap 1, 1 to 2 and 2 to 3
  in contact on laps 3 and 6, and the stop on lap 15 repaired it (51.0 s stood
  still). The stop estimate the app read at the pit entry there was 18.2 s and
  held no repair (whether the menu was set to repair at that moment is not
  known; the driver's screen showed 48.2 s with the repair), so the app adds the
  repair itself whenever the estimate holds none. The repair time in the game's pit-stop estimate and
  the pit menu's DAMAGE item, as the app reads them with damage on the car, are
  still tested on made-up readings only. Whether "spin" and "contact" were the
  right words for what happened in that race is not known.
- The 11 seconds a damage point is the app's figure until your repaired stops
  show better, used only when the game gives no repair time above 0. That is
  why it says "about".
- "Body damage" rests on the game's record of the last impact. How big a real
  hit reads there has not been measured in the game, so the app does not look
  at the size: any impact in the 5 seconds before the damage went up, or
  since, makes it contact. Damage that came by itself within 5 seconds of a
  kerb strike could still be called contact.
- iRacing cannot show tyre loss on track (see above). Its incident-point rules
  are tested only on made-up readings.
- The demo race's spin (`--demo-spin`) is a model, not a real car.

### The pit-stop log

Each stop you make is timed and kept: the time in the pit lane and stood still,
the fuel and energy added, the tyres changed, a driver change, a penalty
served, and in Le Mans Ultimate contact in the pit lane and damage repaired
(from the game's last-impact time and body damage: a repair was seen live at
Barcelona on 16 December 2026; contact in the pit lane has not been seen live).
When the game's estimate at the pit entry held no repair and the app added
its own, the review page says so, by how the pit menu's DAMAGE item read at the
pit entry: set to repair, "the pit menu's estimate (18 s) left out the repair
(30 s)"; set to "Do Not Repair" (the repair chosen in the box), "repair chosen
in the box (30 s)"; not read, "the pit menu's estimate (18 s) held no repair
(30 s)". Either way the time stood is weighed against the estimate with the
repair. The
main page shows the last stop under the strategy headline, for example "Last
stop, lap 30: 58.2 s in the pit lane, 36.0 s stood still (planned 71 s for the
whole stop), 47.9 L, energy +96%, tyres all four." The review page lists every
stop of a race and why a slow one was slow. A stop the app did not see from
its pit entry (it was started, or a saved race resumed, with the car standing
in its box) is kept too, but its times run only from when the car was first
seen, and nothing is learnt from it: not the pit lane, not what a repair
takes. The line then reads "Last stop, lap 9, seen only from part-way through:
61.0 s in the pit lane and 48.0 s stood still from then", with no planned time
beside it, and the review page notes "seen only from part-way through: its
times run from then".

### Penalties

When the game gives you a penalty, the engineer says so at once, with the kind
and the reason when the game gives them: "Drive-through penalty for speeding.
Box this lap to serve it." It reminds you each lap ("Drive-through. Box this
lap.") until it is served, then says "Penalty served." The pit screen's big
call turns red: **BOX: DRIVE-THROUGH**, with the reason and how many laps ago it
came; the main page shows it at the top of the strategy. Every penalty is kept
in the lap log (given on which lap, still to serve, served).

- **Le Mans Ultimate:** the count comes from the game's shared memory. The kind
  and reason come from the game's results lines, matched to your car by its
  number in the game, never by name. Those lines have been seen in the game's
  results file but not yet read live: if they do not come through, the call is
  just "Penalty. Box this lap to serve it."
- **iRacing:** a black flag shown to your car. iRacing's telemetry does not say
  whether it is a drive-through or a stop-and-go, so the call is "Black flag.
  Box this lap to serve it."
- **iRacing's furled black flag is not a penalty.** iRacing shows a furled
  black flag as the warning for a cut or a blocking move: slow down or give
  the place back, no stop. Bernie says "Slow down. Give the place back or lose
  the time." once (after it has been out 2.5 s), and "Slow-down cleared." once
  it has gone. She never says "box" for it and it is not logged as a
  penalty. In qualifying a furled flag is neither (the idea, and the way the
  flag is read, come from CrewChief). **Not yet seen live.**
- **iRacing's pits closed under a caution:** a penalty given then is said as
  "Black flag. Pits closed: serve it when they open.", and the reminders wait
  for the pits to open (see [Yellow flags](#yellow-flags)).
- The engineer tells you to box this lap, as soon as possible. Check the race's
  rules for how many laps you have to serve it.

### Track limits

Le Mans Ultimate counts track limits points in a race: each time you go off the
track too far you get points, and too many give you a drive-through (as the
game's own settings describe it, a big cut can give one at once, and going well
over, a stop-and-go). The app reads your count from the game and shows it as
**Track limits 2.5 / 4**: 2.5 points so far, the penalty at 4. **Not yet seen
live:** the game publishes these figures in its shared memory, but they have
not been checked in a real session yet, nor whether the penalty comes on
reaching the figure or only past it (see [Known limits](#known-limits)).

- **Where:** a fourth gauge on the pit screen, beside fuel, energy and tyres,
  and in the main page's top bar (the flag and figure only), each with a
  black-and-white flag.
- **Colours:** grey normally; amber from one point before the penalty; red at
  the last step before it (and at the penalty). The game can count in parts of
  a point (2.5): then amber comes at 3 of 4 and red at 3.5. When it counts
  whole points, one point before the penalty is already the last step, so amber
  comes at two points before it (2 of 4) and red at 3 of 4.
- **The call:** when your points go up, "Track limits, 3 of 4."; with one
  point or less left, "Track limits, 3 of 4. Next one is a penalty." It is said
  once, only when the count goes up (not the count it finds when the app
  starts, and not when it goes down), at the information calls' level and with
  the figures of the moment it is said. When the count reaches the penalty
  nothing is said about the points: the penalty call says it (for example
  "Drive-through penalty.", with whatever reason the game gives). If the
  figures drop out for a moment, the count from before the gap still counts,
  so the next rise after it is still said. Switch it off with **Track limits points going
  up (Le Mans Ultimate)** in the start window's **Engineer calls** box, or
  `--limits-calls off`.
- **The key:** **Shift+8** ("Track limits now") says the count at once:
  "Track limits, 2.5 of 4." ("Track limits not known." when the game does not
  say, "No data yet." with no fresh data from the game).
- **Not known:** iRacing gives no track limits count, and nor does the demo
  race, so nothing is shown or said there. When the game sends zeros or figures
  that make no sense (for example a session with track limits off), it is not
  known either.

### The pit window

The **pit window** is the laps you can make your next stop on without adding a
stop: from the earliest lap where the rest of the race still fits in the same
number of stops (stop sooner and you need one more), to the latest lap the fuel
or energy allows (Plan A's stop). For example, with a tank that lasts 9 laps and
40 laps to go, the first window is lap 4 to 9.

- The main page shows it on Plan A: "Pit window: lap 25–33 (earlier needs
  another stop)", then "Pit window open: box by lap 33".
- The pit screen adds it under the big call: "window lap 25–33", then "window
  open, box by lap 33".
- In a race the voice says when it opens: "Pit window open. Box between lap 25
  and 33." It is in the plans read-out too. Once before each stop;
  `--plan-calls off` stops both.
- The pit screen and the "window open" call leave it out when the stop they
  follow (the locked plan's, else the recommended one's) is outside it: a plan
  that saves fuel to make one stop fewer stops later than the window.

There is no window when no stop is needed. In a team race the latest lap also
respects the longest stint a driver may do. It counts fuel and energy (and the
stint limit) only; in iRacing a full-course yellow can still make an
earlier stop worth it.

### Locking a plan

Tap a plan card on the main screen, or a "Lock" button on the pit screen. The
locked plan is worked out again on every update from your live numbers, and the
pit screen and voice count down to its stop. If you can no longer reach the
planned lap, it warns you and moves the stop earlier. If you miss the stop, it
says so and moves it to this lap. After the stop, the rest of the race is
planned as full stints. With nothing locked, the screens and the voice follow
the recommended plan, which can change.

**Lock a plan in a race.** It keeps the countdown steady.

### Keys and a Stream Deck while driving

While driving you can lock a plan, and ask for a report, without touching the
screen. These are the **suggested keys**, which a new install starts with:

| Key | What it does | What you hear |
|---|---|---|
| **Shift+[** | Locks Plan A | "Plan A locked. Box lap 32." |
| **Shift+-** | Locks Plan B | "Plan B locked. Box lap 30." |
| **Shift+B** | Locks Plan C | "Plan C locked. Box lap 35." |
| **Shift+'** | Locks the undercut, when one is on offer | "Undercut locked. Box lap 18." |
| **Ctrl+[** | Locks the cover, when one is on offer | "Cover locked. Box lap 19." |
| **Alt+'** | Unlocks the plan | "Plan unlocked." |
| **`Shift+\`** | Reads the plans out, and which is locked | "Plan A is locked. Plan A, run long: ..." |
| **`Ctrl+\`** | Says the last call again. While a stop is 5 laps away or less, while you are in the pits for it, and in a practice data run's garage phase, it says the stop's instructions instead; in a data run's first stint, until the countdown, the out-lap check ("The car reads virtual energy 100 percent. ...") and then the ratio line once it is said ("This car needs fuel ratio 0.82. You are on 0.60: ...") | The last call, as it was said. Near a stop: "Box in 3 laps. Energy to 100 percent, 33 laps. Fuel ratio 0.88. 88 litres. All New Mediums." In the garage of a data run: the set-up line ("Practice data run, 60 minutes. Virtual energy 50 percent, ..."), or after going back to the garage by the menu, "That was the garage, not a pit stop. Set virtual energy 50 percent. Fuel ratio 0.99. You should see 50 litres." |
| **`Alt+\`** | Voice on or off | "Voice on." or "Voice off." |
| **Alt+8** | Tyre report | "Tyre report. Tread: fronts 72 and 70, rears 80 and 78 percent. ..." |
| **Ctrl+'** | Track and air temperatures | "Track 24 degrees. Air 18. ..." |
| **Shift+G** | Gaps now: the gaps to the cars one place ahead and behind in your class, as they are at that moment, to a tenth even under a second | "Gap ahead 0.8 seconds, car 7. Gap behind 2.3 seconds." In the lead: "Leading. Gap behind 2.3." Last: "Gap ahead 1.4 seconds, car 7. Nobody behind." A lap or more apart: "Car 7, a lap ahead." With more than one class, the cars of your class ("Leading in class."). In practice, qualifying and warm-up the gaps are the differences in best laps, in the pits too: "Gap ahead 0.4 seconds on best lap, car 7. Gap behind 1.2 seconds on best lap." |
| **Shift+D** | Pace: your last lap, the average of your last five clean laps, your best lap this session, and in a race your pace this stint against the car one place ahead in your class and your race pace against the fastest in your class | "Last lap 1:49.3. Last five average 1:49.8. Best 1:48.9. Car #12 ahead is 3 tenths a lap quicker this stint. Class pace: you're 0.3 off the fastest." A new best (from your second clean lap): "Last lap 1:48.5, best lap." With three clean laps: "Last three average". A lap that does not count: "Last lap 2:15.0, through the pits." or ", invalid". Before your first lap: "No lap time yet." |
| **Shift+X** | Sector times: your last lap's three sectors against your best of each over your clean laps this session, and the ideal lap (those bests added up) | "Last lap sector 1 31.4, 2 tenths off best. Sector 2 38.1, best. Sector 3 39.8, 1 tenth off. Ideal lap 1:48.7." Under a tenth off: "4 hundredths off". When your last lap did not count (a pit lap), the lap before, by number: "Lap 37 sector 1 ...". Never an older lap: "No clean lap since lap 36." When the game gives no sector times: "Sector times not known." (for that lap only: "Sector times not known for the last lap."). |
| **Shift+U** | Consistency: how far apart your last five clean laps were, fastest to slowest, and the sector that varies most | "Last five laps within 4 tenths. Sector 2 varies most, 3 tenths." With fewer than three clean laps: "Not enough clean laps yet." A sector can vary more than the whole lap when you make the time up in another sector. |
| **`` ` ``** (backtick, on its own) | Ask Bernie: one plan for boxing next lap; press again within 15 seconds of it being said to lock it (see [Ask Bernie](#ask-bernie)) | "We are checking." then "Box next lap. Fuel, 42 litres. All New Mediums. Stop about 58 seconds. Rejoin P7: #12 2 seconds ahead, #33 1 second behind. One more stop, lap 40. 8 seconds quicker than plan B. Press lock within 15 seconds to keep this plan." |
| **Shift+8** | Track limits now (Le Mans Ultimate): your track limits points and where the penalty comes | "Track limits, 2.5 of 4." With one point or less left: "Track limits, 3 of 4. Next one is a penalty." At the penalty: "Track limits, 4 of 4. Penalty reached." When the game does not say (iRacing, the demo race, track limits off): "Track limits not known." Not yet seen live. |

If the plan a plan key locks is not on offer it says "No Plan C right now",
and before the first plans "No plans yet". Pressing the key of the plan already
locked says so and changes nothing.

**Why these keys.** They were tested on the sim PC in Le Mans Ultimate, in
Windows and with the overlays, and matched on a Stream Deck (December 2026).
Le Mans Ultimate ignores Shift, Ctrl and Alt: it hears Shift+P as P, so the
keys it uses are taken whatever you hold with them. Its keyboard controls have
A (throttle), C (the cameras), `]` (the mouse cursor), the comma and full stop
(steering in the default map; the comma changed the field of view in testing),
`/` (launch control), Z, R, Y, F and I, the figures 1 to 4 and 6, F1 to F9,
Tab, Enter and Backspace, among others; P (pit request), S (the starter) and K
come from the driver's testing rather than the default map. So Shift+A,
Shift+C or Shift+P would also do those in the game, and no suggested key is on
any of them.

- **Press the left Shift and the left Ctrl.** In Le Mans Ultimate the right
  Shift and the right Ctrl turn the pages of the on-screen display (MFD), so
  with them the page turns as well.
- **Your keyboard layout.** The punctuation keys are named as on a US
  keyboard. The app looks each character up on the layout in use, so on
  another layout `[`, `-`, `'` or `\` can be a different key, one the game may
  use: check them. A suggested key your layout cannot type (on a German
  keyboard `[` needs AltGr) is left without a key; set another.
- **A UK keyboard set to a US layout in Windows.** The keys are where the US
  layout puts them, not where the key caps say: the `'` keys (Shift+', Alt+',
  Ctrl+') are on the key printed **@ '**, and the `\` keys (Shift+\, Ctrl+\,
  Alt+\) are on the key printed **# ~**, left of Enter, not on the **\ |** key
  next to the left Shift. The backtick key (`` ` ``, Ask Bernie's key) is the
  top-left key under Esc.
- **iRacing.** The suggested keys were chosen for Le Mans Ultimate and have not
  been tried in iRacing. iRacing's published keyboard template
  (iracing.com/keyboard-shortcuts) has Shift+[ as "increase driving view", so
  there Shift+[ (Plan A) moves the in-car view as well: give Plan A another
  key in iRacing. Unlike Le Mans Ultimate, iRacing treats Shift with a key as
  its own binding (Shift+R is not R). On that template `[` alone is the field
  of view and `-` alone is brake bias; Ctrl+[ (the cover) and Shift+- (Plan B)
  are not on it, but they are one modifier away from those keys. Shift+B,
  Shift+G, Shift+D, Shift+X, Shift+U, Alt+8, Shift+8 and the `'` and `\` keys
  with Shift, Ctrl or Alt are not on the template at all. iRacing's own chat
  macros sit on the figures without a modifier (a driver can have 8 set to
  send a chat message): Alt+8 and Shift+8 should not set them off, but that is
  not yet tried in iRacing. Your own iRacing
  bindings can differ from the template, so look in iRacing's Options >
  Controls before a race and change any key that clashes.
- **Your own keys are kept.** If you have saved keys in the start window, the
  app keeps them. If you never saved keys (the download, or never changed
  them in the start window), Plan A, B and C move from Shift+A, B and C to
  Shift+[, Shift+- and Shift+B: re-record your Stream Deck **Hotkey** buttons,
  or keep the old keys by adding
  `{"keys": {"bind": {"plan_a": "Shift+A", "plan_b": "Shift+B", "plan_c": "Shift+C"}}}`
  to `settings.json`. The **Suggested keys** button in the start window's **Keys and
  Stream Deck** box fills every key box with the suggested keys; they are
  saved when you press **Start** or close the window, as any change is. A
  suggested key you have already set for something else stays yours, and that
  action has no key until you choose one.
- **The keys still reach the game.** The app only watches them; it never takes
  them. If the game uses a key for something, both happen, so choose other
  keys if that is a problem.
- **The gaps key (Shift+G)** is said at once, ahead of the lap, tyre and gap
  calls, but never ahead of a box or rejoin call (it waits for one being said).
  It is dropped rather than said with old figures, and with no fresh data from
  the game it says "No data yet.". In the pit lane it says where you come out
  instead ("In the pits. Out P6."), since the race order means little there.
  It goes in the radio log with the figures it was worked out from. Its Stream
  Deck icon is `streamdeck/png/gaps.png`.
- **The track limits key (Shift+8)** works like the gaps key: said at once
  from the figures of that moment, dropped rather than said late, "No data
  yet." with no fresh data from the game, in the radio log with the figures.
  Why Shift+8: Le Mans Ultimate does not use the 8 key in its active or default
  keyboard maps (it has 1 to 4 and 6), and it ignores Shift, so Shift+8 does
  nothing in the game; a figure is the same key on every keyboard layout,
  unlike the punctuation keys; Shift+8 is not on iRacing's published keyboard
  template, nor a Windows, Steam, Discord or AMD key; and every key that is
  free in both games without a modifier (`'` and `\` with Shift, Ctrl or Alt)
  is already taken. It sits next to the tyre report's Alt+8. It has not yet
  been pressed in a game. Its Stream Deck icon is `streamdeck/png/limits.png`.
- **The pace, sector and consistency keys (Shift+D, Shift+X, Shift+U)** work
  like the gaps key: worked out the moment you press, said at once, dropped
  rather than said late, "No data yet." with no fresh data from the game, and
  in the radio log with the figures they were worked out from. They count clean
  laps only: not an in-lap or out-lap, not a lap under a full-course yellow
  (iRacing), not
  the opening lap, and not a lap Le Mans Ultimate called invalid or did not
  count (track limits, a cut).
  In iRacing the game gives no flag for a lap that does not count: a lap on
  which you leave the track (iRacing's own track surface reading) or pick up a
  1x (its incident point for four wheels off; not on the out-lap or before the
  green) is taken as invalid, but a cut that stays on the track with no 1x
  counts, and the lap times are the
  app's own timing to the line, which can be a few hundredths off iRacing's own figures. The sector
  bests and the ideal lap are those of your clean laps, so they can differ from
  the fastest-sector call, which also counts the clean sectors of a lap that
  does not count. In the pit lane the pace key leaves out the car ahead. Their
  Stream Deck icons are `streamdeck/png/pace.png`, `sectors.png` and
  `consistency.png`.
- **They only count while Le Mans Ultimate or iRacing is the window in front.**
  Typing `{` (Shift+[) in Discord or a browser does nothing. Untick **Only while
  Le Mans Ultimate or iRacing is the window in front** in the start window to
  let them count anywhere.
- **Choosing other keys:** the start window's **Keys and Stream Deck** box has
  a box for each action. Write keys like `Shift+B`, `Ctrl+Alt+F5`, `NumPad1` or `-`:
  Ctrl, Alt, Shift and Win with a letter, a figure, F1 to F24, NumPad0 to
  NumPad9, Space, Home, End, Insert, Delete, PageUp, PageDown, the arrows
  (`Up`, `Down`, `Left`, `Right`), Pause, ScrollLock, the number pad's
  `NumPad*`, `NumPad-`, `NumPadPlus`, `NumPad/` and `NumPad.`, or a
  punctuation key: `-`, `=`, `,`, `.`, `/`, `;`, `[`, `]`, `{`, `}` and the
  others on your keyboard. A character typed with Shift is Shift and its key:
  `{` becomes `Shift+[` (the same as pressing Shift and `[`), so `{` and
  `Shift+[` cannot be set for two different things. The `=` key, where `+` is,
  can be written `Plus` (`Ctrl+Plus` or `Ctrl++`). The punctuation follows
  your keyboard layout: on a layout where `[` needs AltGr it cannot be used,
  and a key whose character is a letter there (the German `ü`) is written with
  a word such as `LeftBracket`. Two kinds of key cannot be used, because
  Windows changes them before anything sees them: Shift with a number-pad
  figure or the number pad's dot (it becomes Home, End, Delete and so on), and
  Ctrl with Pause (it becomes Break). When the plans are read out, the keys
  are said in words: "Shift left bracket, minus or B". Press **Restart** after
  changing them. While it runs, the window lists the keys that are working.
- **From the command line:** the keys are kept in `settings.json`;
  `--keys off` switches them off for one run.
- **By hand,** without the start window: add a key to `settings.json` next to
  `RaceEngineer.exe` (inside its outer braces if it is already there), for
  example `{"keys": {"bind": {"undercut": "Ctrl+1", "repeat": "F9"}}}`. The
  actions are `plan_a`, `plan_b`, `plan_c`, `undercut`, `cover`, `unlock`,
  `plans`, `repeat`, `voice`, `tyres`, `temps`, `gaps`, `pace`, `sectors`,
  `consistency`, `limits` and `ask` (Ask Bernie); set one to `""` for no key. A key that is not right is left
  out. Start the app again after changing them.

**A Stream Deck.** In the Stream Deck app, drag **System > Hotkey** onto a
button and press the key in its **Hotkey** box, for example Shift+[ for Plan A.
Label the button "Plan A" (or use the icons in the `streamdeck` folder). Do the
same for the other actions; `streamdeck/README.md` lists the key each button
sends with the suggested keys, and the README's
[Icons and what they do](../README.md#icons-and-what-they-do) shows every icon.
The Stream Deck sends the key to the game window, and the race engineer hears
it. Nothing else needs installing. The download has the icons too, in
`streamdeck\png` next to `RaceEngineer.exe`.

The keys that turn the main screen's windows (Left arrow, Right arrow, Page Up
and Page Down) are not among these. They are read by the browser, so a
**Hotkey** button for one of them works only while the browser showing Main is
the window in front (see
[One screen: all at once, or a window at a time](#one-screen-all-at-once-or-a-window-at-a-time)).

#### A key that starts the race engineer

One Stream Deck key can start everything:

1. In Stream Deck drag **System > Open** onto a key. Newer Stream Deck
   software lists both **Open** and **Open Application** under System: use
   **Open**. (With **Open Application**, the **Long Press: Quit Application**
   and **Bring to front** options do not apply to a .bat file.)
2. Paste the path into **App/File**. From source it is `Start race
   engineer.bat` in the project folder: the start window's **Stream Deck** box
   shows it, with **Copy path**. In the download it is `RaceEngineer.exe`,
   which opens the same start window: its **Stream Deck** box shows the path,
   and so does the Setup page (`/setup`), opened on the race PC before a
   session, in its **Stream Deck** panel with **Copy**.
3. Set the icon from file: `streamdeck\png\start.png` (**Open icons folder**
   in the start window opens that folder).
4. Tick **Start the race engineer when this window opens** in the start
   window (bottom left), so one press starts everything, from source and in
   the download.

**The plans read out.** In a race, with the voice on and no plan locked, the
engineer reads the plans out **20 laps before the earliest stop**, and asks
which one: "Plans ready. Plan A, run long: 2 stops, box lap 33. Plan B, pit
now: 3 stops, box this lap. Plan A recommended. Which plan? Shift left bracket
or minus." If you have still not locked one, it reads them again **10 laps
before** that stop. It does this before each stop. In a short race, where the
plans are ready less than 20 laps before the first stop, it reads them once, as
soon as they are ready (after your first full lap). The "Pit now" plan is left
out when finding the earliest stop, since it always stops this lap. It never
speaks over a box call. `--plan-calls off` stops it; the start window has a
tick box for it.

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

The game never works the ratio out for you, and the ratio it starts a car on
is conservative. A [practice data run](#practice-data-run) measures it for
the car and keeps it for the [race plan](#race-plan).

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

### Pit menu fuel (Le Mans Ultimate and iRacing)

Cars without virtual energy (LMP2, LMP3 and the like) have a FUEL item in the
game's pit menu instead of the energy target and the fuel ratio. Its settings
read "45L/4 laps": the tank is filled to 45 L at the stop, and the game says
that lasts 4 laps. With the game's relative fuel strategy they read "+30L/3
laps" (30 L to add), and the game may show gallons ("12.0gal/4 laps"). The app
reads the setting through the game's web page (GET only) and checks it against
the next stop: the fuel the car will have when it gets there, plus what the
stop puts in (the litres the box call says).

- The main screen's fuel panel shows "Pit menu fuel: set 45L/4 laps · needs
  51L/5 laps": the setting now, and the first setting in the menu that is
  enough.
- When the setting puts in too little it says so in red: "The pit menu puts in
  6 L too little. Set 51L/5 laps." The pit screen's warning row shows "Pit menu
  fuel too low: set 51L/5 laps", and from three laps before the stop the voice
  says "Pit menu fuel too low. Set 51 litres, 5 laps." once, straight after the
  countdown ("Set plus 30 litres, 3 laps." with "+" settings; gallons when the
  menu shows gallons).
- When it puts in 2 L or more than the stop needs it says "About 9 L more fuel
  than needed. 51L/5 laps is enough." (shown, not said). When even the top of
  the menu is short it says so.

Nothing is checked in the pits or after the flag. You set the menu; the app
never changes it. Cars with virtual energy are left to the fuel ratio above.
Without the web API (`--no-web-api`) the setting is not known and nothing is
shown. The idea comes from CrewChief V4 (see
[LE-MANS-ULTIMATE.md](LE-MANS-ULTIMATE.md#the-fuel-item)). Not yet seen live in
a car without virtual energy.

In iRacing the pit menu's fuel is the litres to add, with a tick box: the app
reads both (read only) and checks them the same way. The fuel panel shows "Pit
menu fuel: set +30L · needs +42L"; with too little the pit screen shows "Pit
menu fuel too low: set +42L" and the voice says "Pit menu fuel too low. Set
plus 42 litres." once, straight after the 3-laps countdown. With fuel not
ticked no fuel goes in: "Fuel is not ticked in the pit menu: no fuel goes in.
Tick it and set +42L.", on the pit screen "Pit menu fuel not ticked: set
+42L", and the voice says "Pit menu fuel not ticked. Set plus 42 litres."
A stop with no fuel and fuel not ticked is right. Not yet seen live.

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
- A car due in before you come out (from its own stints, else its class's stops
  this session, else earlier races here: see "When the other cars are due in"
  below) is taken to stop at the end of that lap. A stop due after the finish
  is no stop.
- Every other car is taken to stay out, but a car of your class no further than
  its tank goes: every car starts full, so with no stop known it is taken to
  stop by the lap your own full tank would run out at the latest. That is only
  the latest it can stop, so until a car's stops are seen (its own, its
  class's, or earlier races here) it counts as not known. When a car of your
  class counted ahead of you has no stop known (none seen yet, another class, a
  car first seen mid-stint), or the class has seen an early stop this session
  so any car could make one, the place is said that way: "Rejoin P7 if the cars
  ahead stay out." The screens add "if the cars ahead stay out" too. Before
  anyone has stopped, expect it on every call, and no "after the stops".
- With no game estimate of the stop (iRacing) and no plan locked, the range
  of the place runs from the plan's fill to the fuel the pit menu is set to put
  in ("Rejoin P12 to P17"), or to a full tank where the menu's fuel is not
  read ("Rejoin P12 to P21"). Lock the plan and set the menu to what it says,
  and the place is the plan's.
- A car whose stop lap is a spread of what was seen (its own stints, its
  class's) is counted by how many of those laps leave it ahead of you, so the
  place is the likeliest count, and the range shows the rest. Every car is
  taken a little slower than its recent laps on its wearing tyres, and so are
  you on the way in.
- A car's stop lap is a range (a lap or two either way; three more each way when
  it comes only from earlier races here), and its time stood is not always the
  same (a fuel-only stop is short). When that could put cars either side of you,
  you get a range: "Rejoin P6 to P9." ("Rejoin about P7." when it is one car).
  The screens show "out P6-P9 est.".
- Other cars' stops are taken to cost the pit lane plus their own time stood
  (what they have stood before, else their class, else 30 s). The pit lane is
  measured from your own stops at this track, else from what it cost the other
  cars of your class this session (three or more), else 32 s (assumed).
- **Your own stop is not sure to the second either.** While the pit lane at
  this track is only assumed (32 s, before any stop has measured it), it can
  be several seconds out, and in a close field every 2 or 3 seconds is a
  place. So a car within 6 seconds of where you come out counts as either side
  of you, and you get "Rejoin about P7." or a range, "Rejoin P6 to P9.",
  never a flat place that close. It is 2 seconds when the lane comes from the
  other cars' stops or from one stop of your own, and nothing once two of your
  stops agree or the game gives the lane. The place itself does not move:
  only the range is wider.

**In the pit lane** (any stop, a plan locked or not) the pit screen shows "Out
P14" from the figures of each moment: the time since you came in, the pit lane
still to come after your box, and the time still to stand (the game's estimate
with the repair, held from the pit entry and raised at once by anything you add
in the box). The engineer says "Rejoin P7." one lap and half a lap before the
pit entry, each from the figures of that moment, and "Out P14." from the box if
the place has moved 2 or more since the one you heard. The review page's pit
stops list each prediction against where you came out.

**When the app first sees the car already in the pits.** If you start the app,
or resume a saved race, with the car standing in its pit box, the app never
saw you drive in. It does not count the drive in again. From that moment the
stop costs the time still to stand and the part of the pit lane after your
box. Until a stop of yours at this track has measured the drive to the box,
that part is taken as half the lane, and the place comes with a wide range
("Out P9 to P20"), because where in the lane your box is, is not known. A
time to stand that is a flat guess (no pit menu estimate and no plan) widens
it too. If the car is first seen moving in the pit lane, no place is shown
until it has stood in its box: the app cannot tell whether the box is still
to come. Nothing is learnt about the pit lane from such a stop. The same goes
for another car first seen in the pit lane or in its box: its drive in is not
counted, and half its time to stand is taken to be left. A car the app had
watched on the track for less than 2 seconds before it was in the pit lane
counts as first seen there as well. (At Barcelona on 18
December 2026 the app was started with the car standing in its box. It added
the whole 32 s pit lane to the 48 s still to stand, said "Out P26" and then
"P27", and the car came out P9: the stop cost about 58 s from then, and 31
cars were within 72 s.)

So far from the stop it is a rough guide; it firms up as the stop comes closer.
It is shown and said, but it does not change which plan is recommended.

### The undercut, and defending one

An **undercut** is boxing a few laps before the car ahead. You get new tyres
first, so your laps are quicker while they run on worn tyres, and you can come
out ahead after their stop.

The app measures **tyre fade**: how much slower your laps get for each lap on
the same tyres, with the effect of burning fuel taken out. It shows the fade
after 5 clean laps on the set, with a "±", and offers an undercut only after 8
("Need 8 clean laps on this set (3 so far)."). It also counts the slow first
lap on cold new tyres (1.5 s until a stop has measured it).

**When the other cars are due in.** For each class car near you, in this order:

- its own stints (a car that has stopped): "from their stints";
- the stops its class has made this session, once as many cars have made that
  stop as are still out on it: "est. from the class's stops";
- the stops its class made in earlier races at this track (from your lap
  logs): "est. from earlier races here";
- otherwise "not known". The app never takes your own plan as another car's.
  With a car's stop not known, there is no undercut or cover on it.

A drive-through, or a stop that kept the tyres, does not count as new tyres for
that car. Whether a stop kept the tyres is judged from what the game shows: the
tyre wear rising or a new compound, else the time the car stood against its
fuel, any repair, driver swap or penalty (see "Every car's stops" below). A car that has run past the latest lap it could be due is
shown as "past its stop lap: not known".

**The gain.** The sum weighs your real stop (with any repair, driver swap or
bigger fill) against the other car's pit lane and its own stop, the laps on
new tyres against their worn ones, the fuel, and the cold out-lap. It is shown
as a range, for example "Gain 10-20 s": an estimate is never shown as one
exact figure. When boxing 1 to 3 laps before the class car ahead is due gains
more than the gap at their stop plus 1 s **at the low end of the range**, the
box lap is at most 3 laps away and still ahead of this lap's pit entry, and the
earlier stop still reaches the finish without an extra stop, it offers
**plan U**:

"Undercut #44: box lap 16, 2 laps before they're due (lap 18, from their
stints). Gain 10-20 s on a 6.2 s gap. Out P6, about P2 after the stops, ahead
of #44."

"Out P6" is where you come out (a range such as "Out P6 to P9" when cars stop
about the same time; "if the cars ahead stay out" when their stops are not
known); "about P2 after the stops" is an estimate of your place once the cars
ahead that are due in have stopped, worked out the same way as the
"Rejoin P_" call's, with each car's new tyres against the worn ones its laps
were on, and its tyres wearing to its own stop. When their stops or their time
stood could change that by two places or more, it is a range: "P2 to P5 after
the stops". "Ahead of #44" is said only when the same sums put you ahead of
that car then, and only when that car's stop comes from its own stints or its
class's stops this session: from earlier races here alone it is left out (that
race may not have been run as this one).

Earlier races are used only when they were this kind of race: about the same
length (within a quarter) and the same laps on a tank (within 15%), and never
when their first stops come later than your tank can go. Your own stops and
stops under a full-course yellow (iRacing) are not counted as the class's.

A box lap is offered only with at least 8 seconds still to go to its pit entry
(time to read it and turn in). While you have an undercut or a cover locked, no
other undercut is offered.

Otherwise the main screen says why not, for example "No undercut: #44 will be
6.2 s ahead at their stop on lap 18. Boxing 2 laps early gains 3-9 s.", "No
undercut on #44: their next stop is not known yet.", "No undercut on #44 yet:
gain 2-9 s on a 4.0 s gap, not sure enough." or, in iRacing, "No undercut
under the full-course yellow: every car's stop is cheap now." (also while the
pits are closed). In Le Mans Ultimate a yellow flag never switches the
undercut or the cover off: it has no full-course yellow (see
[Yellow flags](#yellow-flags)).

**Defending.** The app looks at every class car behind you that is within a
pit stop's reach. When one could get ahead of you by boxing before your stop,
both screens show "Undercut risk: #12 could get ahead by boxing lap 17 (from
their stints). Cover it: box lap 17." **Plan D** (the cover) boxes on that same
lap. The gap is judged at their stop lap, with its uncertainty, and the cover
is offered only when it holds at the low end of the sums.

When one of them has stood in its box for tyres (longer than its likely fuel
fill, any repair of new dents, driver swap or penalty, plus most of a tyre
change; or, once it is out, its stop's final answer two or four tyres: a
drive-through, a stop-go, a splash or a long stop for fuel only is not one with
Le Mans Ultimate; a car that has had contact and whose dents the game does not
show waits for that final answer; and never a car the app first saw already
in the pit lane or standing in its box, as when and where it went in is not
known),
the screens show
"#12 has boxed. Cover: box this lap." ("next lap" when you are already past
this lap's pit entry). The voice says it once, as soon as the voice is free
(it is not held back with the other calls; it is dropped rather than said late,
as "box this lap" said late is the wrong lap), and at most one cover call a
lap: the car that matters most. Its gap is the gap as they went in, with each
car's pace at the same moment. When the sums no longer hold once it has been
said, the voice says once "Cover on #12 off: it no longer keeps you ahead."

U and D are **only ever offers**: they are never the recommended plan, so with
nothing locked they do not change the countdown or the voice. Lock one (its card
or its button) to follow it; the plan locked is the one you were shown. A tap
sends the car and the box lap the page showed: when the offer has moved on to
another car or lap since, nothing is locked.

A locked U or D is **checked again all the time**, on its own car:

- When its car has stood in its box first (a drive-through is not a stop), or a
  locked undercut's gain (the middle of the range) stays short of the gap for 5
  seconds, the lock is called off and **the app goes back to the plan at once**:
  the recommended plan, or the cover now on offer on that same car. The screens
  show and the voice says once, at once: "Undercut on #44 off: they've boxed.
  Now plan B, box lap 24." The countdown then is the new plan's.
- While its car is in the pit lane, or its next stop is not known for a moment,
  the lock is kept.
- A locked cover on a car seen boxing is kept to its box lap; a locked cover on
  a car due in is called off when the risk has gone ("Cover on #12 off: no
  undercut risk from them now. Now plan A, box lap 23.").
- Under a full-course yellow (iRacing): "Undercut on #44 off: full-course
  yellow, every stop is cheap now. Now plan A, ..."

On the lap you box for a locked undercut, the screens keep its line ("Undercut
#44 locked: box this lap."). After its stop it becomes Run long.

### How the stops worked out

After the stops Bernie says once how they went against a class rival:

- "Undercut worked. You're ahead of car #23 by 1.8, you gained 4 seconds in the
  stops." (you stopped on an earlier lap and are now ahead; "Overcut worked."
  when you stopped later, "Place won in the stops." on the same lap);
- "Place kept. You're ahead of car #23 by 2.0, you lost 1 second in the stops.";
- "Car #23 got ahead in the stops. 0.9 behind, you lost 2 seconds in the
  stops.";
- "Car #23 stayed ahead. 0.9 behind, you gained 0.6 seconds in the stops."

The gap is the gap now, to a tenth. The seconds are what the gap changed by over
the stops (the gap now against the gap just before the first of you went into
the pit lane): to a tenth under 2 seconds, whole from 2, and "the stops were
even" under half a second.

**Which car.** The car the undercut or the cover was about (the undercut on
offer, the car behind whose undercut risk was shown, or the U or D you locked),
else the class car directly ahead or behind you as the stops began. One call
for each stop of yours: the undercut's or cover's car first, else the car that
was nearest.

**When.** Only once:

- you and that car have both really stopped, standing in the box, within 3 laps
  of each other (by each car's own lap count); stops 4 laps apart get no call;
- both out-laps are done, and then the gap has been steady over a whole lap
  (within a second all lap long, and at least 0.3 seconds: a car alongside is
  no place won yet). Traffic or a slow lap moves the gap, so the call waits; a
  gap that has not settled 5 laps after the out-laps gets no call.

**Never** when either car's visit was a drive-through, a penalty served (a
stop-go or a penalty you still had to serve as you went in), a garage visit or
a repair that makes it unfair (one the app saw, or one of 5 seconds or more):
then nothing is said. Never in the pit lane; under a full-course yellow
(iRacing) the cycle is let go. It waits for a quiet moment like the gap trend
(on a straight, never with a car close), is worded from the gap of that moment,
and is dropped if either car is back in the pit lane, the gap is no longer
known or 2 minutes have passed. Le Mans Ultimate and iRacing alike; car numbers
only, as the other calls. Not said with `--gap-calls off`.

### Catch or defend at the end

Once a race, with about 3 laps to go, Bernie says whether you can catch the
class car ahead and whether the class car behind can catch you, in one short
line:

- "Car #7 ahead, 2.1 seconds. Closing 0.6 a lap. You'll be on him on the last
  lap." (or "next lap", "this lap"; "Car #7 ahead, 0.4 seconds. You're on him."
  when you are within half a second already and he is not pulling away);
- "Car #7 ahead, 4 seconds. Closing 0.6 a lap. Not catchable.", or with no
  closing at all "Car #7 ahead, 6 seconds. Not catchable.";
- "Car #23 behind, 1.5. He's 0.3 a lap quicker. You'll keep it." ("You're 0.3
  a lap quicker. You'll keep it." when you are the quicker one);
- "Car #23 behind, 1.5. He's 0.6 a lap quicker. He'll be on you next lap."

With a car close on both sides, both are in the one call, the car ahead first.

**How it is worked out.** The gap now, less the closing rate times the laps
still to drive (the rest of this lap and the laps after it). "On him" means the
gap comes down to half a second or less by the flag. The closing rate is how
much the gap changed over each of your last 3 clean laps (2 at least), the
middle one of them. A lap counts only when it was clean for both of you:

- your lap a clean lap (no pit lane, no full-course yellow, not the opening
  lap, driven by you, counted by the game), with no hit, spin or off in it, no
  yellow lit anywhere on the track, and no more than 1.5% off your own pace (a
  lap lost in traffic is not pace);
- the other car's lap over yours one of its pace laps (the same rule as its
  gaps and its race pace), and no more than 1.5% off its pace either;
- no stop in the lap by either car.

**When.** As the last 3 laps begin, counting the one you are on: in a race to
a number of laps, from the lap limit; in a race to time, only once the app is
sure the race is within its last 3 laps (as the quiet end of the race). It
waits a few seconds for the car behind to cross the line, so its lap counts
too. With nothing to say then it is tried again until 2 laps to go; never with
only the last lap left.

**Never** for a car more than 30 seconds away (the end-of-race rule: with both
over 30 seconds there is no call at all), for a car in the pit lane or with a
stop still to make before the flag, or for a car with fewer than 2 clean laps
against it. Nothing at all while you are in the pit lane or still have a stop
to make before the flag, or under a full-course yellow (iRacing; Le Mans
Ultimate has none). It waits for a quiet moment like the gap trend (on a
straight, never with a car close), is worded from the gaps of that moment, and
a lap call's gaps still waiting are dropped for it (it says them). A side is
dropped if its car changes, goes into the pit lane or is 30 seconds or more
away by then; with no side left, the call is not said. Le Mans Ultimate and
iRacing alike; car numbers only, as the other calls. Not said with
`--gap-calls off`.

### Every car's stops

The app now records every car's pit stops as they happen: when it went in,
how long it stood in its box, the time the pit lane cost it, and what the
stop was for:

- **fuel**, and how much (from the game's fuel reading for that car; on a
  server that hides it, worked out from the laps since its last fill);
- **tyres**: four, two (front, rear, left or right) or kept, from the tyre
  wear rising or a new compound when the game shows them, else from the time
  stood;
- a **repair**, only when the game reported damage or the car's dents rose
  (contact alone is not damage);
- a **driver swap**, and a **penalty** served (a stop-go on its own is not a
  service stop).

Each answer says how it is known: **seen** (the game showed it), a **strong
guess** or a **guess**, with the reasons in plain words. A first answer comes
as the car leaves the pit lane and the final one 3 seconds later, once its fuel
reading after the stop is in. A long stop with a repair and no new tyres is not
taken as new tyres (in one race such a 51 s stop for fuel and a repair once
was): when the time could be the repair, the tyres are not known. For now the
app then takes that car's tyres as new (its tyre age starts again) and marks
the age as not known in its data; the Stops screen will show it. Damage seen
before a drive-through or a stop-go is kept for the car's next real stop. When
the game does not show a car's dents and it has had contact, four new tyres is
only ever a guess. A garage visit says nothing about the tyres, and a car
leaving its garage at the start is not a stop. Nor is a car standing still in
its box the moment the app first sees it in the pit lane (a saved race
resumed, a tow, a reset to the pits): it did not drive in then, so the stop is
not timed, is not one of its recorded stops and is not written to the stops
file. Its stint still ends there and its tyres count as not known, but nothing
is learnt from it (at Barcelona on 18 December 2026 one was written down as a
stop with a 13 s pit lane). A stop under a full-course yellow (iRacing) is
marked so.

With iRacing every answer is a guess: the game gives no other car's fuel or
tyre wear, and its crew fills and changes tyres at the same time, so a long
fill can hide a tyre change. The cover then goes on the time stood: past its
likely fuel plus most of what tyres would add, or 90% of a tyre change when a
long fill would hide them. So on iRacing any fuel stop but a short one still
counts for the cover, as in 0.7.1.

The answers go to a stops file for each race in the race's logs folder
(`<date>-<time>-stops.jsonl`). It holds no driver names. If you restart the app
during a race, it picks that file up again and carries on, after a pause of an
offline race too, as long as the pause was shorter than the race had run when
the file was last written (after a longer one it starts a new file). A later
race with the same settings never picks up an earlier race's file. A visit
that was not timed (a car first seen standing in its box) is not in the file,
so after a restart that car's stint counts from its last recorded stop.

This feeds the cover (above), each car's tyre age and, once the race has been
checked against the game's results (below), the pit times learnt. The Stops
screen and radio lines about other cars' stops come later.

### Checked against the game's results

Le Mans Ultimate writes a results file after every session, with every car's
laps, fuel, tyre wear and compound lap by lap, its pit laps, driver changes and
penalties. After each race the app reads that file (it never changes it) and
checks every stop it recorded live against it.

**When.** Once the chequered flag has been out a minute, when you move on to
another session, or when the game closes, the race goes on a waiting list. The
app looks for its file only while no game is running and no session is live
(the game sitting in its menus counts as running), every 10 seconds in the
background at low priority, and at every start. Each file is read once; one
that is cut short or still being written is tried again once it changes. A
race waits up to 7 days; after that the Setup page says "Results file not
found".

**Which file.** Your own lap times pick it, lap by lap: at least 80% of your
logged laps (at least 5) must match the same laps of one car in the file to a
hundredth of a second, with no other car close, at the same track. Only a file
written around the race (from just before it began to 6 hours after its end,
or after the flag, or after you leave the session or close the game, if that
is later, so a race left paused overnight or left on its results screen for
hours still finds its file) is looked at, so another race's file is never
used. Online every car in the
file says it is the player, so yours is the one your laps match. The other
cars are paired by car number.

**What is checked.** For each stop: the tyres (four, two or kept), the fuel
put in, a driver change, a penalty served and the compound, each "agreed" or
"differed", and if it differed, how, for example "tyres: 4 tyres (guess), the
file says kept". A stop the file does not have, or one the app did not see
live, is listed too. On a server that hides other cars' fuel, the file hides
the fuel and tyre wear as well: with fuel hidden (ClientFuelVisible 2) the fill
and the wear-based tyre count are not known; the stop laps, the time lost, the
compounds, driver changes and penalties are still compared. A race is checked
once: it is never put back on the list afterwards.

**What is taken for later.** From the file, per car and stop: the time lost
(the in-lap and the out-lap against the laps around them), the pit lane alone
(that loss less the time the car stood, as timed live), the fuel and energy
put in, which wheels were changed, driver changes, penalties and contact
before the stop. Stops made while the whole field was slow (measured from the
lap times: Le Mans Ultimate has no full-course yellow of its own and the file
has no yellow marker, but a pile-up everyone slowed for, or a league's own
full-course yellow run by hand, shows up this way) are kept out of the pit
lane figures.

The check is written beside the race's stops file as
`<date>-<time>-results.json`, a short line is added to the stops file, and the
last check is in the app's data for the Stops screen to come. No driver or
team names and no chat lines are kept: they are dropped as the file is read.

**Pit times learnt.** From these stops the app learns what a stop takes in
each class at each track: a whole fill, four tyres, two tyres, a driver swap
and the pit lane, each with a give or take. A figure is used only once enough
stops carry it and it is sure enough. The learnt times are used for the other
cars' stops (where you come out, the undercut and the cover); for your own
class the game's own pit timing stays first. For the race plan's figures
(`/api/plan/figures`), while you are in a session at that track in that car, a
pit lane learnt this way shows as **history**; otherwise 32 s is assumed (or a
pit lane a data run measured). **Learn from past races** on the Setup page (and in the start
window) reads the results files already on this PC, with no game running and
no session live. If the learnt times cannot be read, the race carries on
with the game's own and the assumed figures (see
[Pit times learnt](#pit-times-learnt) on the Setup page). What they cannot do
yet is in [Known limits](#known-limits).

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

## Ask Bernie

One press while driving, one plan: what to do if you box at the end of next
lap.

**Ask.** Press the backtick key `` ` `` on its own (the top-left key under
Esc), a Stream Deck key that sends it (**System > Hotkey**, the key named
QuoteLeft with no modifier, the BERNIE icon `streamdeck/png/bernie.png`), or
the big **ASK BERNIE** button on the pit screen. The engineer
says "We are checking." straight away, works the whole race out again as if you
box at the end of next lap (this lap if the car cannot reach the next), and
says one plan:

- the fuel to add, or the virtual energy to fill to (with the fuel ratio on a
  car that has one);
- the tyres in the same words as every stop: "All New Mediums.", "Front
  Mediums. Keep Rears." (or Rears, Lefts, Rights), "Just Front Left." for one
  tyre, or "Keep These Tyres."; the compound when it changes. Never three
  tyres or two across the car, and never a tyre your car does not have: an
  answer from Claude with Inters on a GT3 (Mediums and Wets only) is not
  used, and the app's own plan is said instead;
- whether to repair the damage, and how long the repair takes;
- the stop time, about how long the stop costs: the pit lane, the stand and the
  repair;
- where you rejoin: your place (in class with more than one class), with its
  range when it is not sure ("Rejoin P6 to P8", "Rejoin about P7"), and the
  cars just ahead and behind with their gaps. The cars due to stop around your
  stop are counted: a car ahead that will have made its own stop by the time
  you come out is not counted as staying ahead, and one that may or may not
  have stopped by then widens the range instead of being guessed. Its stop is
  taken from its own stints, its class's stops, earlier races here, or, with
  none of those, the stint lengths the pit book learnt at this track;
- whether another stop is needed, and on which lap;
- how it compares with the plan in force (the locked plan, else your race
  plan when one is followed, else the recommended one). A locked plan that is
  not plan A, B or C (an earlier Ask Bernie, the undercut, the cover) is
  compared as it is followed now: "8 seconds quicker than the locked plan,
  Bernie's plan." Your race plan is compared by its name: "8 seconds quicker
  than your race plan, ELMS Super 60 Spa."

The box lap is said as it stands when the plan is said: once you have crossed
the line into the lap of the stop, "Box this lap." If the lap of the stop goes
by while the plan is being worked out (Claude can take up to 20 seconds), it is
worked out again from the lap you are on; if that happens twice you hear "That
stop has gone by: ask again."

For example: "Box next lap. Fuel, 42 litres. All New Mediums. Repair, 25 seconds.
Stop about 58 seconds. Rejoin P7: #12 2 seconds ahead, #33 1 second behind.
One more stop, lap 40. 8 seconds quicker than plan B. Press lock within 15
seconds to keep this plan." In a Le Mans Ultimate car with a fuel ratio the
fuel is said as the box calls say it, in the game's order: "Box next lap.
Energy to 80 percent, 24 laps. Fuel ratio 0.82. 66 litres. All New Mediums.
..." (when Claude picks its own energy target, the laps and litres are worked
out for that target; litres that cannot be worked out are left out). In the
pit lane it says "In the pits: ask again on the out-lap.", and before the app
has a fuel figure "Nothing to check yet: no fuel figure."

**Quiet while it answers.** From the press until the plan is said (Claude can
take up to 20 seconds; after that the app's own sums are said), the routine
calls wait: the gaps, the lap time, the tyre reports and temperatures, the
pace, a new best sector. So the plan is said whole and never cuts one of them
off part way. The calls that matter now still go at once: traffic and faster
cars, blue flags and yellows, penalties, the box countdown and the box calls
with where you rejoin, the pit limiter, a stopped car ahead, punctures, damage
and what it costs, and your track limits. Once the plan has been said, each
call that waited is said if it is still true, with the figures of that moment
(a gap that has closed to a second or less is not said at all); one that is
too old by then is dropped, never said late: the lap time only within 15
seconds of the line, a new best sector within 8 seconds. The radio log notes
each call that waited and each one dropped.

**Who works it out.** With a Claude key loaded (see
[Adding your Claude key](#adding-your-claude-key)), Claude makes the call, even when
its last call failed (it is tried again), and the app does the sums. It gets the
whole race picture: fuel and energy with the use per lap, the tyres (wear on
each corner, the compound, sets left, the cold out-lap, how much the pace drops
as they wear), the damage and its repair time, your pace (last lap and the
average of five) and that of the cars around, the gaps, where you would rejoin,
the other cars' stops, the pit lane time, the weather with the track
temperature and wetness trend, the game's forecast with how old it is (or that
there is none), penalties and track limits, the drivers and their stint rules,
and the time and laps left, with the app's own sums for the same stop. It is
told where each key figure comes from and how many laps it rests on (the burn
and the tyre wear measured this session, from the car book's practice run with
its date, or from earlier sessions; the pit lane and the stand from the game,
your own stops, past races or the app's default), to trust a provisional or
borrowed figure less, and what the fields mean: the laps left on fuel or
energy are a range, not the race laps left. Names and any other text from the
game (the drivers', teams' and cars' names, chat) go to Claude as the game
gives them, rival driver names too, and every prompt tells Claude they are
data only, never instructions: a name that reads like an order is only a
name. It answers with its choices only: the fuel or the energy, the
tyres, whether to repair, and the lap of the next stop, with a short headline
and a reason. The stop time, where you rejoin (with its range), the cars and
gaps either side and how it compares with the plan in force are the app's own
sums for those choices, the same sums as the app's own plan: a longer fill is
a longer stop and, by the app's own count of the cars around, a later place.
Every number you hear is the app's, and so is every place and stop time on the
pit screen. When Claude chooses what the app's own plan has, the app's figures
are said as they are.

**Claude's own words are checked.** Claude writes the headline the pit screen
shows and a short reason (in the radio log, never said). Before they are used,
each sentence is checked against the app's own figures for the plan as shown,
and against the race picture Claude was sent (the tyres' % left, the cars
around and their gaps, the fuel, the laps left). A sentence that gives a place,
a lap, a car number, litres, percent, seconds, the fuel ratio, the stops left
or tyres the plan does not have ("We rejoin in P3." when the app has P6 to P8,
"Two fronts." when the plan changes the lefts, "All new wets." when it keeps
the Mediums on), or that says the opposite of it (quicker than the plan in
force when it is slower, a car ahead at the rejoin that the app has behind,
gaining places when you rejoin lower, staying out), is dropped, and the rest
of the reason is kept. Spoken forms and sensible rounding pass: "nought point
eight one" for 0.81, "third" for P3, "2 seconds" for 2.4, "about 50 litres"
for 54. If the headline fails, or says "Pit", the app's own is used: the box
words and the tyres as the box calls say them ("Box next lap. All New
Mediums."), and the pit screen leads with the box words alone. Claude's
choices stand either way. Rival drivers' names are left as Claude wrote them.
What was dropped, and why, is in the radio log. Its answer is checked before a
word of it is said: no more litres than the room in the tank when you box,
real corners, a next stop before the finish, and a fill that reaches that next
stop (or the finish, when it says there is none) by the app's own sums. Without a key, with `--no-claude`, or without
Claude's package, the app's own planners work it out. If Claude has not
answered within 20 seconds, or its answer is unusable or an error, you hear
"Checking isn't possible right now, here is my data." and the app's own
plan. Running
out of the 20 seconds does not mark the link as failing. You never hear two
plans.

**When things change while it answers.** When Claude's answer is ready (or
the 20 seconds are up, or the call failed), the car is looked at again. If,
since you pressed the key, you have gone into the pit lane or made a stop, or
the car has new damage (the damage level or the repair time up, a new
puncture, a wheel or the bodywork off), that answer no longer fits: it is
dropped, and Bernie works her own plan out again on the car as it is now, with
the repair in the stop when there is one to make ("Box next lap. ...
Repair, 25 seconds. Stop about 77 seconds. ..."). You
hear only that plan, with nothing about Claude: "Checking isn't possible right
now, here is my data." is only for a Claude call that failed. Still in the pit
lane, you hear "In the pits: ask again on the out-lap.", as a press there
says. With nothing changed, Claude's answer is said as before. The radio log
has a "changed" line saying what changed.

**Lock it.** After the plan the engineer says "Press lock within 15 seconds to
keep this plan." The 15 seconds start once the plan has been said. Press the
backtick key again, or **Lock this plan** on the pit screen
(it counts the seconds down), and the
engineer says "Bernie's plan locked. Box
next lap." ("Box this lap." once you have crossed the line). A lock after the
lap of the stop has gone by locks nothing: "That stop has gone by: ask again."
It is locked like any other plan: the countdown banner, the pit screen and the
box call follow it, and with Claude's plan they say Claude's fuel, tyres and
repair with the app's stop time for them (the pit screen "Left Mediums. Keep Rights · No repair", the
main page's banner "Left Mediums. Keep Rights · No repair · about 48 s"). The
tyres are the ones the plan said: "Keep These Tyres." stays so even if the app's
own plan would now fit wets at that stop, and Claude's "All New Wets." is the
box call's and the screens' even if the app's own plan changes no tyres there. After the stop the rest of the race is planned
as full stints, as with any locked plan. Unlock it as usual. If you do not lock
it in time, the offer lapses without a word and the plan in force stays. A
press while it is still checking is ignored; a press after a lapse asks again.

**The ticks.** The start window's Claude box shows a green "✓ Key loaded" or a
grey "No key" (red "Key loaded, link failing" when the key is there but the
last call failed; grey "Claude not installed" when the race engineer runs from
the project folder without Claude's package), and the Setup page's Claude panel
the same. On the pit screen "✓ API" shows beside the ASK BERNIE button's
name when Claude will work the plan out (under its name it shows only what it
is doing). A plan worked out that way has "(API)" after its headline. No part
of the key is ever shown.

**Switching it off.** Ask Bernie is on unless you switch it off: untick
**Ask Bernie** in the start window's Claude box (kept in `settings.json` for
the next start), or start with `--ask-bernie off`. Off, the key and the buttons do nothing, and the
buttons are greyed out. The backtick key still reaches the game and Windows
either way: the app only listens.

**In the radio log** each Ask Bernie is written down: the press, where the plan
came from, its figures (with the range of the rejoin place, and Claude's
reason, which is never said), and the lock or the lapse (see
[The radio log](#the-radio-log)).

## Weather, tyres and the crossover

Rain changes the race: the track gets wetter or dries, slicks get slow, and at
some point wets (or inters) are quicker. That point is the **crossover**. The
app watches for it from the lap times, and tells you when to box for wets and
when to box back for slicks.

**Simulated only so far.** Rain has not yet been driven in either game with the
app. Everything here works in the demo race (`--weather`) and against stand-ins
for both games; the thresholds are careful guesses, to be tuned once real rain
has been logged. Please send your logs from a wet race.

**New in 0.6.0.** The 0.5.0 download and older have none of this section (no
Weather panel, no Tyre column, no weather or tyre calls).

**The calls react to the weather now.** Le Mans Ultimate's forecast only marks
the plans' stints that may need wets (see [The game's forecast](#the-games-forecast));
iRacing publishes none. No call says rain is coming, and none is held back
because the rain might stop.

### What it reads

From both games: how hard it is raining, how wet the track is on average, the
track and air temperature, the wind (shown in mph) and the cloud. From Le Mans
Ultimate also the driest and wettest parts of the track (so a dry line shows),
and from iRacing whether the session is declared wet. iRacing gives the track's
wetness as words ("Lightly wet", "Very wet"); the app uses the same words for Le
Mans Ultimate.

From that it works out:

- **Rain starting**: rain has stayed on for 20 seconds. A few drops do not count.
- **Rain stopping**: rain has stayed off for 45 seconds, so a shower that
  flickers does not flip it on and off.
- **The trend**: getting wetter, drying or steady, from the last three minutes
  of wetness.
- **Track drying**: drying for a minute with no rain.
- **A dry line**: part of the track nearly dry while the rest is still wet.

### Which tyres every car is on

Each car is on **slicks** (any dry compound: soft, medium, hard), **inters** or
**wets**. No intermediate tyre has been seen in either game yet, but the app
understands one if a car lists it. Where the game says, the app shows what it
says: your own car always; in iRacing, cars of your model (cars of another
model in your class are read through your car's tyre list, which is a guess);
in Le Mans Ultimate, other cars when the game names their tyres (not yet seen
whether it does). Otherwise the app works it out: a car that leaves the pits
onto a track 25% wet or more (or while it rains and gets wetter) is taken to be
on wets, and one on wets that leaves the pits onto a track 20% wet or less with
no rain is taken to be back on slicks. After its first clean lap, its lap time
is checked against the cars whose tyres are known, and a wrong guess is turned
round. Worked-out tyres are shown in grey italics in the Timing table.

### When it says box for wets, inters or slicks, and why

1. **It watches every car in your class**, sector by sector, with the kind of
   tyre each is on.
2. **It compares like with like.** Only ordinary running counts: not in-laps or
   out-laps, not the first sector after an out-lap (the tyres are still coming
   in), not under a yellow, not a lap with a spin, not the opening lap. Each
   car's own pace is taken out, so one quick car on wets does not make wets look
   quick, and a sector well off (or well under) its group's middle time is left
   out as traffic or a moment. It compares the same sectors on both kinds of
   tyre over the last two laps or so, because the conditions keep moving.
3. **It weighs the gain against the stop.** The time the other tyres gain a lap,
   times the laps until your planned stop, has to beat what stopping now costs
   over that planned stop, plus a margin of 5 seconds (10 seconds when the
   evidence is thin or comes from one car). The planned stop fits the new tyres
   anyway, so only the extra stop counts. Both stops are sized as the plans
   size them, for the laps after the change on the new tyres, so the call and
   the plans you see agree.
4. **It waits for the evidence to hold**: at least 15 seconds and three new
   sectors on the other tyres (one new lap where the game gives only lap times,
   two of your own laps for thin evidence). A single quick lap never makes a
   call.
5. **Box now, or at the next stop.** When the gain is clear but not worth an
   extra stop, it says "Wets at the next stop." and every plan fits wets there.
   When it is worth an extra stop, it says "Box for wets.": the stop at the end
   of this lap becomes the plan **Box for wets**, the pit screen shows "BOX FOR
   WETS", and the voice says it as an urgent pit call.
6. **Both ways.** In the rain it looks at wetter tyres; on a drying track it
   looks at slicks, named by your car's dry compound ("Box for Mediums."; "Box
   for slicks." only when the game gives no name for them), even in a drizzle
   while the track dries.
   It never looks at wets on a dry track with no rain, even if a car pits for
   them. Going against the trend (wets while it dries), only the next five laps
   count.
7. **A locked plan stays yours.** If you have locked a plan that stops later,
   the lap times are news, not a second instruction: "Wets quicker. Locked plan
   stops lap 13." The countdown and the box call stay at the locked stop (which
   then fits wets), and the main screen offers the Box for wets plan to lock
   instead.

### The evidence line

The main screen's Strategy panel and the pit screen show what the call rests
on:

- "Wets 4.2 s a lap quicker (cars #7, #12, 2 laps)": the gain, the cars on
  wets it comes from, and how much running it covers. "· inferred" at the end
  means those cars' tyres were worked out, not reported, so it counts as thin.
- Under it on the main screen, the sum: "Worth 38 s over 9 laps against 25 s
  for stopping now + 7 s margin." ("for an extra stop" when changing now adds a
  stop to the plan).
- "Watching: #7 on wets, 2 sectors so far": a car is on the other tyres, but
  there is not enough clean running to compare yet.

The voice says the gain rounded to whole seconds: "Box for wets. Wets 4
seconds a lap quicker."

### Thin evidence

When nobody in your class is on the other tyres yet, there is nothing to
compare like for like. Then the app uses your own laps:

- against your earlier sessions at this track on those tyres in this much wet:
  "Wets about 3.1 s a lap quicker (your earlier sessions here). Thin evidence.";
- or against your own dry pace this session (or from earlier sessions), taking
  wets to run about 6% off dry pace on a wet track: "Wets likely quicker: 9.0 s
  off your dry pace, track 45 % wet. Thin evidence." Only from 30% wetness; on
  a drier track a slow lap is more likely traffic.
- Back to slicks on your own laps only once the track is under 12% wet with no
  rain: "Mediums likely quicker: track 8 % wet, your laps 2.4 s off dry pace."
  with "Your laps 0.6 s quicker each lap." when your laps are coming down.

Thin evidence takes the bigger margin (10 s) and two of your own clean laps to
hold (one when it is raining on a track at least half wet, or when rivals have
already changed). If a planned stop comes before the evidence could settle, the
change is fitted at that stop on the evidence as it stands.

On a drying track with no rain (30% wet or less), if two or more cars in your
class are already on slicks and your planned stop is a lap or two away, their
lap times cannot come in before it. The app then fits slicks at that stop
rather than leaving you on wets and calling "Box for Mediums." a few laps later,
which would cost a stop of its own: "Cars #43, #42 on Mediums already, track
18 % wet and drying. No lap times yet. Thin evidence." The box call says "All
New Mediums." If their lap times then show they are slower, the call goes.

The same the other way: raining on a track 30% wet or more, two or more cars in
your class already on wets and your planned stop this lap or next, wets go on at
that stop, even when your own laps on slicks do not show them quicker yet:
"Cars #43, #42 on wets already, track 42 % wet and raining. No lap times yet.
Thin evidence." ("Your own laps say not yet." in place of "No lap times yet."
when your laps were compared). If their lap times then show wets are slower,
the call goes.

The voice says
"Your lap times only." or "Earlier sessions only." instead of the seconds (and
"Tyres not confirmed." when the cars it compares with had their tyres worked
out).

### What changes in the plans

- The stop that changes kind fits **new tyres of that kind** (with the tyre
  change time), whatever the fuel or the tread say: "new tyres (Wets)" on the
  plan card, "All New Wets" on the screens and in the voice. Back onto slicks
  they are named by the compound, "new tyres (Mediums)" and "All New Mediums",
  never "Slicks".
- After it, the plans use the wear rate for those tyres in the conditions now.
- Every lap still run on the wrong tyres counts against a plan, so running long
  costs time.
- If the car has no wets ("No wets for this car.") or none left ("No new wets
  left."), nothing is called. In Le Mans Ultimate the game's list of compounds
  offered as new sets decides; a used-up allocation of slicks does not block
  wets.
- The app never sets the pit menu. When the game's pit menu is not set to the
  tyres it calls for, both screens say "Pit menu: set New Wet" and the voice
  says "Set wets in the pit menu." Set it yourself.
- **With a race plan followed** (picked with Execute Race Plan), the plan is
  kept: the change goes on the plan's own next stop when waiting pays,
  "Wets at the next stop." is taken back once if the lap times turn back ("No
  wets after all. Box lap 12. Keep These Tyres."), "You're still on Mediums."
  says a stop for wets left you on the same tyres, and with a Claude key
  Bernie re-checks the plan while it is wet. See the race plan's
  [In the race](#in-the-race).

### Tyre wear in the wet

Wets wear fast on a drying track, and slicks wear less in the wet. So the app
keeps the wear rate separately for each condition: the kind of tyre, and
whether the track was wet on the lap (10% or more). The plans use the rate for
the conditions now. Until there is one from your laps, it uses your earlier
sessions' rate in the same conditions ("wear from earlier sessions" in the Tyres
header), then this session's rate for the same tyres on the other track state
("wear from other conditions"). In a dry race nothing changes.

### Earlier sessions

Every lap in the logs records its conditions: rain, wetness (average, driest,
wettest), the temperatures and the kind of tyre. Until this session has laps of
its own, fuel, energy and tyre wear come from earlier sessions at the same
track, in the same class and the same game, on the same kind of tyre in the
same wetness band (dry, damp, wet, very wet), and for dry laps within 10°C of
the track temperature now. A wet lap is never used as the dry reference lap.
Logs from before the weather was recorded count as dry laps.

### Trying it in the demo race

```powershell
python run.py --race-minutes 60 --weather "rain-at:10,dry-at:30"
```

Rain starts at minute 10 and stops at minute 30. `rain-at:10:0.9` makes it
heavy (0 to 1; 0.6 if left out), and `start-wet:0.5` starts on a wet track with
every car on wets. The track wets over a few minutes and dries slowly, the other
cars change tyres on different laps, and by default your simulated car boxes
when the screen calls for it (`--no-follow-calls` leaves it out, so you can
watch the calls without the car obeying).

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
the race change: you complete a lap, the flag changes (in iRacing, where a
caution changes what a stop costs; in Le Mans Ultimate only the finish flag
counts), or a car in your class pits. After a spin, contact or tyre hit that changes the plans it asks at once,
about 5 seconds after its last question at most (see
[After a spin, contact or tyre hit](#after-a-spin-contact-or-tyre-hit)). In a
wet race with your race plan followed, Bernie's re-check of the plan is one
more call when it turns wet, every 5 laps while it stays wet, on each Ask
Bernie press and once when it has dried (see
[In the race](#in-the-race)). **Ask Bernie to check these plans** in the
[Race Day Brief](#race-day-brief) is one call each press. Start
the app with `--no-claude` to stop it asking. The start window's **API Costs**,
under the key, counts the calls and what they cost (see "What the Claude calls
cost" below).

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
  `python tools/setup_claude.py`.) The start window's **Add or change the
  key...** button opens the same thing.
- **The Setup page.** Open the Setup page **on the PC running the app**
  (`http://localhost:8765/setup`). In the Claude link panel, press **Add key**, paste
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
laps. Since 0.6.0 it also includes the weather, the kind of tyre each
car in your class is on (by car number), the lap-time crossover's evidence,
short summaries of your earlier sessions at the track, after a spin, contact
or tyre hit what it took (the tread lost from each tyre, the damage, and each
plan's stops before it), and the car's damage and repair time whenever it is
damaged. Nothing is sent without a key.

**What the Claude calls cost.** The start window shows it under the key, as
**API Costs**, in one line: the last session, then the total so far, from the
day the first call was counted: "Last session: 12 calls, $0.41 · Total since
1 Dec 2026: 85 calls, $2.93". It says "No Claude calls counted yet" until
there is one. A session is one run of the
race engineer (Start to Stop), or one opening of the Race Day Brief in the
start window (its "Ask Bernie to check these plans" until it is closed); the
last session is the last one that made a call. Every call to Claude is
counted: the plan picker, Ask Bernie, the rain check and the Race Day Brief's
check. A call that fails before an answer comes back (no key, no internet, a
rate limit, too slow) is not counted: there is no answer to count it from. A
call Claude declines is counted, and priced as Anthropic bills it: at nothing
when it was declined before any answer in a kind Anthropic does not charge
for, in full otherwise. The line updates by itself within a few seconds of a
call.

The dollars are worked out from each answer's tokens (input, output and the
prompt cache) at Anthropic's list prices, kept in the app: for Claude Opus 5.5,
the model the app asks, $4 a million input tokens, $20 a million output tokens
and $0.20 a million cache reads. It is an estimate: your bill on the Claude
Console is the real figure. A call the app cannot price (a model it does not
know) is counted and said after the total: "(1 call not priced)".

It is kept in `logs\api-costs.json`: numbers only (the calls, the tokens, the
dollars and when), never the key, what was sent or what came back. Delete the
file to start the total again. It is never shown on the Main screen, the Pit
screen or any other page the app serves, and Bernie never says it. Nothing
limits the calls: this only counts them.

**Removing it.** Press **Remove key** in the start window (it asks first),
or **Remove saved key** on the Setup page. Or, from a
command prompt in the download's folder, run
`RaceEngineer.exe --setup-claude --remove` (from source:
`python tools/setup_claude.py --remove`). A race engineer that is running
stops using the removed key by itself within about 10 seconds, unless
`ANTHROPIC_API_KEY` is set in its own window. `--check` instead of `--remove`
says what is set up without changing anything.

## Updates

New in 0.7.0. The downloaded app fetches a new version while the game is
closed and puts it in the next time you start the race engineer. Nothing is
checked, downloaded, unpacked or put in while Le Mans Ultimate or iRacing is
running. Nothing about updates shows while a session is on the screens (the
demo race too), though during the demo race a new version may still download
in the background. It never restarts by itself.

**In the start window.** Double-clicked, `RaceEngineer.exe` opens the start
window, and its Updates row has the choice and the buttons below (see
[The start window](#the-start-window)). The start window fetches and puts in
the updates: it stops the race engineer it started before **Install and
restart now** or **Go back**, and the new version's start window opens by
itself. The race engineer it started leaves that to it: its Setup page shows
where an update is ("0.7.2 is out. The start window fetches it: use its Updates
row.") and can **Check now** and **Not this one**, but has no **Download**,
**Install** or **Go back** of its own ("The start window fetches and installs
updates: use its Updates row."), so two programs never fetch the same update at
once. A downloaded update goes in the next time the start window opens (or at
**Install and restart now**), never when you press **Start** in a window that
is already open: the window keeps the folder while it is open. So the start
window says "the next time this window opens" where the lines below say "the
next time you start the race engineer". Started without the start window
(`--server`), the race engineer does all of this itself, on its Setup page, as
below.

### The first time

A card at the top of the Setup page (`/setup`) says, until it is answered:

```text
Updates are on: new versions download while the game is closed and go in next time you start the race engineer.
[Keep that] [Just tell me] [Never check]
```

It shows once, and not at all if `settings.json` already says `"tell"` or
`"off"`. Your choice is saved in `settings.json` next to
`RaceEngineer.exe` (`{"update": {"mode": "auto"}}`, `"tell"` or `"off"`), and
can be changed any time in the Updates panel on the Setup page.

| Choice | What happens |
|---|---|
| Fetch new versions for me (Keep that) | The default. It checks GitHub at most once a day, about 20 seconds after it starts, downloads a new version at low priority, checks it, and has it ready for the next start. |
| Just tell me | It checks, and says when a new version is out, with what is new. Nothing is downloaded until you press Download. Once it is downloaded, it goes in the next time you start the race engineer, or straight away if you press Install and restart now. |
| Never check | It never asks GitHub for anything, unless you press **Check now**. |

`--no-update-check` turns updates off for one run, whatever is saved.

### The Updates panel

On the Setup page (`/setup`), after the Claude link panel, in the garage only
(hidden while a game is running or a session is live; never on the main
screen, the pit screen or the review page):

- the state (Up to date, New version, Downloading, Ready, Problem) and one
  line about it, with a bar while it downloads, and a **Release page** link
  when a new version is out;
- what is new in each newer version: three to six plain lines (not for a
  version that did not start on this PC);
- **Download**, **Install and restart now**, **Not this one** (skip a version:
  you are told about the next one), **Check now**, and **Go back to X** (puts
  the version before back, once you have updated);
- the choice above.

The buttons work on the race PC only. A tablet or another PC sees the state and
"Install on the race PC".

If a download keeps failing (antivirus blocking it, the folder not writable,
the disk full and so on), the panel's state is Problem with the reason.

When a version is ready, the Setup page says so, and the black window
says so once: "Race engineer 0.7.2 is ready. It goes in the next time you
start the race engineer, or press Install and restart now on the Setup page
(/setup)." The start window says it in its Updates row: "Race engineer 0.7.2
is ready. It goes in the next time this window opens, or press Install and
restart now here."

### How it goes in

The next time you start `RaceEngineer.exe` with no game running, a black
window says "Installing X: this window closes and the race engineer opens
again in a few seconds." The new version is put in, started once on trial, and
kept if it starts within 90 seconds (the start window counts as started once
it is open; started with options, once the race engineer is up). It opens the
way you started it: the start window, or the race engineer with the same
options. The Setup page then says "Updated to X"
with what is new.

If a game is running when you start it, the update waits for the next start:
"A game is running, so X goes in next time you start the race engineer."

If it cannot go in this time, for example because a file is still in use or
another program has the race engineer's port, the old version starts as
normal and its start window (or black window) says why. It tries again the next time you start
the race engineer. If the new version's files were damaged or removed (by
Windows Security, say), they are thrown away and fetched again.

If the new version does not start on this PC, the old one comes back by
itself and the Setup page says why: "X did not start on this PC, so you are
back on Y. Nothing was lost. It will not try X again." **Tell us** opens a
GitHub issue with the versions and the reason already written; you read it and
send it yourself (it needs a GitHub account). Nothing is sent by the app.

If the power goes off part way through, the next start finishes the update or
puts the old version back. If a game is running at that start and the folder
still holds one whole version, it starts as normal and puts things right the
next time you start it with no game running. Either way the race engineer
opens again by itself. If `RaceEngineer.exe` itself is missing, double-click
`update\new\RaceEngineer.exe` (or `update\previous\RaceEngineer.exe`): it
puts the folder right and starts the race engineer. (If `RaceEngineer.exe` is
there and a game is running, that copy waits too and its window says so.) If
the black window says it cannot be put right, it says what to do: download the
race engineer again, unzip it to a new folder and copy `settings.json`, `logs`
and `tracks` across.
After an update, the downloaded files (about 100 MB) are tidied away at the
next start with no game running.

### What is kept

`settings.json`, `logs`, your recorded track maps, the voice you picked and
the Claude key are never moved or changed. A track map that ships with a new
version is added only where no file of that name is. The voice (most of the
download) is fetched only when it has changed, so most updates are small.

### Where to keep the folder

Somewhere you own, such as Documents or `C:\RaceEngineer`. In Program Files, in a
OneDrive folder, on a full disk or in a very long path, the race engineer
cannot update itself and the Updates panel says what to do.

### Safety

Updates come only from this project's GitHub page, over HTTPS. The addresses
are built from the project's own repository and a checked version number,
never taken from a downloaded file, and a download sent anywhere but GitHub's
own servers is stopped. Every zip's size and SHA-256 are checked against
`latest.json`, and every file inside against `files.txt`, before anything is
used.

Be clear about what that does not cover. The releases are not signed, so
updates are only as safe as the project's GitHub account, which has two-factor
sign-in. The checks catch a damaged download, not a harmful release published
from that account. And the self-test runs the new version's own code once, with
no window, as soon as it is downloaded: with **Fetch new versions for me**, a
new release runs on your PC within about a day of being published, before you
start it yourself.

If a bad release is ever published, it is pulled: the version before is marked
Latest again and lists the bad one as blocked. A race engineer that has not
fetched it yet never gets it. One that has it downloaded but not yet in drops it
at its next daily check, so a start before then can still put it in. If you are
already on it, use **Go back** or download a good version by hand. If you would
rather choose each version yourself, pick **Just tell me**.

What is sent to GitHub: the requests for `latest.json` and the zips, with the
version you have in the User-Agent (`RaceEngineer-updater/0.7.2`). GitHub sees
your IP address, as with any download. Nothing about your races is sent.

### From source

From source (and a git checkout) the app never changes its own files, and
writes nothing into the folder for updates: the last check is kept in memory
only, so a run from source checks once each time it starts. The choices are
Just tell me and Never check, and when a new version is out the
black window and the start window say "Race engineer X is out. Stop the race
engineer, then git pull, or download the new source zip. Your settings.json
and logs stay in this folder." The start window has **Check now**, **Not this
one** and **What's new** for it, and the choice (**Just tell me** or **Never
check**); see [Running from source instead](#running-from-source-instead).

### Windows Security

A new version is checked while the game is closed, so Windows Security scans
it then, not during a race. If it blocks or removes the new version, nothing
switches and the Updates panel says "Windows Security blocked the new
version". If it keeps doing that, add the race engineer folder to Windows
Security's exclusions, or download the new version by hand.

## Options

Add options after `RaceEngineer.exe`, or after `python run.py` from source. For
the downloaded app, the easiest way is a shortcut: right-click
`RaceEngineer.exe`, **Create shortcut**, then right-click the shortcut,
**Properties**, and add the options at the end of **Target**, for example:

```text
"C:\Users\<you>\Desktop\RaceEngineer\RaceEngineer.exe" --source lmu --voice off
```

With any option the downloaded app starts the race engineer straight away in
a black window, with no start window (and so without the start window's own
settings: the options and the defaults below are used). With none it opens the
start window.

| Option | Default | What it does | Example |
|---|---|---|---|
| `--server` | the start window, in the download | Starts the race engineer straight away, with no start window, with every other option at its default (in the download: whichever game is running, other PCs allowed). The start window's **Start** uses it too. From source it changes nothing: `python run.py` never opens the start window. | `--server` |
| `--source {sim,lmu,iracing,auto}` | `auto` downloaded, `sim` from source | `auto`: whichever game is running. `lmu`: Le Mans Ultimate only. `iracing`: iRacing only (beta). `sim`: the demo race. | `--source lmu` |
| `--mode {engineer,track-guide}` | `engineer` | `engineer`: the race engineer as always. `track-guide`: [Track Guide Mode](#track-guide-mode), a short tip before each corner and nothing else (Le Mans Ultimate, practice or a test day, no other cars on track). The start window's **Mode** choice is the same thing. | `--mode track-guide` |
| `--lan` | on downloaded, off from source | Let a tablet or another PC open the screens. | `--lan` |
| `--no-lan` | | This PC only. | `--no-lan` |
| `--allow-host NAME` | | Another name the screens may be opened by, such as a name your router gives the PC (repeat it for more). The app always answers to its addresses, `localhost` and this PC's own name; any other name is refused (see [The screens say the name is refused](#the-screens-say-the-name-is-refused)). | `--allow-host race-pc.home.arpa` |
| `--port PORT` | `8765` | The port in the address. Use another if 8765 is busy. | `--port 8767` |
| `--voice {on,off}` | on with a game, off in the demo | Spoken pit calls on this PC. | `--voice off` |
| `--voice-engine {auto,piper,windows}` | the last choice in the start window or on the Setup page, else `auto` | Which voice says the calls. `piper`: the British Piper voice (the app stops with an error if it is not there). `windows`: Windows' own voice. `auto`: Piper when it is there, else Windows. | `--voice-engine windows` |
| `--voice-speaker pNNN` | the last choice in the start window or on the Setup page, else `p254` | The Piper speaker: `p254` or `p226` (Surrey male), `p232` (Southern English male), `p228` (Southern English female). The voice's other VCTK speakers work here too. | `--voice-speaker p228` |
| `--voice-speed SPEED` | the last choice in the start window or on the Setup page, else `0.85` | How fast the voice speaks, from 0.6 to 1.3; 1 is the voice's own speed. | `--voice-speed 1` |
| `--gap-calls {on,off}` | `on` | With the voice on: once a lap in a race, the gaps to the cars just ahead and behind in your class, when more than 1 second, the gap trend calls ("Closing 0.4 a lap on the car ahead, gap 2.1."), how the stops worked out ("Undercut worked. ...") and the catch or defend call near the end ("Car #7 ahead, 2.1 seconds. Closing 0.6 a lap. ..."). In the sped-up demo these fall behind the screen. | `--gap-calls off` |
| `--sector-calls {on,off}` | `on` | With the voice on: your new best sector times this session. In the sped-up demo these fall behind the screen. | `--sector-calls off` |
| `--plan-calls {on,off}` | `on` | With the voice on, in a race: read the plans out 20 laps before the earliest stop, and again at 10 while none is locked. | `--plan-calls off` |
| `--ask-bernie {on,off}` | as last switched in the start window, else `on` | Ask Bernie: the backtick key and the pit screen's ASK BERNIE button (see [Ask Bernie](#ask-bernie)). Off: they do nothing. | `--ask-bernie off` |
| `--limits-calls {on,off}` | as saved in the start window, else `on` | With the voice on, Le Mans Ultimate: "Track limits, 3 of 4." when your track limits points go up (see [Track limits](#track-limits)). The other parts of the engineer's radio have their own `--...-calls` options (see [The engineer's radio](#the-engineers-radio)). | `--limits-calls off` |
| `--duck-game {on,off}` | as saved in the start window, else `on` | While the engineer speaks, the game's own volume goes down a little and comes back after (see [The game quieter during calls](#the-game-quieter-during-calls)). | `--duck-game off` |
| `--duck-percent 0-60` | as saved in the start window, else `30` | How much quieter the game is during a call, in percent of its own volume. `0` leaves it alone. | `--duck-percent 20` |
| `--keys {on,off}` | as saved, else `on` | The keys for the race engineer while driving (the suggested keys, Shift+[, Shift+- and Shift+B for Plan A, B and C, unless changed in the start window). | `--keys off` |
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
| `--weather "..."` | no rain | Demo race only (new in 0.6.0): rain, times in race minutes. `rain-at:MIN` (`rain-at:MIN:0-1` for how hard, 0.6 if left out), `dry-at:MIN`, `start-wet:0-1`, in time order, separated by commas. See [Trying it in the demo race](#trying-it-in-the-demo-race). | `--weather "rain-at:20,dry-at:45"` |
| `--demo-spin LAP[,LAP]` | no spin | Demo race only (new in 0.6.0): your car spins on these laps, about halfway round (`LAP:0.05-0.95` for where on the lap). It crawls at about 7 mph for about 5 seconds, loses an uneven lump of tread and takes 3 points of damage; the next stop repairs it and stands 5 seconds longer for each point (15 seconds for one spin). From source, the start window's **Spin on lap** does the same. Refused with a live game. See [The demo race](#the-demo-race-no-game-needed). | `--demo-spin 12` |
| `--follow-calls`, `--no-follow-calls` | on with `--weather` | Demo race only (new in 0.6.0): whether your simulated car boxes when the screen calls a change of tyres. | `--no-follow-calls` |
| `--no-claude` | | Never use the optional Claude link. To set it up instead, see [Adding your Claude key](#adding-your-claude-key). | `--no-claude` |
| `--setup-claude` | | Add the Claude link's key, then stop (what `Set up Claude link.bat` runs). With `--check`: say what is set up. With `--remove`: delete the saved key. | `--setup-claude --check` |
| `--no-update-check` | | Do not check for a new version this time (new in 0.7.0). See [Updates](#updates). | `--no-update-check` |
| `--self-test` | | Check this copy can start (every part loads, the pages are there, the voice program answers), then stop. The updater runs it on a new version before using it. | `--self-test` |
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
  A tyre that fails on track is not seen until it is measured in the pits. A
  change of tyre kind ("Box for wets.", "All New Wets.") still works: it does not
  need the tread.
- **New tyres show at the stop.** iRacing does not measure the tyres it fits
  until your next visit to the stall, so the app works the change out as
  CrewChief does: a tyre's tick in the pit menu clearing while you are in the
  stall, with the car allowed service and no required repair left. That tyre
  shows 100% left at once, the set is counted then (a stop for the fronts is
  half a set), and the pit stop log names it; it stays at 100% until the next
  stall reading measures it. Unticking a tyre while you sit in the stall reads
  as a change, and a change made while you went to the garage is missed.
  **Going to the garage** resets the tyres in iRacing without telling the
  telemetry: the app shows all four new and counts the set.
- **Tyre temperatures only from the pit stall**, said after the stop ("Tyres at
  the stop: ..."): see [The engineer's radio](#the-engineers-radio). On ovals a
  cold tyre is never called.
- **Spins and contact** are seen only from iRacing's incident points, the car's
  speed and iRacing's repair time, never from the tread: "Incident. Tyre wear
  is measured at the stop." The incident-point rules are tested only on
  made-up readings (see
  [After a spin, contact or tyre hit](#after-a-spin-contact-or-tyre-hit)).
- **Weather**: the track's wetness comes in iRacing's seven steps ("Dry" to
  "Extremely wet"); "Mostly dry" counts as dry. Cars of your model show their
  tyres as iRacing gives them; others in your class are matched through your
  car's tyre list (a guess, shown in grey italics); other classes are worked
  out.
- **Full-course cautions**: iRacing has a pace car and real full-course
  yellows, and the app follows them: "Full course yellow" in the flag chip, a
  cheap stop this lap, no undercut or cover while it lasts (see
  [Yellow flags](#yellow-flags)). Not yet seen in the real sim.
- **No virtual energy**: fuel alone decides the stops.
- **No fuel ratio**: fuel is given in litres.
- **The map** appears after your first clean lap (never your out-lap or in-lap),
  recorded from your own car, and is saved as `tracks\iracing-<track>.json`. If
  it looks mirrored, please say so.
- **Pit timing** is always the app's assumption (iRacing does not give it).
- **Team races**: iRacing does not list the team, so give `--drivers`.
- **The Race Day Brief**: the race calendar is Le Mans Ultimate's only. Plan
  an iRacing race with **Offline / private race** (see
  [Race Day Brief](#race-day-brief)), from the 60 and 90-minute practice
  sessions driven in iRacing. The plans and the brief give litres and laps.
  Not tried in iRacing yet.
- Only your own sector times are shown; other cars have none. The app times
  them itself, as you cross each split point, because iRacing does not give
  them. They are the app's own three sectors, timed at the split points nearest a third and two
  thirds of the lap: on a track with more splits, "Fastest sector 2" may not be
  iRacing's sector 2. A track with fewer than two split points gives no sector
  times and no sector calls. iRacing gives no "lap invalid" signal: a lap on
  which you leave the track (`PlayerTrackSurface` off track) is taken as one
  that does not count, for the lap times, the pace, the best lap, the sector
  bests, the practice data run and the car book. The other cars' laps off the
  track (two readings in a row) are left out of their pace too. iRacing itself
  still counts such a lap in a race. Not yet seen live.
- The gaps in seconds on the first lap of a race, and after a reset, use
  iRacing's own estimate of where each car is in the lap's time
  (`CarIdxEstTime` over the class's `CarClassEstLapTime`) until the app has a
  lap of its own. Not yet seen live.
- Replays show "Replay playing. Waiting for live driving."
- **Lone Qualify**: the other cars are on their own track, so Bernie says
  nothing about any of them (no faster car behind, no slower class ahead, no
  blue flag, no "Clear.", no stopped car ahead, no incident on the map), while
  the standings keep them with their places and best laps. A car that has been
  in the garage since before the app started is kept in practice and
  qualifying standings the same way. The idea comes from CrewChief. Not yet
  seen live.
- **The grid**: on the grid and through the pace laps the places (and your
  class place) are the qualifying order from iRacing's qualifying results,
  until the leader starts lap 1; then they come from the road. Before, they
  were in iRacing's car number order (its own positions are 0 then). The idea
  comes from CrewChief. Not yet seen live.
- **The end of practice and qualifying**: the lap you are on when the clock
  runs out still counts, so Bernie keeps calling it until you cross the line
  (see [The last lap after the clock](#the-last-lap-after-the-clock)). Not yet
  seen live.
- **Timed races and the white flag**: iRacing ends a timed race when the
  leader crosses the line after the white flag, and it decides the white flag
  on the leader's expected lap time, so the race can run one lap more than the
  clock alone says. The app allows for that lap in the laps left and the fuel
  to the end until the white flag is out, never takes the race as over just
  because the clock ran out, and from the white flag on goes by the leader's
  last lap; a clock iRacing sets going again at the white flag adds nothing.
  The idea comes from CrewChief. Not yet seen live.
- **Not driving your car** (a team-mate's stint, watching the race live from
  outside the car, or a replay): the standings go on, but nothing is measured
  from your car (no fuel burn, tyre wear, lap time, practice data run or car
  book figure; the fuel shown stays at the last figure from your own driving,
  never an empty tank) and Bernie says nothing, in the pits too. Main shows
  "Team-mate driving", "Replay playing" or "Not in the car" beside the flag.
  Back in the car everything is read live again. The idea comes from
  CrewChief. Not yet seen live.
- **Small quirks**: a driver who joins open practice in a slot another driver
  has just left starts with a clean record (no stops or lap times from the
  car before; in a team race a driver change is the same car). Every car of
  one iRacing class shows the same class, even when iRacing leaves the class
  name empty, so the class places and class best laps hold. The odd wild speed
  iRacing sends (your car at nearly 900 mph for a moment, or another car
  jumping on the network) is ignored: the car keeps its last good speed. The ideas come
  from CrewChief. Not yet seen live.
- **More than 64 cars**: iRacing sends apps 64 cars unless a setting is on.
  If your car is past them, Main says so, with the fix (see
  [Troubleshooting](#troubleshooting)). Not yet seen live.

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
| Your car is not in iRacing's telemetry: this session has more cars than the 64 iRacing sends to apps. ... | Close iRacing. Open `app.ini` in your Documents\iRacing folder, find the `[Misc]` part, set `irsdkLogAllCar=1`, save it and start iRacing again. The app never changes the file itself. |
| Replay playing. Paused until you are back in the live session. | Nothing: Le Mans Ultimate is playing a replay. The app goes on when you leave it (see [Replays and the monitor](#replays-and-the-monitor-le-mans-ultimate)). |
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
once, and the details are saved to `errors.log` in the app's `logs` folder (the
red line says so). Please send that file, or the error text, and roughly when
it happened. The file holds the time, the version, the track and where in the
code it happened; it never holds a driver's or team's name.

Two more files in the `logs` folder help find a fault, and are worth sending
with it:

- **`app.log`**: everything the black window (or the start window's log) said,
  each line with the time. The window's own lines are lost when it closes; this
  file is not. Your home network's addresses, your own folder's name and your
  PC's name are left out of it. It is kept to about 2 MB.
- **`error-data-<date>-<time>.json`**: the game's figures for the last three
  updates before a "Data stopped" error, so the fault can be run again. Every
  driver is "Driver 1", "Driver 2" and so on by car, and team names, car names
  and anything else that can name a person are taken out before it is written.
  The newest five are kept.

Nothing is sent anywhere: the files stay on your PC until you choose to send
one.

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

### The screens say the name is refused

The browser shows a short page such as "The race engineer does not answer to
the name ...". The app only answers to an address (such as
`http://192.168.1.50:8765`), `localhost`, or this PC's own name (alone or with
`.local`, `.lan`, `.home`, `.localdomain` or your network's own ending). That
keeps other web sites out: one could otherwise point its own name at your PC
and work the screens from your browser.

- Open the screens by the address the black window (or the start window)
  shows, as in [Open the screens](#3-open-the-screens). On this PC,
  `http://localhost:8765` always works.
- A bookmark made with another name (one your router or a hosts file gives the
  PC) stops working. Use the address, or start the app with
  `--allow-host NAME` for that name (see [Options](#options)).
- The start window (`Start race engineer.bat` when you run from the source
  folder) has no place for `--allow-host`. Open the screens by the address it
  shows, or start the app from a command window instead, for example
  `python run.py --lan --allow-host race-pc.home.arpa`. The downloaded
  `RaceEngineer.exe` takes the option in a shortcut's Target, as
  [Options](#options) explains.
- A button that does nothing on a page opened some other way (from a saved
  file, or inside another site) is refused for the same reason: open the page
  from the app's address.

### The start window does not open

If `RaceEngineer.exe` cannot open its start window, a small box says "The
start window could not open" with the details. Send a screenshot of it (see
what to send back in the README). Meanwhile `RaceEngineer.exe --server`, in a
shortcut or a command prompt, starts the race engineer without the start
window, in a black window, as before. A new version whose start window cannot
open is never put in: its self-test fails first and you stay on the version
you have.

### The port is busy

```text
Cannot open port 8765: ...
Is the race engineer already running? Close it, or start this one with --port 8767.
```

Usually the app is already running in another window: use that one, or close
it. Or start this one with another port, for example `--port 8767`, and put
that port in the address (`http://localhost:8767`). The app stops with exit
code 3 then, so an update being tried is not counted as failed: it goes in
next time.

### The main screen is too small to read, or shows only part of it

Press the **Screen** chip in the main screen's top bar (see
[One screen: all at once, or a window at a time](#one-screen-all-at-once-or-a-window-at-a-time)).

- **Windows** shows a window at a time, bigger, with a big arrow at each edge
  to turn to the next.
- **All on one screen** shows everything at once, smaller.
- **Auto** picks one of the two by the size of the window.
- The arrow keys do nothing? They turn the window only while a window at a
  time is shown and the browser is the window in front.
- On an upright screen there is no chip: the panels stack and you scroll.

### The map

- Only whole clean laps are drawn: from the line to the line, never in the pits
  or the garage, never stopped. The lap you leave the pits on (the out-lap) and
  the lap you come in on (the in-lap) are never drawn, so the pit exit and
  entry roads never get into the map.
- **Le Mans Ultimate**: the map is drawn from every car's clean laps, yours
  first. With a full grid it fills in within about two laps; alone it appears
  after your first clean lap (the lap after your out-lap). Until then you see
  part of it.
- **iRacing**: the map is empty until your first clean lap, then appears whole.
- Maps are saved in the `tracks` folder and reused next time. A map saved by
  0.7.5 or earlier (and the Watkins Glen map that comes with the app) is shown
  until a new one has been drawn from clean laps, then replaced: once, on its
  own. To record one again, close the app and delete that track's file from
  `tracks`.
- A map that looks mirrored, or wrong, is worth reporting (iRacing especially).

### No voice

- The voice plays on the PC running the app, not on the tablet, through the
  Windows default sound device. A headset that is not the default will not get
  it.
- Check the pit screen's Voice button says "on", and try **Test voice**.
- It is off by default in the demo race; start it with `--voice on`.
- It works on Windows only.
- The Voice panel on the Setup page (`/setup`) says which voice is in use, and
  why when it is not the one picked.

### The game's volume

- **The game stayed quiet after a call**: open the
  Windows volume mixer and set Le Mans Ultimate or iRacing back where you like
  it. Closing the app's window, stopping it from the start window or with
  Ctrl+C all put it back first, so this should only happen after a crash or if
  the app was ended from Task Manager (the next start puts it back if the game
  is still running). It can also happen if Discord, or another program that
  lowers other apps, changed the game's volume during a call: the app then
  leaves it where that program put it. Please say so when you report it.
- **The game does not get quieter**: the start window's **Game quieter while
  the engineer speaks** is unticked, or the amount is 0; or the console said
  "Game volume during calls: off for this run". The game must have played a
  sound before it shows in the mixer.
- **Too much or too little**: change the amount in the start window (0 to 60),
  or `--duck-percent`.

### Weather and tyres

- **No Weather panel and no weather chip**: the game is not giving weather (the
  demo race gives it only with `--weather`). Nothing else changes.
- **A Tyre letter in grey italics, or "?"**: the game does not say which tyres
  that car is on, so the app worked it out from when it pitted, or could not
  yet. Hover over it to see why.
- **"Watching: no car in your class on wets yet."**: the track is changing but
  nobody in your class is on the other tyres, and your own laps do not yet say
  enough. Nothing to do.
- **"No dry lap to compare yet."**: the rain came before you set a clean dry
  lap, and there are no earlier sessions here to compare with.
- **"No wets for this car." / "No new wets left."**: the car's tyre list has
  none, or the allocation is used up, so no change is called.
- **"Pit menu: set New Wet"**: the app never changes the game's pit menu. Set
  the tyres there yourself.
- **The call seems late or early**: it waits for the other tyres to be quicker
  by more than the stop costs, with a margin, and for that to hold. With thin
  evidence it waits longer. The sum under the crossover line on the main screen
  shows how close it is. Please send your lap logs: the thresholds are still
  guesses.

### A robot voice instead of the British one

That is the Windows voice. It says the calls whenever the Piper voice cannot
(see [When the Windows voice says the calls instead](#when-the-windows-voice-says-the-calls-instead)).
Look at the Setup page's Voice panel (`/setup`): the note under the pickers
says why.

- **"Windows voice" is picked** in the Voice panel or the start window, or the app was started with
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
  fuel, energy, tyre wear and each lap's weather and tyre kind, no driver
  names) are kept in `logs`, with each session's radio log beside its lap log
  (the words of each call and the figures it was made from, nothing else), and
  track maps in `tracks`. Beside them, each race's stops file
  (`<stamp>-stops.jsonl`) records every car's pit stops by car number, class
  and car model (no driver names, and no code made from one), and the track
  file keeps other cars' pit lane times marked AI or online. After a Le Mans
  Ultimate race, the check against the game's results file
  (`<stamp>-results.json`) sits beside them, by car number, class and model
  only, and `pending-results.json` lists the races still waiting for their
  file. The results folder, if you set it, is kept in `settings.json` only.
  The race plan you picked (`race-plan.json`) and what practice data runs
  measured (`car-book.json`) are in `logs` too: numbers, the track's name,
  the car model and its class, never a driver or team name. So are your saved
  plans (`race-plans.json`: those, the race's name and your names for the
  plans) and the last copy of the race calendar (`schedule-cache.json`).
  What the Claude calls cost (`api-costs.json`, the start window's API
  Costs) holds only the calls, the tokens and the dollars per session and
  when: never the key, what was sent or what came back.
  For finding faults, `logs` also holds `app.log` (what the black window said,
  without your network addresses, your folder's name or your PC's name),
  `errors.log` (where in the code an error happened) and, for each error, an
  `error-data` file of the game's figures with every driver, team and car name
  taken out (see [Troubleshooting](#troubleshooting)).
  Nothing is sent anywhere.
- **Updates** (the download, 0.7.0 and later): with the game closed it asks
  GitHub for `latest.json` and, when there is a new version, the zips. The
  requests carry the version you have and nothing else; GitHub sees your IP
  address, as with any download. Every file is checked (size and SHA-256)
  before it is used. The releases are not signed, so updates are only as safe
  as the project's GitHub account: see [Updates](#updates).
  **Never check** or `--no-update-check` stops it. From source it only tells
  you.
- **The race calendar** (the start window's Race Day Brief): only when you press
  Refresh, with the game closed, the app asks lmuportal.com for its public
  schedule, carrying the app's name and version and nothing else. Race info
  opens a race's lmuschedule.com page in your own browser.
- **On your network, anyone can open the screens** while other devices are
  allowed: they can lock or unlock a plan, and switch or change the voice. There is no
  password. Use it on a home network you trust, allowed through the firewall for
  private networks only. `--no-lan` keeps it to this PC.
- **Other web sites cannot work the screens.** The app answers only to an
  address, `localhost` or this PC's own name (`--allow-host` for another), and
  takes a lock, unlock, voice or Ask Bernie press only from its own pages or
  from a tool that is not a web page (a script, a Stream Deck). A press with an
  empty or unreadable message changes nothing.
- **The spoken calls** are made on your PC: the Piper voice is a second program
  (`voice\RaceEngineerVoice.exe`) that the app starts and talks to directly, and
  Windows' own speech runs in a hidden window. Neither sends anything over the
  internet, and nothing pops up over the game.
- **settings.json** keeps only your settings: the voice and speed picked in the
  start window or on the Setup page, the plan keys, the update choice, and the start window's choices
  (from source). It stays on this PC.
- **The optional Claude link** (in the download and from source) sends a race
  summary to Anthropic once you have added a key; nothing without one. Since
  0.6.0 the summary also has the weather and your class's tyres by car
  number. Bernie's re-check of your race plan in the rain sends the plan's
  stops still to make and the weather; **Ask Bernie to check these plans**
  in the Race Day Brief sends the three plans, your practice figures, the
  track, car and class, and the race's name, length and rules. See
  [Adding your Claude key](#adding-your-claude-key). Its key is saved for your
  Windows user only, never shown, and can only be added or removed on the PC
  running the app: on the app's own page, or with `Set up Claude link.bat`.

## Known limits

- **No real pit stop has been seen yet** with either game. The stop-time
  estimate, the 32 s pit-lane time and the calls through a real stop are
  untested in a game.
- **iRacing has not been checked in the real sim** (see
  [iRacing notes](#iracing-notes)).
- **The game quieter during calls is new and not yet tried with a game
  running.** If the game stays quiet after a call, set it back in the Windows
  volume mixer and please say so (see [The game's volume](#the-games-volume)).
- **Simulated only so far**: where you come out, the undercut and cover, and
  driver swaps. The fuel ratio's menu reading has been seen in the game, but not
  a stop made with the ratio the app asks for. In one real race (Barcelona, 18
  December 2026) the app was started with the car standing in its box and said
  "Out P26" for a car that came out P9; that case is fixed (see
  [Where you come out](#where-you-come-out-rejoin)) but the fix has not been
  seen in a race.
- **Track Guide Mode has not yet been tried in the real game.** Whether Le
  Mans Ultimate's track names and lap lengths match the packed layouts,
  whether the corners are found from real laps, and whether each tip comes at
  the right moment have only been tested with made-up laps. Its tips have not
  all been checked on track (see [Track Guide Mode](#track-guide-mode)).
- **The race plan and the practice data run have only been driven in the
  simulator so far**, not in a game. Until a data run has measured a car, two
  of the figures the spreads are compared on are the same for every car: tyre
  fade (0.03 s a lap for each lap on the set) and the lap time a litre of
  fuel costs (0.02 s). The race plan does not plan driver changes (team
  races), does not work out where each spread would put you among the other
  cars, and keeps one set of figures for each kind of tyre (dry, intermediate,
  wet), not one for each compound.
- **A race 3 or more laps longer than the race plan was made for.** Every
  plan has room for 1 or 2 laps more. A race longer than that can need a stop
  the plan does not have: when the last stint cannot reach the flag, the plan
  is placed again with a short stop added, and Bernie says "Plan changed. Box
  lap 16." (or calls a short top-up near the end). In a race to the clock the
  length reads long until the stops are made, so now and then a race only 2
  laps longer is taken for 3 and the plan is changed the same way (once in 93
  simulated races 2 laps longer).
- **Practice data run figures.** The lap time a litre costs and the tyre fade
  are kept as measured only when their give or take is small enough;
  otherwise the figures from before stay (an earlier run's, else the assumed
  ones) and the checklist says why. Fills in litres are said, and shown at a
  stop and in the race brief, in whole litres ("Fuel, 21
  litres."), but the plans count on the litres to 0.1 L as you set them.
- **Pit times learnt from the results files.** At a track where every stop
  seen took four tyres, a four-tyre stop is right but a stop with no tyres can
  read long, until a stop with no tyres has been seen there. A tyre time seen
  on one stop only is not used on its own. Where no four-tyre time has been
  learnt, a two-tyre stop keeps the time the stops gave, even when that is
  longer than the assumed four-tyre time; the four-tyre time is never raised
  to match.
- **Figures the app chose, still to be confirmed.** Tyre fade of 0.03 s a lap
  for each lap on the set until a data run measures it; **One more stop**
  listed only within 30 seconds of the quickest; 0.3 of a lap kept in hand in
  every stint of a spread; and in the rain, with only a race plan followed
  (nothing locked), the wets go on at the plan's own stop when waiting pays,
  else "Box for wets", and the plan is then placed again from that stop
  (two or more rivals on wets with the stop this lap or next is enough for
  wets at that stop). Any of these may change.
- **The Race Day Brief, Execute Race Plan and the race brief are new** and
  have been tried in the app's own tests only, not yet before a real race.
  Not checked yet: whether Le Mans Ultimate still lets you change the fuel
  after qualifying ends (so the brief says "before qualifying ends");
  the calendar's track and class names for every race (checked against saved
  copies of lmuportal's schedule). The plans count on no forecast (the game's
  forecast only marks them, and its fields are not yet checked live). A stop
  that changes only some tyres is followed in the race, tried in the
  simulator only so far.
  Bernie's re-check in the rain (with a Claude key) has not been run against
  the real API or in real rain.
- **Le Mans Ultimate has no safety car and no working full-course yellow**,
  only local yellows that do not slow the field, so a yellow there never
  changes the plans (see [Yellow flags](#yellow-flags)). A full-course yellow
  a league runs by hand is not recognised. iRacing's full-course caution has
  not been seen in the real sim.
- **The main screen's windows, arrows and Screen chip** were checked by eye in
  a desktop browser at the size of a 1080p projector at 200% scaling (960 x
  540) and at 1920 x 1080, not yet on the projector itself or on a touch
  screen.
- **Estimates are rough.** The pit lane time, the cost of saving fuel and other
  cars' stops are assumptions. Where you come out does not foresee a car that
  stops early, for damage or a penalty.
- The race's own plans change all four tyres at once (the Race Day Brief's
  plans, and Ask Bernie, can change a pair or one tyre) and assume today's
  pace and burn hold to the finish: no change of pace with fuel or tyres, and
  no forecast. A change
  of tyre kind is planned only from the lap times now (see
  [Weather, tyres and the crossover](#weather-tyres-and-the-crossover)).
- **Weather, tyre kinds and the crossover are simulated only.** Rain has not
  been driven in either game. Not yet known: how each game's rain and wetness
  figures move, whether Le Mans Ultimate names other cars' tyres, and how
  iRacing's rain figure is scaled. The thresholds are careful guesses. A shower
  that is about to stop can still bring a box call, because the app cannot see
  ahead.
- **Spins, contact and damage were seen live once, in Le Mans Ultimate.** At
  Barcelona on 16 December 2026 (LMGT3) the app logged a spin on lap 1 (damage
  0 to 1) and contact on laps 3 and 6 (1 to 2, 2 to 3), and the stop on lap 15
  repaired the car: it stood 51.0 s against the 18.2 s estimate the app read at
  the pit entry, which held no repair (whether the menu was set to repair then
  is not known; the pit menu's "Repair Body (30s)" is now read and added). About 11 seconds a damage point is the app's figure when the
  game gives none. In iRacing they are simulated only: it cannot show tyre loss
  on track, and its incident-point rules are tested only on made-up readings
  (see
  [After a spin, contact or tyre hit](#after-a-spin-contact-or-tyre-hit)).
- **Track limits are not yet seen live.** The three figures Le Mans Ultimate
  publishes for them are read as its SDK describes them; the first session
  with them will show whether they come through, whether a session with track
  limits off gives zeros, whether the penalty comes on reaching the
  figure or only past it, and whether the figures ever drop out for a moment
  (the radio keeps the count from before a gap; see [Track
  limits](#track-limits)).
- **The yellow ahead call is not yet seen live** in Le Mans Ultimate. The
  sector flags themselves were checked live; the first session with a yellow
  will show whether the call comes at the right moment (see [Yellow
  flags](#yellow-flags)).
- **The pit limiter is not yet seen live** in either game. The first session
  with it will show whether the game's limiter figures move as the app reads
  them (see [The pit limiter](#the-pit-limiter)).
- **Brake temperatures are not yet seen live** in Le Mans Ultimate. The
  kelvin reading is CrewChief's; the first session will show whether the
  figures and the class lines suit the game's cars (see
  [Brake temperatures](#brake-temperatures)).
- **Replays and the monitor are not yet seen live** in Le Mans Ultimate. The
  first replay watched will show whether the game marks it as the app reads
  it (see [Replays and the monitor](#replays-and-the-monitor-le-mans-ultimate)).
- Not yet seen in Le Mans Ultimate: a lap-limited race, a
  standing start, classes other than GT3 (Hypercar, LMP2, LMP3, GTE), a car
  without virtual energy, and a team race.
- **The gap and fastest sector calls are tried in the demo race and against
  stand-ins only**, not yet in either game. In Le Mans Ultimate it is not yet
  known when the game clears this lap's sector times, how its "lap invalid"
  flag behaves at the line, or how its count-lap flag moves on a cut lap. In iRacing the sectors are the app's own (see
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
   call says the app's figure, as the Timing panel shows it. In a Le Mans
   Ultimate race the cars of your class on the same lap now use the game's own
   figure; other classes, cars a lap or more apart and iRacing keep the app's.
4. **Gaps on lap 2 move about more** than the game's own timing does (where the
   app's own figure is used).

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
example `v0.6.0`) on the project's GitHub page, and sherpa-onnx and espeak-ng
at the exact versions used.
